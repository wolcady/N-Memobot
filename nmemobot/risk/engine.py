"""N3 Risk kararı: her giriş niyeti buradan geçer (onay yoksa emir yok).  Strateji Risk'i aşamaz.

Kaynak: wolcady/Memobot risk_agent/manager.py RiskManager.update / evaluate / reserved @ 4513deb (TAŞI).
N-Memobot uyarlaması: özsermaye ve açık pozisyonlar Nautilus hesabından/cache'ten (AccountView) gelir; ikinci bir
pozisyon defteri tutulmaz.  Aday biçim kontrolleri (kapanmış mum, geçerlilik süresi) strateji katmanında (N4).

Durum (data/risk/state.json, yeniden başlatmada korunur):
  * gün başı özsermaye (İstanbul günü), zirve
  * günlük zarar kilidi: o İstanbul günü yeni giriş yok, gün değişince kendiliğinden kalkar
  * düşüş kilidi: zirveden düşüş >= drawdown_lock_pct -> YALNIZ ELLE sıfırlanır ('risk-sifirla')
  * azaltılmış risk modu: düşüş >= 3 -> REDUCED (risk %0,125 / toplam %0,25), < 2 -> NORMAL (histerezis)
Kapanışlar hiçbir kilitten etkilenmez.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from nmemobot.risk.limits import REDUCED
from nmemobot.risk.sizing import bracket_for, cost_model, liquidation_price, round_down

DAY_TZ = ZoneInfo("Europe/Istanbul")

# eski bot varsayılanları (config risk.costs / liquidation ile değiştirilebilir)
DEFAULT_COSTS = {"taker_fee_bps": 5.0, "entry_slippage_bps": 2.0, "stop_slippage_bps": 5.0, "funding_allowance_bps": 1.0,
                 "conservative_defaults": {"taker_fee_bps": 5.0, "entry_slippage_bps": 5.0, "stop_slippage_bps": 10.0,
                                           "funding_allowance_bps": 3.0}}
MIN_LIQ_BUFFER_PCT = 0.5


@dataclass
class OpenPos:
    symbol: str
    side: int                  # 1 LONG, -1 SHORT
    qty: float
    entry: float
    stop: float | None         # açık reduce-only stop tetik fiyatı; yoksa None (risk tam nominal sayılır)


@dataclass
class AccountView:
    equity: float | None       # cüzdan + gerçekleşmemiş PnL (mark); bilinmiyorsa None -> ACCOUNT_STATE_UNKNOWN
    positions: list[OpenPos] = field(default_factory=list)
    pending_notional: float = 0.0
    pending_risk: float = 0.0
    pending_slots: int = 0


@dataclass
class Filters:
    step: float
    min_qty: float
    min_notional: float | None
    max_qty: float = float("inf")


@dataclass
class Decision:
    decision: str              # APPROVE | APPROVE_REDUCED | REJECT | HALT_NEW_ENTRIES
    reasons: list[str]
    quantity: float = 0.0
    detail: dict = field(default_factory=dict)

    @property
    def approved(self) -> bool:
        return self.decision in ("APPROVE", "APPROVE_REDUCED")


def istanbul_day(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000, tz=DAY_TZ).strftime("%Y-%m-%d")


class RiskState:
    def __init__(self, path: Path):
        self.path = path
        self.day_key: str | None = None
        self.day_start: float | None = None
        self.peak: float | None = None
        self.dd_lock: dict | None = None
        self.daily_lock_day: str | None = None
        self.mode = "NORMAL"
        if path.exists():
            d = json.loads(path.read_text(encoding="utf-8"))
            for k in ("day_key", "day_start", "peak", "dd_lock", "daily_lock_day", "mode"):
                setattr(self, k, d.get(k, getattr(self, k)))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: getattr(self, k) for k in ("day_key", "day_start", "peak", "dd_lock",
                                                                  "daily_lock_day", "mode")}, ensure_ascii=False,
                                  indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def update(self, equity: float | None, now_ms: int, lim: dict) -> list[str]:
        """Döner: değişiklik kodları (kayıt için)."""
        ch = []
        day = istanbul_day(now_ms)
        if day != self.day_key:
            self.day_key, self.day_start = day, equity
            ch.append("ISTANBUL_DAY_START")
            if self.daily_lock_day is not None and self.daily_lock_day != day:
                self.daily_lock_day = None
                ch.append("DAILY_LOCK_RESET")
        if equity is None:
            return ch
        if self.day_start is None:
            self.day_start = equity
            ch.append("DAY_START_EQUITY_KNOWN")
        if self.peak is None or equity > self.peak:
            self.peak = equity
        dd = (self.peak - equity) / self.peak * 100 if self.peak else 0.0
        daily = (self.day_start - equity) / self.day_start * 100 if self.day_start else 0.0
        if dd >= lim["drawdown_lock_pct"] and self.dd_lock is None:
            self.dd_lock = {"since_ms": now_ms, "drawdown_pct": round(dd, 4), "equity": equity, "peak": self.peak,
                            "unlock": "yalnız elle: risk-sifirla"}
            ch.append("DRAWDOWN_LOCK")
        if daily >= lim["daily_loss_limit_pct"] and self.daily_lock_day != day:
            self.daily_lock_day = day
            ch.append("DAILY_LOSS_LIMIT")
        if self.mode == "NORMAL" and dd >= REDUCED["enter_drawdown_pct"]:
            self.mode = "REDUCED"
            ch.append("REDUCED_RISK_ON")
        elif self.mode == "REDUCED" and dd < REDUCED["exit_drawdown_pct"]:
            self.mode = "NORMAL"
            ch.append("REDUCED_RISK_OFF")
        if ch:
            self.save()
        return ch

    def manual_reset(self, equity: float | None) -> None:
        """Düşüş kilidini kaldırır, zirveyi güncel özsermayeye çeker (eski bot manual_reset)."""
        self.dd_lock = None
        if equity is not None:
            self.peak = equity
        self.mode = "NORMAL"
        self.save()


def reserved(acct: AccountView, cost_ratio: float, leverage: int) -> dict:
    risk = notional = 0.0
    for p in acct.positions:
        n = p.qty * p.entry
        notional += n
        if p.stop is None:
            risk += n                                   # stopsuz pozisyon: tamamı risk (temkinli)
        else:
            risk += p.qty * p.entry * (abs(p.entry - p.stop) / p.entry + cost_ratio)
    risk += acct.pending_risk
    notional += acct.pending_notional
    return {"risk": risk, "notional": notional, "margin": notional / leverage,
            "slots": len(acct.positions) + acct.pending_slots}


def evaluate(*, symbol: str, side: str, entry: float, stop: float, acct: AccountView, lim: dict, state: RiskState,
             filters: Filters | None, brackets: list | None, costs: dict | None = None, now_ms: int,
             existing_symbols: set[str] | None = None, news_ok: bool = True,
             guard_block: tuple | None = None) -> Decision:
    reasons: list[str] = []
    if state.dd_lock is not None:
        reasons.append("DRAWDOWN_LOCK")
    if state.daily_lock_day is not None and state.daily_lock_day == istanbul_day(now_ms):
        reasons.append("DAILY_LOSS_LIMIT")
    if reasons:
        return Decision("HALT_NEW_ENTRIES", reasons, detail={"locks": {"dd": state.dd_lock, "daily": state.daily_lock_day}})
    eq = acct.equity
    if eq is None or eq <= 0 or state.day_start is None:
        reasons.append("ACCOUNT_STATE_UNKNOWN")
    sgn = 1 if side == "LONG" else -1 if side == "SHORT" else 0
    if not sgn or not (entry > 0 and stop > 0) or (sgn == 1 and stop >= entry) or (sgn == -1 and stop <= entry):
        reasons.append("STOP_INVALID")
    if not news_ok:
        reasons.append("NEWS_WAIT")
    if symbol in (existing_symbols or set()):
        reasons.append("DUPLICATE_OR_EXISTING_POSITION")
    c, csrc = cost_model(costs or DEFAULT_COSTS)
    if c is None:
        reasons.append("COST_MODEL_UNAVAILABLE")
    lev = int(lim["leverage"])
    res = reserved(acct, c["cost_ratio"] if c else 0.0, lev)
    if res["slots"] >= lim["max_positions"]:
        reasons.append("POSITION_LIMIT")
    if guard_block is not None:                             # giriş korumaları (guards.py): yalnız YENİ girişi engeller
        reasons.append("ENTRY_GUARD_" + guard_block[0])
    if reasons:
        return Decision("REJECT", sorted(set(reasons)), detail={"equity": eq, "reserved_before": res})
    rpt, trr = lim["risk_per_trade_pct"], lim["total_reserved_risk_pct"]
    if state.mode == "REDUCED":
        rpt, trr = min(rpt, REDUCED["risk_per_trade_pct"]), min(trr, REDUCED["total_reserved_risk_pct"])
    sd = abs(entry - stop) / entry
    cr = c["cost_ratio"]
    budget = eq * rpt / 100
    caps = {"risk_per_trade": budget / (sd + cr),
            "total_reserved_risk": max(eq * trr / 100 - res["risk"], 0) / (sd + cr),
            "gross_notional": max(eq * lim["max_gross_notional_x_equity"] - res["notional"], 0),
            "leverage_margin": max(eq - res["margin"], 0) * lev}
    if lim.get("max_margin_per_trade_usdt"):
        caps["margin_per_trade"] = float(lim["max_margin_per_trade_usdt"]) * lev
    binding = min(caps, key=caps.get)
    notional = caps[binding]
    base = {"equity": eq, "reserved_before": res, "limits": lim, "mode": state.mode, "stop_distance": sd,
            "cost_ratio": cr, "cost_source": csrc, "risk_budget": budget, "caps_notional": caps, "binding": binding}
    code = {"total_reserved_risk": "TOTAL_RISK_LIMIT", "gross_notional": "GROSS_NOTIONAL_LIMIT",
            "leverage_margin": "LEVERAGE_LIMIT", "risk_per_trade": "TOTAL_RISK_LIMIT",
            "margin_per_trade": "MARGIN_PER_TRADE_LIMIT"}
    if notional <= 0:
        return Decision("REJECT", [code[binding]], detail=base)
    if filters is None:
        return Decision("REJECT", ["EXCHANGE_FILTER_REJECT"], detail={**base, "why": "borsa filtreleri bilinmiyor"})
    qty = round_down(min(notional / entry, filters.max_qty), filters.step)
    if qty is None or qty < filters.min_qty or (filters.min_notional is not None and qty * entry < filters.min_notional):
        codes = ["EXCHANGE_FILTER_REJECT"]
        if binding != "risk_per_trade":
            codes.append("RISK_BUDGET_BELOW_MIN_QTY")
        return Decision("REJECT", codes, detail={**base, "qty_after_rounding": qty,
                                                  "why": "en küçük miktar/tutar limitleri aşar; büyütülmez"})
    notional = qty * entry
    margin = notional / lev
    planned_risk = qty * entry * (sd + cr)
    if not brackets:
        return Decision("REJECT", ["LIQUIDATION_BUFFER_UNKNOWN"], detail={**base, "why": "bakım marjı kademesi yok"})
    b = bracket_for(brackets, notional)
    if b is None:
        return Decision("REJECT", ["LIQUIDATION_BUFFER_UNKNOWN"], detail={**base, "why": "tutar kademelerin üstünde"})
    lp = liquidation_price(sgn, qty, entry, margin, float(b["mmr"]), float(b.get("maint_amount", 0)))
    buf = None if lp is None else ((stop - lp) / entry * 100 if sgn == 1 else (lp - stop) / entry * 100)
    liq = {"price": lp, "buffer_pct": buf, "mmr": float(b["mmr"])}
    if lp is None or buf < MIN_LIQ_BUFFER_PCT:
        return Decision("REJECT", ["LIQUIDATION_BUFFER_INSUFFICIENT"], detail={**base, "liquidation": liq})
    codes = []
    if state.mode == "REDUCED":
        codes.append("DRAWDOWN_REDUCED_RISK")
    if binding != "risk_per_trade":
        codes.append(code[binding])
    return Decision("APPROVE_REDUCED" if codes else "APPROVE", codes, qty, {
        **base, "notional": notional, "margin": margin, "planned_risk_usdt": planned_risk,
        "planned_risk_pct_equity": planned_risk / eq * 100, "liquidation": liq,
        "note": "planlanan risk azami kayıp değildir: stop kayması ve boşluk aşabilir"})
