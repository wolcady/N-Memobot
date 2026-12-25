"""N5-01: canlıyla aynı kodla (StrategyHost + Koordinatör + ExecutionCore + Risk + takip stopu) backtest."""
import json
from decimal import Decimal
from pathlib import Path

from nmemobot import backtest as B
from nmemobot import catalog as C

FIX = json.loads((Path(__file__).parent / "fixtures" / "suite_golden.json").read_text())


def xi_row(sym, tick="0.1", step="0.001"):
    return {"symbol": sym, "baseAsset": sym[:-4], "filters": [
        {"filterType": "PRICE_FILTER", "tickSize": tick, "minPrice": "0.1", "maxPrice": "1000000"},
        {"filterType": "LOT_SIZE", "stepSize": step, "minQty": "0.001", "maxQty": "1000"},
        {"filterType": "MARKET_LOT_SIZE", "stepSize": step, "minQty": "0.001", "maxQty": "1000"},
        {"filterType": "MIN_NOTIONAL", "notional": "5"}]}


def test_backtest_same_code_produces_report(tmp_path):
    from nautilus_trader.persistence.catalog import ParquetDataCatalog
    cat = ParquetDataCatalog(str(tmp_path / "cat"))
    t0 = 1_767_225_600_000                                    # 2026-01-01 UTC
    for sym, k in (("BTCUSDT", 500), ("ETHUSDT", 30)):
        rows = [(t0 + i * 900_000, t0 + i * 900_000 + 899_999, Decimal(str(round(o * k, 1))), Decimal(str(round(h * k, 1))),
                 Decimal(str(round(l * k, 1))), Decimal(str(round(c * k, 1))), Decimal("100"), Decimal(str(round(c * k * 100, 2))),
                 10, Decimal("55"), Decimal(str(round(c * k * 55, 2)))) for i, (_, o, h, l, c, *_r) in enumerate(FIX["bars"][:1500])]
        cat.write_data(C.to_bars(rows, sym, "15m", 1, 3), skip_disjoint_check=True)
    sd = tmp_path / "settings"
    sd.mkdir()
    (sd / "strategy_settings.json").write_text(json.dumps({"strategies": {
        "S20_SUPERTREND": {"active": True, "symbols": ["BTCUSDT", "ETHUSDT"], "timeframe": "15m", "params": {}},
        "S01_ALPHATREND": {"active": True, "symbols": ["BTCUSDT"], "timeframe": "15m", "params": {}},
        "S03_FVG": {"active": False, "symbols": ["BTCUSDT"]}}}))
    rep = B.run(B.BacktestSpec(catalog_dir=str(tmp_path / "cat"), start="2026-01-01", end="2026-01-20",
                               settings_dir=str(sd), exchange_info={"symbols": [xi_row("BTCUSDT"), xi_row("ETHUSDT")]},
                               out_dir=str(tmp_path / "out")))
    assert rep.get("error") is None, rep
    assert set(rep["strategies"]) == {"S20_SUPERTREND", "S01_ALPHATREND"} and rep["symbols_used"] == ["BTCUSDT", "ETHUSDT"]
    assert rep["trades"] > 5 and set(rep["by_strategy"]) <= {"S20_SUPERTREND", "S01_ALPHATREND"}
    assert rep["end_balance_usdt"] is not None and Path(rep["files"]).exists()
    assert not (sd / "ledger").exists()                       # kullanıcının ayar klasörüne yazılmaz
