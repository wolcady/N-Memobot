"""RISK fazı — genişletilmiş risk politikası (RISK-002 korelasyon, RISK-003 VaR/ES, RISK-007 haftalık/aylık kayıp).

Ayrı bir risk motoru DEĞİL: risk.engine.evaluate onayından SONRA ExecutionCore'un çağırdığı ek kural katmanıdır;
miktarı büyütmez, yalnız yeni girişi engelleyebilir (kapanış, stop, kill switch etkilenmez).

Ayar: data/settings/risk_policy.json — yalnız kullanıcı (UI) değiştirir, yukarı/aşağı, her değişiklik yönüyle geçmişe.
  mode: OFF (varsayılan) · SHADOW (hesaplar, "engellerdi" kaydı, karar etkilenmez) · ON (engeller)
  Boş (None) limit = o kural kapalı.
Kilitler: haftalık (İstanbul, Pazartesi 00:00) / aylık (ayın 1'i 00:00) kayıp sınırı aşılınca o dönem bitene kadar yeni
giriş yok; dönem değişince kalkar (günlük kayıp kilidi gibi). Limit değiştirmek dönem sayacını ya da kilidi sıfırlamaz.
VaR/ES: 15m kapanışlarıyla tarihsel simülasyon (açık pozisyonlar + aday), √96 ile 1 güne ölçeklenir (iid varsayımı).
Eksik veri sıfır sayılmaz: yeterli mum yoksa UNRATED; ON'da UNRATED girişi engeller (fail-closed), SHADOW'da kaydedilir.
"""
from __future__ import annotations

import copy
import json
import math
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Istanbul")
MODES = ("OFF", "SHADOW", "ON")
BARS_PER_DAY = 96
MIN_BARS_VAR = 400          # ~4 gün 15m
MIN_BARS_CORR = 200

# alan: (etiket, tür, en az, en çok, None olabilir mi)
FIELDS = {
    "weekly_loss_limit_pct": ("Haftalık zarar limiti (% hafta başı özsermaye)", float, 0.1, 30.0, True),
    "monthly_loss_limit_pct": ("Aylık zarar limiti (% ay başı özsermaye)", float, 0.1, 50.0, True),
    "var_limit_pct": ("VaR tavanı (1 gün, % özsermaye)", float, 0.1, 50.0, True),
    "es_limit_pct": ("Expected Shortfall tavanı (1 gün, % özsermaye)", float, 0.1, 50.0, True),
    "var_confidence": ("VaR/ES güven düzeyi", float, 0.9, 0.995, False),
    "var_window_days": ("VaR/ES geçmiş penceresi (gün)", int, 4, 60, False),
    "corr_threshold": ("Korelasyon eşiği |ρ|", float, 0.3, 0.99, True),
    "max_correlated_positions": ("Aynı yönde korelasyonlu azami pozisyon", int, 1, 50, False),
    "corr_window_days": ("Korelasyon penceresi (gün)", int, 2, 60, False),
}
DEFAULTS = {"mode": "OFF", "weekly_loss_limit_pct": None, "monthly_loss_limit_pct": None, "var_limit_pct": None,
            "es_limit_pct": None, "var_confidence": 0.95, "var_window_days": 14, "corr_threshold": None,
            "max_correlated_positions": 1, "corr_window_days": 7}
# Gevşetme yönü: değeri büyütmek riski artırır mı?  (güven düzeyi ve pencere tersine/nötr)
LOOSER_IF_HIGHER = {"weekly_loss_limit_pct", "monthly_loss_limit_pct", "var_limit_pct", "es_limit_pct",
                    "corr_threshold", "max_correlated_positions"}


class PolicyError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------------- ayar dosyası
def validate(s: dict) -> list[str]:
    p = []
    if s.get("mode") not in MODES:
        p.append("mode OFF / SHADOW / ON olmalı")
    for k, (label, typ, lo, hi, nullable) in FIELDS.items():
        v = s.get(k)
        if v is None:
            if not nullable:
                p.append(f"{k} boş olamaz ({label})")
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and math.isnan(v)):
            p.append(f"{k} sayı olmalı ({label})")
            continue
        if typ is int and int(v) != v:
            p.append(f"{k} tam sayı olmalı")
        if not lo <= v <= hi:
            p.append(f"{k} {lo}..{hi} aralığında olmalı (gelen {v})")
    if not p and s["var_limit_pct"] is not None and s["es_limit_pct"] is not None and s["es_limit_pct"] < s["var_limit_pct"]:
        p.append("ES tavanı VaR tavanından küçük olamaz (ES >= VaR)")
    return p


def read(path) -> tuple[dict, dict, str | None]:
    """Döner: (geçerli ayar, dosya meta, hata).  Dosya yoksa varsayılan (OFF), hata None.  Bozuksa hata dolu."""
    path = Path(path)
    if not path.exists():
        return dict(DEFAULTS), {"version": 0, "history": []}, None
    try:
        d = oku_nesne(path, ad="risk_policy.json")
        s = {**DEFAULTS, **{k: v for k, v in (d.get("settings") or {}).items() if k in DEFAULTS}}
        unknown = set((d.get("settings") or {})) - set(DEFAULTS)
        p = validate(s) + ([f"bilinmeyen alan: {', '.join(sorted(unknown))}"] if unknown else [])
        if p:
            return dict(DEFAULTS), d, "; ".join(p)
        return s, d, None
    except (OSError, ValueError, AttributeError) as e:
        return dict(DEFAULTS), {}, f"okunamadı: {type(e).__name__}"


def diff(old: dict, new: dict) -> list[dict]:
    out = []
    for k in DEFAULTS:
        if k not in new or new[k] == old.get(k):
            continue
        o, n = old.get(k), new[k]
        if k == "mode":
            dr = "INCREASE" if o == "ON" else "DECREASE" if n == "ON" else "CHANGE"   # ON'dan çıkış = koruma azalır
        elif k in LOOSER_IF_HIGHER:
            dr = "INCREASE" if (n is None or (o is not None and n > o)) else "DECREASE"   # None = kural kapalı = gevşer
        else:
            dr = "CHANGE"
        out.append({"field": k, "label": FIELDS[k][0] if k in FIELDS else "Mod", "old": o, "new": n, "direction": dr})
    return out


def save(path, changes: dict, by: str, note: str = "") -> dict:
    """Yalnız kullanıcı çağırır (UI).  Döner: {"settings", "changes"}."""
    path = Path(path)
    cur, meta, err = read(path)
    if err and path.exists():
        cur = dict(DEFAULTS)                     # bozuk dosya: kullanıcının tam kaydıyla düzeltilir
    bad = set(changes) - set(DEFAULTS)
    if bad:
        raise PolicyError(f"bilinmeyen alan: {', '.join(sorted(bad))}")
    new = {**cur, **changes}
    for k in FIELDS:
        if FIELDS[k][1] is int and isinstance(new.get(k), float) and new[k] == int(new[k]):
            new[k] = int(new[k])
    p = validate(new)
    if p:
        raise PolicyError("; ".join(p))
    ch = diff(cur, new)
    if not ch:
        return {"settings": cur, "changes": []}
    hist = list((meta or {}).get("history") or [])[-199:]
    now = int(time.time() * 1000)
    hist.append({"at_ms": now, "by": by, "note": note, "changes": ch})
    doc = {"schema": 1, "settings": new, "version": int((meta or {}).get("version") or 0) + 1, "by": by,
           "updated_at_ms": now, "history": hist}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return {"settings": new, "changes": ch}


# ---------------------------------------------------------------------------------------------------- dönem durumu
def week_key(ts_ms: int) -> str:
    d = datetime.fromtimestamp(ts_ms / 1000, tz=TZ)
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def month_key(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000, tz=TZ).strftime("%Y-%m")


def period_end_ms(kind: str, ts_ms: int) -> int:
    d = datetime.fromtimestamp(ts_ms / 1000, tz=TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "week":
        e = d + timedelta(days=7 - d.weekday())
    else:
        e = (d.replace(day=1) + timedelta(days=32)).replace(day=1)
    return int(e.timestamp() * 1000)


class PolicyState:
    KEYS = ("week_key", "week_start", "month_key", "month_start", "weekly_lock", "monthly_lock")

    def __init__(self, path):
        self.path = Path(path)
        self.week_key = self.week_start = self.month_key = self.month_start = None
        self.weekly_lock = self.monthly_lock = None             # {"key", "since_ms", "loss_pct", "until_ms"}
        if self.path.exists():
            try:
                d = oku_nesne(self.path, ad="risk_policy.json")
                for k in self.KEYS:
                    setattr(self, k, d.get(k))
            except (OSError, ValueError):
                pass

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: getattr(self, k) for k in self.KEYS}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def losses(self, equity: float | None) -> dict:
        f = lambda s: None if (equity is None or not s) else (s - equity) / s * 100
        return {"weekly_loss_pct": f(self.week_start), "monthly_loss_pct": f(self.month_start)}

    def update(self, equity: float | None, now_ms: int, s: dict) -> list[str]:
        """Dönem başlangıcı + kilitler (kilit sayacı her modda tutulur; ENGEL yalnız ON'da)."""
        ch = []
        wk, mk = week_key(now_ms), month_key(now_ms)
        if wk != self.week_key:
            self.week_key, self.week_start = wk, equity
            ch.append("WEEK_START")
            if self.weekly_lock and self.weekly_lock.get("key") != wk:
                self.weekly_lock = None
                ch.append("WEEKLY_LOCK_RESET")
        if mk != self.month_key:
            self.month_key, self.month_start = mk, equity
            ch.append("MONTH_START")
            if self.monthly_lock and self.monthly_lock.get("key") != mk:
                self.monthly_lock = None
                ch.append("MONTHLY_LOCK_RESET")
        if equity is not None:
            if self.week_start is None:
                self.week_start = equity
                ch.append("WEEK_START_EQUITY_KNOWN")
            if self.month_start is None:
                self.month_start = equity
                ch.append("MONTH_START_EQUITY_KNOWN")
            ls = self.losses(equity)
            wl, ml = s.get("weekly_loss_limit_pct"), s.get("monthly_loss_limit_pct")
            if wl is not None and self.weekly_lock is None and ls["weekly_loss_pct"] >= wl:
                self.weekly_lock = {"key": wk, "since_ms": now_ms, "loss_pct": round(ls["weekly_loss_pct"], 4),
                                    "until_ms": period_end_ms("week", now_ms)}
                ch.append("WEEKLY_LOSS_LIMIT")
            if ml is not None and self.monthly_lock is None and ls["monthly_loss_pct"] >= ml:
                self.monthly_lock = {"key": mk, "since_ms": now_ms, "loss_pct": round(ls["monthly_loss_pct"], 4),
                                     "until_ms": period_end_ms("month", now_ms)}
                ch.append("MONTHLY_LOSS_LIMIT")
        if ch:
            self.save()
        return ch

    def locks(self, now_ms: int) -> list[str]:
        out = []
        if self.weekly_lock and self.weekly_lock.get("key") == week_key(now_ms):
            out.append("WEEKLY_LOSS_LIMIT")
        if self.monthly_lock and self.monthly_lock.get("key") == month_key(now_ms):
            out.append("MONTHLY_LOSS_LIMIT")
        return out

    def view(self, equity=None) -> dict:
        return {**{k: getattr(self, k) for k in self.KEYS}, **self.losses(equity)}


# ---------------------------------------------------------------------------------------------------- istatistik
def log_returns(closes: list[tuple[int, float]]) -> dict[int, float]:
    """closes: [(ts_ms, close)] (sıra önemsiz) -> {ts: log getiri (önceki kapanışa göre)}; ardışık olmayan atlanmaz,
    yalnız iki kapanış arası getiri olarak kalır (boşluk varsa o mum hiç yoktur; sıfır getiri UYDURULMAZ)."""
    xs = sorted((t, c) for t, c in closes if c and c > 0)
    return {xs[i][0]: math.log(xs[i][1] / xs[i - 1][1]) for i in range(1, len(xs))}


def aligned(rets: dict[str, dict[int, float]], syms: list[str], n: int) -> tuple[list[int], dict[str, list[float]]]:
    common = None
    for s in syms:
        ks = set(rets.get(s) or {})
        common = ks if common is None else common & ks
    ts = sorted(common or [])[-n:]
    return ts, {s: [rets[s][t] for t in ts] for s in syms}


def var_es(pnl: list[float], conf: float) -> tuple[float, float]:
    """Tarihsel VaR/ES (kayıp pozitif).  pnl: senaryo kâr/zararları."""
    xs = sorted(pnl)
    k = max(1, int(math.floor(len(xs) * (1 - conf) + 1e-9)))
    var = -xs[k - 1]
    es = -sum(xs[:k]) / k
    return max(var, 0.0), max(es, 0.0)


def corr(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((y - mb) ** 2 for y in b))
    if sa == 0 or sb == 0:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


def portfolio_risk(exposures: list[tuple[str, int, float]], rets: dict, conf: float, window_days: int,
                   equity: float) -> dict:
    """exposures: [(sembol, yön ±1, nominal USDT)].  Döner: {"status", "var_pct", "es_pct", "n", "missing"}."""
    if not exposures:
        return {"status": "OK", "var_pct": 0.0, "es_pct": 0.0, "n": 0, "missing": []}
    syms = sorted({e[0] for e in exposures})
    missing = [s for s in syms if len(rets.get(s) or {}) < MIN_BARS_VAR]
    if missing or not equity or equity <= 0:
        return {"status": "UNRATED", "missing": missing, "why": "yetersiz 15m mum" if missing else "özsermaye bilinmiyor"}
    ts, r = aligned(rets, syms, window_days * BARS_PER_DAY)
    if len(ts) < MIN_BARS_VAR:
        return {"status": "UNRATED", "missing": syms, "why": f"ortak mum {len(ts)} < {MIN_BARS_VAR}"}
    pnl = [sum(side * notional * (math.exp(r[s][i]) - 1) for s, side, notional in exposures) for i in range(len(ts))]
    v, e = var_es(pnl, conf)
    k = math.sqrt(BARS_PER_DAY)
    return {"status": "OK", "var_pct": v * k / equity * 100, "es_pct": e * k / equity * 100, "n": len(ts),
            "missing": [], "horizon": "1 gün (15m √96)"}


def correlated(candidate: tuple[str, int], positions: list[tuple[str, int]], rets: dict, thr: float,
               window_days: int) -> dict:
    """Aday ile aynı ETKİLİ yönde (ρ>thr aynı yön ya da ρ<-thr ters yön) olan açık pozisyonlar."""
    sym, side = candidate
    hits, unrated = [], []
    for ps, pside in positions:
        if ps == sym:
            continue
        if len(rets.get(sym) or {}) < MIN_BARS_CORR or len(rets.get(ps) or {}) < MIN_BARS_CORR:
            unrated.append(ps)
            continue
        ts, r = aligned(rets, [sym, ps], window_days * BARS_PER_DAY)
        if len(ts) < MIN_BARS_CORR:
            unrated.append(ps)
            continue
        rho = corr(r[sym], r[ps])
        if rho is None:
            unrated.append(ps)
            continue
        if rho * side * pside > thr:
            hits.append({"symbol": ps, "rho": round(rho, 3)})
    return {"hits": hits, "unrated": unrated}


# ---------------------------------------------------------------------------------------------------- karar
def check(*, candidate: dict | None, positions: list[dict], rets: dict, equity: float | None, s: dict,
          state: PolicyState, now_ms: int) -> dict:
    """candidate: {"symbol", "side": ±1, "notional"} ya da None (yalnız ölçüm).  positions: aynı biçim.
    Döner: {"mode", "would_block": [kod], "block": [kod] (yalnız ON), "metrics": {...}, "unrated": [...]}."""
    mode = s.get("mode", "OFF")
    out = {"mode": mode, "would_block": [], "block": [], "unrated": [], "metrics": {"at_ms": now_ms}}
    if mode == "OFF":
        return out
    wb = list(state.locks(now_ms))
    m = out["metrics"]
    m.update(state.losses(equity))
    ex = [(p["symbol"], p["side"], p["notional"]) for p in positions]
    need_var = s.get("var_limit_pct") is not None or s.get("es_limit_pct") is not None
    cur = portfolio_risk(ex, rets, s["var_confidence"], s["var_window_days"], equity or 0)
    m["portfolio"] = cur
    if candidate is not None:
        after = portfolio_risk(ex + [(candidate["symbol"], candidate["side"], candidate["notional"])], rets,
                               s["var_confidence"], s["var_window_days"], equity or 0)
        m["after"] = after
        if need_var:
            if after["status"] != "OK":
                wb.append("RISK_POLICY_VAR_UNRATED")
                out["unrated"].append({"rule": "VAR_ES", **{k: after.get(k) for k in ("missing", "why")}})
            else:
                if s.get("var_limit_pct") is not None and after["var_pct"] > s["var_limit_pct"]:
                    wb.append("VAR_LIMIT")
                if s.get("es_limit_pct") is not None and after["es_pct"] > s["es_limit_pct"]:
                    wb.append("ES_LIMIT")
        if s.get("corr_threshold") is not None:
            c = correlated((candidate["symbol"], candidate["side"]), [(p["symbol"], p["side"]) for p in positions],
                           rets, s["corr_threshold"], s["corr_window_days"])
            m["correlation"] = c
            if c["unrated"]:
                wb.append("RISK_POLICY_CORR_UNRATED")
                out["unrated"].append({"rule": "CORRELATION", "missing": c["unrated"]})
            if len(c["hits"]) >= s["max_correlated_positions"]:
                wb.append("CORRELATION_LIMIT")
    out["would_block"] = sorted(set(wb))
    if mode == "ON":
        out["block"] = out["would_block"]
    return out
