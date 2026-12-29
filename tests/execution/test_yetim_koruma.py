"""Yetim koruma kaydı temizliği (29.12.2026 baştan okuma turu).

`_protect` beş yoldan temizleniyordu (dolum, iptal, süre dolması, ret, reddetme) ama giriş emri gönderilip
HİÇBİR olay dönmezse (ağ koptu, yanıt kayboldu) kayıt sonsuza kadar kalıyordu. account_view bu kayıtları açık
pozisyon gibi sayar (26.12 düzeltmesi, doğru) — yani o sembol kalıcı olarak slot tutar ve yeni giriş
DUPLICATE_OR_EXISTING_POSITION ya da POSITION_LIMIT ile sessizce reddedilir.
"""
import types

import pytest

from nmemobot.execution.core import PROTECT_YETIM_S, ExecutionCore


class _Iid:
    def __init__(self, sym):
        self.symbol = types.SimpleNamespace(value=f"{sym}-PERP")


class _Order:
    def __init__(self, closed=True, filled=0.0, status="CANCELED"):
        self.is_closed = closed
        self.filled_qty = filled
        self.status = types.SimpleNamespace(name=status)


class _Sahte:
    """ExecutionCore'un yalnız _protect_temizle için gereken parçaları.

    ExecutionCore.__new__ kullanılamaz: nautilus Actor'ün `log` özelliği salt okunur. Metot gerçek sınıftan
    alınır, yani sınanan kod üretim kodunun aynısıdır.
    """
    _protect_temizle = ExecutionCore._protect_temizle


def kur(orders: dict):
    c = _Sahte()
    c._protect = {}
    c.log = types.SimpleNamespace(warning=lambda m: kayitlar["log"].append(m),
                                  error=lambda m: kayitlar["log"].append(m))
    c._ledger = lambda rec: kayitlar["ledger"].append(rec)
    c.cache = types.SimpleNamespace(order=lambda cid: orders.get(str(cid)))
    c.clock = types.SimpleNamespace(timestamp_ns=lambda: NOW)
    return c


NOW = 1_798_000_000 * 10**9
kayitlar = {"log": [], "ledger": []}


@pytest.fixture(autouse=True)
def temiz():
    kayitlar["log"].clear()
    kayitlar["ledger"].clear()


def test_acik_emir_kaydi_korunur():
    """Emir hâlâ açıksa kayıt kalmalı: dolarsa koruma emri ondan üretilecek."""
    c = kur({"E1": _Order(closed=False)})
    c._protect["E1"] = {"iid": _Iid("BTCUSDT"), "at_ns": NOW - 10**9}
    c._protect_temizle(NOW, {})
    assert "E1" in c._protect
    assert kayitlar["ledger"] == []


def test_kismi_dolu_emir_kaydi_korunur():
    """Kısmi doluşta koruma hâlâ gerekli; kayıt silinirse pozisyon stopsuz kalır."""
    c = kur({"E1": _Order(closed=True, filled=0.5, status="FILLED")})
    c._protect["E1"] = {"iid": _Iid("BTCUSDT"), "at_ns": NOW - 10**9}
    c._protect_temizle(NOW, {})
    assert "E1" in c._protect


def test_kapanmis_emir_pozisyon_yoksa_temizlenir():
    c = kur({"E1": _Order(closed=True, filled=0.0, status="CANCELED")})
    c._protect["E1"] = {"iid": _Iid("BTCUSDT"), "at_ns": NOW - 10**9}
    c._protect_temizle(NOW, {})
    assert "E1" not in c._protect
    assert kayitlar["ledger"][0]["t"] == "orphan_protect_cleared"
    assert "CANCELED" in kayitlar["ledger"][0]["why"]
    assert "slot tutardı" in kayitlar["log"][0]


def test_pozisyon_acildiysa_kayda_dokunulmaz():
    """Pozisyon varsa dolum yolu kaydı zaten kaldıracak; buradan silmek yarışa yol açar."""
    c = kur({"E1": _Order(closed=True, filled=1.0, status="FILLED")})
    c._protect["E1"] = {"iid": _Iid("BTCUSDT"), "at_ns": NOW - 10**9}
    c._protect_temizle(NOW, {"BTCUSDT": [object()]})
    assert "E1" in c._protect


def test_emir_hic_gorunmuyorsa_once_beklenir():
    """Emir cache'e henüz düşmemiş olabilir: hemen silmek koruma emrini kaçırır."""
    c = kur({})
    c._protect["E1"] = {"iid": _Iid("BTCUSDT"), "at_ns": NOW - int((PROTECT_YETIM_S - 30) * 1e9)}
    c._protect_temizle(NOW, {})
    assert "E1" in c._protect


def test_emir_hic_gorunmuyor_ve_eskiyse_temizlenir():
    c = kur({})
    c._protect["E1"] = {"iid": _Iid("BTCUSDT"), "at_ns": NOW - int((PROTECT_YETIM_S + 30) * 1e9)}
    c._protect_temizle(NOW, {})
    assert "E1" not in c._protect
    assert "hiç görünmedi" in kayitlar["ledger"][0]["why"]
    assert kayitlar["ledger"][0]["age_s"] >= PROTECT_YETIM_S


def test_zaman_damgasi_yoksa_simdi_sayilir():
    """Eski sürümden kalan damgasız kayıt hemen silinmemeli."""
    c = kur({})
    c._protect["E1"] = {"iid": _Iid("BTCUSDT")}
    c._protect_temizle(NOW, {})
    assert "E1" in c._protect


def test_bos_sozlukte_is_yapilmaz():
    c = kur({})
    c._protect_temizle(NOW, {})
    assert kayitlar["ledger"] == []


def test_bozuk_kimlik_kaydi_dusurmez():
    """Kimlik biçimi beklenmedikse kayıt bırakılır; istisna tüm izleyiciyi düşürmemeli."""
    def patla(cid):
        raise ValueError("gecersiz kimlik")

    c = kur({})
    c.cache = types.SimpleNamespace(order=patla)
    c._protect["bozuk"] = {"iid": _Iid("BTCUSDT"), "at_ns": NOW - 10**12}
    c._protect_temizle(NOW, {})                 # çökmemeli
    assert "bozuk" in c._protect


def test_submit_protected_zaman_damgasi_koyar():
    import inspect
    src = inspect.getsource(ExecutionCore.submit_protected)
    assert 'spec["at_ns"]' in src


def test_watch_positions_temizligi_cagirir():
    import inspect
    assert "_protect_temizle" in inspect.getsource(ExecutionCore._watch_positions)


def test_uretim_koduyla_ayni_metot():
    """Test sahte sınıf kullanıyor ama metot gerçek sınıftan alınmalı, kopyalanmamalı."""
    assert _Sahte._protect_temizle is ExecutionCore._protect_temizle


def test_esik_makul():
    assert 60 <= PROTECT_YETIM_S <= 600


# --------------------------------------------------- giriş meta sızıntısı
class _SahteMeta:
    _giris_meta_temizle = ExecutionCore._giris_meta_temizle


def kur_meta(acik=()):
    c = _SahteMeta()
    c._planned_risk = {"BTCUSDT": (50.0, "S20_SUPERTREND")}
    c._entry_meta = {"BTCUSDT": ("S20_SUPERTREND", "15m")}
    c.cache = types.SimpleNamespace(positions_open=lambda instrument_id=None: list(acik))
    return c


def _olay(sym="BTCUSDT"):
    return types.SimpleNamespace(instrument_id=_Iid(sym))


def test_emir_reddinde_meta_temizlenir():
    """Pozisyon hiç açılmadığı için on_position_closed çağrılmaz; kayıt sonsuza kadar kalıyordu."""
    c = kur_meta()
    c._giris_meta_temizle(_olay())
    assert c._planned_risk == {} and c._entry_meta == {}


def test_pozisyon_acikken_meta_korunur():
    """Kayıt gerçek pozisyona aitse silinmemeli."""
    c = kur_meta(acik=(object(),))
    c._giris_meta_temizle(_olay())
    assert "BTCUSDT" in c._planned_risk


def test_baska_sembol_etkilenmez():
    c = kur_meta()
    c._planned_risk["ETHUSDT"] = (10.0, "S01_ALPHATREND")
    c._giris_meta_temizle(_olay("BTCUSDT"))
    assert "ETHUSDT" in c._planned_risk and "BTCUSDT" not in c._planned_risk


def test_bozuk_olay_dusurmez():
    c = kur_meta()
    c._giris_meta_temizle(types.SimpleNamespace())        # instrument_id yok
    assert "BTCUSDT" in c._planned_risk                   # dokunulmadı, çökmedi


def test_ret_yollari_temizligi_cagirir():
    import inspect
    for fn in (ExecutionCore.on_order_rejected, ExecutionCore.on_order_denied):
        assert "_giris_meta_temizle" in inspect.getsource(fn), fn.__name__


# --------------------------------------------------- kontrol döngüsü dayanıklılığı
def test_kontrol_dongusu_adimlari_birbirini_dusurmez():
    """29.12.2026: adımlar art arda korumasız çağrılıyordu. Biri istisna atarsa SONRAKİLER HİÇ ÇALIŞMIYOR —
    bozuk bir reset.json yüzünden kill switch uygulanmayabilir, korumasız pozisyon kapatılmayabilir ve durum
    dosyası yazılmayabilirdi (panel 'bot yanıt vermiyor' der, sebep görünmez)."""
    import inspect
    src = inspect.getsource(ExecutionCore._on_control)
    assert "control_step_failed" in src
    assert "diğer adımlar sürüyor" in src
    # her kritik adım listede olmalı
    for fn in ("_reload_limits", "_risk_update", "_apply_kill_switch", "_watch_positions",
               "_process_manual", "_roundtrip_step", "_groups_tick", "_write_status"):
        assert fn in src, fn


def test_durum_yazimi_ayrica_sarmalanir():
    """Durum yazımı en sonda ve kendi try'ında: önceki adımların sonucunu yazabilsin."""
    import inspect
    src = inspect.getsource(ExecutionCore._on_control)
    i_dongu, i_yaz = src.index("for ad, fn in"), src.index("_write_status")
    assert i_yaz > i_dongu, "durum yazımı döngüden önce"
    assert "durum yazılamadı" in src


def test_acilis_adimlari_boti_dusurmez():
    """Bozuk trades_*.jsonl ya da tests_done.json yüzünden bot hiç açılmamalı."""
    import inspect
    src = inspect.getsource(ExecutionCore.on_start)
    assert "startup_step_failed" in src
    assert "bot açılmaya devam ediyor" in src
    for fn in ("_replay_guards", "_queue_repo_tests", "_adopt_positions"):
        assert fn in src, fn


def test_reload_limits_acilista_sarmalanmaz():
    """Limit yükleme KRİTİK: hatası limits_error'a yazılır ve giriş durur, yutulmamalı."""
    import inspect
    src = inspect.getsource(ExecutionCore.on_start)
    i_rl = src.index("self._reload_limits()")
    i_dongu = src.index("for ad, fn in")
    assert i_rl < i_dongu, "limit yükleme dayanıklılık döngüsüne alınmış"


def test_risk_sifirlama_bozuk_dosyada_kilidi_kaldirmaz():
    """Okunamayan bir dosya kullanıcının açık komutu sayılmaz: kilit OLDUĞU GİBİ kalmalı."""
    import inspect
    src = inspect.getsource(ExecutionCore._risk_reset_istegi)
    assert "KALDIRILMADI" in src
    assert "risk_manual_reset_rejected" in src
    i_red = src.index("risk_manual_reset_rejected")
    i_reset = src.index("manual_reset")
    assert i_red < i_reset, "ret yolu sıfırlamadan sonra geliyor"


# --------------------------------------------------- yetim stop değiştirme
class _SahteStop:
    _stop_replace_temizle = ExecutionCore._stop_replace_temizle


def kur_stop(orders: dict, yas_s: float):
    c = _SahteStop()
    c._stop_replacing = {"BTCUSDT": ("ESKI", "YENI")}
    c._stop_replacing_at = {"BTCUSDT": NOW - int(yas_s * 1e9)}
    c.cache = types.SimpleNamespace(order=lambda cid: orders.get(str(cid)))
    c.log = types.SimpleNamespace(warning=lambda m: kayitlar["log"].append(m))
    c._ledger = lambda rec: kayitlar["ledger"].append(rec)
    return c


def test_acik_yeni_stop_kaydi_korunur():
    c = kur_stop({"YENI": _Order(closed=False)}, 300)
    c._stop_replace_temizle(NOW)
    assert "BTCUSDT" in c._stop_replacing


def test_kapanmis_yeni_stop_kaydi_temizlenir():
    """Olay gelmezse update_stop o sembolde bir daha çalışmaz: takip stopu kalıcı durur."""
    from nmemobot.execution.core import STOP_REPLACE_YETIM_S
    c = kur_stop({"YENI": _Order(closed=True, status="REJECTED")}, 10)
    c._stop_replace_temizle(NOW)
    assert "BTCUSDT" not in c._stop_replacing
    assert c._stop_replacing_at == {}
    assert kayitlar["ledger"][0]["t"] == "orphan_stop_replace_cleared"
    assert "kalıcı dururdu" in kayitlar["log"][0]


def test_gorunmeyen_yeni_stop_once_beklenir():
    from nmemobot.execution.core import STOP_REPLACE_YETIM_S
    c = kur_stop({}, STOP_REPLACE_YETIM_S - 10)
    c._stop_replace_temizle(NOW)
    assert "BTCUSDT" in c._stop_replacing


def test_gorunmeyen_ve_eski_kayit_temizlenir():
    from nmemobot.execution.core import STOP_REPLACE_YETIM_S
    c = kur_stop({}, STOP_REPLACE_YETIM_S + 10)
    c._stop_replace_temizle(NOW)
    assert "BTCUSDT" not in c._stop_replacing
    assert "görünmedi" in kayitlar["ledger"][0]["why"]


def test_stop_degistirme_zaman_damgasi_konur():
    import inspect
    for fn in (ExecutionCore.update_stop, ExecutionCore._resize_protection):
        assert "_stop_replacing_at" in inspect.getsource(fn), fn.__name__


def test_watch_positions_stop_temizligini_cagirir():
    import inspect
    assert "_stop_replace_temizle" in inspect.getsource(ExecutionCore._watch_positions)


def test_takip_kurulumu_korumayi_dusurmez():
    """Takip stopu kurulamazsa pozisyon korunur (stop Binance'te); olay işleyicisi düşmemeli."""
    import inspect
    src = inspect.getsource(ExecutionCore.on_position_opened)
    assert "trail_start_failed" in src
    i_prot, i_trail = src.index("submit_protection"), src.index("_start_trail")
    assert i_prot < i_trail, "koruma gönderimi takip stopundan sonra"


# --------------------------------------------------- olay döngüsü blokaj ölçümü
class _SahteBlok:
    _blokaj_olc = ExecutionCore._blokaj_olc


def test_blokaj_esik_altinda_sessiz():
    from nmemobot.execution.core import BLOKAJ_UYARI_S
    c = _SahteBlok()
    c.log = types.SimpleNamespace(warning=lambda m: kayitlar["log"].append(m))
    c._ledger = lambda rec: kayitlar["ledger"].append(rec)
    c._blokaj_olc("borsa fiyatı", "BTCUSDT", BLOKAJ_UYARI_S - 0.5)
    assert kayitlar["ledger"] == [] and kayitlar["log"] == []
    assert c._blokaj_toplam > 0, "eşik altı da toplama eklenmeli"


def test_blokaj_esik_ustunde_bildirilir():
    """Olay döngüsünü bloke eden senkron istek hiçbir yerde görünmüyordu."""
    from nmemobot.execution.core import BLOKAJ_UYARI_S
    c = _SahteBlok()
    c.log = types.SimpleNamespace(warning=lambda m: kayitlar["log"].append(m))
    c._ledger = lambda rec: kayitlar["ledger"].append(rec)
    c._blokaj_olc("marjin hizalama", "ETHUSDT", BLOKAJ_UYARI_S + 1.0)
    assert kayitlar["ledger"][0]["t"] == "event_loop_blocked"
    assert kayitlar["ledger"][0]["what"] == "marjin hizalama"
    assert kayitlar["ledger"][0]["session_calls"] == 1
    assert "bloke etti" in kayitlar["log"][0]


def test_blokaj_oturum_toplami_birikir():
    c = _SahteBlok()
    c.log = types.SimpleNamespace(warning=lambda m: None)
    c._ledger = lambda rec: None
    for _ in range(3):
        c._blokaj_olc("borsa fiyatı", "X", 2.0)
    assert c._blokaj_n == 3
    assert abs(c._blokaj_toplam - 6.0) < 1e-9


def test_senkron_istekler_olculuyor():
    """İki senkron kontrol de ölçüme bağlanmalı, yoksa maliyet yine görünmez."""
    import inspect
    for fn in (ExecutionCore._venue_price_block, ExecutionCore._ensure_margin):
        assert "_blokaj_olc" in inspect.getsource(fn), fn.__name__
