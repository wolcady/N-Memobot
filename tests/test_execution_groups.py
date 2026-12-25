"""S17/S19 çok bacaklı grup yürütmesi: ExecutionCore + Risk (evaluate_group) Nautilus BacktestEngine üzerinde."""
import json
from pathlib import Path

import pandas as pd
from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig
from nautilus_trader.config import LoggingConfig
from nautilus_trader.model.currencies import USDT
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import AccountType, OmsType, OrderType, TriggerType
from nautilus_trader.model.identifiers import TraderId, Venue
from nautilus_trader.model.objects import Money
from nautilus_trader.test_kit.providers import TestInstrumentProvider

from nmemobot.execution.core import ExecutionCore, ExecutionCoreConfig, save_modes, set_kill_switch

BRACKETS = json.dumps({"_source": "test", "*": [{"notional_cap": 1e9, "mmr": 0.025, "maint_amount": 0}]})


def run(tmp_path, actions, btc, eth, enabled=True, kill=False):
    b, e = TestInstrumentProvider.btcusdt_perp_binance(), TestInstrumentProvider.ethusdt_perp_binance()
    eng = BacktestEngine(BacktestEngineConfig(trader_id=TraderId("BT-001"), logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(Venue("BINANCE"), OmsType.NETTING, AccountType.MARGIN, starting_balances=[Money(10000, USDT)],
                  base_currency=None)
    eng.add_instrument(b)
    eng.add_instrument(e)
    if enabled:
        save_modes(Path(tmp_path) / "settings" / "execution_modes.json", {"multileg_enabled": True}, "test")
    s = ExecutionCore(ExecutionCoreConfig(data_dir=str(tmp_path), brackets_json=BRACKETS, repo_tests_path="yok.yaml"))
    eng.add_strategy(s)
    t0 = pd.Timestamp("2026-01-01", tz="UTC").value
    ticks = []
    for inst, prices in ((b, btc), (e, eth)):
        for i, p in enumerate(prices):
            ticks.append(QuoteTick(instrument_id=inst.id, bid_price=inst.make_price(p - 0.1),
                                   ask_price=inst.make_price(p + 0.1), bid_size=inst.make_qty(5),
                                   ask_size=inst.make_qty(50), ts_event=t0 + i * 10**9 + (1 if inst is e else 0),
                                   ts_init=t0 + i * 10**9 + (1 if inst is e else 0)))
    eng.add_data(sorted(ticks, key=lambda q: q.ts_init))
    s._kernel_risk_engine = eng.kernel.risk_engine
    if kill:
        set_kill_switch(Path(tmp_path) / "control", True)
    out, events = {}, []
    orig = s.on_start

    def start():
        orig()
        s.msgbus.subscribe(topic="nm.group", handler=events.append)
        for i, a in enumerate(actions):
            s.clock.set_time_alert(f"a{i}", pd.Timestamp(t0 + a[0] * 10**9, tz="UTC"),
                                   callback=lambda ev, a=a: out.setdefault(a[1], a[2](s)))
    s.on_start = start
    eng.run()
    ledger = [json.loads(x) for f in Path(tmp_path, "ledger").glob("*.jsonl") for x in f.read_text().splitlines()]
    return eng, s, out, ledger, events


def pair(gid="S17:BTCUSDT/ETHUSDT:1", bstop=49000.0, estop=3100.0):
    return {"group_id": gid, "strategy": "S17_COINTEGRATION_PAIRS", "key": "BTCUSDT/ETHUSDT", "signal_type": "PAIR",
            "on_leg_stop": "CLOSE_GROUP",
            "legs": [{"symbol": "BTCUSDT", "side": "LONG", "qty": 0.05, "ref_price": 50000.0, "stop": bstop, "target": None},
                     {"symbol": "ETHUSDT", "side": "SHORT", "qty": 0.8, "ref_price": 3000.0, "stop": estop, "target": None}],
            "state": {"side": "LONG_SPREAD"}}


def test_group_disabled_by_default_rejects(tmp_path):
    eng, s, out, ledger, ev = run(tmp_path, [(1, "g", lambda s: s.submit_group(pair()))], [50000.0] * 10, [3000.0] * 10,
                                  enabled=False)
    assert out["g"] is False and not eng.cache.orders()
    assert any(r["t"] == "group_rejected" and "MULTI_LEG_DISABLED" in r["why"] for r in ledger)
    assert ev and ev[0]["event"] == "REJECTED"


def test_pair_opens_both_legs_with_mark_stops_and_closes_as_group(tmp_path):
    acts = [(1, "g", lambda s: s.submit_group(pair())),
            (5, "st", lambda s: s.groups["S17:BTCUSDT/ETHUSDT:1"]["state"]),
            (8, "c", lambda s: s.close_group("S17:BTCUSDT/ETHUSDT:1", "EXIT_Z"))]
    eng, s, out, ledger, ev = run(tmp_path, acts, [50000.0] * 20, [3000.0] * 20)
    assert out["g"] is True and out["st"] == "ACTIVE"
    stops = [o for o in eng.cache.orders() if o.order_type == OrderType.STOP_MARKET]
    assert len(stops) == 2 and all(o.is_reduce_only and o.trigger_type == TriggerType.MARK_PRICE for o in stops)
    rd = next(r for r in ledger if r["t"] == "risk_decision" and r["side"] == "GROUP")
    assert rd["decision"] in ("APPROVE", "APPROVE_REDUCED")
    assert not eng.cache.positions_open()
    assert [e["event"] for e in ev] == ["OPENED", "CLOSED"]
    assert not s.groups or all(g["state"] == "CLOSED" for g in s.groups.values())
    assert json.loads((Path(tmp_path) / "execution" / "groups.json").read_text())["groups"] == {}
    assert not any(r["t"] == "trail_start" for r in ledger)                    # bacak başına takip stopu yok


def test_leg_stop_closes_whole_pair(tmp_path):
    btc = [50000.0] * 5 + [50000.0 - 300 * i for i in range(1, 15)]           # BTC stopu (49000) dolar
    acts = [(1, "g", lambda s: s.submit_group(pair()))]
    eng, s, out, ledger, ev = run(tmp_path, acts, btc, [3000.0] * 19)
    assert out["g"] is True
    assert not eng.cache.positions_open()
    states = [r["to"] for r in ledger if r["t"] == "group_state"]
    assert states[0] == "ACTIVE" and "CLOSING" in states and states[-1] == "CLOSED"
    assert any(r["t"] == "group_leg_closed" and r["s"] == "BTCUSDT" and r["why"] == "INITIAL_STOP" for r in ledger)


def test_kill_switch_blocks_group(tmp_path):
    eng, s, out, ledger, ev = run(tmp_path, [(1, "g", lambda s: s.submit_group(pair()))], [50000.0] * 10,
                                  [3000.0] * 10, kill=True)
    assert out["g"] is False and "kill switch" in next(r for r in ledger if r["t"] == "group_rejected")["why"]


def test_basket_leg_target_keeps_other_leg(tmp_path):
    g = {"group_id": "S19:1", "strategy": "S19_CROSS_SECTIONAL_MOMENTUM", "key": "S19:1", "signal_type": "BASKET",
         "on_leg_stop": "LEG_ONLY",
         "legs": [{"symbol": "BTCUSDT", "side": "LONG", "qty": 0.02, "ref_price": 50000.0, "stop": 49000.0,
                   "target": 50500.0},
                  {"symbol": "ETHUSDT", "side": "SHORT", "qty": 0.3, "ref_price": 3000.0, "stop": 3100.0,
                   "target": 2800.0}]}
    btc = [50000.0] * 5 + [50000.0 + 100 * i for i in range(1, 15)]           # BTC hedefi dolar
    acts = [(1, "g", lambda s: s.submit_group(g)), (18, "st", lambda s: s.groups["S19:1"]["state"])]
    eng, s, out, ledger, ev = run(tmp_path, acts, btc, [3000.0] * 19)
    assert out["g"] is True and out["st"] == "ACTIVE"
    open_syms = {p.instrument_id.symbol.value for p in eng.cache.positions_open()}
    assert open_syms == {"ETHUSDT-PERP"}
    assert [e for e in ev if e["event"] == "LEG_CLOSED" and e["symbol"] == "BTCUSDT"]


def test_recovery_closes_filled_legs(tmp_path):
    def rec(s):
        g = s.groups["S17:BTCUSDT/ETHUSDT:1"]
        s._group_recover(g, "TEST")
        return g["state"]
    acts = [(1, "g", lambda s: s.submit_group(pair())), (4, "r", rec)]
    eng, s, out, ledger, ev = run(tmp_path, acts, [50000.0] * 12, [3000.0] * 12)
    assert out["r"] == "RECOVERY" and not eng.cache.positions_open()
    assert ev[-1]["event"] == "CLOSED"
