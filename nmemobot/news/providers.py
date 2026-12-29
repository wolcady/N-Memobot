"""NEWS-10 — toplayıcı haber sağlayıcıları: CryptoPanic (haber akışı) ve Whale Alert (zincir üstü transferler).

Kaynak: wolcady/Memobot newshub/providers.py + newshub/keys.py @ 4513deb (TAŞI, SADELEŞTİRİLDİ):
  * İkinci bir kaynak kaydı (Provider dataclass) KURULMADI: mevcut news/sources.py `Source` kaydı kullanılır.
  * İkinci bir sır deposu (ProviderKeys) KURULMADI: N'de zaten core/secret_store.py var (Telegram token'ı da orada).
    Anahtar önce o şifreli depodan, yoksa ortam değişkeninden okunur — böylece kullanıcı anahtarı ARAYÜZDEN
    girebilir ("her şey UI'dan" kuralı) ve anahtar sohbete/repoya girmez.
  * Whale Alert WebSocket akışı TAŞINMADI: anahtarsız doğrulanamaz ve ikinci bir akış yöneticisi ister.
    Bunun yerine REST `transactions` ucu çevrilir (doğrulama: docs.whale-alert.io, developer.whale-alert.io).

ANAHTAR GÜVENLİĞİ — bu dosyanın asıl sebebi:
  Her iki API de anahtarı SORGU DİZESİNDE ister (`auth_token`, `api_key`). Anahtar `Source.url` içine gömülseydi
  arayüzün Haber Kaynakları tablosuna ve hata metinlerine düşerdi (actor.py kaynak satırlarında `url` alanını
  arayüze verir). Bu yüzden:
    - `Source.url` anahtarsız taban adrestir; anahtar yalnız istek anında `params` olarak eklenir,
    - dışarı çıkabilecek her adres `redact_url()` ile maskelenir,
    - anahtarın kendisi hiçbir yere yazılmaz: durum olarak yalnız VAR/YOK bildirilir.

Anahtar yoksa kaynak KAPALI kalır ve sebebi "anahtar yok" olarak görünür — sessizce yok sayılmaz, sıfır sayılmaz.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import urlencode

from nmemobot.news.parse import FeedItem, ParseError, TimeValue

from nmemobot.core.jsonio import coz_nesne

TAG = "nmemobot:news_provider"             # şifreli kaydın AAD etiketi (başka kayıtla karışmaz)

# Sorgu dizesinde asla dışarı verilmeyecek parametre adları (maskelenir).
GIZLI_PARAMLAR = ("auth_token", "api_key", "apikey", "token", "key", "secret", "signature")

# Kaynak -> ortam değişkeni. Anahtar yalnız buradan okunur; repoda/ayar dosyasında tutulmaz.
ANAHTAR_ENV = {
    "cryptopanic": "CRYPTOPANIC_API_KEY",
    "whale_alert": "WHALE_ALERT_API_KEY",
}


def redact_url(url: str) -> str:
    """Adresteki sır değerlerini maskeler. Arayüze, loga, rapora giden HER adres bundan geçer."""
    if not url:
        return url
    return re.sub(r"(?i)\b(" + "|".join(GIZLI_PARAMLAR) + r")=[^&#\s]*", r"\1=***", url)


def _cred_path(secrets_dir, source_id: str) -> Path:
    return Path(secrets_dir) / f"news_{source_id}.cred"


def _depodan(source_id: str, secrets_dir, backend) -> str | None:
    """Şifreli depodan anahtar (arayüzden girilmişse). Hata yutulur: okunamayan kayıt = anahtar yok."""
    if backend is None or not secrets_dir:
        return None
    f = _cred_path(secrets_dir, source_id)
    if not f.exists():
        return None
    try:
        d = coz_nesne(backend.decrypt(f.read_bytes(), TAG).decode(), ad="haber anahtarları")
    except Exception:                                  # noqa: BLE001 — bozuk/yabancı kayıt: anahtar yok say
        return None
    return d.get("key") if d.get("source_id") == source_id else None


def anahtar_oku(source_id: str, env=None, secrets_dir=None, backend=None) -> str:
    """Anahtarın KENDİSİ: yalnız istek kurarken çağrılır. Önce şifreli depo (arayüz), sonra ortam değişkeni."""
    v = _depodan(source_id, secrets_dir, backend)
    if v:
        return v.strip()
    ad = ANAHTAR_ENV.get(source_id)
    return (env if env is not None else os.environ).get(ad, "").strip() if ad else ""


def anahtar_var(source_id: str, env=None, secrets_dir=None, backend=None) -> bool:
    """Yalnız VAR/YOK — anahtarın kendisi döndürülmez."""
    return bool(anahtar_oku(source_id, env, secrets_dir, backend))


def anahtar_durumu(source_id: str, env=None, secrets_dir=None, backend=None) -> dict:
    """Arayüz için: girilmiş mi, nereden geliyor. Değer ASLA dönmez (maskeli bile değil: uzunluk da bilgi verir)."""
    ad = ANAHTAR_ENV.get(source_id)
    if not ad:
        return {"gerekli": False}
    depo = bool(_depodan(source_id, secrets_dir, backend))
    ortam = bool((env if env is not None else os.environ).get(ad, "").strip())
    return {"gerekli": True, "env_var": ad, "girilmis": depo or ortam,
            "kaynak": "ARAYUZ" if depo else ("ORTAM_DEGISKENI" if ortam else None),
            "nasil": f"Anahtarı arayüzden girin (şifreli saklanır) ya da {ad} ortam değişkenine ekleyin; "
                     f"iki durumda da sohbete/repoya girmez. Sonra haber süreci yeniden başlatılır."}


def anahtar_kaydet(source_id: str, key, secrets_dir, backend, reason=None) -> tuple[int, dict]:
    """Arayüzden anahtar kaydı. Şifreli depo yoksa KAYDETMEZ (düz metne düşmez)."""
    if source_id not in ANAHTAR_ENV:
        return 404, {"error": f"anahtar isteyen kaynak değil: {source_id}"}
    k = str(key or "").strip()
    if not 8 <= len(k) <= 512 or any(c.isspace() for c in k):
        return 400, {"error": "anahtar biçimi geçersiz (boşluksuz, 8-512 karakter)"}
    if backend is None:
        return 409, {"error": "güvenli kalıcı saklama yok: " + (reason or "")}
    data = json.dumps({"key": k, "source_id": source_id}).encode()
    enc = backend.encrypt(data, TAG)
    if backend.decrypt(enc, TAG) != data:
        return 409, {"error": "şifreleme doğrulaması başarısız"}
    f = _cred_path(secrets_dir, source_id)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_bytes(enc)
    os.replace(tmp, f)
    return 200, {"source_id": source_id, "girilmis": True, "kaynak": "ARAYUZ"}


def anahtar_sil(source_id: str, secrets_dir) -> tuple[int, dict]:
    """Arayüzden anahtar silme. Ortam değişkeni varsa o kalır (durumda görünür)."""
    if source_id not in ANAHTAR_ENV:
        return 404, {"error": f"anahtar isteyen kaynak değil: {source_id}"}
    f = _cred_path(secrets_dir, source_id)
    try:
        f.unlink()
    except FileNotFoundError:
        return 200, {"source_id": source_id, "silindi": False, "not": "arayüzde kayıtlı anahtar yoktu"}
    except OSError as e:
        return 500, {"error": f"silinemedi: {type(e).__name__}"}
    return 200, {"source_id": source_id, "silindi": True}


def istek_parametreleri(source_id: str, cfg=None, env=None, secrets_dir=None, backend=None) -> dict | None:
    """İstek anında eklenecek sorgu parametreleri (anahtar dahil). Anahtar yoksa None -> kaynak atlanır."""
    ad = ANAHTAR_ENV.get(source_id)
    gizli = anahtar_oku(source_id, env, secrets_dir, backend) if ad else ""
    if ad and not gizli:
        return None
    n = getattr(cfg, "news", None) if cfg is not None else None
    if source_id == "cryptopanic":
        # auth_token + public: yayımlanmış istemcilerde geçen parametreler (canlı doğrulama yapılmadı).
        return {"auth_token": gizli, "public": "true"}
    if source_id == "whale_alert":
        # min_value: plana göre alt sınır değişir (Ücretsiz 500k, Kişisel 100k USD) -> ayarlanabilir.
        return {"api_key": gizli, "min_value": int(getattr(n, "whale_min_value_usd", 500_000) or 500_000),
                "limit": 100}
    return {}


def istek_adresi(url: str, params: dict | None) -> str:
    """Taban adres + parametreler. Dönen adres SIR İÇERİR: hiçbir yere yazılmaz, yalnız isteğe verilir."""
    if not params:
        return url
    return url + ("&" if "?" in url else "?") + urlencode(params)


# ------------------------------------------------------------------ ayrıştırıcılar
def _gov(d: dict, *adlar):
    for a in adlar:
        v = d.get(a)
        if v not in (None, ""):
            return v
    return None


def parse_cryptopanic(body: bytes) -> list[FeedItem]:
    """CryptoPanic developer API: {"results": [{id,title,published_at,url|source.url,currencies:[{code}]}]}.

    Doğrulama: uç nokta ve auth_token/public parametreleri yayımlanmış istemcilerden; canlı yanıt doğrulanmadı.
    Bu yüzden eksik alanlar UYDURULMAZ: başlık yoksa kayıt atlanır, zaman okunamazsa precision 'none' kalır.
    """
    try:
        v = json.loads(body.decode("utf-8", "replace"))
    except ValueError as e:
        raise ParseError("malformed_json", f"{type(e).__name__}: {e}"[:200]) from e
    if not isinstance(v, dict):
        raise ParseError("not_an_object", "yanıt bir JSON nesnesi değil")
    if v.get("status") == "Incomplete" or v.get("info"):          # API'nin kendi hata gövdesi
        raise ParseError("api_error", str(_gov(v, "info", "status"))[:200])
    sonuc = v.get("results")
    if not isinstance(sonuc, list):
        raise ParseError("no_results", "'results' dizisi yok")
    out = []
    for r in sonuc:
        if not isinstance(r, dict):
            continue
        baslik = (_gov(r, "title", "slug") or "").strip()
        if not baslik:
            continue
        link = _gov(r, "url") or ((r.get("source") or {}).get("url") if isinstance(r.get("source"), dict) else None)
        ham = _gov(r, "published_at", "created_at")
        from nmemobot.news.parse import parse_time                 # yerel: döngüsel içe aktarmayı önler
        zaman = parse_time(ham) if ham else TimeValue(None, "none", None)
        kodlar = [c.get("code") for c in (r.get("currencies") or []) if isinstance(c, dict) and c.get("code")]
        out.append(FeedItem(guid=str(_gov(r, "id") or "") or None, link=link, title=baslik[:500], summary="",
                            published=zaman, updated=TimeValue(None, "none", None),
                            categories=[k.upper() for k in kodlar][:8],
                            extra={"provider": "cryptopanic", "panic_score": _gov(r, "panic_score")}))
    return out


def parse_whale_alert(body: bytes) -> list[FeedItem]:
    """Whale Alert REST: {"result":"success","transactions":[{hash,blockchain,symbol,amount_usd,from,to,timestamp}]}.

    Başlık burada ÜRETİLİR (API başlık vermez): "ETH 12.3M USD exchange -> unknown". Tutar ve yön kayıttan gelir,
    uydurulmaz; eksikse kayıt atlanır. Zaman saniye cinsindendir (saniye hassasiyeti).
    """
    try:
        v = json.loads(body.decode("utf-8", "replace"))
    except ValueError as e:
        raise ParseError("malformed_json", f"{type(e).__name__}: {e}"[:200]) from e
    if not isinstance(v, dict):
        raise ParseError("not_an_object", "yanıt bir JSON nesnesi değil")
    if v.get("result") not in (None, "success"):
        raise ParseError("api_error", str(_gov(v, "message", "result"))[:200])
    tx = v.get("transactions")
    if not isinstance(tx, list):
        raise ParseError("no_transactions", "'transactions' dizisi yok")
    out = []
    for r in tx:
        if not isinstance(r, dict):
            continue
        sembol = str(_gov(r, "symbol") or "").upper()
        usd = _gov(r, "amount_usd", "value_usd")
        ts = _gov(r, "timestamp")
        if not sembol or usd is None or ts is None:
            continue                                               # eksik kayıt: sıfır sayılmaz, atlanır
        try:
            usd_f, ts_i = float(usd), int(ts)
        except (TypeError, ValueError):
            continue
        yon = f"{(r.get('from') or {}).get('owner_type') or 'unknown'} -> " \
              f"{(r.get('to') or {}).get('owner_type') or 'unknown'}"
        out.append(FeedItem(
            guid=str(_gov(r, "hash", "id") or "") or None, link=None,
            title=f"{sembol} {usd_f:,.0f} USD {yon}"[:500], summary="",
            published=TimeValue(ts_i * 1000, "second", str(ts), None),
            updated=TimeValue(None, "none", None), categories=[sembol],
            extra={"provider": "whale_alert", "blockchain": _gov(r, "blockchain"), "amount_usd": usd_f,
                   "from_owner_type": (r.get("from") or {}).get("owner_type"),
                   "to_owner_type": (r.get("to") or {}).get("owner_type"),
                   "tx_type": _gov(r, "transaction_type")}))
    return out


def parse_whale_alert_status(body: bytes) -> dict:
    """Anahtarsız /status ucu: desteklenen zincirler (kapsam bilgisi). Haber üretmez, yalnız kapsam gösterir."""
    try:
        v = json.loads(body.decode("utf-8", "replace"))
    except ValueError as e:
        raise ParseError("malformed_json", f"{type(e).__name__}: {e}"[:200]) from e
    zincirler = v.get("blockchain_count") if isinstance(v, dict) else None
    liste = [b.get("name") for b in (v.get("blockchains") or []) if isinstance(b, dict) and b.get("name")] \
        if isinstance(v, dict) else []
    return {"zincir_sayisi": zincirler if zincirler is not None else (len(liste) or None), "zincirler": liste[:40]}
