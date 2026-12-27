"""Belirleyici risk aritmetiği: maliyet modeli, miktar yuvarlama, izole marjin tasfiye fiyatı.

Kaynak: wolcady/Memobot risk_agent/sizing.py @ 4513deb (TAŞI; config doğrulaması limits.py'ye taşındı).

Formüller (oran, yüzde değil):
  risk_budget   = equity * risk_rate
  stop_distance = |entry - stop| / entry
  cost_ratio    = 2*taker_fee + entry_slippage + stop_slippage + funding_allowance
  max_notional  = risk_budget / (stop_distance + cost_ratio)
  quantity      = floor(max_notional / entry / step) * step
  planned_risk  = quantity * entry * (stop_distance + cost_ratio)   (ayrılmış)
Kaldıraç riski artırmaz: risk yalnız miktar ve stop mesafesine bağlıdır.

Tasfiye fiyatı (tek yön, izole; Binance SSS değişkenleri WB = izole cüzdan, cum = bakım tutarı, MMR = kademe oranı):
  LP = (WB + cum - side*Q*EP) / (Q*MMR - side*Q)
Kademeler (MMR, bakım tutarı) kaynağı belirtilmiş yapılandırmadan gelmeli; yoksa tampon BİLİNMİYOR ve giriş reddedilir.
"""
from __future__ import annotations

from decimal import ROUND_DOWN, Decimal

COST_KEYS = ("taker_fee_bps", "entry_slippage_bps", "stop_slippage_bps", "funding_allowance_bps")


def cost_model(costs: dict) -> tuple[dict | None, str]:
    """(maliyetler, kaynak).  Eksik değer muhafazakâr varsayılana düşer; o da yoksa maliyet modeli YOK (sıfır sayılmaz)."""
    cons = costs.get("conservative_defaults") or {}
    out, src = {}, "configured"
    for k in COST_KEYS:
        v = costs.get(k)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
            v = cons.get(k)
            src = "conservative_default"
            if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
                return None, f"{k} eksik ve muhafazakâr varsayılan yok"
        out[k] = float(v)
    out["cost_ratio"] = (2 * out["taker_fee_bps"] + out["entry_slippage_bps"] + out["stop_slippage_bps"]
                         + out["funding_allowance_bps"]) / 10000
    return out, src


def round_down(qty: float, step) -> float | None:
    if step is None:
        return None
    s = Decimal(str(step))
    if s <= 0:
        return None
    return float((Decimal(str(qty)) / s).to_integral_value(rounding=ROUND_DOWN) * s)


def bracket_for(brackets: list, notional: float):
    for b in sorted(brackets, key=lambda x: x["notional_cap"]):
        if notional <= float(b["notional_cap"]):
            return b
    return None


def liquidation_price(side: int, qty: float, entry: float, wallet: float, mmr: float, cum: float) -> float | None:
    den = qty * mmr - side * qty
    if den == 0:
        return None
    lp = (wallet + cum - side * qty * entry) / den
    return lp if lp > 0 else 0.0


# ---------------------------------------------------------------------------------- RISK-005 Fractional Kelly
# GÖLGE HESAP: karar yolu (risk motoru, emir, politika) bu fonksiyonları ÇAĞIRMAZ. Yalnız ölçüm ve kullanıcıya
# gösterim içindir; risk yüzdesini değiştirmek kullanıcının arayüzden yapacağı iştir (docs/KURALLAR.md §2).
KELLY_MIN_TRADES = 30                 # altında UNRATED (shadow.MIN_TRADES ile aynı eşik)
KELLY_BOOT = 2000
KELLY_SEED = 11
KELLY_FRACTIONS = (0.25, 0.5)         # çeyrek ve yarım Kelly


def r_multiples(trades: list[dict]) -> tuple[list[float], dict]:
    """Kapanmış işlemlerden R katsayısı = gerçekleşen net / PLANLANAN risk (işlem açılırken ayrılan).

    Planlanan riski (`risk_usdt`) olmayan ya da sıfır olan işlem ATLANIR — eksik veri sıfır sayılmaz (§4).
    Döner: (R listesi, {"used", "skipped", "why"})."""
    rs, skipped = [], 0
    for t in trades:
        net, risk = t.get("realized_usdt"), t.get("risk_usdt")
        try:
            net, risk = float(net), float(risk)
        except (TypeError, ValueError):
            skipped += 1
            continue
        if not (risk > 0) or net != net or risk != risk:          # NaN ve sıfır/negatif risk
            skipped += 1
            continue
        rs.append(net / risk)
    info = {"used": len(rs), "skipped": skipped}
    if skipped:
        info["why"] = f"{skipped} işlemde planlanan risk yok (atlandı, sıfır sayılmadı)"
    return rs, info


def kelly_fraction(r_list: list[float], boot: int = KELLY_BOOT, seed: int = KELLY_SEED) -> dict:
    """RISK-005: işlem başına riske edilecek sermaye oranının Kelly tahmini, R katsayılarından.

    İki hesap (aynı veriden, birbirinin denetimi):
      * iki sonuçlu:  f* = p/L - (1-p)/W      (W = ortalama kazanç R, L = |ortalama kayıp R|, p = kazanma oranı)
      * sürekli:      f* = mü / sigma²        (R'nin ortalaması ve varyansı; küçük oranlarda ikiliyle örtüşür)
    Kelly tahmini küçük örneklemde çok oynaktır, bu yüzden iid yeniden örneklemeyle %5-%95 aralığı ve
    MUHAFAZAKÂR ALT SINIR (%5 yüzdelik) verilir; karar için okunması gereken sayı alt sınır ve çeyrek Kelly'dir.
    f* <= 0 ise bu veriyle pozitif beklenti yoktur (önerilen risk: sıfır)."""
    import numpy as np

    x = np.array([float(v) for v in r_list if isinstance(v, (int, float)) and float(v) == float(v)], float)
    if x.size < KELLY_MIN_TRADES:
        return {"status": "UNRATED", "why": f"kapanmış işlem {x.size} < {KELLY_MIN_TRADES}", "n": int(x.size)}
    wins, losses = x[x > 0], x[x < 0]
    if wins.size == 0 or losses.size == 0:
        kind = "kazanan" if wins.size == 0 else "kaybeden"
        return {"status": "UNRATED", "why": f"hiç {kind} işlem yok: Kelly tanımsız", "n": int(x.size)}

    def _f(a: "np.ndarray") -> tuple[float, float]:
        w, l = a[a > 0], a[a < 0]
        if w.size == 0 or l.size == 0:
            return float("nan"), float("nan")
        p = w.size / a.size
        W, L = float(w.mean()), float(-l.mean())
        binary = p / L - (1 - p) / W if W > 0 and L > 0 else float("nan")
        var = float(a.var(ddof=1))
        cont = float(a.mean()) / var if var > 0 else float("nan")
        return binary, cont

    f_bin, f_con = _f(x)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, x.size, size=(boot, x.size))
    bs = np.array([_f(x[i])[0] for i in idx], float)
    bs = bs[np.isfinite(bs)]
    p = wins.size / x.size
    out = {"status": "OK", "n": int(x.size), "wins": int(wins.size), "losses": int(losses.size),
           "win_rate": round(p, 4), "avg_win_r": round(float(wins.mean()), 4),
           "avg_loss_r": round(float(losses.mean()), 4), "expectancy_r": round(float(x.mean()), 4),
           "payoff": round(float(wins.mean() / -losses.mean()), 4),
           "full_pct": round(max(0.0, f_bin) * 100, 4) if f_bin == f_bin else None,
           "continuous_pct": round(max(0.0, f_con) * 100, 4) if f_con == f_con else None,
           "boot": {"n": int(bs.size), "seed": seed}}
    if bs.size >= boot // 2:
        out["boot"]["lo_pct"] = round(float(np.percentile(bs, 5)) * 100, 4)
        out["boot"]["hi_pct"] = round(float(np.percentile(bs, 95)) * 100, 4)
        out["lower_bound_pct"] = round(max(0.0, float(np.percentile(bs, 5))) * 100, 4)
    else:
        out["boot"]["status"] = "UNRATED"
        out["boot"]["why"] = "yeniden örneklemelerin çoğunda Kelly tanımsız (kazanan ya da kaybeden kalmıyor)"
    for fr in KELLY_FRACTIONS:
        key = {0.25: "quarter_pct", 0.5: "half_pct"}[fr]
        out[key] = round(out["full_pct"] * fr, 4) if out.get("full_pct") is not None else None
    if f_bin == f_bin and f_bin <= 0:
        out["note"] = "Kelly <= 0: bu veriyle pozitif beklenti yok, önerilen risk sıfır"
    return out


def kelly_vs_setting(k: dict, risk_per_trade_pct: float | None) -> dict:
    """Kelly tahminini kullanıcının KAYITLI risk yüzdesiyle karşılaştırır. Hiçbir ayarı değiştirmez; yalnız
    'mevcut ayar nerede duruyor' sorusunu yanıtlar (ayarı yalnız kullanıcı arayüzden değiştirir)."""
    if k.get("status") != "OK" or risk_per_trade_pct is None:
        return {"status": "UNRATED", "why": "Kelly ya da kayıtlı risk yüzdesi yok"}
    cur = float(risk_per_trade_pct)
    q, h, lo = k.get("quarter_pct"), k.get("half_pct"), k.get("lower_bound_pct")
    if q is None:
        return {"status": "UNRATED", "why": "Kelly tanımsız"}
    if q <= 0:
        where = "Kelly sıfır ya da negatif: bu veri daha düşük risk söylüyor"
    elif cur <= q:
        where = "çeyrek Kelly'nin altında (muhafazakâr)"
    elif cur <= (h or q):
        where = "çeyrek ile yarım Kelly arasında"
    else:
        where = "yarım Kelly'nin üstünde (bu veriye göre agresif)"
    return {"status": "OK", "current_pct": round(cur, 4), "where": where,
            "quarter_pct": q, "half_pct": h, "conservative_pct": lo,
            "note": "GÖLGE: risk yüzdesini yalnız kullanıcı arayüzden değiştirir; bot kendi değiştirmez"}
