"""Kanıt Masası: sonuca saldırı. Eksik veri sıfır/geçti sayılmaz; hiçbir koşu tekrarlanmaz."""
from __future__ import annotations

from nmemobot.research.proof import (dsr, en_iyiler_cikarilinca, karne, maliyet_x2, monte_carlo, ornegi_yeterli,
                                     seri_bagimlilik)


def _t(net, fee=None, src="S20", **ek):
    r = {"net": net, "src": src, **ek}
    if fee is not None:
        r["fee_usdt"] = fee
    return r


def test_maliyet_iki_kati_kayitli_maliyetten_hesaplanir():
    """Maliyet alanı yoksa tahmin edilmez: UNRATED."""
    t = [_t(10.0, fee=1.0), _t(-4.0, fee=1.0), _t(6.0, fee=2.0)]
    r = maliyet_x2(t)
    assert r["durum"] == "OK" and r["taban_net"] == 12.0 and r["cift_maliyet_net"] == 8.0
    assert r["dusen"] == 4.0 and r["hala_artida"] is True and r["maliyeti_olmayan_islem"] == 0

    kismi = maliyet_x2([_t(10.0, fee=1.0), _t(5.0)])
    assert kismi["durum"] == "OK" and kismi["maliyeti_olmayan_islem"] == 1      # kalanı yine ölçülür
    assert maliyet_x2([_t(1.0), _t(2.0)])["durum"] == "UNRATED"                 # hiç maliyet alanı yok
    assert "maliyet alanı" in maliyet_x2([_t(1.0)])["neden"]
    assert maliyet_x2([])["neden"] == "işlem yok"


def test_en_iyiler_cikinca_artida_kalmak():
    """Sonuç birkaç şanslı işleme bağlıysa görünür."""
    sansli = [_t(100.0)] * 3 + [_t(-5.0)] * 20          # +300 / -100 -> en iyi 5 çıkınca eksi
    r = en_iyiler_cikarilinca(sansli, n=5)
    assert r["durum"] == "OK" and r["taban_net"] == 200.0 and r["kalan_net"] < 0 and r["hala_artida"] is False

    saglam = [_t(3.0)] * 40 + [_t(-1.0)] * 20
    r2 = en_iyiler_cikarilinca(saglam, n=5)
    assert r2["hala_artida"] is True and r2["en_iyilerin_payi"] < 0.2
    assert en_iyiler_cikarilinca([_t(1.0)] * 4, n=5)["durum"] == "UNRATED"


def test_monte_carlo_dusus_ve_negatif_bitirme():
    """Aynı işlemler farklı sırayla: toplam değişmez, düşüş dağılımı çıkar."""
    t = [_t(5.0)] * 30 + [_t(-4.0)] * 25
    r = monte_carlo(t, cekilis=200)
    assert r["durum"] == "OK" and r["cekilis"] == 200
    assert r["dusus_p95"] >= r["dusus_medyan"] >= 0
    assert r["negatif_bitirme_olasiligi"] == 0.0        # toplam +50: hiçbir sıralama eksi bitiremez
    assert r["son_p05"] == r["son_p05"]                 # NaN değil

    kayip = monte_carlo([_t(1.0)] * 10 + [_t(-3.0)] * 15, cekilis=100)
    assert kayip["negatif_bitirme_olasiligi"] == 1.0    # toplam eksi: her sıralama eksi
    assert monte_carlo([_t(1.0)] * 5)["durum"] == "UNRATED"


def test_seri_bagimlilik_statlib_ile_olculur():
    """Blok bootstrap aralığı iid'den belirgin genişse işlemler bağımsız değildir."""
    bagimsiz = [_t(v) for v in ([2.0, -1.0] * 40)]
    r = seri_bagimlilik(bagimsiz)
    assert r["durum"] == "OK" and r["genislik_orani"] is not None
    assert len(r["iid_aralik"]) == 2 and len(r["blok_aralik"]) == 2
    assert seri_bagimlilik([_t(1.0)] * 10)["durum"] == "UNRATED"


def test_dsr_deneme_sayisiyla_sertlesir():
    """Aynı sonuç, daha çok varyant denenmişse daha az inandırıcı."""
    t = [_t(v) for v in ([3.0, -1.0, 2.0, -1.5] * 15)]
    az, cok = dsr(t, denenen_varyant=1), dsr(t, denenen_varyant=200)
    assert az.get("status") == "OK" and cok.get("status") == "OK"
    assert cok["dsr"] < az["dsr"] and cok["denenen_varyant"] == 200
    assert dsr([_t(1.0)] * 10)["durum"] == "UNRATED"


def test_karne_varyant_kosularini_gecti_saymaz():
    """Yeniden koşu isteyen varyantlar bağlanmadı: 'ölçülmedi' der, 'geçti' demez."""
    rapor = {"closed_trades": [_t(v, fee=0.5) for v in ([4.0, -2.0, 3.0, -1.0] * 30)] +
                              [_t(9.0, fee=0.5, src="S04")]}
    k = karne(rapor, "S20", denenen_varyant=12, tf="15m")
    assert k["strateji"] == "S20" and k["islem"] == 120 and k["ornek_esigi"] == 100 and k["ornek_yeterli"] is True
    assert set(k["testler"]) == {"maliyet_x2", "en_iyiler_cik", "monte_carlo", "seri_bagimli", "dsr"}
    assert k["testler"]["maliyet_x2"]["durum"] == "OK"
    assert k["varyant_kosulari"]["durum"] == "YOK" and "geçti sayılmaz" in k["varyant_kosulari"]["neden"]
    assert "değiştirmez" in k["not"]

    yavas = karne({"closed_trades": [_t(1.0, fee=0.1)] * 60}, "S20", tf="4h")
    assert yavas["ornek_esigi"] == 50 and yavas["ornek_yeterli"] is True       # yavaş stratejide eşik 50
    assert ornegi_yeterli([_t(1.0)] * 60, "4h")[0] and not ornegi_yeterli([_t(1.0)] * 60, "15m")[0]

    bos = karne({"closed_trades": []}, "S99")
    assert bos["islem"] == 0 and bos["ornek_yeterli"] is False and len(bos["olculemeyen"]) == 5
