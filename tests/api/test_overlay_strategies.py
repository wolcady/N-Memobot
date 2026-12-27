"""Her TAŞINMIŞ strateji grafikte görünür olmalı: ya çizgisi/alanı/pivotu çıkar ya da sebebi yazar.

Mumlar zamanın deterministik fonksiyonudur (ağ yok); amaç çizimin doğru sayıları göstermesi değil,
her stratejinin kendi kodundan çizilebilir bir şey üretmesi ve sessizce boş kalmaması.
"""
from __future__ import annotations

import math

import pytest

from nmemobot.api.overlay import default_tf, need_bars_15m, strategy_overlay
from nmemobot.strategies.host import PORTED

IV = 900_000
T0 = 1_700_000_000_000 - 1_700_000_000_000 % IV


def candles(n: int) -> list[dict]:
    out = []
    for i in range(n):
        t = T0 + i * IV
        k = t / IV
        px = (lambda j: 50000 * (1 + 0.06 * math.sin(j / 180) + 0.025 * math.sin(j / 41)
                                 + 0.01 * math.sin(j / 7.3) + 0.004 * math.sin(j / 1.7)))
        o, c = px(k), px(k + 1)
        v = 800 + 400 * abs(math.sin(t / 311000.0))
        out.append({"t": t, "o": o, "h": max(o, c) * 1.002, "l": min(o, c) * 0.998, "c": c,
                    "v": v, "q": v * o, "tbb": v * (0.4 + 0.2 * math.sin(t / 417000.0))})
    return out


CS = candles(3600)


@pytest.mark.parametrize("sid", sorted(PORTED))
def test_every_ported_strategy_draws_something_or_says_why(sid):
    ov = strategy_overlay(sid, "BTCUSDT", default_tf(sid) or "15m", {}, CS)   # strateji kendi diliminde koşar
    drawn = ov["lines"] or ov["panels"] or ov["zones"] or ov["pivots"]
    assert drawn or ov["note"], f"{sid}: ne çizim ne de sebep"
    assert "durdu" not in (ov["note"] or ""), f"{sid}: strateji çizim sırasında hata verdi — {ov['note']}"
    for d in ov["lines"] + ov["panels"]:
        assert len(d["x"]) == len(d["y"]) and any(y is not None for y in d["y"])
    for z in ov["zones"]:
        assert z["low"] <= z["high"] and z["from_ms"] <= z["to_ms"]


def test_known_strategies_draw_their_signature_layer():
    """Bilinen stratejilerin imza katmanı: Supertrend çizgisi, Donchian bandı, CVD paneli, VWAP."""
    want = {"S20_SUPERTREND": ("Supertrend", "lines"), "S04_DONCHIAN": ("Donchian", "lines"),
            "S06_VWAP_RECLAIM": ("VWAP", "lines"), "S10_CVD_DIVERGENCE": ("CVD", "panels"),
            "S01_ALPHATREND": ("AlphaTrend", "lines"), "S18_INTRADAY_MOMENTUM": ("EMA", "lines")}
    for sid, (needle, where) in want.items():
        ov = strategy_overlay(sid, "BTCUSDT", "15m", {}, CS)
        labels = " | ".join(d["label"] for d in ov[where])
        assert needle.lower() in labels.lower(), f"{sid}: {needle} yok ({labels or 'boş'})"


def test_pivot_strategies_have_zigzag():
    for sid in ("S16_SMC_SWEEP_MSS_RETEST", "S21_ELLIOTT_WAVE", "S12_FIBONACCI_TREND_PULLBACK"):
        ov = strategy_overlay(sid, "BTCUSDT", default_tf(sid) or "15m", {}, CS)
        assert len(ov["pivots"]) >= 2, sid
        assert all(p["kind"] in ("H", "L") and p["price"] > 0 for p in ov["pivots"])


def test_warmup_need_is_reported_not_silently_empty():
    ov = strategy_overlay("S13_ORDER_BLOCK_BOS_RETEST", "BTCUSDT", "1h", {}, CS[:50])
    assert "mum gerekir" in ov["note"] and need_bars_15m("S13_ORDER_BLOCK_BOS_RETEST", "15m", {}) > 1000


def test_window_clips_warmup_bars_out_of_the_drawing():
    w = (CS[-200]["t"], CS[-1]["t"])
    ov = strategy_overlay("S20_SUPERTREND", "BTCUSDT", "15m", {}, CS, w)
    xs = [x for d in ov["lines"] for x in d["x"]]
    assert xs and min(xs) >= w[0] - IV and max(xs) <= w[1]
