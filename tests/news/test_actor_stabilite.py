"""Haber Actor'ünün stabilite sözleşmesi (29.12.2026 baştan okuma turu).

Haber ajanı üç kez ayrı ayrı çöktü ve her seferinde kapı ON olduğu için bot hiç işlem açamadı:
Türkçe karakterli User-Agent (9 saat hiç yoklamadı), yasak beklemesinde sürecin başlatılmaması (6 saat ölü),
panelde Actor ölüyken ONLINE görünmesi. Bu testler modülün bütün olarak okunmasında bulunan kusurları kilitler.
"""
import json
import tempfile
from pathlib import Path

import pytest

import nmemobot.news.sources as S
from nmemobot.news.actor import NewsActor


@pytest.fixture
def d(tmp_path):
    return tmp_path


def test_bozuk_kurtarma_dosyasi_sureci_dusurmez(d):
    """engine.json'daki bozuk kayıt __init__'i düşürüyordu: süreç hiç başlamaz, bekçi yeniden başlatır,
    aynı dosyayı okur — sonsuz döngü. Kurtarma dosyası en iyi çabadır."""
    (d / "news").mkdir(parents=True)
    (d / "news" / "engine.json").write_text(json.dumps(
        {"items": [{"bozuk": "kayit"}, {"baska": "bozuk"}], "events": {"e1": {}}, "sources": {}, "seq": 7}))
    a = NewsActor(d)                                   # çökmemeli
    assert a.restore_skipped >= 2
    assert a.seq == 7


def test_bozuk_json_kurtarma_hatasi_kaydedilir(d):
    (d / "news").mkdir(parents=True)
    (d / "news" / "engine.json").write_text("bu json degil {")
    a = NewsActor(d)
    assert a.restore_error and "Error" in a.restore_error or "ValueError" in str(a.restore_error)


def test_bir_kaynagin_istisnasi_digerlerini_durdurmaz(d):
    """Tek bozuk kaynak TÜM turu düşürüyordu: kalan kaynaklar yoklanmıyor, persist çağrılmıyor,
    state.json bayatlıyor ve kapı ON'da her girişi engelliyordu."""
    a = NewsActor(d)
    a.settings["enabled"] = True
    yoklanan = []

    def sahte(src):
        yoklanan.append(src.id)
        if len(yoklanan) == 1:
            raise RuntimeError("bu kaynak patladi")

    a.poll_source = sahte
    a.next_due = {}
    n = a.tick()                                        # çökmemeli
    assert len(yoklanan) > 1, "ilk kaynağın istisnası turu düşürdü"
    assert n == len(yoklanan) - 1                       # patlayan sayılmaz
    patlayan = yoklanan[0]
    assert a.fails[patlayan] == 1
    assert a.next_due[patlayan] > 0, "geri çekilme ayarlanmadı: kaynak her turda yeniden denenir"
    st = a.engine._src(patlayan)
    assert st["last_status"] == "CHECK_FAILED"
    assert "RuntimeError" in st["last_error"]


def test_anahtarsiz_kaynak_her_turda_denenmez(d):
    """Anahtar yoksa istek atılmaz ama next_due ileri alınmalı; yoksa 2 sn'de bir boşuna denenir."""
    a = NewsActor(d)
    kr = [s for s in S.SOURCES if getattr(s, "key_required", False)]
    assert kr, "anahtar gerektiren kaynak yok: test anlamsız"
    s0 = kr[0]
    a.next_due.pop(s0.id, None)
    a.poll_source(s0)
    assert a.next_due.get(s0.id, 0) > 0


def test_son_basarili_kontrol_yalniz_etkin_kaynaklardan(d):
    """Kapalı bir kaynağın günler önceki başarısı 'son başarılı kontrol' sayılırsa panel haber akışını
    taze gösterir ve ölü Actor fark edilmez."""
    a = NewsActor(d)
    a.settings["enabled"] = False                       # hiçbir kaynak etkin değil
    st = a.engine._src(S.SOURCES[0].id)
    st["last_success_ms"] = 1_700_000_000_000           # eski bir başarı
    out = a.status(1_798_000_000_000)
    assert out["last_successful_check_ms"] is None, "kapalı kaynağın eski başarısı taze sayıldı"


def test_olay_dosyasi_yazilamazsa_bellek_sismez(d, monkeypatch):
    """Yazma hatasında new_versions hiç temizlenmiyordu: her turda büyüyen bellek sızıntısı."""
    a = NewsActor(d)
    a.new_versions = [{"i": i} for i in range(6000)]

    def patla(*args, **kw):
        raise OSError("disk dolu")

    monkeypatch.setattr("builtins.open", patla)
    a.persist()
    assert len(a.new_versions) == 5000, "liste sınırlanmadı"


# ------------------------------------------------------------------ süreç döngüsü
def test_donusumlu_hatalar_da_sureci_cikarir(d, monkeypatch):
    """Sayaç yalnız AYNI imzayı sayıyordu: dönüşümlü iki hata (A, B, A, B...) sayacı her turda sıfırlıyor,
    süreç hiç çıkmıyor ve bekçi yeni kodu yükleyemiyordu — oysa hiçbir kaynak yoklanmıyor."""
    from nmemobot.news import actor as A

    tur = {"n": 0}

    def tick_patla(self):
        tur["n"] += 1
        raise (RuntimeError if tur["n"] % 2 else ValueError)(f"hata-{tur['n'] % 2}")

    monkeypatch.setattr(A.NewsActor, "tick", tick_patla)
    monkeypatch.setattr(A.NewsActor, "persist", lambda self, zorla=False: None)
    monkeypatch.setattr(A.time, "sleep", lambda s: None)
    rc = A.main(d)
    assert rc == 1, "dönüşümlü hatalarda süreç hiç çıkmadı"
    assert tur["n"] <= 320, f"çıkış çok geç ({tur['n']} tur)"


def test_hata_surerken_durum_yazilir(d, monkeypatch):
    """Hata döngüsünde persist hiç çağrılmıyordu: state.json bayatlıyor, kapı ON'da kapsamı UNKNOWN sayıp
    HER girişi engelliyordu (29.12.2026 sabahı 100 denetimin 98'i). Panel 'yaşıyor ama yoklayamıyor' ile
    'ölü'yü ayırt edebilmeli."""
    from nmemobot.news import actor as A

    yazim = {"n": 0}
    saat = {"t": 1000.0}
    monkeypatch.setattr(A.NewsActor, "tick", lambda self: (_ for _ in ()).throw(RuntimeError("yoklanamiyor")))
    monkeypatch.setattr(A.NewsActor, "persist", lambda self, zorla=False: yazim.__setitem__("n", yazim["n"] + 1))
    monkeypatch.setattr(A.time, "sleep", lambda s: saat.__setitem__("t", saat["t"] + 2))
    monkeypatch.setattr(A.time, "time", lambda: saat["t"])
    A.main(d)
    assert yazim["n"] >= 5, f"hata sürerken durum yalnız {yazim['n']} kez yazıldı"


def test_hata_bitince_sayac_sifirlanir(d, monkeypatch):
    """Geçici hata kalıcı sayılmamalı: arada bir başarılı tur olursa sayaç sıfırlanır ve süreç çıkmaz.

    KeyboardInterrupt ile durdurulur: `except Exception` onu yakalamaz, yani döngüden temiz çıkar.
    """
    from nmemobot.news import actor as A

    SINIR = 900                                  # HATA_CIKIS(300) çok üstü: sıfırlama çalışmazsa çoktan çıkardı
    tur = {"n": 0}

    def tick_arada_patla(self):
        tur["n"] += 1
        if tur["n"] >= SINIR:
            raise KeyboardInterrupt
        if tur["n"] % 10:                        # 10 turda bir başarılı
            raise RuntimeError("gecici")
        return 1

    monkeypatch.setattr(A.NewsActor, "tick", tick_arada_patla)
    monkeypatch.setattr(A.NewsActor, "persist", lambda self, zorla=False: None)
    monkeypatch.setattr(A.time, "sleep", lambda s: None)
    with pytest.raises(KeyboardInterrupt):
        A.main(d)
    assert tur["n"] == SINIR, f"arada başarı olmasına rağmen süreç {tur['n']}. turda çıktı"
