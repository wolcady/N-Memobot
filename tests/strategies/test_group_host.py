"""GroupHost (S17/S19 canlı servisi) Nautilus BacktestEngine üzerinde: 15m -> tam saat, gölge kaydı, açıkken grup emri."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig
from nautilus_trader.config import LoggingConfig
from nautilus_trader.model.currencies import USDT
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import AccountType, OmsType
from nautilus_trader.model.identifiers import TraderId, Venue
from nautilus_trader.model.objects import Money
from nautilus_trader.test_kit.providers import TestInstrumentProvider

from nmemobot.execution.core import ExecutionCore, ExecutionCoreConfig, save_modes
from nmemobot.strategies.group_host import GroupHost, GroupHostConfig

BRACKETS = json.dumps({"_source": "test", "*": [{"notional_cap": 1e12, "mmr": 0.025, "maint_amount": 0}]})
P17 = {"training_days": 8, "z_lookback": 40, "discovery_interval_h": 24, "min_correlation": 0.3,
       "budget_usdt": 20.0, "max_gross_usdt": 3000.0}


def _bars(inst, closes_h, t0, rng):
    out = []
    bt = BarType.from_str(f"{inst.id}-15-MINUTE-LAST-EXTERNAL")
    prev = closes_h[0]
    for i, c in enumerate(closes_h):
        path = np.linspace(prev, c, 5)[1:] * (1 + rng.normal(0, 0.0003, 4))
        path[-1] = c
        o = prev
        for k, cc in enumerate(path):
            hi, lo = max(o, cc) * 1.0004, min(o, cc) * 0.9996
            ts = t0 + (i * 4 + k + 1) * 900 * 10**9
            out.append(Bar(bt, inst.make_price(o), inst.make_price(hi), inst.make_price(lo), inst.make_price(cc),
                           inst.make_qty(1000), ts, ts))
            o = cc
        prev = c
    return out


def run(tmp_path, enabled, hours=520, seed=4):
    rng = np.random.default_rng(seed)
    b, e = TestInstrumentProvider.btcusdt_perp_binance(), TestInstrumentProvider.ethusdt_perp_binance()
    le = np.cumsum(rng.normal(0, 0.008, hours)) + np.log(3000)
    ou = np.zeros(hours)
    for i in range(1, hours):
        ou[i] = 0.8 * ou[i - 1] + rng.normal(0, 0.01)
    lb = np.log(50000) - 1.1 * np.log(3000) + 1.1 * le + ou
    d = Path(tmp_path)
    (d / "settings").mkdir(parents=True, exist_ok=True)
    (d / "settings" / "strategy_settings.json").write_text(json.dumps({"strategies": {
        "S17_COINTEGRATION_PAIRS": {"active": True, "symbols": ["BTCUSDT", "ETHUSDT"], "params": P17}}}))
    if enabled:
        save_modes(d / "settings" / "execution_modes.json", {"multileg_enabled": True}, "test")
    eng = BacktestEngine(BacktestEngineConfig(trader_id=TraderId("BT-001"), logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(Venue("BINANCE"), OmsType.NETTING, AccountType.MARGIN, starting_balances=[Money(10000, USDT)],
                  base_currency=None)
    eng.add_instrument(b)
    eng.add_instrument(e)
    t0 = pd.Timestamp("2026-01-01", tz="UTC").value
    eng.add_data(_bars(b, np.exp(lb), t0, rng) + _bars(e, np.exp(le), t0, rng))
    ex = ExecutionCore(ExecutionCoreConfig(data_dir=str(d), brackets_json=BRACKETS, repo_tests_path="yok.yaml",
                                           control_poll_s=300))
    eng.add_strategy(ex)
    gh = GroupHost(GroupHostConfig(data_dir=str(d), aggregate_15m=True, grace_s=0, warmup=False, reload_s=3600))
    eng.add_actor(gh)
    ex._kernel_risk_engine = eng.kernel.risk_engine
    eng.run()
    ledger = [json.loads(x) for f in (d / "ledger").glob("*.jsonl") for x in f.read_text().splitlines()] \
        if (d / "ledger").exists() else []
    return eng, gh, ledger, d


def test_shadow_mode_records_decisions_and_sends_nothing(tmp_path):
    eng, gh, ledger, d = run(tmp_path, enabled=False)
    shadow = [json.loads(x) for x in (d / "strategy" / "groups_shadow.jsonl").read_text().splitlines()]
    assert any(r["kind"] == "GROUP_ENTER" for r in shadow), "gölgede en az bir giriş kararı"
    assert all(r["live"] is False for r in shadow)
    assert not eng.cache.orders() and not any(r["t"].startswith("group_") for r in ledger)
    st = json.loads((d / "status" / "groups.json").read_text())
    assert st["mode"] == "SHADOW" and "S17_COINTEGRATION_PAIRS" in st["services"]
    assert 200 < len(gh.bars["BTCUSDT"]) <= 400                # 15m -> tam saat; geçmiş ısınma + payla sınırlı


def test_enabled_mode_sends_group_through_risk(tmp_path):
    eng, gh, ledger, d = run(tmp_path, enabled=True)
    sub = [r for r in ledger if r["t"] == "group_submitted"]
    rd = [r for r in ledger if r["t"] == "risk_decision" and r.get("side") == "GROUP"]
    assert rd and sub, "açıkken grup Risk'ten geçip gönderilmeli"
    assert all(len(r["legs"]) == 2 for r in sub)
    assert any(r["t"] == "group_state" and r["to"] == "ACTIVE" for r in ledger)
    svc = gh.svc["S17_COINTEGRATION_PAIRS"]
    assert not any(o.get("pending") for o in svc.open_.values())   # doluş geri bildirimi işlendi
