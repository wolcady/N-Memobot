"""Grafik için strateji katmanı: stratejinin KENDİ kodu mumlar üzerinde yeniden koşturulur.

Neden böyle: çizgiyi burada yeniden yazmak ikinci bir hesap motoru olurdu ve grafikle botun gördüğü
asla aynı kalmazdı.  Bunun yerine strateji sınıfının bir kopyası (tek kullanımlık, pozisyonsuz bağlam)
mumları sırayla yiyor; her barın `conditions` çıktısındaki sayısal değerler çizgi, LONG/SHORT sonuçları
sinyal işareti oluyor.  Karar üretmez, emir vermez, hiçbir şey yazmaz — yalnız okunur çizim verisi.

Sınırlar dürüstçe bildirilir: strateji taşınmadıysa, mum aralığı stratejinin zaman diliminden farklıysa
ya da ısınma için yeterli mum yoksa çizgi çizilmez, sebebi `note` ile döner.
"""
from __future__ import annotations

from typing import Any

MAX_BARS = 1500              # çizim için üst sınır: grafik penceresi bundan uzunsa çizgi kuyruktan hesaplanır
MIN_COVER = 0.4              # bir koşul, barların bu oranından azında sayı veriyorsa çizgi sayılmaz
# "flip/cross/break..." koşulları olay bildirir, çizgi değildir: değerleri ham bant/seviye olduğu için
# çizilirse grafiği doldurur; bunların gerçekleştiği barlar zaten AL/SAT işaretiyle görünüyor.
EVENT_HINTS = ("flip", "cross", "break", "signal", "trigger", "sweep", "touch", "retest", "bos", "mss", "entry")
LINE_NAMES = {"supertrend": "Supertrend", "alphatrend": "AlphaTrend", "vwap": "VWAP", "ema_fast": "EMA hızlı",
              "ema_slow": "EMA yavaş", "upper": "üst bant", "lower": "alt bant", "mid": "orta",
              "donchian_up": "Donchian üst", "donchian_dn": "Donchian alt", "pivot": "pivot"}


def _label(name: str) -> str:
    return LINE_NAMES.get(name, name.replace("_", " "))


def _break_on_flip(xs: list[int], ys: list, closes: list[float]) -> tuple[list, list]:
    """Çizgi fiyatın diğer tarafına geçtiğinde (yön dönüşü) araya boşluk koy: dik bağlantı çizgisi çizilmesin."""
    ox: list = []
    oy: list = []
    prev = None
    for x, y, c in zip(xs, ys, closes):
        side = None if y is None else (1 if y >= c else -1)
        if prev is not None and side is not None and side != prev:
            ox.append(x - 1)
            oy.append(None)
        ox.append(x)
        oy.append(y)
        if side is not None:
            prev = side
    return ox, oy


def strategy_overlay(sid: str, symbol: str, tf: str, params: dict | None, candles: list[dict],
                     interval: str) -> dict[str, Any]:
    """{lines: [{name,label,x,y}], signals: [{ms,price,side}], note: str|None}"""
    if not sid:
        return {"lines": [], "signals": [], "note": None}
    if interval != tf:
        return {"lines": [], "signals": [], "note": f"strateji çizgisi {tf} mumlarla hesaplanır; "
                                                    f"bu grafik {interval}"}
    try:
        from nmemobot.strategies.host import PORTED
        from nmemobot.strategies.tf import TF_MS, XBar
    except Exception as e:                                        # noqa: BLE001
        return {"lines": [], "signals": [], "note": f"strateji kodu yüklenemedi: {e}"}
    path = PORTED.get(sid)
    if not path:
        return {"lines": [], "signals": [], "note": "bu strateji henüz taşınmadı, çizgisi çizilemiyor"}
    try:
        mod, cls = path.split(":")
        klass = getattr(__import__(mod, fromlist=[cls]), cls)
        strat = klass(symbol, params or {}, tf)
    except Exception as e:                                        # noqa: BLE001
        return {"lines": [], "signals": [], "note": f"strateji kurulamadı: {e}"}

    bars = candles[-MAX_BARS:]
    need = 0
    try:
        need = int(strat.need_bars())
    except Exception:                                             # noqa: BLE001
        pass
    if len(bars) <= need:
        return {"lines": [], "signals": [], "note": f"çizgi için en az {need + 1} mum gerekir "
                                                    f"({len(bars)} mum var)"}

    tf_ms = TF_MS.get(tf, 900_000)
    vals: dict[str, list] = {}
    sigs: list[dict] = []
    xs: list[int] = []
    cl: list[float] = []
    for c in bars:
        b = XBar(int(c["t"]), tf_ms, float(c["o"]), float(c["h"]), float(c["l"]), float(c["c"]),
                 None if c.get("v") is None else float(c["v"]))
        try:
            r = strat.on_bar(b, {})                               # pozisyonsuz bağlam: yalnız değerlendirme
        except Exception as e:                                    # noqa: BLE001
            return {"lines": [], "signals": [], "note": f"strateji {len(xs)}. mumda durdu: {e}"}
        xs.append(b.open_ms)
        cl.append(b.c)
        seen = set()
        for cd in (getattr(r, "conditions", None) or []):
            v, n = cd.get("value"), cd.get("name")
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                continue
            vals.setdefault(n, [None] * (len(xs) - 1)).append(float(v))
            seen.add(n)
        for n, ys in vals.items():                                # bu barda değeri olmayan koşullar boşluk alır
            if n not in seen:
                ys.append(None)
        if getattr(r, "result", "NONE") in ("LONG", "SHORT"):
            sigs.append({"ms": b.open_ms, "price": b.c, "side": r.result})

    lines = []
    for n, ys in vals.items():
        if any(h in n.lower() for h in EVENT_HINTS):
            continue
        ys = ys + [None] * (len(xs) - len(ys))
        cover = sum(1 for y in ys if y is not None) / max(1, len(ys))
        uniq = {round(y, 10) for y in ys if y is not None}
        if cover < MIN_COVER or len(uniq) < 3:                    # bayrak benzeri (0/1) koşullar çizgi değildir
            continue
        gx, gy = _break_on_flip(xs, ys, cl)
        lines.append({"name": n, "label": _label(n), "x": gx, "y": gy})
    lines.sort(key=lambda d: d["name"])
    return {"lines": lines, "signals": sigs, "note": None,
            "strategy_id": sid, "timeframe": tf, "params": dict(getattr(strat, "p", {}) or {})}
