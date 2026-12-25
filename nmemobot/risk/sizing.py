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
