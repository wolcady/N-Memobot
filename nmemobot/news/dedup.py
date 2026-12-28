# Kaynak: wolcady/Memobot newshub/classify.py @ 4513deb (SADELEŞTİRİLDİ; yalnız "syndication key" fikri — aynı
# olayın birden çok kaynakta çıkması. Eski sürümün kripto-özel tür tablosu (EXCHANGE_LISTING, TOKEN_UNLOCK …) ve
# sağlayıcıları (CryptoPanic, Whale Alert) TAŞINMADI: türler N-Memobot'ta rules.py'de zaten var, sağlayıcılar ise
# API anahtarı ister ve kullanıcının kararıdır.)
"""Kaynaklar arası tekrar: aynı olay birden çok beslemede çıkabilir.

Somut durum: Fed bir açıklama yayınladığında hem `fed_monetary` hem `fed_all` beslemesinde görünür; BLS takvimi ile
BLS bülteni aynı veriyi iki kez duyurur. Bunlar iki ayrı olay değildir.

GÖLGE ÖLÇÜM: burası yalnız sayar ve gruplar. **Haber kapısı bu modülü ÇAĞIRMAZ** ve hiçbir haber atılmaz. Tekrarları
kapıya bağlamak kapının davranışını yumuşatır (aynı olay iki kez tetiklemez), bu yüzden bağlamak kullanıcının
kararıdır — açılana kadar yalnız "N haber, M benzersiz olay" bilgisi gösterilir.

Anahtar: normalleştirilmiş başlık + yayın günü. Başlık normalleştirmesi büyük/küçük harf, noktalama ve yaygın
önekleri ("press release:", "statement:") atar. Yayın zamanı yoksa gün yerine "tarihsiz" kullanılır ve o haber
yalnız başlığı birebir aynı olanlarla eşleşir — tarih uydurulmaz.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import datetime, timezone

# Türkçe harfler aksan değil kendi harfleridir (ı, ş, ğ…), bu yüzden ayrıca çevrilir; yoksa "kararı" ile "karari"
# ya da "açıklaması" ile "aciklamasi" eşleşmez ve aynı olay iki kez sayılır.
TR_CEVIRI = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g",
                           "ç": "c", "Ç": "c", "ö": "o", "Ö": "o", "ü": "u", "Ü": "u"})
ONEK = re.compile(r"^(press\s+release|statement|news\s+release|announcement|duyuru|basin\s+aciklamasi)\s*[:\-–]?\s*", re.I)
NOKTALAMA = re.compile(r"[^\w\s]", re.UNICODE)
BOSLUK = re.compile(r"\s+")
TARIHSIZ = "tarihsiz"


def normalize(baslik: str) -> str:
    """Başlığı karşılaştırılabilir hale getirir: Türkçe harfler, aksan, büyük/küçük harf, önek ve noktalama atılır.

    Sıra önemli: önek ARAMASI harf çevirisinden SONRA yapılır, yoksa "Basın Açıklaması" deseni tutmaz."""
    s = (baslik or "").strip().translate(TR_CEVIRI)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    s = ONEK.sub("", s).strip(" :-–")
    return BOSLUK.sub(" ", NOKTALAMA.sub(" ", s)).strip()


def anahtar(baslik: str, published_ms: int | None) -> str:
    gun = TARIHSIZ
    if published_ms:
        try:
            gun = datetime.fromtimestamp(int(published_ms) / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            gun = TARIHSIZ
    return f"{gun}|{normalize(baslik)}"


def grupla(haberler: list[dict]) -> dict:
    """Haberleri olaya göre gruplar. Girdi: {title, published_ms, source_id, link}. Hiçbir haber atılmaz.

    Dönüş: toplam, benzersiz olay, tekrar eden gruplar (hangi kaynaklarda göründüğü) ve kaynak çiftlerinin sayımı."""
    gruplar: dict[str, list[dict]] = {}
    basliksiz = 0
    for h in haberler:
        t = (h.get("title") or "").strip()
        if not t:
            basliksiz += 1
            continue
        gruplar.setdefault(anahtar(t, h.get("published_ms")), []).append(h)

    tekrar = {}
    ciftler: Counter = Counter()
    for k, g in gruplar.items():
        kaynaklar = sorted({str(x.get("source_id") or "?") for x in g})
        if len(g) < 2:
            continue
        tekrar[k] = {"adet": len(g), "kaynaklar": kaynaklar,
                     "baslik": (g[0].get("title") or "")[:160],
                     "ayni_kaynak": len(kaynaklar) == 1,
                     "baglantilar": [x.get("link") for x in g][:5]}
        if len(kaynaklar) > 1:
            for i, a in enumerate(kaynaklar):
                for b in kaynaklar[i + 1:]:
                    ciftler[f"{a} + {b}"] += 1

    tarihsiz = sum(1 for k in gruplar if k.startswith(TARIHSIZ + "|"))
    return {"sema": "haber_tekrari-1", "toplam": len(haberler), "basliksiz": basliksiz,
            "benzersiz_olay": len(gruplar), "tekrar_eden_grup": len(tekrar),
            "fazladan_kayit": sum(v["adet"] - 1 for v in tekrar.values()),
            "tarihsiz_grup": tarihsiz,
            "en_cok_ortak_kaynak": dict(ciftler.most_common(5)),
            "gruplar": dict(sorted(tekrar.items(), key=lambda kv: -kv[1]["adet"])[:20]),
            "not": "GÖLGE: haber kapısı bu sayımı kullanmaz, hiçbir haber atılmaz; kapıya bağlamak kullanıcı kararıdır"}
