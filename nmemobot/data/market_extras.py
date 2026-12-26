"""REST tabanlı ek piyasa verisi (N1-06 K1 ölçümü, N1-07 funding geçmişi + open interest).

Her şey ayrı bir arka plan iş parçacığında (canlı veri yolu ile yarışmaz); Actor yalnız başlatır/durdurur ve
5 sn'lik zamanlayıcıyla sonuçları günlüğe yazar.  Emir gönderemez.  Evren listesi MarketData'nın arşiv
dosyasından okunur (data/universe_archive/last_members.json); yoksa çekirdek semboller.

N1-06 (K1: sinyal mainnet, emir Demo):
  * her `k1_interval_s`: mainnet ve Demo /fapi/v1/premiumIndex (birer istek, tüm semboller) ->
    sembol başı |mark_demo - mark_mainnet| / mark_mainnet (bps); dakika özeti + saatlik sembol istatistiği.
  * her `filters_interval_s`: iki ortamın exchangeInfo filtreleri (tickSize, stepSize, minQty, MIN_NOTIONAL)
    karşılaştırılır.  Fark = emir hassasiyeti riski (Nautilus iki ortamın instrument'ını aynı kimlikle cache'e yazar).
N1-07:
  * funding geçmişi: her `funding_interval_s`, sembol başı yalnız yeni kayıtlar -> data/market/funding/<SYM>.jsonl
  * open interest: her `oi_interval_s` -> data/market/oi_YYYYMMDD.jsonl
Çıktı: data/metrics/n1x_YYYYMMDD.jsonl (olaylar/özetler), data/status/k1.json.  Veri yoksa null; uydurma yok.
"""
from __future__ import annotations

import json
import os
import queue
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nautilus_trader.common.actor import Actor
from nautilus_trader.config import ActorConfig

from nmemobot.reports.report_n1 import pct


class MarketExtrasConfig(ActorConfig, frozen=True):
    core_symbols: tuple[str, ...] = ("BTCUSDT", "ETHUSDT")
    data_dir: str = "data"
    k1_enabled: bool = True
    k1_interval_s: int = 60
    filters_interval_s: int = 3600
    funding_enabled: bool = True
    funding_interval_s: int = 1800
    oi_enabled: bool = True
    oi_interval_s: int = 300
    requests_per_s: float = 5.0
    liquidations: bool = True
    data_environment: str = "MAINNET"


def _utc(ms: float | None = None) -> str:
    t = datetime.now(timezone.utc) if ms is None else datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def compare_marks(main_rows: list, demo_rows: list, symbols: set[str] | None = None) -> dict[str, float]:
    """Sembol -> |demo - mainnet| / mainnet (bps).  İki tarafta da geçerli mark olmayan sembol dışarıda kalır."""
    def marks(rows):
        out = {}
        for r in rows or []:
            try:
                v = float(r.get("markPrice"))
            except (TypeError, ValueError, AttributeError):
                continue
            if v > 0:
                out[r["symbol"]] = v
        return out
    m, d = marks(main_rows), marks(demo_rows)
    keys = (set(m) & set(d)) if symbols is None else (set(m) & set(d) & symbols)
    return {s: abs(d[s] - m[s]) / m[s] * 10_000 for s in keys}


def symbol_filters(exchange_info: dict) -> dict[str, dict]:
    out = {}
    for s in (exchange_info or {}).get("symbols", []):
        if not isinstance(s, dict) or s.get("contractType") != "PERPETUAL" or s.get("quoteAsset") != "USDT":
            continue
        f = {x.get("filterType"): x for x in s.get("filters", []) if isinstance(x, dict)}
        out[s["symbol"]] = {
            "status": s.get("status"),
            "tickSize": (f.get("PRICE_FILTER") or {}).get("tickSize"),
            "stepSize": (f.get("LOT_SIZE") or {}).get("stepSize"),
            "minQty": (f.get("LOT_SIZE") or {}).get("minQty"),
            "minNotional": (f.get("MIN_NOTIONAL") or {}).get("notional"),
        }
    return out


def compare_filters(main_info: dict, demo_info: dict, symbols: set[str]) -> dict:
    m, d = symbol_filters(main_info), symbol_filters(demo_info)
    missing_on_demo = sorted(s for s in symbols if s in m and s not in d)
    mismatches = {}
    for s in sorted(symbols):
        if s in m and s in d:
            diff = {k: {"mainnet": m[s][k], "demo": d[s][k]} for k in ("tickSize", "stepSize", "minQty", "minNotional")
                    if m[s][k] != d[s][k]}
            if diff:
                mismatches[s] = diff
    return {"checked": len([s for s in symbols if s in m and s in d]), "missing_on_demo": missing_on_demo,
            "mismatches": mismatches}


class MarketExtras(Actor):
    def __init__(self, config: MarketExtrasConfig) -> None:
        super().__init__(config)
        self._q: queue.Queue = queue.Queue()
        self._bg_stop = threading.Event()
        self._th: threading.Thread | None = None
        d = Path(config.data_dir)
        self._metrics_dir, self._market_dir, self._status = d / "metrics", d / "market", d / "status" / "k1.json"
        self._k1_hour: dict[str, list[float]] = {}
        self._k1_state: dict = {"status": "BEKLENİYOR"}
        self._liq = None

    def on_start(self) -> None:
        self._th = threading.Thread(target=self._run, name="nmemobot-extras", daemon=True)
        self._th.start()
        if self.config.liquidations:
            from nmemobot.data.liquidations import LiquidationFeed
            self._liq = LiquidationFeed(self.config.data_environment, self._market_dir,
                                        report=lambda lv, msg: self._q.put((lv, msg)))
            self._liq.start()
        self.clock.set_timer("extras_tick", timedelta(seconds=5), callback=lambda _e: self._drain())
        self.log.info("Ek veri: K1 mark farkı + filtre karşılaştırması, funding geçmişi, open interest, likidasyon akışı")

    def on_stop(self) -> None:
        self._bg_stop.set()
        if self._liq is not None:
            self._liq.stop()
        if "extras_tick" in self.clock.timer_names:
            self.clock.cancel_timer("extras_tick")
        self._drain()

    def _drain(self) -> None:
        while True:
            try:
                level, msg = self._q.get_nowait()
            except queue.Empty:
                return
            (self.log.warning if level == "W" else self.log.info)(msg)

    # ------------------------------------------------------------------ arka plan
    def members(self) -> set[str]:
        p = Path(self.config.data_dir) / "universe_archive" / "last_members.json"
        try:
            ms = set(json.loads(p.read_text(encoding="utf-8")).get("members") or [])
        except (OSError, ValueError):
            ms = set()
        return ms | set(self.config.core_symbols)

    def _write(self, path: Path, rec: dict) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError as e:
            self._q.put(("W", f"yazılamadı {path.name}: {e}"))

    def _metric(self, rec: dict) -> None:
        self._write(self._metrics_dir / f"n1x_{datetime.now(timezone.utc):%Y%m%d}.jsonl", {"at": _utc(), **rec})

    def _pace(self) -> None:
        self._bg_stop.wait(1.0 / max(0.1, self.config.requests_per_s))

    def _run(self) -> None:
        from nmemobot.data.binance_rest import BinanceRest, RestError

        cfg = self.config
        main, demo = BinanceRest("MAINNET"), BinanceRest("DEMO")
        nxt = {"k1": 0.0, "filters": 0.0, "funding": 0.0, "oi": 0.0, "k1_hour": time.time() + 3600}
        last_funding: dict[str, int] = {}
        while not self._bg_stop.is_set():
            now = time.time()
            try:
                if cfg.k1_enabled and now >= nxt["k1"]:
                    nxt["k1"] = now + cfg.k1_interval_s
                    self._k1_sample(main, demo)
                if cfg.k1_enabled and now >= nxt["filters"]:
                    nxt["filters"] = now + cfg.filters_interval_s
                    self._k1_filters(main, demo)
                if (cfg.k1_enabled or cfg.liquidations) and now >= nxt["k1_hour"]:
                    nxt["k1_hour"] = now + 3600
                    self._k1_hourly()
                if cfg.funding_enabled and now >= nxt["funding"]:
                    nxt["funding"] = now + cfg.funding_interval_s
                    self._funding(main, last_funding)
                if cfg.oi_enabled and now >= nxt["oi"]:
                    nxt["oi"] = now + cfg.oi_interval_s
                    self._oi(main)
            except RestError as e:
                self._q.put(("W", f"Ek veri REST hatası: {e}"))
                self._metric({"t": "event", "kind": "rest_error", "error": str(e)})
            except Exception as e:  # arka plan iş parçacığı ölmesin
                self._q.put(("W", f"Ek veri beklenmeyen hata: {type(e).__name__}: {e}"))
            self._bg_stop.wait(1.0)

    def _k1_sample(self, main, demo) -> None:
        mem = self.members()
        diffs = compare_marks(main.premium_index_all(), demo.premium_index_all(), mem)
        for s, v in diffs.items():
            self._k1_hour.setdefault(s, []).append(v)
        vals = sorted(diffs.values())
        worst = sorted(diffs.items(), key=lambda kv: -kv[1])[:5]
        rec = {"t": "k1", "n": len(vals), "of": len(mem), "p50_bps": pct(vals, 50), "p95_bps": pct(vals, 95),
               "max_bps": round(vals[-1], 2) if vals else None, "worst": {s: round(v, 2) for s, v in worst}}
        self._metric(rec)
        self._k1_state.update(status="GÜNCEL", last=rec, at=_utc())
        self._write_status()

    def _k1_filters(self, main, demo) -> None:
        res = compare_filters(main.exchange_info(), demo.exchange_info(), self.members())
        self._metric({"t": "event", "kind": "k1_filters", **res})
        self._k1_state["filters"] = {**res, "at": _utc()}
        self._write_status()
        if res["mismatches"] or res["missing_on_demo"]:
            self._q.put(("W", f"[K1] filtre farkı: {len(res['mismatches'])} sembol, Demo'da yok: "
                              f"{len(res['missing_on_demo'])} ({res['missing_on_demo'][:10]})"))
        else:
            self._q.put(("I", f"[K1] exchangeInfo filtreleri {res['checked']} sembolde aynı"))

    def _k1_hourly(self) -> None:
        if self._liq is not None:
            self._metric({"t": "liq_hour", **self._liq.counts})
        stats = {s: {"n": len(v), "p50_bps": pct(v, 50), "p95_bps": pct(v, 95), "max_bps": round(max(v), 2)}
                 for s, v in self._k1_hour.items() if v}
        self._k1_hour = {}
        self._metric({"t": "k1_hour", "symbols": stats})

    def _funding(self, main, last: dict[str, int]) -> None:
        added = 0
        for s in sorted(self.members()):
            if self._bg_stop.is_set():
                return
            rows = main.funding_history(s, limit=100 if s not in last else 10)
            path = self._market_dir / "funding" / f"{s}.jsonl"
            if s not in last:                                  # dosyadaki son kayıt (yeniden başlatmada tekrar yazma)
                last[s] = 0
                try:
                    with open(path, encoding="utf-8") as fh:
                        for line in fh:
                            last[s] = max(last[s], int(json.loads(line)["fundingTime"]))
                except (OSError, ValueError, KeyError):
                    pass
            for r in sorted(rows or [], key=lambda r: r.get("fundingTime", 0)):
                ft = int(r.get("fundingTime", 0))
                if ft > last[s]:
                    self._write(path, {"symbol": s, "fundingTime": ft, "fundingRate": r.get("fundingRate"),
                                       "markPrice": r.get("markPrice")})
                    last[s] = ft
                    added += 1
            self._pace()
        if added:
            self._q.put(("I", f"funding geçmişi: {added} yeni kayıt"))

    def _oi(self, main) -> None:
        path = self._market_dir / f"oi_{datetime.now(timezone.utc):%Y%m%d}.jsonl"
        n = 0
        for s in sorted(self.members()):
            if self._bg_stop.is_set():
                return
            r = main.open_interest(s)
            self._write(path, {"symbol": s, "openInterest": r.get("openInterest"), "time": r.get("time")})
            n += 1
            self._pace()
        self._metric({"t": "oi_round", "symbols": n})

    def _write_status(self) -> None:
        try:
            self._status.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._status.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._k1_state, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self._status)
        except OSError:
            pass
