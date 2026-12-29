"""Strateji Koordinatörü: aynı sembolde aynı mumda gelen sinyaller arasında deterministik seçim.

Kaynak: wolcady/Memobot coordinator/agent.py (decide_pure, TEXT) + coordinator/policy.py (FIELDS, validate) @ 4513deb
(TAŞI, mantık aynı).  Emir vermez, Risk'i aşamaz; seçilen niyet ExecutionCore'a gider.  Puanlar (scoring) N5
backtest/paper sonuçlarıyla gelir; o zamana kadar her strateji UNRATED (politika: tek sinyal ALLOW, karşıt
puansız sinyallerde kazanan seçilmez).
"""
from __future__ import annotations

import json
from pathlib import Path

ORDER = ["S01_ALPHATREND", "S02_EMA_TREND", "S03_FVG", "S04_DONCHIAN", "S05_RANGE_MEANREV", "S06_VWAP_RECLAIM",
         "S07_SQUEEZE", "S08_FUNDING_OI", "S09_PREV_DAY_FAIL", "S10_CVD_DIVERGENCE", "S11_CROSS_CRYPTO_LEAD_LAG",
         "S12_FIBONACCI_TREND_PULLBACK", "S13_ORDER_BLOCK_BOS_RETEST", "S14_SUPPLY_DEMAND_RETEST",
         "S15_PIVOT_SR_BREAKOUT_RETEST", "S16_SMC_SWEEP_MSS_RETEST", "S17_COINTEGRATION_PAIRS",
         "S18_INTRADAY_MOMENTUM", "S19_CROSS_SECTIONAL_MOMENTUM", "S20_SUPERTREND", "S21_ELLIOTT_WAVE"]
# eski config.yaml coordinator.policy varsayılanları
DEFAULT_POLICY = {"position_policy": "HOLD_EXISTING", "min_score_margin": 10.0, "replace_score_margin": 15.0,
                  "replace_confirm_bars": 2, "replace_cooldown_minutes": 240, "replace_allowed_in_live": False,
                  "allow_same_direction_add": False, "max_adds_per_position": 0, "unrated_single_signal": "ALLOW",
                  "min_score_to_open": None, "signal_max_age_ms": 120000}
UNRATED = {"status": "UNRATED", "score": None}

TEXT = {
    "SIGNAL_STALE": "İşlem açılmadı: sinyal verisi güncel değil.",
    "CANDLE_NOT_CLOSED": "İşlem açılmadı: sinyal kapanmamış mumdan geliyor.",
    "SCORE_MARGIN_BELOW_THRESHOLD": "İşlem açılmadı: iki stratejinin puan farkı karar eşiğinin altında.",
    "UNRATED_IN_CONFLICT": "İşlem açılmadı: karşıt sinyallerden en az biri puansız (UNRATED); kazanan seçilmedi.",
    "OPPOSING_SIGNAL_HELD_EXISTING": "Karşıt sinyal kaydedildi; açık pozisyon mevcut politika gereği korunuyor.",
    "REPLACE_PENDING_CLOSE": "Pozisyon değişimi bekliyor: mevcut sanal pozisyonun kapanışı henüz doğrulanmadı.",
    "SAME_DIRECTION_NO_ADD": "Aynı yönde sinyal: pozisyona ekleme kapalı (yürütme modeli desteklemiyor).",
    "CHANGE_PENDING": "Bekleyen bir pozisyon değişimi var; yeni karar verilmedi.",
    "POSITION_TRANSITION": "Pozisyon açılış/kapanış sürecinde; yeni karar verilmedi.",
    "CONFIG_INVALID": "Otomatik karar verilmedi: koordinatör yapılandırması geçersiz.",
    "UNRATED_BLOCKED": "İşlem açılmadı: strateji puansız (UNRATED) ve politika puansız tek sinyale izin vermiyor.",
    "SCORE_BELOW_MIN": "İşlem açılmadı: strateji puanı asgari açılış puanının altında.",
    "OWNER_REVERSE_RULE": "Pozisyon sahibi stratejinin kendi ters çevirme kuralı: önce kendi pozisyonu kapanır.",
    "DATA_QUALITY": "İşlem açılmadı: veri kalitesi yetersiz.",
    "NEWS_BLOCKED": "İşlem açılmadı: haber politikası bu yöne izin vermiyor.",
    "NO_ELIGIBLE": "İşlem açılmadı: uygun sinyal yok.",
    "UNKNOWN_STRATEGY": "İşlem açılmadı: strateji koordinatör sırasında kayıtlı değil (yapılandırma eksik).",
}


POSITION_POLICIES = ("HOLD_EXISTING", "SCORE_BASED_REPLACE")
# ALLOW_OPPOSING_ALLOCATIONS is intentionally absent: the paper execution model holds one position
# per symbol, so opposing allocations cannot be accounted for reliably (spec: do not offer it).
FIELDS = {
    "position_policy": "Açık pozisyonda karşıt sinyal politikası",
    "min_score_margin": "Pozisyon yokken karşıt sinyallerde asgari puan farkı",
    "replace_score_margin": "SCORE_BASED_REPLACE: challenger puan üstünlüğü",
    "replace_confirm_bars": "SCORE_BASED_REPLACE: ardışık kapanmış mum onayı (challenger'ın mum aralığında)",
    "replace_cooldown_minutes": "SCORE_BASED_REPLACE: bekleme süresi (dakika)",
    "replace_allowed_in_live": "SCORE_BASED_REPLACE LIVE modda da uygulansın",
    "allow_same_direction_add": "Aynı yöne pozisyon ekleme",
    "max_adds_per_position": "Pozisyon başına en fazla ekleme",
    "unrated_single_signal": "Çakışmasız tek sinyal UNRATED stratejiden geldiğinde",
    "min_score_to_open": "Yeni pozisyon için asgari puan (boş = kullanılmaz)",
    "signal_max_age_ms": "Sinyalin mum kapanışından sonra en fazla yaşı (ms)",
}


def validate(p: dict) -> list[str]:
    e = []
    if p.get("position_policy") not in POSITION_POLICIES:
        e.append(f"position_policy {list(POSITION_POLICIES)} içinden olmalı")
    for k, lo, hi in (("min_score_margin", 0, 100), ("replace_score_margin", 0, 100)):
        v = p.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            e.append(f"{k}: {lo}–{hi} aralığında sayı olmalı")
    for k, lo, hi in (("replace_confirm_bars", 1, 20), ("replace_cooldown_minutes", 0, 10080),
                      ("max_adds_per_position", 0, 5), ("signal_max_age_ms", 1000, 900_000)):
        v = p.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            e.append(f"{k}: {lo}–{hi} aralığında tam sayı olmalı")
    for k in ("replace_allowed_in_live", "allow_same_direction_add"):
        if not isinstance(p.get(k), bool):
            e.append(f"{k}: true/false olmalı")
    if p.get("allow_same_direction_add") is True:
        e.append("allow_same_direction_add: yürütme modeli sembol başına tek pozisyon tutar; pozisyona ekleme "
                 "desteklenmiyor, açılamaz")
    if p.get("unrated_single_signal") not in ("ALLOW", "BLOCK"):
        e.append("unrated_single_signal ALLOW veya BLOCK olmalı")
    v = p.get("min_score_to_open")
    if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100):
        e.append("min_score_to_open boş veya 0–100 olmalı")
    extra = set(p) - set(FIELDS)
    if extra:
        e.append(f"bilinmeyen alan: {sorted(extra)}")
    return e



def load_policy(path: Path) -> tuple[dict, list[str]]:
    """data/settings/coordinator_policy.json (UI yazar) ya da varsayılan.  Geçersiz politika: otomatik karar yok."""
    p = dict(DEFAULT_POLICY)
    if path.exists():
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError("politika dosyası bir nesne değil")
            blok = d.get("policy", d)
            if not isinstance(blok, dict):
                raise ValueError("'policy' alanı bir nesne değil")
            p.update(blok)
        # 29.12.2026: except yalnız (OSError, ValueError) yakalıyordu; dosya bir LİSTE ise d.get()
        # AttributeError atıyor ve kaçıyordu. Geçersiz politika = otomatik karar yok (fail-closed), çökme değil.
        except (OSError, ValueError, AttributeError, TypeError) as e:
            return p, [f"politika okunamadı: {type(e).__name__}: {e}"]
    return p, validate(p)


def decide_pure(inp: dict, policy: dict) -> dict:
    """Deterministic: the same inputs always give the same decision.  `inp` holds everything the
    decision depends on (normalised signals with eligibility and score, position, pending change,
    challenge state, time, mode)."""
    sym, t, pos = inp["symbol"], inp["t"], inp["position"]
    order = {sid: i for i, sid in enumerate(ORDER)}
    # 29.12.2026: ORDER'da olmayan bir strateji kodu KeyError ile koordinatörü KARAR ANINDA çökertiyordu —
    # yani yeni bir strateji eklenip bu listeye yazılmazsa bot sinyal geldiği anda düşüyordu. Artık o sinyal
    # REDDEDİLİR (sessizce atlanmaz, sebebi yazılır) ve kalan sinyallerle karar sürer. Sıra sonuna konur ki
    # kanonik sıralama bozulmasın.
    bilinmeyen = [s for s in inp["signals"] if s["strategy_id"] not in order]
    taninan = [s for s in inp["signals"] if s["strategy_id"] in order]
    # canonical order: the result never depends on the order in which signals arrived
    sigs = sorted(taninan, key=lambda s: (order[s["strategy_id"]], s["direction"]))
    elig = [s for s in sigs if not s["reason_codes"]]

    def rank(s):                     # rated first by score desc, then the fixed strategy order (no randomness)
        sc = s["score"]
        return (0 if sc["status"] == "RATED" else 1, -(sc["score"] or 0.0), order[s["strategy_id"]])

    base = {"decision_status": "NO_TRADE", "intent": "HOLD", "target_direction": (pos or {}).get("direction") or "FLAT",
            "strategy_id": None, "selected": None, "reason_codes": [], "rejected": [], "conflicting_strategy_ids": [],
            "proposed_position_change": {"kind": "NONE"}, "action": None, "challenge": inp.get("challenge")}

    def rej(s, why):
        base["rejected"].append({"strategy_id": s["strategy_id"], "direction": s["direction"], "reason": why,
                                 "score": s["score"].get("score"), "score_status": s["score"]["status"]})

    for s in bilinmeyen:                 # ORDER'da yok: karara giremez ama kaybolmaz da
        base["rejected"].append({"strategy_id": s["strategy_id"], "direction": s.get("direction"),
                                 "reason": "UNKNOWN_STRATEGY", "score": (s.get("score") or {}).get("score"),
                                 "score_status": (s.get("score") or {}).get("status")})
    if bilinmeyen and not taninan:       # hepsi bilinmiyorsa karar verilecek bir şey yok
        base.update(decision_status="REJECTED", reason_codes=["UNKNOWN_STRATEGY"])
        return base
    if inp.get("config_problems"):
        base.update(reason_codes=["CONFIG_INVALID"])
        return base
    for s in sigs:
        if s["reason_codes"]:
            rej(s, ",".join(s["reason_codes"]))
    if inp.get("pending"):
        base.update(reason_codes=["CHANGE_PENDING"])
        for s in elig:
            rej(s, "CHANGE_PENDING")
        return base
    if pos is not None and pos["state"] != "OPEN":
        base.update(reason_codes=["POSITION_TRANSITION"])
        for s in elig:
            rej(s, "POSITION_TRANSITION")
        return base
    if not elig:
        codes = sorted({c for s in sigs for c in s["reason_codes"]})
        stale = codes and all(c in ("SIGNAL_STALE", "CANDLE_NOT_CLOSED") for c in codes)
        base.update(decision_status="STALE" if stale else "REJECTED", reason_codes=codes or ["NO_ELIGIBLE"])
        return base

    def select(s, intent, extra=(), change=None):
        base.update(decision_status="SELECTED", intent=intent, target_direction=s["direction"],
                    strategy_id=s["strategy_id"], selected=s, reason_codes=list(extra),
                    proposed_position_change=change or {"kind": intent, "strategy_id": s["strategy_id"],
                                                        "direction": s["direction"]})
        for o in elig:
            if o is not s and o["direction"] == s["direction"]:
                rej(o, "LOWER_PRIORITY_SAME_DIRECTION")
            elif o is not s:
                rej(o, "OPPOSITE_DIRECTION_NOT_SELECTED")

    # ---------------------------------------------------------- open position
    if pos is not None:
        owner, pdir = pos["strategy_id"], pos["direction"]
        own_rev = [s for s in elig if s["strategy_id"] == owner and s["direction"] != pdir and s["reverse"]]
        if own_rev:
            s = own_rev[0]
            select(s, "REVERSE", ["OWNER_REVERSE_RULE"],
                   {"kind": "REVERSE", "close_strategy_id": owner, "close_position_id": pos["position_id"],
                    "then_open": s["direction"], "note": "kapanış doğrulanınca yeni yön için Risk yeniden onaylar"})
            return base
        for s in elig:
            if s["strategy_id"] == owner and s["direction"] != pdir:
                rej(s, "OWNER_OPPOSITE_SIGNAL_NO_REVERSE_RULE")    # its own exit rule handles the position
        opp = sorted([s for s in elig if s["direction"] != pdir and s["strategy_id"] != owner], key=rank)
        same = [s for s in elig if s["direction"] == pdir]
        if opp:
            ch = opp[0]
            base.update(decision_status="CONFLICT", intent="HOLD", target_direction=pdir,
                        conflicting_strategy_ids=[s["strategy_id"] for s in opp],
                        reason_codes=["OPPOSING_SIGNAL_HELD_EXISTING"])
            for s in opp:
                rej(s, "HOLD_EXISTING" if policy["position_policy"] == "HOLD_EXISTING" else "REPLACE_NOT_CONFIRMED")
            for s in same:
                rej(s, "SAME_DIRECTION_NO_ADD")
            if policy["position_policy"] == "SCORE_BASED_REPLACE":
                why = []
                if not inp.get("replace_mode_allowed"):
                    why.append("REPLACE_DISABLED_IN_LIVE")
                osc, csc = inp.get("owner_score") or {}, ch["score"]
                if osc.get("status") != "RATED" or csc["status"] != "RATED":
                    why.append("REPLACE_UNRATED")
                elif csc["score"] - osc["score"] < policy["replace_score_margin"]:
                    why.append("REPLACE_SCORE_MARGIN_NOT_MET")
                chs = inp.get("challenge") or {}
                if chs.get("strategy_id") != ch["strategy_id"] or chs.get("count", 0) < policy["replace_confirm_bars"]:
                    why.append(f"REPLACE_CONFIRMING:{chs.get('count', 0) if chs.get('strategy_id') == ch['strategy_id'] else 0}"
                               f"/{policy['replace_confirm_bars']}")
                cd = policy["replace_cooldown_minutes"] * 60_000
                if t - pos["opened_ms"] < cd or t - (inp.get("last_replace_ms") or -10**15) < cd:
                    why.append("REPLACE_COOLDOWN")
                if not why:
                    base["rejected"] = [r for r in base["rejected"] if r["strategy_id"] != ch["strategy_id"]]
                    base.update(decision_status="SELECTED", intent="CLOSE", target_direction=ch["direction"],
                                strategy_id=ch["strategy_id"], selected=ch,
                                reason_codes=["SCORE_BASED_REPLACE", "REPLACE_PENDING_CLOSE"],
                                proposed_position_change={"kind": "REPLACE", "close_strategy_id": owner,
                                                          "close_position_id": pos["position_id"],
                                                          "then_open": ch["direction"], "then_open_strategy_id":
                                                          ch["strategy_id"], "note": "yalnızca sahibin sanal pozisyonu "
                                                          "kapanır; kapanış doğrulanmadan ters yön açılmaz; yeni giriş "
                                                          "için Risk yeniden onaylar"},
                                action={"kind": "REPLACE", "close_strategy_id": owner,
                                        "close_position_id": pos["position_id"]})
                else:
                    base["reason_codes"] = base["reason_codes"] + why
            return base
        base.update(reason_codes=["SAME_DIRECTION_NO_ADD"] if same else ["NO_ELIGIBLE"])
        for s in same:
            rej(s, "SAME_DIRECTION_NO_ADD" if s["strategy_id"] != owner else "ALREADY_IN_POSITION")
        return base

    # ------------------------------------------------------------- flat
    dirs = sorted({s["direction"] for s in elig})
    if len(dirs) == 2:
        best = {d: sorted([s for s in elig if s["direction"] == d], key=rank)[0] for d in dirs}
        ids = [s["strategy_id"] for s in elig]
        base["conflicting_strategy_ids"] = ids
        if any(s["score"]["status"] != "RATED" for s in elig):
            base.update(decision_status="CONFLICT", reason_codes=["UNRATED_IN_CONFLICT"], target_direction="FLAT")
            for s in elig:
                rej(s, "UNRATED_IN_CONFLICT")
            return base
        a, b = sorted(best.values(), key=rank)
        margin = a["score"]["score"] - b["score"]["score"]
        base["score_margin"] = round(margin, 4)
        if margin < policy["min_score_margin"]:
            base.update(decision_status="CONFLICT", reason_codes=["SCORE_MARGIN_BELOW_THRESHOLD"], target_direction="FLAT")
            for s in elig:
                rej(s, "SCORE_MARGIN_BELOW_THRESHOLD")
            return base
        win, extra = a, ["HIGHER_SCORE_WINS_CONFLICT"]
    else:
        win = sorted(elig, key=rank)[0]
        extra = ["HIGHEST_SCORE"] if win["score"]["status"] == "RATED" else ["UNRATED_PRIORITY_ORDER"]
        if win["score"]["status"] != "RATED" and policy["unrated_single_signal"] == "BLOCK":
            base.update(decision_status="UNRATED", reason_codes=["UNRATED_BLOCKED"], target_direction="FLAT")
            for s in elig:
                rej(s, "UNRATED_BLOCKED")
            return base
    mn = policy.get("min_score_to_open")
    if mn is not None and (win["score"]["status"] != "RATED" or win["score"]["score"] < mn):
        base.update(decision_status="UNRATED" if win["score"]["status"] != "RATED" else "REJECTED",
                    reason_codes=["SCORE_BELOW_MIN"], target_direction="FLAT")
        for s in elig:
            rej(s, "SCORE_BELOW_MIN")
        return base
    select(win, "OPEN", extra)
    return base


