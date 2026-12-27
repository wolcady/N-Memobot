"""Grafik için strateji katmanı: stratejinin KENDİ kodu mumlar üzerinde yeniden koşturulur.

Neden böyle: göstergeyi burada yeniden yazmak ikinci bir hesap motoru olurdu ve grafikle botun gördüğü
zamanla ayrışırdı.  Bunun yerine strateji sınıfının tek kullanımlık bir kopyası mumları sırayla yiyor ve
çizilecek her şey onun kendi içinden okunuyor:

  * `conditions` çıktısındaki sayısal değerler (Supertrend çizgisi, Donchian bandı, önceki gün seviyesi…),
  * stratejinin kullandığı gösterge nesneleri (EMA, SMA, ATR, RSI, ADX, MFI): update() sarmalanıp her
    bardaki değeri kaydediliyor — formül yeniden yazılmıyor, stratejinin hesapladığı sayı alınıyor,
  * Pivots nesnesinin döndürdüğü teyitli tepe/dip noktaları (yapısal stratejilerin zikzağı),
  * stratejiye özel birikimli sayaçlar (S10 CVD gibi) ve LONG/SHORT sonuçları (AL/SAT işaretleri).

Karar üretmez, emir vermez, hiçbir dosyaya yazmaz; strateji dosyalarına da dokunmaz (sarmalama yalnız bu
tek kullanımlık kopyada).  Fiyat ölçeğindeki seriler mumların üstüne, ölçeği farklı olanlar (RSI, ADX,
CVD…) alt panele çizilir.  Çizilemiyorsa sebebi `note` ile döner — sessizce boş bırakılmaz.
"""
from __future__ import annotations

from typing import Any

MAX_BARS = 4000              # çizim için üst sınır (15d mum): 4s EMA200 ısınması ~3300 mum ister
MIN_COVER = 0.3              # barların bu oranından azında değeri olan seri çizilmez
MAX_PANEL = 2                # alt panelde en çok kaç seri
WRAPPABLE = ("EMA", "RMA", "SMA", "ATR", "RSI", "MFI", "ADX", "Pivots")
PANEL_ORDER = ("CVD", "RSI", "ADX", "MFI", "ATR")        # alt panelde öncelik sırası (ATR yalnız başka yoksa)
OSC_CLS = ("RSI", "ADX", "MFI", "ATR")                   # ölçeği fiyattan farklı: her zaman alt panel
ZONE_ATTRS = ("fvgs", "obs", "zones", "levels", "setup")  # alan tutan strateji durumları (FVG, order block, arz-talep, S/R, fib)
ZONE_PAIRS = (("low", "high"), ("bottom", "top"), ("lo", "hi"), ("distal", "proximal"))
ZONE_LABEL = {"fvgs": "FVG", "obs": "order block", "zones": "arz/talep alanı", "levels": "destek/direnç",
              "setup": "Fibonacci alanı"}
# "flip/cross/break..." koşulları olay bildirir, çizgi değildir: değerleri ham bant/seviye olduğu için
# çizilirse grafiği doldurur; bunların gerçekleştiği barlar zaten AL/SAT işaretiyle görünüyor.
EVENT_HINTS = ("flip", "cross", "break", "signal", "trigger", "sweep", "touch", "retest", "bos", "mss", "entry")
LINE_NAMES = {"supertrend": "Supertrend", "alphatrend": "AlphaTrend", "vwap": "VWAP (günlük)",
              "close_gt_prev_high": "Donchian üst", "close_lt_prev_low": "Donchian alt",
              "close_above_prev_high": "önceki tepe", "close_below_prev_low": "önceki dip",
              "pdh_sweep_close_back_below": "önceki gün tepesi", "pdl_sweep_close_back_above": "önceki gün dibi",
              "long_fib_zone_test_and_confirm": "Fibonacci alanı (long)",
              "short_fib_zone_test_and_confirm": "Fibonacci alanı (short)",
              "bull_fvg_first_return": "boğa FVG", "bear_fvg_first_return": "ayı FVG"}
ATTR_NAMES = {"e50": "EMA 50", "e200": "EMA 200", "ef": "EMA hızlı", "em": "EMA orta", "es": "EMA yavaş",
              "ema": "EMA", "bb": "BB ortası", "kce": "Keltner ortası", "atr4": "ATR (4s)", "atr15": "ATR (15d)",
              "e_f": "EMA hızlı", "e_m": "EMA orta", "e_s": "EMA yavaş"}
SCALARS = {"S10_CVD_DIVERGENCE": [("cvd", "CVD (birikimli delta)")]}      # gösterge nesnesi olmayan sayaçlar


def default_tf(sid: str) -> str | None:
    """Stratejinin kendi varsayılan zaman dilimi (ayarlarda yazmıyorsa bu kullanılır: S12/S21 4s, S13 1s…)."""
    try:
        from nmemobot.strategies.host import PORTED, load_class
        return getattr(load_class(PORTED[sid]), "default_tf", None) if sid in PORTED else None
    except Exception:                                             # noqa: BLE001
        return None


def need_bars_15m(sid: str, tf: str, params: dict | None) -> int:
    """Bu strateji çizgisi için kaç adet 15 dakikalık mum gerekiyor (ısınma dahil)?  0: bilinmiyor."""
    try:
        from nmemobot.strategies.host import PORTED, load_class
        if sid not in PORTED:
            return 0
        return int(load_class(PORTED[sid])("X", params or {}, tf).need_15m())
    except Exception:                                             # noqa: BLE001
        return 0


def _label_cond(name: str) -> str:
    return LINE_NAMES.get(name, name.replace("_", " "))


def _label_attr(attr: str, cls: str, n) -> str:
    if attr in ATTR_NAMES:
        return ATTR_NAMES[attr]
    base = {"RMA": "RMA", "EMA": "EMA", "SMA": "SMA", "ATR": "ATR", "RSI": "RSI", "MFI": "MFI", "ADX": "ADX"}.get(cls, cls)
    return f"{base} {n}" if n else base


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


def _wrap_indicators(strat, slots: dict) -> None:
    """Stratejinin gösterge nesnelerini sarmala: her update() çağrısının döndürdüğü değeri kaydet."""
    for attr, obj in list(vars(strat).items()):
        up = getattr(obj, "update", None)
        cls = type(obj).__name__
        if not callable(up) or cls not in WRAPPABLE:
            continue
        slot = slots[attr] = {"cls": cls, "n": getattr(obj, "n", None), "raw": [], "piv": [], "bar": [0]}

        def make(up=up, slot=slot):
            def wrapped(*a, **kw):
                v = up(*a, **kw)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    slot["raw"].append((slot["bar"][0], float(v)))
                elif isinstance(v, list) and v and isinstance(v[0], dict) and "price" in v[0]:
                    slot["piv"].extend(v)
                return v
            return wrapped

        obj.update = make()


def _series(raw: list[tuple[int, float]], nbars: int) -> list:
    """Bar başına son değer; sonraki güncellemeye kadar taşınır (4s göstergesi 15d grafikte basamak olur)."""
    ys: list = [None] * nbars
    for i, v in raw:
        if 0 <= i < nbars:
            ys[i] = v
    out: list = []
    cur = None
    for y in ys:
        if y is not None:
            cur = y
        out.append(cur)
    return out


def _same(a: list, b: list) -> bool:
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    return bool(pairs) and all(abs(x - y) <= 1e-9 * max(1.0, abs(x)) for x, y in pairs)


def _flatten(v) -> list:
    """Alan tutan durumlar liste ya da {yön: liste} olabilir; sözlükleri tek düze listeye indir."""
    if isinstance(v, dict):
        if any(k in v for k in ("low", "bottom", "lo", "zone", "versions")):
            return [v]
        out = []
        for x in v.values():
            out += _flatten(x)
        return out
    if isinstance(v, (list, tuple)):
        out = []
        for x in v:
            out += _flatten(x)
        return out
    return []


def _zone_band(z: dict) -> tuple[float, float] | None:
    for a, b in ZONE_PAIRS:
        if isinstance(z.get(a), (int, float)) and isinstance(z.get(b), (int, float)):
            return (min(z[a], z[b]), max(z[a], z[b]))
    zz = z.get("zone")
    if isinstance(zz, (list, tuple)) and len(zz) == 2 and all(isinstance(x, (int, float)) for x in zz):
        return (min(zz), max(zz))
    vs = z.get("versions")
    if isinstance(vs, list) and vs and isinstance(vs[-1], dict):
        return _zone_band(vs[-1])
    return None


def _scan_zones(strat, ms: int, found: dict) -> None:
    """Her bardan sonra stratejinin alan listelerine bak: yeni alanları kaydet, görülmeye devam edeni uzat."""
    for attr in ZONE_ATTRS:
        for z in _flatten(getattr(strat, attr, None)):
            band = _zone_band(z)
            if band is None:
                continue
            key = (attr, z.get("id") or (z.get("dir"), round(band[0], 10), round(band[1], 10)))
            d = found.get(key)
            if d is None:
                start = z.get("formed_ms") or z.get("active_ms") or z.get("anchored_ms") or ms
                found[key] = {"kind": attr, "label": ZONE_LABEL.get(attr, attr), "dir": z.get("dir"),
                              "low": band[0], "high": band[1],
                              "from_ms": min(start, ms),           # kaydın saati bar kapanışı olabilir
                              "to_ms": max(start, ms), "last_ms": ms}
            else:
                d["to_ms"] = d["last_ms"] = ms


def _median(ys: list):
    got = sorted(y for y in ys if y is not None)
    return got[len(got) // 2] if got else None


def _clip(ov: dict, w: tuple[int, int] | None) -> dict:
    """Isınma barları hesaba girer ama çizilmez: her şeyi grafiğin penceresine kırp."""
    if not w:
        return ov
    t0, t1 = w
    for d in ov.get("lines", []) + ov.get("panels", []):
        keep = [(x, y) for x, y in zip(d["x"], d["y"]) if t0 <= x <= t1]
        d["x"] = [x for x, _ in keep]
        d["y"] = [y for _, y in keep]
    ov["lines"] = [d for d in ov.get("lines", []) if any(y is not None for y in d["y"])]
    ov["panels"] = [d for d in ov.get("panels", []) if any(y is not None for y in d["y"])]
    ov["pivots"] = [p for p in ov.get("pivots", []) if p["ms"] and t0 <= p["ms"] <= t1]
    ov["signals"] = [s for s in ov.get("signals", []) if t0 <= s["ms"] <= t1]
    ov["zones"] = [dict(z, from_ms=max(z["from_ms"], t0)) for z in ov.get("zones", [])
                   if z["to_ms"] >= t0 and z["from_ms"] <= t1]
    return ov


def strategy_overlay(sid: str, symbol: str, tf: str, params: dict | None,
                     candles15m: list[dict], window: tuple[int, int] | None = None) -> dict[str, Any]:
    """{lines, panels, pivots, zones, signals, note} — hepsi stratejinin kendi hesabından.

    Girdi botun kullandığı 15 dakikalık mumlardır; stratejinin kendi zaman dilimi ve üst zaman dilimi
    canlıdaki yolun aynısıyla (tf.Agg) kurulur, böylece grafik botun gördüğü barların aynısını gösterir.
    """
    empty: dict[str, Any] = {"lines": [], "panels": [], "pivots": [], "zones": [], "signals": []}
    if not sid:
        return {**empty, "note": None}
    try:
        from nmemobot.strategies.host import PORTED, load_class
        from nmemobot.strategies.tf import IV, Agg, XBar
    except Exception as e:                                        # noqa: BLE001
        return {**empty, "note": f"strateji kodu yüklenemedi: {e}"}
    if sid not in PORTED:
        return {**empty, "note": "bu strateji henüz taşınmadı, çizgisi çizilemiyor"}
    try:
        strat = load_class(PORTED[sid])(symbol, params or {}, tf)
    except Exception as e:                                        # noqa: BLE001
        return {**empty, "note": f"strateji kurulamadı: {e}"}

    raw = candles15m[-MAX_BARS:]
    agg, hagg = Agg(tf), (Agg(strat.htf) if getattr(strat, "htf", None) else None)
    need = 0
    try:
        need = int(strat.need_15m())
    except Exception:                                             # noqa: BLE001
        pass
    if len(raw) <= need:
        return {**empty, "note": f"çizgi için en az {need + 1} adet 15 dakikalık mum gerekir ({len(raw)} mum var)"}

    slots: dict = {}
    zfound: dict = {}
    _wrap_indicators(strat, slots)
    scal = {a: {"label": lb, "raw": []} for a, lb in SCALARS.get(sid, [])}
    vals: dict[str, list] = {}
    sigs: list[dict] = []
    xs: list[int] = []
    cl: list[float] = []
    for c in raw:
        f = (lambda k: None if c.get(k) is None else float(c[k]))
        xb = XBar(int(c["t"]), IV, float(c["o"]), float(c["h"]), float(c["l"]), float(c["c"]),
                  f("v"), f("q"), f("tbb"))     # q/tbb: VWAP ve CVD stratejileri için
        if hagg is not None:                    # üst zaman dilimi: canlıdaki yolun aynısı (runner.feed)
            hb = hagg.add(xb)
            if hb is not None:
                for s in slots.values():
                    s["bar"][0] = max(0, len(xs) - 1)
                try:
                    strat.on_htf(hb)
                except Exception as e:                            # noqa: BLE001
                    return {**empty, "note": f"strateji üst zaman diliminde durdu: {type(e).__name__}"}
        b = agg.add(xb)
        if b is None:
            continue
        i = len(xs)
        for s in slots.values():
            s["bar"][0] = i
        try:
            # pozisyonsuz bağlam: yalnız değerlendirme.  "t" = bar kapanışı (S08 funding/OI zamanı okur),
            # "market" yok: piyasa bağlamı gerektiren stratejiler sinyal üretmez, çizgileri yine çıkar.
            r = strat.on_bar(b, {"t": b.close_ms, "market": None, "pos": None})
        except Exception as e:                                    # noqa: BLE001
            return {**empty, "note": f"strateji {i}. mumda durdu: {type(e).__name__}"}
        xs.append(b.open_ms)
        cl.append(b.c)
        seen = set()
        for cd in (getattr(r, "conditions", None) or []):
            v, n = cd.get("value"), cd.get("name")
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                continue
            vals.setdefault(n, [None] * i).append(float(v))
            seen.add(n)
        for n, ys in vals.items():                                # bu barda değeri olmayan koşullar boşluk alır
            if n not in seen:
                ys.append(None)
        for a, sc in scal.items():
            v = getattr(strat, a, None)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                sc["raw"].append((i, float(v)))
        if getattr(r, "result", "NONE") in ("LONG", "SHORT"):
            sigs.append({"ms": b.open_ms, "price": b.c, "side": r.result})
        _scan_zones(strat, b.open_ms, zfound)

    if not xs:
        return {**empty, "note": "strateji zaman diliminde kapanmış mum oluşmadı"}
    lo = min(cl) * 0.99
    hi = max(cl) * 1.01
    pad = (hi - lo) * 0.6 or hi * 0.05
    lines: list[dict] = []
    panels: list[dict] = []

    def add(name, label, ys, src, where="auto"):
        ys = list(ys) + [None] * (len(xs) - len(ys))
        got = [y for y in ys if y is not None]
        if len(got) / max(1, len(xs)) < MIN_COVER or len({round(y, 10) for y in got}) < 3:
            return                                                # kapsama düşük ya da bayrak gibi sabit
        for d in lines + panels:
            if _same(d["_y"], ys):                                # aynı seri iki kaynaktan geldiyse bir kez çiz
                return
        m = _median(ys)
        price_ok = (m is not None and lo - pad <= m <= hi + pad
                    and max(got) <= hi + 2 * pad and min(got) >= lo - 2 * pad)
        if where == "price" or (where == "auto" and price_ok):
            gx, gy = _break_on_flip(xs, ys, cl)                    # fiyat ölçeğinde: mumların üstüne
            lines.append({"name": name, "label": label, "x": gx, "y": gy, "_y": ys, "src": src})
        elif where == "panel":                                     # salınım / birikimli sayaç: alt panele
            panels.append({"name": name, "label": label, "x": xs, "y": ys, "_y": ys, "src": src})

    for n, ys in vals.items():                                    # 1) stratejinin kendi koşul değerleri
        if n not in LINE_NAMES and any(h in n.lower() for h in EVENT_HINTS):
            continue
        add(n, _label_cond(n), ys, "cond")
    for a, sc in scal.items():                                    # 2) birikimli sayaçlar (CVD)
        add(a, sc["label"], _series(sc["raw"], len(xs)), "scalar", "panel")
    for attr, s in slots.items():                                 # 3) gösterge nesnelerinin değerleri
        if s["raw"]:                                              # salınımlar (RSI/ADX/MFI/ATR) her zaman panelde
            add(attr, _label_attr(attr, s["cls"], s["n"]), _series(s["raw"], len(xs)), "ind",
                "panel" if s["cls"] in OSC_CLS else "auto")

    pivots = []
    seen_p = set()
    for s in slots.values():
        for p in s["piv"]:
            k = (p.get("bar_open_ms"), p.get("kind"))
            if k in seen_p or p.get("price") is None:
                continue
            seen_p.add(k)
            pivots.append({"ms": p.get("bar_open_ms"), "price": p.get("price"), "kind": p.get("kind")})
    pivots.sort(key=lambda p: p["ms"] or 0)

    def rank(d):
        for i, k in enumerate(PANEL_ORDER):
            if k.lower() in d["label"].lower():
                return i
        return len(PANEL_ORDER)

    panels.sort(key=rank)
    rich = [d for d in panels if "atr" not in d["label"].lower()]
    panels = (rich or panels[:1])[:MAX_PANEL]                      # ATR yalnız başka salınım yoksa gösterilir
    for d in lines + panels:
        d.pop("_y", None)
    lines.sort(key=lambda d: d["label"])
    last_ms = xs[-1]
    zones = sorted(zfound.values(), key=lambda z: z["from_ms"])[-12:]     # en yeni alanlar; eskiler grafiği doldurmasın
    for z in zones:
        z["active"] = z.pop("last_ms", None) == last_ms                   # hâlâ duruyorsa sağ kenara kadar uzar
    out = _clip({"lines": lines, "panels": panels, "pivots": pivots, "zones": zones, "signals": sigs}, window)
    out["note"] = (None if (out["lines"] or out["panels"] or out["pivots"] or out["zones"]) else
                   "bu stratejinin bu mumlarda çizilecek göstergesi oluşmadı")
    extra = [d for d in (getattr(strat, "data_needs", None) or []) if d not in ("ohlc", "taker_buy_volume")]
    if extra:                                 # funding / açık pozisyon gibi veriler grafikte yok: söyle
        names = ", ".join(extra).replace("open_interest", "açık pozisyon (OI)")
        say = f"bu strateji {names} verisini de okur; grafikte yalnız fiyattan hesaplananlar var"
        out["note"] = f"{out['note']} · {say}" if out["note"] else say
    out.update(strategy_id=sid, timeframe=tf, params=dict(getattr(strat, "p", {}) or {}))
    return out
