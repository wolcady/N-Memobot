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
