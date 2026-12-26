"""Günlük rapor içeriği (eski reports/daily.py'nin bölüm yapısı TAŞI; kaynaklar N-Memobot).

Veri yalnız okunur, UI'nın okuma katmanından (nmemobot.api.api.Api) alınır: işlem defteri, kapanan işlemler, risk
paneli, sağlık, otomatik backtest/bulut, haber kapısı, Telegram.  Eksik veri sıfır yazılmaz: '—' / VERİ YOK.
Az örnekte (< 30 işlem) istatistiksel yorum yapılmaz.  Gün = İstanbul günü.
"""
from __future__ import annotations

import subprocess
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Istanbul")
MIN_SAMPLE = 30


def day_bounds(d: date) -> tuple[int, int]:
    a = datetime(d.year, d.month, d.day, tzinfo=TZ)
    return int(a.timestamp() * 1000), int((a + timedelta(days=1)).timestamp() * 1000)


def local_day(t_ms: int) -> date:
    return datetime.fromtimestamp(t_ms / 1000, tz=TZ).date()


def fmt_ts(t_ms) -> str:
    return datetime.fromtimestamp(t_ms / 1000, tz=TZ).strftime("%d.%m %H:%M") if t_ms else "—"


def _n(x, d=2) -> str:
    if x is None:
        return "—"
    try:
        return f"{float(x):.{d}f}"
    except (TypeError, ValueError):
        return "—"


def perf(rows: list[dict]) -> dict:
    nets = [r["realized_usdt"] for r in rows if r.get("realized_usdt") is not None]
    if not rows:
        return {"n": 0}
    wins = [x for x in nets if x > 0]
    loss = [x for x in nets if x <= 0]
    rs = [r["realized_usdt"] / r["risk_usdt"] for r in rows
          if r.get("realized_usdt") is not None and r.get("risk_usdt")]
    fees = [r["fees_usdt"] for r in rows if r.get("fees_usdt") is not None]
    return {"n": len(rows), "n_priced": len(nets), "wins": len(wins), "losses": len(loss),
            "hit_pct": round(100 * len(wins) / len(nets), 1) if nets else None,
            "net_usdt": round(sum(nets), 4) if nets else None,
            "fees_usdt": round(sum(fees), 4) if fees else None,
            "pf": round(sum(wins) / -sum(loss), 3) if wins and loss and sum(loss) < 0 else None,
            "avg_r": round(sum(rs) / len(rs), 3) if rs else None,
            "best": max(nets) if nets else None, "worst": min(nets) if nets else None,
            "small_sample": len(nets) < MIN_SAMPLE}


def _software(repo_root) -> dict:
    try:
        c = subprocess.run(["git", "-C", str(repo_root or Path(__file__).resolve().parents[2]), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=5)
        return {"commit": c.stdout.strip() or None}
    except Exception:  # noqa: BLE001
        return {"commit": None}


def _safe(fn, *a):
    try:
        return fn(*a), None
    except Exception as e:  # noqa: BLE001 - bir bölüm çökerse rapor yine üretilir, bölüm VERİ YOK der
        return None, f"{type(e).__name__}: {e}"[:200]


def build(api, d: date, now_ms: int) -> dict:
    from_ms, to_ms = day_bounds(d)
    f30 = from_ms - 29 * 86_400_000
    closed, err_c = _safe(api.closed_trades)
    closed = closed or []
    day_rows = [t for t in closed if t.get("exit_ms") is not None and from_ms <= t["exit_ms"] < to_ms]
    rows30 = [t for t in closed if t.get("exit_ms") is not None and f30 <= t["exit_ms"] < to_ms]
    by_s, by_s30 = {}, {}
    for t in day_rows:
        by_s.setdefault(t.get("strategy_id") or "?", []).append(t)
    for t in rows30:
        by_s30.setdefault(t.get("strategy_id") or "?", []).append(t)
    led, err_l = _safe(api.ledger)
    ev = [r for r in (led or []) if r.get("at_ms") is not None and from_ms <= r["at_ms"] < to_ms] + \
         [r for r in (led or []) if r.get("at_ms") is None and r.get("at") and _iso_in(r["at"], from_ms, to_ms)]
    counts = Counter(r.get("t") for r in ev)
    rej = Counter(str(r.get("why") or "?")[:60] for r in ev if r.get("t") in ("intent_rejected", "group_rejected"))
    risk, err_r = _safe(api.risk_panel, {})
    health, err_h = _safe(api.health, {})
    tuning, err_t = _safe(api.tuning_status, {})
    cloud, err_cl = _safe(api.cloud_status, {})
    news, err_n = _safe(api.news_summary, {})
    nsrc, _ = _safe(getattr(api, "news_sources", lambda q: None), {})
    notify, err_nt = _safe(api.notify_view, {})
    drift, _ = _safe(getattr(api, "drift_view", lambda q: None), {})
    return {
        "day": d.isoformat(), "from_ms": from_ms, "to_ms": to_ms, "generated_ms": now_ms, "env": "BINANCE DEMO",
        "software": _software(api.cfg.get("repo_root")),
        "summary": perf(day_rows), "summary30": perf(rows30),
        "strategies": {s: {"day": perf(v), "d30": perf(by_s30.get(s, []))} for s, v in sorted(by_s.items())},
        "strategies30_only": sorted(set(by_s30) - set(by_s)),
        "trades": [{k: t.get(k) for k in ("symbol", "direction", "strategy_id", "entry_ms", "exit_ms", "entry_price",
                                          "exit_price", "realized_usdt", "fees_usdt", "exit_reason")} for t in
                   sorted(day_rows, key=lambda t: t["exit_ms"])],
        "events": dict(counts), "reject_reasons": rej.most_common(8),
        "risk": None if risk is None else {k: risk.get(k) for k in (
            "state", "state_note", "equity", "balance", "daily_loss_pct", "drawdown_pct", "risk_mode", "locks",
            "kill_switch", "entry_block_reasons", "open_positions", "unprotected", "external")},
        "health": None if health is None else {"state": health.get("state"),
                                               "checks": [{k: c.get(k) for k in ("name", "state", "detail")} for c in health.get("checks", [])]},
        "tuning": None if tuning is None else {
            "pending": [{"strategy_id": v.get("strategy_id"), "version": v.get("version")} for v in tuning.get("pending") or []],
            "latest": {s: {"created_utc": r.get("created_utc"), "gates": (r.get("gates") or {}).get("status"),
                           "maturity": ((r.get("maturity") or {}).get("candidate") or {}).get("status")}
                       for s, r in (tuning.get("latest") or {}).items()}},
        "cloud": None if cloud is None else {k: cloud.get(k) for k in ("enabled", "last_check_ms", "last_error", "imported_count")},
        "news": None if news is None else {k: news.get(k) for k in ("mode", "scenario", "news_source", "checks", "would_block")},
        "news_sources": None if not nsrc else {k: nsrc.get(k) for k in ("enabled", "sources_enabled", "sources_healthy",
                                                                        "sources_failing", "events_day", "last_successful_check_ms")},
        "notify": None if notify is None else {"enabled": (notify.get("settings") or {}).get("enabled"),
                                               "sent": notify.get("sent"), "last_error": notify.get("last_error")},
        "drift": drift,
        "errors": {k: v for k, v in {"trades": err_c, "ledger": err_l, "risk": err_r, "health": err_h, "tuning": err_t,
                                     "cloud": err_cl, "news": err_n, "notify": err_nt}.items() if v},
    }


def _iso_in(s, a, b) -> bool:
    try:
        t = int(datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return False
    return a <= t < b


def _perf_line(p) -> str:
    if not p or not p.get("n"):
        return "işlem yok"
    s = (f"{p['n']} işlem · kazanan {p.get('wins')} / kaybeden {p.get('losses')} · isabet %{_n(p.get('hit_pct'), 1)} · "
         f"net {_n(p.get('net_usdt'))} USDT · komisyon {_n(p.get('fees_usdt'))} · PF {_n(p.get('pf'))} · ort R {_n(p.get('avg_r'))}")
    return s + (" · AZ ÖRNEK (<30): yorum yapılmaz" if p.get("small_sample") else "")


def render(b: dict) -> str:
    L = [f"N-Memobot Günlük Rapor — {b['day']} (İstanbul günü)",
         f"Ortam: {b['env']} · LIVE kilitli · üretim {fmt_ts(b['generated_ms'])} · yazılım {b['software'].get('commit') or '—'}", ""]
    L += ["## 1. Özet", f"Gün: {_perf_line(b['summary'])}", f"Son 30 gün: {_perf_line(b['summary30'])}"]
    s = b["summary"]
    if s.get("n"):
        L.append(f"En iyi işlem {_n(s.get('best'))} USDT · en kötü {_n(s.get('worst'))} USDT")
    L += ["", "## 2. Stratejiler (gün | 30 gün)"]
    if b["strategies"]:
        for sid, v in b["strategies"].items():
            L.append(f"- {sid}: {_perf_line(v['day'])} | 30g: {_perf_line(v['d30'])}")
    else:
        L.append("Bugün kapanan işlem yok.")
    if b["strategies30_only"]:
        L.append("30 günde işlemi olup bugün olmayan: " + ", ".join(b["strategies30_only"]))
    L += ["", "## 3. Kapanan işlemler"]
    if b["trades"]:
        L.append("Kapanış | Sembol | Yön | Strateji | Giriş → Çıkış | Net USDT | Neden")
        for t in b["trades"]:
            L.append(f"{fmt_ts(t['exit_ms'])} | {t['symbol']} | {t['direction']} | {t['strategy_id'] or '—'} | "
                     f"{_n(t['entry_price'], 6)} → {_n(t['exit_price'], 6)} | {_n(t['realized_usdt'])} | {t['exit_reason'] or '—'}")
    else:
        L.append("yok")
    L += ["", "## 4. Risk (rapor anı)"]
    r = b["risk"]
    if r:
        L.append(f"Durum {r.get('state')} · özsermaye {_n(r.get('equity'))} · bakiye {_n(r.get('balance'))} · günlük kayıp %{_n(r.get('daily_loss_pct'))} · "
                 f"düşüş %{_n(r.get('drawdown_pct'))} · mod {r.get('risk_mode') or '—'}")
        L.append(f"Kill switch: {'AÇIK' if r.get('kill_switch') else 'kapalı'} · kilitler: {r.get('locks')} · "
                 f"giriş engelleri: {', '.join(r.get('entry_block_reasons') or []) or 'yok'}")
        L.append(f"Açık pozisyon {r.get('open_positions') if r.get('open_positions') is not None else '—'} · korumasız {r.get('unprotected') or 'yok'} · bot dışı {r.get('external') or 'yok'}")
        if r.get("state_note"):
            L.append(f"Not: {r['state_note']}")
    else:
        L.append("VERİ YOK")
    L += ["", "## 5. Defter olayları (gün)"]
    L.append(", ".join(f"{k} {v}" for k, v in sorted(b["events"].items())) or "olay yok")
    if b["reject_reasons"]:
        L.append("Red nedenleri: " + "; ".join(f"{k} ({v})" for k, v in b["reject_reasons"]))
    L += ["", "## 6. Veri / sistem sağlığı (rapor anı)"]
    h = b["health"]
    if h:
        L.append(f"Genel: {h['state']}")
        L += [f"- {c['name']}: {c['state']} — {c['detail']}" for c in h["checks"]]
    else:
        L.append("VERİ YOK")
    L += ["", "## 7. Otomatik backtest / bulut"]
    t = b["tuning"]
    if t:
        L.append("Onay bekleyen sürüm: " + (", ".join(f"{p['strategy_id']} v{p['version']}" for p in t["pending"]) or "yok"))
        for sid, x in t["latest"].items():
            L.append(f"- {sid}: son koşu {x['created_utc'] or '—'} · kapılar {x['gates'] or '—'} · olgunluk {x['maturity'] or '—'}")
    else:
        L.append("VERİ YOK")
    c = b["cloud"]
    L.append("Bulut: " + (f"senkron {'açık' if c.get('enabled') else 'kapalı'} · son kontrol {fmt_ts(c.get('last_check_ms'))} · "
                          f"içe aktarılan {c.get('imported_count') if c.get('imported_count') is not None else '—'}"
                          + (f" · son hata {c['last_error']}" if c.get("last_error") else "") if c else "VERİ YOK"))
    L += ["", "## 8. Haber"]
    n = b["news"]
    L.append(f"Kapı {n.get('mode')} · senaryo {n.get('scenario')} · kaynak {n.get('news_source')} · son denetim {n.get('checks')} "
             f"(engel olacak {n.get('would_block')})" if n else "VERİ YOK")
    ns = b.get("news_sources")
    if ns:
        L.append(f"Kaynaklar: {'açık' if ns.get('enabled') else 'KAPALI'} · etkin {ns.get('sources_enabled')} · sağlıklı {ns.get('sources_healthy')} · "
                 f"başarısız {', '.join(ns.get('sources_failing') or []) or 'yok'} · bugünkü olay {ns.get('events_day') if ns.get('events_day') is not None else '—'}")
    L.append("FinBERT duygu (gölge): VERİ YOK (N-Memobot'ta henüz yok)")
    dr = b.get("drift")
    if dr and dr.get("alerts") is not None:
        L += ["", "## 9. Sapma (drift) uyarıları"]
        L += [f"- {a.get('strategy_id')}: {a.get('code')} — {a.get('detail')}" for a in dr["alerts"]] or ["yok"]
    L += ["", "## 10. Bildirim"]
    nt = b["notify"]
    L.append(f"Telegram {'açık' if nt.get('enabled') else 'kapalı'} · gönderilen {nt.get('sent')}"
             + (f" · son hata {nt['last_error']}" if nt.get("last_error") else "") if nt else "VERİ YOK")
    if b["errors"]:
        L += ["", "## Okunamayan bölümler"] + [f"- {k}: {v}" for k, v in b["errors"].items()]
    L += ["", "Bu rapor yalnız okur; strateji, emir ve risk ayarlarını değiştirmez. Yorum: kullanıcı ChatGPT'ye verir."]
    return "\n".join(L) + "\n"
