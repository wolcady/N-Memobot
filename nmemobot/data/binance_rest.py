"""Küçük, anahtarsız Binance USD-M REST istemcisi (yalnız herkese açık uçlar; urllib, standart kütüphane).

Nautilus'un istemcisinin vermediği uçlar için: 24 saatlik ticker (evren), sunucu saati (saat farkı),
premiumIndex (K1 fiyat farkı), open interest, funding geçmişi.  İmzalı uçlar yalnız DEMO (get_signed): kademeler, marjin türü/kaldıraç hizalama.
Ağırlık başlığı (X-MBX-USED-WEIGHT-1M) izlenir; sınırın %70'i aşılırsa istek bekletilir.
Hata durumunda istisna fırlatır; çağıran 'veri yok' olarak işler (uydurma değer yok).
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = {"MAINNET": "https://fapi.binance.com", "DEMO": "https://demo-fapi.binance.com"}
WEIGHT_LIMIT_1M = 2400
WEIGHT_SOFT = int(WEIGHT_LIMIT_1M * 0.7)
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
        self.used_weight = 0
        self._weight_at = 0.0
        self._offset_ms: float | None = None     # sunucu - yerel saat; WSL2'de uyku/kayma sonrası imzalı istek bozulur
        self._offset_at = 0.0

    def get_signed(self, path: str, api_key: str, api_secret: str, params: dict | None = None, method: str = "GET"):
        """İmzalı GET/POST (HMAC-SHA256).  Yalnız DEMO ortamında (exec ortamı kilitli); anahtar günlüğe yazılmaz.
        Binance hata gövdesindeki kod RestError.code'a konur (ör. -4046 'zaten bu marjin türü')."""
        import hashlib
        import hmac
        if self.environment != "DEMO":
            raise RestError("imzalı istek yalnız DEMO ortamında")
        self._check_clock()
        q = dict(params or {})
        q["timestamp"] = int(self._clock() * 1000)
        q["recvWindow"] = 10000
        qs = urllib.parse.urlencode(q)
        sig = hmac.new(api_secret.encode(), qs.encode(), hashlib.sha256).hexdigest()
        req = urllib.request.Request(f"{self.base}{path}?{qs}&signature={sig}", method=method,
                                     headers={"User-Agent": "N-Memobot/0", "X-MBX-APIKEY": api_key})
        try:
            with self._open(req, timeout=self.timeout_s) as r:
                return json.loads(r.read())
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

    def _ban_dosyasi(self):
        from pathlib import Path
        d = getattr(self, "data_dir", None)
        return (Path(d) / "control" / "binance_ban.json") if d else None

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
                                         "not": "Binance IP yasağı; süre Retry-After'dan, yoksa en kısa ban (120 sn) "
                                                "alt sınır olarak varsayıldı"}, ensure_ascii=False), encoding="utf-8")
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
        kalan = type(self)._ban_until - self._clock()
        if kalan > 0:
            raise RestError(f"{path}: Binance IP yasağı sürüyor ({int(kalan)} sn kaldı); istek gönderilmedi")

    def _check_clock(self) -> None:
        """İmzalı istekten önce saat sapması: ölçülebiliyorsa ve sınırı aşıyorsa istek gönderilmez (uydurma yok).
        Ölçülemiyorsa engelleme yapılmaz; sapma bilgisi yok sayılır."""
        now = self._clock()
        if now - self._offset_at >= CLOCK_CHECK_EVERY_S:
            self._offset_at = now
            try:
                self._offset_ms = measure_clock_offset_ms(self, samples=1, clock=self._clock)["offset_ms"]
            except (RestError, KeyError, TypeError):
                self._offset_ms = None
        if self._offset_ms is not None and abs(self._offset_ms) > CLOCK_MAX_OFFSET_MS:
            raise RestError(f"saat sapması {self._offset_ms:.0f} ms (>{CLOCK_MAX_OFFSET_MS}): imzalı istek gönderilmedi")

    def get(self, path: str, params: dict | None = None):
        self._ban_kontrol(path)                              # 418/429: ban bitene kadar İSTEK ATILMAZ
        with self._lock:
            if self.used_weight >= WEIGHT_SOFT and self._clock() - self._weight_at < 60:
                self._sleep(max(0.0, 61 - (self._clock() - self._weight_at)))
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, headers={"User-Agent": "N-Memobot/0 (+public data)"})
        try:
            with self._open(req, timeout=self.timeout_s) as r:
                body = r.read()
                w = r.headers.get("X-MBX-USED-WEIGHT-1M") if getattr(r, "headers", None) else None
        except urllib.error.HTTPError as e:
            if e.code in (418, 429):
                self._ban_kaydet(e, path)
            raise RestError(f"{path}: HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise RestError(f"{path}: {type(e).__name__}: {e}") from e
        if w is not None:
            with self._lock:
                try:
                    self.used_weight, self._weight_at = int(w), self._clock()
                except ValueError:
                    pass
        try:
            return json.loads(body)
        except ValueError as e:
            raise RestError(f"{path}: JSON değil") from e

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

    def server_time_ms(self) -> int:
        return int(self.get("/fapi/v1/time")["serverTime"])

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


def measure_clock_offset_ms(rest: BinanceRest, samples: int = 3, clock=time.time) -> dict:
    """Sunucu saati - yerel saat (ms), en düşük gidiş-dönüşlü örnekten (NTP benzeri orta nokta).
    Pozitif = yerel saat Binance'in GERİSİNDE."""
    best = None
    for _ in range(samples):
        t0 = clock()
        srv = rest.server_time_ms()
        t1 = clock()
        rtt = (t1 - t0) * 1000
        off = srv - (t0 + t1) / 2 * 1000
        if best is None or rtt < best["rtt_ms"]:
            best = {"offset_ms": round(off, 1), "rtt_ms": round(rtt, 1)}
    return best
