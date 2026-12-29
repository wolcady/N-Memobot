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
        # Düşüş kilidi CANLIDA her zaman açıktır ve yalnız elle sıfırlanır. Yalnız backtest koşucusu bunu False yapar
        # (28.12.2026 kullanıcı kararı): kilit olmadan stratejinin tüm pencere boyunca performansı ölçülsün diye.
        # Diske YAZILMAZ ve diskten OKUNMAZ; UI'dan değiştirilemez — yani canlı yol bu bayraktan etkilenemez.
        self.dd_lock_enabled = True
        self.dd_lock_shadow = {"count": 0, "first_ms": None, "worst_dd_pct": 0.0}
        self._dd_over = False
        self.load_error: str | None = None
        if path.exists():
            # 29.12.2026: try/except YOKTU. Bozuk state.json RiskState'i kurulamaz yapıyor, bu da botu açılışta
            # düşürüyordu: bekçi yeniden başlatır, aynı dosyayı okur — kurtulamayacağı döngü. Durum dosyası
            # kaybolursa risk SIFIRDAN sayılır (zirve/kilit bilinmez) ve bu açıkça kaydedilir; sessizce
            # "kilit yok" sayılmaz, çünkü kullanıcı kilidin durduğunu sanabilir.
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(d, dict):
                    raise ValueError("risk durumu bir nesne değil")
                for k in ("day_key", "day_start", "peak", "dd_lock", "daily_lock_day", "mode"):
                    setattr(self, k, d.get(k, getattr(self, k)))
                if self.mode not in ("NORMAL", "REDUCED"):
                    self.mode = "NORMAL"
                for k in ("day_start", "peak"):
                    v = getattr(self, k)
                    if v is not None and not (isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0):
                        setattr(self, k, None)
                        self.load_error = f"{k} geçersiz, bilinmiyor sayıldı"
            except (OSError, ValueError) as e:
                self.load_error = f"{type(e).__name__}: {e}"[:200]
                print(f"[RİSK] durum dosyası okunamadı ({self.load_error}); zirve ve kilitler BİLİNMİYOR "
                      f"sayıldı — düşüş kilidi yeniden kurulana kadar koruma yoktur", flush=True)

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
        # 29.12.2026: zirve güncellemesi `ch` listesine kod eklemediği için, başka bir değişiklik yoksa diske
        # YAZILMIYORDU. Bot yeniden başlayınca eski (düşük) zirve okunuyor, güncel özsermaye yeni zirve sayılıyor
        # ve düşüş hiç birikmiyordu — ölçüldü: 1000 → 1200 → yeniden başlat → 1080'de %10'luk düşüş kilidi HİÇ
        # devreye girmedi. Bot o gece 15 kez yeniden başlamıştı, yani koruma her seferinde sıfırlanıyordu.
        zirve_degisti = False
        if self.peak is None or equity > self.peak:
            self.peak = equity
            zirve_degisti = True
        dd = (self.peak - equity) / self.peak * 100 if self.peak else 0.0
        daily = (self.day_start - equity) / self.day_start * 100 if self.day_start else 0.0
        if dd >= lim["drawdown_lock_pct"] and self.dd_lock is None and self.dd_lock_enabled:
            self.dd_lock = {"since_ms": now_ms, "drawdown_pct": round(dd, 4), "equity": equity, "peak": self.peak,
                            "unlock": "yalnız elle: risk-sifirla"}
            ch.append("DRAWDOWN_LOCK")
        elif not self.dd_lock_enabled:                      # backtest: kilit uygulanmaz, yalnız sayılır
            if dd >= lim["drawdown_lock_pct"]:
                sh = self.dd_lock_shadow
                sh["worst_dd_pct"] = max(sh["worst_dd_pct"], round(dd, 4))
                if not self._dd_over:
                    self._dd_over = True
                    sh["count"] += 1
                    sh["first_ms"] = sh["first_ms"] or now_ms
                    ch.append("DRAWDOWN_LOCK_SHADOW")
            else:
                self._dd_over = False
        if daily >= lim["daily_loss_limit_pct"] and self.daily_lock_day != day:
            self.daily_lock_day = day
            ch.append("DAILY_LOSS_LIMIT")
        if self.mode == "NORMAL" and dd >= REDUCED["enter_drawdown_pct"]:
            self.mode = "REDUCED"
            ch.append("REDUCED_RISK_ON")
        elif self.mode == "REDUCED" and dd < REDUCED["exit_drawdown_pct"]:
            self.mode = "NORMAL"
            ch.append("REDUCED_RISK_OFF")
        if ch or zirve_degisti:
            self.save()                                  # zirve kalıcı olmalı: düşüş kilidi buna dayanıyor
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
    # Slot SEMBOL başına sayılır, kayıt başına değil. Binance one-way (BOTH) modunda bir sembolde tek net pozisyon
    # vardır; mutabakat aynı sembol için iki kayıt üretirse (28.12.2026: ZILUSDT'de BOTH + EXTERNAL) kayıt başına
    # sayım iki slot yer ve max_positions dolar -> her yeni giriş POSITION_LIMIT ile reddedilir (133 kez yaşandı).
    semboller = {p.symbol for p in acct.positions}
    return {"risk": risk, "notional": notional, "margin": notional / leverage,
            "slots": len(semboller) + acct.pending_slots,
            "kayit_sayisi": len(acct.positions),
            "coklu_kayit": sorted(sym for sym in semboller
                                  if sum(1 for p in acct.positions if p.symbol == sym) > 1)}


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


GROUP_CAP_CODES = {"risk_per_trade": "TOTAL_RISK_LIMIT", "total_reserved_risk": "TOTAL_RISK_LIMIT",
                   "gross_notional": "GROSS_NOTIONAL_LIMIT", "leverage_margin": "LEVERAGE_LIMIT",
                   "margin_per_trade": "MARGIN_PER_TRADE_LIMIT", "max_group_risk_usdt": "GROUP_RISK_LIMIT"}


def evaluate_group(*, legs: list[dict], acct: AccountView, lim: dict, state: RiskState, filters: dict,
                   brackets: dict, now_ms: int, costs: dict | None = None, existing_symbols: set[str] | None = None,
                   news_block: dict | None = None, guard_blocks: dict | None = None, caps: dict | None = None,
                   active_groups: int = 0) -> Decision:
    """Çok bacaklı (PAIR / BASKET) giriş: tekli girişle AYNI kontroller ve aynı defter (Nautilus hesabı).
    Kaynak: wolcady/Memobot risk_agent/manager.py reserve_group @ 4513deb (TAŞI).
    Grup TEK işlem sayılır (işlem başı risk bütçesi grubun toplamı); bütçe aşılırsa tüm bacaklar AYNI oranda
    küçültülür (hedge oranı korunur), istenen miktarın üstüne çıkılmaz.  caps (multileg ayarı) yalnız sıkılaştırır.
    legs: [{symbol, side LONG|SHORT, qty, ref_price, stop}]; filters/brackets: sembol -> Filters / kademe listesi;
    news_block: sembol -> kod (NEWS_WAIT/NEWS_HALTED/NEWS_DIRECTION_BLOCK); guard_blocks: sembol -> (kod, ...)."""
    caps = caps or {}
    reasons: list[str] = []
    if state.dd_lock is not None:
        reasons.append("DRAWDOWN_LOCK")
    if state.daily_lock_day is not None and state.daily_lock_day == istanbul_day(now_ms):
        reasons.append("DAILY_LOSS_LIMIT")
    if reasons:
        return Decision("HALT_NEW_ENTRIES", reasons, detail={"locks": {"dd": state.dd_lock, "daily": state.daily_lock_day}})
    syms = [lg.get("symbol") for lg in legs]
    eq = acct.equity
    if len(legs) < 2 or len(set(syms)) != len(syms):
        reasons.append("INVALID_CANDIDATE")
    if eq is None or eq <= 0 or state.day_start is None:
        reasons.append("ACCOUNT_STATE_UNKNOWN")
    c, csrc = cost_model(costs or DEFAULT_COSTS)
    if c is None:
        reasons.append("COST_MODEL_UNAVAILABLE")
    lev = int(lim["leverage"])
    res = reserved(acct, c["cost_ratio"] if c else 0.0, lev)
    if res["slots"] + len(legs) > lim["max_positions"]:
        reasons.append("POSITION_LIMIT")
    if caps.get("max_active_groups") is not None and active_groups >= int(caps["max_active_groups"]):
        reasons.append("GROUP_LIMIT")
    rows = []
    for lg in legs:
        sym, d = lg.get("symbol"), lg.get("side")
        if (news_block or {}).get(sym):
            reasons.append(f"{news_block[sym]}:{sym}")
        entry, stop, q = lg.get("ref_price"), lg.get("stop"), lg.get("qty")
        side = 1 if d == "LONG" else -1 if d == "SHORT" else 0
        ok = all(isinstance(v, (int, float)) and v == v for v in (entry, stop, q))
        if not side or not ok or not (entry > 0 and stop > 0 and q > 0) or (side == 1 and stop >= entry) or \
                (side == -1 and stop <= entry):
            reasons.append(f"STOP_INVALID:{sym}")
            continue
        if sym in (existing_symbols or set()):
            reasons.append(f"DUPLICATE_OR_EXISTING_POSITION:{sym}")
        if (guard_blocks or {}).get(sym):
            reasons.append(f"ENTRY_GUARD_{guard_blocks[sym][0]}:{sym}")
        flt = (filters or {}).get(sym)
        if flt is None:
            reasons.append(f"EXCHANGE_FILTER_REJECT:{sym}")
            continue
        rows.append({"sym": sym, "side": side, "entry": float(entry), "stop": float(stop), "q": float(q),
                     "sd": abs(float(entry) - float(stop)) / float(entry), "flt": flt})
    base = {"equity": eq, "reserved_before": res, "limits": lim, "legs": syms, "group_caps": caps, "mode": state.mode,
            "cost_source": csrc}
    if reasons:
        return Decision("REJECT", sorted(set(reasons)), detail=base)
    cr = c["cost_ratio"]
    rpt, trr = lim["risk_per_trade_pct"], lim["total_reserved_risk_pct"]
    if state.mode == "REDUCED":
        rpt, trr = min(rpt, REDUCED["risk_per_trade_pct"]), min(trr, REDUCED["total_reserved_risk_pct"])
    risk = sum(r["q"] * r["entry"] * (r["sd"] + cr) for r in rows)
    notional = sum(r["q"] * r["entry"] for r in rows)
    room = {"risk_per_trade": eq * rpt / 100 / risk,
            "total_reserved_risk": max(eq * trr / 100 - res["risk"], 0) / risk,
            "gross_notional": max(eq * lim["max_gross_notional_x_equity"] - res["notional"], 0) / notional,
            "leverage_margin": max(eq - res["margin"], 0) * lev / notional}
    if lim.get("max_margin_per_trade_usdt"):
        room["margin_per_trade"] = float(lim["max_margin_per_trade_usdt"]) * lev / notional
    if caps.get("max_group_risk_usdt"):
        room["max_group_risk_usdt"] = float(caps["max_group_risk_usdt"]) / risk
    binding = min(room, key=room.get)
    k = min(1.0, room[binding])
    code = GROUP_CAP_CODES[binding]
    if k <= 0:
        return Decision("REJECT", [code], detail={**base, "scale": room})
    legs_out, bad = {}, []
    for r in rows:
        f = r["flt"]
        qn = round_down(min(r["q"] * k, f.max_qty), f.step)
        if qn is None or qn < f.min_qty or (f.min_notional is not None and qn * r["entry"] < f.min_notional):
            bad.append(f"RISK_BUDGET_BELOW_MIN_QTY:{r['sym']}")
            continue
        ntl = qn * r["entry"]
        brk = (brackets or {}).get(r["sym"])
        b = bracket_for(brk, ntl) if brk else None
        if b is None:
            bad.append(f"LIQUIDATION_BUFFER_UNKNOWN:{r['sym']}")
            continue
        lp = liquidation_price(r["side"], qn, r["entry"], ntl / lev, float(b["mmr"]), float(b.get("maint_amount", 0)))
        buf = None if lp is None else ((r["stop"] - lp) if r["side"] == 1 else (lp - r["stop"])) / r["entry"] * 100
        if buf is None or buf < MIN_LIQ_BUFFER_PCT:
            bad.append(f"LIQUIDATION_BUFFER_INSUFFICIENT:{r['sym']}")
            continue
        legs_out[r["sym"]] = {"qty": qn, "notional": ntl, "margin": ntl / lev,
                              "reserved_risk": qn * r["entry"] * (r["sd"] + cr), "stop": r["stop"], "side": r["side"],
                              "liquidation_buffer_pct": buf}
    if bad:
        return Decision("REJECT", sorted(set(bad)), detail={**base, "scale": k})
    codes = ([] if k >= 1.0 else [code]) + (["DRAWDOWN_REDUCED_RISK"] if state.mode == "REDUCED" else [])
    return Decision("APPROVE_REDUCED" if codes else "APPROVE", codes, 0.0, {
        **base, "scale": k, "binding": binding, "leg_quantities": {s: v["qty"] for s, v in legs_out.items()},
        "legs_detail": legs_out, "planned_risk_usdt": sum(v["reserved_risk"] for v in legs_out.values()),
        "notional": sum(v["notional"] for v in legs_out.values()),
        "note": "grup tek işlem sayılır; bacaklar aynı oranda küçültülür (hedge oranı korunur)"})
