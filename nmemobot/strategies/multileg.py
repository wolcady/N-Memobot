"""S17 / S19 çok bacaklı karar servisleri (saf; emir göndermez).

Kaynak: wolcady/Memobot backtest/multileg_bt.py run_s17 / run_s19 döngü gövdeleri @ 4513deb (TAŞI).
Eski kodda S17/S19 kararları yalnız bu backtest döngüsünde vardı (canlıda NOT_CONNECTED).  Burada döngü gövdesi
olduğu gibi bir saatlik adıma (step) bölündü; geleceğe bakan üç yer çağrıyla verilir:
  next_ok(sym)   -> sonraki mumda işlem yapılabilir mi (backtest: sonraki 1h mum var mı; canlı: True)
  price_fn(sym)  -> giriş fiyatı (backtest: sonraki mumun açılışı; canlı: son kapanış = referans)
  hit_fn(o, leg_sym, leg) -> S17 felaket stopu mum içinde değdi mi (backtest; canlıda borsadaki stop emri, None)
Sonuç olaylar listesidir; GroupHost bunları ExecutionCore'a niyet olarak yollar (Risk + kill switch oradan).
Eşlik: tests/test_multileg.py eski run_s17/run_s19 ile aynı veride birebir aynı işlemleri üretir.

bars: {sembol: {saat_açılış_ms: (o, h, l, c, quote_volume)}} - yalnız TAM saatler (eksik mum doldurulmaz).
"""
from __future__ import annotations

import numpy as np

from nmemobot.strategies import pairs_s17 as P
from nmemobot.strategies import xs_s19 as X

H = 3_600_000
SPREAD_ASSUMED_BPS = 2.0
S17 = "S17_COINTEGRATION_PAIRS"
S19 = "S19_CROSS_SECTIONAL_MOMENTUM"


def meta_at(bars, t, syms):
    """Karar anındaki likidite yalnız GEÇMİŞ 24 mumdan (quote hacmi); spread sabit varsayım (eski kodla aynı)."""
    out = {}
    for s in syms:
        qv = [bars[s][t - k * H][4] for k in range(24) if (t - k * H) in bars[s]]
        out[s] = {"tradable": t in bars[s], "quote_volume": sum(qv) if len(qv) >= 20 else 0.0,
                  "spread_bps": SPREAD_ASSUMED_BPS}
    for i, s in enumerate(sorted(out, key=lambda x: -out[x]["quote_volume"])):
        out[s]["liquidity_rank"] = i + 1
    return out


def atr(bars_s, t, n=14):
    rows = [bars_s.get(t - k * H) for k in range(n, -1, -1)]
    if any(r is None for r in rows):
        return None
    trs = [max(rows[i][1] - rows[i][2], abs(rows[i][1] - rows[i - 1][3]), abs(rows[i][2] - rows[i - 1][3]))
           for i in range(1, len(rows))]
    return sum(trs) / len(trs)


def _f(x):
    return float(x) if isinstance(x, (np.floating, np.integer)) else x


def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    return _f(o)


# ============================================================================================== S17
class S17Service:
    """Eşbütünleşik parite: keşif (24 saatte bir), açık çiftlerin çıkışı, yeni girişler - eski sırayla."""
    sid = S17

    def __init__(self, p: dict | None = None, budget_usdt: float = 10.0, max_gross: float = 2000.0):
        self.p = {**P.DEFAULTS, **(p or {})}
        self.budget_usdt, self.max_gross = float(budget_usdt), float(max_gross)
        self.need = P.training_bars(self.p)
        self.lb = int(self.p["z_lookback"])
        self.models: list[dict] = []
        self.open_: dict[str, dict] = {}
        self.disc_log: list[dict] = []
        self.last_disc = None
        self.z_prev: dict[str, float] = {}
        self.last_t = None

    def warm_hours(self) -> int:
        return self.need + 5

    @staticmethod
    def _closes(bars, s, t, n):
        return {k: bars[s][k][3] for k in range(t - (n - 1) * H, t + H, H) if k in bars[s]}

    def step(self, bars, syms, t, nxt, *, next_ok, price_fn, hit_fn=None, members_fn=None) -> list[dict]:
        p, need, lb = self.p, self.need, self.lb
        ev: list[dict] = []
        self.last_t = t
        if self.last_disc is None or t - self.last_disc >= p["discovery_interval_h"] * H:
            self.last_disc = t
            mem = members_fn(t) if members_fn else None
            ds = syms if members_fn is None else [s for s in syms if mem is not None and s in mem]
            why = None
            if members_fn is not None and (mem is None or len(ds) < 2):
                why = "UNIVERSE_HISTORY_MISSING" if mem is None else "TOO_FEW_MEMBERS"
                series, d = {}, {"pairs": [], "n_tested": 0}
            else:
                series = {s: self._closes(bars, s, t, need + 5) for s in ds}
                d = P.discover_pairs(series, meta_at(bars, t, ds), p)
            ranked = sorted(d["pairs"], key=lambda x: (x.get("fdr_adjusted_p") or x["eg_pvalue"] or 1))
            used, self.models = set(), []
            for x in ranked:
                if x["a"] in used or x["b"] in used:
                    continue
                self.models.append(x["model"])
                used |= {x["a"], x["b"]}
                if len(self.models) >= int(p["max_active_pairs"]):
                    break
            self.disc_log.append({"t": t, "tested": d["n_tested"], "eligible": len(d["pairs"]),
                                  "selected": [f"{m['a']}/{m['b']}" for m in self.models], **({"status": why} if why else {})})
            del self.disc_log[:-50]
            for key, o in list(self.open_.items()):
                m = o["model"]
                ts, pa, pb, _ = P.align(series.get(m["a"], {}), series.get(m["b"], {}))
                o["refit"] = P.test_pair(pa[-need:], pb[-need:], p) if len(pa) >= need else None
        # ---- açık çiftler: çıkış (t mumunda karar)
        for key, o in list(self.open_.items()):
            if o.get("pending"):
                continue                                   # canlı: bacaklar henüz dolmadı
            m = o["model"]
            a, b = m["a"], m["b"]
            ca, cb = self._closes(bars, a, t, lb + 1), self._closes(bars, b, t, lb + 1)
            ks = sorted(set(ca) & set(cb))
            if t not in ks or not next_ok(a) or not next_ok(b):
                continue
            sp = np.log([ca[k] for k in ks]) - m["alpha"] - m["beta"] * np.log([cb[k] for k in ks])
            z = P.zscore_now(sp, lb)["z"]
            o["bars_held"] += 1
            hit = None
            if hit_fn is not None:
                for leg, s in (("A", a), ("B", b)):
                    if hit_fn(o, s, leg):
                        hit = leg
            ex = {"exit": True, "reason": "CATASTROPHIC_LEG_STOP"} if hit else \
                P.exit_decision(o["side"], o["z_prev"], z, o["bars_held"], p, m, refit=o.pop("refit", None))
            o["z_prev"] = z
            if ex["exit"]:
                ev.append({"kind": "GROUP_EXIT", "strategy": self.sid, "key": key, "group_id": o["group_id"],
                           "reason": ex["reason"], "hit": hit, "z": _f(z), "state": o})
                del self.open_[key]
        # ---- girişler
        for m in self.models:
            key = f"{m['a']}/{m['b']}"
            a, b = m["a"], m["b"]
            ca, cb = self._closes(bars, a, t, lb + 1), self._closes(bars, b, t, lb + 1)
            ks = sorted(set(ca) & set(cb))
            if len(ks) < lb + 1 or t not in ks:
                self.z_prev.pop(key, None)
                continue
            sp = np.log([ca[k] for k in ks]) - m["alpha"] - m["beta"] * np.log([cb[k] for k in ks])
            zz = P.zscore_now(sp, lb)
            z, zp = zz["z"], self.z_prev.get(key)
            self.z_prev[key] = z
            if key in self.open_ or any(s in (oo["model"]["a"], oo["model"]["b"]) for oo in self.open_.values() for s in (a, b)):
                continue
            if len(self.open_) >= int(p["max_active_pairs"]) or not next_ok(a) or not next_ok(b):
                continue
            ed = P.entry_decision(zp, z, p)
            if not ed["side"]:
                continue
            pa_, pb_ = price_fn(a), price_fn(b)
            if pa_ is None or pb_ is None:
                continue
            sz = P.size_to_budget(self.budget_usdt, ed["side"], m["beta"], zz["std"], abs(z), p["stop_z"], pa_, pb_,
                                  1e-12, 1e-12, p, max_gross=self.max_gross)
            if sz.get("status") != "OK":
                continue
            sa = 1 if ed["side"] == "LONG_SPREAD" else -1
            sl = P.catastrophic_stops(ed["side"], pa_, pb_, zz["std"], p["stop_z"], m["beta"])
            gid = f"S17:{key}:{nxt}"
            o = {"group_id": gid, "model": m, "side": ed["side"], "entry_ms": nxt, "z_entry": z, "z_prev": z,
                 "bars_held": 0, "qty": {"A": sz["qty_a"], "B": sz["qty_b"]}, "entry": {"A": pa_, "B": pb_},
                 "sides": {"A": sa, "B": -sa}, "stops": {"A": sl[0], "B": sl[1]}, "risk_usdt": sz["risk"]["risk_usdt"]}
            self.open_[key] = o
            ev.append({"kind": "GROUP_ENTER", "strategy": self.sid, "key": key, "group_id": gid, "signal_type": "PAIR",
                       "on_leg_stop": "CLOSE_GROUP", "z": _f(z),
                       "legs": [{"symbol": a, "side": "LONG" if sa == 1 else "SHORT", "qty": _f(sz["qty_a"]),
                                 "ref_price": _f(pa_), "stop": _f(sl[0]), "target": None},
                                {"symbol": b, "side": "SHORT" if sa == 1 else "LONG", "qty": _f(sz["qty_b"]),
                                 "ref_price": _f(pb_), "stop": _f(sl[1]), "target": None}],
                       "state": o})
        return ev

    # ---- canlı geri bildirim (ExecutionCore -> nm.group)
    def mark_pending(self, key):
        if key in self.open_:
            self.open_[key]["pending"] = True

    def on_opened(self, key, fills: dict | None = None):
        o = self.open_.get(key)
        if o is None:
            return
        o.pop("pending", None)
        for leg, s in (("A", o["model"]["a"]), ("B", o["model"]["b"])):
            f = (fills or {}).get(s)
            if f:
                o["entry"][leg], o["qty"][leg] = float(f["px"]), float(f["qty"])

    def on_closed(self, key):
        self.open_.pop(key, None)

    def restore(self, key, state: dict):
        self.open_[key] = state

    def view(self) -> dict:
        return {"strategy": self.sid, "models": [{"pair": f"{m['a']}/{m['b']}", "beta": _f(m.get("beta")),
                                                  "half_life_bars": _f(m.get("half_life_bars")),
                                                  "eg_pvalue": _f(m.get("eg_pvalue"))} for m in self.models],
                "open": [{"key": k, "group_id": o["group_id"], "side": o["side"], "bars_held": o["bars_held"],
                          "z_entry": _f(o["z_entry"]), "z_prev": _f(o["z_prev"]), "pending": bool(o.get("pending"))}
                         for k, o in self.open_.items()],
                "last_discovery": self.disc_log[-1] if self.disc_log else None, "last_t": self.last_t}


# ============================================================================================== S19
class S19Service:
    """Kesitsel momentum: yeniden dengeleme anında sıra -> plan (çıkış + giriş).  Bacak stop/hedefi borsada
    (backtest: test düzeneği mum içinde denetler ve on_leg_closed çağırır)."""
    sid = S19

    def __init__(self, p: dict | None = None, gross_per_side_usdt: float = 1000.0):
        self.p = {**X.DEFAULTS, **(p or {})}
        self.gross = float(gross_per_side_usdt)
        self.every = max(1, int(self.p["rebalance_minutes"]) // 60)
        self.state = X.RankState()
        self.hold: dict[str, dict] = {}
        self.evals = {"OK": 0}
        self.last = None

    def warm_hours(self) -> int:
        p = self.p
        return int(max(p["min_history_bars"], p["beta_lookback"], p["vol_lookback"] + p["long_lookback"])) + 5

    def is_rebalance(self, t) -> bool:
        return not (t // H) % self.every

    def step(self, bars, syms, t, nxt, *, next_ok, price_fn, members=None, members_fn=None) -> list[dict]:
        if not self.is_rebalance(t):
            return []
        mem = (set(syms) if members is None else set(members)) if members_fn is None else members_fn(t)
        if mem is None:
            self.evals["UNIVERSE_HISTORY_MISSING"] = self.evals.get("UNIVERSE_HISTORY_MISSING", 0) + 1
            return []
        cbars = {s: {k: (v[3],) for k, v in bars[s].items()} for s in syms}
        e = X.evaluate(cbars, meta_at(bars, t, syms), set(mem), t, {}, {}, self.state,
                       {s: {"side": h["side"], "opened_ms": h["entry_ms"]} for s, h in self.hold.items()}, self.p)
        self.evals[e["status"]] = self.evals.get(e["status"], 0) + 1
        self.last = {"t": t, "status": e["status"],
                     "plan": jsonable({k: e["plan"][k] for k in ("keep", "exit", "enter", "deferred")}) if e["status"] == "OK" else None}
        if e["status"] != "OK":
            return []
        plan, ev = e["plan"], []
        for x in plan["exit"]:
            s = x["symbol"]
            if s in self.hold and next_ok(s):
                ev.append({"kind": "LEG_EXIT", "strategy": self.sid, "symbol": s, "reason": x["reason"],
                           "group_id": self.hold[s]["group_id"], "state": self.hold.pop(s)})
        legs = []
        for x in plan["enter"]:
            s = x["symbol"]
            if s in self.hold or not next_ok(s):
                continue
            a = atr(bars[s], t)
            if a is None:
                continue
            px = price_fn(s)
            if px is None:
                continue
            stop, tgt = X.stop_target(x["side"], px, a, self.p)
            q = self.gross * abs(x["weight"]) * 2 / px
            self.hold[s] = {"side": x["side"], "entry_ms": nxt, "entry": px, "qty": q, "stop": stop, "target": tgt,
                            "risk_usdt": abs(px - stop) * q, "group_id": f"S19:{t}"}
            legs.append({"symbol": s, "side": x["side"], "qty": _f(q), "ref_price": _f(px), "stop": _f(stop),
                         "target": _f(tgt), "weight": _f(x["weight"])})
        if legs:
            ev.append({"kind": "GROUP_ENTER", "strategy": self.sid, "key": f"S19:{t}", "group_id": f"S19:{t}",
                       "signal_type": "BASKET", "on_leg_stop": "LEG_ONLY", "legs": legs})
        return ev

    # ---- canlı geri bildirim
    def on_leg_closed(self, sym):
        self.hold.pop(sym, None)

    def on_group_rejected(self, gid, syms=None):
        for s in [s for s, h in self.hold.items() if h["group_id"] == gid and (syms is None or s in syms)]:
            self.hold.pop(s)

    def on_leg_opened(self, sym, px, qty, opened_ms=None):
        h = self.hold.get(sym)
        if h is not None:
            h["entry"], h["qty"] = float(px), float(qty)
            if opened_ms:
                h["entry_ms"] = int(opened_ms)

    def restore(self, sym, state: dict):
        self.hold[sym] = state

    def view(self) -> dict:
        return {"strategy": self.sid, "holdings": jsonable(self.hold), "evaluations": dict(self.evals),
                "last": self.last, "rank_state": jsonable(self.state.snapshot())}
