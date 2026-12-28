# Kaynak: wolcady/Memobot memobot/strategy_perf.py @ 4513deb (SADELEŞTİRİLDİ; "strateji başına kart, ayar sürümü
# ayrı grup, örneklem altında skor HAZIR sayılmaz" kuralları aynı. Eski sürümün kendi puan formülleri
# (trade_score = 50+25R, geometrik ortalama küçültmesi) TAŞINMADI: N-Memobot'ta coordinator/scoring.py daha
# ayrıntılı bir puanlama yapıyor (6 bileşen, UNRATED kapıları) ve ikinci puanlama motoru kurulmaz. Metrikler de
# reports/daily.perf ile hesaplanır, burada yeniden yazılmaz.)
"""Strateji Performansı: kayıtlı her strateji için bir kart, her AYAR SÜRÜMÜ için ayrı grup.

Neden sürüme göre ayrılıyor: ayar değişince (zaman dilimi, parametre, saatler) stratejinin davranışı da değişir.
Eski ve yeni sonuçlar tek ortalamada toplanırsa, kötü bir ayarın zararı iyi bir ayarın kârıyla gizlenir. Bu yüzden
her sürüm kendi grubudur ve kart hangi sürümün hangi sonucu verdiğini gösterir.

Sürüm bilgisi karar kayıtlarından (data/decisions/, 28.12.2026'dan itibaren) gelir. Daha eski işlemlerde ayar sürümü
kayıtlı değildir: bunlar "sürüm bilinmiyor" grubunda toplanır, **sürümü bilinen gruplara karıştırılmaz**.

Örneklem eşiği (20 işlem) altında sonuçlar HAZIR sayılmaz: kart gerçek sayacı (n / 20) ve kaç işlem daha gerektiğini
gösterir. Burada hiçbir sayı uydurulmaz; kapanmamış ya da riski bilinmeyen işlemler ayrı sayılır ve ortalamaya girmez.

SALT OKUMA: hiçbir ayarı, stratejiyi ya da bot davranışını değiştirmez.
"""
from __future__ import annotations

import json
from pathlib import Path

MIN_ORNEKLEM = 20
SURUM_BILINMIYOR = "bilinmiyor"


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


def _surum_of(kararlar, symbol: str, entry_ms: int | None, tolerans_ms: int = 10_000) -> str:
    if entry_ms is None:
        return SURUM_BILINMIYOR
    aday = [(abs(ms - entry_ms), cv) for sym, ms, cv in kararlar if sym == symbol and abs(ms - entry_ms) <= tolerans_ms]
    if not aday:
        return SURUM_BILINMIYOR
    cv = min(aday)[1]
    return cv or SURUM_BILINMIYOR


def kartlar(data_dir, trades: list[dict], skorlar: dict | None = None) -> dict:
    """Strateji başına kart. `trades`: kapanmış işlemler (api.closed_trades çıktısı). `skorlar`: scorebook çıktısı."""
    from nmemobot.reports.daily import perf

    kararlar = _karar_surumleri(data_dir)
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
        for r in puanlanabilir:
            gruplar.setdefault(_surum_of(kararlar, r.get("symbol") or "", r.get("entry_ms")), []).append(r)

        grup_kart = {}
        for cv, rs in sorted(gruplar.items(), key=lambda kv: (kv[0] == SURUM_BILINMIYOR, kv[0])):
            m = perf(rs)
            grup_kart[cv] = {**m, "hazir": m["n"] >= MIN_ORNEKLEM,
                             "gereken_islem": max(0, MIN_ORNEKLEM - m["n"]),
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
