# Kaynak: wolcady/Memobot memobot/strategy_perf.py @ 4513deb (SADELEŞTİRİLDİ; "strateji başına kart, ayar sürümü
# ayrı grup, örneklem altında skor HAZIR sayılmaz" kuralları aynı. Eski sürümün kendi puan formülleri
# (trade_score = 50+25R, geometrik ortalama küçültmesi) TAŞINMADI: N-Memobot'ta coordinator/scoring.py daha
# ayrıntılı bir puanlama yapıyor (6 bileşen, UNRATED kapıları) ve ikinci puanlama motoru kurulmaz. Metrikler de
# reports/daily.perf ile hesaplanır, burada yeniden yazılmaz.)
"""Strateji Performansı: kayıtlı her strateji için bir kart, her AYAR SÜRÜMÜ için ayrı grup.

Neden sürüme göre ayrılıyor: ayar değişince (zaman dilimi, parametre, saatler) stratejinin davranışı da değişir.
Eski ve yeni sonuçlar tek ortalamada toplanırsa, kötü bir ayarın zararı iyi bir ayarın kârıyla gizlenir. Bu yüzden
her sürüm kendi grubudur ve kart hangi sürümün hangi sonucu verdiğini gösterir.

Her grubun **kökeni** de yazılır (eski bottaki "provenance"): sürümü karar anında mı dondurduk (DONDURULMUS),
defterdeki alandan mı kurtardık (KURTARILDI), yoksa hiç kayıtlı değil mi (BILINMIYOR). Ayrıca grup içinde **takip
stopu ayarı** değişmişse (KARISIK) uyarılır — o grubun sonucu tek bir ayarın sonucu değildir.

Sürüm bilgisi karar kayıtlarından (data/decisions/, 28.12.2026'dan itibaren) gelir. Daha eski işlemlerde ayar sürümü
kayıtlı değildir: bunlar "sürüm bilinmiyor" grubunda toplanır, **sürümü bilinen gruplara karıştırılmaz**.

Örneklem eşiği (20 işlem) altında sonuçlar HAZIR sayılmaz: kart gerçek sayacı (n / 20) ve kaç işlem daha gerektiğini
gösterir. Burada hiçbir sayı uydurulmaz; kapanmamış ya da riski bilinmeyen işlemler ayrı sayılır ve ortalamaya girmez.

SALT OKUMA: hiçbir ayarı, stratejiyi ya da bot davranışını değiştirmez.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

MIN_ORNEKLEM = 20
SURUM_BILINMIYOR = "bilinmiyor"
# Sürüm bilgisinin kökeni (eski bottaki "provenance"): neye dayanarak bu işlemi bu ayara yazdık?
KOKEN_DONDURULMUS = "DONDURULMUS"    # karar anında yazıldı (28.12.2026'dan itibaren) — en güvenilir
KOKEN_KURTARILDI = "KURTARILDI"      # karar kaydı yok ama defterde ayar sürümü var (ör. backtest işlemleri)
KOKEN_BILINMIYOR = "BILINMIYOR"      # hiçbir yerde kayıtlı değil
TRAIL_ALANLARI = ("enabled", "activation_r", "atr_mult", "atr_period", "atr_timeframe")


def _karar_surumleri(data_dir) -> list[tuple[str, int, str | None]]:
    """Karar kayıtlarından (sembol, karar_ms, ayar sürümü) üçlüleri."""
    out: list[tuple[str, int, str | None]] = []
    dd = Path(data_dir) / "decisions"
    for f in sorted(dd.glob("kararlar_*.jsonl")) if dd.exists() else []:
        try:
            for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if r.get("symbol") and r.get("at_ms") is not None:
                    out.append((r["symbol"], int(r["at_ms"]), r.get("config_version")))
        except OSError:
            continue
    return out


def _trail_kayitlari(data_dir) -> list[tuple[str, int, tuple]]:
    """trail_start kayıtlarından (sembol, ms, takip stopu parametreleri): kohort içi karışıklık bundan görülür."""
    out: list[tuple[str, int, tuple]] = []
    ld = Path(data_dir) / "ledger"
    for f in sorted(ld.glob("trades_*.jsonl")) if ld.exists() else []:
        try:
            for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if '"trail_start"' not in ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                ms = r.get("at_ms")
                if ms is None and isinstance(r.get("at"), str):
                    from datetime import datetime
                    try:
                        ms = int(datetime.fromisoformat(r["at"].replace("Z", "+00:00")).timestamp() * 1000)
                    except ValueError:
                        ms = None
                if r.get("s") and ms is not None:
                    pr = r.get("params") or {}
                    out.append((r["s"], int(ms), tuple(pr.get(k) for k in TRAIL_ALANLARI)))
        except OSError:
            continue
    return out


def _surum_of(kararlar, symbol: str, entry_ms: int | None, trade: dict | None = None,
              tolerans_ms: int = 10_000) -> tuple[str, str]:
    """(ayar sürümü, köken). Karar kaydı > defterdeki alan > bilinmiyor."""
    if entry_ms is not None:
        aday = [(abs(ms - entry_ms), cv) for sym, ms, cv in kararlar
                if sym == symbol and abs(ms - entry_ms) <= tolerans_ms]
        if aday:
            cv = min(aday)[1]
            if cv:
                return cv, KOKEN_DONDURULMUS
    cv2 = (trade or {}).get("config_version")
    if cv2:
        return str(cv2), KOKEN_KURTARILDI
    return SURUM_BILINMIYOR, KOKEN_BILINMIYOR


def _trail_of(trailler, symbol: str, entry_ms: int | None, tolerans_ms: int = 60_000) -> tuple | None:
    if entry_ms is None:
        return None
    aday = [(abs(ms - entry_ms), pr) for sym, ms, pr in trailler
            if sym == symbol and abs(ms - entry_ms) <= tolerans_ms]
    return min(aday)[1] if aday else None


def kartlar(data_dir, trades: list[dict], skorlar: dict | None = None) -> dict:
    """Strateji başına kart. `trades`: kapanmış işlemler (api.closed_trades çıktısı). `skorlar`: scorebook çıktısı."""
    from nmemobot.reports.daily import perf

    kararlar = _karar_surumleri(data_dir)
    trailler = _trail_kayitlari(data_dir)
    bysid: dict[str, list[dict]] = {}
    for t in trades:
        sid = t.get("strategy_id") or t.get("src")
        if sid:
            bysid.setdefault(sid, []).append(t)

    out: dict[str, dict] = {}
    for sid, rows in sorted(bysid.items()):
        puanlanabilir = [r for r in rows if r.get("realized_usdt") is not None and r.get("risk_usdt")]
        disarida = len(rows) - len(puanlanabilir)
        gruplar: dict[str, list[dict]] = {}
        kokenler: dict[str, Counter] = {}
        for r in puanlanabilir:
            cv, koken = _surum_of(kararlar, r.get("symbol") or "", r.get("entry_ms"), r)
            gruplar.setdefault(cv, []).append(r)
            kokenler.setdefault(cv, Counter())[koken] += 1

        grup_kart = {}
        for cv, rs in sorted(gruplar.items(), key=lambda kv: (kv[0] == SURUM_BILINMIYOR, kv[0])):
            m = perf(rs)
            trails = {_trail_of(trailler, r.get("symbol") or "", r.get("entry_ms")) for r in rs}
            trails.discard(None)
            grup_kart[cv] = {**m, "hazir": m["n"] >= MIN_ORNEKLEM,
                             "gereken_islem": max(0, MIN_ORNEKLEM - m["n"]),
                             "koken": dict(kokenler.get(cv, Counter())),
                             "takip_stopu": ("KAYIT_YOK" if not trails else
                                             "TEK" if len(trails) == 1 else "KARISIK"),
                             "takip_stopu_not": (None if len(trails) <= 1 else
                                                 f"bu grupta {len(trails)} farklı takip stopu ayarı kullanılmış: "
                                                 "sonuçlar tek bir ayarın sonucu değildir"),
                             "not": None if cv != SURUM_BILINMIYOR else
                             "ayar sürümü kayıtlı değil (28.12.2026 öncesi): bilinen sürümlere karıştırılmadı"}

        cift = {k: v for k, v in (skorlar or {}).items() if k.startswith(f"{sid}|")}
        rated = {k: v for k, v in cift.items() if (v or {}).get("status") == "RATED"}
        out[sid] = {
            "islem": len(rows), "puanlanabilir": len(puanlanabilir), "disarida_birakilan": disarida,
            "disarida_neden": None if not disarida else "kapanmamış ya da riski bilinmeyen işlem: ortalamaya girmez",
            "surum_sayisi": len(gruplar), "surumler": grup_kart,
            "toplam": {**perf(puanlanabilir), "not": "tüm sürümler birlikte: ayar karşılaştırması için sürüm "
                                                     "gruplarına bakılmalı"},
            "puan": ({"durum": "UNRATED", "neden": "puanlanan (strateji|sembol) çifti yok"} if not rated else
                     {"durum": "OK", "rated_cift": len(rated), "toplam_cift": len(cift),
                      "en_iyi": max(((k, (v or {}).get("score")) for k, v in rated.items()),
                                    key=lambda kv: kv[1] or -1),
                      "kaynak": "coordinator/scoring (0-100, kazanma olasılığı DEĞİL)"}),
        }
    return {"sema": "strateji_performansi-1", "min_orneklem": MIN_ORNEKLEM, "stratejiler": out,
            "not": "salt okuma; ayar sürümleri ayrı gruplanır, örneklem altında sonuç HAZIR sayılmaz"}
