"""Funding dilimleri: eşik veriden çıkarılır, uydurulmaz; eksik funding sıfır sayılmaz; yön ayrımı korunur."""
from __future__ import annotations

from nmemobot.reports.funding_slices import MIN_ORNEKLEM, analiz, oran_at


def _islem(sym="BTCUSDT", side="LONG", net=1.0, ms=2000):
    return {"sym": sym, "side": side, "net": net, "opened_ms": ms}


def test_funding_verisi_yoksa_unrated():
    """Funding geçmişi yoksa dilim kurulmaz: boş sonuç değil, UNRATED + sebep."""
    r = analiz([_islem()], None)
    assert r["durum"] == "UNRATED" and r["neden"] == "FUNDING_VERISI_YOK"
    r = analiz([_islem()], {})
    assert r["durum"] == "UNRATED"


def test_oran_acilis_aninda_gecerli_olandir():
    """Açılış anındaki SON oran alınır; sonraki oran kullanılmaz, kayıt yoksa None (sıfır değil)."""
    f = {"BTCUSDT": [(1000, 0.0001), (5000, 0.0009)]}
    assert oran_at(f, "BTCUSDT", 4999) == 0.0001
    assert oran_at(f, "BTCUSDT", 5000) == 0.0009
    assert oran_at(f, "BTCUSDT", 999) is None          # açılıştan önce kayıt yok
    assert oran_at(f, "ETHUSDT", 5000) is None         # sembolün kaydı yok


def test_eksik_funding_dilimlere_karismaz():
    """Funding kaydı olmayan sembolün işlemi ayrı kovada: dilim sayılarını kirletmez."""
    f = {"BTCUSDT": [(1000, 0.0)]}
    r = analiz([_islem(), _islem(sym="YOKUSDT", net=100.0)], f)
    assert r["funding_bilinmiyor"]["islem"] == 1 and r["funding_bilinmiyor"]["net_usdt"] == 100.0
    toplam = sum(d["islem"] for d in r["dilimler"].values())
    assert toplam == 1                                  # yalnız funding'i bilinen işlem dilime girdi


def test_yon_ayrimi_zit_etkiyi_yedirmez():
    """Pozitif funding'de LONG öder, SHORT alır: birleşik sayı iki zıt etkiyi gizler, kırılım gösterir."""
    f = {"BTCUSDT": [(1000, 0.0008)]}                   # +8 bps -> çok pozitif
    closed = [_islem(side="LONG", net=-5.0) for _ in range(MIN_ORNEKLEM)]
    closed += [_islem(side="SHORT", net=+4.0) for _ in range(MIN_ORNEKLEM)]
    r = analiz(closed, f)
    d = r["dilimler"][">= +5 bps (çok pozitif)"]
    assert d["islem"] == 2 * MIN_ORNEKLEM
    assert d["yon"]["LONG"]["net_usdt"] == -5.0 * MIN_ORNEKLEM
    assert d["yon"]["SHORT"]["net_usdt"] == 4.0 * MIN_ORNEKLEM
    assert d["yon"]["LONG"]["durum"] == "RATED"


def test_dilim_sinirlari():
    """Sınır değerler doğru dilime düşer (alt sınır dahil)."""
    closed, f = [], {"S": []}
    for bps, bekle in ((-9.0, "<= -5 bps (çok negatif)"), (-5.0, "-5 .. -1 bps (negatif)"),
                       (-1.0, "-1 .. +1 bps (nötr)"), (0.0, "-1 .. +1 bps (nötr)"),
                       (1.0, "+1 .. +5 bps (pozitif)"), (5.0, ">= +5 bps (çok pozitif)")):
        sym = f"S{bps}"
        f[sym] = [(1000, bps / 10_000)]
        closed.append(_islem(sym=sym, net=1.0))
        r = analiz([_islem(sym=sym, net=1.0)], f)
        dolu = [k for k, v in r["dilimler"].items() if v["islem"] == 1]
        assert dolu == [bekle], (bps, dolu)


def test_ornelem_yetersizse_unrated_ve_esik_onerilmez():
    """20 işlemin altındaki dilim UNRATED; UNRATED dilim eşik adayı olamaz."""
    f = {"BTCUSDT": [(1000, 0.0008)]}
    r = analiz([_islem(side="LONG", net=-5.0) for _ in range(MIN_ORNEKLEM - 1)], f)
    d = r["dilimler"][">= +5 bps (çok pozitif)"]
    assert d["durum"] == "UNRATED" and "ORNEKLEM_YETERSIZ" in d["neden"]
    assert r["esik_notu"]["zararli_rated_dilimler"] == []
    assert "kanıt yok" in r["esik_notu"]["karar"]


def test_esik_onerilmez_yalniz_aday_bildirilir():
    """Zararlı RATED dilim bulunsa bile eşik DÖNDÜRÜLMEZ: kuralı kullanıcı koyar (ayarı yalnız o değiştirir)."""
    f = {"BTCUSDT": [(1000, 0.0008)]}
    r = analiz([_islem(side="LONG", net=-5.0) for _ in range(MIN_ORNEKLEM)] +
               [_islem(side="LONG", net=+1.0) for _ in range(5)], f)
    e = r["esik_notu"]
    assert len(e["zararli_rated_dilimler"]) == 1
    assert e["zararli_rated_dilimler"][0]["yon"] == "LONG"
    assert "kullanıcı belirler" in e["karar"]
    assert "SEBEP olduğunu göstermez" in e["uyari"]     # nedensellik iddiası yok
    assert not any(k in r for k in ("onerilen_esik", "esik_bps", "kural"))


def test_olculen_oran_araligi_bildirilir():
    """Hangi funding aralığı gerçekten görüldü: dilim boşsa 'ölçülmedi' ile 'sıfır' karışmasın."""
    f = {"A": [(1000, 0.0002)], "B": [(1000, -0.0003)]}
    r = analiz([_islem(sym="A"), _islem(sym="B")], f)
    o = r["olculen_oran"]
    assert o["en_dusuk_bps"] == -3.0 and o["en_yuksek_bps"] == 2.0
    assert analiz([], f)["olculen_oran"] is None
