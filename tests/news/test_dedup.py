"""Kaynaklar arası haber tekrarı: gölge sayım, hiçbir haber atılmaz, tarih uydurulmaz."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from nmemobot.news.dedup import TARIHSIZ, anahtar, grupla, normalize

GUN = int(datetime(2026, 12, 28, 14, 0, tzinfo=timezone.utc).timestamp() * 1000)
AYNI_GUN = GUN + 3 * 3_600_000
SONRAKI = GUN + 30 * 3_600_000


def _h(title, ms, src, link="x"):
    return {"title": title, "published_ms": ms, "source_id": src, "link": link}


def test_ayni_olay_iki_beslemede_tek_sayilir():
    """Fed açıklaması hem fed_monetary hem fed_all beslemesinde: iki ayrı olay değil."""
    h = [_h("Press release: FOMC statement", GUN, "fed_monetary"),
         _h("FOMC statement", AYNI_GUN, "fed_all"),
         _h("Employment Situation Summary", GUN, "bls_empsit")]
    r = grupla(h)
    assert r["toplam"] == 3 and r["benzersiz_olay"] == 2 and r["fazladan_kayit"] == 1
    g = next(iter(r["gruplar"].values()))
    assert g["adet"] == 2 and g["kaynaklar"] == ["fed_all", "fed_monetary"] and g["ayni_kaynak"] is False
    assert r["en_cok_ortak_kaynak"] == {"fed_all + fed_monetary": 1}
    assert "hiçbir haber atılmaz" in r["not"]


def test_farkli_gun_ayri_olaydir():
    """Aynı başlık ertesi gün yeniden yayınlanmışsa ayrı olaydır (aylık bültenler)."""
    r = grupla([_h("Consumer Price Index", GUN, "bls_cpi"), _h("Consumer Price Index", SONRAKI, "bls_cpi")])
    assert r["benzersiz_olay"] == 2 and r["tekrar_eden_grup"] == 0


def test_tarih_uydurulmaz():
    """Yayın zamanı yoksa gün uydurulmaz: 'tarihsiz' anahtarla yalnız birebir aynı başlıklar eşleşir."""
    r = grupla([_h("SEC charges firm", None, "sec_press"), _h("SEC charges firm", None, "sec_litigation"),
                _h("SEC charges firm", GUN, "sec_press")])
    assert r["benzersiz_olay"] == 2 and r["tarihsiz_grup"] == 1
    assert anahtar("x", None).startswith(TARIHSIZ + "|")
    assert anahtar("x", 0).startswith(TARIHSIZ + "|")                  # 0 da tarih değildir


def test_normalize_onek_ve_noktalama():
    assert normalize("Press Release: FOMC Statement!") == normalize("fomc statement")
    assert normalize("Basın Açıklaması – Faiz Kararı") == normalize("Faiz Kararı") == "faiz karari"
    assert normalize("AÇIKLAMA") == normalize("açıklama") == "aciklama"      # Türkçe harf çevirisi
    assert normalize("  çift   boşluk  ") == "cift bosluk"
    assert normalize("") == "" and normalize(None) == ""


def test_basliksiz_haber_sayilir_ve_cokmez():
    r = grupla([_h("", GUN, "a"), _h(None, GUN, "b"), _h("gerçek", GUN, "c")])
    assert r["basliksiz"] == 2 and r["benzersiz_olay"] == 1 and r["toplam"] == 3


def test_haber_kapisi_bu_modulu_cagirmaz():
    """Gölge kuralı: kapı ve politika dedup'ı import etmez (kapıyı yumuşatmak kullanıcı kararı)."""
    for f in ("nmemobot/news/gate.py", "nmemobot/news/policy.py", "nmemobot/news/actor.py"):
        src = Path(f).read_text(encoding="utf-8")
        assert "dedup" not in src, f


def test_ui_kapiya_baglanmadigini_yaziyor():
    """Arayüz gölge olduğunu söylüyor: kullanıcı sayımın kapıyı etkilemediğini görmeli."""
    js = Path("ui/nm_bridge.js").read_text(encoding="utf-8")
    assert "nmNewsDedupRender" in js and "/api/news/dedup" in js
    assert "gölge" in js.lower() and "Kapı bu sayımı kullanmaz" in js
