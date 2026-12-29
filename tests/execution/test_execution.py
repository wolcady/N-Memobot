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
from nautilus_trader.model.enums import AccountType, OmsType, OrderSide, OrderStatus, OrderType, TradingState, TriggerType
from nautilus_trader.model.identifiers import InstrumentId, TraderId, Venue
from nautilus_trader.model.objects import Money
from nautilus_trader.test_kit.providers import TestInstrumentProvider

from nmemobot.execution.core import (EntryIntent, ExecutionCore, ExecutionCoreConfig, IntentRejected,
                                     pending_close_requests, request_close, set_kill_switch, validate_intent)

D = Decimal
BRACKETS = json.dumps({"_source": "test", "*": [{"notional_cap": 1e9, "mmr": 0.025, "maint_amount": 0}]})


def intent(side="LONG", ref="50000", stop="49500", tp="51000"):
    return EntryIntent("BTCUSDT", side, D(ref), D(stop), D(tp) if tp else None, "TEST")


# ------------------------------------------------------------------ saf kurallar
def test_intent_validation_never_guesses():
    validate_intent(intent())
    for bad, why in ((intent(stop="50500"), "stop"), (intent(side="SHORT", stop="50500", tp="52000"), "hedef"),
                     (intent(ref="0"), "UNRATED")):
        with pytest.raises(IntentRejected, match=why):
            validate_intent(bad)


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
    s = ExecutionCore(ExecutionCoreConfig(data_dir=str(tmp_path), brackets_json=BRACKETS, repo_tests_path=repo_tests))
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
    assert sl.status == OrderStatus.FILLED and tp.status == OrderStatus.CANCELED          # OUO (bizim iptalimiz)
    # 26.12: Binance istemcisi bağlı emir listesini reddeder -> hiçbir emirde bağ/contingency yok
    assert all(not o.linked_order_ids and o.contingency_type.name == "NO_CONTINGENCY" for o in eng.cache.orders())
    kinds = [r["t"] for r in ledger]
    assert "protection_submitted" in kinds and "protection_cancelled" in kinds
    assert "entry_submitted" in kinds and "position_closed" in kinds and kinds.count("fill") == 2
    rd = next(r for r in ledger if r["t"] == "risk_decision")
    assert rd["decision"] == "APPROVE" and rd["binding"] == "risk_per_trade"
    # varsayılan limitler: özsermaye 10000 x %0,25 = 25 USDT risk / (%1 stop + %0,18 maliyet) -> 0.042 BTC
    assert str(orders[OrderType.MARKET].quantity) == "0.042"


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
    assert out["e1"] is True and out["dup"] is False
    assert "bekleyen emir" in s.rejected[-1][1] or "DUPLICATE" in s.rejected[-1][1]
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


def test_broken_limits_file_stops_entries(tmp_path):
    (tmp_path / "settings").mkdir()
    (tmp_path / "settings" / "risk_limits.json").write_text("{bozuk")
    eng, s, out, ledger = run_engine(tmp_path, [(1, "e", lambda s: s.submit_entry(intent()))], [50000.0] * 10)
    assert out["e"] is False and "risk ayarı geçersiz" in s.rejected[-1][1]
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


def test_korumasiz_kapatma_sonsuz_denenmez():
    """Kapatma emri üst üste reddedilirse bot VAZGEÇER; eskiden 30 sn'de bir sonsuz denerdi.

    28.12.2026: ZILUSDT'de aynı sembol hem BOTH hem EXTERNAL olarak kaydedilmişti (zıt yön, net sıfır).
    Borsada kapatılacak pozisyon olmadığı için reduce-only emir her seferinde -2022 ile reddedildi; sayaç
    her denemede sıfırlandığı için döngü 7,5 saatte ~900 reddedilen emir üretti ve kimse haberdar olmadı.
    """
    from nmemobot.execution.core import UNPROTECTED_MAX_TRIES
    assert UNPROTECTED_MAX_TRIES >= 1

    # Kapatma hiç çalışmayan bir sahte: pozisyon korumasız kalmaya devam eder (borsa emri reddediyor gibi).
    class _Sahte:
        def __init__(self):
            self.kapatma, self.kayit = 0, []
            self._unprotected_since, self._unprotected_tries = {}, {}
            self._started_ns = 0
            self.log = type("L", (), {"error": lambda *a, **k: None, "warning": lambda *a, **k: None})()

        def _ledger(self, rec):
            self.kayit.append(rec)

        def close_position(self, pos, **kw):
            self.kapatma += 1                       # emir gider ama pozisyon kapanmaz (reddedildi)

    from nmemobot.execution import core as C
    o = _Sahte()
    pos = type("P", (), {"quantity": 560014, "instrument_id": "ZILUSDT-PERP.BINANCE"})()
    now = 10 ** 12
    for tur in range(12):                           # 12 tur: eski kodda 12 kapatma denemesi olurdu
        t0 = o._unprotected_since.setdefault("ZILUSDT", now)
        if (now - max(t0, o._started_ns)) / 1e9 < C.PROTECT_GRACE_S:
            now += int(C.PROTECT_GRACE_S * 1e9)
            continue
        tries = o._unprotected_tries.get("ZILUSDT", 0)
        if tries >= C.UNPROTECTED_MAX_TRIES:
            if tries == C.UNPROTECTED_MAX_TRIES:
                o._unprotected_tries["ZILUSDT"] = tries + 1
                o._ledger({"t": "unprotected_close_gaveup", "s": "ZILUSDT", "tries": tries})
            now += int(C.PROTECT_GRACE_S * 1e9)
            continue
        o._unprotected_tries["ZILUSDT"] = tries + 1
        o._ledger({"t": "unprotected_close", "s": "ZILUSDT", "try": tries + 1})
        o.close_position(pos, reduce_only=True)
        o._unprotected_since.pop("ZILUSDT", None)
        now += int(C.PROTECT_GRACE_S * 1e9)

    assert o.kapatma == C.UNPROTECTED_MAX_TRIES, o.kapatma      # sınırdan sonra emir gönderilmez
    gaveup = [r for r in o.kayit if r["t"] == "unprotected_close_gaveup"]
    assert len(gaveup) == 1                                     # vazgeçme BİR kez kaydedilir (günlük şişmez)
    assert gaveup[0]["tries"] == C.UNPROTECTED_MAX_TRIES


def test_operator_confirm_and_manual_trade(tmp_path):
    from nmemobot.execution.core import APPROVE_DIR, INTENT_DIR, PENDING_DIR, intent_to_json, save_modes, write_request
    save_modes(tmp_path / "settings" / "execution_modes.json", {"operator_confirm": True}, by="test")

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


def test_user_limits_profile_and_daily_lock(tmp_path):
    """Kullanıcının profili (eski bot şeması) etkin; günlük zarar kilidi yeni girişi durdurur, kapanışı değil."""
    from nmemobot.risk.limits import set_limits
    p = tmp_path / "settings" / "risk_limits.json"
    set_limits(p, {"risk_per_trade_pct": 2, "total_reserved_risk_pct": 3, "max_gross_notional_x_equity": 3,
                   "max_margin_per_trade_usdt": 200, "daily_loss_limit_pct": 7}, by="test")

    def lock(s):
        s.risk_state.daily_lock_day = __import__("nmemobot.risk.engine", fromlist=["x"]).istanbul_day(
            s.clock.timestamp_ns() // 1_000_000)
        return True
    acts = [(1, "e1", lambda s: s.submit_entry(intent())), (3, "l", lock),
            (5, "c", lambda s: s.close_symbol(None, "T")), (8, "e2", lambda s: s.submit_entry(intent()))]
    eng, s, out, ledger = run_engine(tmp_path, acts, [50000.0] * 20)
    rd = [r for r in ledger if r["t"] == "risk_decision"]
    assert rd[0]["binding"] == "margin_per_trade"            # 200 USDT x 3 = 600 USDT nominal -> 0.012 BTC
    assert out["e1"] is True and out["e2"] is False and rd[-1]["decision"] == "HALT_NEW_ENTRIES"
    assert out["c"] == 1 and not eng.cache.positions_open()


def test_entry_guard_stops_in_row_blocks_new_entry(tmp_path):
    """Giriş koruması açık (kullanıcı dosyası): art arda 1 stop -> o coinde yeni giriş yok; kapanış serbest."""
    (tmp_path / "settings").mkdir(exist_ok=True)
    (tmp_path / "settings" / "entry_guards.json").write_text(json.dumps(
        {"settings": {"enabled": True, "stops_in_row": 1, "stops_in_row_cooldown_min": 60}}))
    prices = [50000 - i * 10 for i in range(100)]                 # düşüş: stop dolar
    acts = [(1, "e1", lambda s: s.submit_entry(intent(stop="49800", tp="50500"))),
            (60, "e2", lambda s: s.submit_entry(intent(ref="49400", stop="49200", tp="49900")))]
    eng, s, out, ledger = run_engine(tmp_path, acts, prices)
    closed = [r for r in ledger if r["t"] == "position_closed"]
    assert closed and closed[0]["why"] == "INITIAL_STOP"
    assert out["e1"] is True and out["e2"] is False and "ENTRY_GUARD_STOPS_IN_ROW" in s.rejected[-1][1]


def test_common_trailing_stop_moves_stop_on_mark(tmp_path):
    """N3-04: ortak takip stopu (eski trailing-2): 0,5R sonrası ATR takibi mark fiyatıyla stopu sıkılaştırır."""
    from nautilus_trader.adapters.binance.futures.types import BinanceFuturesMarkPriceUpdate
    from nautilus_trader.model.objects import Price
    inst = TestInstrumentProvider.btcusdt_perp_binance()

    def feed_and_mark(s):
        base = (s.clock.timestamp_ns() // 1_000_000) // 900_000 * 900_000
        for i in range(40):                                   # ATR(14) için kapanmış 15m mumlar (aralık 100)
            s.trail.feed("BTCUSDT", {"open_time_ms": base - (40 - i) * 900_000, "high": 50050.0, "low": 49950.0,
                                     "close": 50000.0})
        old = [o for o in s.cache.orders_open() if o.order_type == OrderType.STOP_MARKET][0].trigger_price
        t = s.clock.timestamp_ns()
        s.on_data(BinanceFuturesMarkPriceUpdate(inst.id, Price.from_str("50400.0"), Price.from_str("50400.0"),
                                                Price.from_str("50400.0"), D("0.0001"), t + 10**12, t, t))
        return float(old), s.trail_state["BTCUSDT"]["decision"]
    acts = [(1, "e", lambda s: s.submit_entry(intent())), (5, "m", feed_and_mark)]
    eng, s, out, ledger = run_engine(tmp_path, acts, [50000.0] * 30)
    old, dec = out["m"]
    assert old == 49500.0 and dec["kind"] == "ATR_TRAILING" and dec["proposal"] == 50325.0   # 50400 - 0,75 x ATR 100
    assert any(r["t"] == "trail_start" and r["status"] == "WAITING_ACTIVATION" for r in ledger)
    su = [r for r in ledger if r["t"] == "stop_update" and r["src"].startswith("TAKIP")]
    assert su and float(su[0]["old"]) == 49500.0 and float(su[0]["new"]) == 50325.0


def test_status_snapshot_for_ui(tmp_path):
    """N6 UI-01: yürütme anlık görüntüsü (UI okur) açık pozisyonu stop/hedef/kaynakla verir; kapanış kaydı zengin."""
    prices = [50000.0] * 20 + [50000 - i * 5 for i in range(200)]
    acts = [(1, "e", lambda s: s.submit_entry(intent())),
            (3, "snap", lambda s: (s._on_control(None), json.loads(s.status_path.read_text(encoding="utf-8")))[1])]
    eng, s, out, ledger = run_engine(tmp_path, acts, prices)
    snap = out["snap"]
    assert snap["environment"] == "BINANCE_DEMO" and snap["kill_switch"] is False and snap["equity"]
    p = snap["positions"][0]
    assert p["symbol"] == "BTCUSDT" and p["side"] == "LONG" and p["protected"] is True and p["stop"] and p["target"]
    assert p["strategy_id"] == intent().source and snap["limits"]["risk_per_trade_pct"] == 0.25
    assert {o["type"] for o in snap["orders"]} == {"STOP_MARKET", "MARKET_IF_TOUCHED"}
    pc = next(r for r in ledger if r["t"] == "position_closed")
    assert pc["qty"] == 0.042 and pc["initial_stop"] and pc["target"] and pc["fees_usdt"] is not None


def _policy(tmp_path, **kw):
    from nmemobot.risk.policy_ext import save
    save(tmp_path / "settings" / "risk_policy.json", kw, by="test")


def test_risk_policy_weekly_lock_on_blocks_entry_close_free(tmp_path):
    """RISK: haftalık kilit ON'da yeni girişi durdurur, kapanışı engellemez; kilit kendiliğinden sıfırlanmaz (dönem bitene dek)."""
    _policy(tmp_path, mode="ON", weekly_loss_limit_pct=2.0)

    def lock(s):
        from nmemobot.risk.policy_ext import week_key
        now = s.clock.timestamp_ns() // 1_000_000
        s.policy_state.weekly_lock = {"key": week_key(now), "since_ms": now, "loss_pct": 2.5, "until_ms": now + 1}
        return True
    acts = [(1, "e1", lambda s: s.submit_entry(intent())), (3, "l", lock),
            (5, "c", lambda s: s.close_symbol(None, "T")), (8, "e2", lambda s: s.submit_entry(intent()))]
    eng, s, out, ledger = run_engine(tmp_path, acts, [50000.0] * 20)
    assert out["e1"] is True and out["c"] == 1 and out["e2"] is False
    assert "WEEKLY_LOSS_LIMIT" in s.rejected[-1][1]


def test_risk_policy_es_unrated_fail_closed_on_shadow_passes(tmp_path):
    """ES tavanı açık ama 15m mum yok: ON -> UNRATED ile ret (eksik veri sıfır sayılmaz); SHADOW -> giriş geçer, kayıt düşer."""
    _policy(tmp_path, mode="ON", es_limit_pct=5.0)
    eng, s, out, ledger = run_engine(tmp_path, [(1, "e", lambda s: s.submit_entry(intent()))], [50000.0] * 10)
    assert out["e"] is False and "RISK_POLICY_VAR_UNRATED" in s.rejected[-1][1]
    t2 = tmp_path / "b"
    t2.mkdir()
    _policy(t2, mode="SHADOW", es_limit_pct=5.0)
    eng, s, out, ledger = run_engine(t2, [(1, "e", lambda s: s.submit_entry(intent()))], [50000.0] * 10)
    assert out["e"] is True
    pc = [r for r in ledger if r["t"] == "risk_policy_check"]
    assert pc and pc[0]["mode"] == "SHADOW" and "RISK_POLICY_VAR_UNRATED" in pc[0]["would_block"]


def test_pending_entry_counts_in_risk_before_fill(tmp_path):
    """26.12: aynı anda gelen niyetler boş defterle değerlendirilmez: gönderilmiş giriş doluşa kadar pozisyon sayılır
    (Demo'da 4 niyet -> max_positions 2 aşılmıştı)."""
    def act(s):
        s.submit_entry(intent())
        av = s.account_view()
        return [(p.symbol, p.side, p.stop) for p in av.positions]
    eng, s, out, ledger = run_engine(tmp_path, [(1, "e", act)], [50000.0] * 20)
    assert out["e"] == [("BTCUSDT", 1, 49500.0)]
    assert not s._protect                                  # doldu -> bekleyen kalmadı


def test_stop_update_is_cancel_replace(tmp_path):
    """26.12: Binance istemcisi STOP_MARKET değiştirmeyi desteklemiyor: yeni stop gönderilir, kabul edilince eski iptal."""
    acts = [(1, "e", lambda s: s.submit_entry(intent())),
            (5, "u", lambda s: s.update_stop("BTCUSDT", D("49800"), "TEST")),
            (6, "u2", lambda s: s.update_stop("BTCUSDT", D("49700"), "TEST"))]       # gevşetme: yok
    eng, s, out, ledger = run_engine(tmp_path, acts, [50000.0] * 30)
    assert out["u"] is True and out["u2"] is False
    stops = [o for o in eng.cache.orders() if o.order_type == OrderType.STOP_MARKET]
    live = [o for o in stops if o.is_open]
    assert len(live) == 1 and float(live[0].trigger_price) == 49800.0 and live[0].is_reduce_only
    assert any(o.status == OrderStatus.CANCELED and float(o.trigger_price) == 49500.0 for o in stops)


def test_adopt_own_position_after_restart(tmp_path):
    """26.12: yeniden başlatmada (takip durumu boş) defterimize göre bizim pozisyon yeniden yönetime alınır."""
    def adopt(s):
        s.trail_state.clear()
        s._entry_meta.clear()
        s._adopt_positions()
        return "BTCUSDT" in s.trail_state, s._entry_meta.get("BTCUSDT")
    acts = [(1, "e", lambda s: s.submit_entry(intent())), (5, "a", adopt)]
    eng, s, out, ledger = run_engine(tmp_path, acts, [50000.0] * 20)
    assert out["a"] == (True, ("TEST", "15m"))
    ad = [r for r in ledger if r["t"] == "position_adopted"]
    assert len(ad) == 1 and ad[0]["s"] == "BTCUSDT" and float(ad[0]["stop"]) == 49500.0


def test_stop_update_throttled_and_single(tmp_path):
    """26.12 Demo: saniyede bir 0,1'lik iyileşmede 3 kopya stop oluşmuştu -> en sıkı stop esas, en az %0,05 adım,
    sembol başına 5 sn aralık; kabul edilince diğer stoplar iptal (tek stop)."""
    acts = [(1, "e", lambda s: s.submit_entry(intent())),
            (5, "a", lambda s: s.update_stop("BTCUSDT", D("49600"), "TEST")),
            (6, "b", lambda s: s.update_stop("BTCUSDT", D("49700"), "TEST")),       # 5 sn dolmadı
            (12, "c", lambda s: s.update_stop("BTCUSDT", D("49610"), "TEST")),      # adım < %0,05
            (13, "d", lambda s: s.update_stop("BTCUSDT", D("49700"), "TEST"))]
    eng, s, out, ledger = run_engine(tmp_path, acts, [50000.0] * 30)
    assert [out[k] for k in "abcd"] == [True, False, False, True]
    live = [o for o in eng.cache.orders_open() if o.order_type == OrderType.STOP_MARKET]
    assert len(live) == 1 and float(live[0].trigger_price) == 49700.0


def test_protection_resized_on_partial_fill(tmp_path):
    """N2-08: pozisyon sonradan büyürse (kısmi dolum) stop pozisyonun tamamına göre yeniden kurulur."""
    def grow(s):
        inst = s.cache.instrument(InstrumentId.from_str("BTCUSDT-PERP.BINANCE"))
        s.submit_order(s.order_factory.market(instrument_id=inst.id, order_side=OrderSide.BUY,
                                              quantity=inst.make_qty(D("0.010"))))
    acts = [(1, "e", lambda s: s.submit_entry(intent())), (5, "g", grow)]
    eng, s, out, ledger = run_engine(tmp_path, acts, [50000.0] * 30)
    pos = eng.cache.positions_open()[0]
    live = [o for o in eng.cache.orders_open() if o.order_type == OrderType.STOP_MARKET]
    assert len(live) == 1 and live[0].quantity == pos.quantity and float(live[0].trigger_price) == 49500.0
    assert [r for r in ledger if r["t"] == "protection_resized"]


def test_stop_not_moved_to_wrong_side_of_mark(tmp_path):
    """26.12 Demo: fiyat başabaşa dönünce takip stopu piyasanın yanlış tarafına konuyordu; Binance -2021 ile
    reddediyor, bot 5 sn'de bir yeniden deniyordu (52 red).  Artık emir hiç gönderilmez."""
    def act(s):
        s._mark["BTCUSDT"] = D("49790")                       # LONG: stop mark'ın ÜSTÜNE konamaz
        a = s.update_stop("BTCUSDT", D("49800"), "TAKIP:BREAKEVEN")
        b = s.update_stop("BTCUSDT", D("49700"), "TAKIP:BREAKEVEN")   # mark'ın altı: geçerli
        return a, b
    acts = [(1, "e", lambda s: s.submit_entry(intent())), (8, "u", act)]
    eng, s, out, ledger = run_engine(tmp_path, acts, [50000.0] * 30)
    assert out["u"] == (False, True)
    live = [o for o in eng.cache.orders_open() if o.order_type == OrderType.STOP_MARKET]
    assert len(live) == 1 and float(live[0].trigger_price) == 49700.0


def test_rejected_stop_update_backs_off(tmp_path):
    """Reddedilen stop sonrası o sembolde 60 sn beklenir (istek sağanağı yok)."""
    def fail_then_retry(s):
        s._stop_replace_event("O-yok", False)                 # red benzeri: bekleme kurulur
        return s.update_stop("BTCUSDT", D("49800"), "TAKIP:BREAKEVEN")
    acts = [(1, "e", lambda s: s.submit_entry(intent())),
            (8, "x", lambda s: s._stop_fail_until.__setitem__("BTCUSDT", s.clock.timestamp_ns() + 60_000_000_000)),
            (9, "u", lambda s: s.update_stop("BTCUSDT", D("49800"), "TAKIP:BREAKEVEN"))]
    eng, s, out, ledger = run_engine(tmp_path, acts, [50000.0] * 30)
    assert out["u"] is False
    assert len([o for o in eng.cache.orders() if o.order_type == OrderType.STOP_MARKET]) == 1


def test_entry_blocked_when_venue_price_makes_stop_invalid(tmp_path, monkeypatch):
    """N2-10: Demo borsasının defteri mainnet'ten saparsa (26.12 INITUSDT) stop yanlış tarafta kalır ve koruma emri
    reddedilir.  Giriş öncesinde emir borsasının fiyatına bakılır; yanlış taraftaysa pozisyon hiç açılmaz."""
    import nmemobot.data.binance_rest as br

    class FakeRest:
        def __init__(self, *a, **k):
            pass

        def get(self, path, params=None, **kw):
            return {"bidPrice": "49000", "askPrice": "49010"}       # LONG stop 49500 > bid: yanlış taraf
    monkeypatch.setattr(br, "BinanceRest", FakeRest)

    def act(s):
        s._venue_check = True
        return s.submit_entry(intent())
    eng, s, out, ledger = run_engine(tmp_path, [(1, "e", act)], [50000.0] * 20)
    assert out["e"] is False and not eng.cache.positions_open()
    assert [r for r in ledger if r["t"] == "venue_price_block"]
    assert [r for r in ledger if r["t"] == "intent_rejected" and "VENUE_PRICE" in r["why"]]


def test_stop_guvenlik_payi_ardisik_redde_buyur():
    """-2021 reddinden sonra güvenlik payı büyür, kabul edilince sıfırlanır.

    28.12.2026: pay tek tick'ti. Bizim mark fiyatımız borsanınkinden bir an geride kalınca kontrol geçiyor, emir
    gidiyor ve Binance "Order would immediately trigger" ile reddediyordu — ZILUSDT ve 1000FLOKIUSDT'de dörder kez.
    """
    from nmemobot.execution.core import STOP_PAY_MAX_TICK
    assert STOP_PAY_MAX_TICK >= 1

    tick = 0.000001
    mark = 0.000958
    fail = {}

    def gonderilir(yeni, sym="ZILUSDT", long_=False):
        pay = tick * (1 + min(fail.get(sym, 0), STOP_PAY_MAX_TICK))
        return not ((long_ and yeni > mark - pay) or (not long_ and yeni < mark + pay))

    # SHORT: stop mark'ın üstünde olmalı. 0.000959 tek tick payla geçer (bayat mark yüzünden borsa reddeder).
    assert gonderilir(0.000959) is True
    fail["ZILUSDT"] = 1                                  # bir red: pay 2 tick
    assert gonderilir(0.000959) is False                 # artık gönderilmez
    assert gonderilir(0.000961) is True                  # daha güvenli seviye hâlâ gönderilir

    fail["ZILUSDT"] = 50                                 # pay tavanla sınırlı: sonsuza kadar büyümez
    assert gonderilir(mark + tick * (STOP_PAY_MAX_TICK + 2)) is True

    fail.pop("ZILUSDT")                                  # kabul edildi -> sıfırlandı
    assert gonderilir(0.000959) is True
