"""Haber ajanı yanıt vermiyorsa BİLDİRİLMELİ (panelde yazmak yetmez).

29.12.2026 sabahı: Actor 01:50'den beri ölüydü, bot 07:48'de açıldı ve 6 saat kimse fark etmedi. Panel doğru
gösteriyordu ama bakılmadıkça görünmüyor. Kapı ON olduğu için 100 denetimin 98'i engellendi, bot boşuna koştu.
"""
import json

import pytest

from nmemobot.notify.service import HABER_BAYAT_S, NotifyService


@pytest.fixture
def svc(tmp_path):
    saat = {"t": 1_798_000_000_000}
    s = NotifyService(tmp_path, clock=lambda: saat["t"])
    # Bildirim varsayılanda KAPALI (kullanıcı Telegram'ı bağlayana kadar). Testte sağlık kategorisi açılır;
    # kapalıyken hiç kuyruğa alınmaması ayrı bir testte sınanıyor.
    s.settings["enabled"] = True
    s.settings["categories"]["health"] = True
    s.settings["chat_id"] = "1"
    s._saat = saat
    return s


def yaz_durum(d, at_ms):
    (d / "news").mkdir(parents=True, exist_ok=True)
    (d / "news" / "state.json").write_text(json.dumps({"at_ms": at_ms, "coverage": {}}), encoding="utf-8")


def kapi(d, mode):
    (d / "settings").mkdir(parents=True, exist_ok=True)
    (d / "settings" / "news_gate.json").write_text(json.dumps({"mode": mode}), encoding="utf-8")


def kuyruk(s):
    return [q.get("text", "") for q in (s.state.get("queue") or [])]


def test_taze_kapsam_bildirim_yok(svc, tmp_path):
    yaz_durum(tmp_path, svc.clock() - 60_000)
    svc._haber_sagligi(stopped=False)
    assert kuyruk(svc) == []


def test_bayat_kapsam_bildirilir(svc, tmp_path):
    yaz_durum(tmp_path, svc.clock() - (HABER_BAYAT_S + 600) * 1000)
    svc._haber_sagligi(stopped=False)
    m = kuyruk(svc)
    assert m and "HABER AJANI YANIT VERMİYOR" in m[0]
    assert "30 dk" in m[0], f"süre yazılmadı: {m[0]}"


def test_kapi_acikken_giris_yok_uyarisi(svc, tmp_path):
    """Kapı ON iken bayat kapsam doğrudan 'yeni giriş yok' demektir; mesaj bunu söylemeli."""
    yaz_durum(tmp_path, svc.clock() - (HABER_BAYAT_S + 60) * 1000)
    kapi(tmp_path, "ON")
    svc._haber_sagligi(stopped=False)
    assert "YENİ GİRİŞ AÇILMIYOR" in kuyruk(svc)[0]


def test_kapi_kapaliyken_farkli_mesaj(svc, tmp_path):
    yaz_durum(tmp_path, svc.clock() - (HABER_BAYAT_S + 60) * 1000)
    kapi(tmp_path, "OFF")
    svc._haber_sagligi(stopped=False)
    m = kuyruk(svc)[0]
    assert "Kapı OFF" in m and "engellenmiyor" in m


def test_tek_bildirim_tekrar_etmez(svc, tmp_path):
    yaz_durum(tmp_path, svc.clock() - (HABER_BAYAT_S + 60) * 1000)
    svc._haber_sagligi(stopped=False)
    svc._haber_sagligi(stopped=False)
    svc._haber_sagligi(stopped=False)
    assert len(kuyruk(svc)) == 1, "aynı arıza için tekrar tekrar bildirim gitti"


def test_duzelince_haber_verilir(svc, tmp_path):
    yaz_durum(tmp_path, svc.clock() - (HABER_BAYAT_S + 60) * 1000)
    svc._haber_sagligi(stopped=False)
    yaz_durum(tmp_path, svc.clock() - 30_000)
    svc._haber_sagligi(stopped=False)
    m = kuyruk(svc)
    assert len(m) == 2 and "yeniden yanıt veriyor" in m[1]
    assert svc.state.get("haber_alert") is False


def test_bozuk_durum_dosyasi_bayat_sayilir(svc, tmp_path):
    """Okunamayan durum dosyası 'taze' sayılmamalı — eksik veri sıfır sayılmaz."""
    (tmp_path / "news").mkdir(parents=True)
    (tmp_path / "news" / "state.json").write_text("bu json degil {", encoding="utf-8")
    svc._haber_sagligi(stopped=False)
    assert kuyruk(svc) and "YANIT VERMİYOR" in kuyruk(svc)[0]
    assert "bilinmiyor" in kuyruk(svc)[0]


def test_dosya_hic_yoksa_susulur(svc, tmp_path):
    """Haber hiç kurulmamışsa alarm çalmaz: yanlış alarm, alarm yokluğundan beterdir."""
    svc._haber_sagligi(stopped=False)
    assert kuyruk(svc) == []


def test_durdurulmus_botta_alarm_yok(svc, tmp_path):
    """Kullanıcı botu bilerek durdurduysa haber ajanının susması arıza değildir."""
    yaz_durum(tmp_path, svc.clock() - (HABER_BAYAT_S + 600) * 1000)
    svc._haber_sagligi(stopped=True)
    assert kuyruk(svc) == []
    assert svc.state.get("haber_alert") is False


def test_health_haber_kontrolunu_cagirir():
    """_health içine bağlanmazsa hiç çalışmaz."""
    import inspect
    assert "_haber_sagligi" in inspect.getsource(NotifyService._health)


def test_esik_makul():
    """En yavaş kaynak saatte bir yoklanıyor; eşik çok darsa yanlış alarm, çok genişse geç haber."""
    assert 600 <= HABER_BAYAT_S <= 3600


def test_bildirim_kapaliyken_kuyruga_alinmaz(tmp_path):
    """Kullanıcı bildirimi açmadıysa uyarı gitmez — bu beklenen davranış ama panelde görünür olmalı.
    (29.12 sabahı 'gönderilen: 0' görülmesinin sebebi buydu, arıza değil.)"""
    s = NotifyService(tmp_path, clock=lambda: 1_798_000_000_000)
    assert s.settings.get("enabled") is not True, "bildirim varsayılanda açık gelmemeli"
    yaz_durum(tmp_path, 1_798_000_000_000 - (HABER_BAYAT_S + 600) * 1000)
    s._haber_sagligi(stopped=False)
    assert (s.state.get("queue") or []) == []
