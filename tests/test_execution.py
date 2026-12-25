"""N2 yürütme çekirdeği: Nautilus BacktestEngine üzerinde (ikinci motor yok) korumalı giriş, OUO, kill switch,
elle kapatma, işlem defteri; saf boyutlandırma kuralları."""
import json
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest
from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig
from nautilus_trader.config import LoggingConfig
from nautilus_trader.model.currencies import USDT
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import AccountType, OmsType, OrderStatus, OrderType, TradingState, TriggerType
from nautilus_trader.model.identifiers import TraderId, Venue
from nautilus_trader.model.objects import Money
from nautilus_trader.test_kit.providers import TestInstrumentProvider

from nmemobot.execution.core import (EntryIntent, ExecutionCore, ExecutionCoreConfig, IntentRejected, RiskLimits,
                                     pending_close_requests, request_close, set_kill_switch, size_position)

D = Decimal
LIM = RiskLimits(D("5000"), D("10"), 3, 3)


def intent(side="LONG", ref="50000", stop="49500", tp="51000", risk="10"):
    return EntryIntent("BTCUSDT", side, D(ref), D(stop), D(tp) if tp else None, D(risk), "TEST")


# ------------------------------------------------------------------ saf kurallar
def test_size_is_risk_over_stop_distance_and_rounds_down():
    assert size_position(intent(), LIM, D("0.001"), D("0.001"), D("10")) == D("0.020")      # 10 / 500
    assert size_position(intent(stop="49000"), LIM, D("0.001"), D("0.001"), D("10")) == D("0.010")   # stop genişledi -> miktar azaldı
    assert size_position(intent(risk="1000"), LIM, D("0.001"), D("0.001"), None) == D("0.020")      # işlem başı risk tavanı
    lim = RiskLimits(D("100"), D("10"), 3, 3)
    assert size_position(intent(), lim, D("0.001"), D("0.001"), None) == D("0.002")                # tutar tavanı 100 USDT


def test_rejects_never_enlarge_or_guess():
    with pytest.raises(IntentRejected, match="büyütülmez"):
        size_position(intent(stop="40000", risk="1"), LIM, D("0.001"), D("0.001"), D("10"))
    with pytest.raises(IntentRejected, match="stop"):
        size_position(intent(stop="50500"), LIM, D("0.001"), D("0.001"), None)
    with pytest.raises(IntentRejected, match="UNRATED"):
        size_position(intent(risk="0"), LIM, D("0.001"), D("0.001"), None)
    with pytest.raises(IntentRejected, match="hedef"):
        size_position(intent(side="SHORT", stop="50500", tp="52000"), LIM, D("0.001"), D("0.001"), None)


def test_control_files(tmp_path):
    set_kill_switch(tmp_path, True)
    assert (tmp_path / "kill.flag").exists()
    set_kill_switch(tmp_path, False)
    assert not (tmp_path / "kill.flag").exists()
    request_close(tmp_path, "btcusdt")
    request_close(tmp_path, None)
    assert pending_close_requests(tmp_path) == ["ALL", "BTCUSDT"]


# ------------------------------------------------------------------ Nautilus üzerinde
def run_engine(tmp_path, actions, prices, kill=False, repo_tests="yok.yaml"):
    inst = TestInstrumentProvider.btcusdt_perp_binance()
    eng = BacktestEngine(BacktestEngineConfig(trader_id=TraderId("BT-001"),
                                              logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(Venue("BINANCE"), OmsType.NETTING, AccountType.MARGIN, starting_balances=[Money(10000, USDT)],
                  base_currency=None)
    eng.add_instrument(inst)
    s = ExecutionCore(ExecutionCoreConfig(data_dir=str(tmp_path), max_order_notional_usdt=5000,
                                          max_risk_per_trade_usdt=10, repo_tests_path=repo_tests))
    eng.add_strategy(s)
    t0 = pd.Timestamp("2026-01-01", tz="UTC").value
    ticks = [QuoteTick(instrument_id=inst.id, bid_price=inst.make_price(p - 0.1), ask_price=inst.make_price(p + 0.1),
                       bid_size=inst.make_qty(1), ask_size=inst.make_qty(1), ts_event=t0 + i * 10**9,
                       ts_init=t0 + i * 10**9) for i, p in enumerate(prices)]
    eng.add_data(ticks)
    s._kernel_risk_engine = eng.kernel.risk_engine
    if kill:
        set_kill_switch(tmp_path / "control", True)
    out = {}
    orig = s.on_start

    def start():
        orig()
        for i, a in enumerate(actions):
            s.clock.set_time_alert(f"a{i}", pd.Timestamp(t0 + a[0] * 10**9, tz="UTC"),
                                   callback=lambda e, a=a: out.setdefault(a[1], a[2](s)))
    s.on_start = start
    eng.run()
    ledger = [json.loads(x) for f in Path(tmp_path, "ledger").glob("*.jsonl") for x in f.read_text().splitlines()]
    return eng, s, out, ledger


def test_protected_entry_ouo_stop_mark_price(tmp_path):
    prices = [50000 - i * 5 for i in range(200)]                  # düşüş: stop dolar, hedef iptal olur
    eng, s, out, ledger = run_engine(tmp_path, [(1, "e", lambda s: s.submit_entry(intent()))], prices)
    assert out["e"] is True
    orders = {o.order_type: o for o in eng.cache.orders()}
    sl, tp = orders[OrderType.STOP_MARKET], orders[OrderType.MARKET_IF_TOUCHED]
    assert sl.is_reduce_only and tp.is_reduce_only
    assert sl.trigger_type == TriggerType.MARK_PRICE and tp.trigger_type == TriggerType.MARK_PRICE
    assert sl.status == OrderStatus.FILLED and tp.status == OrderStatus.CANCELED          # OUO
    kinds = [r["t"] for r in ledger]
    assert kinds[0] == "entry_submitted" and "position_closed" in kinds and kinds.count("fill") == 2


def test_kill_switch_blocks_entry_but_close_works(tmp_path):
    prices = [50000.0] * 30
    acts = [(1, "e1", lambda s: s.submit_entry(intent())),
            (3, "k", lambda s: (set_kill_switch(s.control_dir, True), s._apply_kill_switch(),
                                s._risk_engine().trading_state)[-1]),
            (5, "e2", lambda s: s.submit_entry(intent())),
            (7, "c", lambda s: s.close_symbol("BTCUSDT", "ELLE"))]
    eng, s, out, ledger = run_engine(tmp_path, acts, prices)
    assert out["e1"] is True and out["k"] == TradingState.REDUCING
    assert out["e2"] is False and "kill switch" in s.rejected[-1][1]
    assert out["c"] == 1 and not eng.cache.positions_open()                               # kapanış engellenmedi
    assert all(o.is_closed for o in eng.cache.orders())                                   # koruma emirleri iptal
    assert (tmp_path / "control" / "kill.flag").exists()                                  # kendiliğinden sıfırlanmaz


def test_manual_close_request_file_and_limits(tmp_path):
    prices = [50000.0] * 30
    acts = [(1, "e1", lambda s: s.submit_entry(intent())),
            (2, "dup", lambda s: s.submit_entry(intent())),
            (3, "req", lambda s: (request_close(s.control_dir, "BTCUSDT"), s._on_control(None))[0])]
    eng, s, out, ledger = run_engine(tmp_path, acts, prices)
    assert out["e1"] is True and out["dup"] is False and "zaten açık" in s.rejected[-1][1]
    assert not eng.cache.positions_open() and pending_close_requests(tmp_path / "control") == []
    assert any(r["t"] == "close_requested" for r in ledger)


def test_roundtrip_passes(tmp_path):
    from nmemobot.execution import core
    core.ROUNDTRIP_HOLD_S = 3
    prices = [50000.0] * 120
    acts = [(1, "req", lambda s: core.request_roundtrip(s.control_dir, "BTCUSDT"))]
    eng, s, out, ledger = run_engine(tmp_path, acts, prices)
    res = [r for r in ledger if r["t"] == "roundtrip_result"]
    assert res and res[-1]["result"] == "PASS", ledger
    assert any(r["t"] == "roundtrip_protected" for r in ledger) and not eng.cache.positions_open()


def test_limits_file_user_sets_up_or_down(tmp_path):
    from nmemobot.execution.core import load_limits, save_limits, validate_limits
    p = tmp_path / "settings" / "limits.json"
    assert load_limits(p, LIM) == (LIM, "config.yaml")
    up = validate_limits({"max_order_notional_usdt": "500", "max_risk_per_trade_usdt": "25",
                          "max_open_positions": 8, "leverage": 10})
    save_limits(p, up, by="KULLANICI:test")
    assert load_limits(p, LIM)[0] == up                              # yukarı: kullanıcının kararı
    with pytest.raises(ValueError):
        validate_limits({"max_order_notional_usdt": "0", "max_risk_per_trade_usdt": "1", "max_open_positions": 1,
                         "leverage": 3})


def test_broken_limits_file_stops_entries(tmp_path):
    (tmp_path / "settings").mkdir()
    (tmp_path / "settings" / "limits.json").write_text("{bozuk")
    eng, s, out, ledger = run_engine(tmp_path, [(1, "e", lambda s: s.submit_entry(intent()))], [50000.0] * 10)
    assert out["e"] is False and "limit dosyası" in s.rejected[-1][1]
    assert any(r["t"] == "limits_error" for r in ledger)


def test_repo_test_runs_once(tmp_path):
    from nmemobot.execution import core
    core.ROUNDTRIP_HOLD_S = 3
    f = tmp_path / "demo_tests.yaml"
    f.write_text("tests:\n  - {id: RT-T1, test: round-trip, symbol: BTCUSDT}\n")
    import nmemobot.execution.core as c
    orig = c.ExecutionCoreConfig
    eng, s, out, ledger = run_engine(tmp_path, [], [50000.0] * 120, repo_tests=str(f))
    done = json.loads((tmp_path / "ledger" / "tests_done.json").read_text())
    assert done["RT-T1"]["result"] == "PASS"


def test_unprotected_own_position_is_closed(tmp_path):
    from nmemobot.execution import core
    core.PROTECT_GRACE_S = 5
    inst = TestInstrumentProvider.btcusdt_perp_binance()

    def naked(s):                     # koruma emri olmadan giriş (ör. Binance koşullu emri reddetti)
        o = s.order_factory.market(inst.id, core.OrderSide.BUY, inst.make_qty(0.01))
        s.submit_order(o)
        return True
    eng, s, out, ledger = run_engine(tmp_path, [(1, "n", naked)], [50000.0] * 40)
    assert not eng.cache.positions_open()
    assert any(r["t"] == "unprotected_close" for r in ledger)


def test_operator_confirm_and_manual_trade(tmp_path):
    from nmemobot.execution.core import (APPROVE_DIR, INTENT_DIR, PENDING_DIR, intent_to_json, save_limits,
                                         write_request)
    save_limits(tmp_path / "settings" / "limits.json", LIM, by="test", modes={"operator_confirm": True})

    def approve(s):
        pend = sorted((s.control_dir / PENDING_DIR).glob("*.json"))
        write_request(s.control_dir, APPROVE_DIR, pend[0].stem, {"by": "test"})
        return pend[0].stem
    acts = [(1, "e", lambda s: s.submit_entry(intent())),          # strateji niyeti -> bekler
            (3, "ap", approve),                                     # onay -> gönderilir
            (10, "c", lambda s: s.close_symbol(None, "TEST")),
            (12, "m", lambda s: write_request(s.control_dir, INTENT_DIR, "m1",
                                              {**intent_to_json(intent()), "source": "MANUEL"}))]
    eng, s, out, ledger = run_engine(tmp_path, acts, [50000.0] * 40)
    kinds = [r["t"] for r in ledger]
    assert out["e"] is False and "intent_pending" in kinds and "intent_approved" in kinds
    assert kinds.count("entry_submitted") == 2 and "manual_intent" in kinds          # onaylı + elle işlem


def test_fill_slippage_vs_reference():
    from nmemobot.execution.core import fill_vs_reference

    class Q:
        def __init__(self, b, a):
            from nautilus_trader.model.objects import Price
            self.bid_price, self.ask_price = Price.from_str(b), Price.from_str(a)
    assert fill_vs_reference("BUY", D("100.1"), Q("99.9", "100.0"))["slip_bps"] == 10.0      # aleyhte
    assert fill_vs_reference("SELL", D("99.9"), Q("100.0", "100.1"))["slip_bps"] == 10.0
    assert fill_vs_reference("BUY", D("100"), None) == {"ref": "UNRATED"}
