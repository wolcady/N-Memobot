# Kaynak: wolcady/Memobot backtest/proof.py @ 4513deb (SADELEŞTİRİLDİ; "sonuca inanmadan önce saldır" fikri ve
# testlerin tanımı aynı. Eski sürümde işlem düzeyindeki testler ile yeniden koşu isteyen varyantlar (LATE, SHIFT,
# ABL, PARAM±20%) tek dosyadaydı; burada yalnız YENİDEN KOŞU İSTEMEYENLER var — varyantlar backtest koşucusuna
# bağlanacağı için ayrı kalır. DSR kendi başına hesaplanmaz: statlib'deki tek uygulama çağrılır.)
"""Kanıt Masası: bir backtest sonucuna inanmadan önce ona saldırılır.

Girdi, zaten koşmuş bir backtest raporunun KENDİ işlemleridir (`closed_trades`); burada ikinci bir backtest motoru
kurulmaz ve hiçbir koşu tekrarlanmaz. Çıktı bir karnedir: hiçbir ayarı, stratejiyi ya da botun davranışını değiştirmez.

Testler:
  maliyet_x2     komisyon ve kayma iki katına çıkarılsa sonuç ne olurdu (her işlemden 2 × maliyet düşülür)
  en_iyiler_cik  en iyi N işlem çıkarıldığında ne kalıyor (sonuç birkaç şanslı işleme mi bağlı)
  monte_carlo    işlemlerin 1000 kez yeniden sıralanması: en kötü %5 düşüş ve negatif bitirme olasılığı
  dsr            çok denemeyle düzeltilmiş Sharpe (statlib SM31); kaç varyant denendiği verilmezse 1 sayılır
  seri_bagimli   işlem sonuçları birbirini izliyor mu (ardışık kazanç/kayıp blokları) — blok bootstrap ile

Her test, örneklem yetersizse ya da gerekli alan kayıtlarda yoksa **UNRATED** döner ve gerekçesini söyler; eksik veri
hiçbir yerde sıfır sayılmaz, "geçti" sayılmaz. Örneklem eşiği hızlı stratejiler için 100, yavaşlar (4 saat ve üstü)
için 50 işlemdir — eski Kanıt Masası'nın kuralı.
"""
from __future__ import annotations

from pathlib import Path

ORNEKLEM_MIN = 100
ORNEKLEM_MIN_YAVAS = 50
YAVAS_TF = ("4h", "8h", "12h", "1d")
MC_CEKILIS = 1000
EN_IYI_CIK = 5
MC_SEED = 23


def _unrated(neden: str, **ek) -> dict:
    return {"durum": "UNRATED", "neden": neden, **ek}


def _netler(trades: list[dict]) -> list[float]:
    out = []
    for t in trades:
        v = t.get("net")
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if v == v:                                        # NaN atlanır (sıfır sayılmaz)
            out.append(v)
    return out


def _maliyet(t: dict) -> float | None:
    """Bir işlemin kaydedilmiş toplam maliyeti: komisyon + funding. Kayıtta yoksa None (tahmin edilmez)."""
    top = 0.0
    bulundu = False
    # 29.12.2026: ledger "fees_usdt" yazıyor (execution/core.py position_closed), burada "fee_usdt" aranıyordu;
    # hiçbir işlemde maliyet bulunamadığı için maliyet ×2 testi gerçek raporlarda hep UNRATED dönüyordu.
    for k in ("fees_usdt", "fee_usdt", "commission_usdt", "funding_usdt"):
        v = t.get(k)
        if v is None:
            continue
        try:
            top += abs(float(v))
            bulundu = True
        except (TypeError, ValueError):
            continue
    return top if bulundu else None


def ornegi_yeterli(trades: list[dict], tf: str | None) -> tuple[bool, int, int]:
    esik = ORNEKLEM_MIN_YAVAS if (tf or "") in YAVAS_TF else ORNEKLEM_MIN
    return len(trades) >= esik, len(trades), esik


def maliyet_x2(trades: list[dict]) -> dict:
    """Maliyetler iki katı olsaydı: her işlemden kayıtlı maliyeti bir kez daha düş."""
    netler = _netler(trades)
    if not netler:
        return _unrated("işlem yok")
    maliyetler = [_maliyet(t) for t in trades]
    eksik = sum(1 for m in maliyetler if m is None)
    if eksik == len(trades):
        return _unrated("işlemlerde maliyet alanı (komisyon/funding) yok: iki katı hesaplanamaz")
    taban = round(sum(netler), 4)
    ek = sum(m for m in maliyetler if m is not None)
    yeni = round(taban - ek, 4)
    return {"durum": "OK", "taban_net": taban, "cift_maliyet_net": yeni, "dusen": round(ek, 4),
            "maliyeti_olmayan_islem": eksik, "hala_artida": yeni > 0,
            "not": "kayıtlı komisyon + funding bir kez daha düşüldü; kayma zaten 1 tick sabit"}


def en_iyiler_cikarilinca(trades: list[dict], n: int = EN_IYI_CIK) -> dict:
    """Sonuç birkaç şanslı işleme mi bağlı: en iyi n işlem çıkarıldığında ne kalıyor."""
    netler = sorted(_netler(trades), reverse=True)
    if len(netler) <= n:
        return _unrated(f"işlem sayısı {len(netler)} <= çıkarılacak {n}")
    kalan = round(sum(netler[n:]), 4)
    taban = round(sum(netler), 4)
    pay = round((taban - kalan) / abs(taban), 4) if taban else None
    return {"durum": "OK", "n": n, "taban_net": taban, "kalan_net": kalan, "hala_artida": kalan > 0,
            "en_iyilerin_payi": pay,
            "not": "en iyi işlemler çıkınca artıda kalmıyorsa sonuç birkaç işleme bağlıdır"}


def monte_carlo(trades: list[dict], cekilis: int = MC_CEKILIS, seed: int = MC_SEED) -> dict:
    """İşlem sırası şanstı: aynı işlemler 1000 kez yeniden sıralanır, düşüş ve negatif bitirme olasılığı ölçülür."""
    import numpy as np

    netler = _netler(trades)
    if len(netler) < 20:
        return _unrated(f"Monte Carlo için en az 20 işlem gerekir ({len(netler)})")
    x = np.array(netler, float)
    rng = np.random.default_rng(seed)
    dusus, son = np.empty(cekilis), np.empty(cekilis)
    for i in range(cekilis):
        y = rng.permutation(x)
        egri = np.cumsum(y)
        zirve = np.maximum.accumulate(np.concatenate(([0.0], egri)))[1:]
        dusus[i] = float(np.max(zirve - egri))
        son[i] = float(egri[-1])
    return {"durum": "OK", "cekilis": cekilis, "seed": seed,
            "dusus_p95": round(float(np.percentile(dusus, 95)), 4),
            "dusus_medyan": round(float(np.percentile(dusus, 50)), 4),
            "negatif_bitirme_olasiligi": round(float((son < 0).mean()), 4),
            "son_p05": round(float(np.percentile(son, 5)), 4),
            "not": "aynı işlemler farklı sırayla: sıra şansının düşüşe etkisi"}


def seri_bagimlilik(trades: list[dict], blok: int = 5, seed: int = MC_SEED) -> dict:
    """İşlem sonuçları birbirini izliyor mu: ortalamanın blok bootstrap aralığı ile iid aralığı karşılaştırılır.

    Hesap statlib'deki tek uygulamayla yapılır (SM21/SM26 mean_ci_bootstrap); burada ikinci bir istatistik kurulmaz."""
    netler = _netler(trades)
    if len(netler) < 30:
        return _unrated(f"seri bağımlılık için en az 30 işlem gerekir ({len(netler)})")
    from nmemobot.research.statlib import core as C
    iid = C.mean_ci_bootstrap(netler, seed=seed, block=1)
    blk = C.mean_ci_bootstrap(netler, seed=seed, block=blok)
    try:
        gen_iid = float(iid["hi"]) - float(iid["lo"])
        gen_blk = float(blk["hi"]) - float(blk["lo"])
    except (KeyError, TypeError, ValueError):
        return _unrated("bootstrap aralığı okunamadı", iid=iid, blok=blk)
    oran = round(gen_blk / gen_iid, 4) if gen_iid else None
    return {"durum": "OK", "blok": blok, "iid_aralik": [iid.get("lo"), iid.get("hi")],
            "blok_aralik": [blk.get("lo"), blk.get("hi")], "genislik_orani": oran,
            "seri_bagimli": bool(oran and oran > 1.25),
            "not": "blok aralığı iid'den belirgin genişse işlemler bağımsız değildir: tek işlem istatistikleri iyimser"}


def dsr(trades: list[dict], denenen_varyant: int = 1) -> dict:
    """Çok denemeyle düzeltilmiş Sharpe (statlib SM31). Günlük değil İŞLEM başına getirilerle hesaplanır."""
    netler = _netler(trades)
    if len(netler) < 30:
        return _unrated(f"DSR için en az 30 işlem gerekir ({len(netler)})")
    from nmemobot.research.statlib.core import deflated_sharpe
    r = deflated_sharpe(netler, n_trials=max(1, int(denenen_varyant)))
    return {**r, "denenen_varyant": max(1, int(denenen_varyant)), "girdi": "işlem başına net",
            "not": "deneme sayısı arttıkça eşik yükselir: aynı Sharpe daha az inandırıcı olur"}


def _varyant_bolumu(varyant_raporu: dict | None) -> dict:
    """VAL-01 varyant koşularının karnedeki yeri.

    Rapor verilmediyse durum YOK kalır: ölçülmedi sayılır, GEÇTİ sayılmaz. Verildiyse ölçüm özetlenir —
    yine de geçti/kaldı denmez, eşik önerilmez; karar olgunluk kapıları ve kullanıcıdadır.
    """
    if not varyant_raporu:
        return {"durum": "YOK", "gorevler": ["VAL-01", "VAL-02", "VAL-03", "VAL-04", "VAL-05"],
                "neden": "LATE / SHIFT / ABL / PARAM±%20 varyantları ve rastgele-giriş / al-tut "
                         "karşılaştırması koşulmadı; ölçülmedi sayılır, geçti sayılmaz"}
    if varyant_raporu.get("error"):
        return {"durum": "UNRATED", "neden": varyant_raporu["error"]}
    kars = varyant_raporu.get("karsilastirma") or []
    return {"durum": "OLCULDU" if any(k.get("durum") == "OLCULDU" for k in kars) else "UNRATED",
            "kosulan": ["BASE"] + [k.get("varyant") for k in kars],
            "en_kotu_net_degisim_yuzde": varyant_raporu.get("en_kotu_net_degisim_yuzde"),
            "isaret_donen": varyant_raporu.get("isaret_donen") or [],
            "olculemeyen": varyant_raporu.get("olculemeyen") or [],
            "karsilastirma": kars,
            "eksik_gorevler": ["VAL-05"],
            "neden": "VAL-01 (LATE/SHIFT), VAL-02 (ABL), VAL-03 (PARAM±%20) ve VAL-06 (takip stopu ızgarası) "
                     "koşulabiliyor, VAL-04 ile tek bütçe altında birleştirilebiliyor; rastgele-giriş / al-tut "
                     "karşılaştırması (VAL-05) henüz yok — o yön ölçülmedi sayılır"}


def islemleri_al(rapor: dict, sid: str) -> list[dict]:
    """Bir stratejinin HAM işlemleri. Biçim bilgisi tek yerde.

    29.12.2026: karne `closed_trades` bekliyor ama backtest raporu bu anahtarı HİÇ yazmıyordu
    (`by_strategy[sid]["trades"]` işlem SAYISIDIR, liste değil). Sonuç: gerçek raporlarda beş testin beşi de
    UNRATED — Kanıt Masası hiçbir şey ölçmüyordu, oysa olgunluk kapıları DSR ve PBO istiyor.
    """
    if not isinstance(rapor, dict):
        return []
    for t in (rapor.get("closed_trades"), (rapor.get("trades_by_strategy") or {}).get(sid)):
        if isinstance(t, list):
            return [x for x in t if not sid or (x.get("src") or x.get("strategy_id") or sid) == sid]
    d = (rapor.get("by_strategy") or rapor.get("by") or {}).get(sid) or {}
    return d["trades"] if isinstance(d.get("trades"), list) else []


def karne(rapor: dict, sid: str, *, denenen_varyant: int = 1, tf: str | None = None,
          varyant_raporu: dict | None = None) -> dict:
    """Bir stratejinin kanıt karnesi. `rapor` koşmuş bir backtest raporudur; burada hiçbir koşu tekrarlanmaz."""
    trades = islemleri_al(rapor, sid)
    yeter, n, esik = ornegi_yeterli(trades, tf)
    testler = {"maliyet_x2": maliyet_x2(trades), "en_iyiler_cik": en_iyiler_cikarilinca(trades),
               "monte_carlo": monte_carlo(trades), "seri_bagimli": seri_bagimlilik(trades),
               "dsr": dsr(trades, denenen_varyant)}
    olcumsuz = [k for k, v in testler.items() if v.get("durum") == "UNRATED" or v.get("status") == "UNRATED"]
    return {"sema": "kanit_masasi-1", "strateji": sid, "islem": n, "ornek_esigi": esik, "ornek_yeterli": yeter,
            "testler": testler, "olculemeyen": olcumsuz,
            "varyant_kosulari": _varyant_bolumu(varyant_raporu),
            "not": "karne gösterim içindir: hiçbir ayarı, stratejiyi ya da bot davranışını değiştirmez"}


def karne_dosyadan(rapor_yolu: str | Path, sid: str, **kw) -> dict:
    import json
    return karne(json.loads(Path(rapor_yolu).read_text(encoding="utf-8")), sid, **kw)
