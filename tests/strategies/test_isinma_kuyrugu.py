"""Isınma istekleri: ağırlık bilinçli parçalama ve tempo.

30.12.2026 — ÖLÇÜLEN VAKA. Binance 29/30 Aralık'ta IP'yi birkaç kez yasakladı; sebep parçanın kendi
günlüğündeydi::

    'Way too many requests; IP(...) banned until ...'
    'request: bars OPUSDT-PERP.BINANCE-4-HOUR-LAST-EXTERNAL'

Açılıştaki geçmiş mum seli. `data/market_data.py` bunu zaten bütçelemişti (``warmup_bars: [499, 499, 499]``,
``warmup_requests_per_s: 8``; ayar dosyasındaki yorum bile "499 = istek ağırlığı 2" diyor) ama strateji ana
makineleri o disipline uymuyordu: ``host.py`` ve ``group_host.py`` 35 sembolü tek döngüde, kuyruksuz,
``limit=min(1500, n)`` ile istiyordu; ``s11_host`` ise kuyruk kullanıyordu ama ``limit`` hiç vermiyordu.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from nmemobot.strategies.isinma import (KLINES_AGIRLIK, PARCA, IsinmaKuyrugu, agirlik, parca_sayisi,
                                        parcala)

T0 = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------- ağırlık
@pytest.mark.parametrize("limit,beklenen", [(1, 1), (100, 1), (101, 2), (499, 2), (500, 2),
                                            (501, 5), (1000, 5), (1001, 10), (1500, 10)])
def test_klines_agirlik_kademeleri(limit, beklenen):
    """Binance kademeleri: ≤100→1, ≤500→2, ≤1000→5, >1000→10."""
    assert agirlik(limit) == beklenen


def test_parca_boyu_en_iyi_oranda():
    """499 bilinçli: 500'de ağırlık 2'den 5'e sıçrıyor, yani mum/ağırlık oranı 499'da en iyi."""
    assert PARCA == 499
    assert agirlik(PARCA) == 2
    assert agirlik(PARCA + 1) == 2 and agirlik(PARCA + 2) == 5     # 500 hâlâ 2, 501 sıçrıyor
    assert PARCA / agirlik(PARCA) > 1500 / agirlik(1500)           # tek büyük istekten verimli


def test_parcalamak_tek_buyuk_istekten_ucuz():
    """ASIL KAZANÇ: 1200 mum tek istekte 10 ağırlık, üç parçada 6."""
    toplam = sum(agirlik(p[3]) for p in parcala("bt", T0, 1200, 15))
    assert toplam == 6 < agirlik(1200) == 10


# ---------------------------------------------------------------- parçalama
def test_parcalar_tum_mumlari_kapsar():
    p = parcala("bt", T0, 1200, 15)
    assert sum(x[3] for x in p) == 1200
    assert parca_sayisi(1200) == len(p) == 3


def test_parcalar_en_yeniden_en_eskiye():
    """Isınma yarıda kalsa bile elde en taze veri olsun."""
    p = parcala("bt", T0, 1200, 15)
    assert p[0][2] == T0, "ilk parça en yeni olmalı"
    assert p[0][1] > p[1][1] > p[2][1], "sonraki parçalar geriye gitmeli"


def test_parcalar_bitisik_bosluk_birakmaz():
    """Bir parçanın başlangıcı bir sonrakinin bitişi: veri kaybı olmamalı."""
    p = parcala("bt", T0, 1200, 15)
    for onceki, sonraki in zip(p, p[1:]):
        assert onceki[1] == sonraki[2]


def test_zaman_araligi_periyoda_gore():
    p = parcala("bt", T0, 499, 60)                              # 1 saatlik barlar
    assert p[0][2] - p[0][1] == timedelta(hours=499)
    p = parcala("bt", T0, 499, 1)                               # 1 dakikalık barlar
    assert p[0][2] - p[0][1] == timedelta(minutes=499)


def test_tek_parcaya_sigan_bolunmez():
    p = parcala("bt", T0, 300, 15)
    assert len(p) == 1 and p[0][3] == 300 and agirlik(p[0][3]) == 2


@pytest.mark.parametrize("n", [0, -5])
def test_sifir_veya_negatif_istek_uretmez(n):
    assert parcala("bt", T0, n, 15) == []


# ---------------------------------------------------------------- kuyruk ve tempo
def test_kuyruk_tempoyla_bosalir():
    """ASIL KUSUR: 35 sembol tek döngüde fırlatılıyordu. Artık tempoya bağlı."""
    k = IsinmaKuyrugu(tempo=5)
    for i in range(10):
        k.ekle(f"bt{i}", T0, 499, 15)
    assert len(k) == 10
    gonderilen = []
    assert k.bosalt(lambda *a: gonderilen.append(a)) == 5
    assert len(k) == 5, "bir turda yalnız tempo kadar gitmeli"
    k.bosalt(lambda *a: gonderilen.append(a))
    assert len(k) == 0


def test_bosalt_request_bars_imzasiyla_cagirir():
    k = IsinmaKuyrugu(tempo=1)
    k.ekle("bt", T0, 499, 15)
    cagri = []
    k.bosalt(lambda bt, bas, son, lim: cagri.append((bt, bas, son, lim)))
    assert len(cagri) == 1
    bt, bas, son, lim = cagri[0]
    assert bt == "bt" and son == T0 and lim == 499 and bas == T0 - timedelta(minutes=15 * 499)


def test_bos_kuyruk_bosaltmak_zararsiz():
    k = IsinmaKuyrugu(tempo=5)
    assert k.bosalt(lambda *a: None) == 0


def test_sayaclar_tutuluyor():
    """Günlüğe 'ısınma tamam: N istek, M ağırlık' yazılabilsin."""
    k = IsinmaKuyrugu(tempo=10)
    k.ekle("bt", T0, 1200, 15)                                   # 3 parça: 499+499+202
    assert k.bekleyen_agirlik() == 6
    k.bosalt(lambda *a: None)
    assert k.gonderilen == 3 and k.harcanan_agirlik == 6


def test_bekleyen_agirlik_bosalinca_sifirlanir():
    k = IsinmaKuyrugu(tempo=10)
    k.ekle("bt", T0, 1200, 15)
    k.bosalt(lambda *a: None)
    assert k.bekleyen_agirlik() == 0


def test_tempo_en_az_bir():
    """0 ya da negatif tempo kuyruğu sonsuza kilitlerdi."""
    assert IsinmaKuyrugu(tempo=0).tempo == 1
    assert IsinmaKuyrugu(tempo=-3).tempo == 1


def test_dakikalik_butce_sinir_altinda():
    """Tempo 5 x ağırlık 2 x 60 sn = 600/dk. market_data ~960 kullanıyor; sınır 2400."""
    k = IsinmaKuyrugu(tempo=5)
    for i in range(5):
        k.ekle(f"bt{i}", T0, PARCA, 15)
    k.bosalt(lambda *a: None)
    assert k.harcanan_agirlik * 60 == 600 < 2400


def test_temizle():
    k = IsinmaKuyrugu()
    k.ekle("bt", T0, 1200, 15)
    k.temizle()
    assert len(k) == 0 and k.bekleyen_agirlik() == 0


def test_agirlik_tablosu_artan():
    """Tablo bozulursa agirlik() yanlış kademe döndürür."""
    tavanlar = [t for t, _ in KLINES_AGIRLIK]
    agirliklar = [w for _, w in KLINES_AGIRLIK]
    assert tavanlar == sorted(tavanlar) and agirliklar == sorted(agirliklar)
