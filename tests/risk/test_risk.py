"""N3 Risk: eski Risk ajanından taşınan kurallar (limit profili, kilitler, boyutlandırma, tasfiye tamponu)."""
import json

import pytest

from nmemobot.risk.engine import AccountView, Filters, OpenPos, RiskState, evaluate, istanbul_day
from nmemobot.risk.limits import LimitsError, effective, import_legacy, set_limits

BR = [{"notional_cap": 1e9, "mmr": 0.025, "maint_amount": 0}]
F = Filters(0.001, 0.001, 5.0)
T0 = 1_798_000_000_000
USER = {"risk_per_trade_pct": 2, "daily_loss_limit_pct": 7, "total_reserved_risk_pct": 3,
        "max_gross_notional_x_equity": 3, "max_margin_per_trade_usdt": 200}


def lim(tmp_path, **kw):
    p = tmp_path / "rl.json"
    set_limits(p, {**USER, **kw}, by="test")
    return effective(p)[0]


def state(tmp_path, eq=10000.0):
    st = RiskState(tmp_path / "state.json")
    st.update(eq, T0, lim(tmp_path))
    return st


def test_profile_history_and_validation(tmp_path):
    p = tmp_path / "rl.json"
    set_limits(p, {"risk_per_trade_pct": 2, "total_reserved_risk_pct": 3}, by="UI")
    set_limits(p, {"risk_per_trade_pct": 1}, by="UI")
    h = json.loads(p.read_text())["profiles"]["BINANCE_DEMO"]["history"]
    assert [c["direction"] for e in h for c in e["changes"]][-1] == "DECREASE"
    with pytest.raises(LimitsError):
        set_limits(p, {"risk_per_trade_pct": 5}, by="UI")              # UI aralığı 0.01..2
    with pytest.raises(LimitsError):
        set_limits(p, {"bilinmeyen": 1}, by="UI")


def test_import_legacy_once(tmp_path):
    old = tmp_path / "old.json"
    old.write_text(json.dumps({"schema": 2, "profiles": {"BINANCE_DEMO": {"limits": USER, "version": 3, "history": []}}}))
    new = tmp_path / "s" / "risk_limits.json"
    assert import_legacy(new, str(old)) == str(old)
    assert effective(new)[0]["daily_loss_limit_pct"] == 7
    assert import_legacy(new, str(old)) is None                      # var olanın üstüne yazılmaz


def test_sizing_binding_and_caps(tmp_path):
    L, st = lim(tmp_path), state(tmp_path)
    d = evaluate(symbol="XRPUSDT", side="LONG", entry=2.0, stop=1.98, acct=AccountView(10000.0), lim=L, state=st,
                 filters=F, brackets=BR, now_ms=T0)
    assert d.approved and d.detail["binding"] == "margin_per_trade" and d.quantity == 300.0   # 200 x 3 / 2.0
    L2 = lim(tmp_path, max_margin_per_trade_usdt=0)
    d = evaluate(symbol="XRPUSDT", side="LONG", entry=2.0, stop=1.98, acct=AccountView(10000.0), lim=L2, state=st,
                 filters=F, brackets=BR, now_ms=T0)
    assert d.detail["binding"] == "risk_per_trade"                               # 200 / (%1 + %0,18) = 16949 nominal
    assert abs(d.detail["planned_risk_usdt"] - 200) < 0.01


def test_reserved_risk_and_slots(tmp_path):
    L, st = lim(tmp_path, max_margin_per_trade_usdt=0), state(tmp_path)
    full = AccountView(10000.0, [OpenPos("A", 1, 100, 10, 9.0), OpenPos("B", 1, 100, 10, 9.0)])
    d = evaluate(symbol="C", side="LONG", entry=10, stop=9.9, acct=full, lim=L, state=st, filters=F, brackets=BR,
                 now_ms=T0)
    assert d.decision == "REJECT" and "POSITION_LIMIT" in d.reasons
    naked = AccountView(10000.0, [OpenPos("A", 1, 30, 10, None)])                 # stopsuz: tamamı risk
    d = evaluate(symbol="C", side="LONG", entry=10, stop=9.9, acct=naked, lim=L, state=st, filters=F, brackets=BR,
                 now_ms=T0)
    assert d.decision == "REJECT" and d.reasons == ["TOTAL_RISK_LIMIT"]


def test_locks_daily_resets_drawdown_manual_reduced_mode(tmp_path):
    L = lim(tmp_path)
    st = RiskState(tmp_path / "state.json")
    st.update(10000.0, T0, L)
    assert "DAILY_LOSS_LIMIT" in st.update(9300.0, T0 + 1000, L)                  # %7 günlük
    d = evaluate(symbol="X", side="LONG", entry=10, stop=9.9, acct=AccountView(9300.0), lim=L, state=st, filters=F,
                 brackets=BR, now_ms=T0 + 2000)
    assert d.decision == "HALT_NEW_ENTRIES" and st.mode == "REDUCED"            # düşüş %7 >= 3 -> azaltılmış
    st.manual_reset(9300.0)
    nxt = T0 + 86_400_000
    assert "DAILY_LOCK_RESET" in st.update(9300.0, nxt, L)                     # gün değişince kendiliğinden
    st2 = RiskState(tmp_path / "state.json")                                     # yeniden başlatmada korunur
    assert st2.daily_lock_day is None and st2.dd_lock is None
    assert "DRAWDOWN_LOCK" in st2.update(8700.0, nxt + 1000, L)                  # zirveden (9300) %6,5 >= 6
    st2.update(9250.0, nxt + 2000, L)
    assert st2.dd_lock is not None                                               # kendiliğinden kalkmaz
    st2.manual_reset(9250.0)
    assert st2.dd_lock is None and st2.peak == 9250.0


def test_reduced_mode_cuts_risk_and_liquidation_buffer(tmp_path):
    L = lim(tmp_path, max_margin_per_trade_usdt=0)
    st = state(tmp_path)
    st.mode = "REDUCED"
    d = evaluate(symbol="X", side="LONG", entry=10, stop=9.9, acct=AccountView(10000.0), lim=L, state=st, filters=F,
                 brackets=BR, now_ms=T0)
    assert d.decision == "APPROVE_REDUCED" and abs(d.detail["risk_budget"] - 12.5) < 1e-9     # %0,125
    assert evaluate(symbol="X", side="LONG", entry=10, stop=9.9, acct=AccountView(10000.0), lim=L, state=st,
                    filters=F, brackets=None, now_ms=T0).reasons == ["LIQUIDATION_BUFFER_UNKNOWN"]
    unk = RiskState(tmp_path / "s2.json")
    assert evaluate(symbol="X", side="LONG", entry=10, stop=9.9, acct=AccountView(None), lim=L, state=unk, filters=F,
                    brackets=BR, now_ms=T0).reasons == ["ACCOUNT_STATE_UNKNOWN"]
    assert istanbul_day(T0)


def test_parse_leverage_brackets_and_signed_only_demo():
    from nmemobot.data.binance_rest import BinanceRest, RestError, parse_leverage_brackets
    r = parse_leverage_brackets([{"symbol": "XRPUSDT", "brackets": [
        {"bracket": 2, "notionalCap": 25000, "maintMarginRatio": 0.025, "cum": 75},
        {"bracket": 1, "notionalCap": 5000, "maintMarginRatio": 0.01, "cum": 0}]}, {"symbol": "BOZUK"}])
    assert list(r) == ["XRPUSDT"] and r["XRPUSDT"][0] == {"notional_cap": 5000.0, "mmr": 0.01, "maint_amount": 0.0}
    with pytest.raises(RestError):
        BinanceRest("MAINNET").get_signed("/x", "k", "s")


def test_drawdown_lock_enabled_by_default_and_countable_when_off(tmp_path):
    """Canlı: kilit açık ve yalnız elle açılır. Backtest: kilit uygulanmaz, eşik aşımı sayılır (28.12.2026 kararı)."""
    lim = {"drawdown_lock_pct": 6.0, "daily_loss_limit_pct": 1.5}

    live = RiskState(tmp_path / "live.json")
    assert live.dd_lock_enabled is True                        # canlı varsayılanı
    live.update(5000.0, 1, lim)
    live.update(4600.0, 2, lim)                                # zirveden %8 düşüş
    assert live.dd_lock is not None and "yalnız elle" in live.dd_lock["unlock"]
    assert live.dd_lock_shadow["count"] == 0

    bt = RiskState(tmp_path / "bt.json")
    bt.dd_lock_enabled = False
    bt.update(5000.0, 1, lim)
    assert "DRAWDOWN_LOCK_SHADOW" in bt.update(4600.0, 2, lim)
    assert bt.dd_lock is None                                  # yeni giriş durmaz
    bt.update(4590.0, 3, lim)                                  # hâlâ eşiğin üstünde: ikinci kez sayma
    assert bt.dd_lock_shadow["count"] == 1 and bt.dd_lock_shadow["worst_dd_pct"] == 8.2
    bt.update(4950.0, 4, lim)                                  # eşiğin altına dönüş
    assert "DRAWDOWN_LOCK_SHADOW" in bt.update(4600.0, 5, lim)
    assert bt.dd_lock_shadow["count"] == 2

    bt.save()                                                  # bayrak diske yazılmaz, diskten okunmaz
    assert "dd_lock_enabled" not in json.loads((tmp_path / "bt.json").read_text(encoding="utf-8"))
    assert RiskState(tmp_path / "bt.json").dd_lock_enabled is True


def test_slot_sayimi_sembol_basina_cift_kayit_iki_slot_yemez():
    """Aynı sembolün iki pozisyon kaydı TEK slot sayılır.

    28.12.2026: ZILUSDT mutabakatta hem BOTH hem EXTERNAL olarak kaydedildi (zıt yön, net sıfır). Slot kayıt
    başına sayıldığı için max_positions=2 doldu ve 133 giriş POSITION_LIMIT ile reddedildi. Binance one-way
    modunda bir sembolde tek net pozisyon olur; sayım sembol başına olmalı.
    """
    from nmemobot.risk.engine import OpenPos, reserved

    class _Acct:
        pending_risk = pending_notional = 0.0
        pending_slots = 0
        positions = [OpenPos(symbol="ZILUSDT", side="LONG", qty=560014, entry=0.00107, stop=None),
                     OpenPos(symbol="ZILUSDT", side="SHORT", qty=560014, entry=0.001071, stop=None)]

    r = reserved(_Acct(), 0.0, 3)
    assert r["slots"] == 1, r                      # tek sembol = tek slot
    assert r["kayit_sayisi"] == 2                  # ama kayıt sayısı ayrıca bildirilir
    assert r["coklu_kayit"] == ["ZILUSDT"]         # anomali görünür kalır

    class _Iki(_Acct):
        positions = [OpenPos(symbol="ZILUSDT", side="LONG", qty=1, entry=1.0, stop=None),
                     OpenPos(symbol="BTCUSDT", side="LONG", qty=1, entry=1.0, stop=None)]

    r2 = reserved(_Iki(), 0.0, 3)
    assert r2["slots"] == 2 and r2["coklu_kayit"] == []    # farklı semboller normal sayılır
