"""İşlem grafikleri: Plotly figürleri sunucu tarafında kurulur (UI yalnız çizer).

Neden burada: grafik mantığı (giriş/çıkış işaretleri, ilk stop, takip stopu basamakları, hedef, pozisyon penceresi)
testlenebilir olsun ve arayüzün her yerinde aynı görünsün.  Çıktı Plotly figür sözlüğüdür ({"data": [...],
"layout": {...}}); sayfa `Plotly.react` ile çizer, güncellemede yeniden kurulum olmaz.

Kural: veri uydurulmaz.  Mum yoksa boş figür ve açıklama döner; eksik alan (hedef, çıkış) çizilmez.
"""
from __future__ import annotations

from typing import Any

# UI paletiyle uyumlu renkler (koyu tema varsayılanı; açık temada sayfa kendi arka planını verir)
UP, DOWN = "#39dc97", "#ff6f6f"
INK, MUT, LINE = "#e7ecf3", "#8b96a8", "#262f4d"
STOP_C, TRAIL_C, TARGET_C, ENTRY_C = "#ff6f6f", "#f5b544", "#39dc97", "#6f9bff"
STRAT_C = ("#c08cff", "#5bc8ff", "#ffa6d2", "#9ad36b")       # strateji çizgileri (fiyattan ayrışsın)
PANEL_C = ("#c08cff", "#5bc8ff")
ZONE_C = {"LONG": "#39dc97", "SHORT": "#ff6f6f", None: "#8b96a8"}
TR = {"INITIAL_STOP": "ilk stop", "TRAILING_STOP": "takip stopu", "TARGET": "hedef",
      "MANUAL_CLOSE": "elle kapatma", "PROTECTION_FAILED": "koruma kurulamadı", "REVERSE": "ters sinyal",
      "STRATEGY_EXIT": "strateji çıkışı"}


def _axis(title: str | None = None, **kw) -> dict:
    ax = {"gridcolor": LINE, "zeroline": False, "linecolor": LINE, "tickfont": {"color": MUT, "size": 11},
          "titlefont": {"color": MUT, "size": 11}}
    if title:
        ax["title"] = title
    ax.update(kw)
    return ax


def _stop_steps(initial: float | None, stops: list[dict], t0: int, t1: int) -> tuple[list[int], list[float], list[str]]:
    """Takip stopunun basamak çizgisi: her güncelleme bir sonraki güncellemeye kadar geçerli."""
    xs: list[int] = []
    ys: list[float] = []
    tx: list[str] = []
    cur = initial
    if cur is not None:
        xs.append(t0)
        ys.append(cur)
        tx.append("ilk stop")
    for s in sorted(stops, key=lambda s: s["ms"]):
        if s.get("price") is None:
            continue
        if cur is not None:
            xs.append(s["ms"])
            ys.append(cur)
            tx.append("")
        cur = float(s["price"])
        xs.append(s["ms"])
        ys.append(cur)
        tx.append(str(s.get("src") or "takip"))
    if cur is not None:
        xs.append(t1)
        ys.append(cur)
        tx.append("")
    return xs, ys, tx


def _zone_shapes(overlay: dict | None, t1: int) -> tuple[list[dict], list[dict]]:
    """Stratejinin alanları (FVG, order block, arz/talep, destek-direnç, Fibonacci) dikdörtgen olarak."""
    if not overlay:
        return [], []
    shapes, kinds = [], {}
    for z in (overlay.get("zones") or [])[:12]:
        col = ZONE_C.get(z.get("dir"), ZONE_C[None])
        x1 = t1 if z.get("active") else z["to_ms"]        # yalnız hâlâ geçerli alan sağa uzar
        shapes.append({"type": "rect", "xref": "x", "yref": "y", "x0": z["from_ms"], "x1": x1,
                       "y0": z["low"], "y1": z["high"], "fillcolor": col, "opacity": 0.15,
                       "line": {"color": col, "width": 0.8, "dash": "dot"}, "layer": "below"})
        kinds.setdefault(z["label"], col)
    legend = [{"type": "scatter", "mode": "lines", "name": lb, "x": [None], "y": [None],   # açıklama şeridi için
               "line": {"color": c, "width": 6}, "opacity": 0.45, "hoverinfo": "skip",
               "xaxis": "x", "yaxis": "y"} for lb, c in kinds.items()]
    return shapes, legend


def _panel_traces(overlay: dict | None) -> list[dict]:
    """Fiyat ölçeğinde olmayan seriler (RSI, ADX, CVD…) alt panele."""
    out = []
    for i, pl in enumerate((overlay or {}).get("panels") or []):
        out.append({"type": "scatter", "mode": "lines", "name": pl["label"], "x": pl["x"], "y": pl["y"],
                    "line": {"color": PANEL_C[i % len(PANEL_C)], "width": 1.3}, "connectgaps": False,
                    "hovertemplate": pl["label"] + " %{y:.4g}<extra></extra>", "xaxis": "x", "yaxis": "y3"})
    return out


def _strategy_traces(overlay: dict | None) -> list[dict]:
    """Stratejinin kendi çizgisi, pivot zikzağı ve ürettiği AL/SAT sinyalleri (nmemobot.api.overlay çıktısı)."""
    if not overlay:
        return []
    out: list[dict] = []
    piv = overlay.get("pivots") or []
    if len(piv) >= 2:
        out.append({"type": "scatter", "mode": "lines+markers", "name": "pivot zikzağı",
                    "x": [p["ms"] for p in piv], "y": [p["price"] for p in piv],
                    "line": {"color": "#8b96a8", "width": 1, "dash": "dot"},
                    "marker": {"size": 5, "color": "#8b96a8"},
                    "text": [("tepe" if p.get("kind") == "H" else "dip") for p in piv],
                    "hovertemplate": "%{text} %{y}<extra></extra>", "xaxis": "x", "yaxis": "y"})
    for i, ln in enumerate(overlay.get("lines") or []):
        out.append({"type": "scatter", "mode": "lines", "name": ln["label"], "x": ln["x"], "y": ln["y"],
                    "line": {"color": STRAT_C[i % len(STRAT_C)], "width": 1.5}, "connectgaps": False,
                    "hovertemplate": ln["label"] + " %{y}<extra></extra>", "xaxis": "x", "yaxis": "y"})
    sig = overlay.get("signals") or []
    for side, sym, col, nm in (("LONG", "triangle-up", UP, "strateji AL"), ("SHORT", "triangle-down", DOWN, "strateji SAT")):
        pts = [s for s in sig if s.get("side") == side]
        if not pts:
            continue
        out.append({"type": "scatter", "mode": "markers", "name": nm, "x": [s["ms"] for s in pts],
                    "y": [s["price"] for s in pts],
                    "marker": {"symbol": sym + "-open", "size": 9, "color": col, "line": {"width": 1.6}},
                    "hovertemplate": nm + " %{y}<extra></extra>", "xaxis": "x", "yaxis": "y"})
    return out


def trade_figure(trade: dict, candles: list[dict], stops: list[dict] | None = None,
                 note: str | None = None, overlay: dict | None = None) -> dict[str, Any]:
    """Bir işlemin (açık ya da kapalı) mum grafiği + strateji katmanları."""
    stops = stops or []
    sym = trade.get("symbol") or ""
    long_ = str(trade.get("direction", "")).upper() in ("LONG", "BUY")
    entry_ms, exit_ms = trade.get("entry_ms"), trade.get("exit_ms")
    data: list[dict] = []
    if not candles:
        return {"data": [], "layout": _layout(sym, trade, note or "Mum verisi yok", has_volume=False)}

    t0 = candles[0]["t"]
    t1 = candles[-1]["t"]
    data.append({"type": "candlestick", "name": sym, "x": [c["t"] for c in candles],
                 "open": [c["o"] for c in candles], "high": [c["h"] for c in candles],
                 "low": [c["l"] for c in candles], "close": [c["c"] for c in candles],
                 "increasing": {"line": {"color": UP, "width": 1}, "fillcolor": UP},
                 "decreasing": {"line": {"color": DOWN, "width": 1}, "fillcolor": DOWN},
                 "xaxis": "x", "yaxis": "y", "showlegend": False})
    data.append({"type": "bar", "name": "hacim", "x": [c["t"] for c in candles], "y": [c.get("v") or 0 for c in candles],
                 "marker": {"color": [UP if c["c"] >= c["o"] else DOWN for c in candles], "opacity": 0.35},
                 "xaxis": "x", "yaxis": "y2", "showlegend": False, "hoverinfo": "skip"})

    data += _strategy_traces(overlay)              # strateji çizgisi mumların üstünde, seviyelerin altında
    xs, ys, tx = _stop_steps(trade.get("stop"), stops, entry_ms or t0, exit_ms or t1)
    if xs:
        data.append({"type": "scatter", "mode": "lines", "name": "stop", "x": xs, "y": ys, "text": tx,
                     "line": {"color": TRAIL_C if stops else STOP_C, "width": 1.6, "dash": "dot", "shape": "hv"},
                     "hovertemplate": "stop %{y}<br>%{text}<extra></extra>", "xaxis": "x", "yaxis": "y"})
    if trade.get("target") is not None:
        data.append({"type": "scatter", "mode": "lines", "name": "hedef", "x": [entry_ms or t0, exit_ms or t1],
                     "y": [trade["target"], trade["target"]],
                     "line": {"color": TARGET_C, "width": 1.4, "dash": "dash"},
                     "hovertemplate": "hedef %{y}<extra></extra>", "xaxis": "x", "yaxis": "y"})
    if entry_ms and trade.get("entry_price") is not None:
        data.append({"type": "scatter", "mode": "markers+text", "name": "giriş", "x": [entry_ms],
                     "y": [trade["entry_price"]], "text": ["giriş"], "textposition": "bottom center" if long_ else "top center",
                     "textfont": {"color": ENTRY_C, "size": 10},
                     "marker": {"symbol": "triangle-up" if long_ else "triangle-down", "size": 13, "color": ENTRY_C,
                                "line": {"color": "#0a0d12", "width": 1}},
                     "hovertemplate": ("LONG" if long_ else "SHORT") + " giriş %{y}<extra></extra>",
                     "xaxis": "x", "yaxis": "y"})
    if exit_ms and trade.get("exit_price") is not None:
        why = TR.get(str(trade.get("exit_reason") or ""), str(trade.get("exit_reason") or "çıkış"))
        data.append({"type": "scatter", "mode": "markers+text", "name": "çıkış", "x": [exit_ms],
                     "y": [trade["exit_price"]], "text": [why], "textposition": "top center" if long_ else "bottom center",
                     "textfont": {"color": INK, "size": 10},
                     "marker": {"symbol": "x", "size": 11, "color": INK, "line": {"color": "#0a0d12", "width": 1}},
                     "hovertemplate": why + " %{y}<extra></extra>", "xaxis": "x", "yaxis": "y"})
    data += _panel_traces(overlay)
    zsh, zleg = _zone_shapes(overlay, t1)
    data += zleg
    lay = _layout(sym, trade, note, has_volume=True, window=(entry_ms, exit_ms or t1),
                  has_panel=bool((overlay or {}).get("panels")))
    lay["shapes"] = (lay.get("shapes") or []) + zsh
    sn = (overlay or {}).get("note")
    if sn:
        lay.setdefault("annotations", []).append(
            {"text": sn, "xref": "paper", "yref": "paper", "x": 1, "y": -0.13, "xanchor": "right",
             "showarrow": False, "font": {"color": MUT, "size": 10}})
        lay["margin"]["b"] = 46
    return {"data": data, "layout": lay}


def _layout(sym: str, trade: dict, note: str | None, has_volume: bool,
            window: tuple[int | None, int | None] | None = None, has_panel: bool = False) -> dict:
    shapes = []
    if window and window[0]:
        shapes.append({"type": "rect", "xref": "x", "yref": "paper", "x0": window[0], "x1": window[1],
                       "y0": 0, "y1": 1, "fillcolor": ENTRY_C, "opacity": 0.06, "line": {"width": 0}, "layer": "below"})
    lay = {
        "paper_bgcolor": "rgba(0,0,0,0)", "plot_bgcolor": "rgba(0,0,0,0)",
        "font": {"color": INK, "family": "system-ui,-apple-system,Segoe UI,Roboto,sans-serif"},
        "margin": {"l": 12, "r": 66, "t": 26, "b": 30},
        "xaxis": {**_axis(), "rangeslider": {"visible": False}, "type": "date",
                  "anchor": "y2" if has_volume else "y"},   # saat etiketleri hacim şeridinin altında
        "yaxis": {**_axis(), "domain": ([0.46, 1.0] if has_panel else [0.26, 1.0]) if has_volume else [0, 1],
                  "side": "right", "nticks": 6, "separatethousands": True, "automargin": True},
        "yaxis2": {**_axis(), "domain": [0, 0.16] if has_panel else [0, 0.18], "showticklabels": False},
        "yaxis3": {**_axis(), "domain": [0.22, 0.40], "side": "right", "nticks": 3,
                   "visible": has_panel, "showticklabels": has_panel},
        "showlegend": True, "hovermode": "x unified", "dragmode": "pan",
        "legend": {"orientation": "h", "x": 0, "y": 1.02, "xanchor": "left", "yanchor": "bottom",
                   "bgcolor": "rgba(0,0,0,0)", "font": {"size": 10.5, "color": MUT}},
        "shapes": shapes,
    }
    if note:
        lay["annotations"] = [{"text": note, "xref": "paper", "yref": "paper", "x": 0.5, "y": 0.5,
                               "showarrow": False, "font": {"color": MUT, "size": 12}}]
    return lay
