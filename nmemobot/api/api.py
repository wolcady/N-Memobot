"""N6 UI-01: UI-V2'nin beklediği /api/* uçları (eski Memobot şemalarıyla), N-Memobot dosyalarından.

Kaynaklar (yalnız okunur, bot yazar): data/status/feed*.json (N1, parça başına), data/status/k1.json,
data/status/execution.json (ExecutionCore anlık görüntüsü), data/status/strategies.json (StrategyHost),
data/ledger/trades_YYYYMM.jsonl (işlem defteri), data/risk/state.json, data/settings/*.json, data/strategy/*.
Yazma uçları yalnız botun ZATEN okuduğu kontrol/ayar dosyalarını yazar (kill.flag, close/*.req, risk/reset.json,
risk_limits.json, strategy_settings.json, entry_guards.json, trailing_stop.json, execution_modes.json, durdur.flag);
doğrulamalar mevcut modüllerden.  Emir göndermez, botun döngüsüne dokunmaz.

Kurallar: veri yoksa None / available:false (sıfır uydurulmaz); henüz yazılmamış faza ait uç 501 + pending_phase;
API anahtarı hiçbir uçtan dönmez (yalnız maskeli).
"""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

from nmemobot.api.figures import trade_figure
from nmemobot.api.overlay import default_tf, need_bars_15m, strategy_overlay

ENV = "BINANCE_DEMO"
STALE_STATUS_S = 60          # durum dosyası bundan eskiyse bot çalışmıyor sayılır (UNKNOWN; eski değer gösterilmez)
STALE_EXEC_S = 20            # yürütme görüntüsü 2 sn'de bir yazılır

STRAT_DESC = {
    "S01": "ATR tabanlı trend takibi", "S02": "Hızlı/yavaş EMA kesişimi", "S03": "Fair value gap doldurma",
    "S04": "Donchian kanal kırılımı", "S05": "Aralıkta ortalamaya dönüş", "S06": "VWAP üzerine geri alım",
    "S07": "Volatilite sıkışması kırılımı", "S08": "Funding Rate & Open Interest ayrışması",
    "S09": "Önceki gün seviyesi yanılgısı", "S10": "CVD (kümülatif hacim deltası) ayrışması",
    "S11": "Çoklu-kripto öncü/gecikmeli ilişki", "S12": "Fibonacci trend pullback",
    "S13": "Order block BOS yeniden test", "S14": "Arz/talep bölgesi yeniden test",
    "S15": "Pivot destek/direnç kırılım-retest", "S16": "SMC likidite süpürme + MSS retest",
    "S17": "Fiyat serileri eşbütünleşim (pairs)", "S18": "Gün içi momentum (çapraz zaman dilimi)",
    "S19": "Kesitsel momentum (sembol sıralaması)", "S20": "SuperTrend kanal takibi", "S21": "Elliott dalga sayımı"}
RESEARCH = {"S11", "S17", "S19"}       # çok bacaklı / ayrı servis: toplu "aktif et"e girmez (eski bot: araştırma)

# Henüz yazılmamış fazlara ait uçlar: 501 + pending_phase (UI 'BEKLİYOR · faz' gösterir; sahte değer yok)
PENDING = {
}


def now_ms() -> int:
    return int(time.time() * 1000)


def iso_ms(s) -> int | None:
    if not s:
        return None
    try:
        return int(datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return None


def _num(x):
    if x is None or x == "None":
        return None
    try:
        return float(str(x).split()[0])
    except (ValueError, IndexError):
        return None


# Nautilus (Cython) modülleri iki iş parçacığından AYNI ANDA ilk kez yüklenince bozuluyor:
# "KeyError: '__reduce_cython__'" ya da içe aktarma kilidi ölü kilidi -> istek boş yanıt döner (UI'da boş kart).
# Arayüz sunucusu her isteği ayrı iş parçacığında işlediği için ilk sayfa yüklemesinde bu çakışma gerçekleşiyordu.
# Çözüm: nautilus'a dokunan tembel içe aktarmalar tek kapıdan geçer (ilkinden sonrası zaten önbellekten gelir).
_IMPORT_LOCK = threading.RLock()


def _lazy(path: str, *names):
    """Nautilus'a dokunan modülü kilit altında içe aktar; adları sırayla döndür (tek ad -> tek değer)."""
    with _IMPORT_LOCK:
        mod = __import__(path, fromlist=list(names) or ["__name__"])
        if not names:
            return mod
        vals = tuple(getattr(mod, n) for n in names)
        return vals[0] if len(vals) == 1 else vals


class ApiError(Exception):
    def __init__(self, code: int, msg: str, **extra):
        super().__init__(msg)
        self.code, self.msg, self.extra = code, msg, extra


class Api:
    def __init__(self, data_dir, cfg: dict | None = None, clock=time.time):
        self.d = Path(data_dir)
        self.cfg = {"orders_enabled": False, "strategies_enabled": False, "strategies_allowed": None,
                    "core_symbols": ["BTCUSDT", "ETHUSDT"], "data_environment": "MAINNET", "exec_environment": "DEMO",
                    "shards": 1, "streams_per_symbol": 7, "secrets_dir": None, "archive_dir": None,
                    "log_dir": None, "repo_root": None, "python": sys.executable, "klines_fetch": True, **(cfg or {})}
        self.clock = clock
        self._jcache: dict = {}
        self._ledger: dict = {}
        self._klines: dict = {}
        self._lock = threading.Lock()
        self.bt_proc = None

    # ------------------------------------------------------------------ dosya okuma
    def _json(self, p: Path):
        try:
            st = p.stat()
        except OSError:
            return None
        key = str(p)
        c = self._jcache.get(key)
        if c and c[0] == (st.st_mtime_ns, st.st_size):
            return c[1]
        try:
            v = oku_nesne(p)
        except (OSError, ValueError):
            return None
        self._jcache[key] = ((st.st_mtime_ns, st.st_size), v)
        return v

    def _age_s(self, p: Path) -> float | None:
        try:
            return self.clock() - p.stat().st_mtime
        except OSError:
            return None

    def ledger(self) -> list[dict]:
        """İşlem defterinin tüm kayıtları (dosya boyutuna göre artımlı okunur)."""
        out = []
        ld = self.d / "ledger"
        files = sorted(ld.glob("trades_*.jsonl")) if ld.exists() else []
        with self._lock:
            for f in files:
                c = self._ledger.get(f.name, (0, []))
                try:
                    size = f.stat().st_size
                except OSError:
                    continue
                if size != c[0]:
                    recs = list(c[1]) if size > c[0] else []
                    start = c[0] if size > c[0] else 0
                    with open(f, "rb") as fh:
                        fh.seek(start)
                        chunk = fh.read()
                    text = chunk.decode("utf-8", errors="replace")
                    last_nl = text.rfind("\n")
                    if last_nl < 0:
                        continue
                    for ln in text[:last_nl].splitlines():
                        try:
                            recs.append(json.loads(ln))
                        except ValueError:
                            pass
                    c = (start + len(text[:last_nl + 1].encode("utf-8")), recs)
                    self._ledger[f.name] = c
                out.extend(c[1])
        return out

    def feeds(self) -> list[dict]:
        """Parça başına N1 durum dosyaları (feed_s*.json; tek süreçte feed.json).  Eskiler 'stale' işaretli."""
        sd = self.d / "status"
        files = sorted(sd.glob("feed_s*.json")) if sd.exists() else []
        if not files and (sd / "feed.json").exists():
            files = [sd / "feed.json"]
        out = []
        for f in files:
            v = self._json(f)
            if isinstance(v, dict):
                out.append({**v, "_file": f.name, "_age_s": self._age_s(f),
                            "_stale": (self._age_s(f) or 1e9) > STALE_STATUS_S})
        return out

    def execution(self) -> tuple[dict | None, str | None]:
        p = self.d / "status" / "execution.json"
        v = self._json(p)
        if v is None:
            return None, "yürütme durumu yok (emir yolu kapalı ya da bot çalışmıyor)"
        age = self._age_s(p)
        if age is None or age > STALE_EXEC_S:
            return None, f"yürütme durumu eski ({int(age or 0)} sn): bot çalışmıyor olabilir"
        return v, None

    def bot_alive(self) -> bool:
        f = self.feeds()
        return bool(f) and not all(x["_stale"] for x in f)

    # ------------------------------------------------------------------ yönlendirme
    def handle(self, method: str, path: str, query: dict, body: dict | None, local: bool, remote_ok: bool):
        """Döner (kod, nesne).  local: istek 127.0.0.1'den; remote_ok: izinli uzak (Tailscale)."""
        try:
            if path in PENDING:
                ph, why = PENDING[path]
                return 501, {"available": False, "pending_phase": ph, "error": f"BEKLİYOR ({ph}): {why}"}
            if method == "GET":
                fn = GET_ROUTES.get(path)
                if fn is None and path.startswith("/api/strategies/"):
                    return 200, self.strategy_detail(urllib.parse.unquote(path.split("/")[3]))
                if fn is None:
                    return 404, {"error": f"bilinmeyen uç: {path}"}
                return 200, fn(self, query)
            if method == "POST":
                if not (local or remote_ok):
                    return 403, {"error": "yazma yalnız bu bilgisayardan ya da izinli Tailscale adresinden"}
                body = body or {}
                fn = POST_ROUTES.get(path)
                if fn is None and re.fullmatch(r"/api/strategies/[^/]+/(active|settings)", path):
                    _, _, _, sid, what = path.split("/")
                    sid = urllib.parse.unquote(sid)
                    return 200, (self.strategy_active(sid, body) if what == "active" else self.strategy_settings(sid, body))
                if fn is None:
                    return 404, {"error": f"bilinmeyen uç: {path}"}
                r = fn(self, body, local)
                return (r[0], r[1]) if isinstance(r, tuple) else (200, r)
            return 405, {"error": "yöntem desteklenmiyor"}
        except ApiError as e:
            return e.code, {"error": e.msg, **e.extra}

    # ================================================================== OKUMA
    def app(self, q):
        alive = self.bot_alive()
        return {"mode": ENV, "execution_mode": ENV, "label": "BINANCE DEMO · LIVE kilitli", "live_locked": True,
                "symbols": self.cfg["core_symbols"], "engine": "nautilus_trader 1.231.0", "ui_phase": "N6",
                "services": {"bot": "RUNNING" if alive else "UNKNOWN",
                             "orders": "ENABLED" if self.cfg["orders_enabled"] else "DISABLED",
                             "strategies": "ENABLED" if self.cfg["strategies_enabled"] else "DISABLED"},
                "data_environment": self.cfg["data_environment"], "exec_environment": self.cfg["exec_environment"]}

    # ---- işlemler
    def closed_trades(self) -> list[dict]:
        recs = self.ledger()
        entries, fees_by_order = {}, {}
        for r in recs:
            if r.get("t") == "entry_submitted":
                entries.setdefault(r.get("s"), []).append(r)
            elif r.get("t") == "fill":
                fees_by_order[r.get("order")] = (fees_by_order.get(r.get("order")) or 0.0) + (_num(r.get("commission")) or 0.0)
        out = []
        for r in recs:
            if r.get("t") != "position_closed":
                continue
            sym = r.get("sym") or str(r.get("s", "")).removesuffix("-PERP")
            opened = r.get("opened_ms")
            ent = None
            for e in reversed(entries.get(sym, [])):          # bu pozisyonu açan giriş (açılıştan önceki son giriş)
                em = iso_ms(e.get("at"))
                if em is not None and opened is not None and em <= opened + 5000:
                    ent = e
                    break
            qty = r.get("qty")
            if qty is None and r.get("notional_usdt") and r.get("avg_px_open"):
                qty = round(r["notional_usdt"] / r["avg_px_open"], 8)
            fees = r.get("fees_usdt")
            entry_fee = fees_by_order.get((ent.get("orders") or [None])[0]) if ent else None
            exit_fee = round(fees - entry_fee, 8) if fees is not None and entry_fee is not None else None
            out.append({
                "trade_id": r.get("pos") or f"{sym}-{r.get('at_ms')}", "symbol": sym,
                "direction": "LONG" if r.get("side") in ("BUY", "LONG") else "SHORT",
                "status": "CLOSED", "mode": ENV, "strategy_id": r.get("src") or (ent or {}).get("src"),
                "entry_ms": opened, "exit_ms": r.get("at_ms"),
                "entry_price": r.get("avg_px_open"), "exit_price": r.get("avg_px_close"),
                "entry_qty": qty, "exit_qty": qty,
                "stop": r.get("initial_stop") if r.get("initial_stop") is not None else _num((ent or {}).get("sl")),
                "target": r.get("target") if r.get("target") is not None else _num((ent or {}).get("tp")),
                "exit_reason": r.get("why"), "realized_usdt": r.get("net"), "unrealized_usdt": None,
                "fees_usdt": fees, "entry_fees_usdt": entry_fee, "exit_fees_usdt": exit_fee,
                "risk_usdt": r.get("risk_usdt"), "entry_reason": r.get("entry_reason") or (ent or {}).get("reason")})
        return out

    def trades(self, q):
        status = (q.get("status") or "CLOSED").upper()
        page = max(1, int(q.get("page") or 1))
        size = max(1, min(1000, int(q.get("page_size") or 50)))
        if status == "OPEN":
            ex, why = self.execution()
            if ex is None:
                return {"available": False, "error": why, "trades": [], "summary": None}
            tr = [{"trade_id": p["position_id"], "symbol": p["symbol"], "direction": p["side"], "status": "OPEN",
                   "mode": ENV, "strategy_id": p.get("strategy_id"), "entry_ms": p.get("opened_ms"),
                   "entry_price": p.get("avg_px"), "entry_qty": p.get("qty"), "stop": p.get("stop"),
                   "target": p.get("target"), "unrealized_usdt": p.get("unrealized_usdt"), "realized_usdt": None,
                   "protected": p.get("protected"), "own": p.get("own"), "initial_stop": p.get("initial_stop"),
                   "planned_risk_usdt": p.get("planned_risk_usdt"), "trail": p.get("trail")}
                  for p in ex.get("positions") or []]
            return {"available": True, "trades": tr, "summary": {"open": len(tr)},
                    "paging": {"page": 1, "pages": 1, "page_size": size, "total": len(tr)}}
        all_ = sorted(self.closed_trades(), key=lambda t: t["exit_ms"] or 0, reverse=True)
        sym = q.get("symbol")
        if sym:
            all_ = [t for t in all_ if t["symbol"] == sym.upper()]
        pages = max(1, -(-len(all_) // size))
        net = [t["realized_usdt"] for t in all_ if t["realized_usdt"] is not None]
        return {"available": True, "trades": all_[(page - 1) * size: page * size],
                "summary": {"completed": len(all_), "net_usdt": round(sum(net), 4) if net else None},
                "paging": {"page": page, "pages": pages, "page_size": size, "total": len(all_)}}

    def decision(self, q):
        tid = q.get("trade_id")
        t = next((x for x in self.closed_trades() if x["trade_id"] == tid), None)
        if t is None:
            return {"available": False, "summary": "İşlem defterinde bu işlem yok."}
        try:                                        # karar anında dondurulmuş kayıt varsa o geçerlidir
            from nmemobot.reports.decision_snapshot import ozet, read, verify
            snap = read(self.d, symbol=t["symbol"], entry_ms=int(t["entry_ms"] or 0)) if t.get("entry_ms") else None
        except Exception:                           # noqa: BLE001
            snap = None
        if snap:
            s = ozet(snap) + f" Kapanış: {t.get('exit_reason') or '—'}."
            return {"available": True, "summary": s, "probability": None, "frozen": True,
                    "snapshot": snap, "hash_ok": verify(snap),
                    "source": "data/decisions/kararlar_*.jsonl (karar anında donduruldu)"}
        recs = self.ledger()
        rd = None
        for r in recs:
            if r.get("t") == "risk_decision" and r.get("s") == t["symbol"]:
                m = iso_ms(r.get("at"))
                if m is not None and t["entry_ms"] is not None and m <= t["entry_ms"] + 5000:
                    rd = r
        if rd is None:
            return {"available": False, "summary": "Bu işlem için karar kaydı yok (giriş kaydı defterde bulunamadı)."}
        parts = [f"{rd.get('src') or t['strategy_id'] or '—'} {rd.get('side')} niyeti → Risk {rd.get('decision')}"]
        if rd.get("binding"):
            parts.append(f"bağlayıcı sınır {rd['binding']}")
        if rd.get("qty") is not None:
            parts.append(f"miktar {rd['qty']}")
        if rd.get("planned_risk_usdt") is not None:
            parts.append(f"planlanan risk {round(float(rd['planned_risk_usdt']), 2)} USDT")
        if rd.get("equity") is not None:
            parts.append(f"özsermaye {round(float(rd['equity']), 2)} USDT")
        s = "; ".join(parts) + "."
        if t.get("stop") is not None:
            s += f" Stop {t['stop']}" + (f", hedef {t['target']}." if t.get("target") is not None else ", hedef yok.")
        if t.get("entry_reason"):
            s += f" Strateji gerekçesi: {t['entry_reason']}."
        if rd.get("reasons"):
            s += f" Risk notları: {', '.join(map(str, rd['reasons']))}."
        s += f" Kapanış: {t.get('exit_reason') or '—'}."
        return {"available": True, "summary": s, "probability": None, "frozen": False,
                "source": "data/ledger (risk_decision) — karar anı kaydı yok, defterden çıkarıldı"}

    IV_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}

    def stop_history(self, symbol: str, a_ms: int, b_ms: int) -> list[dict]:
        """İşlem penceresindeki stop taşımaları (takip stopu basamakları) — işlem defterinden."""
        out = []
        for r in self.ledger():
            if r.get("t") != "stop_update":
                continue
            ms = r.get("at_ms") or iso_ms(r.get("at"))
            sym = r.get("sym") or str(r.get("s", "")).removesuffix("-PERP")
            if ms is None or sym != symbol or ms < a_ms - 60_000 or ms > b_ms + 60_000:
                continue
            px = _num(r.get("new"))
            if px is not None:
                out.append({"ms": ms, "price": px, "src": r.get("src")})
        return out

    def figure(self, q):
        """Bir işlemin Plotly figürü: mumlar + giriş/çıkış/stop/takip/hedef katmanları (N6: grafikler)."""
        tid = str(q.get("trade_id") or "")
        iv = q.get("interval") or "auto"
        if iv != "auto" and iv not in self.IV_MS:
            raise ApiError(400, "aralık geçersiz")
        t = next((x for x in self.closed_trades() if x["trade_id"] == tid), None)
        if t is None:
            ex, why = self.execution()
            p = next((x for x in ((ex or {}).get("positions") or []) if str(x.get("position_id")) == tid), None)
            if p is None:
                raise ApiError(404, why or "işlem bulunamadı")
            t = {"symbol": p["symbol"], "direction": p["side"], "status": "OPEN", "strategy_id": p.get("strategy_id"),
                 "entry_ms": p.get("opened_ms"), "entry_price": p.get("avg_px"), "exit_ms": None, "exit_price": None,
                 "exit_reason": None, "stop": p.get("stop"), "target": p.get("target"),
                 "unrealized_usdt": p.get("unrealized_usdt"), "protected": p.get("protected"),
                 "initial_stop": p.get("initial_stop"), "planned_risk_usdt": p.get("planned_risk_usdt"),
                 "entry_qty": p.get("qty")}
        if iv == "auto":                          # 4 saatlik strateji 15m grafikte ısınamıyordu: kendi dilimini kullan
            from nmemobot.api.overlay import default_tf
            iv = default_tf(t.get("strategy_id") or "") or "15m"
            if iv not in self.IV_MS:
                iv = "15m"
        a = t.get("entry_ms") or (now_ms() - 86_400_000)
        b = t.get("exit_ms") or now_ms()
        pad = 80 * self.IV_MS[iv]                 # strateji çizgisinin ısınması için giriş öncesi mumlar
        cd = self.candles({"symbol": t["symbol"], "interval": iv, "from_ms": a - pad, "to_ms": b + pad})
        stops = self.stop_history(t["symbol"], a, b)
        cur = t.get("stop")                       # çizgi ilk stoptan başlar, güncel stopta biter
        last = stops[-1]["price"] if stops else t.get("initial_stop")
        if cur is not None and last is not None and abs(cur - last) > 1e-12:
            stops.append({"ms": b, "price": cur, "src": "güncel stop"})
        shown = cd.get("candles") or []
        win = (shown[0]["t"], shown[-1]["t"]) if shown else None   # ısınma barları hesaba girer, çizilmez
        ov = self.strategy_layer(t.get("strategy_id"), t["symbol"], a,
                                 max(b, shown[-1]["t"]) if shown else b, win)   # çizgi grafiğin sağ kenarına kadar
        fig = trade_figure(dict(t, stop=t.get("initial_stop") if t.get("initial_stop") is not None else cur),
                           cd.get("candles") or [], stops, note=cd.get("error"), overlay=ov)
        return {"available": True, "trade": t, "interval": iv, "source": cd.get("source"), "figure": fig,
                "strategy_layer": {"lines": [ln["label"] for ln in ov.get("lines") or []],
                                   "panels": [pl["label"] for pl in ov.get("panels") or []],
                                   "zones": len(ov.get("zones") or []), "pivots": len(ov.get("pivots") or []),
                                   "signals": len(ov.get("signals") or []), "note": ov.get("note"),
                                   "timeframe": ov.get("timeframe"), "params": ov.get("params")}}

    def candles_range(self, symbol, interval, a, b, max_bars=4000) -> list[dict]:
        """Uzun pencere: Binance tek istekte 1500 mum verir, parça parça çekip birleştirir."""
        step = self.IV_MS[interval]
        a = max(a, b - max_bars * step)
        out: list[dict] = []
        t = a
        while t < b and len(out) < max_bars:
            chunk = self.candles({"symbol": symbol, "interval": interval, "from_ms": t,
                                  "to_ms": min(b, t + 1500 * step)})
            cs = chunk.get("candles") or []
            if not cs:
                break
            out += [c for c in cs if not out or c["t"] > out[-1]["t"]]
            nt = cs[-1]["t"] + step
            if nt <= t:
                break
            t = nt
        return out

    def strategy_layer(self, sid, symbol, a_ms, b_ms, window=None) -> dict:
        """Stratejinin kendi çizgisi: ayarlardaki zaman dilimi ve parametrelerle, kendi kodu koşturularak.

        Girdi her zaman 15 dakikalık mumlardır (botun kullandığı taban); üst zaman dilimi strateji içinde
        canlıdaki yolun aynısıyla kurulur.  Grafik hangi aralıkta olursa olsun çizgi aynı barlardan gelir.
        """
        if not sid:
            return {"lines": [], "panels": [], "pivots": [], "zones": [], "signals": [], "note": None}
        cfg = (self._sset()[0].get("strategies") or {}).get(sid) or {}   # canlıdaki ayar
        tf = cfg.get("timeframe") or default_tf(sid) or "15m"     # ayarda yoksa stratejinin kendi dilimi
        params = cfg.get("params") or {}
        need = need_bars_15m(sid, tf, params)
        span = max(need + 20, 300)
        cs = self.candles_range(symbol, "15m", a_ms - span * self.IV_MS["15m"], b_ms)
        if not cs:
            return {"lines": [], "panels": [], "pivots": [], "zones": [], "signals": [],
                    "note": "strateji çizgisi için 15 dakikalık mum alınamadı"}
        return strategy_overlay(sid, symbol, tf, params, cs, window)

    def candles(self, q):
        sym = (q.get("symbol") or "").upper()
        iv = q.get("interval") or "15m"
        if not re.fullmatch(r"[A-Z0-9]{2,20}", sym) or iv not in ("1m", "5m", "15m", "1h", "4h", "1d"):
            raise ApiError(400, "sembol/aralık geçersiz")
        f, t = int(q.get("from_ms") or 0), int(q.get("to_ms") or now_ms())
        key = (sym, iv, f // 60000, t // 60000)
        if key in self._klines:
            return self._klines[key]
        if not self.cfg["klines_fetch"]:
            return {"candles": [], "error": "mum kaynağı kapalı"}
        url = "https://fapi.binance.com/fapi/v1/klines?" + urllib.parse.urlencode(
            {"symbol": sym, "interval": iv, "startTime": f, "endTime": t, "limit": 1500})
        try:
            with urllib.request.urlopen(url, timeout=8) as r:
                rows = json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            return {"candles": [], "error": f"Binance mum isteği başarısız: {type(e).__name__}"}
        out = {"symbol": sym, "interval": iv, "source": "Binance USD-M (mainnet, herkese açık)",
               "candles": [{"t": int(x[0]), "o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4]),
                            "v": float(x[5]), "q": float(x[7]), "tbb": float(x[9])} for x in rows]}
        if len(self._klines) > 200:
            self._klines.clear()
        self._klines[key] = out
        return out

    # ---- risk
    def _limits(self):
        from nmemobot.risk.limits import LimitsError, effective
        try:
            return effective(self.d / "settings" / "risk_limits.json") + (None,)
        except LimitsError as e:
            return None, {}, str(e)

    def risk_panel(self, q):
        from nmemobot.risk.limits import DEFAULTS, REDUCED
        ex, why = self.execution()
        lim, info, lerr = self._limits()
        st = self._json(self.d / "risk" / "state.json") or {}
        rs = (ex or {}).get("risk_state") or st
        kf = self.d / "control" / "kill.flag"
        ks = None
        if kf.exists():
            k = self._json(kf) or {}
            ks = {"value": True, "by": k.get("by") or k.get("reason"), "note": k.get("note"), "at_ms": iso_ms(k.get("at"))}
        eq = (ex or {}).get("equity")
        dd = (rs.get("peak") - eq) / rs["peak"] * 100 if eq is not None and rs.get("peak") else None
        daily = (rs.get("day_start") - eq) / rs["day_start"] * 100 if eq is not None and rs.get("day_start") else None
        blocks = []
        if not self.cfg["orders_enabled"]:
            blocks.append("EMİR YOLU KAPALI (orders.enabled=false)")
        if ks:
            blocks.append("KILL_SWITCH")
        if rs.get("dd_lock"):
            blocks.append("DRAWDOWN_LOCK")
        if rs.get("daily_lock_day"):
            blocks.append("DAILY_LOSS_LIMIT")
        if lerr or (ex or {}).get("limits_error"):
            blocks.append("RİSK AYARI GEÇERSİZ")
        if ex and ex.get("trading_state") == "HALTED":
            blocks.append("RiskEngine HALTED")
        if ex is None and self.cfg["orders_enabled"]:
            blocks.append("YÜRÜTME DURUMU YOK")
        poss = (ex or {}).get("positions") or []
        guards = self._guards_view()
        return {"state": "OK" if ex else "UNKNOWN", "state_note": why, "execution_mode": ENV,
                "equity": eq, "balance": (ex or {}).get("balance"), "open_positions": len(poss) if ex else None,
                "positions": poss, "daily_loss_pct": round(daily, 4) if daily is not None else None,
                "drawdown_pct": round(dd, 4) if dd is not None else None, "risk_mode": rs.get("mode"),
                "limit_settings": {"effective": lim, "config": DEFAULTS, "reduced": REDUCED, "info": info,
                                   "error": lerr},
                "config_ok": lerr is None, "entry_block_reasons": blocks, "kill_switch": ks,
                "locks": {"drawdown_lock": rs.get("dd_lock"), "daily_lock_day": rs.get("daily_lock_day")},
                "unprotected": [p["symbol"] for p in poss if not p.get("protected")],
                "external": [p["symbol"] for p in poss if not p.get("own")],
                "waiting_signals": [{"symbol": x.split("_", 1)[-1], "id": x} for x in (ex or {}).get("pending_intents") or []]
                if ex else None,
                "entry_guards": guards["settings"] if guards else None, "trading_state": (ex or {}).get("trading_state"),
                "modes": (ex or {}).get("modes") or self._modes(), "orders": (ex or {}).get("orders")}

    def risk_limits(self, q):
        from nmemobot.risk.limits import FIELDS, PROFILE, read_profiles
        env = (q.get("env") or ENV).upper()
        envs = [{"env": ENV}, {"env": "LIVE"}]
        base = {"env": env, "environments": envs, "active_env": ENV,
                "fields": {k: {"label": v[0], "type": "int" if v[1] is int else "float", "min": v[2], "max": v[3],
                               "unit": "x" if "leverage" == k else ("USDT" if "usdt" in k else
                                                                       ("adet" if k == "max_positions" else
                                                                        ("× özsermaye" if "_x_" in k else "%")))}
                           for k, v in FIELDS.items()},
                "groups": [{"title": "İşlem başı", "fields": ["risk_per_trade_pct", "max_margin_per_trade_usdt", "leverage"]},
                           {"title": "Portföy", "fields": ["total_reserved_risk_pct", "max_gross_notional_x_equity",
                                                           "max_positions"]},
                           {"title": "Kayıp kilitleri", "fields": ["daily_loss_limit_pct", "drawdown_lock_pct"]}]}
        if env == "LIVE":
            return {**base, "locked": True, "effective": {}, "info": {}, "history": [],
                    "note": "LIVE kilitli (N9/LIVE fazı); bu ortamda limit yok ve düzenlenemez"}
        lim, info, lerr = self._limits()
        hist = []
        p = self.d / "settings" / "risk_limits.json"
        if p.exists():
            try:
                hist = (read_profiles(p)["profiles"].get(PROFILE) or {}).get("history", [])[-50:]
            except Exception:  # noqa: BLE001
                hist = []
        return {**base, "effective": lim or {}, "info": info, "error": lerr, "history": hist}

    def metrics(self, q):
        """WS kopma sayısı: Nautilus günlüğündeki yeniden bağlanma satırları (bugünkü dosyalar).  Günlük yoksa None."""
        ld = Path(self.cfg["log_dir"]) if self.cfg.get("log_dir") else self.d / "logs"
        files = sorted(ld.glob("nmemobot*.log"), key=lambda f: f.stat().st_mtime)[-8:] if ld.exists() else []
        if not files:
            return {"websocket": None, "note": "bot günlüğü bulunamadı"}
        ws = []
        for f in files:
            n = 0
            try:
                with open(f, "rb") as fh:
                    fh.seek(max(0, f.stat().st_size - 8 * 2**20))
                    for ln in fh:
                        if b"econnect" in ln:
                            n += 1
            except OSError:
                continue
            ws.append({"name": f.name, "disconnects": n})
        feeds = self.feeds()
        return {"websocket": ws, "source": "Nautilus günlüğü (yeniden bağlanma satırları, son 8 MB)",
                "loop_lag_ms": [x.get("loop_lag_last_ms") for x in feeds],
                "resources": [x.get("resources") for x in feeds]}

    def health(self, q):
        feeds = self.feeds()
        live = [f for f in feeds if not f["_stale"]]
        checks = []

        def add(name, state, detail, value=None):
            checks.append({"name": name, "state": state, "detail": detail, "value": value})
        if not feeds:
            add("bot süreci (durum dosyaları)", "UNKNOWN", "durum dosyası yok: bot hiç çalışmadı ya da data klasörü farklı")
        else:
            add("bot süreci (durum dosyaları)", "OK" if len(live) == len(feeds) else ("FAIL" if not live else "WARN"),
                f"{len(live)}/{len(feeds)} parça güncel (≤{STALE_STATUS_S} sn)")
        offs = [f.get("clock_offset_ms") for f in live if f.get("clock_offset_ms") is not None]
        if offs:
            mx = max(abs(x) for x in offs)
            add("saat (Binance)", "OK" if mx < 500 else "WARN" if mx < 1000 else "FAIL",
                f"Binance - yerel: {max(offs, key=abs):+.0f} ms", {"offset_ms": offs})
        else:
            add("saat (Binance)", "UNKNOWN", "ölçüm yok")
        if live:
            syms = {}
            for f in live:
                syms.update(f.get("symbols") or {})
            stale = sorted(s for s, v in syms.items() if v.get("stale"))
            nr = sorted(s for s, v in syms.items() if not v.get("last_bar_close"))
            add("WebSocket bağlantıları", "OK" if not stale else ("FAIL" if len(stale) > len(syms) * 0.5 else "WARN"),
                f"{len(syms)} coin abone, bayat akış {len(stale)}")
            add("sembol verisi", "OK" if not nr and not stale else "WARN",
                f"{len(syms) - len(nr)}/{len(syms)} coin kapanmış mum aldı", {"not_ready": nr[:30], "behind": stale[:30]})
            rec = [f.get("recon_match_pct") for f in live if f.get("recon_match_pct") is not None]
            if rec:
                add("mum mutabakatı (REST↔WS)", "OK" if min(rec) >= 99.0 else "WARN", f"en düşük %{min(rec)}")
        else:
            for n in ("WebSocket bağlantıları", "sembol verisi"):
                add(n, "UNKNOWN", "bot çalışmıyor (güncel durum dosyası yok)")
        ex, why = self.execution()
        if ex is None:
            add("işlem mutabakatı", "UNKNOWN", why)
        else:
            poss = ex.get("positions") or []
            unp = [p["symbol"] for p in poss if not p.get("protected")]
            ext = [p["symbol"] for p in poss if not p.get("own")]
            add("işlem mutabakatı", "FAIL" if unp else "WARN" if ext else "OK",
                f"{len(poss)} açık pozisyon; korumasız {unp or 'yok'}; bot dışı {ext or 'yok'}")
            add("risk ayarları", "FAIL" if ex.get("limits_error") else "OK", ex.get("limits_error") or "geçerli")
        k1 = self._json(self.d / "status" / "k1.json")
        if k1 and k1.get("last"):
            p95 = k1["last"].get("p95_bps")
            add("K1 mark farkı (mainnet↔Demo)", "OK" if p95 is not None and p95 < 10 else "WARN",
                f"P95 {p95} bps · {k1['last'].get('n')}/{k1['last'].get('of')} coin", k1.get("last"))
        states = [c["state"] for c in checks]
        st = "FAIL" if "FAIL" in states else "WARN" if "WARN" in states else ("OK" if "OK" in states else "UNKNOWN")
        return {"state": st, "checks": checks, "note": "N-Memobot durum dosyalarından (salt okunur)"}

    def pipeline(self, q):
        feeds = [f for f in self.feeds() if not f["_stale"]]
        conns = {f"parça {f.get('_file')}": (f.get("universe") or {}).get("subscribed") for f in feeds}
        n = sum(v or 0 for v in conns.values())
        per = self.cfg["streams_per_symbol"]
        de, oe = self.cfg["data_environment"], self.cfg["exec_environment"]
        return {"subscriptions": {"connections": conns, "total_streams": n * per if feeds else None,
                                  "unique_streams": n * per if feeds else None, "duplicate_streams": [],
                                  "unique_symbol_interval": n, "note": f"coin × {per} akış (ayarlardan hesaplanan)"},
                "environment": {"data_source_environment": de, "order_environment": oe,
                                "cross_environment": de != oe, "label": f"Veri {de} · Emir {oe}",
                                "order_env_coverage": None}}

    def _rest_limits(self) -> dict:
        """Binance istek ağırlığı ve IP yasağı — panelde Top-100 tarayıcının yanında görünür.

        28.12.2026: ağırlık okunuyordu ama hiçbir yere yazılmıyordu, yasak da yalnız hata metninde görünüyordu.
        Sonuç: aynı duvara iki kez toslandı (429 → 418 → 1 sa 49 dk yasak). Görünmeyen sınır, sınır değildir.
        """
        out = {"weight": {"durum": "UNRATED", "neden": "ağırlık dosyası yok (bot bu sürümle henüz koşmadı)"},
               "ban": None}
        try:
            d = json.loads((self.d / "control" / "binance_weight.json").read_text(encoding="utf-8"))
            yas_s = (now_ms() - d.get("at_ms", 0)) / 1000.0
            out["istek"] = d.get("istek")                # istek SAYISI (29.12.2026: ağırlık %11'ken yasak yedik)
            out["weight"] = {"durum": "RATED", "weight": d.get("weight"), "limit": d.get("limit"),
                             "soft": d.get("soft"), "oran": d.get("oran"), "yas_s": round(yas_s, 1),
                             "gecerli": yas_s < 60,
                             "uyari": "yumuşak eşiğin üstünde: istekler bekletiliyor"
                                      if (d.get("soft") and (d.get("weight") or 0) >= d["soft"]) else None}
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        try:
            b = json.loads((self.d / "control" / "binance_ban.json").read_text(encoding="utf-8"))
            kalan = (b.get("until_ms", 0) - now_ms()) / 1000.0
            if kalan > 0:
                out["ban"] = {"kalan_s": int(kalan), "until_ms": b.get("until_ms"), "http": b.get("http"),
                              "varsayilan_mi": b.get("varsayilan_mi"), "path": b.get("path"),
                              "not": "yasak sürerken istek GÖNDERİLMEZ; bot hazır olamaz (evren taranamıyor)"}
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        return out

    def scan(self, q):
        feeds = [f for f in self.feeds() if not f["_stale"]]
        if not feeds:
            return {"now_ms": now_ms(), "enabled": None, "count": 0, "scanned": [], "core": self.cfg["core_symbols"],
                    "excluded": [], "last_error": "bot çalışmıyor (güncel durum dosyası yok)", "universe": None,
                    "by_quality": {}, "limits": self._rest_limits()}
        rows, by_q, excl, errs = [], {}, [], []
        u0 = {}
        for f in feeds:
            u = f.get("universe") or {}
            u0 = u0 or u
            if u.get("error"):
                errs.append(str(u["error"]))
            for x in u.get("qty_excluded") or []:
                excl.append({"symbol": x.split(":")[0].replace("QTY_", ""), "reason": x})
            for s, v in (f.get("symbols") or {}).items():
                ql = "STALE" if v.get("stale") else ("OK" if v.get("last_bar_close") else "WARMUP")
                by_q[ql] = by_q.get(ql, 0) + 1
                rows.append({"symbol": s, "quality": ql, "mark": v.get("mark"), "funding_rate": v.get("funding_rate"),
                             "basis_bps": v.get("basis_bps"), "shard": f.get("_file")})
        rows.sort(key=lambda r: r["symbol"])
        return {"now_ms": now_ms(), "enabled": True, "count": len(rows), "scanned": rows, "by_quality": by_q,
                "core": self.cfg["core_symbols"], "excluded": excl, "connections": len(feeds),
                "last_apply_ms": u0.get("fetched_ms"), "last_error": "; ".join(errs) or None,
                "limits": self._rest_limits(),
                "universe": {"state": u0.get("status"), "count": sum((f.get("universe") or {}).get("subscribed") or 0
                                                                      for f in feeds)}}

    def coordinator(self, q):
        from nmemobot.coordinator.coordinator import load_policy
        pol, probs = load_policy(self.d / "settings" / "coordinator_policy.json")
        book = self._json(self.d / "strategy" / "scores.json") or {}
        scores = [{"key": k, "strategy_id": k.split("|")[0], "symbol": (k.split("|") + [None])[1],
                   "status": v.get("status"), "score": v.get("score")} for k, v in book.items()
                  if k != "_meta" and isinstance(v, dict)]
        last = self._tail(self.d / "strategy" / "coordinator.jsonl", 20)
        return {"now_ms": now_ms(), "mode": "decide_pure (N4-08)", "config_problems": probs or [],
                "policy": pol if isinstance(pol, dict) else getattr(pol, "__dict__", str(pol)),
                "scores": scores, "recent": last, "pending": []}

    @staticmethod
    def _tail(p: Path, n: int) -> list:
        try:
            with open(p, "rb") as fh:
                start = max(0, p.stat().st_size - 256 * 1024)
                fh.seek(start)
                lines = fh.read().decode("utf-8", errors="replace").splitlines()[1 if start else 0:]
        except OSError:
            return []
        out = []
        for ln in lines[-n:]:
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
        return out

    LOG_TEXT = {"kill_switch": lambda r: f"kill switch {'AÇIK' if r.get('on') else 'kapalı'}",
                "risk_decision": lambda r: f"{r.get('src')} {r.get('side')} → Risk {r.get('decision')} {r.get('reasons') or ''}",
                "entry_submitted": lambda r: f"giriş gönderildi {r.get('side')} {r.get('qty')} stop {r.get('sl')} hedef {r.get('tp')}",
                "position_closed": lambda r: f"pozisyon kapandı ({r.get('why')}) net {r.get('net')}",
                "intent_rejected": lambda r: f"niyet reddi: {r.get('why')}",
                "close_requested": lambda r: f"kapatma isteği ({r.get('reason')})",
                "limits": lambda r: f"risk limitleri v{r.get('version')} yüklendi",
                "risk_state": lambda r: f"risk durumu {r.get('code')}",
                "stop_update": lambda r: f"stop {r.get('old')} → {r.get('new')} ({r.get('src')})",
                "order_rejected": lambda r: f"emir reddi: {r.get('why')}"}
    AGENT = {"risk_decision": "risk", "risk_state": "risk", "limits": "risk", "limits_error": "risk",
             "risk_manual_reset": "risk", "kill_switch": "kontrol", "close_requested": "kontrol"}

    def logs(self, q):
        lim = max(1, min(500, int(q.get("limit") or 50)))
        recs = [r for r in self.ledger() if r.get("t") not in ("fill",)][-lim:]
        items = []
        for r in reversed(recs):
            t = r.get("t")
            txt = self.LOG_TEXT.get(t, lambda r: json.dumps({k: v for k, v in r.items() if k not in ("at", "t")},
                                                            ensure_ascii=False)[:160])(r)
            items.append({"agent": self.AGENT.get(t, "yürütme"), "kind": t,
                          "symbol": str(r.get("s") or r.get("sym") or "").removesuffix("-PERP") or None,
                          "at_ms": iso_ms(r.get("at")), "text": txt})
        counts = {}
        for it in items:
            counts[it["kind"]] = counts.get(it["kind"], 0) + 1
        return {"items": items, "counts": counts, "total": len(items), "source": "data/ledger"}

    # ---- RES (UI-13): istatistik kütüphanesi — yapılandırma + gerçek veride gözlem (karara etkisi yok)
    def stat_engine(self):
        with self._lock:
            if getattr(self, "_stat", None) is None:
                from nmemobot.research.statlib.engine import StatEngine
                from nmemobot.research.statlib.observe import StatObserver
                self._stat = StatEngine(str(self.d))
                self._statobs = StatObserver(self.d, self._stat, self.candles)
            return self._stat

    def stat_observer(self):
        self.stat_engine()
        return self._statobs

    def stats_models(self, q):
        e = self.stat_engine()
        v = e.view()
        for m in v["models"]:
            m.pop("fn", None)
        ob = self.stat_observer()
        v["observe"] = ob.latest()
        v["observe_error"] = ob.last_error
        v["backtest_validation"] = {sid: {"dsr": ((r.get("best") or [{}])[0].get("dsr") or {}).get("dsr")
                                          if isinstance((r.get("best") or [{}])[0].get("dsr"), dict) else None,
                                          "pbo": (r.get("pbo") or {}).get("pbo"), "created_utc": r.get("created_utc")}
                                    for sid, r in self._tuning_latest().items()}
        v["note"] = ("Gerçek: yapılandırma data/stat_models.json; açık modeller her 15m kapanışında BTCUSDT/ETHUSDT gerçek "
                     "mumlarında koşar (UI süreci). OBSERVE/SHADOW: hiçbir model emir/risk kararını değiştirmez.")
        return v

    def _tuning_latest(self) -> dict:
        out = {}
        for f in sorted((self.d / "tuning").glob("latest_*.json")) if (self.d / "tuning").exists() else []:
            r = self._json(f) or {}
            out[r.get("strategy") or f.stem[7:]] = r
        return out

    # ---- RES/REP (UI-14): Quant Lab — mevcut gerçek kaynakların tek görünümü (yeni hesap yok, uydurma yok)
    def quant(self, q):
        from nmemobot.reports.daily import perf
        tu = self.tuning_status({})
        st = self.stats_models({})
        cut = now_ms() - 30 * 86_400_000
        by = {}
        for t in self.closed_trades():
            if (t.get("exit_ms") or 0) >= cut:
                by.setdefault(t.get("strategy_id") or "?", []).append(t)
        ss, _, _ = self._sset()
        live_params = {sid: (c or {}).get("params") for sid, c in (ss.get("strategies") or {}).items()}
        s11 = self._tail(self.d / "strategy" / "s11_decisions.jsonl", 60)
        return {"tuning": tu, "live_perf_30d": {k: perf(v) for k, v in by.items()}, "live_params": live_params,
                "active": {sid: bool((c or {}).get("active")) for sid, c in (ss.get("strategies") or {}).items()},
                "stats": {"summary": st.get("summary"), "global_enabled": st.get("global_enabled"),
                          "observe": st.get("observe"), "backtest_validation": st.get("backtest_validation"),
                          "models": [{k: m.get(k) for k in ("model_id", "model_name", "category", "execution_mode",
                                                            "health_status", "economic_validation", "version",
                                                            "configuration_hash", "implementation_status")} for m in st.get("models", [])]},
                "backtests": self.bt_list({})[-30:], "cloud": self.cloud_status({}),
                "s11": {"decisions": list(reversed(s11)), "file": "data/strategy/s11_decisions.jsonl"},
                "note": "Champion = canlıdaki ayar (strategy_settings.json; onaylı sürüm), challenger = kapıdan geçip onay bekleyen sürüm. "
                        "Hiçbir şey burada değiştirilmez; canlıya alma yalnız Otomatik Backtest ekranında kullanıcı onayıyla."}

    def drift_view(self, q):
        from nmemobot.reports.drift import compute
        return compute(self)

    def stats_apply(self, b, local):
        by = str(b.get("by") or "").strip() or "kullanıcı (UI)"
        body = {k: b[k] for k in ("global_enabled", "models", "links", "cascade", "confirm") if k in b}
        code, r = self.stat_engine().apply(body, by=by)
        self._audit({"action": "stats_apply", "code": code, "local": local,
                     "body": {k: body[k] for k in body if k != "confirm"}})
        if code != 200:
            raise ApiError(code, r.get("error") or "hata")
        return {"ok": True, "record": r["record"]}

    def stats_test(self, b, local):
        from nmemobot.research.statlib import registry as R
        mid = str(b.get("model_id") or "")
        if mid not in R.BY_ID:
            raise ApiError(400, "bilinmeyen model")
        return self.stat_engine().test(mid)

    def stats_observe(self, b, local):
        r = self.stat_observer().run_once(force=True)
        self._audit({"action": "stats_observe", "code": 200, "local": local, "ran": r.get("ran")})
        return r

    def binance_status(self, q):
        info = {"stored": False, "masked": None}
        sd = self.cfg.get("secrets_dir")
        if sd:
            from nmemobot.core.secret_store import SecretStore
            try:
                i = SecretStore(str(sd), backend=False, reason="yalnız okuma").info("DEMO")
                info = {"stored": i["stored"], "masked": i["masked_key"], "saved_at_ms": i["saved_at_ms"],
                        "backend": i["backend"]}
            except Exception as e:  # noqa: BLE001
                info = {"stored": None, "masked": None, "error": str(e)[:120]}
        ex, why = self.execution()
        return {"mode_label": "BINANCE DEMO", "live_locked": True,
                "envs": {"TESTNET": {"credentials": info, "last_success_ms": (ex or {}).get("at_ms"),
                                     "last_error": None if ex else why}}}

    # ---- stratejiler
    def _sset(self) -> tuple[dict, str | None, Path]:
        p = self.d / "settings" / "strategy_settings.json"
        if not p.exists():
            return {"strategies": {}}, "strategy_settings.json yok (bot ilk açılışta eski bottan aktarır)", p
        v = self._json(p)
        if not isinstance(v, dict) or not isinstance(v.get("strategies"), dict):
            return {"strategies": {}}, "strategy_settings.json okunamadı / biçim hatalı", p
        return v, None, p

    def _funnel_of(self, sid: str) -> dict:
        """«Neden işlem açmadı» hunisi (salt okuma; kayıtları sayar, yeniden değerlendirme yapmaz)."""
        try:
            huni = _lazy("nmemobot.reports.signal_funnel", "huni")
            r = huni(self.d, sidler=[sid])
        except Exception as e:                      # noqa: BLE001 — tanılama paneli strateji kartını düşürmesin
            return {"status": "UNRATED", "unrated_reason": f"huni okunamadı: {type(e).__name__}"}
        v = (r.get("stratejiler") or {}).get(sid) or {}
        if not v or not (v.get("kayit") or v.get("degerlendirme")):   # sayaç varsa sinyal kaydı olmasa da huni kurulur
            return {"status": "UNRATED", "unrated_reason": "bu pencerede değerlendirme kaydı yok",
                    "sources": r.get("kaynaklar")}
        from nmemobot.reports.signal_funnel import ETIKET
        stages = {k: {"label": ETIKET.get(k, k), "in": a["giren"], "passed": a["gecen"], "rejected": a["reddedilen"],
                      "rate": a["oran"], "status": a["durum"], "unrated_reason": a["neden"], "reasons": a["gerekceler"]}
                  for k, a in v["asamalar"].items()}
        return {"status": "OK", "schema": r.get("sema"), "stages": stages, "summary": v["ozet"],
                "records": v["kayit"], "evaluations": v.get("degerlendirme"), "sources": r.get("kaynaklar"),
                "unknown_codes": r.get("bilinmeyen_kodlar"),
                "note": "salt okuma: kayıtlar sayıldı, yeniden değerlendirme yapılmadı"}

    def _signals(self) -> dict:
        last = {}
        for r in self._tail(self.d / "strategy" / "signals.jsonl", 2000):
            last.setdefault(r.get("sid"), []).append(r)
        return last

    def _strategy_item(self, sid, cfg, sigs, trades, run) -> dict:
        GROUP_SIDS, PORTED, TIMEFRAMES = _lazy("nmemobot.strategies.host", "GROUP_SIDS", "PORTED", "TIMEFRAMES")
        short = sid[:3]
        allowed = self._allowed()[0]
        why = None
        if sid not in PORTED and sid not in GROUP_SIDS:
            why = "henüz taşınmadı (N4 kalan: S11 ayrı süreç / S17-S19 çok bacaklı servis)"
        elif not self.cfg["orders_enabled"] or not self.cfg["strategies_enabled"]:
            why = "stratejiler config'te kapalı (orders.execution.strategies_enabled)"
        elif allowed is not None and sid not in allowed:
            why = "Demo izin listesinde değil (orders.execution.strategies_allowed)"
        mine = [t for t in trades if t.get("strategy_id") == sid and t.get("realized_usdt") is not None]
        net = sum(t["realized_usdt"] for t in mine)
        rr = [t["realized_usdt"] / t["risk_usdt"] for t in mine if t.get("risk_usdt")]
        conf = ({"status": "UNRATED", "note": "kapanmış işlem yok", "n": 0} if not mine else
                {"status": "UNRATED", "note": f"{len(mine)} işlem (puanlama ≥ eşik ister, koordinatör puan defteri)",
                 "n": len(mine), "total_net_pnl_usdt": round(net, 4),
                 "avg_r": round(sum(rr) / len(rr), 4) if rr else None})
        ss = sigs.get(sid) or []
        lastsig = ss[-1] if ss else None
        running = [r for r in run if r.get("strategy_id") == sid]
        return {"strategy_id": sid, "name": f"{short} · {sid[4:].replace('_', ' ').title()}",
                "description": STRAT_DESC.get(short, ""), "active": bool(cfg.get("active")),
                "settings": {"timeframe": cfg.get("timeframe", "15m"), "symbols": cfg.get("symbols") or [],
                             "hours": cfg.get("hours"), "params": cfg.get("params") or {}},
                "params": cfg.get("params") or {}, "default_timeframe": "15m", "timeframes": list(TIMEFRAMES),
                "timeframe_fixed": False, "research": short in RESEARCH,
                "available": why is None, "unavailable_reason": why, "running": len(running),
                "confidence": conf,
                "last_signal": {"at_ms": lastsig.get("bar_open_ms"), "symbol": lastsig.get("s")} if lastsig else None,
                "last_evaluation": {"at_ms": max((r.get("last_bar_open_ms") or 0) for r in running)} if running else None,
                "higher_timeframe_filter": (cfg.get("opt_filters") or {}).get("htf") if isinstance(cfg.get("opt_filters"), dict) else None}

    def _allowed(self) -> tuple[tuple | None, str]:
        """Demo izin listesi tek kaynaktan: data/settings/strategies_allowed.json varsa o, yoksa config."""
        read_allowed = _lazy("nmemobot.strategies.host", "read_allowed")
        cfg = self.cfg.get("strategies_allowed")
        return read_allowed(self.d, tuple(cfg) if cfg is not None else None)

    def market_ctx_get(self, q=None):
        """Funding/OI bağlamı ayarı + hangi stratejiler bağımlı + mevcut uyarılar (salt okuma)."""
        read_market_ctx = _lazy("nmemobot.strategies.host", "read_market_ctx")
        bagimli = _lazy("nmemobot.strategies.host", "MARKET_CTX_BAGIMLI")
        ALL_SIDS = _lazy("nmemobot.strategies.host", "ALL_SIDS")
        allowed, allow_src = self._allowed()
        mc = read_market_ctx(self.d, allowed)
        return {**mc, "strategies": list(mc["strategies"]) if mc["strategies"] is not None else None,
                "bagimli": list(bagimli), "tum_stratejiler": list(ALL_SIDS),
                "izin_listesi": list(allowed) if allowed is not None else None, "izin_kaynagi": allow_src,
                "not": "strategies null = izin listesindekiler + bağımlılar. Bağımlı strateji kapsam dışında "
                       "kalırsa sinyal üretmez (eksik veri sıfır sayılmaz) — kapatılabilir ama uyarı verilir."}

    def market_ctx_save(self, b, local):
        """Funding/OI bağlamı ayarını kaydeder (GERÇEK ayar). Yalnız yerelden; onay şart; kayda geçer.

        Bağımlı stratejiyi kapsam dışında bırakmak SERBESTTİR (karar kullanıcının) ama yanıtta ve günlükte uyarı
        döner: o strateji funding/OI eksik koduyla sinyal üretmez.
        """
        if not local:
            raise ApiError(403, "funding/OI bağlamı yalnız bu bilgisayardan (127.0.0.1) değiştirilebilir")
        if b.get("confirm") is not True:
            raise ApiError(400, "confirm:true gerekli")
        ALL_SIDS = _lazy("nmemobot.strategies.host", "ALL_SIDS")
        st = b.get("strategies")
        if st is not None:
            if not isinstance(st, list) or any(not isinstance(x, str) for x in st):
                raise ApiError(400, "strategies: strateji kodlarının listesi ya da null olmalı")
            bad = [x for x in st if x not in ALL_SIDS]
            if bad:
                raise ApiError(400, f"tanınmayan strateji: {', '.join(sorted(bad))}")
            st = sorted(set(st))
        m = b.get("max_symbols", 60)
        if not isinstance(m, int) or not 1 <= m <= 300:
            raise ApiError(400, "max_symbols 1-300 arası bir tam sayı olmalı")
        doc = {"enabled": bool(b.get("enabled", True)), "strategies": st, "max_symbols": m,
               "by": "KULLANICI:ui", "updated_at_ms": now_ms(),
               "note": "strategies null = izin listesindekiler + bağımlılar; bot 10 sn içinde uygular"}
        f = self.d / "settings" / "market_context.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, f)
        with open(f.parent / "market_context_history.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at_ms": doc["updated_at_ms"], "by": doc["by"], "new": doc}, ensure_ascii=False) + "\n")
        self._audit({"action": "market_context", "enabled": doc["enabled"], "strategies": st,
                     "max_symbols": m, "by": doc["by"], "local": local})
        return 200, self.market_ctx_get()

    def allowed_save(self, b, local):
        """Demo izin listesini kaydeder (GERÇEK ayar).  Yalnız yerelden; onay şart; her değişiklik kayda geçer.
        allowed: null = taşınmış stratejilerin hepsi.  Liste taşınmamış kod içeremez (sessizce çalışmayan izin olmaz)."""
        if not local:
            raise ApiError(403, "izin listesi yalnız bu bilgisayardan (127.0.0.1) değiştirilebilir")
        if b.get("confirm") is not True:
            raise ApiError(400, "confirm:true gerekli")
        ALL_SIDS = _lazy("nmemobot.strategies.host", "ALL_SIDS")
        a = b.get("allowed")
        if a is not None:
            if not isinstance(a, list) or any(not isinstance(x, str) for x in a):
                raise ApiError(400, "allowed: strateji kodlarının listesi ya da null olmalı")
            a = sorted(set(a))
            bad = [x for x in a if x not in ALL_SIDS]
            if bad:
                raise ApiError(400, f"taşınmamış strateji izin listesine giremez: {', '.join(bad)}")
        old, src = self._allowed()
        f = self.d / "settings" / "strategies_allowed.json"
        doc = {"allowed": a, "by": "KULLANICI:ui", "updated_at_ms": now_ms(),
               "note": "null = taşınmış stratejilerin hepsi; bot 10 sn içinde uygular"}
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, f)
        with open(f.parent / "strategies_allowed_history.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at_ms": doc["updated_at_ms"], "by": doc["by"], "from_source": src,
                                 "old": list(old) if old is not None else None, "new": a}, ensure_ascii=False) + "\n")
        self._jcache.pop(str(f), None)
        n = "taşınmış hepsi" if a is None else f"{len(a)} strateji"
        return {"ok": True, "allowed": a, "count": None if a is None else len(a),
                "note": f"Demo izin listesi: {n}. Bot 10 sn içinde uygular; emir için stratejinin ayrıca AÇIK olması gerekir."}

    def strategies(self, q):
        ALL_SIDS, GROUP_SIDS, NODE_SIDS, PORTED = _lazy("nmemobot.strategies.host", "ALL_SIDS", "GROUP_SIDS",
                                                        "NODE_SIDS", "PORTED")
        ss, err, p = self._sset()
        st = self._json(self.d / "status" / "strategies.json") or {}
        run = st.get("runners") or [] if (self._age_s(self.d / "status" / "strategies.json") or 1e9) < STALE_STATUS_S else []
        sigs, trades = self._signals(), self.closed_trades()
        ids = sorted(set(ss["strategies"]) | set(ALL_SIDS))          # S11 düğümde açılır: listede görünmeli
        gst = self._json(self.d / "status" / "groups.json") or {}
        for sid, v in (gst.get("services") or {}).items():          # S17/S19 GroupHost: tek "runner" satırı
            run = run + [{"strategy_id": sid, "symbol": f"{v.get('universe')} coin", "last_bar_open_ms": v.get("last_decision_t")}]
        return {"items": [self._strategy_item(sid, ss["strategies"].get(sid) or {}, sigs, trades, run) for sid in ids],
                "settings_version": ss.get("version") or (int(p.stat().st_mtime) if p.exists() else None),
                "settings_load_error": err, "adaptive_regime": None,
                "allowed": (lambda t: {"list": list(t[0]) if t[0] is not None else None, "source": t[1],
                                       "portable": list(ALL_SIDS), "needs_restart": list(NODE_SIDS) + list(GROUP_SIDS)})(self._allowed()),
                "host": {"running": bool(run), "not_running": st.get("not_running") or {}}}

    def strategy_detail(self, sid):
        roster = self.strategies({})
        it = next((x for x in roster["items"] if x["strategy_id"] == sid), None)
        if it is None:
            raise ApiError(404, f"bilinmeyen strateji: {sid}")
        sigs = (self._signals().get(sid) or [])[-20:]
        ex, _ = self.execution()
        opens = {p["symbol"]: p for p in (ex or {}).get("positions") or [] if p.get("strategy_id") == sid}
        hist = [r for r in self._tail(self.d / "settings" / "strategy_settings_history.jsonl", 500) if r.get("sid") == sid]
        return {**it, "open_positions": opens,
                "recent_signals": [{"symbol": s.get("s"), "direction": s.get("side") or s.get("direction") or s.get("kind"),
                                    "status": s.get("action") or s.get("kind") or "sinyal", "at_ms": s.get("bar_open_ms")}
                                   for s in reversed(sigs)],
                "recent_evaluations": [], "recent_actions": [],
                "diagnostics": self._funnel_of(sid),
                "config_history": {"status": "OK", "records": [{"at_ms": r.get("at_ms"), "changed_fields": r.get("changes"),
                                                                "by": r.get("by")} for r in reversed(hist)],
                                   "reason": "arayüzden yapılan değişiklikler"}}

    # ---- backtest
    def bt_config(self, q):
        GROUP_SIDS, NODE_SIDS, PORTED = _lazy("nmemobot.strategies.host", "GROUP_SIDS", "NODE_SIDS", "PORTED")

        def _bt_why(s: str) -> str | None:                            # backtest'te neden yok
            if s in PORTED or s in GROUP_SIDS:
                return None
            if s in NODE_SIDS:
                return "canlıya özel: 1 dakikalık evren akışı gerekir, backtest kataloğu 15 dakikalık"
            return "henüz taşınmadı"

        cat = self._catalog_dir()
        syms = sorted({p.name.split("-")[0] for p in (cat / "data" / "bar").glob("*")}) if cat and (cat / "data" / "bar").exists() else []
        ss, _, _ = self._sset()
        return {"exchange": "Binance USD-M", "label": "N5 · Nautilus BacktestEngine (canlıyla aynı kod)",
                "symbols": syms, "universe_verified": bool(syms), "max_symbols": 30,
                "catalog": str(cat) if cat else None,
                "strategies": [{"strategy_id": s, "name": s, "available": _bt_why(s) is None,
                                "unavailable_reason": _bt_why(s)}
                               for s in sorted(set(PORTED) | set(GROUP_SIDS) | set(NODE_SIDS) | set(ss["strategies"]))],
                "limits": {"earliest": "2020-01-01", "max_range_days": 1100, "capital": [100, 10_000_000],
                           "fee_bps": [0, 20], "slippage_bps": [0, 0]},
                "defaults_from_config": {"capital": 5000, "fee_bps": 5, "slippage_bps": 0},
                "unsupported": {"slippage_bps": "N5: kayma 1 tick sabit", "trailing_compare": "N5-03",
                                "proof_desk": "koşu seçeneği değil: /api/backtest/proof (varyant koşuları hariç)"},
                "disclaimer": "Geçmiş veriyle simülasyon; gelecekteki kârın göstergesi değildir. Kayma 1 tick varsayım."
                              + ("" if syms else " Katalog boş: hedef PC'de 'gecmis indir' + 'gecmis katalog' gerekli.")}

    def _catalog_dir(self):
        a = self.cfg.get("archive_dir")
        base = Path(a) if a else self.d / "archive"
        return base / "catalog"

    def _bt_dir(self) -> Path:
        return self.d / "reports" / "backtest"

    @staticmethod
    def _job_pid(d: Path, pid: int, mod: str) -> None:
        """Koşan işin PID'ini yaz: arayüz yeniden başlasa da işin yaşayıp yaşamadığı tahminle değil, bakarak bilinsin."""
        try:
            (Path(d) / "_ui_pid.json").write_text(json.dumps({"pid": pid, "mod": mod, "at_ms": now_ms()}),
                                                  encoding="utf-8")
        except OSError:
            pass                                      # PID yazılamazsa durum eski yoldan (yaş) değerlendirilir

    def _job_alive(self, d: Path, mod: str) -> bool | None:
        """True/False: süreç yaşıyor/ölmüş. None: bilinmiyor (PID dosyası yok ya da okunamadı)."""
        v = self._json(Path(d) / "_ui_pid.json")
        pid = (v or {}).get("pid")
        if not pid or (v or {}).get("mod") != mod:
            return None
        try:                                          # PID geri dönüşümüne karşı komut satırını da doğrula
            cl = Path(f"/proc/{int(pid)}/cmdline").read_bytes()
        except (OSError, ValueError):
            return False if sys.platform != "win32" else None
        return mod.encode() in cl

    def bt_status(self, q):
        v = self._json(self._bt_dir() / "_ui_status.json")
        if not v:
            return {"state": "IDLE", "progress": None, "message": "boşta"}
        if v.get("state") in ("QUEUED", "LOADING_DATA", "RUNNING"):
            alive = self._job_alive(self._bt_dir(), "bt_job")
            if alive is False:
                return {**v, "state": "ERROR", "error": "iş yarıda kaldı (süreç artık çalışmıyor)"}
            if alive is None and self.bt_proc is None and \
                    (self._age_s(self._bt_dir() / "_ui_status.json") or 0) > 6 * 3600:
                return {**v, "state": "ERROR", "error": "iş yarıda kalmış (UI yeniden başlatıldı)"}
        return v

    def bt_proof(self, q):
        """Kanıt Masası karnesi: koşmuş bir backtest raporunun KENDİ işlemlerine saldırı (koşu tekrarlanmaz)."""
        rid, sid = str(q.get("id") or ""), str(q.get("strategy") or "")
        if not rid or not sid:
            raise ApiError(400, "id ve strategy gerekli")
        f = next((x for x in self._bt_dir().glob(f"*{rid}*.json") if "_trades_" not in x.name), None) \
            if self._bt_dir().exists() else None
        rep = self._json(f) if f else None
        if not rep:
            raise ApiError(404, "backtest raporu bulunamadı")
        try:
            karne = _lazy("nmemobot.research.proof", "karne")
            tf = ((rep.get("by_strategy") or {}).get(sid) or {}).get("timeframe")
            n = int(rep.get("n_trials") or 1)        # optimizasyon raporuysa denenen varyant sayısı DSR'ı sertleştirir
            return {**karne(rep, sid, denenen_varyant=n, tf=tf), "report_id": rid, "report_file": f.name}
        except ApiError:
            raise
        except Exception as e:                       # noqa: BLE001
            raise ApiError(500, f"karne hesaplanamadı: {type(e).__name__}") from e

    def bt_list(self, q):
        out = []
        for f in sorted(self._bt_dir().glob("backtest_*.json")) if self._bt_dir().exists() else []:
            if re.search(r"_trades_\d+\.jsonl", f.name):
                continue
            r = self._json(f)
            if not isinstance(r, dict):
                continue
            out.append(self._bt_summary(f.stem, r))
        return out

    def _bt_summary(self, rid, r):
        sp = r.get("spec") or {}
        cap = sp.get("balance_usdt")
        by = r.get("by_strategy") or {}
        gw = sum(b.get("gross_win") or 0 for b in by.values())
        gl = sum(b.get("gross_loss") or 0 for b in by.values())
        m = {"trades": r.get("trades"), "net_pnl_usdt": r.get("net_usdt"),
             "net_return_pct": round(r["net_usdt"] / cap * 100, 4) if cap and r.get("net_usdt") is not None else None,
             "profit_factor": round(gw / gl, 4) if gl else None, "max_drawdown_pct": r.get("max_drawdown_pct_closed"),
             "win_rate_pct": round(sum(b.get("wins") or 0 for b in by.values()) / r["trades"] * 100, 2) if r.get("trades") else None,
             "avg_trade_usdt": round(r["net_usdt"] / r["trades"], 4) if r.get("trades") else None,
             "expectancy_r": None, "fees_usdt": None, "funding_usdt": None, "funding_complete": bool(sp.get("funding")),
             "slippage_effect_usdt": None}
        try:
            created = int(datetime.strptime(rid.split("_")[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)
        except (IndexError, ValueError):
            created = None
        return {"id": rid, "created_ms": created, "capital": cap, "integrity_status": "OK" if not r.get("error") else "ERROR",
                "params": {"symbols": r.get("symbols_used") or sp.get("symbols") or [], "strategies": r.get("strategies") or [],
                           "start": sp.get("start"), "end": sp.get("end"), "capital": cap,
                           "include_fees": True, "fee_bps": round(float(sp.get("taker_fee") or 0) * 1e4, 2),
                           "include_slippage": False, "slippage_bps": 0, "include_funding": bool(sp.get("funding"))},
                "portfolio": {**m, "metrics": m, "integrity": [{"ok": False, "detail": f"atlanan sembol: {s}"}
                                                               for s in r.get("symbols_skipped") or []]}}

    def bt_result(self, q):
        rid = q.get("id") or ""
        if not re.fullmatch(r"backtest_[0-9TZ]+", rid):
            raise ApiError(400, "kimlik geçersiz")
        r = self._json(self._bt_dir() / f"{rid}.json")
        if not isinstance(r, dict):
            raise ApiError(404, "sonuç yok")
        s = self._bt_summary(rid, r)
        singles = {sid: {"metrics": {"trades": b.get("trades"), "win_rate_pct": (b.get("win_rate") or 0) * 100 if b.get("win_rate") is not None else None,
                                     "net_pnl_usdt": b.get("net"), "profit_factor": b.get("profit_factor"), "expectancy_r": None}}
                   for sid, b in (r.get("by_strategy") or {}).items()}
        return {**s, "singles": singles, "strategy_names": {}, "disclaimer": r.get("note"),
                "assumptions": {"risk_rejections": r.get("risk_rejections"), "end_balance_usdt": r.get("end_balance_usdt")},
                "not_included": ["kayma bps (1 tick sabit)", "trailing karşılaştırması (N5-03)", "Kanıt Masası (VAL)"],
                "scores": r.get("scores"), "funding_slices": r.get("funding_slices"),
                "signal_funnel": r.get("signal_funnel")}

    # ---- ayarlar (okuma)
    def _guards_view(self):
        from nmemobot.risk.guards import DEFAULTS, read_file
        s, err = read_file(str(self.d / "settings" / "entry_guards.json"))
        return {"settings": {**DEFAULTS, **(s or {})}, "error": err, "defaults": DEFAULTS,
                "file": (self.d / "settings" / "entry_guards.json").exists()}

    def entry_guards(self, q):
        return self._guards_view()

    def trailing(self, q):
        from nmemobot.risk.trailing import GENERAL_FIELDS, TrailingSettings
        ts = TrailingSettings(path=str(self.d / "settings" / "trailing_stop.json"))
        return {**ts.snapshot(), "fields": GENERAL_FIELDS}

    def _modes(self):
        load_modes = _lazy("nmemobot.execution.core", "load_modes")
        try:
            return load_modes(self.d / "settings" / "execution_modes.json")
        except (ValueError, OSError) as e:
            return {"error": str(e)}

    def modes(self, q):
        MODES = _lazy("nmemobot.execution.core", "MODES")
        return {"modes": self._modes(), "choices": {k: list(v) for k, v in MODES.items()}}

    def system(self, q):
        """UI-18: bilgisayar kullanımı (psutil; GPU nvidia-smi varsa).  Ölçülemeyen None."""
        out = {"cpu_pct": None, "ram_pct": None, "disk_pct": None, "gpu_pct": None, "at_ms": now_ms()}
        try:
            import psutil
            out["cpu_pct"] = psutil.cpu_percent(interval=0.2)
            out["ram_pct"] = psutil.virtual_memory().percent
            out["disk_pct"] = psutil.disk_usage(str(self.d.resolve().anchor or "/")).percent
        except Exception:  # noqa: BLE001
            pass
        now = time.time()
        if now - getattr(self, "_gpu_t", 0) > 30:
            self._gpu_t, self._gpu = now, None
            try:
                r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True, timeout=3)
                if r.returncode == 0 and r.stdout.strip():
                    self._gpu = float(r.stdout.strip().splitlines()[0])
            except (OSError, ValueError, subprocess.SubprocessError):
                self._gpu = None
        out["gpu_pct"] = self._gpu
        return out

    # ---- UI-11 Veri ekranı
    def data_market(self, q):
        """Evren, abonelik, coin başı kalite, K1, defter özellikleri (son mum), likidasyon (bugün)."""
        feeds = [f for f in self.feeds() if not f["_stale"]]
        rows = []
        for f in feeds:
            for sname, v in (f.get("symbols") or {}).items():
                ba = v.get("bid_ask") or [None, None]
                rows.append({"symbol": sname, "shard": f.get("_file"), "stale": v.get("stale"),
                             "quality": "STALE" if v.get("stale") else ("OK" if v.get("last_bar_close") else "WARMUP"),
                             "mark": v.get("mark"), "bid": ba[0] if len(ba) > 0 else None, "ask": ba[1] if len(ba) > 1 else None,
                             "funding_rate": v.get("funding_rate"), "basis_bps": v.get("basis_bps"),
                             "quote_age_s": v.get("quote_age_s"), "mark_age_s": v.get("mark_age_s"),
                             "book_age_s": v.get("book_age_s"), "agg_gaps": v.get("agg_gaps"),
                             "missing_trades": v.get("missing_trades"), "last_bar_close": v.get("last_bar_close")})
        rows.sort(key=lambda r: r["symbol"])
        book = {}
        fd = self.d / "market" / "features"
        for fp in sorted(fd.glob("book_*.jsonl"))[-8:] if fd.exists() else []:
            for r in self._tail(fp, 600):
                if r.get("s"):
                    book[r["s"]] = r
        liq, liq_tot = {}, {"events": 0, "notional_usdt": 0.0}
        lp = self.d / "market" / f"liquidations_{datetime.now(timezone.utc):%Y%m%d}.jsonl"
        for r in self._tail(lp, 20000):
            b = liq.setdefault(r.get("symbol"), {"events": 0, "notional_usdt": 0.0, "buy": 0, "sell": 0})
            b["events"] += 1
            b["notional_usdt"] = round(b["notional_usdt"] + float(r.get("notional_usdt") or 0), 2)
            b["buy" if r.get("side") == "BUY" else "sell"] += 1
            liq_tot["events"] += 1
            liq_tot["notional_usdt"] = round(liq_tot["notional_usdt"] + float(r.get("notional_usdt") or 0), 2)
        k1 = self._json(self.d / "status" / "k1.json")
        return {"available": bool(feeds), "note": None if feeds else "bot çalışmıyor (güncel durum dosyası yok)",
                "scan": self.scan({}), "pipeline": self.pipeline({}),
                "shards": [{"file": f.get("_file"), "age_s": round(f["_age_s"] or 0, 1), "universe": f.get("universe"),
                            "clock_offset_ms": f.get("clock_offset_ms"), "loop_lag_ms": f.get("loop_lag_last_ms"),
                            "resources": f.get("resources"), "recon_match_pct": f.get("recon_match_pct"),
                            "pending_gaps": f.get("pending_gaps"), "uptime_s": f.get("uptime_s")} for f in feeds],
                "symbols": rows, "k1": k1, "book": book,
                "liquidations": {"by_symbol": liq, "total": liq_tot, "file": lp.name if lp.exists() else None,
                                 "note": "Binance sembol başı 1 sn'de son likidasyonu yayınlar (alt sınır)"}}

    # ---- UI-15 yedek
    def backup_status(self, q):
        bd = self.cfg.get("backup_dir")
        st = self._json(self.d / "bekci_state.json") or {}
        out = {"configured": bool(bd), "dest": str(Path(bd) / "logs") if bd else None,
               "last_backup_ms": int(st["last_backup_s"] * 1000) if st.get("last_backup_s") else None,
               "schedule": "bekçi: açılışta ve 24 saatte bir (N0-07)", "files": None, "size_mb": None, "free_gb": None,
               "last_file_ms": None, "scope": "data/logs + bekçi kayıtları (anahtar deposu yedeklenmez)"}
        if bd:
            dest = Path(bd) / "logs"
            try:
                import shutil
                out["free_gb"] = round(shutil.disk_usage(Path(bd).anchor or bd).free / 2**30, 1)
            except OSError:
                out["error"] = "yedek sürücüsü bağlı değil"
            if dest.exists():
                fs = [f for f in dest.rglob("*") if f.is_file()]
                out["files"] = len(fs)
                out["size_mb"] = round(sum(f.stat().st_size for f in fs) / 2**20, 1)
                out["last_file_ms"] = int(max((f.stat().st_mtime for f in fs), default=0) * 1000) or None
        return out

    def backup_run(self, b, local):
        from types import SimpleNamespace
        from nmemobot.core.backup import backup_logs
        if not self.cfg.get("backup_dir"):
            raise ApiError(409, "paths.backup_dir ayarlı değil (config.local.yaml)")
        paths = SimpleNamespace(backup_dir=Path(self.cfg["backup_dir"]), data_dir=self.d,
                                log_dir=Path(self.cfg.get("log_dir") or self.d / "logs"))
        r = backup_logs(SimpleNamespace(paths=paths))
        self._audit({"action": "backup", "result": {k: v for k, v in r.items() if k != "failed"}, "local": local})
        return r

    # ================================================================== YAZMA
    def binance_save(self, b, local):
        """UI-09: Demo anahtarı (yalnız bu bilgisayardan; DPAPI).  Anahtar yanıtta ya da kayıtta yer almaz."""
        if not local:
            raise ApiError(403, "anahtar yalnız bu bilgisayardan (127.0.0.1) girilir")
        k, sec = str(b.get("api_key") or "").strip(), str(b.get("api_secret") or "").strip()
        if len(k) < 16 or len(sec) < 16:
            raise ApiError(400, "anahtar/gizli anahtar eksik")
        from nmemobot.core.secret_store import SecretStore, SecretStoreError
        try:
            info = SecretStore(str(self.cfg.get("secrets_dir") or (self.d / "secrets"))).save("DEMO", k, sec)
        except SecretStoreError as e:
            raise ApiError(409, str(e)) from None
        self._audit({"action": "binance_key_saved", "masked": info.get("masked_key"), "local": local})
        return {"ok": True, "masked": info.get("masked_key"), "note": "bot yeniden başlatılınca kullanılır"}

    # ======================================================= Uzun veri işleri (geçmiş indirme, katalog) — UI'dan
    # Bu işler systemd kullanıcı servisidir (uzun sürer, bot güncellemesinden etkilenmez). Başlatma/durdurma
    # tools/wsl/is.sh üzerinden yapılır: çakışma kontrolleri orada, ikinci bir iş başlatıcı kurulmaz.
    DATA_JOBS = {"gecmis": {"unit": "nmemobot-gecmis", "label": "Geçmiş veri indirme",
                            "note": "Binance Public Data; kaldığı yerden devam eder"},
                 "katalog": {"unit": "nmemobot-katalog", "label": "Katalog kurulumu",
                             "note": "indirilen zip'lerden Parquet kataloğu; backtest bunu okur"}}

    def _unit_active(self, unit: str) -> bool | None:
        """systemd birimi koşuyor mu. None: bu kurulumda systemd yok (Windows) ya da sorulamadı."""
        if sys.platform == "win32":
            return None
        try:
            r = subprocess.run(["systemctl", "--user", "is-active", f"{unit}.service"],
                               capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout.strip() == "active"

    def _log_tail(self, name: str, n: int = 12) -> list[str]:
        f = self.d / "logs" / f"{name}.log"
        try:
            return [x.rstrip() for x in f.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]]
        except OSError:
            return []

    def data_jobs(self, q):
        """Geçmiş indirme ve katalog işlerinin durumu: koşuyor mu, günlüğün sonu, son özet."""
        out = {}
        for k, m in self.DATA_JOBS.items():
            act = self._unit_active(m["unit"])
            out[k] = {"label": m["label"], "note": m["note"], "unit": m["unit"],
                      "state": "UNKNOWN" if act is None else ("RUNNING" if act else "IDLE"),
                      "log_tail": self._log_tail(k)}
            if act is None:
                out[k]["why"] = "systemd kullanıcı servisi bu kurulumda sorulamadı"
        man = self.d / "archive" / "manifest.jsonl"
        try:                                              # indirme ilerlemesi: dosya sayısı ve son kayıt
            lines = man.read_text(encoding="utf-8", errors="replace").splitlines()
            out["gecmis"]["files"] = len(lines)
            out["gecmis"]["last"] = json.loads(lines[-1]) if lines else None
        except (OSError, ValueError):
            out["gecmis"]["files"] = None                 # eksik veri sıfır sayılmaz
        return out

    def data_jobs_start(self, b, local):
        """Veri işini başlatır (GERÇEK). Yalnız yerelden, onayla; serbest komut yok — yalnız tanımlı iki iş."""
        if not local:
            raise ApiError(403, "veri işleri yalnız bu bilgisayardan (127.0.0.1) başlatılabilir")
        if b.get("confirm") is not True:
            raise ApiError(400, "confirm:true gerekli")
        job = str(b.get("job") or "")
        if job not in self.DATA_JOBS:
            raise ApiError(400, f"iş bilinmiyor: {', '.join(self.DATA_JOBS)}")
        if self._unit_active(self.DATA_JOBS[job]["unit"]):
            raise ApiError(409, f"{self.DATA_JOBS[job]['label']} zaten koşuyor")
        root = self.cfg.get("repo_root")
        if not root:
            raise ApiError(503, "depo kökü bilinmiyor: iş arayüzden başlatılamıyor")
        try:
            r = subprocess.run(["bash", "tools/wsl/is.sh", job], cwd=root, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            raise ApiError(503, f"iş başlatılamadı: {type(e).__name__}") from e
        ok = r.returncode == 0
        self._audit({"action": "data_job_start", "job": job, "rc": r.returncode, "local": local})
        if not ok:
            raise ApiError(409, (r.stdout.strip() or r.stderr.strip() or "iş başlatılamadı").splitlines()[0])
        return {"ok": True, "job": job, "message": r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "başladı"}

    def data_jobs_stop(self, b, local):
        """Veri işini durdurur (GERÇEK). İndirme kaldığı yerden devam eder; katalog baştan başlar."""
        if not local:
            raise ApiError(403, "veri işleri yalnız bu bilgisayardan (127.0.0.1) durdurulabilir")
        if b.get("confirm") is not True:
            raise ApiError(400, "confirm:true gerekli")
        job = str(b.get("job") or "")
        if job not in self.DATA_JOBS:
            raise ApiError(400, f"iş bilinmiyor: {', '.join(self.DATA_JOBS)}")
        try:
            r = subprocess.run(["systemctl", "--user", "stop", f"{self.DATA_JOBS[job]['unit']}.service"],
                               capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            raise ApiError(503, f"iş durdurulamadı: {type(e).__name__}") from e
        self._audit({"action": "data_job_stop", "job": job, "rc": r.returncode, "local": local})
        if r.returncode != 0:
            raise ApiError(409, (r.stderr.strip() or "iş durdurulamadı").splitlines()[0])
        return {"ok": True, "job": job, "message": f"{self.DATA_JOBS[job]['label']} durduruldu"}

    def _audit(self, rec: dict) -> None:
        p = self.d / "ui" / "audit.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at_ms": now_ms(), **rec}, ensure_ascii=False) + "\n")

    def kill_switch(self, b, local):
        by, note = str(b.get("by") or "").strip(), str(b.get("note") or "").strip()
        if not by or not note:
            raise ApiError(400, "operatör adı ve not zorunlu")
        cd = self.d / "control"
        cd.mkdir(parents=True, exist_ok=True)
        f = cd / "kill.flag"
        if b.get("on"):
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "reason": f"KULLANICI:{by}",
                                       "by": by, "note": note}, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, f)
        elif f.exists():
            f.unlink()
        self._audit({"action": "kill_switch", "on": bool(b.get("on")), "by": by, "note": note, "local": local})
        return {"ok": True, "kill_switch": f.exists()}

    def close_position(self, b, local):
        request_close = _lazy("nmemobot.execution.core", "request_close")
        if b.get("confirm") is not True:
            raise ApiError(400, "confirm:true gerekli")
        pid, sym = b.get("position_id"), b.get("symbol")
        if not sym:
            ex, why = self.execution()
            if ex is None:
                raise ApiError(409, why)
            p = next((x for x in ex.get("positions") or [] if x["position_id"] == pid), None)
            if p is None:
                raise ApiError(404, "açık pozisyon bulunamadı (kapanmış olabilir)")
            sym = p["symbol"]
        sym = str(sym).upper()
        if sym not in ("ALL",) and not re.fullmatch(r"[A-Z0-9]{2,20}", sym):
            raise ApiError(400, "sembol geçersiz")
        f = request_close(self.d / "control", None if sym == "ALL" else sym)
        self._audit({"action": "close", "symbol": sym, "position_id": pid, "local": local})
        return {"ok": True, "request": f.name, "note": "bot 2 sn içinde uygular (reduce-only market)"}

    def reset_lock(self, b, local):
        write_request = _lazy("nmemobot.execution.core", "write_request")
        if not local:
            raise ApiError(403, "düşüş kilidi yalnız bu bilgisayardan açılır (127.0.0.1)")
        if b.get("confirm") is not True or not str(b.get("note") or "").strip():
            raise ApiError(400, "confirm:true ve inceleme notu zorunlu")
        st = (self.execution()[0] or {}).get("risk_state") or self._json(self.d / "risk" / "state.json") or {}
        if not st.get("dd_lock"):
            raise ApiError(409, "etkin düşüş kilidi yok")
        f = write_request(self.d / "control", "risk", "reset", {"by": "KULLANICI:ui", "note": b["note"]})
        self._audit({"action": "reset_lock", "note": b["note"], "local": local})
        return {"ok": True, "request": f.name}

    def _limit_changes(self, b):
        from nmemobot.risk.limits import FIELDS, LimitsError, validate
        if (b.get("env") or ENV).upper() != ENV:
            raise ApiError(409, "LIVE kilitli: yalnız BINANCE_DEMO limitleri düzenlenir", reason_code="LIVE_LOCKED")
        lim, _, lerr = self._limits()
        if lim is None:
            raise ApiError(409, f"mevcut risk dosyası bozuk: {lerr}")
        ch = {k: b[k] for k in FIELDS if k in b and b[k] is not None}
        new = dict(lim)
        try:
            for k, v in ch.items():
                new[k] = FIELDS[k][1](float(v)) if FIELDS[k][1] is int else float(v)
        except (TypeError, ValueError):
            raise ApiError(400, "sayı olmayan değer") from None
        errs = validate(new)
        if errs:
            raise ApiError(400, "; ".join(errs), errors=errs)
        changes = [{"field": k, "label": FIELDS[k][0], "old": lim[k], "new": new[k],
                    "direction": "INCREASE" if new[k] > lim[k] else "DECREASE"} for k in ch if new[k] != lim[k]]
        return ch, changes, LimitsError

    def limits_preview(self, b, local):
        _, changes, _ = self._limit_changes(b)
        notes = ["Değişiklik bugünkü sayacı ya da tetiklenmiş kilidi sıfırlamaz.",
                 "Bot yeni değeri 2 sn içinde kullanır; açık pozisyonlar etkilenmez."]
        return {"changes": changes, "increase": any(c["direction"] == "INCREASE" for c in changes),
                "effect": {"notes": notes}}

    def risk_policy(self, q):
        """RISK genişletilmiş politika: ayar + geçmiş (dosya) + canlı durum/ölçüm (execution.json; yoksa durum dosyası)."""
        from nmemobot.risk import policy_ext as P
        s, meta, err = P.read(self.d / "settings" / "risk_policy.json")
        ex, why = self.execution()
        live = (ex or {}).get("risk_policy")
        st = self._json(self.d / "risk" / "policy_state.json")
        return {"settings": s, "error": err, "version": (meta or {}).get("version"), "by": (meta or {}).get("by"),
                "updated_at_ms": (meta or {}).get("updated_at_ms"), "history": ((meta or {}).get("history") or [])[-30:],
                "fields": {k: {"label": v[0], "type": "int" if v[1] is int else "float", "min": v[2], "max": v[3],
                               "nullable": v[4]} for k, v in P.FIELDS.items()},
                "modes": list(P.MODES), "live": live, "live_why": None if live else (why or "bot durum dosyasında politika yok"),
                "state_file": st,
                "method": "VaR/ES: 15m kapanışlarla tarihsel simülasyon (açık pozisyonlar + aday), √96 ile 1 güne ölçek; "
                          "korelasyon: 15m log getirileri Pearson; eksik mum = UNRATED (ON'da giriş engellenir)"}

    # ---- RISK gölge ölçümleri (risk/shadow.py; RISK-001/004/006) — karar yolu okumaz, varsayılan KAPALI
    def risk_shadow_runner(self):
        with self._lock:
            if getattr(self, "_rshadow", None) is None:
                from nmemobot.risk.shadow import RiskShadow
                self._rshadow = RiskShadow(self.d, self)
            return self._rshadow

    def risk_shadow(self, q):
        from nmemobot.risk.shadow import read_settings
        st = read_settings(self.d)
        out = {"settings": {"enabled": st["enabled"]}, "by": st["by"], "updated_at_ms": st["updated_at_ms"],
               "history": st["history"][-20:], "latest": {}, "error": None,
               "note": "GÖLGE: emir, risk motoru ve genişletilmiş politika bu ölçümleri okumaz"}
        try:                                      # ölçüm motoru yüklenemese de ayar ve geçmiş görünsün
            r = self.risk_shadow_runner()
            out["latest"], out["error"] = r.latest(), r.last_error
        except Exception as e:                    # noqa: BLE001
            out["error"] = f"ölçüm modülü yüklenemedi: {type(e).__name__}"
        return out

    def risk_shadow_save(self, b, local):
        from nmemobot.risk.shadow import save_settings
        out = {"ok": True}
        if "enabled" in b:
            if not isinstance(b["enabled"], bool):
                raise ApiError(400, "enabled true/false olmalı")
            save_settings(self.d, b["enabled"], by="KULLANICI:ui" + ("" if local else ":uzak"))
            out["enabled"] = b["enabled"]
        if b.get("run") is True:
            out["run"] = self.risk_shadow_runner().run_once(force=True)
        if len(out) == 1:
            raise ApiError(400, "enabled ya da run:true gerekli")
        self._audit({"action": "risk_shadow", "enabled": out.get("enabled"), "run": bool(out.get("run")), "local": local})
        return out

    def risk_policy_save(self, b, local):
        from nmemobot.risk import policy_ext as P
        ch = {k: b["settings"][k] for k in P.DEFAULTS if isinstance(b.get("settings"), dict) and k in b["settings"]}
        if not ch:
            raise ApiError(400, "settings boş")
        cur, _m, _e = P.read(self.d / "settings" / "risk_policy.json")
        try:
            pv = P.diff(cur, {**cur, **ch})
            if any(c["direction"] == "INCREASE" for c in pv) and (b.get("confirm") is not True or not str(b.get("note") or "").strip()):
                raise ApiError(400, "gevşetme (artış / ON'dan çıkış / kuralı kapatma) için confirm:true ve not zorunlu")
            r = P.save(self.d / "settings" / "risk_policy.json", ch, by="KULLANICI:ui" + ("" if local else ":uzak"),
                       note=str(b.get("note") or ""))
        except P.PolicyError as e:
            raise ApiError(400, str(e)) from None
        self._audit({"action": "risk_policy", "changes": r["changes"], "local": local})
        return {"ok": True, **r}

    def limits_save(self, b, local):
        from nmemobot.risk.limits import set_limits
        ch, changes, LimitsError = self._limit_changes(b)
        if not changes:
            return {"ok": True, "changes": []}
        inc = any(c["direction"] == "INCREASE" for c in changes)
        if inc and (b.get("confirm") is not True or not str(b.get("note") or "").strip()):
            raise ApiError(400, "artış için confirm:true ve not zorunlu")
        try:
            eff = set_limits(self.d / "settings" / "risk_limits.json", {c["field"]: c["new"] for c in changes},
                             by="KULLANICI:ui" + ("" if local else ":uzak"), note=str(b.get("note") or ""))
        except LimitsError as e:
            raise ApiError(400, str(e)) from None
        self._audit({"action": "limits", "changes": changes, "local": local})
        return {"ok": True, "effective": eff, "changes": changes}

    def _token_path(self) -> Path:
        return self.d / ".durdur_token"

    def ensure_token(self) -> Path:
        p = self._token_path()
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(secrets.token_urlsafe(18), encoding="utf-8")
        return p

    def shutdown(self, b, local):
        tok = str(b.get("token") or "")
        p = self._token_path()
        if not p.exists() or not tok or not hmac.compare_digest(tok.strip(), p.read_text(encoding="utf-8").strip()):
            raise ApiError(403, "durdurma anahtarı yanlış (data/.durdur_token)")
        cd = self.d / "control"
        cd.mkdir(parents=True, exist_ok=True)
        (cd / "durdur.flag").write_text("KULLANICI", encoding="utf-8")
        self._audit({"action": "shutdown", "local": local})
        return {"ok": True, "note": "bot 2 sn içinde temiz kapanır; bekçi de kapanır (KULLANICI)"}

    def restart(self, b, local):
        """Botu yeniden başlatır: bot temiz kapanır, BEKÇİ AÇIK KALIR ve botu ~20 sn içinde yeniden açar.
        Durdurmadan farkı: arayüz ayakta kalır, anahtar istemez. Açık pozisyonlar ve borsadaki emirler kapanmaz."""
        if not local:
            raise ApiError(403, "yeniden başlatma yalnız bu bilgisayardan (127.0.0.1)")
        if b.get("confirm") is not True:
            raise ApiError(400, "confirm:true gerekli")
        cd = self.d / "control"
        cd.mkdir(parents=True, exist_ok=True)
        (cd / "durdur.flag").write_text("YENIDEN", encoding="utf-8")       # supervisor.USER_RESTART
        self._audit({"action": "restart", "by": str(b.get("by") or "")[:60], "local": local})
        return {"ok": True, "note": "bot temiz kapanıp yeniden açılıyor (~20 sn); açık pozisyonlar ve emirler kapanmaz"}

    BEKCI_UNIT = "nmemobot-bekci"

    def start_bot(self, b, local):
        """Botu başlatır (arayüz kendi servisinde koşarken bot kapalı olabilir). Yalnız yerel + onay.
        Zaten koşuyorsa hiçbir şey yapmaz; arayüz bekçiyi başlatır, bekçi botu ve parçaları açar (~20 sn)."""
        if not local:
            raise ApiError(403, "bot yalnız bu bilgisayardan (127.0.0.1) başlatılabilir")
        if b.get("confirm") is not True:
            raise ApiError(400, "confirm:true gerekli")
        if sys.platform == "win32":
            raise ApiError(503, "bu kurulumda arayüzden başlatma yok: scripts\\N_MEMOBOT_WSL_BASLAT.bat")
        if self._unit_active(self.BEKCI_UNIT):
            raise ApiError(409, "bekçi zaten koşuyor")
        (self.d / "control" / "durdur.flag").unlink(missing_ok=True)    # eski durdurma bayrağı kalmışsa temizle
        try:
            r = subprocess.run(["systemctl", "--user", "start", f"{self.BEKCI_UNIT}.service"],
                               capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            raise ApiError(503, f"başlatılamadı: {type(e).__name__}") from e
        self._audit({"action": "start_bot", "by": str(b.get("by") or "")[:60], "rc": r.returncode, "local": local})
        if r.returncode != 0:
            raise ApiError(409, (r.stderr.strip() or "başlatılamadı").splitlines()[0])
        return {"ok": True, "note": "bekçi başlatıldı; bot ve veri parçaları ~20 sn içinde açılır"}

    def diagnostic(self, q):
        """Tanı paketi (salt okuma, arındırılmış). Hiçbir yere gönderilmez; kullanıcı kopyalar ya da indirir."""
        saat = max(1, min(720, int(q.get("hours") or 24)))
        try:
            topla, metin = _lazy("nmemobot.reports.diagnostic", "topla", "metin")
            paket = topla(self.d, saat=saat)
            return {"paket": paket, "metin": metin(paket)}
        except Exception as e:                      # noqa: BLE001
            raise ApiError(500, f"tanı paketi hazırlanamadı: {type(e).__name__}") from e

    def strategy_perf(self, q):
        """Strateji performans kartları: her ayar sürümü ayrı grup (salt okuma)."""
        try:
            kartlar = _lazy("nmemobot.reports.strategy_perf", "kartlar")
            sk = (self._json(self.d / "coordinator" / "scorebook.json") or {})
            return kartlar(self.d, self.closed_trades(), skorlar={k: v for k, v in sk.items() if k != "_meta"})
        except Exception as e:                      # noqa: BLE001
            return {"sema": "strateji_performansi-1", "stratejiler": {},
                    "hata": f"kartlar hesaplanamadı: {type(e).__name__}"}

    def protection_latency(self, q):
        """Koruma gecikmesi: giriş dolumundan aktif stopa (salt okuma). Kontrol sayfasında gösterilir."""
        gun = max(1, min(90, int(q.get("days") or 7)))
        try:
            olc = _lazy("nmemobot.reports.protection_latency", "olc")
            return olc(self.d, gun=gun)
        except Exception as e:                      # noqa: BLE001
            return {"durum": "UNRATED", "neden": f"ölçülemedi: {type(e).__name__}"}

    def bot_state(self, q):
        """Arayüz bot kapalıyken de açık olduğu için: bekçi koşuyor mu, bot ne durumda, durdurma bayrağı var mı."""
        act = self._unit_active(self.BEKCI_UNIT)
        flag = None
        try:
            flag = (self.d / "control" / "durdur.flag").read_text(encoding="utf-8").strip() or None
        except OSError:
            pass
        return {"bekci": "UNKNOWN" if act is None else ("RUNNING" if act else "STOPPED"),
                "stop_flag": flag, "can_start": act is False and sys.platform != "win32",
                "ui_own_service": bool(self._unit_active("nmemobot-ui")),
                "note": ("arayüz kendi servisinde koşuyor: bot kapalıyken de bu ekran açık kalır"
                         if self._unit_active("nmemobot-ui") else
                         "arayüzü bekçi açıyor: bot durdurulunca bu ekran da kapanır")}

    def _save_sset(self, ss: dict, p: Path, sid: str, changes: dict, by: str) -> None:
        ss = dict(ss)
        ss["version"] = int(ss.get("version") or 0) + 1
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(ss, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
        with open(p.parent / "strategy_settings_history.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at_ms": now_ms(), "sid": sid, "changes": changes, "by": by,
                                 "version": ss["version"]}, ensure_ascii=False) + "\n")
        self._jcache.pop(str(p), None)

    def strategy_active(self, sid, b):
        ss, err, p = self._sset()
        if err and p.exists():
            raise ApiError(409, err)
        if sid not in ss["strategies"]:
            raise ApiError(404, f"ayar dosyasında yok: {sid}")
        on = bool(b.get("active"))
        ss = json.loads(json.dumps(ss))
        old = bool(ss["strategies"][sid].get("active"))
        ss["strategies"][sid]["active"] = on
        self._save_sset(ss, p, sid, {"active": [old, on]}, "KULLANICI:ui")
        return {"ok": True, "active": on, "note": "bot 10 sn içinde uygular (yalnız taşınmış + izin listesindekiler çalışır)"}

    def strategies_bulk(self, b, local):
        if b.get("confirm") is not True:
            raise ApiError(400, "confirm:true gerekli")
        ss, err, p = self._sset()
        if err:
            raise ApiError(409, err)
        on = bool(b.get("active"))
        ss = json.loads(json.dumps(ss))
        changed = []
        for sid, c in ss["strategies"].items():
            if on and sid[:3] in RESEARCH:
                continue
            if bool(c.get("active")) != on:
                c["active"] = on
                changed.append(sid)
        if changed:
            self._save_sset(ss, p, "*", {"active": on, "strategies": changed}, "KULLANICI:ui")
        return {"ok": True, "note": f"{len(changed)} strateji {'aktif' if on else 'pasif'}"}

    def strategy_settings(self, sid, b):
        TIMEFRAMES = _lazy("nmemobot.strategies.host", "TIMEFRAMES")
        ss, err, p = self._sset()
        if err and p.exists():
            raise ApiError(409, err)
        if sid not in ss["strategies"]:
            raise ApiError(404, f"ayar dosyasında yok: {sid}")
        ss = json.loads(json.dumps(ss))
        cur = ss["strategies"][sid]
        errs, ch = [], {}
        if "timeframe" in b and b["timeframe"] != cur.get("timeframe", "15m"):
            if b["timeframe"] not in TIMEFRAMES:
                errs.append(f"zaman dilimi {b['timeframe']} desteklenmiyor ({', '.join(TIMEFRAMES)})")
            else:
                ch["timeframe"] = [cur.get("timeframe"), b["timeframe"]]
                cur["timeframe"] = b["timeframe"]
        if "symbols" in b:
            syms = [str(s).strip().upper() for s in b["symbols"] or [] if str(s).strip()]
            known = self._known_symbols()
            bad = [s for s in syms if not re.fullmatch(r"[A-Z0-9]{2,20}USDT", s) or (known and s not in known)]
            if bad:
                errs.append(f"bilinmeyen sembol: {', '.join(bad)}")
            elif not syms:
                errs.append("en az bir sembol gerekli")
            elif syms != (cur.get("symbols") or []):
                ch["symbols"] = [cur.get("symbols"), syms]
                cur["symbols"] = syms
        if "hours" in b and b["hours"] != cur.get("hours"):
            if b["hours"] is not None and not isinstance(b["hours"], (list, dict)):
                errs.append("saatler liste/nesne olmalı")
            else:
                ch["hours"] = [cur.get("hours"), b["hours"]]
                cur["hours"] = b["hours"]
        if "params" in b:
            old = cur.get("params") or {}
            new = dict(old)
            for k, v in (b["params"] or {}).items():
                if k not in old:
                    errs.append(f"bilinmeyen parametre: {k}")
                elif type(v) is not type(old[k]) and not (isinstance(v, (int, float)) and isinstance(old[k], (int, float))
                                                          and not isinstance(v, bool) and not isinstance(old[k], bool)):
                    errs.append(f"{k}: tür {type(old[k]).__name__} olmalı")
                elif v != old[k]:
                    new[k] = v
            if new != old:
                ch["params"] = {k: [old.get(k), new[k]] for k in new if new[k] != old.get(k)}
                cur["params"] = new
        if errs:
            raise ApiError(400, "ayar doğrulanamadı", errors=errs)
        if ch:
            self._save_sset(ss, p, sid, ch, "KULLANICI:ui")
        return {"ok": True, "effective": f"{len(ch)} alan değişti" if ch else "değişiklik yok", "changes": ch}

    def _known_symbols(self) -> set:
        v = self._json(self.d / "universe_archive" / "last_members.json") or {}
        s = set(v.get("members") or [])
        for f in self.feeds():
            s |= set((f.get("symbols") or {}))
        return s | set(self.cfg["core_symbols"]) if s else set()

    def guards_save(self, b, local):
        from nmemobot.risk.guards import DEFAULTS, validate
        cur = self._guards_view()["settings"]
        new = {**cur, **{k: v for k, v in (b.get("settings") or {}).items() if k in DEFAULTS}}
        unknown = set((b.get("settings") or {})) - set(DEFAULTS)
        errs = list(validate(new)) + ([f"bilinmeyen alan: {sorted(unknown)}"] if unknown else [])
        if errs:
            raise ApiError(400, "; ".join(errs), errors=errs)
        p = self.d / "settings" / "entry_guards.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"settings": new, "updated_at_ms": now_ms(), "updated_by": "KULLANICI:ui"},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
        self._audit({"action": "entry_guards", "settings": new, "local": local})
        return {"ok": True, "settings": new}

    def trailing_save(self, b, local):
        from nmemobot.risk.trailing import TrailingSettings
        p = self.d / "settings" / "trailing_stop.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        ts = TrailingSettings(path=str(p))
        ok, errs, _ = ts.update(general=b.get("general"), strategies=b.get("strategies"))
        if not ok:
            raise ApiError(400, "; ".join(errs), errors=errs)
        self._audit({"action": "trailing", "body": b, "local": local})
        return {"ok": True, **ts.snapshot()}

    def modes_save(self, b, local):
        save_modes = _lazy("nmemobot.execution.core", "save_modes")
        try:
            m = save_modes(self.d / "settings" / "execution_modes.json", b.get("modes") or {}, by="KULLANICI:ui")
        except ValueError as e:
            raise ApiError(400, str(e)) from None
        self._audit({"action": "modes", "modes": m, "local": local})
        return {"ok": True, "modes": m}

    def bt_run(self, b, local):
        st = self.bt_status({})
        if st.get("state") in ("QUEUED", "LOADING_DATA", "RUNNING"):
            raise ApiError(409, "bir backtest zaten çalışıyor")
        errs = []
        syms, sids = b.get("symbols") or [], b.get("strategies") or []
        if not syms:
            errs.append("en az bir sembol")
        if not sids:
            errs.append("en az bir strateji")
        for k in ("start", "end"):
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(b.get(k) or "")):
                errs.append(f"{k} YYYY-AA-GG olmalı")
        if not errs and b["start"] >= b["end"]:
            errs.append("başlangıç bitişten önce olmalı")
        if b.get("slippage_bps"):
            errs.append("kayma bps desteklenmiyor (N5: 1 tick sabit) — 0 bırakın")
        if b.get("trailing_compare"):
            errs.append("trailing karşılaştırması (N5-03) henüz yok")
        if b.get("proof_desk"):                     # karne koşu sonrası hesaplanır: /api/backtest/proof
            errs.append("Kanıt Masası koşu seçeneği değil: koşu bitince /api/backtest/proof ile karne alınır "
                        "(yeniden koşu isteyen varyantlar — LATE/SHIFT/ABL/PARAM — henüz bağlanmadı)")
        if errs:
            raise ApiError(400, "; ".join(errs), errors=errs)
        cap = float(b.get("capital") or 5000)
        fee = float(b.get("fee_bps") or 0) / 1e4 if b.get("include_fees", True) else 0.0
        rid = f"ui_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
        job = {"id": rid, "catalog_dir": str(self._catalog_dir()), "start": b["start"], "end": b["end"],
               "settings_dir": str(self.d / "settings"), "strategies": sids, "symbols": syms, "balance_usdt": cap,
               "fee": fee, "funding": bool(b.get("include_funding")), "out_dir": str(self._bt_dir())}
        self._bt_dir().mkdir(parents=True, exist_ok=True)
        jf = self._bt_dir() / f"_{rid}.job.json"
        jf.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        (self._bt_dir() / "_ui_status.json").write_text(json.dumps({"id": rid, "state": "QUEUED", "progress": 0.0,
                                                                     "message": "kuyrukta"}), encoding="utf-8")
        kw = {}
        if sys.platform == "win32":
            kw["creationflags"] = 0x00004000          # BELOW_NORMAL_PRIORITY_CLASS (MQTP_DONANIM kural 1)
        else:
            kw["start_new_session"] = True            # bekçi botu güncelleyince koşu ölmesin (uzun işler saatler sürer)
        self.bt_proc = subprocess.Popen([self.cfg["python"], "-m", "nmemobot.api.bt_job", str(jf)],
                                        cwd=self.cfg.get("repo_root") or None, **kw)
        self._job_pid(self._bt_dir(), self.bt_proc.pid, "bt_job")
        self._audit({"action": "backtest_run", "job": job, "local": local})
        return 202, {"ok": True, "id": rid}

    # ================================================================== N4-06 S17/S19 grupları
    def groups(self, q):
        ex, _ = self.execution()
        st = self._json(self.d / "status" / "groups.json")
        return {"host": st, "host_age_s": self._age_s(self.d / "status" / "groups.json"),
                "execution_groups": (ex or {}).get("groups") or [], "multileg_enabled": bool(self._modes().get("multileg_enabled")),
                "shadow_tail": self._tail(self.d / "strategy" / "groups_shadow.jsonl", 50),
                "note": "multileg_enabled=false: GÖLGE (borsaya emir gitmez). Açma/kapama: Risk › Çalışma modları"}

    # ================================================================== N4-09 haber kapısı
    def news_summary(self, q):
        from nmemobot.news import gate as G
        cfg, err = G.read(self.d / "settings" / "news_gate.json")
        st = self._json(self.d / "status" / "news_gate.json") or {}
        logs = []
        for f in sorted((self.d / "news").glob("gate_*.jsonl"))[-2:] if (self.d / "news").exists() else []:
            logs += self._tail(f, 200)
        logs = logs[-100:]
        blocked = [r for r in logs if r.get("block")]
        ng = G.NewsGate(self.d)
        wins, unknown = ng.policy.scheduled(G.NewsStore.load(ng.state_path), "BTCUSDT", now_ms())
        ns = self.news_sources({})
        # "Kapı açık ama yeni giriş açılmıyor" durumunu TAHMİN ETMEDEN göster: politikayı şimdi değerlendir.
        # Kapsam yoksa/bozuksa politika WAIT der ve ON'da bu Risk'e NEWS_WAIT olarak gider (yeni giriş yok).
        giris = {"durum": "BILINMIYOR", "neden": None}
        try:
            snap = ng.policy.evaluate("BTCUSDT", now_ms(), news=G.NewsStore.load(ng.state_path))
            kapsam = (snap.get("coverage") or {}).get("status")
            engel = "LONG" not in snap["allowed_directions"] and "SHORT" not in snap["allowed_directions"]
            if cfg["mode"] != "ON":
                giris = {"durum": "ETKISIZ", "neden": f"kapı {cfg['mode']}: engel kaydedilir, karar etkilenmez",
                         "kapsam": kapsam, "engellerdi": engel}
            elif engel:
                giris = {"durum": "ENGELLI", "kapsam": kapsam, "policy_mode": snap["mode"],
                         "neden": "kapı AÇIK ve politika yeni girişi bekletiyor: YENİ GİRİŞ AÇILMIYOR "
                                  "(stop/çıkış/kapanış engellenmez)",
                         "gerekceler": snap.get("reason_codes") or []}
            else:
                giris = {"durum": "ACIK", "kapsam": kapsam, "izin": snap["allowed_directions"]}
        except Exception as e:                      # noqa: BLE001 — özet paneli kapı yüzünden düşmesin
            giris = {"durum": "BILINMIYOR", "neden": f"politika değerlendirilemedi: {type(e).__name__}"}
        return {"mode": cfg["mode"], "scenario": cfg["scenario"], "settings_error": err, "entry": giris,
                **{k: ns.get(k) for k in ("sources_enabled", "sources_checked", "sources_healthy", "sources_failing",
                                          "last_successful_check_ms", "events_day", "quality")},
                "recent_events": (ns.get("recent") or [])[:20], "actor_enabled": ns.get("enabled"),
                "params": cfg.get("params") or {}, "overrides": (cfg.get("params") or {}).get("scheduled_overrides") or [],
                "news_source": ns.get("news_source_live") or st.get("news_source") or "YOK (Haber Actor'ü çalışmıyor: kapsam UNKNOWN)",
                "windows": [{k: w.get(k) for k in ("topic", "event_time_ms", "wait_start_ms", "release_at_ms", "active",
                                                   "source", "end_is_assumed")} for w in wins],
                "time_unknown": unknown, "recent_checks": list(reversed(logs[-30:])),
                "would_block": len(blocked), "checks": len(logs), "status_at_ms": st.get("at_ms"),
                "modes": list(G.MODES), "scenarios": list(__import__("nmemobot.news.policy", fromlist=["SCENARIOS"]).SCENARIOS),
                "note": "SHADOW: kapı değerlendirir ve kaydeder, kararı ETKİLEMEZ. ON: engel Risk'e NEWS_WAIT olarak gider."}

    def news_sources(self, q):
        """Haber Actor durumu (data/status/news.json) + ayar.  Süreç çalışmıyorsa kaynaklar NOT_YET_CHECKED / bayat."""
        from nmemobot.news import actor as NA
        from nmemobot.news import sources as NS
        p = self.d / "status" / "news.json"
        st = self._json(p)
        sett, serr = NA.read_settings(self.d)
        age = self._age_s(p)
        alive = st is not None and age is not None and age < 120
        if st is None:
            st = {"sources": [{"source_id": s.id, "name": s.name, "publisher": s.publisher, "tier": s.tier,
                               "kind": s.kind, "url": s.url, "enabled": False, "health": "NOT_YET_CHECKED",
                               "key": self._provider_key_state(s)} for s in NS.SOURCES]}
        live = None
        if sett["enabled"] and alive and (self.d / "news" / "state.json").exists():
            live = "VAR (Haber Actor)"
        elif sett["enabled"]:
            live = "YOK (Haber Actor süreci yanıt vermiyor: kapsam bayat/UNKNOWN)"
        else:
            live = "KAPALI (Ayarlar › Haber Kaynakları)"
        return {**st, "enabled": sett["enabled"], "settings": sett, "settings_error": serr, "process_alive": alive,
                "status_age_s": age, "news_source_live": live,
                "pid_file": (self.d / "control" / "haber.pid").exists(),
                "note": "Gölge: kaynak sağlığı + olaylar haber kapısına gider; kapı varsayılan SHADOW (karara etkisi yok). "
                        "AL/SAT ya da puan üretilmez. Anahtarsız resmî kaynaklar; Binance WS (anahtarlı) kullanılmaz."}

    def _secret_backend(self):
        """Şifreli sır deposu (Telegram token'ı ile aynı); yoksa (None, sebep)."""
        try:
            from nmemobot.core.secret_store import pick_backend
            return pick_backend()
        except Exception as e:                      # noqa: BLE001 — depo yoksa arayüz yine çalışır
            return None, f"{type(e).__name__}"

    def _provider_key_state(self, s) -> dict:
        """Kaynağın anahtar durumu: girilmiş mi, nereden. Anahtarın KENDİSİ dönmez (maskeli bile değil)."""
        if not getattr(s, "key_required", False):
            return {"gerekli": False}
        from nmemobot.news.providers import anahtar_durumu
        b, _ = self._secret_backend()
        return anahtar_durumu(s.id, secrets_dir=self.d / "secrets", backend=b)

    def news_provider_key(self, b, local):
        """Haber sağlayıcı API anahtarını ARAYÜZDEN kaydet/sil (şifreli). Anahtar loga/rapora/yanıta yazılmaz."""
        from nmemobot.news.providers import anahtar_kaydet, anahtar_sil
        sid = str((b or {}).get("source_id") or "").strip()
        sdir = self.d / "secrets"
        if (b or {}).get("delete"):
            code, v = anahtar_sil(sid, sdir)
        else:
            back, reason = self._secret_backend()
            code, v = anahtar_kaydet(sid, (b or {}).get("key"), sdir, back, reason)
        if code == 200:
            self._audit({"action": "news_provider_key", "source_id": sid, "silindi": bool(v.get("silindi")),
                         "by": str((b or {}).get("by") or "kullanıcı (UI)"), "local": local})
            v["not"] = "haber süreci yeniden başlatılınca kaynak etkinleşir (Kontrol › Haber)"
        return code, v

    def news_sources_save(self, b, local):
        from nmemobot.news import actor as NA
        by = str(b.get("by") or "").strip() or "kullanıcı (UI)"
        try:
            new = NA.save_settings(self.d, {k: b[k] for k in ("enabled", "disabled_sources", "rss_interval_s",
                                                              "page_interval_s", "calendar_interval_s",
                                                              "contact") if k in b}, by)
        except ValueError as e:
            self._audit({"action": "news_sources", "code": 400, "local": local})
            raise ApiError(400, str(e)) from None
        self._audit({"action": "news_sources", "code": 200, "local": local,
                     "body": {k: v for k, v in new.items() if k != "contact"},   # iletişim adresi loga yazılmaz
                     "contact_set": bool(new.get("contact"))})
        return {"ok": True, "settings": new, "note": "Haber Actor ayarı 30 sn içinde okur"}

    def news_gate_save(self, b, local):
        from nmemobot.news import gate as G
        if b.get("confirm") is not True:
            raise ApiError(400, "confirm:true gerekli")
        ch = {k: b[k] for k in ("mode", "scenario", "params") if k in b}
        try:
            cfg = G.save(self.d / "settings" / "news_gate.json", ch, "KULLANICI:ui")
        except ValueError as e:
            raise ApiError(400, str(e)) from None
        self._audit({"action": "news_gate", "changes": ch, "local": local})
        return {"ok": True, "mode": cfg["mode"], "note": "bot bir sonraki giriş denetiminde uygular"}

    def news_dedup(self, q):
        """Kaynaklar arası haber tekrarı (GÖLGE): aynı olay kaç beslemede çıktı. Kapı bu sayımı kullanmaz."""
        try:
            grupla = _lazy("nmemobot.news.dedup", "grupla")
            eng = self._json(self.d / "news" / "engine.json") or {}
            haberler = []
            for it in eng.get("items") or []:
                haberler.append({"title": it.get("title") or (it.get("item") or {}).get("title"),
                                 "published_ms": it.get("published_ms") or (it.get("item") or {}).get("published_ms"),
                                 "source_id": it.get("source_id") or it.get("source"),
                                 "link": it.get("link") or (it.get("item") or {}).get("link")})
            if not haberler:
                return {"sema": "haber_tekrari-1", "durum": "UNRATED",
                        "neden": "haber motoru kaydı yok (data/news/engine.json)"}
            return grupla(haberler)
        except Exception as e:                      # noqa: BLE001
            return {"sema": "haber_tekrari-1", "durum": "UNRATED", "neden": f"okunamadı: {type(e).__name__}"}

    def news_window_perf(self, q):
        """Kapanmış işlemler, girişteki haber kapısı kararına göre: pencere İÇİ (politika WAIT/HALTED) / DIŞI."""
        dec = {}
        for r in self.ledger():
            if r.get("t") == "risk_decision" and r.get("news_gate"):
                dec.setdefault(str(r.get("s")), []).append((iso_ms(r.get("at")), r["news_gate"]))
        groups = {"INSIDE": [], "OUTSIDE": [], "UNKNOWN": []}
        for t in self.closed_trades():
            cand = [g for at, g in dec.get(t["symbol"], []) if at is not None and t.get("entry_ms") and at <= t["entry_ms"] + 5000]
            g = cand[-1] if cand else None
            k = "UNKNOWN" if not g or g.get("gate") in ("OFF", "SKIP", "ERROR", None) else \
                "INSIDE" if g.get("policy_mode") in ("WAIT", "HALTED") else "OUTSIDE"
            if t.get("realized_usdt") is not None:
                groups[k].append(t["realized_usdt"])

        def agg(v):
            return {"trades": len(v), "net_usdt": round(sum(v), 4) if v else None,
                    "win_rate": round(sum(1 for x in v if x > 0) / len(v), 4) if v else None}
        return {k: agg(v) for k, v in groups.items()} | {
            "note": "girişte kapı kaydı yoksa UNKNOWN (sıfır sayılmaz); İÇİ = gölgede engel olacak girişler"}

    # ================================================================== N5-03 / N5-05 otomatik backtest + sürümler
    def _tuner(self):
        from nmemobot.research.optimize.tuner import Tuner
        return Tuner(self.d)

    def tuning_status(self, q):
        from nmemobot.research.optimize import gates as G
        tu = self._tuner()
        latest = {}
        for f in sorted((self.d / "tuning").glob("latest_*.json")) if (self.d / "tuning").exists() else []:
            r = self._json(f) or {}
            latest[r.get("strategy") or f.stem[7:]] = {
                "created_utc": r.get("created_utc"), "window": r.get("window"), "n_trials": r.get("n_trials"),
                "n_completed": r.get("n_completed"), "importances": r.get("importances"), "pbo": r.get("pbo"),
                "best": [{k: b.get(k) for k in ("rank", "params", "objective", "metrics", "verdict")} |
                         {"dsr": (b.get("dsr") or {}).get("dsr"), "consistency": (b.get("fold_consistency") or {}).get("consistency")}
                         for b in (r.get("best") or [])],
                "baseline": r.get("baseline"), "holdout": r.get("holdout"), "gates": r.get("gates"),
                "maturity": r.get("maturity"), "file": r.get("file")}
        job = self._json(self.d / "tuning" / "_ui_status.json") or {"state": "IDLE"}
        if job.get("state") in ("QUEUED", "RUNNING") and self._job_alive(self.d / "tuning", "opt_job") is False:
            job = {**job, "state": "ERROR", "error": "iş yarıda kaldı (süreç artık çalışmıyor)"}
        return {**tu.status_view(), "gate_limits": G.LIMITS, "latest": latest, "job": job,
                "history": tu.history_view()}

    def tuning_run(self, b, local):
        st = (self._json(self.d / "tuning" / "_ui_status.json") or {}).get("state")
        if st in ("QUEUED", "RUNNING"):
            p = getattr(self, "opt_proc", None)
            # Süreç kendi oturumunda koştuğu için arayüz yeniden başlasa da yaşar: elimizde nesne yoksa PID'e bakarız,
            # yoksa iki optimizasyon aynı anda koşup aynı dosyalara yazar.
            if (p is not None and p.poll() is None) or self._job_alive(self.d / "tuning", "opt_job"):
                raise ApiError(409, "bir optimizasyon zaten çalışıyor")
        errs = []
        for k in ("start", "oos", "end"):
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(b.get(k) or "")):
                errs.append(f"{k} YYYY-AA-GG olmalı")
        if not errs and not (b["start"] < b["oos"] < b["end"]):
            errs.append("başlangıç < OOS < bitiş olmalı (OOS aramada kullanılmaz)")
        n = int(b.get("trials") or 0)
        if not 2 <= n <= 2000:
            errs.append("deneme 2-2000")
        if not b.get("strategy"):
            errs.append("strateji gerekli")
        if errs:
            raise ApiError(400, "; ".join(errs), errors=errs)
        d = self.d / "tuning"
        d.mkdir(parents=True, exist_ok=True)
        job = {"strategy": b["strategy"], "start": b["start"], "oos": b["oos"], "end": b["end"], "trials": n,
               "catalog_dir": str(self._catalog_dir()), "settings_dir": str(self.d / "settings"),
               "data_dir": str(self.d), "archive_dir": self.cfg.get("archive_dir"),
               "balance_usdt": float(b.get("capital") or 5000), "funding": b.get("include_funding", True)}
        jf = d / "_ui_job.json"
        jf.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        (d / "_ui_status.json").write_text(json.dumps({"state": "QUEUED", "strategy": b["strategy"], "message": "kuyrukta"}),
                                           encoding="utf-8")
        kw = {"creationflags": 0x00004000} if sys.platform == "win32" else {"start_new_session": True}
        self.opt_proc = subprocess.Popen([self.cfg["python"], "-m", "nmemobot.api.opt_job", str(jf)],
                                         cwd=self.cfg.get("repo_root") or None, **kw)
        self._job_pid(d, self.opt_proc.pid, "opt_job")
        self._audit({"action": "tuning_run", "job": job, "local": local})
        return 202, {"ok": True}

    def _tuning_decide(self, b, local, what):
        tu = self._tuner()
        fn = {"approve": tu.approve, "reject": tu.reject, "rollback": tu.rollback}[what]
        code, r = fn(str(b.get("strategy") or ""), int(b.get("version") or 0), confirm=b.get("confirm") is True)
        self._audit({"action": f"tuning_{what}", "strategy": b.get("strategy"), "version": b.get("version"),
                     "code": code, "local": local})
        if code != 200:
            raise ApiError(code, r.get("error") or "hata")
        return r

    def tuning_approve(self, b, local):
        return self._tuning_decide(b, local, "approve")

    def tuning_reject(self, b, local):
        return self._tuning_decide(b, local, "reject")

    def tuning_rollback(self, b, local):
        return self._tuning_decide(b, local, "rollback")

    # ================================================================== N5-04 bulut backtest
    def cloud(self):
        from nmemobot.research.cloud import sync as CS
        kw = {"backend": self.cfg["cloud_backend"], "reason": None} if self.cfg.get("cloud_backend") else {}
        return CS.CloudSync(self.d, http=self.cfg.get("cloud_http") or CS.http_get,
                            send=self.cfg.get("cloud_send") or CS.http_send, secrets_dir=self.cfg.get("secrets_dir"), **kw)

    def cloud_status(self, q):
        return self.cloud().status_view()

    def cloud_settings(self, b, local):
        code, r = self.cloud().save_settings(b)
        self._audit({"action": "cloud_settings", "body": {k: b.get(k) for k in ("repo", "enabled")}, "local": local})
        if code != 200:
            raise ApiError(code, r.get("error"))
        return r

    def cloud_token(self, b, local):
        if not local:
            raise ApiError(403, "token yalnız bu bilgisayardan (127.0.0.1) girilir")
        code, r = self.cloud().save_token(b.get("token"))
        self._audit({"action": "cloud_token", "ok": code == 200, "local": local})
        if code != 200:
            raise ApiError(code, r.get("error"))
        return r

    def cloud_key(self, b, local):
        if not local:
            raise ApiError(403, "sonuç anahtarı yalnız bu bilgisayarda gösterilir")
        cs = self.cloud()
        code, r = cs.generate_key() if b.get("action") == "generate" else cs.reveal_key()
        self._audit({"action": "cloud_key_" + str(b.get("action") or "reveal"), "ok": code == 200, "local": local})
        if code != 200:
            raise ApiError(code, r.get("error"))
        return r

    def cloud_plan(self, b, local):
        from nmemobot.research.cloud.sync import collect_inputs
        if b.get("confirm") is not True:
            raise ApiError(400, "confirm:true gerekli")
        xi = self.cfg.get("cloud_exchange_info")
        if xi is None:
            from nmemobot.data.binance_rest import BinanceRest
            try:
                xi = BinanceRest("MAINNET").exchange_info()
            except Exception as e:  # noqa: BLE001
                raise ApiError(502, f"exchangeInfo alınamadı: {e}") from None
        plan = {k: b[k] for k in ("strategies", "window_days", "oos_days", "n_trials") if k in b}
        code, r = self.cloud().push_plan(plan, collect_inputs(self.d, xi))
        self._audit({"action": "cloud_plan", "plan": plan, "code": code, "local": local})
        if code not in (200,):
            raise ApiError(code, r.get("error") or "hata", errors=r.get("errors"))
        return r

    def cloud_sync(self, b, local):
        cs = self.cloud()
        if cs.busy:
            raise ApiError(409, "senkron sürüyor")
        threading.Thread(target=cs.sync_once, daemon=True).start()
        self._audit({"action": "cloud_sync", "local": local})
        return 202, {"ok": True, "note": "senkron başladı; durum birkaç saniye içinde güncellenir"}

    # ================================================================== N7-01 Telegram
    def notifier(self):
        from nmemobot.notify.service import NotifyService
        kw = {"backend": self.cfg["cloud_backend"], "reason": None} if self.cfg.get("cloud_backend") else {}
        return NotifyService(self.d, transport=self.cfg.get("telegram_transport"), secrets_dir=self.cfg.get("secrets_dir"), **kw)

    def notify_view(self, q):
        v = self.notifier().view()
        pid = self.d / "control" / "bildirim.pid"
        return {**v, "process": {"pid_file": pid.exists(), "note": "bekçi başlatır (python -m nmemobot bildirim)"}}

    def _nres(self, code, r, action, local, extra=None):
        self._audit({"action": action, "code": code, "local": local, **(extra or {})})
        if code != 200:
            raise ApiError(code, r.get("error") or "hata")
        return r

    def notify_settings(self, b, local):
        code, r = self.notifier().update_settings(b)
        return self._nres(code, r, "notify_settings", local, {"body": {k: b.get(k) for k in ("enabled", "chat_id", "categories")}})

    def notify_token(self, b, local):
        if not local:
            raise ApiError(403, "token yalnız bu bilgisayardan (127.0.0.1) girilir")
        code, r = self.notifier().save_token(b.get("token"))
        return self._nres(code, r, "notify_token", local)

    def notify_test(self, b, local):
        code, r = self.notifier().test()
        return self._nres(code, r, "notify_test", local)

    def notify_chats(self, b, local):
        code, r = self.notifier().find_chats()
        return self._nres(code, r, "notify_chats", local)

    # ---- N7-02 günlük rapor / e-posta
    def reporter(self):
        from nmemobot.reports.service import ReportService
        kw = {"backend": self.cfg["cloud_backend"], "reason": None} if self.cfg.get("cloud_backend") else {}
        return ReportService(self.d, api=self, secrets_dir=self.cfg.get("secrets_dir"),
                             smtp_factory=self.cfg.get("smtp_factory"), **kw)

    def reports_view(self, q):
        return self.reporter().view()

    def report_item(self, q):
        r = self.reporter().store.get(str(q.get("id") or ""))
        if r is None:
            raise ApiError(404, "rapor yok")
        return r

    def report_chatgpt(self, q):
        """N7-03: ChatGPT yorum şablonu (sabit şema + seçilen raporun günlük bloğu; id yoksa en yeni)."""
        from nmemobot.reports.chatgpt import view
        st = self.reporter().store
        rid = str(q.get("id") or "")
        r = st.get(rid) if rid else None
        if r is None and not rid:
            lst = st.list()
            r = st.get(lst[0]["report_id"]) if lst else None
        if rid and r is None:
            raise ApiError(404, "rapor yok")
        return view(r["markdown"] if r else None, r["period_key"] if r else None)

    def _rep(self, action, local, fn, extra=None):
        try:
            r = fn()
        except (ValueError, KeyError) as e:
            self._audit({"action": action, "code": 400, "local": local, **(extra or {})})
            raise ApiError(400, str(e).strip("'")) from None
        self._audit({"action": action, "code": 200, "local": local, **(extra or {})})
        return r

    def reports_send(self, b, local):
        return self._rep("report_send", local, lambda: self.reporter().send(
            str(b.get("report_id") or ""), trigger="MANUAL", confirm_resend=bool(b.get("confirm_resend"))),
            {"report_id": b.get("report_id"), "confirm_resend": bool(b.get("confirm_resend"))})

    def reports_test(self, b, local):
        return self._rep("report_email_test", local, lambda: self.reporter().test_email())

    def reports_settings(self, b, local):
        keys = ("daily_time", "email_enabled", "sender", "recipient", "smtp_host", "smtp_port", "attach_md", "attach_json", "attach_chatgpt", "auto_send")
        return self._rep("report_settings", local, lambda: self.reporter().update_settings({k: b[k] for k in keys if k in b}),
                         {"body": {k: b.get(k) for k in keys if k in b and k not in ("sender", "recipient")}})

    def reports_password(self, b, local):
        if not local:
            raise ApiError(403, "uygulama şifresi yalnız bu bilgisayardan (127.0.0.1) girilir")
        if b.get("forget"):
            return self._rep("report_password_forget", local, lambda: self.reporter().forget_password())
        return self._rep("report_password", local, lambda: self.reporter().save_password(b.get("password")))

    def reports_generate(self, b, local):
        from datetime import date as _date
        from nmemobot.reports.daily import local_day

        def go():
            day = _date.fromisoformat(b["day"]) if b.get("day") else local_day(now_ms() - 86_400_000)
            if day > local_day(now_ms()):
                raise ValueError("gelecek gün için rapor üretilmez")
            r = self.reporter().generate_daily(day, trigger="MANUAL")
            return {k: r[k] for k in ("report_id", "period_key", "version", "created_ms")}
        return self._rep("report_generate", local, go, {"day": b.get("day")})


GET_ROUTES = {
    "/api/app": Api.app, "/api/trades": Api.trades, "/api/trades/decision": Api.decision,
    "/api/trades/candles": Api.candles, "/api/trades/figure": Api.figure, "/api/risk/panel": Api.risk_panel, "/api/risk/limits": Api.risk_limits, "/api/risk/policy": Api.risk_policy,
    "/api/risk/shadow": Api.risk_shadow,
    "/api/metrics": Api.metrics, "/api/health": Api.health, "/api/data/pipeline": Api.pipeline, "/api/scan": Api.scan,
    "/api/coordinator": Api.coordinator, "/api/logs": Api.logs, "/api/stats/models": Api.stats_models,
    "/api/binance/status": Api.binance_status, "/api/strategies": Api.strategies,
    "/api/backtest/config": Api.bt_config, "/api/backtest/status": Api.bt_status, "/api/backtest/list": Api.bt_list,
    "/api/backtest/result": Api.bt_result, "/api/backtest/proof": Api.bt_proof, "/api/risk/entry-guards": Api.entry_guards, "/api/trailing": Api.trailing,
    "/api/modes": Api.modes, "/api/system": Api.system, "/api/groups": Api.groups,
    "/api/news/summary": Api.news_summary, "/api/news/sources": Api.news_sources, "/api/news/window-perf": Api.news_window_perf, "/api/news/dedup": Api.news_dedup,
    "/api/tuning/status": Api.tuning_status, "/api/cloud/status": Api.cloud_status, "/api/data/jobs": Api.data_jobs, "/api/control/bot-state": Api.bot_state, "/api/protection-latency": Api.protection_latency, "/api/strategies/perf": Api.strategy_perf, "/api/diagnostic": Api.diagnostic, "/api/strategies/market-context": Api.market_ctx_get,
    "/api/notify": Api.notify_view, "/api/quant": Api.quant, "/api/drift": Api.drift_view, "/api/reports": Api.reports_view, "/api/reports/item": Api.report_item, "/api/reports/chatgpt": Api.report_chatgpt,
    "/api/data/market": Api.data_market, "/api/backup/status": Api.backup_status,
}
POST_ROUTES = {
    "/api/control/kill-switch": Api.kill_switch, "/api/positions/close": Api.close_position,
    "/api/risk/reset-lock": Api.reset_lock, "/api/risk/limits/preview": Api.limits_preview,
    "/api/risk/limits": Api.limits_save, "/api/risk/policy": Api.risk_policy_save,
    "/api/risk/shadow": Api.risk_shadow_save, "/api/control/shutdown": Api.shutdown,
    "/api/control/restart": Api.restart, "/api/control/start": Api.start_bot,
    "/api/strategies/bulk": Api.strategies_bulk, "/api/strategies/allowed": Api.allowed_save,
    "/api/data/jobs/start": Api.data_jobs_start, "/api/data/jobs/stop": Api.data_jobs_stop, "/api/risk/entry-guards": Api.guards_save,
    "/api/trailing": Api.trailing_save, "/api/modes": Api.modes_save, "/api/backtest/run": Api.bt_run,
    "/api/news/gate": Api.news_gate_save, "/api/news/sources": Api.news_sources_save, "/api/news/provider-key": Api.news_provider_key,
                 "/api/strategies/market-context": Api.market_ctx_save, "/api/tuning/run": Api.tuning_run, "/api/tuning/approve": Api.tuning_approve,
    "/api/tuning/reject": Api.tuning_reject, "/api/tuning/rollback": Api.tuning_rollback,
    "/api/cloud/settings": Api.cloud_settings, "/api/cloud/token": Api.cloud_token, "/api/cloud/key": Api.cloud_key,
    "/api/cloud/plan": Api.cloud_plan, "/api/cloud/sync": Api.cloud_sync,
    "/api/notify/settings": Api.notify_settings, "/api/notify/token": Api.notify_token, "/api/notify/test": Api.notify_test,
    "/api/notify/chats": Api.notify_chats,
    "/api/stats/models": Api.stats_apply, "/api/stats/test": Api.stats_test, "/api/stats/observe": Api.stats_observe,
    "/api/reports/send": Api.reports_send, "/api/reports/email/test": Api.reports_test,
    "/api/reports/settings": Api.reports_settings, "/api/reports/password": Api.reports_password,
    "/api/reports/generate": Api.reports_generate,
    "/api/binance/save": Api.binance_save, "/api/backup/run": Api.backup_run,
}
