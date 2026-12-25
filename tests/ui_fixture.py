"""N6 UI testleri için örnek data klasörü (bot dosya biçimleriyle; değerler test verisidir)."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path


def _iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def build(d: Path, now_ms: int | None = None, positions=True) -> Path:
    now = now_ms or int(time.time() * 1000)
    (d / "status").mkdir(parents=True, exist_ok=True)
    for i in range(2):
        syms = {"BTCUSDT": {"stale": None, "last_bar_close": {"15": "x"}, "mark": 50000.0, "funding_rate": 0.0001},
                "ETHUSDT": {"stale": None, "last_bar_close": {"15": "x"}, "mark": 3000.0}} if i == 0 else \
               {"XRPUSDT": {"stale": ["mark"], "last_bar_close": None, "mark": 0.5}}
        (d / "status" / f"feed_s{i}.json").write_text(json.dumps({
            "phase": "N1", "written_at": _iso(now), "clock_offset_ms": 12.0, "loop_lag_last_ms": 3.0,
            "resources": {"rss_mb": 300, "cpu_pct": 4}, "recon_match_pct": 100.0,
            "universe": {"status": "GÜNCEL", "fetched_ms": now - 60000, "subscribed": len(syms), "members": len(syms),
                         "qty_excluded": ["QTY_1000PEPEUSDT: miktar"] if i == 0 else []},
            "symbols": syms}), encoding="utf-8")
    (d / "status" / "k1.json").write_text(json.dumps({"status": "GÜNCEL", "last": {"n": 3, "of": 3, "p95_bps": 2.1}}))
    pos = [{"position_id": "BTCUSDT-PERP.BINANCE-EXEC-1", "symbol": "BTCUSDT", "side": "LONG", "qty": 0.01,
            "avg_px": 50000.0, "unrealized_usdt": 3.2, "stop": 49500.0, "target": 51000.0, "initial_stop": 49500.0,
            "opened_ms": now - 3600000, "strategy_id": "S20_SUPERTREND", "own": True, "protected": True,
            "planned_risk_usdt": 5.0, "trail": None}] if positions else []
    (d / "status" / "execution.json").write_text(json.dumps({
        "at_ms": now, "environment": "BINANCE_DEMO", "trading_state": "ACTIVE", "kill_switch": False, "equity": 5000.0,
        "balance": 4996.8, "positions": pos, "orders": [], "limits": None, "limits_info": {}, "limits_error": None,
        "modes": {"operator_confirm": False, "external_policy": "REPORT"}, "guards_enabled": False,
        "risk_state": {"day_key": "2026-12-25", "day_start": 5010.0, "peak": 5050.0, "dd_lock": None,
                       "daily_lock_day": None, "mode": "NORMAL"}, "pending_intents": [], "roundtrip": None}))
    (d / "strategy").mkdir(exist_ok=True)
    (d / "strategy" / "signals.jsonl").write_text(json.dumps({"sid": "S20_SUPERTREND", "s": "BTCUSDT",
                                                               "bar_open_ms": now - 3600000, "kind": "entry"}) + "\n")
    (d / "settings").mkdir(exist_ok=True)
    (d / "settings" / "strategy_settings.json").write_text(json.dumps({"strategies": {
        "S20_SUPERTREND": {"active": True, "symbols": ["BTCUSDT", "ETHUSDT"], "timeframe": "15m",
                           "params": {"atr_period": 10, "multiplier": 3.0}},
        "S01_ALPHATREND": {"active": False, "symbols": ["BTCUSDT"], "timeframe": "1h", "params": {"period": 14}},
        "S17_COINTEGRATION_PAIRS": {"active": False, "symbols": ["BTCUSDT"], "timeframe": "15m", "params": {}}}}))
    led = d / "ledger"
    led.mkdir(exist_ok=True)
    recs = []
    for k, (sym, side, net, entry, exit_) in enumerate([("BTCUSDT", "BUY", 12.5, 49000.0, 49600.0),
                                                        ("ETHUSDT", "SELL", -6.0, 3000.0, 3030.0),
                                                        ("BTCUSDT", "SELL", 4.0, 50500.0, 50300.0)]):
        t0 = now - (5 - k) * 86400000
        recs += [{"at": _iso(t0 - 1000), "t": "risk_decision", "s": sym, "side": "LONG" if side == "BUY" else "SHORT",
                  "src": "S20_SUPERTREND", "decision": "APPROVE", "reasons": [], "qty": 0.01, "binding": "risk_per_trade",
                  "equity": 5000.0, "planned_risk_usdt": 6.0},
                 {"at": _iso(t0 - 900), "t": "entry_submitted", "s": sym, "side": "LONG" if side == "BUY" else "SHORT",
                  "qty": "0.01", "sl": str(entry * (0.99 if side == "BUY" else 1.01)), "tp": "None", "ref": str(entry),
                  "src": "S20_SUPERTREND", "reason": "supertrend yön değişti", "orders": [f"O-{k}-E", f"O-{k}-SL"]},
                 {"at": _iso(t0), "t": "fill", "order": f"O-{k}-E", "s": sym + "-PERP", "side": side, "qty": "0.01",
                  "px": str(entry), "commission": "0.25 USDT", "liq": "TAKER"},
                 {"at": _iso(t0 + 7200000), "t": "position_closed", "s": sym + "-PERP", "sym": sym, "why": "INITIAL_STOP",
                  "net": net, "risk_usdt": 6.0, "src": "S20_SUPERTREND", "at_ms": t0 + 7200000, "pos": f"P-{k}",
                  "opened_ms": t0, "side": side, "notional_usdt": entry * 0.01, "avg_px_open": entry,
                  "avg_px_close": exit_, "qty": 0.01, "fees_usdt": 0.5, "initial_stop": entry * (0.99 if side == "BUY" else 1.01),
                  "target": None}]
    recs.append({"at": _iso(now - 1000), "t": "kill_switch", "on": False})
    (led / f"trades_{datetime.now(timezone.utc):%Y%m}.jsonl").write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    (d / "market" / "features").mkdir(parents=True, exist_ok=True)
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    (d / "market" / "features" / f"book_{day}_s0.jsonl").write_text(json.dumps({
        "s": "BTCUSDT", "tf": 15, "close": _iso(now - 60000), "at": _iso(now - 59000), "mid": 50000.0, "spread_bps": 0.02,
        "levels": [20, 20], "book_age_ms": 120, "b10": {"bid": 5.1, "ask": 4.2, "imb": 0.0968, "covered": True}}) + "\n")
    (d / "market" / f"liquidations_{day}.jsonl").write_text("\n".join(json.dumps(
        {"symbol": "ETHUSDT", "side": sd, "qty": "1", "avg_price": "3000", "notional_usdt": 3000.0, "status": "FILLED",
         "trade_time_ms": now - 1000, "kind": "snapshot_1s"}) for sd in ("BUY", "SELL", "SELL")) + "\n")
    (d / "bekci_state.json").write_text(json.dumps({"last_backup_s": now / 1000 - 3600}))
    bt = d / "reports" / "backtest"
    bt.mkdir(parents=True, exist_ok=True)
    (bt / "backtest_20261220T100000Z.json").write_text(json.dumps({
        "spec": {"start": "2026-01-01", "end": "2026-03-01", "balance_usdt": 5000.0, "taker_fee": "0.0005"},
        "strategies": ["S20_SUPERTREND"], "symbols_used": ["BTCUSDT"], "symbols_skipped": [], "trades": 10,
        "by_strategy": {"S20_SUPERTREND": {"trades": 10, "wins": 6, "gross_win": 120.0, "gross_loss": 60.0, "net": 60.0,
                                           "win_rate": 0.6, "profit_factor": 2.0}},
        "net_usdt": 60.0, "end_balance_usdt": 5060.0, "max_drawdown_pct_closed": 1.2, "risk_rejections": {},
        "note": "simülasyon"}))
    return d
