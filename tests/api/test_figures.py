"""İşlem grafiği figürleri: strateji katmanları (giriş, çıkış, ilk stop, takip basamakları, hedef)."""
from nmemobot.api.figures import trade_figure

C = [{"t": 1000 + i * 60000, "o": 100 + i, "h": 101 + i, "l": 99 + i, "c": 100.5 + i, "v": 10 + i} for i in range(5)]
T = {"symbol": "BTCUSDT", "direction": "LONG", "entry_ms": 1000, "entry_price": 100.0, "exit_ms": 241000,
     "exit_price": 104.0, "exit_reason": "TRAILING_STOP", "stop": 98.0, "target": 106.0,
     "strategy_id": "S20_SUPERTREND", "status": "CLOSED"}


def _trace(fig, name):
    return next((d for d in fig["data"] if d.get("name") == name), None)


def test_all_strategy_layers_present():
    fig = trade_figure(T, C, [{"ms": 121000, "price": 99.5, "src": "TAKIP"}, {"ms": 181000, "price": 101.0, "src": "TAKIP"}])
    assert _trace(fig, "BTCUSDT")["type"] == "candlestick"
    for name in ("hacim", "stop", "hedef", "giriş", "çıkış"):
        assert _trace(fig, name) is not None, name
    st = _trace(fig, "stop")
    assert st["line"]["shape"] == "hv"                       # basamak: her stop bir sonrakine kadar geçerli
    assert st["y"][0] == 98.0 and st["y"][-1] == 101.0       # ilk stoptan son takip seviyesine
    assert st["x"][-1] == T["exit_ms"]
    assert _trace(fig, "çıkış")["text"] == ["takip stopu"]   # kapanış nedeni Türkçe
    assert fig["layout"]["shapes"][0]["x0"] == 1000          # pozisyon penceresi gölgeli


def test_open_position_runs_to_last_candle_and_has_no_exit():
    o = dict(T, status="OPEN", exit_ms=None, exit_price=None, exit_reason=None, target=None)
    fig = trade_figure(o, C, [{"ms": 121000, "price": 99.5, "src": "TAKIP"}])
    assert _trace(fig, "çıkış") is None and _trace(fig, "hedef") is None
    assert _trace(fig, "stop")["x"][-1] == C[-1]["t"]        # açık pozisyonda son muma kadar
    assert "title" not in fig["layout"]                      # başlık kart başlığında, grafikte değil
    assert fig["layout"]["legend"]["orientation"] == "h"     # katmanlar adlarıyla görünür


def test_no_candles_gives_empty_figure_with_note():
    fig = trade_figure(T, [])
    assert fig["data"] == [] and "Mum verisi yok" in fig["layout"]["annotations"][0]["text"]


def test_short_markers_point_down():
    fig = trade_figure(dict(T, direction="SHORT"), C)
    assert _trace(fig, "giriş")["marker"]["symbol"] == "triangle-down"


def test_figure_interval_auto_follows_strategy_timeframe(monkeypatch):
    """4 saatlik strateji 15d grafikte ısınamıyordu: interval=auto stratejinin kendi dilimini seçer (28.12)."""
    from nmemobot.api import api as A
    seen = {}

    class FakeApi(A.Api):
        def __init__(self):
            pass
        def closed_trades(self):
            return [{"trade_id": "T1", "symbol": "BTCUSDT", "strategy_id": "S21_X", "direction": "LONG",
                     "entry_ms": 1_700_000_000_000, "exit_ms": 1_700_050_000_000, "entry_price": 100.0,
                     "exit_price": 101.0, "stop": 99.0, "target": None, "exit_reason": "TP",
                     "realized_usdt": 1.0, "risk_usdt": 1.0, "entry_qty": 1.0}]
        def candles(self, q):
            seen["interval"] = q["interval"]
            seen["span_ms"] = q["to_ms"] - q["from_ms"]
            return {"source": "test", "candles": [{"t": 1_700_000_000_000 + i * 14_400_000, "o": 100, "h": 101,
                                                   "l": 99, "c": 100.5, "v": 1.0} for i in range(30)]}
        def stop_history(self, *a):
            return []
        def strategy_layer(self, *a, **k):
            return {"status": "UNRATED", "why": "test"}

    monkeypatch.setattr("nmemobot.api.overlay.default_tf", lambda sid: "4h" if sid.startswith("S21") else "15m")
    out = FakeApi().figure({"trade_id": "T1"})                       # interval verilmedi -> auto
    assert seen["interval"] == "4h" and out["interval"] == "4h"
    assert seen["span_ms"] > 80 * 14_400_000                         # ısınma 4 saatlik barlarla ölçülüyor

    seen.clear()
    out = FakeApi().figure({"trade_id": "T1", "interval": "15m"})     # elle seçim üstün
    assert seen["interval"] == "15m" and out["interval"] == "15m"
