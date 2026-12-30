"""Isınma (geçmiş mum) isteklerini ağırlık bilinciyle parçalar ve tempoya bağlar.

30.12.2026 — niçin var. Binance 29/30 Aralık'ta IP'yi birkaç kez yasakladı ve sebebi parçanın kendi
günlüğünde yazıyordu::

    'Way too many requests; IP(...) banned until ...'
    'request: bars ICPUSDT-PERP.BINANCE-1-MINUTE-LAST-EXTERNAL'
    'request: bars OPUSDT-PERP.BINANCE-4-HOUR-LAST-EXTERNAL'

Yani yasağı yiyen şey açılıştaki geçmiş mum selidir. `data/market_data.py` bunu zaten dikkatle
bütçelemişti (``warmup_bars: [499, 499, 499]``, ``warmup_requests_per_s: 8`` — ayar dosyasındaki yorum bile
"499 = istek ağırlığı 2" diyor), ama strateji ana makineleri o disipline hiç uymuyordu:

* ``strategies/host.py`` sembol başına tek istek atıyordu, **kuyruksuz**, ``limit=min(1500, n)`` ile.
* ``strategies/group_host.py`` aynı şekilde.

İki ayrı sorun birden:

**1. Ağırlık körlüğü.** Binance'de ``klines`` ağırlığı ``limit``e göre kademeli: ≤100 → 1, ≤500 → 2,
≤1000 → 5, >1000 → **10**. ``limit=1500`` isteyen tek çağrı 10 ağırlık yiyor. Oysa aynı mumları 499'luk
parçalara bölmek hem daha ucuz hem tempoya uygun: 1200 mum tek istekte 10 ağırlık, üç parçada (499+499+202)
toplam **6**. Çok mum isteyen 4 saatlik stratejiler tavana vuruyordu (``need_15m()`` binleri bulabiliyor).

**2. Tempo yokluğu.** 35 sembol açılışta tek döngüde fırlatılıyordu, yani saniyeler içinde yüzlerce ağırlık.

Bu modül ikisini de çözer: istekler 499'luk parçalara bölünür (ağırlık 2) ve kuyruktan sabit tempoyla
boşaltılır. `market_data` ile `s11_host` kendi kuyruklarını kullanmaya devam ediyor (ikisi de çalışıyor ve
bütçelenmiş); buraya taşımak sonraki iş, bu modül onların desenini tekrar etmek yerine paylaşıyor.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta

__all__ = ["PARCA", "agirlik", "parca_sayisi", "parcala", "IsinmaKuyrugu"]

# Binance /fapi/v1/klines ağırlık kademeleri: (limit tavanı, ağırlık)
KLINES_AGIRLIK: tuple[tuple[int, int], ...] = ((100, 1), (500, 2), (1000, 5), (1500, 10))

# Parça boyu: 499 bilinçli. 500'de ağırlık 2'den 5'e sıçrıyor, yani 499 mum/ağırlık oranının en iyi olduğu
# yer (249,5 mum/ağırlık; 1500'lük istekte 150). config.yaml'daki warmup_bars da aynı sebeple 499.
PARCA = 499

# Saniyede kaç ısınma isteği. 5 x 2 ağırlık x 60 = dakikada 600. market_data zaten ~960 kullanıyor
# (warmup_requests_per_s: 8), toplam ~1560; sınır 2400, geri kalan canlı akış ve emir yoluna kalıyor.
VARSAYILAN_TEMPO = 5


def agirlik(limit: int) -> int:
    """Verilen ``limit`` için Binance klines ağırlığı."""
    for tavan, w in KLINES_AGIRLIK:
        if limit <= tavan:
            return w
    return KLINES_AGIRLIK[-1][1]


def parca_sayisi(n: int) -> int:
    """``n`` mum kaç parçaya bölünür."""
    return max(1, -(-int(n) // PARCA))                       # yukarı yuvarlamalı bölme


def parcala(bar_type, bitis: datetime, n: int, tf_dk: int) -> list[tuple]:
    """``bitis``ten geriye ``n`` mumu 499'luk parçalara böler: ``[(bar_type, start, end, limit), ...]``.

    En yeniden en eskiye sıralı: ısınma yarıda kalsa bile elde en taze veri olsun.
    """
    n = int(n)
    if n <= 0:
        return []
    out, kalan, son = [], n, bitis
    while kalan > 0:
        adet = min(PARCA, kalan)
        bas = son - timedelta(minutes=tf_dk * adet)
        out.append((bar_type, bas, son, adet))
        son, kalan = bas, kalan - adet
    return out


class IsinmaKuyrugu:
    """Ağırlık bilinçli ısınma kuyruğu: ekle, sonra sabit tempoyla boşalt.

    Kuyruk ``(bar_type, start, end, limit)`` dörtlüleri tutar. Parçalar **en yeniden en eskiye** sıralanır:
    strateji en taze mumları önce alsın, ısınma yarıda kalsa bile elindeki veri güncel olsun.
    """

    def __init__(self, tempo: int = VARSAYILAN_TEMPO):
        self.tempo = max(1, int(tempo))
        self._q: deque = deque()
        self.gonderilen = 0
        self.harcanan_agirlik = 0

    def __len__(self) -> int:
        return len(self._q)

    def ekle(self, bar_type, bitis: datetime, n: int, tf_dk: int) -> int:
        """``bitis``ten geriye ``n`` mumluk ısınmayı parçalara bölüp kuyruğa koyar. Parça sayısını döner.

        ``tf_dk`` bar'ın dakika cinsinden periyodu (15m için 15, 1h için 60): parçaların zaman aralığı
        bundan hesaplanır.
        """
        parcalar = parcala(bar_type, bitis, n, tf_dk)
        self._q.extend(parcalar)
        return len(parcalar)

    def bekleyen_agirlik(self) -> int:
        """Kuyrukta duran isteklerin toplam ağırlığı — panelde/raporda bütçe görünür olsun diye."""
        return sum(agirlik(lim) for _, _, _, lim in self._q)

    def bosalt(self, istek_gonder, adet: int | None = None) -> int:
        """En çok ``adet`` (varsayılan: tempo) isteği gönderir. Gönderilen sayısını döner.

        ``istek_gonder(bar_type, start, end, limit)`` çağrılır — Actor'ün ``request_bars``ı.
        """
        n = self.tempo if adet is None else max(0, int(adet))
        yollanan = 0
        for _ in range(n):
            if not self._q:
                break
            bt, bas, son, lim = self._q.popleft()
            istek_gonder(bt, bas, son, lim)
            self.gonderilen += 1
            self.harcanan_agirlik += agirlik(lim)
            yollanan += 1
        return yollanan

    def temizle(self) -> None:
        self._q.clear()
