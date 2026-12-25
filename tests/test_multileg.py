"""S17/S19 çok bacaklı karar servisleri: eski backtest döngüsüyle (wolcady/Memobot multileg_bt @ 4513deb) birebir eşlik
+ Risk grup kararı (evaluate_group) birim testleri."""
import math

import numpy as np
import pytest

from nmemobot.strategies import multileg as ML
from tests.ref import multileg_bt_4513deb as R

H = ML.H
T0 = 1_700_000_000_000 // H * H


def _pair_bars(n=1500, seed=7):
    """6 sembol: 2 eşbütünleşik çift + 2 bağımsız yürüyüş; saatlik (o, h, l, c, qv)."""
    rng = np.random.default_rng(seed)
    out = {}

    def ohlc(lc):
        c = np.exp(lc)
        o = np.r_[c[0], c[:-1]]
        hi = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.002, len(c))))
        lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.002, len(c))))
        return o, hi, lo, c

    for a, b, beta in (("AAAUSDT", "BBBUSDT", 1.3), ("CCCUSDT", "DDDUSDT", 0.8)):
        lb = np.cumsum(rng.normal(0, 0.01, n)) + 3.0
        ou = np.zeros(n)
        for i in range(1, n):
            ou[i] = 0.85 * ou[i - 1] + rng.normal(0, 0.012)
        la = 0.4 + beta * lb + ou
        for s, lc in ((a, la), (b, lb)):
            o, hi, lo, c = ohlc(lc)
            out[s] = {T0 + i * H: (o[i], hi[i], lo[i], c[i], 1e6) for i in range(n)}
    for s in ("EEEUSDT", "FFFUSDT"):
        o, hi, lo, c = ohlc(np.cumsum(rng.normal(0, 0.01, n)) + 2.0)
        out[s] = {T0 + i * H: (o[i], hi[i], lo[i], c[i], 1e6) for i in range(n)}
    # bir boşluk: eksik mum doldurulmaz (iki taraf da aynı davranmalı)
    out["DDDUSDT"].pop(T0 + 1000 * H)
    return out


def _xs_bars(n=900, k=26, seed=3):
    rng = np.random.default_rng(seed)
    out = {}
    for j in range(k):
        drift = rng.normal(0, 0.0015)
        lc = np.cumsum(rng.normal(drift, 0.01, n)) + 1 + j * 0.1
        c = np.exp(lc)
        o = np.r_[c[0], c[:-1]]
        hi = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.003, n)))
        lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.003, n)))
        out[f"X{j:02d}USDT"] = {T0 + i * H: (o[i], hi[i], lo[i], c[i], 2e6) for i in range(n)}
    return out


def svc_run_s17(bars, start_ms, end_ms, p=None, budget_usdt=10.0, max_gross=2000.0, funding=None, members_fn=None):
    """Eski run_s17 kayıt tutması; kararlar ML.S17Service'ten."""
    svc = ML.S17Service(p, budget_usdt, max_gross)
    pp = svc.p
    syms = sorted(bars)
    times = sorted({t for s in syms for t in bars[s] if start_ms <= t < end_ms})
    fee = (pp["commission_bps"] + pp["slippage_bps"]) / 1e4
    trades = []
    for i, t in enumerate(times[:-1]):
        nxt = times[i + 1]

        def hit_fn(o, s, leg, t=t):
            st, sd = o["stops"][leg], o["sides"][leg]
            hi, lo = bars[s][t][1], bars[s][t][2]
            return (sd == 1 and lo <= st) or (sd == -1 and hi >= st)
        ev = svc.step(bars, syms, t, nxt, next_ok=lambda s, nxt=nxt: nxt in bars[s],
                      price_fn=lambda s, nxt=nxt: bars[s][nxt][0], hit_fn=hit_fn, members_fn=members_fn)
        for e in ev:
            if e["kind"] != "GROUP_EXIT":
                continue
            o, hit = e["state"], e["hit"]
            px = {}
            for leg, s in (("A", o["model"]["a"]), ("B", o["model"]["b"])):
                px[leg] = o["stops"][leg] if hit == leg else bars[s][t][3] if hit else bars[s][nxt][0]
            trades.append(R._close_pair(o, px, nxt if not hit else t + H, e["reason"], fee, funding, hit))
    for o in svc.open_.values():
        last = times[-1]
        px = {leg: bars[s][last][3] for leg, s in (("A", o["model"]["a"]), ("B", o["model"]["b"])) if last in bars[s]}
        if len(px) == 2:
            trades.append(R._close_pair(o, px, last + H, "END_OF_DATA", fee, funding))
    return trades, svc


def svc_run_s19(bars, start_ms, end_ms, p=None, gross_per_side_usdt=1000.0, funding=None, members_fn=None):
    svc = ML.S19Service(p, gross_per_side_usdt)
    pp = svc.p
    syms = sorted(bars)
    times = sorted({t for s in syms for t in bars[s] if start_ms <= t < end_ms})
    fee = (pp["commission_bps"] + pp["slippage_bps"]) / 1e4
    trades = []
    for i, t in enumerate(times[:-1]):
        nxt = times[i + 1]
        for s, h in list(svc.hold.items()):
            if t <= h["entry_ms"] - H or t not in bars[s]:
                continue
            hi, lo = bars[s][t][1], bars[s][t][2]
            if h["side"] == "LONG":
                hit = ("STOP", h["stop"]) if lo <= h["stop"] else ("TARGET", h["target"]) if hi >= h["target"] else None
            else:
                hit = ("STOP", h["stop"]) if hi >= h["stop"] else ("TARGET", h["target"]) if lo <= h["target"] else None
            if hit and t >= h["entry_ms"]:
                trades.append(R._close_leg(s, h, hit[1], t + H, hit[0], fee, funding))
                svc.on_leg_closed(s)
        ev = svc.step(bars, syms, t, nxt, next_ok=lambda s, nxt=nxt: nxt in bars[s],
                      price_fn=lambda s, nxt=nxt: bars[s][nxt][0], members_fn=members_fn)
        for e in ev:
            if e["kind"] == "LEG_EXIT":
                trades.append(R._close_leg(e["symbol"], e["state"], bars[e["symbol"]][nxt][0], nxt, e["reason"], fee, funding))
    last = times[-1]
    for s, h in svc.hold.items():
        if last in bars[s]:
            trades.append(R._close_leg(s, h, bars[s][last][3], last + H, "END_OF_DATA", fee, funding))
    return trades, svc


def test_s17_parity_with_old_backtest():
    bars = _pair_bars()
    start, end = T0 + 760 * H, T0 + 1500 * H
    old = R.run_s17(bars, start, end)
    new, svc = svc_run_s17(bars, start, end)
    assert old["trades"], "sentetik veri en az bir parite işlemi üretmeli"
    assert new == old["trades"]
    assert [d for d in svc.disc_log] == old["discovery"][-50:]


def test_s17_parity_tight_params_with_stops():
    bars = _pair_bars(seed=11)
    p = {"stop_z": 2.6, "max_entry_z": 2.5, "entry_z": 1.8, "max_holding_bars": 20}
    start, end = T0 + 760 * H, T0 + 1500 * H
    old = R.run_s17(bars, start, end, p)
    new, _ = svc_run_s17(bars, start, end, p)
    assert new == old["trades"]


def test_s19_parity_with_old_backtest():
    bars = _xs_bars()
    start, end = T0 + 250 * H, T0 + 900 * H
    old = R.run_s19(bars, start, end)
    new, svc = svc_run_s19(bars, start, end)
    assert old["trades"], "sentetik veri en az bir S19 işlemi üretmeli"
    assert new == old["trades"]
    assert svc.evals == old["evaluations"]


def test_s19_parity_members_fn_missing_history():
    bars = _xs_bars(seed=5)
    start, end = T0 + 250 * H, T0 + 900 * H
    syms = sorted(bars)

    def mfn(t):
        return None if t < T0 + 400 * H else set(syms)
    old = R.run_s19(bars, start, end, members_fn=mfn)
    new, svc = svc_run_s19(bars, start, end, members_fn=mfn)
    assert new == old["trades"] and svc.evals == old["evaluations"]
    assert svc.evals.get("UNIVERSE_HISTORY_MISSING")


def test_live_feedback_pending_and_close():
    bars = _pair_bars()
    svc = ML.S17Service()
    syms = sorted(bars)
    entered = None
    for i in range(760, 1499):
        t = T0 + i * H
        ev = svc.step(bars, syms, t, t + H, next_ok=lambda s: True, price_fn=lambda s, t=t: bars[s][t][3])
        ge = [e for e in ev if e["kind"] == "GROUP_ENTER"]
        if ge:
            entered = ge[0]
            break
    assert entered is not None
    assert len(entered["legs"]) == 2 and {lg["side"] for lg in entered["legs"]} == {"LONG", "SHORT"}
    for lg in entered["legs"]:
        assert (lg["stop"] < lg["ref_price"]) if lg["side"] == "LONG" else (lg["stop"] > lg["ref_price"])
    key = entered["key"]
    svc.mark_pending(key)
    t = T0 + (i + 1) * H
    ev = svc.step(bars, syms, t, t + H, next_ok=lambda s: True, price_fn=lambda s: bars[s][t][3])
    assert not [e for e in ev if e["kind"] == "GROUP_EXIT" and e["key"] == key]    # bekleyen grup yönetilmez
    a = entered["legs"][0]["symbol"]
    svc.on_opened(key, {a: {"px": 1.5, "qty": 2.0}})
    assert svc.open_[key]["entry"]["A"] == 1.5 and "pending" not in svc.open_[key]
    svc.on_closed(key)
    assert key not in svc.open_
    assert ML.jsonable(svc.view())


# ---------------------------------------------------------------------------------- Risk: grup kararı
def _acct(eq=1000.0, positions=()):
    from nmemobot.risk.engine import AccountView
    return AccountView(eq, list(positions))


def _state(tmp_path):
    from nmemobot.risk.engine import RiskState
    st = RiskState(tmp_path / "s.json")
    st.day_start = 1000.0
    return st


LIM = {"risk_per_trade_pct": 2.0, "daily_loss_limit_pct": 7.0, "total_reserved_risk_pct": 3.0,
       "max_gross_notional_x_equity": 3.0, "max_margin_per_trade_usdt": 200.0, "max_positions": 6, "leverage": 3,
       "drawdown_lock_pct": 6.0}
BRK = [{"notional_cap": 1e9, "mmr": 0.01, "maint_amount": 0}]


def _legs(qa=10.0, qb=5.0):
    return [{"symbol": "AAAUSDT", "side": "LONG", "qty": qa, "ref_price": 10.0, "stop": 9.0},
            {"symbol": "BBBUSDT", "side": "SHORT", "qty": qb, "ref_price": 20.0, "stop": 22.0}]


def _flt():
    from nmemobot.risk.engine import Filters
    return {"AAAUSDT": Filters(0.001, 0.001, 5.0), "BBBUSDT": Filters(0.001, 0.001, 5.0)}


def test_group_risk_approves_and_keeps_hedge_ratio(tmp_path):
    from nmemobot.risk.engine import evaluate_group
    d = evaluate_group(legs=_legs(), acct=_acct(), lim=LIM, state=_state(tmp_path), filters=_flt(),
                       brackets={"AAAUSDT": BRK, "BBBUSDT": BRK}, now_ms=T0)
    assert d.approved, d.reasons
    q = d.detail["leg_quantities"]
    assert math.isclose(q["AAAUSDT"] / q["BBBUSDT"], 2.0, rel_tol=0.01)
    assert q["AAAUSDT"] <= 10.0


def test_group_risk_scales_down_by_budget(tmp_path):
    from nmemobot.risk.engine import evaluate_group
    d = evaluate_group(legs=_legs(100.0, 50.0), acct=_acct(), lim=LIM, state=_state(tmp_path), filters=_flt(),
                       brackets={"AAAUSDT": BRK, "BBBUSDT": BRK}, now_ms=T0)
    assert d.decision == "APPROVE_REDUCED" and d.detail["scale"] < 1
    assert d.detail["planned_risk_usdt"] <= 1000 * 0.02 + 1e-6 + 1


@pytest.mark.parametrize("mut,code", [
    (lambda kw: kw.update(news_block={"AAAUSDT": "NEWS_WAIT"}), "NEWS_WAIT:AAAUSDT"),
    (lambda kw: kw.update(existing_symbols={"BBBUSDT"}), "DUPLICATE_OR_EXISTING_POSITION:BBBUSDT"),
    (lambda kw: kw.update(brackets={"AAAUSDT": BRK}), "LIQUIDATION_BUFFER_UNKNOWN:BBBUSDT"),
    (lambda kw: kw["lim"].update(max_positions=1), "POSITION_LIMIT"),
    (lambda kw: kw.update(guard_blocks={"AAAUSDT": ("COOLDOWN",)}), "ENTRY_GUARD_COOLDOWN:AAAUSDT"),
])
def test_group_risk_rejects(tmp_path, mut, code):
    from nmemobot.risk.engine import evaluate_group
    kw = dict(legs=_legs(), acct=_acct(), lim=dict(LIM), state=_state(tmp_path), filters=_flt(),
              brackets={"AAAUSDT": BRK, "BBBUSDT": BRK}, now_ms=T0)
    mut(kw)
    d = evaluate_group(**kw)
    assert not d.approved and code in d.reasons


def test_group_risk_halts_on_lock(tmp_path):
    from nmemobot.risk.engine import evaluate_group
    st = _state(tmp_path)
    st.dd_lock = {"at_ms": 1}
    d = evaluate_group(legs=_legs(), acct=_acct(), lim=LIM, state=st, filters=_flt(),
                       brackets={"AAAUSDT": BRK, "BBBUSDT": BRK}, now_ms=T0)
    assert d.decision == "HALT_NEW_ENTRIES"
