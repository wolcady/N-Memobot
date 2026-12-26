"""N5-03 Otomatik Backtest: Optuna denemelerini TEK backtest motoruna (nmemobot.research.backtest.run, Nautilus) bağlar.

Kaynak: wolcady/Memobot optimizer/runner.py @ 4513deb (akış TAŞI; eski run_one yerine canlıyla aynı kod).
Akış:
  1. Dönem bölünür: arama (IS) = [baslangic, oos)  ·  dokunulmamış OOS = [oos, bitis) - arama OOS'u HİÇ görmez.
  2. Her deneme: kullanıcının ayar klasörünün GEÇİCİ kopyasında yalnız o stratejinin params'ı değişir -> backtest
     (IS).  Kullanıcının ayar dosyası değişmez.  Hedef = günlük getiri Sharpe; < MIN_TRADES ise orantılı ceza.
  3. İlk deneme mevcut ayardır (enqueue) -> mevcut ayar da aynı ölçütle puanlanır.
  4. En iyi N aday: DSR (deneme sayısı düzeltmeli), PBO (CSCV, en iyi N'in günlük getiri matrisi), dilim tutarlılığı.
  5. Mevcut ayar ve en iyi aday OOS'ta ayrıca koşturulur -> kabul kapıları (gates.evaluate) + §9.3 olgunluk
     (gates.maturity).  Sonuç data/tuning/opt_<sid>_<zaman>.json + latest_<sid>.json.  HİÇBİR AYAR YAZILMAZ:
     uygulama N5-05 'canlıya al' onayıyla (kullanıcı).
"""
from __future__ import annotations

import json
import math
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from nmemobot.research.optimize import gates as GT
from nmemobot.research.optimize import perf
from nmemobot.research.optimize import validate as V
from nmemobot.research.optimize.space import search_space_view

DAY = 86_400_000
MIN_TRADES = 20
TOP_N_FOR_PBO = 10
GROUP_CLASSES = {"S17_COINTEGRATION_PAIRS": "nmemobot.strategies.s17_19:S17CointPairs",
                 "S19_CROSS_SECTIONAL_MOMENTUM": "nmemobot.strategies.s17_19:S19CrossSectionalMomentum"}


def strategy_class(sid: str):
    from nmemobot.strategies.host import PORTED, load_class
    path = PORTED.get(sid) or GROUP_CLASSES.get(sid)
    if path is None:
        raise ValueError(f"{sid}: taşınmış strateji değil")
    return load_class(path)


def ms(d: str) -> int:
    return int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp() * 1000)


def trades_of(rep: dict, sid: str) -> list[dict]:
    return [t for t in rep.get("closed_trades") or [] if t.get("src") == sid and t.get("net") is not None]


def funding_cost(t: dict, funding: dict | None) -> float | None:
    """Açık kaldığı süredeki funding (LONG pozitif oranı öder).  Nominal = giriş fiyatı x miktar (mark yerine giriş:
    yaklaşım, raporda yazılı).  Sembolün funding geçmişi yoksa None (sıfır sayılmaz)."""
    rows = (funding or {}).get(t.get("sym"))
    if not rows:
        return None
    gap = 9 * 3_600_000                                  # funding aralığı en çok 8 saat: kapsam dışı = bilinmiyor
    if rows[0][0] > (t.get("opened_ms") or 0) + gap or rows[-1][0] < (t.get("at_ms") or 0) - gap:
        return None
    sd = 1 if t.get("side") == "LONG" else -1
    n = float(t.get("qty") or 0) * float(t.get("avg_px_open") or 0)
    return sum(sd * n * float(r) for ts, r in rows if (t.get("opened_ms") or 0) < ts <= (t.get("at_ms") or 0))


def stats(trades: list[dict], start_ms: int, end_ms: int, balance: float, funding: dict | None) -> dict:
    """Kapanmış işlemlerden: işlem, net, maliyetli PF (funding dahilse), kapanış bazlı en büyük düşüş, en kötü gün,
    günlük getiriler (takvim günü ızgarası: işlem olmayan gün getirisi 0 - gerçek, uydurma değil)."""
    ts = sorted(trades, key=lambda x: x["at_ms"])
    fc = [funding_cost(t, funding) for t in ts]
    f_ok = all(x is not None for x in fc) if ts else funding is not None
    nets = [float(t["net"]) - (f or 0.0) for t, f in zip(ts, fc)]
    win, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x <= 0)
    days = max(1, (end_ms - start_ms) // DAY)
    eq, curve, by_day = balance, [(start_ms, balance)], {}
    for t, n in zip(ts, nets):
        eq += n
        curve.append((t["at_ms"], eq))
        d = (t["at_ms"] - start_ms) // DAY
        by_day[d] = by_day.get(d, 0.0) + n
    daily, e = [], balance
    for d in range(days):
        n = by_day.get(d, 0.0)
        daily.append(n / e if e > 0 else 0.0)
        e += n
    peak, mdd = balance, 0.0
    for _, v in curve:
        peak = max(peak, v)
        mdd = max(mdd, (peak - v) / peak * 100 if peak > 0 else 0.0)
    worst = None
    e = balance
    for d in range(days):
        n = by_day.get(d, 0.0)
        if n < 0 and e > 0:
            worst = max(worst or 0.0, -n / e * 100)
        e += n
    qs = perf.quantstats_like(curve, balance)
    return {"trades": len(ts), "net_usdt": round(sum(nets), 4), "days": int(days),
            "win_rate": round(sum(1 for x in nets if x > 0) / len(nets), 4) if nets else None,
            "profit_factor_cost": (round(win / loss, 4) if loss > 0 else None) if f_ok else None,
            "funding_included": bool(f_ok), "max_drawdown_pct": round(mdd, 4), "worst_day_loss_pct":
                None if worst is None else round(worst, 4), "sharpe": qs.get("sharpe") if qs.get("status") == "OK" else None,
            "daily_returns": daily, "net_return_pct": round(sum(nets) / balance * 100, 4) if balance else None}


class Evaluator:
    """Bir stratejinin params'ını geçici ayar kopyasında değiştirip TEK motorla backtest eder."""

    def __init__(self, base_spec, sid: str, backtest_run=None):
        from nmemobot.research import backtest as B
        self.B, self.spec, self.sid = B, base_spec, sid
        self.run_fn = backtest_run or B.run
        self.base = json.loads((Path(base_spec.settings_dir) / "strategy_settings.json").read_text(encoding="utf-8"))
        self.current = dict(((self.base.get("strategies") or {}).get(sid) or {}).get("params") or {})

    def __call__(self, params: dict, start: str, end: str) -> dict:
        from dataclasses import replace
        tmp = Path(tempfile.mkdtemp(prefix="nm_opt_"))
        try:
            for f in self.B.SETTINGS_FILES:
                src = Path(self.spec.settings_dir) / f
                if src.exists() and f != "strategy_settings.json":
                    shutil.copyfile(src, tmp / f)
            ss = json.loads(json.dumps(self.base))
            cfg = ss.setdefault("strategies", {}).setdefault(self.sid, {})
            cfg["params"], cfg["active"] = dict(params), True
            (tmp / "strategy_settings.json").write_text(json.dumps(ss, ensure_ascii=False), encoding="utf-8")
            rep = self.run_fn(replace(self.spec, settings_dir=str(tmp), start=start, end=end, strategies=[self.sid],
                                      out_dir=None))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if rep.get("error"):
            return {"error": rep["error"], "trades": []}
        return {"trades": trades_of(rep, self.sid)}


def optimize(base_spec, sid: str, oos_start: str, n_trials: int = 50, seed: int = 42, timeout_s: float | None = None,
             risk_limits: dict | None = None, out_dir: str | None = None, backtest_run=None, gates: dict | None = None,
             on_trial=None) -> dict:
    from nmemobot.research.optimize.study import run_study
    cls = strategy_class(sid)
    ev = Evaluator(base_spec, sid, backtest_run)
    s0, s1, s2 = ms(base_spec.start), ms(oos_start), ms(base_spec.end)
    if not s0 < s1 < s2:
        raise ValueError("baslangic < oos < bitis olmalı (OOS aramada hiç kullanılmaz)")
    bal, fund = base_spec.balance_usdt, base_spec.funding
    cur_full = {k: d["default"] for k, d in cls.PARAMS.items()} | ev.current
    results: list[dict] = []

    tunable = set(search_space_view(cls))

    def evaluate(params: dict) -> dict:
        params = {**params, **{k: v for k, v in cur_full.items() if k not in tunable}}   # aranmayan = kullanıcının
        r = ev(params, base_spec.start, oos_start)
        if r.get("error"):
            out = {"params": params, "objective": None, "error": r["error"]}
        else:
            st = stats(r["trades"], s0, s1, bal, fund)
            obj = st["sharpe"]
            if obj is not None and st["trades"] < MIN_TRADES:
                obj *= st["trades"] / MIN_TRADES               # az işlemle şanslı sonucu cezalandır (eski kural)
            out = {"params": params, "objective": obj, "stats": st, "trades": r["trades"]}
        results.append(out)
        return out

    so = run_study(cls, evaluate, n_trials, seed=seed, timeout_s=timeout_s, enqueue=[
        {k: v for k, v in cur_full.items() if k in search_space_view(cls)}], on_trial=on_trial)
    meta = so["trials_meta"]
    ranked = [meta[n] for n in so["ranked_trial_numbers"] if meta.get(n, {}).get("objective") is not None]
    n_done = so["n_trials_completed"]
    pbo = V.pbo_of_top([r["stats"]["daily_returns"] for r in ranked[:TOP_N_FOR_PBO]])
    best = []
    for i, r in enumerate(ranked[:3]):
        dsr = V.dsr_of_best(r["stats"]["daily_returns"], n_done)
        fc = V.fold_consistency([{"status": "CLOSED", "net_usdt": float(t["net"]), "entry_ms": t.get("opened_ms")}
                                 for t in r["trades"]], s0, s1)
        best.append({"rank": i + 1, "params": r["params"], "objective": r["objective"],
                     "metrics": {k: v for k, v in r["stats"].items() if k != "daily_returns"},
                     "quantstats": {"status": "OK" if r["stats"]["sharpe"] is not None else "INSUFFICIENT",
                                    "sharpe": r["stats"]["sharpe"]},
                     "dsr": dsr, "fold_consistency": fc,
                     "verdict": V.verdict(dsr, pbo, fc.get("consistency"))})
    base_is = results[0] if results else None                 # ilk deneme = mevcut ayar (enqueue)
    res = {"strategy": sid, "created_utc": datetime.now(timezone.utc).isoformat(), "engine": "nmemobot.research.backtest (Nautilus)",
           "window": {"start": base_spec.start, "oos_start": oos_start, "end": base_spec.end},
           "n_trials": n_trials, "n_completed": n_done, "importances": so["importances"],
           "search_space": search_space_view(cls), "pbo": pbo, "best": best,
           "baseline": {"params": ev.current, "in_sample": {"sharpe": (base_is or {}).get("stats", {}).get("sharpe")}
                        if base_is and base_is.get("stats") else {"error": "mevcut ayar IS'te ölçülemedi"}}}
    oos_cand = oos_base = None
    if best:
        oc = ev(best[0]["params"], oos_start, base_spec.end)
        ob = ev(cur_full, oos_start, base_spec.end)
        oos_cand = None if oc.get("error") else stats(oc["trades"], s1, s2, bal, fund)
        oos_base = None if ob.get("error") else stats(ob["trades"], s1, s2, bal, fund)
        days = (s2 - s1) // DAY

        def view(st):
            return None if st is None else {"metrics": {k: v for k, v in st.items() if k != "daily_returns"},
                                            "sharpe": st["sharpe"]}
        res["holdout"] = {"start": oos_start, "end": base_spec.end, "days": days,
                          "candidates": [{"rank": 1, **(view(oos_cand) or {"error": oc.get("error")})}]}
        res["baseline"]["holdout"] = view(oos_base) or {"error": ob.get("error")}
    res["gates"] = GT.evaluate(res, gates)
    d = (best[0]["dsr"] or {}).get("dsr") if best and (best[0]["dsr"] or {}).get("status") == "OK" else None
    p = pbo.get("pbo") if pbo.get("status") == "OK" else None
    res["maturity"] = {"candidate": GT.maturity({k: v for k, v in (oos_cand or {}).items() if k != "daily_returns"},
                                                d, p, risk_limits),
                       "baseline": GT.maturity({k: v for k, v in (oos_base or {}).items() if k != "daily_returns"},
                                               None, None, risk_limits)}
    res["note"] = ("Hiçbir ayar yazılmadı. Aday ancak kabul kapılarından geçer ve kullanıcı 'canlıya al' (N5-05) ile "
                   "onaylarsa uygulanır. Funding nominali giriş fiyatıyla yaklaşık; kayma 1 tick varsayım.")
    if out_dir:
        od = Path(out_dir)
        od.mkdir(parents=True, exist_ok=True)
        name = f"opt_{sid}_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
        txt = json.dumps(res, ensure_ascii=False, indent=1, default=str)
        (od / name).write_text(txt, encoding="utf-8")
        (od / f"latest_{sid}.json").write_text(txt, encoding="utf-8")
        res["file"] = str(od / name)
    return res
