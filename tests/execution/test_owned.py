"""26.12: yeniden başlatmada sahiplenme — kaynak yalnız kendi işlem defterimiz."""
import json

from nmemobot.execution.owned import owned_positions


def _w(tmp_path, rows, name="trades_202612.jsonl"):
    d = tmp_path / "ledger"
    d.mkdir(exist_ok=True)
    (d / name).write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_owned_from_ledger(tmp_path):
    _w(tmp_path, [
        {"t": "entry_submitted", "s": "XRPUSDT", "src": "ROUND_TRIP", "side": "LONG", "orders": ["O-1"]},
        {"t": "fill", "order": "O-1", "s": "XRPUSDT-PERP"},
        {"t": "position_closed", "s": "XRPUSDT-PERP", "sym": "XRPUSDT"},
        {"t": "entry_submitted", "s": "ETHUSDT", "src": "S20_SUPERTREND", "side": "SHORT", "orders": ["O-2"]},
        {"t": "fill", "order": "O-2", "s": "ETHUSDT-PERP"},
        {"t": "entry_submitted", "s": "BTCUSDT", "src": "S20_SUPERTREND", "side": "SHORT", "orders": ["O-3"]},   # dolmadı
        {"t": "fill", "order": "O-9", "s": "SOLUSDT-PERP"},                                                     # koruma/elle
        "bozuk",
    ])
    own = owned_positions(tmp_path)
    assert set(own) == {"ETHUSDT"} and own["ETHUSDT"]["src"] == "S20_SUPERTREND" and own["ETHUSDT"]["opening"] == "O-2"


def test_owned_empty_without_ledger(tmp_path):
    assert owned_positions(tmp_path) == {}
