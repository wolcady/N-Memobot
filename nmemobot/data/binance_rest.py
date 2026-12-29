"""Küçük, anahtarsız Binance USD-M REST istemcisi (yalnız herkese açık uçlar; urllib, standart kütüphane).

Nautilus'un istemcisinin vermediği uçlar için: 24 saatlik ticker (evren), sunucu saati (saat farkı),
premiumIndex (K1 fiyat farkı), open interest, funding geçmişi.  İmzalı uçlar yalnız DEMO (get_signed): kademeler, marjin türü/kaldıraç hizalama.
Ağırlık başlığı (X-MBX-USED-WEIGHT-1M) izlenir; sınırın %70'i aşılırsa istek bekletilir.
Hata durumunda istisna fırlatır; çağıran 'veri yok' olarak işler (uydurma değer yok).
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = {"MAINNET": "https://fapi.binance.com", "DEMO": "https://demo-fapi.binance.com"}
WEIGHT_LIMIT_1M = 2400
WEIGHT_SOFT = int(WEIGHT_LIMIT_1M * 0.7)
WEIGHT_YAZ_S = 10                                            # ağırlık dosyası en çok bu sıklıkta yazılır
# Binance ağırlıktan AYRI olarak dakikadaki ham istek sayısını da sınırlar (IP başına ~1200/dk) ve 418 bundan
# da gelir. 29.12.2026'da ölçüldü: panel ağırlığı %11 gösterirken IP 2 sa 40 dk yasaklandı — duvara ağırlıktan
# değil istek sayısından toslanmıştı ve bu hiç izlenmiyordu.
REQ_PER_MIN = 1200
REQ_SOFT = int(REQ_PER_MIN * 0.7)
# Nautilus olay döngüsünden (tek thread) çağrılan yollar için fren tavanı: bundan uzun beklemek gerekiyorsa
# UYUNMAZ, hata atılır ve çağıran yeni girişi reddeder. 29.12.2026: hız sınırı freni eklenince emir yolu
# 61 sn'ye kadar donabiliyordu; karar gecikmesi kabulü (P95 < 3 sn) buna dayanmaz. Kapanış ve koruma
# yolları bu çağrılardan geçmez, bu yüzden hızlı başarısızlık yalnız yeni girişi durdurur.
OLAY_DONGUSU_MAX_BEKLE_S = 2.0
# Yasak bittikten sonra bu kadar süre daha istek atılmaz. 28.12.2026: yasağın bitmesi beklendi (22:52), bot
# açıldı ve ilk isteğini attı — Binance yasağı 2 dakikadan 6557 saniyeye (1 sa 49 dk) UZATTI. Bitiş anı kesin
# değil (saat farkı, son isteklerin tahsili), bu yüzden kenarda beklenir: tek erken istek saatlere mal oluyor.
BAN_SONRASI_PAY_S = 60
CLOCK_MAX_OFFSET_MS = 1000      # imzalı istek: sapma bunu aşarsa gönderilmez (Binance recvWindow 10 sn)
CLOCK_CHECK_EVERY_S = 60


class RestError(RuntimeError):
    code: int | None = None


class BinanceRest:
    def __init__(self, environment: str = "MAINNET", timeout_s: float = 10.0, opener=None, clock=time.time,
                 sleep=time.sleep, data_dir=None):
        if environment not in BASE:
            raise ValueError(f"ortam {tuple(BASE)} olmalı")
        self.environment = environment
        self.base = BASE[environment]
        self.timeout_s = timeout_s
        self._open = opener or urllib.request.urlopen
        self._clock, self._sleep = clock, sleep
        self.data_dir = data_dir                 # 418/429 yasak durumunu parçalar arasında paylaşmak için (ops.)
        self._lock = threading.Lock()
        # 29.12.2026: _offset_ms/_offset_at ÖRNEK düzeyindeydi ve BinanceRest 10 ayrı yerde ayrı örnek olarak
        # kuruluyor; her örnek kendi saat kontrolünü yapıyordu, yani dakikada 10 ayrı /fapi/v1/time isteği.
        # Yasağı yiyen uç tam olarak /fapi/v1/time'dı. Ağırlıkta dün düzeltilen kusurun birebir aynısı;
        # sapma IP başına değil MAKİNE başına aynıdır, o yüzden taban adresi başına sınıf düzeyinde tutulur.

    def get_signed(self, path: str, api_key: str, api_secret: str, params: dict | None = None,
                   method: str = "GET", max_bekle: float | None = None):
        """İmzalı GET/POST (HMAC-SHA256).  Yalnız DEMO ortamında (exec ortamı kilitli); anahtar günlüğe yazılmaz.
        Binance hata gövdesindeki kod RestError.code'a konur (ör. -4046 'zaten bu marjin türü')."""
        import hashlib
        import hmac
        if self.environment != "DEMO":
            raise RestError("imzalı istek yalnız DEMO ortamında")
        # 29.12.2026 — KRİTİK: burada _ban_kontrol YOKTU. get() yasak boyunca istek göndermiyordu ama imzalı
        # istekler kontrolsüz çıkmaya devam ediyordu: hesap sorgusu, mutabakat, ve asıl ağır olan margin.py
        # (her sembol için symbolConfig + marginType + leverage; 35 sembollük evrende 100'ün üzerinde istek).
        # Erken istek yasağı UZATIYOR: 28/29 gecesi 2 dk -> 6557 sn ölçüldü, sebebi buydu. Yasak sırasında
        # imzalı istek de gönderilmez; kontrol imza hesabından ÖNCE, boşa HMAC yapılmasın diye.
        self._ban_kontrol(path)
        self._fren(max_bekle, path)                          # ağırlık + istek sayısı: imzalı yol da frenlenir
        self._check_clock(max_bekle)
        q = dict(params or {})
        q["timestamp"] = int(self._clock() * 1000)
        q["recvWindow"] = 10000
        qs = urllib.parse.urlencode(q)
        sig = hmac.new(api_secret.encode(), qs.encode(), hashlib.sha256).hexdigest()
        req = urllib.request.Request(f"{self.base}{path}?{qs}&signature={sig}", method=method,
                                     headers={"User-Agent": "N-Memobot/0", "X-MBX-APIKEY": api_key})
        try:
            with self._open(req, timeout=self.timeout_s) as r:
                body = r.read()
                # 29.12.2026: imzalı yanıtın ağırlık başlığı HİÇ okunmuyordu, yalnız get() okuyordu. Yani imzalı
                # trafik (kademeler, margin kurulumu, hesap) ağırlık sayacına görünmez haldeydi: panel 257/2400
                # (%11) gösterirken gerçek kullanım çok daha yüksekti ve duvara aynı körlükle toslandı.
                self._kayit_at(r, path)
            return json.loads(body)
        except urllib.error.HTTPError as e:
            if e.code in (418, 429):
                self._ban_kaydet(e, path)
            code = None
            try:
                code = int(json.loads(e.read() or b"{}").get("code"))
            except (ValueError, TypeError, AttributeError, OSError):
                pass
            err = RestError(f"{path}: HTTP {e.code}" + (f" ({code})" if code is not None else ""))
            err.code = code
            raise err from e
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            raise RestError(f"{path}: {type(e).__name__}") from e

    # ---- 418/429: IP yasağı (28.12.2026'da yaşandı)
    # Binance 429'u yok sayıp istek atmaya devam eden IP'yi 418 ile otomatik banlar; ban tekrar edenlerde 2 dakikadan
    # 3 güne kadar UZAR ve yanıttaki Retry-After başlığı kalan süreyi saniye olarak verir. Eskiden bu kodlar hiç özel
    # ele alınmıyordu: hata "HTTP 418" olarak dönüyor, çağıran taraf tekrar deniyordu ve bot kendi banını uzatıyordu.
    # Ban süresi dosyaya da yazılır, çünkü parçalar ayrı süreçlerdir ve her biri aynı IP'yi kullanır.
    _ban_until: float = 0.0
    # Ağırlık SINIF düzeyinde, taban adresi (ortam) başına: {base: (ağırlık, okunma_anı)}.
    # 28.12.2026: örnek değişkeniydi ve BinanceRest 10 ayrı yerde ayrı örnek olarak kuruluyor (market_ctx,
    # market_data, execution, api, backtest...). Binance aynı IP'ye aynı toplamı döndürür, ama her örnek yalnız
    # KENDİ son isteğinden sonra güncelleniyordu: biri ağırlığı 2000'e çıkardığında diğeri hâlâ eski düşük değeri
    # biliyor ve beklemeden istek atıyordu. Sonuç: 429 → 418 → IP yasağı (o gün 22:52'ye kadar).
    _weight: dict = {}
    # Son 60 sn'deki istek zamanları, taban adresi (ortam) başına: {base: [zaman, ...]}. _weight_lock altında.
    _req_times: dict = {}
    # Saat sapması, taban adresi başına: {base: (sapma_ms | None, olcum_ani)}
    _offset: dict = {}
    # Süreç genelinde yasak/ağırlık dosyalarının yeri (varsayilan_data_dir ile kurulur).
    _varsayilan_data_dir: str | None = None
    _weight_lock = threading.Lock()
    _weight_yaz_at: float = 0.0

    @classmethod
    def varsayilan_data_dir(cls, d: str | None) -> None:
        """Süreç genelinde yasak/ağırlık dosyalarının yeri. Süreç başında bir kez çağrılır.

        29.12.2026 — niçin: `BinanceRest` sekiz ayrı yerde `data_dir` VERİLMEDEN kuruluyordu
        (`backtest.py`, `api.py`, `market_extras.py`, `__main__.py` ve emir yolunda `core.py`'nin üç yeri).
        `data_dir` yoksa `_ban_dosyasi()` None dönüyor, yani o örnek paylaşılan yasak kaydını ne okuyabiliyor
        ne yazabiliyor. Süreçler arası tek kanal o dosyadır (parçalar ayrı süreçtir), dolayısıyla böyle bir
        örnek yasak sürerken istek göndermeye devam ediyordu — **ve erken istek yasağı UZATIYOR**.

        Ölçülen vaka: 21:12'de VAL koşusu (ayrı süreç, `data_dir` yok) yasak sürerken `/fapi/v1/exchangeInfo`
        gönderdi, 418 yedi ve bunu kaydedemedi bile. Aynı körlük emir yolunda da vardı: margin kurulumu,
        borsa fiyatı ve kademeler.
        """
        cls._varsayilan_data_dir = d

    def _ban_dosyasi(self):
        d = getattr(self, "data_dir", None) or type(self)._varsayilan_data_dir
        return (Path(d) / "control" / "binance_ban.json") if d else None

    def _kayit_at(self, r, path: str) -> None:
        """Başarılı yanıt: ağırlık başlığını oku, istek sayısını say, bayat yasak kaydını temizle.

        29.12.2026 — hem get() hem get_signed() buradan geçer. Eskiden yalnız get() ağırlığı okuyordu.
        """
        self._istek_say()                                    # SIRA önemli: ağırlık dosyası istek sayısını da
        w = r.headers.get("X-MBX-USED-WEIGHT-1M") if getattr(r, "headers", None) else None
        if w is not None:                                    # yazıyor, o yüzden sayım ondan önce gelmeli
            try:
                wi = int(w)
            except ValueError:
                wi = None
            if wi is not None:
                with type(self)._weight_lock:
                    type(self)._weight[self.base] = (wi, self._clock())
                self._weight_yaz(wi)
        self._ban_bitti()

    def _istek_say(self) -> int:
        """Son 60 sn'de bu IP'den giden istek SAYISI (ortam/taban adresi başına, sınıf düzeyinde).

        29.12.2026 — niçin eklendi: Binance ağırlıktan AYRI olarak dakikadaki ham istek sayısını da sınırlar
        (IP başına ~1200/dk) ve 418 bundan da gelir. Bu hiç izlenmiyordu. Ölçülen vaka: panel ağırlığı
        257/2400 (%11) gösterirken IP 2 saat 40 dakika yasaklandı — yani duvara ağırlıktan değil, istek
        sayısından tosladık ve gösterge o yüzden sakin görünüyordu. Açılışta margin.py tek başına sembol
        başına 3 imzalı istek gönderebiliyor (35 sembol = 105+).

        Döner: pencereye eklendikten sonraki sayı.
        """
        simdi = self._clock()
        with type(self)._weight_lock:                        # aynı kilit: iki sayaç birlikte tutarlı kalsın
            q = type(self)._req_times.setdefault(self.base, [])
            kesim = simdi - 60.0
            if q and q[0] < kesim:
                type(self)._req_times[self.base] = q = [t for t in q if t >= kesim]
            q.append(simdi)
            return len(q)

    def req_state(self) -> dict:
        """Panel/rapor için istek sayısı durumu. Hiç istek yoksa sıfır değil, 'veri yok' döner."""
        with type(self)._weight_lock:
            q = type(self)._req_times.get(self.base)
            n = len([t for t in q if t >= self._clock() - 60.0]) if q else None
        if n is None:
            return {"durum": "VERI_YOK", "sayi": None, "sinir": REQ_PER_MIN, "oran": None}
        return {"durum": "OLCULDU", "sayi": n, "sinir": REQ_PER_MIN,
                "oran": round(n / REQ_PER_MIN, 3), "esik_asildi": n >= REQ_SOFT}

    def _ban_kaydet(self, e, path: str) -> None:
        ra = None
        try:
            v = (e.headers or {}).get("Retry-After")
            ra = int(v) if v not in (None, "") else None        # boş/0 "süre bilinmiyor" demek, 0 saniye değil
            if ra is not None and ra <= 0:
                ra = None
        except (TypeError, ValueError):
            ra = None
        # Retry-After yoksa süre UYDURULMAZ: en kısa bilinen ban (2 dk) varsayılır ve bunun bir alt sınır olduğu yazılır.
        sn = ra if ra and ra > 0 else 120
        type(self)._ban_until = max(type(self)._ban_until, self._clock() + sn)
        f = self._ban_dosyasi()
        if f is not None:
            try:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps({"until_ms": int(type(self)._ban_until * 1000), "http": e.code,
                                         "retry_after_s": ra, "varsayilan_mi": ra is None, "path": path,
                                         # 29.12.2026: yazılma anı eklendi. Yoksa "bu kayıt ne zaman kondu" sorusu
                                         # yanıtlanamıyor ve yasağın sebebi tahmine kalıyor (bir kez yaşandı).
                                         "yazildi_ms": int(self._clock() * 1000),
                                         "not": "Binance IP yasağı; süre Retry-After'dan, yoksa en kısa ban (120 sn) "
                                                "alt sınır olarak varsayıldı"}, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass

    def _ban_bitti(self) -> None:
        """Başarılı yanıt geldi: bu IP şu an yasaklı DEĞİL, yani bayat kayıt silinir.

        29.12.2026 — niçin: `_ban_until` yalnız `max()` ile büyüyordu ve kaydı silen hiçbir yol yoktu. Yasak
        gerçekten bitse bile dosya `until_ms`'i taşımaya devam ediyor; bekçi ve panel onu okuyup "yasak sürüyor"
        diyor. Ölçülen sonuç: veri akarken (99 bin kotasyon, evren GÜNCEL, 35 sembol abone) panel "istek
        gönderilmiyor, evren taranamıyor" yazıyordu — ikisi aynı anda doğru olamaz. Daha kötüsü, yeni bir süreç
        açılışta dosyayı okuyup bayat yasağı ÜSTLENİYOR (`_ban_kontrol` max alıyor), yani bot kendini saatlerce
        kilitleyebiliyordu.

        Yalnız SÜRESİ GEÇMİŞ kayıt silinir. Gelecek tarihli kayda dokunulmaz: parçalar ayrı süreçlerdir ve biri
        yasağı yeni görmüş olabilirken diğerinin uçuştaki isteği 200 dönebilir; o yasağı silmek erken istek
        demek olurdu ve erken istek yasağı uzatıyor (dün gece 2 dk -> 6557 sn ölçüldü).
        """
        if type(self)._ban_until > self._clock():
            return                                           # bu süreç hâlâ yasaklı sayıyor: dokunma
        type(self)._ban_until = 0.0
        f = self._ban_dosyasi()
        if f is None or not f.exists():
            return
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            until = d.get("until_ms") if isinstance(d, dict) else None
            if isinstance(until, (int, float)) and not isinstance(until, bool) and until / 1000.0 > self._clock():
                return                                       # başka bir parça yasağı yeni yazmış: bırak
        except (OSError, ValueError, TypeError, AttributeError):
            pass                                             # okunamayan kayıt zaten güvenilmez: silinir
        try:
            f.unlink()
        except OSError:
            pass

    def _ban_kontrol(self, path: str) -> None:
        f = self._ban_dosyasi()
        if f is not None and type(self)._ban_until <= self._clock():
            try:                                             # başka bir parça banı görmüş olabilir
                type(self)._ban_until = max(type(self)._ban_until,
                                            json.loads(f.read_text(encoding="utf-8")).get("until_ms", 0) / 1000)
            except (OSError, ValueError, TypeError, AttributeError):
                pass
        kalan = type(self)._ban_until + BAN_SONRASI_PAY_S - self._clock()
        if kalan > 0:
            yasak = type(self)._ban_until - self._clock()
            if yasak > 0:
                raise RestError(f"{path}: Binance IP yasağı sürüyor ({int(yasak)} sn kaldı); istek gönderilmedi")
            raise RestError(f"{path}: Binance IP yasağı yeni bitti, {int(kalan)} sn daha beklenecek "
                            f"(erken istek yasağı uzatıyor); istek gönderilmedi")

    def _check_clock(self, max_bekle: float | None = None) -> None:
        """İmzalı istekten önce saat sapması: ölçülebiliyorsa ve sınırı aşıyorsa istek gönderilmez (uydurma yok).
        Ölçülemiyorsa engelleme yapılmaz; sapma bilgisi yok sayılır."""
        now = self._clock()
        sapma, olculdu = type(self)._offset.get(self.base, (None, 0.0))
        if now - olculdu >= CLOCK_CHECK_EVERY_S:
            type(self)._offset[self.base] = (sapma, now)      # önce işaretle: eşzamanlı çağrılar aynı anda ölçmesin
            try:
                # 29.12.2026: ölçüm /fapi/v1/time isteği atar, yani frene takılıp uyuyabilir. Olay
                # döngüsünden gelen çağrıda (max_bekle dolu) beklemek yerine ölçümden VAZGEÇİLİR; sapma
                # None kalır ve engelleme yapılmaz — "ölçülemiyorsa engelleme yok" kuralının aynısı.
                sapma = measure_clock_offset_ms(self, samples=1, clock=self._clock,
                                                max_bekle=max_bekle)["offset_ms"]
            except (RestError, KeyError, TypeError):
                sapma = None
            type(self)._offset[self.base] = (sapma, now)
        if sapma is not None and abs(sapma) > CLOCK_MAX_OFFSET_MS:
            raise RestError(f"saat sapması {sapma:.0f} ms (>{CLOCK_MAX_OFFSET_MS}): imzalı istek gönderilmedi")

    @property
    def used_weight(self) -> int:
        """Bu ortam için Binance'in bildirdiği son 1 dakikalık ağırlık (60 sn'den eskiyse 0)."""
        w, at = type(self)._weight.get(self.base, (0, 0.0))
        return w if self._clock() - at < 60 else 0

    def weight_state(self) -> dict:
        """Panel/rapor için: ağırlık, sınır, oran, okunma yaşı. Hiç okunmadıysa UNRATED — sıfır sayılmaz."""
        w, at = type(self)._weight.get(self.base, (None, 0.0))
        if w is None:
            return {"durum": "UNRATED", "neden": "ağırlık başlığı henüz okunmadı", "limit": WEIGHT_LIMIT_1M,
                    "soft": WEIGHT_SOFT, "base": self.base}
        yas = self._clock() - at
        return {"durum": "RATED", "weight": w, "limit": WEIGHT_LIMIT_1M, "soft": WEIGHT_SOFT,
                "oran": round(w / WEIGHT_LIMIT_1M, 3), "yas_s": round(yas, 1),
                "gecerli": yas < 60, "base": self.base}

    def _fren(self, max_bekle: float | None = None, path: str = "") -> None:
        """İstek göndermeden önce iki sınıra da bak: ağırlık ve istek SAYISI. Eşiği aşan varsa pencere dolana
        kadar beklenir.

        29.12.2026: eskiden yalnız ağırlık frenliyordu. İstek sayısı hiç sayılmadığı için fren de yoktu ve
        açılış patlaması (margin.py: sembol başına 3 imzalı istek) sınırı sessizce aşıyordu. Uyku kilit
        DIŞINDA: diğer parçalar da sayaçları okuyabilsin.

        ``max_bekle``: gereken bekleme bundan uzunsa UYUNMAZ, ``RestError`` atılır. Olay döngüsünden çağrılan
        yollar (emir öncesi ``_ensure_margin``) için zorunlu: fren 61 sn uyursa bot o süre boyunca hiçbir şey
        yapamaz ve karar gecikmesi kabulü (P95 < 3 sn) çöker. Hızlı başarısızlık burada doğru davranış —
        çağıran tarafta sonuç "yeni girişi reddet" olur, kapanış ve koruma yollarını etkilemez. ``None``
        (varsayılan) arka plan/toplu işler içindir; orada beklemek doğru geri basınçtır.
        """
        with type(self)._weight_lock:
            simdi = self._clock()
            w, at = type(self)._weight.get(self.base, (0, 0.0))
            gecen = simdi - at
            bekle = max(0.0, 61 - gecen) if (w >= WEIGHT_SOFT and gecen < 60) else 0.0
            q = type(self)._req_times.get(self.base) or []
            pencere = [t for t in q if t >= simdi - 60.0]
            if len(pencere) >= REQ_SOFT:
                # en eski istek pencereden çıkana kadar bekle (tümünü beklemek gereksiz)
                bekle = max(bekle, 61 - (simdi - pencere[0]))
        if bekle <= 0:
            return
        if max_bekle is not None and bekle > max_bekle:
            raise RestError(f"{path or 'istek'}: hız sınırına yaklaşıldı, {bekle:.1f} sn beklemek gerekiyor "
                            f"(izin verilen {max_bekle:.1f} sn); istek gönderilmedi")
        self._sleep(bekle)

    def get(self, path: str, params: dict | None = None, max_bekle: float | None = None):
        self._ban_kontrol(path)                              # 418/429: ban bitene kadar İSTEK ATILMAZ
        self._fren(max_bekle, path)
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, headers={"User-Agent": "N-Memobot/0 (+public data)"})
        try:
            with self._open(req, timeout=self.timeout_s) as r:
                body = r.read()
                self._kayit_at(r, path)
        except urllib.error.HTTPError as e:
            if e.code in (418, 429):
                self._ban_kaydet(e, path)
            raise RestError(f"{path}: HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise RestError(f"{path}: {type(e).__name__}: {e}") from e
        try:
            return json.loads(body)
        except ValueError as e:
            raise RestError(f"{path}: JSON değil") from e

    def _weight_yaz(self, w: int) -> None:
        """Ağırlığı data/control/binance_weight.json'a yazar (en çok WEIGHT_YAZ_S'de bir; data_dir yoksa atlanır).

        Panel bunu okur: 28.12.2026'ya kadar ağırlık hiçbir yerde görünmüyordu, bu yüzden aynı duvara toslandı.
        """
        kok = self.data_dir or type(self)._varsayilan_data_dir
        if kok is None:
            return
        rs = self.req_state()
        asildi = w >= WEIGHT_SOFT or bool(rs.get("esik_asildi"))
        if self._clock() - type(self)._weight_yaz_at < WEIGHT_YAZ_S and not asildi:
            return                                           # iki eşikten biri aşılınca yaş bakılmaz: hemen yaz
        type(self)._weight_yaz_at = self._clock()
        try:
            d = Path(kok) / "control"
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / "binance_weight.tmp"
            tmp.write_text(json.dumps({"base": self.base, "weight": w, "limit": WEIGHT_LIMIT_1M,
                                       "soft": WEIGHT_SOFT, "oran": round(w / WEIGHT_LIMIT_1M, 3),
                                       # 29.12.2026: istek SAYISI da yazılır. Ağırlık %11'deyken IP 2 sa 40 dk
                                       # yasaklandı: duvara istek sayısından toslanmıştı ve panel bunu
                                       # göstermediği için gösterge sakin görünüyordu.
                                       "istek": rs,
                                       "at_ms": int(time.time() * 1000)}, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, d / "binance_weight.json")
        except OSError:
            pass                                             # ağırlık yazamamak isteği engellemez

    # ------------------------------------------------------------------ uçlar
    def exchange_info(self) -> dict:
        return self.get("/fapi/v1/exchangeInfo")

    def open_interest_hist(self, symbol: str, period: str = "15m", limit: int = 500, end_ms: int | None = None) -> list:
        """/futures/data/openInterestHist: sumOpenInterest, 15m hizalı zaman damgaları (son 30 gün)."""
        p = {"symbol": symbol, "period": period, "limit": limit}
        if end_ms:
            p["endTime"] = end_ms
        return self.get("/futures/data/openInterestHist", p)

    def tickers_24h(self) -> list:
        return self.get("/fapi/v1/ticker/24hr")

    def server_time_ms(self, max_bekle: float | None = None) -> int:
        return int(self.get("/fapi/v1/time", max_bekle=max_bekle)["serverTime"])

    def premium_index_all(self) -> list:
        return self.get("/fapi/v1/premiumIndex")

    def open_interest(self, symbol: str) -> dict:
        return self.get("/fapi/v1/openInterest", {"symbol": symbol})

    def funding_history(self, symbol: str, limit: int = 100, start_ms: int | None = None, end_ms: int | None = None) -> list:
        p = {"symbol": symbol, "limit": limit}
        if start_ms:
            p["startTime"] = start_ms
        if end_ms:
            p["endTime"] = end_ms
        return self.get("/fapi/v1/fundingRate", p)


def parse_leverage_brackets(resp) -> dict:
    """GET /fapi/v1/leverageBracket -> {"SEMBOL": [{"notional_cap", "mmr", "maint_amount"}]} (Risk biçimi).
    Bozuk satır atlanır; kademesi olmayan sembol hiç yazılmaz (sıfır sayılmaz)."""
    out = {}
    for row in resp if isinstance(resp, list) else []:
        try:
            br = [{"notional_cap": float(b["notionalCap"]), "mmr": float(b["maintMarginRatio"]),
                   "maint_amount": float(b.get("cum", 0))} for b in row["brackets"]]
        except (KeyError, TypeError, ValueError):
            continue
        if br:
            out[row["symbol"]] = sorted(br, key=lambda b: b["notional_cap"])
    return out


def measure_clock_offset_ms(rest: BinanceRest, samples: int = 3, clock=time.time,
                            max_bekle: float | None = None) -> dict:
    """Sunucu saati - yerel saat (ms), en düşük gidiş-dönüşlü örnekten (NTP benzeri orta nokta).
    Pozitif = yerel saat Binance'in GERİSİNDE."""
    best = None
    for _ in range(samples):
        t0 = clock()
        srv = rest.server_time_ms(max_bekle=max_bekle)
        t1 = clock()
        rtt = (t1 - t0) * 1000
        off = srv - (t0 + t1) / 2 * 1000
        if best is None or rtt < best["rtt_ms"]:
            best = {"offset_ms": round(off, 1), "rtt_ms": round(rtt, 1)}
    return best
