# Kaynak: wolcady/Memobot binance_link/protection_metrics.py @ 4513deb (SADELEŞTİRİLDİ; ölçümün tanımı, 60 sn eşiği
# ve "koruma kurulamadığı için kapanan işlem strateji sonucu değil, işletim olayıdır" kuralı aynı. Eski sürüm üç ayrı
# kaynaktan (TIMELINE / VERIFIED_FIRST / ACCEPTED_LEGACY) okuyordu çünkü eski kayıtlarda stop zamanı eziliyordu;
# N-Memobot'ta ilk koruma kabulü kendi olayıdır ve güncellemeler onu ezmez, bu yüzden tek kaynak yeter.)
"""Koruma gecikmesi: giriş dolumundan borsada AKTİF koruyucu stopa kadar geçen süre.

Eski bottaki ders: ölçümün kaynağı yanlış seçilirse sonuç yanıltır. "92/113 ilk stop açılıştan 60 sn sonra" raporu
gerçek bir gecikme değildi; 60 saniyelik yeniden doğrulama stop kaydının zamanını eziyor, rapor da o alanı stopun
kurulma anı sanıyordu. Gerçek ölçüm medyan 4,2 sn çıktı. Burada kaynak tektir: ExecutionCore, bir pozisyonun İLK
koruyucu emri kabul edildiğinde `protection_active` yazar ve sonraki güncellemeler bu kaydı ezmez.

SALT OKUMA: işlem defterini okur, hiçbir şey göndermez, hiçbir ayarı değiştirmez.

  giriş dolumu            position_opened (yoksa entry_submitted'ın dolum kaydı: "fill")
  koruma gönderildi       protection_submitted
  koruma aktif            protection_active   ← gecikme bununla ölçülür

Koruma kurulamadığı için kapanan pozisyon (`unprotected_close`) bir İŞLETİM GÜVENLİĞİ olayıdır: ayrı sayılır,
asla strateji sonucu sayılmaz. Eşleşmeyen girişler "ölçülemedi" olarak raporlanır; eksik veri sıfır sayılmaz.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

ESIK_MS = 60_000                       # 60 sn: bunun üstü işletim sorunudur (eski rapordaki eşik)
GIRIS = ("position_opened", "fill")
AKTIF = "protection_active"
GONDERIM = "protection_submitted"
KORUMASIZ = "unprotected_close"


def _ms(rec: dict) -> int | None:
    """Defter kaydının zamanı (ms). `at` ISO-8601'dir; `at_ms` varsa o kullanılır."""
    if rec.get("at_ms") is not None:
        try:
            return int(rec["at_ms"])
        except (TypeError, ValueError):
            return None
    at = rec.get("at")
    if not isinstance(at, str):
        return None
    try:
        return int(datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return None


def _defter(data_dir) -> list[dict]:
    out: list[dict] = []
    ld = Path(data_dir) / "ledger"
    for f in sorted(ld.glob("trades_*.jsonl")) if ld.exists() else []:
        try:
            for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
                ln = ln.strip()
                if ln:
                    try:
                        out.append(json.loads(ln))
                    except ValueError:
                        continue
        except OSError:
            continue
    return out


def olc(data_dir, gun: int | None = None, simdi_ms: int | None = None) -> dict:
    """Koruma gecikmesi dağılımı. `gun` verilirse yalnız son o kadar gün sayılır."""
    kayitlar = _defter(data_dir)
    if gun:
        t0 = (simdi_ms or int(datetime.now().timestamp() * 1000)) - gun * 86_400_000
        kayitlar = [r for r in kayitlar if (_ms(r) or 0) >= t0]

    girisler: list[tuple[str, int]] = []
    aktifler: dict[str, list[int]] = {}
    gonderimler: dict[str, list[int]] = {}
    korumasiz = 0
    for r in kayitlar:
        t, sym, ms = r.get("t"), r.get("s") or r.get("symbol"), _ms(r)
        if not sym or ms is None:
            continue
        if t in GIRIS and (t == "position_opened" or r.get("side")):
            girisler.append((sym, ms))
        elif t == AKTIF:
            aktifler.setdefault(sym, []).append(ms)
        elif t == GONDERIM:
            gonderimler.setdefault(sym, []).append(ms)
        elif t == KORUMASIZ:
            korumasiz += 1

    gecikmeler: list[int] = []
    eslesmeyen = 0
    for sym, t_giris in girisler:
        sonra = [m for m in aktifler.get(sym, []) if m >= t_giris]
        if not sonra:
            eslesmeyen += 1
            continue
        gecikmeler.append(min(sonra) - t_giris)

    if not gecikmeler:
        return {"durum": "UNRATED", "neden": "eşleşen giriş/koruma kaydı yok (ölçüm yeni eklendi)",
                "giris": len(girisler), "eslesmeyen": eslesmeyen, "korumasiz_kapanis": korumasiz,
                "not": "koruma gecikmesi kaydı 28.12.2026'da eklendi; öncesindeki girişlerde ölçülemez"}

    g = sorted(gecikmeler)
    n = len(g)

    def _p(q: float) -> float:
        i = min(n - 1, max(0, int(round((n - 1) * q))))
        return round(g[i] / 1000, 3)

    asan = [x for x in g if x > ESIK_MS]
    return {"durum": "OK", "olculen": n, "giris": len(girisler), "eslesmeyen": eslesmeyen,
            "medyan_s": _p(0.5), "p95_s": _p(0.95), "maks_s": round(g[-1] / 1000, 3),
            "esik_s": ESIK_MS // 1000, "esigi_asan": len(asan),
            "korumasiz_kapanis": korumasiz,
            "korumasiz_not": "koruma kurulamadığı için kapanan pozisyon işletim güvenliği olayıdır, "
                             "strateji sonucu sayılmaz",
            "gonderim_kaydi": sum(len(v) for v in gonderimler.values()),
            "kaynak": "data/ledger: position_opened → protection_active (ilk koruyucu emir kabulü; "
                      "takip stopu güncellemeleri bu kaydı ezmez)",
            "not": "salt okuma: defter sayıldı, hiçbir şey gönderilmedi"}
