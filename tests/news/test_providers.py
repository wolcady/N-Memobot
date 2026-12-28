"""NEWS-10 toplayıcı sağlayıcıları: anahtar sızmaz, eksik alan uydurulmaz, anahtarsız kaynak KAPALI kalır."""
from __future__ import annotations

import json

import pytest

from nmemobot.news import providers as P
from nmemobot.news import sources as S
from nmemobot.news.parse import ParseError


class _Cfg:
    news = type("n", (), {"disabled_sources": [], "whale_min_value_usd": 500_000})()


def test_anahtar_adreste_tutulmaz_ve_maskelenir():
    """Anahtar sorgu dizesinde gider: kayıttaki adres anahtarsız, dışarı çıkan her adres maskeli."""
    for s in S.SOURCES:
        assert "api_key" not in s.url and "auth_token" not in s.url, s.id

    prm = P.istek_parametreleri("whale_alert", _Cfg, env={"WHALE_ALERT_API_KEY": "GIZLI-123"})
    url = P.istek_adresi(S.BY_ID["whale_alert"].url, prm)
    assert "GIZLI-123" in url                                  # istek anahtarı taşır
    assert "GIZLI-123" not in P.redact_url(url) and "api_key=***" in P.redact_url(url)
    assert "min_value=500000" in P.redact_url(url)              # sır olmayan parametre korunur


def test_anahtar_yoksa_kaynak_kapali_kalir_ve_istek_atilmaz():
    """Anahtar yoksa: parametre None (istek yok), kaynak etkin listede yok, durum 'girilmiş değil'."""
    assert P.istek_parametreleri("cryptopanic", _Cfg, env={}) is None
    etkin = {s.id for s in S.enabled_sources(_Cfg, env={})}
    assert "cryptopanic" not in etkin and "whale_alert" not in etkin
    assert "fed_monetary" in etkin                             # anahtarsız kaynaklar etkilenmez

    d = P.anahtar_durumu("cryptopanic", env={})
    assert d["gerekli"] is True and d["girilmis"] is False and d["kaynak"] is None
    assert "CRYPTOPANIC_API_KEY" == d["env_var"] and "key" not in json.dumps(d).lower().replace("api_key", "")

    with_key = {s.id for s in S.enabled_sources(_Cfg, env={"CRYPTOPANIC_API_KEY": "x" * 12})}
    assert "cryptopanic" in with_key and "whale_alert" not in with_key


def test_anahtar_durumu_degeri_sizdirmaz():
    """Durum yanıtı anahtarın kendisini (maskeli bile) içermez: uzunluk da bilgidir."""
    d = P.anahtar_durumu("whale_alert", env={"WHALE_ALERT_API_KEY": "COK-GIZLI-ANAHTAR"})
    metin = json.dumps(d, ensure_ascii=False)
    assert "COK-GIZLI" not in metin and "…" not in metin
    assert d["girilmis"] is True and d["kaynak"] == "ORTAM_DEGISKENI"


def test_cryptopanic_ayristirma_ve_eksik_kayit():
    """Başlıksız kayıt atlanır, zaman okunamazsa precision 'none' kalır, para birimleri etiket olur."""
    body = json.dumps({"results": [
        {"id": 1, "title": "Fed holds rates", "published_at": "2026-12-28T10:00:00Z",
         "url": "https://cryptopanic.com/news/1/", "currencies": [{"code": "btc"}, {"code": "eth"}],
         "panic_score": 42},
        {"id": 2, "title": "", "published_at": "2026-12-28T11:00:00Z"},          # başlıksız: atlanır
        {"id": 3, "title": "No time here"},                                      # zamansız: kalır, precision none
    ]}).encode()
    items = P.parse_cryptopanic(body)
    assert len(items) == 2
    assert items[0].title == "Fed holds rates" and items[0].categories == ["BTC", "ETH"]
    assert items[0].published.precision == "second" and items[0].extra["panic_score"] == 42
    assert items[1].published.ms is None and items[1].published.precision == "none"   # uydurulmaz


def test_whale_alert_ayristirma_eksik_alan_atlanir():
    """Tutar/zaman/sembol eksikse kayıt atlanır (sıfır sayılmaz); başlık kayıttaki değerlerden üretilir."""
    body = json.dumps({"result": "success", "transactions": [
        {"hash": "0xabc", "blockchain": "ethereum", "symbol": "eth", "amount_usd": 12_300_000,
         "timestamp": 1_767_000_000, "from": {"owner_type": "exchange"}, "to": {"owner_type": "unknown"},
         "transaction_type": "transfer"},
        {"hash": "0xdef", "symbol": "btc", "timestamp": 1_767_000_100},           # tutar yok: atlanır
        {"hash": "0xghi", "symbol": "btc", "amount_usd": "çok", "timestamp": 1},   # sayı değil: atlanır
    ]}).encode()
    items = P.parse_whale_alert(body)
    assert len(items) == 1
    it = items[0]
    assert it.title == "ETH 12,300,000 USD exchange -> unknown"
    assert it.published.ms == 1_767_000_000_000 and it.published.precision == "second"
    assert it.extra["blockchain"] == "ethereum" and it.extra["amount_usd"] == 12_300_000.0


def test_api_hata_govdesi_parse_error_olur():
    """API kendi hata gövdesini 200 ile dönebilir: sessizce boş liste değil, PARSE_FAILED görünür."""
    with pytest.raises(ParseError):
        P.parse_cryptopanic(json.dumps({"status": "Incomplete", "info": "API key not valid"}).encode())
    with pytest.raises(ParseError):
        P.parse_whale_alert(json.dumps({"result": "error", "message": "invalid api_key"}).encode())
    with pytest.raises(ParseError):
        P.parse_whale_alert(b"<html>bir sayfa</html>")


def test_whale_alert_status_anahtarsiz_kapsam():
    """Anahtarsız /status ucu: yalnız kapsam (zincir listesi), haber üretmez."""
    v = P.parse_whale_alert_status(json.dumps({"blockchain_count": 2, "blockchains": [
        {"name": "bitcoin"}, {"name": "ethereum"}]}).encode())
    assert v["zincir_sayisi"] == 2 and v["zincirler"] == ["bitcoin", "ethereum"]


def test_anahtar_kaydet_depo_yoksa_duz_metne_dusmez(tmp_path):
    """Şifreli depo yoksa anahtar KAYDEDİLMEZ: dosya yazılmaz, 409 döner."""
    code, v = P.anahtar_kaydet("cryptopanic", "x" * 12, tmp_path, backend=None, reason="depo yok")
    assert code == 409 and "güvenli" in v["error"]
    assert not list(tmp_path.glob("*.cred"))

    code, v = P.anahtar_kaydet("fed_monetary", "x" * 12, tmp_path, backend=None)
    assert code == 404                                        # anahtar istemeyen kaynak
    code, v = P.anahtar_kaydet("cryptopanic", "kisa", tmp_path, backend=None)
    assert code == 400                                        # biçim önce denetlenir


def test_anahtar_kaydet_oku_sil_dongusu(tmp_path):
    """Arayüzden kaydedilen anahtar şifreli okunur ve silinir; dosyada düz metin geçmez."""
    class _B:                                                  # testte kullanılan asgari arka uç (XOR değil: ters çevirme)
        def encrypt(self, data, tag):
            return bytes(b ^ 0x5A for b in data) + tag.encode()

        def decrypt(self, blob, tag):
            assert blob.endswith(tag.encode())
            return bytes(b ^ 0x5A for b in blob[:-len(tag.encode())])

    b = _B()
    code, v = P.anahtar_kaydet("whale_alert", "GIZLI-ANAHTAR-9", tmp_path, b)
    assert code == 200 and v["kaynak"] == "ARAYUZ"
    ham = (tmp_path / "news_whale_alert.cred").read_bytes()
    assert b"GIZLI-ANAHTAR-9" not in ham                       # diske düz metin yazılmaz

    assert P.anahtar_oku("whale_alert", env={}, secrets_dir=tmp_path, backend=b) == "GIZLI-ANAHTAR-9"
    d = P.anahtar_durumu("whale_alert", env={}, secrets_dir=tmp_path, backend=b)
    assert d["girilmis"] is True and d["kaynak"] == "ARAYUZ"
    assert "GIZLI" not in json.dumps(d)

    code, v = P.anahtar_sil("whale_alert", tmp_path)
    assert code == 200 and v["silindi"] is True
    assert P.anahtar_oku("whale_alert", env={}, secrets_dir=tmp_path, backend=b) == ""
    code, v = P.anahtar_sil("whale_alert", tmp_path)
    assert code == 200 and v["silindi"] is False               # ikinci silme hata değil


def test_bozuk_kayit_anahtar_yok_sayilir(tmp_path):
    """Çözülemeyen/yabancı kayıt: çökme yok, anahtar yok sayılır (kaynak kapalı kalır)."""
    class _B:
        def decrypt(self, blob, tag):
            raise ValueError("bozuk")

    (tmp_path / "news_cryptopanic.cred").write_bytes(b"bozuk")
    assert P.anahtar_oku("cryptopanic", env={}, secrets_dir=tmp_path, backend=_B()) == ""
    assert P.anahtar_var("cryptopanic", env={}, secrets_dir=tmp_path, backend=_B()) is False


def test_user_agent_ve_contact_ascii_olmali():
    """HTTP başlıkları latin-1 ile kodlanır: UA'daki tek bir Türkçe harf haber sürecini tamamen durdurur.

    28.12.2026: UA'da 'yoklaması' vardı; her istek UnicodeEncodeError ile çöktü, haber hiç çalışmadı ve
    kaynaklar 'bayat' göründü. Bu test o hatanın geri gelmesini engeller.
    """
    from nmemobot.news.actor import UA, http_get, save_settings
    assert UA.isascii(), UA
    UA.encode("latin-1")                                   # başlık kurulurken yapılan işlem: çökmemeli

    r = http_get("https://example.com", "N-Memobot yoklaması", 1.0)
    assert r["result"] == "CHECK_FAILED" and r["failure"]["stage"] == "request"
    assert "ASCII" in r["failure"]["detail"]                # sessiz döngü değil, sebebi yazılı

    import tempfile
    from pathlib import Path as _P
    with tempfile.TemporaryDirectory() as d:
        with pytest.raises(ValueError, match="ASCII"):
            save_settings(_P(d), {"contact": "memo@örnek.com"}, "t")
        s = save_settings(_P(d), {"contact": "memo@ornek.com"}, "t")
        assert s["contact"] == "memo@ornek.com"


def test_surekli_ayni_hata_sureci_cikartir(monkeypatch, tmp_path):
    """Aynı hata ardışık tekrarlanırsa haber süreci ÇIKAR; bekçi onu (gerekirse yeni kodla) yeniden başlatır.

    28.12.2026: User-Agent hatası yüzünden süreç 9 saat ayakta kaldı ve tek bir kaynak bile yoklamadı. Hata
    yakalandığı için ölmedi; ölmediği için de düzeltilmiş kod yüklenemedi ("_ensure_side" ayakta olana dokunmaz).
    """
    from nmemobot.news import actor as A

    turlar = {"n": 0}

    class _Patlak(A.NewsActor):
        def tick(self):
            turlar["n"] += 1
            raise RuntimeError("hep ayni hata")

        def persist(self):
            pass

    monkeypatch.setattr(A, "NewsActor", _Patlak)
    monkeypatch.setattr(A.time, "sleep", lambda s: None)
    monkeypatch.setattr(A, "read_settings", lambda d: (dict(A.DEFAULT, enabled=True), None))

    kod = A.main(str(tmp_path))
    assert kod == 1                                  # sıfır değil: bekçi yeniden başlatsın diye hata koduyla çıkar
    assert 300 <= turlar["n"] <= 320, turlar         # eşiğe kadar denedi, sonra bıraktı (sonsuz değil)


def test_binance_duyurusu_zorunlu_degil():
    """binance_announcements kapsam ZORUNLUSU değil (28.12.2026 kullanıcı kararı).

    Herkese açık duyuru sayfası bot koruması yüzünden HTTP 202 döndürüyor; resmi yol API anahtarlı WebSocket ve
    mainnet anahtarı yok/kilitli. Kaynak listede kalır ve denenmeye devam eder, ama 13 sağlıklı kaynağı olan
    sistemi tek başına DEGRADED göstermemeli.
    """
    from nmemobot.news.actor import REQ_CORE
    from nmemobot.news.sources import BY_ID
    assert "binance_announcements" not in REQ_CORE
    assert "binance_announcements" in BY_ID            # kaynak silinmedi: denenmeye devam eder
    assert "tether_news" in REQ_CORE and "fed_monetary" in REQ_CORE


def test_engine_json_seyrek_yazilir(tmp_path, monkeypatch):
    """engine.json kurtarma dosyasıdır ve seyrek yazılır; state.json her turda güncel kalır.

    28.12.2026: engine.json ~6,3 MB, state.json ~4,6 MB ve ikisi de 30 sn'de bir tamamen yeniden yazılıyordu —
    günde ~31 GB disk yazımı. Kapı engine.json'u okumaz (yalnız yeniden başlatmada kurtarma için okunur).
    """
    from nmemobot.news import actor as A

    a = A.NewsActor(str(tmp_path))
    eng = tmp_path / "news" / "engine.json"
    st = tmp_path / "news" / "state.json"

    t = [1_700_000_000_000]
    monkeypatch.setattr(a, "clock", lambda: t[0])

    a.persist()                                        # ilk yazım: ikisi de
    assert eng.exists() and st.exists()
    e1, s1 = eng.stat().st_mtime_ns, st.stat().st_mtime_ns

    t[0] += 30_000                                     # 30 sn sonra: yalnız state.json
    a.persist()
    assert eng.stat().st_mtime_ns == e1, "engine.json 30 sn sonra yeniden yazıldı"
    assert st.stat().st_mtime_ns != s1, "state.json güncellenmedi"

    t[0] += A.NewsActor.ENGINE_YAZ_S * 1000            # eşiği aşınca engine.json da yazılır
    a.persist()
    assert eng.stat().st_mtime_ns != e1

    t[0] += 1000
    a.persist(zorla=True)                              # kapanışta zorlanabilir
    assert eng.stat().st_mtime_ns != e1
