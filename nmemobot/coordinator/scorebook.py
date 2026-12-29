"""Koordinatör puan defteri: backtest (ya da Demo) kapanmış işlemlerinden (strateji, sembol, ayar sürümü) puanı.

Kaynak mantık: wolcady/Memobot coordinator/agent.py refresh_scores + scoring.compute (TAŞI).  Puan bir kazanma
olasılığı DEĞİLDİR; kapılar sağlanmazsa UNRATED ve nedenleri.  Funding dahil değilse (require_funding) UNRATED.
Defter: data/strategy/scores.json  {"SID|SYM": {...}}.  Yalnız GÜNCEL ayar sürümünün sonucu kullanılır.
"""
from __future__ import annotations

import json
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

from nmemobot.coordinator import scoring as SC


def funding_for(trade: dict, rates: list[tuple[int, float]] | None) -> tuple[float | None, str]:
    """Pozisyon açıkken geçen funding saatlerinin ödemesi (LONG öder, SHORT alır; oran x tutar).  Geçmiş eksikse
    (aralıkta bilinmeyen funding saati) BİLİNMİYOR — sıfır sayılmaz."""
    if rates is None:
        return None, "MISSING"
    a, b = trade.get("opened_ms"), trade.get("at_ms")
    if not a or not b:
        return None, "MISSING"
    eight = 8 * 3_600_000                                    # en uzun funding aralığı (bazı coinlerde 4 sa / 1 sa)
    ts = [t for t, _ in rates]
    if not ts or min(ts) > a or max(ts) < b - eight:          # geçmiş aralığı kapsamıyor: bilinmiyor
        return None, "INCOMPLETE"
    due = [(t, r) for t, r in rates if a < t <= b]
    sign = 1 if trade.get("side") == "LONG" else -1
    return -sign * sum(r for _, r in due) * float(trade.get("notional_usdt") or 0), "COMPLETE"


def build(trades: list[dict], settings: dict, scoring: dict | None = None,
          funding: dict[str, list[tuple[int, float]]] | None = None) -> dict:
    sc = scoring or SC.DEFAULT_SCORING
    probs = SC.validate_scoring(sc)
    if probs:
        return {"_meta": {"problems": probs}}
    strategies = settings.get("strategies") or {}
    groups: dict[str, list] = {}
    for t in trades:
        sid, sym = t.get("src"), t.get("sym")
        if not sid or not sym or sid not in strategies:
            continue
        cv = SC.config_version(strategies[sid])
        if t.get("config_version") and t["config_version"] != cv:
            continue                                      # başka ayar sürümünün sonucu kullanılmaz
        f, fs = funding_for(t, (funding or {}).get(sym))
        net = float(t.get("net") or 0) + (f or 0.0)
        groups.setdefault(f"{sid}|{sym}", []).append({"net_usdt": net, "risk_usdt": t.get("risk_usdt"),
                                                       "notional_usdt": t.get("notional_usdt"), "exit_ms": t.get("at_ms"),
                                                       "funding_status": fs, "status": "CLOSED"})
    book = {}
    for key, tr in groups.items():
        sid, sym = key.split("|")
        xs = [x["exit_ms"] for x in tr if x["exit_ms"]]
        period = (min(xs), max(xs)) if xs else (None, None)
        meta = {"strategy_id": sid, "symbol": sym, "strategy_config_version": SC.config_version(strategies[sid]),
                "timeframe": strategies[sid].get("timeframe"), "source": sc.get("source", "BACKTEST")}
        book[key] = SC.compute(tr, sc, period, meta)
    book["_meta"] = {"scoring_version": SC.scoring_version(sc), "groups": len(groups)}
    return book


def score_for(book: dict | None, sid: str, sym: str, entry: dict) -> dict:
    """Bir (strateji, sembol) için kayıtlı puan. Bilinmiyorsa UNRATED — asla tahmin edilmez.

    29.12.2026: bozuk bir defter kaydı burada AttributeError/KeyError atıyordu ve bu HER KARARDA çağrılıyor
    (strategies/host.py), yani bozuk defter botu sinyal geldiği anda düşürürdü. Artık tanınmayan kayıt UNRATED
    sayılır: puansız strateji karara giremez, bu yüzden fail-closed yön güvenli taraftır.
    """
    if not isinstance(book, dict):
        return {"status": "UNRATED", "score": None}
    r = book.get(f"{sid}|{sym}")
    if not isinstance(r, dict) or r.get("strategy_config_version") != SC.config_version(entry):
        return {"status": "UNRATED", "score": None}
    st, scv = r.get("status"), r.get("score")
    if st not in ("RATED", "UNRATED") or (st == "RATED" and not isinstance(scv, (int, float))):
        return {"status": "UNRATED", "score": None}      # tutarsız kayıt: puanlı sayılmaz
    return {"status": st, "score": scv}


def load(path: Path) -> dict | None:
    """Puan defterini okur. Bozuk ya da nesne olmayan dosya None döner (puanlar bilinmiyor sayılır)."""
    try:
        d = oku_nesne(path, ad="scorebook.json")
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None
