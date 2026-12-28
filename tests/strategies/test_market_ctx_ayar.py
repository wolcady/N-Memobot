"""Funding/OI bağlamı ayarı (data/settings/market_context.json) sözleşmesi.

28.12.2026: tavan ve kapsam sabit koda gömülüydü; kullanıcı arayüzden açıp kapatabilsin diye ayara taşındı.
Bu testler iki şeyi kilitler: (1) ayar bozuk/yoksa VARSAYILAN davranış sürer (bağlam eksikliği emir açtırmaz),
(2) funding/OI'ye BAĞIMLI strateji kapsam dışında kalırsa UYARI çıkar ama engellenmez (karar kullanıcının).
"""
import json

import pytest

from nmemobot.strategies.host import (
    ALL_SIDS,
    MARKET_CTX_BAGIMLI,
    MARKET_CTX_MAX,
    read_market_ctx,
)


def yaz(d, doc):
    (d / "settings").mkdir(parents=True, exist_ok=True)
    (d / "settings" / "market_context.json").write_text(
        doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")


def test_dosya_yoksa_varsayilan(tmp_path):
    r = read_market_ctx(tmp_path, ("S20_SUPERTREND",))
    assert r["enabled"] is True
    assert r["strategies"] is None            # None = izin listesi + bağımlılar
    assert r["max_symbols"] == MARKET_CTX_MAX
    assert r["kaynak"] == "varsayılan"
    assert r["uyarilar"] == []                # varsayılanda bağımlı zaten kapsamda


def test_bozuk_dosya_varsayilana_duser_ve_uyarir(tmp_path):
    yaz(tmp_path, "bu json degil {")
    r = read_market_ctx(tmp_path, ("S20_SUPERTREND",))
    assert (r["enabled"], r["strategies"], r["max_symbols"]) == (True, None, MARKET_CTX_MAX)
    assert r["kaynak"] == "varsayılan"
    assert any("okunamadı" in u for u in r["uyarilar"])


@pytest.mark.parametrize("m", [0, -1, 301, "60", 1.5, None])
def test_gecersiz_tavan_varsayilana_duser(tmp_path, m):
    yaz(tmp_path, {"max_symbols": m})
    r = read_market_ctx(tmp_path, None)
    assert r["max_symbols"] == MARKET_CTX_MAX
    assert r["kaynak"] == "varsayılan"


def test_gecerli_ayar_okunur(tmp_path):
    yaz(tmp_path, {"enabled": True, "strategies": ["S20_SUPERTREND"], "max_symbols": 25})
    r = read_market_ctx(tmp_path, None)
    assert r["max_symbols"] == 25
    assert r["strategies"] == ("S20_SUPERTREND",)
    assert r["kaynak"] == "dosya (arayüz)"


def test_bagimli_strateji_kapsam_disinda_uyarir_ama_engellemez(tmp_path):
    yaz(tmp_path, {"strategies": ["S20_SUPERTREND"]})
    r = read_market_ctx(tmp_path, None)
    assert r["enabled"] is True                       # kayıt KABUL edildi
    assert r["strategies"] == ("S20_SUPERTREND",)
    for sid in MARKET_CTX_BAGIMLI:
        assert any(sid in u and "ÜRETMEZ" in u for u in r["uyarilar"])


def test_bagimli_strateji_kapsamdaysa_uyari_yok(tmp_path):
    yaz(tmp_path, {"strategies": ["S20_SUPERTREND", *MARKET_CTX_BAGIMLI]})
    assert read_market_ctx(tmp_path, None)["uyarilar"] == []


def test_baglam_kapaliysa_bagimli_icin_uyari(tmp_path):
    yaz(tmp_path, {"enabled": False})
    r = read_market_ctx(tmp_path, None)
    assert r["enabled"] is False
    for sid in MARKET_CTX_BAGIMLI:
        assert any(sid in u and "KAPALI" in u for u in r["uyarilar"])


def test_taninmayan_strateji_yok_sayilir_ve_bildirilir(tmp_path):
    yaz(tmp_path, {"strategies": ["S20_SUPERTREND", "S99_OLMAYAN"]})
    r = read_market_ctx(tmp_path, None)
    assert "S99_OLMAYAN" not in r["strategies"]
    assert any("S99_OLMAYAN" in u for u in r["uyarilar"])


def test_bos_liste_kabul_edilir_hicbir_sembol_baglam_almaz(tmp_path):
    # Kullanıcı bağlamı tamamen boşaltabilmeli; bu "ayar yok" demek DEĞİL (None ile karışmamalı).
    yaz(tmp_path, {"strategies": []})
    r = read_market_ctx(tmp_path, None)
    assert r["strategies"] == ()
    assert r["strategies"] is not None


def test_bagimli_listesi_gercek_stratejilerden(tmp_path):
    # MARKET_CTX_BAGIMLI yanlış yazılırsa uyarı hiç çıkmaz; kodun var olduğunu şart koş.
    assert MARKET_CTX_BAGIMLI
    for sid in MARKET_CTX_BAGIMLI:
        assert sid in ALL_SIDS


def test_izin_listesi_none_hepsi_izinli_demek(tmp_path):
    # read_allowed sözleşmesi: allowed None = HEPSİ İZİNLİ. Burada çökmemeli, uyarı da çıkmamalı.
    r = read_market_ctx(tmp_path, None)
    assert r["uyarilar"] == []


def test_her_strateji_surumlu():
    """Her stratejinin kendi sürümü karar kayıtlarına yazılmalı.

    28.12.2026: Res.to_dict() yalnız VERSION sözlüğüne bakıyordu, o sözlük de CLASSES'tan türetildiği için
    S12-S21 orada yoktu — oysa sınıflarının kendi `version` alanı VARDI (0.1.0) ve okunmuyordu. Sonuç:
    karar kayıtlarına strategy_version: null. Kanıt Masası sürüme göre ayırmak zorunda, çünkü kod değişince
    eski işlemler eski sürümdendir ve karıştırılamaz.
    """
    import importlib

    from nmemobot.strategies import host as H
    from nmemobot.strategies.suite_strategies import Base

    eksik = []
    for sid, yol in H.PORTED.items():
        mod, cls = yol.split(":")
        C = getattr(importlib.import_module(mod), cls)
        assert issubclass(C, Base), sid
        v = getattr(C, "version", None)
        if not (isinstance(v, str) and v.count(".") == 2):
            eksik.append((sid, v))
    assert not eksik, f"sürümsüz ya da bozuk sürümlü strateji: {eksik}"


def test_res_sinifin_kendi_surumunu_yazar():
    """Sınıf sürümü VERSION sözlüğünü geçersiz kılar (sözlük yalnız yedek)."""
    import importlib

    from nmemobot.strategies import host as H

    mod, cls = H.PORTED["S20_SUPERTREND"].split(":")
    C = getattr(importlib.import_module(mod), cls)
    inst = C("BTCUSDT", {}, C.default_tf)

    class _B:
        open_ms = 0
    d = inst.res(_B()).to_dict()
    assert d["strategy_version"] == C.version, d["strategy_version"]
    assert d["strategy_version"] is not None


def test_her_strateji_koordinatorde_kayitli():
    """Koordinatör listesinde olmayan strateji sinyal üretse de çakışma çözümüne giremez."""
    import inspect

    from nmemobot.coordinator import coordinator as CO
    src = inspect.getsource(CO)
    eksik = [s for s in ALL_SIDS if s not in src]
    assert not eksik, f"koordinatörde geçmeyen strateji: {eksik}"
