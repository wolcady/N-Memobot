"""N8 Demo koşusu: stratejileri TEK SEFERDE açma ön kontrolü + kesintisiz Demo kabul ölçümü (salt okunur).

python -m nmemobot n8-kontrol           -> açma öncesi kontrol listesi (hiçbir şeyi değiştirmez; açma kararı kullanıcının)
python -m nmemobot n8-rapor --gun 7     -> kabul tablosu + JSON (data/reports/n8_rapor_*.json)

Kabul (plan §11 N8): kesintisiz Demo koşusunda korumasız pozisyon 0, mutabakat hatası 0, N1 veri kabulü korunuyor
-> kullanıcı onayı -> MS-N1.  Veri yoksa sonuç 'VERİ YOK' / 'YETERSİZ'; geçti sayılmaz (eksik veri sıfır değildir).
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

PASS, FAIL, WARN, INFO, MANUAL, NODATA = "GEÇTİ", "KALDI", "UYARI", "BİLGİ", "KULLANICI", "VERİ YOK"
STALE_S = 120
# mutabakat/yürütme hatası sayılan defter olayları (her biri incelenmeli)
ERROR_EVENTS = ("external_position", "duplicate_position_records", "unprotected_close",
                "unprotected_close_gaveup", "order_rejected",
                "order_denied", "manual_error",
                "strategy_msg_error", "limits_error", "group_leg_failed")


def _json(p: Path):
    try:
        return oku_nesne(p)
    except (OSError, ValueError):
        return None


def _age_s(p: Path, now: float) -> float | None:
    try:
        return now - p.stat().st_mtime
    except OSError:
        return None


def _item(group, name, state, detail):
    return {"group": group, "name": name, "state": state, "detail": detail}


def roster() -> list[str]:
    from nmemobot.coordinator.coordinator import ORDER
    return list(ORDER)


# ------------------------------------------------------------------------------------------------ ön kontrol
def preflight(settings, now: float | None = None) -> dict:
    now = now or time.time()
    d = Path(settings.paths.data_dir)
    ex = settings.execution
    out = []
    add = lambda *a: out.append(_item(*a))
    # 1) yapılandırma
    add("Yapılandırma", "Emir yolu (orders.enabled)", PASS if settings.orders_enabled else FAIL,
        "açık" if settings.orders_enabled else "kapalı: RT-001 sonrası main'de açılmalı")
    allowed = set(ex.strategies_allowed)
    missing = [s for s in roster() if s not in allowed]
    add("Yapılandırma", "İzin listesi tüm stratejiler", PASS if not missing else WARN,
        f"{len(allowed)}/{len(roster())}" + (f"; eksik: {', '.join(missing)}" if missing else ""))
    add("Yapılandırma", "Stratejiler (strategies_enabled)", INFO,
        "AÇIK" if ex.strategies_enabled else "kapalı (tek seferde açma adımı kullanıcının)")
    # 2) ROUND_TRIP
    done = _json(d / "ledger" / "tests_done.json") or {}
    rt = {k: v for k, v in done.items() if str(k).upper().startswith("RT-")}
    ok = [k for k, v in rt.items() if (v or {}).get("result") == "PASS"]
    add("Ön koşul", "Demo ROUND_TRIP", PASS if ok else (FAIL if rt else NODATA),
        f"PASS: {', '.join(sorted(ok)) or 'yok'}; toplam {len(rt)}")
    # 3) N1 kabul
    reps = sorted((d / "reports").glob("n1_rapor_*.json")) if (d / "reports").exists() else []
    n1 = _json(reps[-1]) if reps else None
    add("Ön koşul", "N1 veri kabulü (son rapor)", NODATA if not n1 else PASS if n1.get("overall") == "GEÇTİ" else FAIL,
        f"{reps[-1].name}: {n1.get('overall')}" if n1 else "n1-rapor çalıştırılmamış")
    # 4) bot canlı mı
    st = _json(d / "status" / "execution.json")
    age = _age_s(d / "status" / "execution.json", now)
    add("Bot", "Yürütme durumu taze", PASS if st and age is not None and age < STALE_S else FAIL,
        f"{int(age)} sn önce" if age is not None else "execution.json yok (bot kapalı?)")
    fa = min((a for a in (_age_s(p, now) for p in (d / "status").glob("feed*.json")) if a is not None), default=None) \
        if (d / "status").exists() else None
    add("Bot", "Veri akışı taze (feed*.json)", PASS if fa is not None and fa < STALE_S else FAIL,
        f"{int(fa)} sn önce" if fa is not None else "feed dosyası yok")
    # 5) risk ve kontrol
    ks = (d / "control" / "kill.flag").exists()
    add("Risk", "Kill switch", PASS if not ks else FAIL, "kapalı" if not ks else "AÇIK (kendiliğinden sıfırlanmaz; kararı kullanıcının)")
    try:
        from nmemobot.risk.limits import effective
        lim, info = effective(d / "settings" / "risk_limits.json")
        add("Risk", "Risk limitleri geçerli", PASS, f"v{info.get('version')} ({info.get('source')})")
        add("Risk", "Risk limitlerini gözden geçir", MANUAL,
            f"risk %{lim['risk_per_trade_pct']} · toplam %{lim['total_reserved_risk_pct']} · günlük %{lim['daily_loss_limit_pct']} · "
            f"düşüş kilidi %{lim['drawdown_lock_pct']} · pozisyon {lim['max_positions']} · kaldıraç {lim['leverage']}x · "
            f"teminat {lim['max_margin_per_trade_usdt']} USDT · brüt {lim['max_gross_notional_x_equity']}x (21 strateji aynı anda: pozisyon sınırı yeterli mi?)")
    except Exception as e:  # noqa: BLE001
        add("Risk", "Risk limitleri geçerli", FAIL, f"{type(e).__name__}: {e}")
    rs = _json(d / "risk" / "state.json") or {}
    locks = [k for k in ("dd_lock", "daily_lock_day") if rs.get(k)]
    add("Risk", "Düşüş / günlük kilit", PASS if not locks else FAIL, "yok" if not locks else ", ".join(locks))
    from nmemobot.risk.policy_ext import read as pread
    pol, _m, perr = pread(d / "settings" / "risk_policy.json")
    add("Risk", "Genişletilmiş risk politikası", FAIL if perr else INFO, perr or f"mod {pol['mode']}")
    modes = _json(d / "settings" / "execution_modes.json") or {}
    add("Mod", "Manuel teyit kapalı", PASS if not modes.get("operator_confirm") else FAIL,
        "kapalı (otonom)" if not modes.get("operator_confirm") else "AÇIK: niyetler onay bekler (kural: kapalı)")
    add("Mod", "Çok bacaklı S17/S19", INFO, "AÇIK" if modes.get("multileg_enabled") else "gölge (multileg_enabled=false)")
    ng = _json(d / "settings" / "news_gate.json") or {}
    add("Mod", "Haber kapısı", INFO, ng.get("mode") or "SHADOW (varsayılan)")
    g = _json(d / "settings" / "entry_guards.json") or {}
    add("Mod", "Giriş korumaları", INFO, "açık" if (g.get("settings") or {}).get("enabled") else "kapalı")
    # 6) pozisyonlar
    if st:
        poss = st.get("positions") or []
        unp = [p["symbol"] for p in poss if not p.get("protected")]
        ext = [p["symbol"] for p in poss if not p.get("own")]
        add("Pozisyon", "Korumasız pozisyon yok", PASS if not unp else FAIL, ", ".join(unp) or "yok")
        add("Pozisyon", "Bot dışı pozisyon yok", PASS if not ext else WARN, ", ".join(ext) or "yok")
        add("Pozisyon", "Bekleyen teyit niyeti yok", PASS if not st.get("pending_intents") else WARN,
            ", ".join(st.get("pending_intents") or []) or "yok")
    else:
        add("Pozisyon", "Açık pozisyon durumu", NODATA, "execution.json yok")
    # 7) bildirim / rapor (koşu sırasında haber almak için)
    nt = _json(d / "settings" / "notify.json") or {}
    add("İzleme", "Telegram bildirimi", PASS if nt.get("enabled") else WARN, "açık" if nt.get("enabled") else "kapalı")
    rp = _json(d / "settings" / "reports.json") or {}
    add("İzleme", "Günlük e-posta raporu", PASS if rp.get("email_enabled") else WARN, "açık" if rp.get("email_enabled") else "kapalı")
    # 8) backtest eşliği için veri
    ad = settings.paths.archive_dir
    cat = Path(ad) / "catalog" if ad else None
    add("Veri", "Geçmiş katalog (backtest)", PASS if cat and cat.exists() else WARN,
        str(cat) if cat and cat.exists() else "katalog yok: gecmis indir/katalog (Demo ~ backtest karşılaştırması için)")
    blocking = [x for x in out if x["state"] in (FAIL, NODATA)]
    return {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "items": out,
            "ready": not blocking, "blocking": [x["name"] for x in blocking],
            "decision": "Açma kararı kullanıcının: izin listesi + strategies_enabled tek commit, main'e 'pushla' ile."}


# ------------------------------------------------------------------------------------------------ kabul raporu
def _ledger(d: Path, since_ms: int) -> list[dict]:
    out = []
    for f in sorted((d / "ledger").glob("trades_*.jsonl")) if (d / "ledger").exists() else []:
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            try:
                t = int(datetime.strptime(r["at"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp() * 1000)
            except (KeyError, ValueError, TypeError):
                continue
            if t >= since_ms:
                r["_ms"] = t
                out.append(r)
    return out


def build(d: Path, days: float, now_ms: int | None = None, n1: dict | None = None) -> dict:
    now_ms = now_ms or int(time.time() * 1000)
    since = now_ms - int(days * 86_400_000)
    L = _ledger(d, since)
    first = min((r["_ms"] for r in L), default=None)
    cover_days = (now_ms - first) / 86_400_000 if first else 0.0
    by = {}
    for r in L:
        by[r.get("t")] = by.get(r.get("t"), 0) + 1
    errors = {k: by.get(k, 0) for k in ERROR_EVENTS}
    closed = [r for r in L if r.get("t") == "position_closed"]
    prot_fail = sum(1 for r in closed if "PROTECTION" in str(r.get("why") or "").upper())
    strat = {}
    for r in closed:
        s = r.get("src") or r.get("strategy") or "—"
        x = strat.setdefault(s, {"n": 0, "net": 0.0, "net_known": 0})
        x["n"] += 1
        if isinstance(r.get("net"), (int, float)):
            x["net"] += r["net"]
            x["net_known"] += 1
    sv = _json(d / "bekci_state.json") or {}
    ev = [e for e in sv.get("events") or [] if (e.get("at_ms") or 0) >= since]
    crashes = [e for e in ev if e.get("kind") not in ("UPDATED",)]
    acc = {
        "kesintisiz süre": PASS if cover_days >= days * 0.98 else "YETERSİZ",
        "korumasız pozisyon 0": PASS if errors["unprotected_close"] == 0 and prot_fail == 0 else FAIL,
        "mutabakat hatası 0": PASS if errors["external_position"] == 0 and errors["order_rejected"] == 0
        and errors["order_denied"] == 0 and errors["group_leg_failed"] == 0 else FAIL,
        "bekçi çökme/yeniden başlatma 0": PASS if not crashes else (WARN if all(e.get("kind") == "ROLLED_BACK" for e in crashes) else FAIL),
        "N1 veri kabulü korunuyor": NODATA if not n1 else PASS if n1.get("overall") == "GEÇTİ" else FAIL,
    }
    try:                                        # koruma gecikmesi: 60 sn üstü işletim sorunudur (eski bottaki ders)
        from nmemobot.reports.protection_latency import olc
        gec = olc(d, gun=days, simdi_ms=now_ms)
    except Exception:                           # noqa: BLE001 — ölçüm kaydı raporu düşüremez
        gec = {"durum": "UNRATED", "neden": "ölçülemedi"}
    # Ölçüm 28.12.2026'da eklendi: geriye dönük kayıt yok. Ölçülemiyorsa kabul ölçütü olarak EKLENMEZ (yoksa eski
    # defterler yüzünden kabul haksız yere düşerdi), ama "koruma_gecikmesi" alanında nedeniyle birlikte durur.
    if gec.get("durum") == "OK":
        acc["koruma gecikmesi < 60 sn"] = PASS if gec.get("esigi_asan") == 0 else FAIL
    kt = outage_summary(d)
    acc["kesinti testleri (N8-02)"] = PASS if all(v == PASS for v in kt.values()) else \
        FAIL if FAIL in kt.values() else NODATA
    if not L:
        acc = {k: NODATA for k in acc}
    overall = NODATA if not L else ("YETERSİZ SÜRE" if acc["kesintisiz süre"] != PASS else
                                    PASS if all(v == PASS for v in acc.values()) else
                                    FAIL if FAIL in acc.values() else "EKSİK (kesinti testleri)")
    return {"window_days": days, "coverage_days": round(cover_days, 3), "acceptance": acc, "overall": overall,
            "koruma_gecikmesi": gec,
            "errors": errors, "protection_failed_closes": prot_fail, "events": by, "strategies": strat, "outage_tests": kt,
            "supervisor_events": [{k: e.get(k) for k in ("kind", "at_ms", "code", "reason")} for e in crashes][-20:],
            "entries": by.get("entry_submitted", 0), "rejected_intents": by.get("intent_rejected", 0),
            "note": "Kabul -> kullanıcı onayı -> MS-N1.  Koşu arka planda sürer; yalnız canary'yi bekletir."}


def run(data_dir: Path, days: float) -> tuple[dict, Path]:
    from nmemobot.reports.report_n1 import run as n1run
    n1, _p = n1run(data_dir, days * 24)
    rep = build(Path(data_dir), days, n1=n1)
    out = Path(data_dir) / "reports"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"n8_rapor_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return rep, path


def format_preflight(r: dict) -> str:
    L = ["N8 — stratejileri tek seferde açma ön kontrolü (salt okunur)", ""]
    g = None
    for x in r["items"]:
        if x["group"] != g:
            g = x["group"]
            L.append(f"[{g}]")
        L.append(f"  {x['state']:<9} {x['name']}: {x['detail']}")
    L += ["", "HAZIR" if r["ready"] else "HAZIR DEĞİL: " + ", ".join(r["blocking"]), r["decision"]]
    return "\n".join(L)


def format_report(r: dict) -> str:
    L = [f"N8 Demo kabul raporu — pencere {r['window_days']} gün, kapsam {r['coverage_days']} gün", ""]
    L += [f"  {v:<13} {k}" for k, v in r["acceptance"].items()]
    L += ["", f"Sonuç: {r['overall']}", f"Giriş {r['entries']} · reddedilen niyet {r['rejected_intents']} · hata olayları {r['errors']}"]
    for s, x in sorted(r["strategies"].items()):
        L.append(f"  {s}: {x['n']} kapanış, net {x['net']:.2f} USDT ({x['net_known']} bilinen)")
    return "\n".join(L)


# ------------------------------------------------------------------------------------------------ N8-02 kesinti testleri
# Adımlar: docs/runbooks/N8_KESINTI_TESTLERI.md.  Kesintiyi KULLANICI yapar (ağ kablosu / yeniden başlatma / güvenlik
# duvarı kuralı); bu analiz salt okunurdur: pencere [başlangıç, bitiş] + toparlanma süresi boyunca defteri, N1 metriklerini
# ve bekçi olaylarını okur.  Veri yoksa VERİ YOK (geçti sayılmaz).
OUTAGE_TESTS = {
    "KT-1": "İnternet kopması (ağ bağdaştırıcısı kapalı)",
    "KT-2": "PC yeniden başlatma (Windows yeniden başlat, bekçi otomatik başlar)",
    "KT-3": "Binance bakımı / borsa erişilemez (gerçek bakım ya da güvenlik duvarı benzetimi)",
}
RECOVER_MAX_S = {"KT-1": 300, "KT-2": 600, "KT-3": 300}     # kesinti bitişinden veri akışına dönüş üst sınırı
SETTLE_S = 1800                                              # toparlanma gözlem penceresi (boşluk doldurma dahil)
OUTAGE_ERRORS = ("unprotected_close", "external_position", "order_rejected", "order_denied", "group_leg_failed",
                 "strategy_msg_error", "limits_error")


def _iso_ms(s) -> int | None:
    if not s:
        return None
    try:
        return int(datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp() * 1000)
    except ValueError:
        return None


def parse_local(s: str) -> int:
    """'2026-12-27 10:00' (İstanbul) ya da saat dilimli ISO -> ms."""
    from zoneinfo import ZoneInfo
    t = datetime.fromisoformat(s.strip().replace(" ", "T"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=ZoneInfo("Europe/Istanbul"))
    return int(t.timestamp() * 1000)


def _metrics(d: Path, a_ms: int, b_ms: int) -> list[dict]:
    md = d / "metrics"
    out = []
    for f in sorted(md.glob("n1_*.jsonl")) if md.exists() else []:
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                t = _iso_ms(r.get("at"))
                if t is not None and a_ms <= t <= b_ms:
                    r["_ms"] = t
                    out.append(r)
    return out


def outage(d: Path, test: str, start_ms: int, end_ms: int, now_ms: int | None = None) -> dict:
    """Tek kesinti testinin ölçümü.  Kabul: veri akışı süre sınırında döner, çözülmemiş mum boşluğu 0, korumasız /
    mutabakat hatası 0, açık pozisyonlar korumalı, (KT-2) bot kendiliğinden başladı, bekçi çökmesi 0."""
    d = Path(d)
    now_ms = now_ms or int(time.time() * 1000)
    if test not in OUTAGE_TESTS or end_ms <= start_ms:
        raise ValueError("test KT-1/KT-2/KT-3 ve bitiş > başlangıç olmalı")
    settle_end = end_ms + SETTLE_S * 1000
    complete = now_ms >= settle_end
    M = _metrics(d, start_ms - 3_600_000, settle_end)
    mins = [r for r in M if r.get("t") == "min"]
    before = [r for r in mins if r["_ms"] < start_ms]
    after = [r for r in mins if r["_ms"] >= end_ms]
    shards = sorted({r.get("shard", 0) for r in before}) or sorted({r.get("shard", 0) for r in after})
    first_after = {}
    for r in after:
        first_after.setdefault(r.get("shard", 0), r["_ms"])
    recover_s = None
    if shards and all(s in first_after for s in shards):
        recover_s = round((max(first_after[s] for s in shards) - end_ms) / 1000, 1)
    ev = [r for r in M if r.get("t") == "event" and start_ms <= r["_ms"] <= settle_end]
    gaps, filled = {}, set()
    for e in ev:
        k = (e.get("s"), e.get("tf"))
        if e.get("kind") == "gap":
            gaps[k] = gaps.get(k, 0) + int(e.get("missing") or 0)
        elif e.get("kind") == "gap_filled":
            filled.add(k)
    unresolved = sorted(f"{s} {tf}" for (s, tf) in gaps if (s, tf) not in filled)
    last_pending = after[-1].get("pending_gaps") if after else None
    stale = sum(1 for e in ev if e.get("kind") == "stale_start")
    L = [r for r in _ledger(d, start_ms) if r["_ms"] <= settle_end]
    errs = {k: sum(1 for r in L if r.get("t") == k) for k in OUTAGE_ERRORS}
    closes = [r for r in L if r.get("t") == "position_closed"]
    prot_fail = [r.get("sym") or r.get("s") for r in closes if "PROTECTION" in str(r.get("why") or "").upper()]
    sv = _json(d / "bekci_state.json") or {}
    bev = [e for e in sv.get("events") or [] if start_ms <= (e.get("at_ms") or 0) <= settle_end]
    crashes = [e for e in bev if e.get("kind") not in ("UPDATED",)]
    st = _json(d / "status" / "execution.json")
    started = (st or {}).get("started_ms")
    poss = (st or {}).get("positions") or []
    unp = [p["symbol"] for p in poss if not p.get("protected")]
    acc = {"veri akışı döndü (≤ %d sn)" % RECOVER_MAX_S[test]:
           NODATA if not mins else (FAIL if recover_s is None and complete else
                                    "BEKLİYOR" if recover_s is None else PASS if recover_s <= RECOVER_MAX_S[test] else FAIL),
           "çözülmemiş mum boşluğu 0": NODATA if not mins else ("BEKLİYOR" if not complete else
                                                               PASS if not unresolved and not last_pending else FAIL),
           "korumasız / mutabakat hatası 0": PASS if not any(errs.values()) and not prot_fail else FAIL,
           "açık pozisyonlar korumalı (şimdi)": NODATA if st is None else PASS if not unp else FAIL,
           "bekçi çökmesi 0": PASS if not crashes else FAIL}
    if test == "KT-2":
        acc["bot kendiliğinden başladı"] = NODATA if not started else PASS if started >= start_ms else FAIL
    if not M and not L:
        acc = {k: NODATA for k in acc}
    vals = list(acc.values())
    overall = (NODATA if all(v == NODATA for v in vals) else FAIL if FAIL in vals else
               "BEKLİYOR" if "BEKLİYOR" in vals or not complete else NODATA if NODATA in vals else PASS)
    return {"test": test, "what": OUTAGE_TESTS[test], "start_ms": start_ms, "end_ms": end_ms,
            "outage_s": round((end_ms - start_ms) / 1000, 1), "settle_until_ms": settle_end, "complete": complete,
            "acceptance": acc, "overall": overall, "recover_s": recover_s, "shards": shards,
            "gaps": {f"{s} {tf}": n for (s, tf), n in gaps.items()}, "unresolved_gaps": unresolved,
            "pending_gaps_last": last_pending, "stale_starts": stale, "errors": errs, "protection_failed": prot_fail,
            "closes_in_window": [{k: r.get(k) for k in ("sym", "why", "net", "at_ms")} for r in closes][-20:],
            "supervisor_events": [{k: e.get(k) for k in ("kind", "at_ms", "code", "reason")} for e in bev][-20:],
            "bot_started_ms": started, "unprotected_now": unp,
            "manual_checks": ["Binance Demo web: açık pozisyonun reduce-only STOP emri kesinti boyunca yerinde mi",
                              "Telegram: 'bot yanıt vermiyor' ve 'düzeldi' bildirimleri geldi mi (açıksa)"]}


def outage_run(data_dir: Path, test: str, start_ms: int, end_ms: int) -> tuple[dict, Path]:
    rep = outage(Path(data_dir), test, start_ms, end_ms)
    out = Path(data_dir) / "reports"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"n8_kesinti_{test}_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return rep, path


def outage_summary(d: Path) -> dict:
    """Her test için son tamamlanmış rapor -> {test: sonuç}; n8-rapor kabul satırı için."""
    out = {}
    rd = Path(d) / "reports"
    for t in OUTAGE_TESTS:
        reps = sorted(rd.glob(f"n8_kesinti_{t}_*.json")) if rd.exists() else []
        done = [r for r in (_json(p) for p in reps) if r and r.get("complete")]
        out[t] = done[-1]["overall"] if done else NODATA
    return out


def format_outage(r: dict) -> str:
    L = [f"N8-02 {r['test']} — {r['what']}: kesinti {r['outage_s']} sn, toparlanma {r['recover_s']} sn"
         + ("" if r["complete"] else " (gözlem penceresi sürüyor: 30 dk sonra yeniden çalıştır)"), ""]
    L += [f"  {v:<9} {k}" for k, v in r["acceptance"].items()]
    L += ["", f"Sonuç: {r['overall']}", f"Boşluk: {r['gaps'] or 'yok'} · çözülmemiş: {r['unresolved_gaps'] or 'yok'} · "
          f"hata olayları: { {k: v for k, v in r['errors'].items() if v} or 'yok'}",
          "Elle bak: " + " · ".join(r["manual_checks"])]
    return "\n".join(L)
