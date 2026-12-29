"""RISK gölge ölçümleri — RISK-001 kovaryans (klasik / EWMA / Ledoit-Wolf), RISK-004 Monte Carlo + block bootstrap
sermaye riski, RISK-005 Fractional Kelly + risk bütçesi red özeti, RISK-006 BTC/ETH/piyasa endeksi betası, funding,
tasfiye mesafesi, stres.
Piyasa endeksi: taranan evrenin (ilk 100) eşit ağırlıklı 15m log getiri ortalaması; eksik üyeli çubuk endekse girmez.

KARAR YOLU OKUMAZ: emir, risk motoru ve genişletilmiş politika bu çıktıyı kullanmaz (ikinci risk motoru değil).
Hesaplar statlib fonksiyonlarıyla yapılır (SM14-SM17, SM25); yeni istatistik motoru yok.
Varsayılan KAPALI: data/settings/risk_shadow.json {"enabled": false} — yalnız kullanıcı (UI) açar/kapatır.
Açıkken UI süreci her 15m kapanışından ~45 sn sonra koşar -> data/risk/shadow_latest.json + shadow_YYYYMM.jsonl.
Eksik veri sıfır sayılmaz: yeterli mum / işlem / funding yoksa ilgili bölüm UNRATED (neden + eksik sembol).
"""
from __future__ import annotations

import json
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

import numpy as np

from nmemobot.research.statlib import core as C
from nmemobot.research.statlib import core2 as C2
from nmemobot.risk import sizing as SZ

BAR_MS = 900_000
BARS_DAY = 96
N_BARS = 1500                 # ~15,6 gün 15m
MIN_BARS = 400                # kovaryans/bootstrap için ortak mum alt sınırı (policy_ext.MIN_BARS_VAR ile aynı)
MIN_TRADES = 30               # sermaye MC için kapanmış işlem alt sınırı
EWMA_LAMBDA = 0.94
SIMS = 2000
BLOCK = 16                    # 4 saatlik blok (15m)
CONF = (0.95, 0.99)
BTC_SHOCKS = (-0.20, -0.10, -0.05, 0.05, 0.10)
FACTOR_SHOCKS = {"BTCUSDT": BTC_SHOCKS, "ETHUSDT": (-0.20, -0.10, 0.10), "INDEX": (-0.20, -0.10, 0.10)}
FACTOR_LABEL = {"BTCUSDT": "BTC", "ETHUSDT": "ETH", "INDEX": "Endeks"}
INDEX_MIN_SHARE = 0.8         # bir 15m çubuğu endekse girer: üyelerin >= %80'inin ardışık getirisi varsa (yoksa çubuk düşer)
INDEX_MIN_MEMBERS = 20
REJ_WINDOW_DAYS = 7           # RISK-005 red gerekçesi penceresi
UNIFORM_ADVERSE = 0.10        # korelasyon 1 varsayımı: her pozisyon aleyhine %10
SEED = 11


# ------------------------------------------------------------------------------------------------ ayar
def settings_path(d) -> Path:
    return Path(d) / "settings" / "risk_shadow.json"


def read_settings(d) -> dict:
    try:
        v = oku_nesne(settings_path(d), ad="strategy_settings.json")
        return {"enabled": bool(v.get("enabled")), "by": v.get("by"), "updated_at_ms": v.get("updated_at_ms"),
                "history": v.get("history") or []}
    except (OSError, ValueError):
        return {"enabled": False, "by": None, "updated_at_ms": None, "history": []}


def save_settings(d, enabled: bool, by: str) -> dict:
    cur = read_settings(d)
    now = int(time.time() * 1000)
    hist = (cur["history"] + [{"at_ms": now, "by": by, "enabled": bool(enabled)}])[-50:]
    doc = {"enabled": bool(enabled), "by": by, "updated_at_ms": now, "history": hist}
    p = settings_path(d)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    return doc


# ------------------------------------------------------------------------------------------------ hesaplar (saf)
def log_rets(closes) -> dict[int, float]:
    xs = sorted((t, c) for t, c in closes or [] if c and c > 0)
    return {xs[i][0]: math.log(xs[i][1] / xs[i - 1][1]) for i in range(1, len(xs))
            if xs[i][0] - xs[i - 1][0] == BAR_MS}                   # ardışık olmayan çift getiri sayılmaz


def market_index(closes: dict[str, list[tuple[int, float]]]) -> dict:
    """Eşit ağırlıklı evren endeksi: her 15m çubuğunda üyelerin log getiri ortalaması.  Üyelerin < %80'inin getirisi
    olan çubuk ATLANIR (eksik üye sıfır sayılmaz, endeks uydurulmaz)."""
    rets = {s: r for s, r in ((s, log_rets(c)) for s, c in closes.items()) if r}
    n = len(rets)
    if n < INDEX_MIN_MEMBERS:
        return {"status": "UNRATED", "why": f"evren üyesi {n} < {INDEX_MIN_MEMBERS}", "members": n, "rets": {}}
    need = max(INDEX_MIN_MEMBERS, math.ceil(n * INDEX_MIN_SHARE))
    acc: dict[int, list[float]] = {}
    for r in rets.values():
        for t, x in r.items():
            acc.setdefault(t, []).append(x)
    out = {t: sum(v) / len(v) for t, v in acc.items() if len(v) >= need}
    ok = len(out) >= MIN_BARS
    return {"status": "OK" if ok else "UNRATED", "members": n, "min_members_per_bar": need, "bars": len(out),
            "dropped_bars": len(acc) - len(out), "rets": out,
            **({} if ok else {"why": f"endeks çubuğu {len(out)} < {MIN_BARS}"})}


def aligned_returns(closes: dict[str, list[tuple[int, float]]], syms: list[str],
                    extra: dict[str, dict[int, float]] | None = None) -> tuple[list[int], np.ndarray]:
    """Ortak zaman damgalarında log getiri matrisi (T x N).  Boşluk doldurulmaz: ortak olmayan mum düşer.
    extra: hazır getiri serileri (ör. INDEX); syms içinde adıyla yer alır."""
    extra = extra or {}
    rets = {s: extra[s] if s in extra else log_rets(closes.get(s)) for s in syms}
    common = sorted(set.intersection(*(set(rets[s]) for s in syms))) if syms else []
    return common, np.array([[rets[s][t] for s in syms] for t in common], float).reshape(len(common), len(syms))


def ewma_cov(R: np.ndarray, lam: float = EWMA_LAMBDA, seed_n: int = 50) -> np.ndarray:
    """RiskMetrics çok değişkenli EWMA (SM14'ün matris hâli): S_t = lam S_{t-1} + (1-lam) r r'."""
    S = np.cov(R[:seed_n], rowvar=False, ddof=1).reshape(R.shape[1], R.shape[1])
    for r in R[seed_n:]:
        S = lam * S + (1 - lam) * np.outer(r, r)
    return S


def covariances(R: np.ndarray, syms: list[str], w: np.ndarray, equity: float) -> dict:
    """RISK-001: üç tahminci; her biri için 1 günlük portföy σ (% özsermaye) ve parametrik VaR95 (normal)."""
    if R.shape[0] < MIN_BARS:
        return {"status": "UNRATED", "why": f"ortak mum {R.shape[0]} < {MIN_BARS}"}
    cl = C.covariance(R)
    lw = C.ledoit_wolf(R)
    mats = {"klasik": np.array(cl["cov"]) if cl["status"] == C.OK else None,
            "ewma": ewma_cov(R),
            "ledoit_wolf": np.array(lw["cov"]) if lw["status"] == C.OK else None}
    out = {"status": "OK", "n": int(R.shape[0]), "symbols": syms, "shrinkage": lw.get("shrinkage"), "estimators": {}}
    for k, S in mats.items():
        if S is None:
            out["estimators"][k] = {"status": "UNRATED"}
            continue
        sd = np.sqrt(np.clip(np.diag(S), 0, None))
        corr = S / np.outer(sd, sd) if (sd > 0).all() else None
        var_d = float(w @ S @ w) * BARS_DAY
        sig = math.sqrt(max(var_d, 0.0))
        out["estimators"][k] = {"status": "OK", "portfolio_sigma_1d_pct": sig / equity * 100,
                                "var95_param_1d_pct": 1.6449 * sig / equity * 100,
                                "vol_1d_pct": {s: float(v * math.sqrt(BARS_DAY) * 100) for s, v in zip(syms, sd)},
                                "corr": corr.round(3).tolist() if corr is not None else None}
    return out


def _var_es(pnl: np.ndarray, conf: float) -> tuple[float, float]:
    q = np.quantile(pnl, 1 - conf)
    tail = pnl[pnl <= q]
    return max(-float(q), 0.0), max(-float(tail.mean()) if tail.size else 0.0, 0.0)


def portfolio_sim(R: np.ndarray, w: np.ndarray, equity: float, cov: np.ndarray | None) -> dict:
    """RISK-004 (portföy): 1 günlük kâr/zarar dağılımı — block bootstrap (16 bar blok, satır = zaman, çapraz korelasyon
    korunur) ve Ledoit-Wolf kovaryanslı çok değişkenli normal Monte Carlo.  VaR/ES % özsermaye."""
    if R.shape[0] < MIN_BARS:
        return {"status": "UNRATED", "why": f"ortak mum {R.shape[0]} < {MIN_BARS}"}
    rng = np.random.default_rng(SEED)
    T = R.shape[0]
    nblk = -(-BARS_DAY // BLOCK)
    starts = rng.integers(0, T - BLOCK + 1, size=(SIMS, nblk))
    idx = (starts[:, :, None] + np.arange(BLOCK)).reshape(SIMS, -1)[:, :BARS_DAY]
    cum = R[idx].sum(axis=1)                                  # SIMS x N, 1 günlük log getiri
    boot = (np.expm1(cum) * w).sum(axis=1)
    out = {"status": "OK", "sims": SIMS, "block_bars": BLOCK, "horizon": "1 gün (96 x 15m)", "bootstrap": {}, "monte_carlo": {}}
    for c in CONF:
        v, e = _var_es(boot, c)
        out["bootstrap"][str(c)] = {"var_pct": v / equity * 100, "es_pct": e / equity * 100}
    if cov is not None:
        mu = R.mean(axis=0) * BARS_DAY
        z = rng.multivariate_normal(mu, cov * BARS_DAY, size=SIMS, method="eigh")
        mc = (np.expm1(z) * w).sum(axis=1)
        for c in CONF:
            v, e = _var_es(mc, c)
            out["monte_carlo"][str(c)] = {"var_pct": v / equity * 100, "es_pct": e / equity * 100}
    else:
        out["monte_carlo"] = {"status": "UNRATED", "why": "Ledoit-Wolf kovaryansı yok"}
    return out


def capital_risk(pnls: list[float], equity: float) -> dict:
    """RISK-004 (sermaye): kapanmış işlem sonuçlarının yeniden örneklenmesi (SM25) — iid ve 5'li blok bootstrap.
    Ufuk = son işlem sayısı kadar yeni işlem.  Geçmişin yeniden örneklenmesidir, tahmin değildir."""
    x = [float(p) for p in pnls if isinstance(p, (int, float)) and math.isfinite(p)]
    if len(x) < MIN_TRADES:
        return {"status": "UNRATED", "why": f"kapanmış işlem {len(x)} < {MIN_TRADES}", "n": len(x)}
    if not equity or equity <= 0:
        return {"status": "UNRATED", "why": "özsermaye bilinmiyor", "n": len(x)}
    out = {"status": "OK", "n": len(x), "methods": {}}
    for m in ("iid", "block"):
        r = C2.monte_carlo(x, simulation_count=SIMS, method=m, block_length=5, starting_equity=equity, random_seed=SEED)
        out["methods"][m] = {k: r.get(k) for k in ("max_drawdown_pct", "prob_loss_above_threshold", "prob_ruin",
                                                    "ending_equity_percentiles", "max_losing_streak")} if r["status"] == C.OK \
            else {"status": r["status"]}
    out["note"] = "kayıp eşiği %10, iflas eşiği %50 (özsermaye); geçmişin yeniden örneklenmesi"
    return out


def kelly(trades: list[dict], risk_pct: float | None) -> dict:
    """RISK-005: kapanmış işlemlerin R katsayılarından Fractional Kelly + kayıtlı risk yüzdesiyle karşılaştırma.
    Hesap risk/sizing.py'dedir (tek boyutlandırma aritmetiği; burada ikinci hesap kurulmaz)."""
    rs, info = SZ.r_multiples(trades or [])
    out = SZ.kelly_fraction(rs)
    out["r_data"] = info
    out["vs_setting"] = SZ.kelly_vs_setting(out, risk_pct)
    return out


REJ_LABEL = {"MIN_QTY": "asgari miktarın altında kaldı", "MIN_NOTIONAL": "asgari tutarın altında kaldı",
             "TOTAL_RISK_CAP": "toplam ayrılmış risk tavanı", "MAX_POSITIONS": "pozisyon sayısı tavanı",
             "SYMBOL_OPEN": "o sembolde pozisyon açık", "DRAWDOWN_LOCK": "düşüş kilidi",
             "DAILY_LOSS_LIMIT": "günlük zarar limiti", "LIQ_BUFFER_UNKNOWN": "tasfiye tamponu bilinmiyor",
             "ACCOUNT_STATE_UNKNOWN": "hesap durumu bilinmiyor", "STOP_INVALID": "stop geçersiz"}


def budget(decisions: list[dict], window_days: int) -> dict:
    """RISK-005: risk bütçesinin ve toplam limitlerin pratikte neyi engellediği — risk motorunun KENDİ red
    gerekçelerinin dağılımı (yeni kural kurmaz, yalnız sayar).  Denetimdeki '186 asgari miktar altı red'in karşılığı."""
    if not decisions:
        return {"status": "UNRATED", "why": "pencerede risk kararı yok", "window_days": window_days}
    rej: dict[str, int] = {}
    approved = 0
    for d in decisions:
        if d.get("decision") in ("APPROVED", "APPROVED_REDUCED"):
            approved += 1
            continue
        for c in d.get("reasons") or []:
            rej[c] = rej.get(c, 0) + 1
    n = len(decisions)
    top = sorted(rej.items(), key=lambda kv: -kv[1])
    return {"status": "OK", "window_days": window_days, "decisions": n, "approved": approved,
            "rejected": n - approved, "approved_pct": round(approved / n * 100, 2),
            "reasons": {k: {"count": v, "pct": round(v / n * 100, 2), "label": REJ_LABEL.get(k, k)} for k, v in top},
            "note": "risk motorunun kendi kayıtları; bütçe ya da limit değişikliği yalnız kullanıcı kararıyla olur"}


def betas(R: np.ndarray, syms: list[str], w: np.ndarray, equity: float,
          factors=("BTCUSDT", "ETHUSDT", "INDEX")) -> dict:
    """RISK-006: her sembolün BTC, ETH ve piyasa endeksine OLS betası (SM17) + beta ağırlıklı portföy maruziyeti."""
    out = {"status": "OK", "symbols": {}, "portfolio": {}}
    for mkt in factors:
        if mkt not in syms:
            out["portfolio"][mkt] = {"status": "UNRATED", "why": f"{FACTOR_LABEL.get(mkt, mkt)} serisi yok"}
            continue
        j = syms.index(mkt)
        tot, ok = 0.0, True
        for i, s in enumerate(syms):
            if s == "INDEX":
                continue
            b = C.beta(R[:, i], R[:, j])
            out["symbols"].setdefault(s, {})[mkt] = {k: b.get(k) for k in ("beta", "r2", "n")} if b["status"] == C.OK \
                else {"status": b["status"]}
            if w[i] != 0:
                if b["status"] != C.OK:
                    ok = False
                else:
                    tot += w[i] * b["beta"]
        out["portfolio"][mkt] = {"beta_exposure_usdt": tot, "beta_exposure_pct": tot / equity * 100} if ok \
            else {"status": "UNRATED", "why": "bir pozisyonun betası hesaplanamadı"}
    return out


def funding(positions: list[dict], fund: dict[str, list[dict]], equity: float) -> dict:
    """RISK-006: son funding oranıyla günlük taşıma maliyeti (+ ödeme, - alma).  Aralık funding kayıtlarından ölçülür
    (4 sa / 8 sa); kayıt yoksa UNRATED.  Uzun pozisyon pozitif oranda öder."""
    rows, tot, missing = [], 0.0, []
    for p in positions:
        recs = sorted((r for r in fund.get(p["symbol"]) or [] if r.get("fundingRate") not in (None, "")),
                      key=lambda r: int(r["fundingTime"]))
        if len(recs) < 2:
            missing.append(p["symbol"])
            continue
        tail = recs[-6:]
        gaps = sorted(int(b["fundingTime"]) - int(a["fundingTime"]) for a, b in zip(tail[:-1], tail[1:]))
        interval_h = round(gaps[len(gaps) // 2] / 3_600_000)
        if interval_h <= 0:
            missing.append(p["symbol"])
            continue
        rate = float(recs[-1]["fundingRate"])
        cost = p["side"] * p["notional"] * rate * (24 / interval_h)
        tot += cost
        rows.append({"symbol": p["symbol"], "rate": rate, "interval_h": interval_h, "cost_usdt_day": cost,
                     "at_ms": int(recs[-1]["fundingTime"])})
    st = "OK" if not missing else ("UNRATED" if not rows else "PARTIAL")
    return {"status": st, "positions": rows, "missing": missing,
            "total_usdt_day": tot if not missing else None,
            "total_pct_day": tot / equity * 100 if not missing and equity else None}


def stress(positions: list[dict], fbetas: dict[str, dict[str, float | None]], last_px: dict[str, float],
           equity: float) -> dict:
    """RISK-006: BTC, ETH ve piyasa endeksi şokları her pozisyona o faktöre betasıyla yayılır (doğrusal yaklaşım)
    + korelasyon-1 senaryosu (hepsi aleyhine %10).  Şokta tasfiye fiyatını geçen pozisyonlar listelenir."""
    sc = []
    unknown = sorted({f"{p['symbol']} ({FACTOR_LABEL.get(f, f)})" for f, bb in fbetas.items()
                      for p in positions if bb.get(p["symbol"]) is None})
    for f, k in [(f, k) for f in FACTOR_SHOCKS if f in fbetas for k in FACTOR_SHOCKS[f]]:
        pnl, liq = 0.0, []
        for p in positions:
            b = fbetas[f].get(p["symbol"])
            if b is None:
                continue
            mv = b * k
            pnl += p["side"] * p["notional"] * mv
            px, lq = last_px.get(p["symbol"]), p.get("liq_px")
            if px and lq:
                newpx = px * (1 + mv)
                if (p["side"] == 1 and newpx <= lq) or (p["side"] == -1 and newpx >= lq):
                    liq.append(p["symbol"])
        sc.append({"scenario": f"{FACTOR_LABEL.get(f, f)} {k:+.0%}", "factor": f, "pnl_usdt": pnl, "pnl_pct": pnl / equity * 100, "liquidated": liq})
    adv = -sum(p["notional"] for p in positions) * UNIFORM_ADVERSE
    sc.append({"scenario": f"hepsi aleyhine {UNIFORM_ADVERSE:.0%} (korelasyon 1)", "pnl_usdt": adv,
               "pnl_pct": adv / equity * 100, "liquidated": None})
    return {"status": "OK" if not unknown else "PARTIAL", "scenarios": sc, "beta_unknown": unknown,
            "method": "doğrusal beta yayılımı; stop emirleri ve kayma hesaba katılmaz (en kötü durum: stop çalışmaz)"}


def liquidation(positions: list[dict], last_px: dict[str, float]) -> dict:
    rows, unknown = [], []
    for p in positions:
        px, lq = last_px.get(p["symbol"]), p.get("liq_px")
        if not px or not lq:
            unknown.append(p["symbol"])
            continue
        dist = (px - lq) / px * 100 * p["side"]
        stop = p.get("stop")
        rows.append({"symbol": p["symbol"], "price": px, "liq_px": lq, "distance_pct": dist,
                     "stop_to_liq_pct": None if not stop else (stop - lq) / px * 100 * p["side"]})
    return {"status": "OK" if not unknown else ("UNRATED" if not rows else "PARTIAL"), "positions": rows,
            "missing": unknown, "min_distance_pct": min((r["distance_pct"] for r in rows), default=None),
            "note": "tasfiye fiyatı tahmini: bot kaldıraç ayarı + Binance bakım marjı kademesi (izole)"}


def compute(positions: list[dict], closes: dict[str, list[tuple[int, float]]], equity: float | None,
            trade_pnls: list[float], fund: dict[str, list[dict]], universe: dict[str, list] | None = None,
            trades: list[dict] | None = None, risk_pct: float | None = None,
            decisions: list[dict] | None = None, window_days: int = 7) -> dict:
    """positions: [{"symbol", "side": ±1, "notional", "liq_px"?, "stop"?}].  universe: evren üyelerinin 15m kapanışları
    (piyasa endeksi için; yoksa endeks UNRATED)."""
    out = {"positions": [{k: p.get(k) for k in ("symbol", "side", "notional")} for p in positions]}
    if not equity or equity <= 0:
        return {**out, "status": "UNRATED", "why": "özsermaye bilinmiyor"}
    out["capital"] = capital_risk(trade_pnls, equity)
    out["kelly"] = kelly(trades or [], risk_pct)                      # RISK-005
    out["budget"] = budget(decisions or [], window_days)              # RISK-005
    syms = sorted({p["symbol"] for p in positions} | {"BTCUSDT", "ETHUSDT"})
    have = [s for s in syms if len(closes.get(s) or []) > MIN_BARS]
    missing = [s for s in syms if s not in have]
    last_px = {s: max(closes[s])[1] for s in have}
    R_syms = have
    ts, R = aligned_returns(closes, R_syms) if R_syms else ([], np.zeros((0, 0)))
    pos_by = {}
    for p in positions:
        pos_by[p["symbol"]] = pos_by.get(p["symbol"], 0.0) + p["side"] * p["notional"]
    pos_missing = [s for s in pos_by if s in missing]
    w = np.array([pos_by.get(s, 0.0) for s in R_syms], float)
    out["data"] = {"bars": len(ts), "symbols": R_syms, "missing": missing,
                   "from_ms": ts[0] if ts else None, "to_ms": ts[-1] + BAR_MS if ts else None}
    if pos_missing:
        why = f"pozisyon mumu eksik: {', '.join(pos_missing)}"
        out["covariance"] = out["portfolio"] = {"status": "UNRATED", "why": why}
    else:
        out["covariance"] = covariances(R, R_syms, w, equity)
        lw = None
        if out["covariance"].get("status") == "OK":
            lw = C.ledoit_wolf(R)
            lw = np.array(lw["cov"]) if lw["status"] == C.OK else None
        out["portfolio"] = portfolio_sim(R, w, equity, lw) if positions else {"status": "OK", "note": "açık pozisyon yok"}
    idx = market_index(universe) if universe else {"status": "UNRATED", "why": "evren mumları yok", "rets": {}}
    out["index"] = {k: v for k, v in idx.items() if k != "rets"}
    b_syms = R_syms + (["INDEX"] if idx["status"] == "OK" else [])
    bts, bR = aligned_returns(closes, b_syms, {"INDEX": idx["rets"]}) if b_syms else ([], np.zeros((0, 0)))
    if len(bts) >= MIN_BARS:
        out["beta"] = betas(bR, b_syms, np.array([pos_by.get(s, 0.0) for s in b_syms], float), equity)
        out["beta"]["bars"] = len(bts)
        if idx["status"] != "OK":
            out["beta"]["portfolio"]["INDEX"] = {"status": "UNRATED", "why": idx.get("why")}
    else:
        out["beta"] = {"status": "UNRATED", "why": f"ortak mum {len(bts)} < {MIN_BARS}"}
    bsym = out["beta"].get("symbols") or {}
    fb = {f: {s: ((bsym.get(s) or {}).get(f) or {}).get("beta") for s in pos_by} for f in FACTOR_SHOCKS
          if f in b_syms and out["beta"]["status"] == "OK"}
    out["funding"] = funding(positions, fund, equity)
    out["liquidation"] = liquidation(positions, last_px)
    out["stress"] = stress(positions, fb or {"BTCUSDT": {s: None for s in pos_by}}, last_px, equity)
    out["status"] = "OK"
    return out


# ------------------------------------------------------------------------------------------------ koşucu (UI süreci)
class RiskShadow:
    """UI süreci iş parçacığı: açıkken her 15m kapanışından 45 sn sonra; elle 'şimdi hesapla' kapalıyken de çalışır."""

    def __init__(self, data_dir, api, clock=lambda: int(time.time() * 1000)):
        self.d, self.api, self.clock = Path(data_dir), api, clock
        self.out = self.d / "risk"
        self.last_bar = None
        self.last_error = None
        self._ucache: dict[str, list[tuple[int, float]]] = {}      # evren mumları (artımlı; her turda yalnız yeni çubuk)

    def latest(self) -> dict:
        try:
            return oku_nesne(self.out / "shadow_latest.json", ad="shadow_latest.json")
        except (OSError, ValueError):
            return {}

    def _closes(self, sym: str, t: int) -> list[tuple[int, float]]:
        r = self.api.candles({"symbol": sym, "interval": "15m", "from_ms": str(t - N_BARS * BAR_MS), "to_ms": str(t)})
        return [(int(c["t"]), float(c["c"])) for c in (r.get("candles") or []) if c["t"] + BAR_MS <= t]

    def _universe(self, t: int) -> dict[str, list[tuple[int, float]]]:
        """Taranan evren (botun taze feed durum dosyaları) — her üye için 15m kapanışlar, artımlı çekilir."""
        members = set()
        for f in self.api.feeds():
            if not f.get("_stale") and isinstance(f.get("symbols"), dict):
                members |= {m.split(".")[0].removesuffix("-PERP") for m in f["symbols"]}
        for m in list(self._ucache):
            if m not in members:
                del self._ucache[m]
        for m in sorted(members):
            have = self._ucache.get(m) or []
            start = have[-1][0] + BAR_MS if have else t - N_BARS * BAR_MS
            if start + BAR_MS > t:
                continue
            r = self.api.candles({"symbol": m, "interval": "15m", "from_ms": str(start), "to_ms": str(t)})
            new = [(int(c["t"]), float(c["c"])) for c in (r.get("candles") or []) if c["t"] + BAR_MS <= t]
            self._ucache[m] = (have + [x for x in new if not have or x[0] > have[-1][0]])[-N_BARS:]
        return {m: self._ucache[m] for m in members if self._ucache.get(m)}

    def _funding(self, sym: str) -> list[dict]:
        p = self.d / "market" / "funding" / f"{sym}.jsonl"
        out = []
        try:
            for line in p.read_text(encoding="utf-8").splitlines()[-20:]:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
        except OSError:
            pass
        return out

    def run_once(self, force=False) -> dict:
        if not force and not read_settings(self.d)["enabled"]:
            return {"ran": False, "note": "kapalı (Risk › Risk gölge ölçümleri)"}
        t = self.clock()
        ex, why = self.api.execution()
        if ex is None:
            self.last_error = why
            return {"ran": False, "error": why}
        poss = [{"symbol": p["symbol"], "side": 1 if p.get("side") == "LONG" else -1,
                 "notional": float(p["qty"]) * float(p["avg_px"]), "liq_px": p.get("liq_px"), "stop": p.get("stop")}
                for p in ex.get("positions") or [] if p.get("qty") and p.get("avg_px")]
        syms = sorted({p["symbol"] for p in poss} | {"BTCUSDT", "ETHUSDT"})
        closes = {s: self._closes(s, t) for s in syms}
        tr = sorted(self.api.closed_trades(), key=lambda x: x.get("exit_ms") or 0)[-500:]
        pnls = [x["realized_usdt"] for x in tr if x.get("realized_usdt") is not None]
        res = compute(poss, closes, ex.get("equity"), pnls, {p["symbol"]: self._funding(p["symbol"]) for p in poss},
                      universe=self._universe(t), trades=tr, risk_pct=self._risk_pct(),
                      decisions=self._decisions(t, REJ_WINDOW_DAYS), window_days=REJ_WINDOW_DAYS)
        doc = {"at_ms": t, "bar_close_ms": (t // BAR_MS) * BAR_MS, "equity": ex.get("equity"), **res,
               "note": "GÖLGE: karar yolu (emir, risk motoru, politika) bu çıktıyı okumaz"}
        self.out.mkdir(parents=True, exist_ok=True)
        tmp = self.out / "shadow_latest.tmp"
        tmp.write_text(json.dumps(doc, ensure_ascii=False, default=float), encoding="utf-8")
        os.replace(tmp, self.out / "shadow_latest.json")
        with open(self.out / f"shadow_{datetime.now(timezone.utc):%Y%m}.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(doc, ensure_ascii=False, default=float) + "\n")
        self.last_bar, self.last_error = doc["bar_close_ms"], None
        return {"ran": True, "at_ms": t}

    def _risk_pct(self) -> float | None:
        """Kullanıcının KAYITLI işlem başı risk yüzdesi (yalnız okunur; gölge hiçbir limiti değiştirmez)."""
        try:
            from nmemobot.risk.limits import effective
            lim, _ = effective(self.d / "settings" / "risk_limits.json")
            return float(lim["risk_per_trade_pct"])
        except Exception:                                    # bozuk/eksik limit dosyası gölgeyi durdurmaz
            return None

    def _decisions(self, t: int, days: int) -> list[dict]:
        """Risk motorunun son `days` gündeki kendi kararları (defterden; yeniden hesaplanmaz)."""
        t0 = t - days * 86_400_000
        out = []
        rd = getattr(self.api, "ledger", None)
        if not callable(rd):                                 # defter okunamıyorsa bölüm UNRATED olur, gölge durmaz
            return out
        for r in rd():
            if r.get("t") != "risk_decision":
                continue
            ms = r.get("at_ms")
            if ms is None:
                from nmemobot.api.api import iso_ms
                ms = iso_ms(r.get("at"))
            if ms is None or ms >= t0:
                out.append(r)
        return out

    def due(self) -> bool:
        t = self.clock()
        bar = (t // BAR_MS) * BAR_MS
        return bar != self.last_bar and t - bar >= 45_000 and read_settings(self.d)["enabled"]
