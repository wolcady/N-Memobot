

def test_allowed_list_is_single_source_and_local_only(tmp_path):
    """Demo izin listesi: dosya varsa o geçerli (config değil), yalnız yerelden ve onayla değişir, kayda geçer."""
    from nmemobot.api.api import Api
    a = Api(str(tmp_path))
    a.cfg = {**a.cfg, "strategies_allowed": ["S01_ALPHATREND"]}
    assert a._allowed() == (("S01_ALPHATREND",), "config")              # dosya yokken config

    try:
        a.allowed_save({"allowed": ["S20_SUPERTREND"], "confirm": True}, False)
        raise AssertionError("uzaktan değiştirilememeli")
    except Exception as e:
        assert "127.0.0.1" in str(e)
    try:
        a.allowed_save({"allowed": ["S20_SUPERTREND"]}, True)
        raise AssertionError("onaysız kaydedilmemeli")
    except Exception as e:
        assert "confirm" in str(e)
    try:
        a.allowed_save({"allowed": ["S11_YOK"], "confirm": True}, True)
        raise AssertionError("taşınmamış strateji izin listesine girmemeli")
    except Exception as e:
        assert "taşınmamış" in str(e)

    r = a.allowed_save({"allowed": ["S20_SUPERTREND", "S04_DONCHIAN"], "confirm": True}, True)
    assert r["count"] == 2 and a._allowed() == (("S04_DONCHIAN", "S20_SUPERTREND"), "dosya")
    hist = (tmp_path / "settings" / "strategies_allowed_history.jsonl").read_text(encoding="utf-8").strip().splitlines()
    import json as _j
    h = _j.loads(hist[-1])
    assert h["old"] == ["S01_ALPHATREND"] and h["from_source"] == "config" and h["by"] == "KULLANICI:ui"

    r = a.allowed_save({"allowed": None, "confirm": True}, True)         # hepsi
    assert r["count"] is None and a._allowed() == (None, "dosya (hepsi)")


def test_ui_jobs_survive_bot_restart_and_cannot_double_start(tmp_path):
    """Arayüzden başlatılan uzun işler bot güncellenince ölmemeli; arayüz yeniden başlasa da ikincisi başlamamalı.

    28.12: Popen kendi oturumunda değildi (bekçi botu yeniden başlatınca saatlerce süren optimizasyon sessizce
    kayboluyordu) ve çakışma kontrolü yalnız süreç nesnesine bakıyordu (nesne kaybolunca iki iş aynı dosyaya yazardı)."""
    import json as _j
    import os
    import sys
    from nmemobot.api.api import Api, ApiError
    a = Api(str(tmp_path))
    d = tmp_path / "tuning"
    d.mkdir(parents=True, exist_ok=True)

    # Windows'ta /proc yok: _job_alive sürecin kimliğini doğrulayamaz ve bilinçli olarak None ("bilinmiyor")
    # döner -- "ölmüş" demek yanlış olurdu, yaşayan bir işi yarıda kalmış ilan ederdi. Linux'ta False beklenir.
    olu = None if sys.platform == "win32" else False
    assert a._job_alive(d, "opt_job") is None                      # PID dosyası yok -> bilinmiyor
    a._job_pid(d, os.getpid(), "opt_job")                          # bu süreç yaşıyor ama cmdline'ında opt_job yok
    assert a._job_alive(d, "opt_job") is olu
    a._job_pid(d, 2_147_483_000, "opt_job")                        # var olmayan PID
    assert a._job_alive(d, "opt_job") is olu
    assert a._job_alive(d, "bt_job") is None                       # başka işin PID'i sayılmaz

    (d / "_ui_status.json").write_text(_j.dumps({"state": "RUNNING", "strategy": "S20_SUPERTREND"}), encoding="utf-8")
    # Windows'ta /proc yok: _job_alive sürecin öldüğünü DOĞRULAYAMIYOR ("bilinmiyor"), bu yüzden durum
    # RUNNING kalıyor. Bu bilinçli ve güvenli yön: doğrulanamayan bir işi "yarıda kaldı" ilan etmek,
    # hâlâ koşan bir optimizasyonu yanlışlıkla ölmüş göstermek olurdu. Bot WSL'de (Linux) koşuyor,
    # Windows kurulumu yedek; orada bu ayrım yapılamıyor ve test bunu belgeliyor.
    beklenen = "RUNNING" if sys.platform == "win32" else "ERROR"
    assert a.tuning_status({})["job"]["state"] == beklenen          # süreç ölmüş: yarıda kaldı denir
    (d / "_ui_pid.json").write_text(_j.dumps({"pid": os.getpid(), "mod": "opt_job", "at_ms": 1}), encoding="utf-8")

    class Yasiyor:
        @staticmethod
        def poll():
            return None
    a.opt_proc = Yasiyor
    try:
        a.tuning_run({"strategy": "S20_SUPERTREND", "start": "2024-01-01", "oos": "2026-10-01",
                      "end": "2026-12-27", "trials": 10, "confirm": True}, True)
        raise AssertionError("koşan iş varken ikincisi başlamamalı")
    except ApiError as e:
        assert "zaten çalışıyor" in str(e)

    bt = tmp_path / "reports" / "backtest"                         # backtest tarafı da aynı korumayı kullanır
    bt.mkdir(parents=True, exist_ok=True)
    (bt / "_ui_status.json").write_text(_j.dumps({"state": "RUNNING"}), encoding="utf-8")
    (bt / "_ui_pid.json").write_text(_j.dumps({"pid": 2_147_483_000, "mod": "bt_job", "at_ms": 1}), encoding="utf-8")
    assert a.bt_status({})["state"] == "ERROR" and "yarıda kaldı" in a.bt_status({})["error"]


def test_data_jobs_only_known_jobs_local_and_confirmed(tmp_path, monkeypatch):
    """Veri işleri (geçmiş indirme, katalog) arayüzden: serbest komut yok, yalnız yerel + onay, her başlatma kayda geçer."""
    from nmemobot.api.api import Api, ApiError
    a = Api(str(tmp_path))
    a.cfg = {**a.cfg, "repo_root": str(tmp_path)}
    cagri = []

    def sahte_run(cmd, **kw):
        cagri.append(cmd)
        class R:
            returncode, stdout, stderr = 0, "katalog başladı · izlemek için: is.sh izle katalog", ""
        return R
    monkeypatch.setattr("nmemobot.api.api.subprocess.run", sahte_run)
    monkeypatch.setattr(Api, "_unit_active", lambda self, u: False)

    for kw, msg in (({"job": "katalog", "confirm": True}, "127.0.0.1"),):           # uzaktan olmaz
        try:
            a.data_jobs_start(kw, False)
            raise AssertionError("uzaktan başlatılmamalı")
        except ApiError as e:
            assert msg in str(e)
    try:
        a.data_jobs_start({"job": "katalog"}, True)
        raise AssertionError("onaysız başlamamalı")
    except ApiError as e:
        assert "confirm" in str(e)
    for kotu in ("rm -rf /", "bekci", "", "backtest"):                              # yalnız tanımlı işler
        try:
            a.data_jobs_start({"job": kotu, "confirm": True}, True)
            raise AssertionError(f"bilinmeyen iş başlamamalı: {kotu}")
        except ApiError as e:
            assert "bilinmiyor" in str(e)
    assert cagri == []                                                             # hiçbiri komut çalıştırmadı

    r = a.data_jobs_start({"job": "katalog", "confirm": True}, True)
    assert r["ok"] and cagri == [["bash", "tools/wsl/is.sh", "katalog"]]            # is.sh tek kaynak
    import json as _j
    son = _j.loads((tmp_path / "ui" / "audit.jsonl").read_text(encoding="utf-8").strip().splitlines()[-1])
    assert son["action"] == "data_job_start" and son["job"] == "katalog"

    monkeypatch.setattr(Api, "_unit_active", lambda self, u: True)                  # koşarken ikincisi olmaz
    try:
        a.data_jobs_start({"job": "katalog", "confirm": True}, True)
        raise AssertionError("koşan iş varken ikincisi başlamamalı")
    except ApiError as e:
        assert "zaten koşuyor" in str(e)


def test_data_jobs_status_does_not_invent_numbers(tmp_path, monkeypatch):
    """Eksik veri sıfır sayılmaz: manifest yoksa dosya sayısı None, systemd sorulamazsa durum UNKNOWN."""
    from nmemobot.api.api import Api
    a = Api(str(tmp_path))
    monkeypatch.setattr(Api, "_unit_active", lambda self, u: None)
    v = a.data_jobs({})
    assert v["gecmis"]["state"] == "UNKNOWN" and v["gecmis"]["files"] is None
    assert "sorulamadı" in v["gecmis"]["why"] and v["katalog"]["log_tail"] == []

    (tmp_path / "archive").mkdir(parents=True, exist_ok=True)
    (tmp_path / "archive" / "manifest.jsonl").write_text(
        '{"at_ms": 1, "status": "OK"}\n{"at_ms": 2, "status": "OK"}\n', encoding="utf-8")
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs" / "katalog.log").write_text("satir1\nsatir2\n", encoding="utf-8")
    monkeypatch.setattr(Api, "_unit_active", lambda self, u: True)
    v = a.data_jobs({})
    assert v["gecmis"]["files"] == 2 and v["gecmis"]["last"]["at_ms"] == 2
    assert v["katalog"]["state"] == "RUNNING" and v["katalog"]["log_tail"] == ["satir1", "satir2"]


def test_restart_keeps_watchdog_alive(tmp_path):
    """Yeniden başlatma: bot kapanır, bekçi açık kalır (arayüz de ayakta). Yalnız yerel + onay; anahtar istemez."""
    from nmemobot.api.api import Api, ApiError
    from nmemobot.core import supervisor as S
    a = Api(str(tmp_path))
    try:
        a.restart({"confirm": True}, False)
        raise AssertionError("uzaktan yeniden başlatılmamalı")
    except ApiError as e:
        assert "127.0.0.1" in str(e)
    try:
        a.restart({}, True)
        raise AssertionError("onaysız olmamalı")
    except ApiError as e:
        assert "confirm" in str(e)

    r = a.restart({"confirm": True, "by": "ui"}, True)
    assert r["ok"] and "yeniden açılıyor" in r["note"]
    bayrak = (tmp_path / "control" / "durdur.flag").read_text(encoding="utf-8")
    assert bayrak == S.USER_RESTART != S.USER_STOP        # durdurma bayrağından farklı: bekçi kapanmaz
    import json as _j
    son = _j.loads((tmp_path / "ui" / "audit.jsonl").read_text(encoding="utf-8").strip().splitlines()[-1])
    assert son["action"] == "restart" and son["by"] == "ui"


def test_start_bot_and_bot_state(tmp_path, monkeypatch):
    """Arayüz kendi servisindeyken bot kapalı olabilir: durum okunur ve buradan başlatılır (yalnız yerel + onay)."""
    import sys

    from nmemobot.api.api import Api, ApiError
    a = Api(str(tmp_path))
    cagri = []

    def sahte_run(cmd, **kw):
        cagri.append(cmd)
        class R:
            returncode, stdout, stderr = 0, "", ""
        return R
    monkeypatch.setattr("nmemobot.api.api.subprocess.run", sahte_run)
    monkeypatch.setattr(Api, "_unit_active", lambda self, u: False)

    try:
        a.start_bot({"confirm": True}, False)
        raise AssertionError("uzaktan başlatılmamalı")
    except ApiError as e:
        assert "127.0.0.1" in str(e)
    try:
        a.start_bot({}, True)
        raise AssertionError("onaysız başlamamalı")
    except ApiError as e:
        assert "confirm" in str(e)
    assert cagri == []

    (tmp_path / "control").mkdir(parents=True, exist_ok=True)      # eski durdurma bayrağı temizlenmeli
    (tmp_path / "control" / "durdur.flag").write_text("KULLANICI", encoding="utf-8")
    if sys.platform == "win32":
        # Bot WSL'de systemd kullanıcı servisi olarak koşuyor; Windows kurulumunda arayüzden başlatma
        # BİLİNÇLİ olarak kapalı (scripts\N_MEMOBOT_WSL_BASLAT.bat ile açılır). Davranışı atlamak yerine
        # doğrula: sessizce bir şey yapmış gibi dönmemeli.
        try:
            a.start_bot({"confirm": True, "by": "ui"}, True)
            raise AssertionError("Windows'ta arayüzden başlatma olmamalı")
        except ApiError as e:
            assert "arayüzden başlatma yok" in str(e)
        assert cagri == []
        return
    r = a.start_bot({"confirm": True, "by": "ui"}, True)
    assert r["ok"] and cagri == [["systemctl", "--user", "start", "nmemobot-bekci.service"]]
    assert not (tmp_path / "control" / "durdur.flag").exists()

    monkeypatch.setattr(Api, "_unit_active", lambda self, u: True)  # koşarken ikinci başlatma yok
    try:
        a.start_bot({"confirm": True}, True)
        raise AssertionError("koşan bekçi yeniden başlatılmamalı")
    except ApiError as e:
        assert "zaten koşuyor" in str(e)
    st = a.bot_state({})
    assert st["bekci"] == "RUNNING" and st["can_start"] is False and st["ui_own_service"] is True
    assert "bot kapalıyken de bu ekran açık kalır" in st["note"]

    monkeypatch.setattr(Api, "_unit_active", lambda self, u: None)  # systemd sorulamadı: uydurma yok
    st = a.bot_state({})
    assert st["bekci"] == "UNKNOWN" and st["can_start"] is False
