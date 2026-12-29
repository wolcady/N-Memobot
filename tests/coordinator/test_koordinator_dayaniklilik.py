"""Koordinatör ve puan defteri dayanıklılığı (29.12.2026 baştan okuma turu).

Koordinatör aynı sembolde çakışan sinyaller arasında deterministik seçim yapar; puan defteri o seçimin girdisidir.
Dört kusur bulundu, dördü de aynı desenin kopyası: dosya/veri beklenen biçimde değilse çökme.
"""
import json

import pytest

from nmemobot.coordinator.coordinator import DEFAULT_POLICY, ORDER, decide_pure, load_policy
from nmemobot.coordinator.scorebook import load, score_for
import nmemobot.coordinator.scoring as SC

T = 1_798_000_000_000


def sinyal(sid, yon="LONG", kodlar=(), durum="UNRATED", puan=None, reverse=False):
    return {"strategy_id": sid, "direction": yon, "reason_codes": list(kodlar),
            "score": {"status": durum, "score": puan}, "reverse": reverse}


def girdi(signals, position=None, **kw):
    return {"symbol": "BTCUSDT", "t": T, "position": position, "signals": signals, **kw}


# ------------------------------------------------- bilinmeyen strateji
def test_bilinmeyen_strateji_cokertmez():
    """ORDER'da olmayan kod KeyError ile koordinatörü KARAR ANINDA çökertiyordu: yeni strateji eklenip bu
    listeye yazılmazsa bot sinyal geldiği anda düşerdi."""
    r = decide_pure(girdi([sinyal("S22_YENI_STRATEJI")]), DEFAULT_POLICY)
    assert r["decision_status"] == "REJECTED"
    assert r["reason_codes"] == ["UNKNOWN_STRATEGY"]


def test_bilinmeyen_sessizce_atlanmaz():
    """Reddedilenler listesinde sebebiyle görünmeli, yoksa kaybolur."""
    r = decide_pure(girdi([sinyal("S22_YENI")]), DEFAULT_POLICY)
    assert [x["strategy_id"] for x in r["rejected"]] == ["S22_YENI"]
    assert r["rejected"][0]["reason"] == "UNKNOWN_STRATEGY"


def test_bilinmeyen_varken_taninan_karar_verir():
    """Bir bozuk kayıt tüm kararı çöpe atmamalı."""
    r = decide_pure(girdi([sinyal("S22_YENI"), sinyal("S20_SUPERTREND")]), DEFAULT_POLICY)
    assert r["decision_status"] == "SELECTED"
    assert r["strategy_id"] == "S20_SUPERTREND"
    assert any(x["reason"] == "UNKNOWN_STRATEGY" for x in r["rejected"])


def test_unknown_strategy_metni_var():
    from nmemobot.coordinator.coordinator import TEXT
    assert "UNKNOWN_STRATEGY" in TEXT


def test_tum_stratejiler_order_listesinde():
    """ORDER ile gerçek strateji listesi ayrışırsa bu kusur geri döner."""
    from nmemobot.strategies.host import ALL_SIDS
    eksik = [s for s in ALL_SIDS if s not in ORDER]
    assert not eksik, f"koordinatör sırasında olmayan strateji: {eksik}"


# ------------------------------------------------- politika dosyası
@pytest.mark.parametrize("icerik", ["[1,2,3]", '"metin"', "42", '{"policy": [1,2]}', '{"policy": "x"}'])
def test_nesne_olmayan_politika_cokertmez(tmp_path, icerik):
    """except yalnız (OSError, ValueError) yakalıyordu; liste dosyada AttributeError kaçıyordu."""
    p = tmp_path / "coordinator_policy.json"
    p.write_text(icerik, encoding="utf-8")
    pol, errs = load_policy(p)          # çökmemeli
    assert errs and "okunamadı" in errs[0]
    assert pol["position_policy"] == DEFAULT_POLICY["position_policy"]


def test_bozuk_politika_otomatik_karar_vermez():
    """Geçersiz politika = fail-closed: koordinatör karar vermez."""
    r = decide_pure(girdi([sinyal("S20_SUPERTREND")]), DEFAULT_POLICY | {"position_policy": "X"})
    # config_problems çağıran tarafından geçilir; burada sözleşmeyi doğruluyoruz
    r2 = decide_pure(girdi([sinyal("S20_SUPERTREND")], config_problems=["bozuk"]), DEFAULT_POLICY)
    assert r2["reason_codes"] == ["CONFIG_INVALID"]
    assert r2["decision_status"] == "NO_TRADE"


def test_gecerli_politika_dosyasi_okunur(tmp_path):
    p = tmp_path / "coordinator_policy.json"
    p.write_text(json.dumps({"policy": {**DEFAULT_POLICY, "min_score_margin": 25.0}}), encoding="utf-8")
    pol, errs = load_policy(p)
    assert errs == []
    assert pol["min_score_margin"] == 25.0


def test_dosya_yoksa_varsayilan(tmp_path):
    pol, errs = load_policy(tmp_path / "yok.json")
    assert errs == [] and pol == DEFAULT_POLICY


def test_varsayilan_politika_gecerli():
    from nmemobot.coordinator.coordinator import validate
    assert validate(DEFAULT_POLICY) == []


# ------------------------------------------------- puan defteri
def test_nesne_olmayan_defter_none_doner(tmp_path):
    p = tmp_path / "scorebook.json"
    p.write_text("[1,2,3]", encoding="utf-8")
    assert load(p) is None


def test_bozuk_defter_her_kararda_cokertmez():
    """score_for HER KARARDA çağrılıyor (strategies/host.py): bozuk defter botu sinyal anında düşürürdü."""
    assert score_for([1, 2], "S20_SUPERTREND", "BTCUSDT", {}) == {"status": "UNRATED", "score": None}
    assert score_for({"S20_SUPERTREND|BTCUSDT": "metin"}, "S20_SUPERTREND", "BTCUSDT", {}) == \
        {"status": "UNRATED", "score": None}
    assert score_for(None, "S20_SUPERTREND", "BTCUSDT", {}) == {"status": "UNRATED", "score": None}


def test_tutarsiz_kayit_puanli_sayilmaz():
    """RATED ama puanı yok/metin: puanlı sayılırsa sıralama saçmalar."""
    cv = SC.config_version({})
    for bozuk in ({"status": "RATED", "score": None}, {"status": "RATED", "score": "yuksek"},
                  {"status": "SACMA", "score": 80}):
        kayit = {"S20_SUPERTREND|BTCUSDT": {**bozuk, "strategy_config_version": cv}}
        assert score_for(kayit, "S20_SUPERTREND", "BTCUSDT", {})["status"] == "UNRATED", bozuk


def test_saglam_kayit_okunur():
    cv = SC.config_version({})
    kayit = {"S20_SUPERTREND|BTCUSDT": {"status": "RATED", "score": 72.5, "strategy_config_version": cv}}
    assert score_for(kayit, "S20_SUPERTREND", "BTCUSDT", {}) == {"status": "RATED", "score": 72.5}


def test_ayar_surumu_degisince_unrated():
    """Başka ayar sürümünün puanı kullanılmaz."""
    kayit = {"S20_SUPERTREND|BTCUSDT": {"status": "RATED", "score": 72.5, "strategy_config_version": "baska"}}
    assert score_for(kayit, "S20_SUPERTREND", "BTCUSDT", {})["status"] == "UNRATED"


# ------------------------------------------------- puanlama doğrulaması
@pytest.mark.parametrize("alan", ["min_trades", "windows", "min_trades_per_window"])
def test_bool_esik_reddedilir(alan):
    """isinstance(True, int) doğrudur: `min_trades: true` eşiği sessizce 1 yapardı."""
    sc = dict(SC.DEFAULT_SCORING)
    sc["gates"] = dict(sc["gates"], **{alan: True})
    assert any(alan in e for e in SC.validate_scoring(sc))


def test_bool_guven_esigi_reddedilir():
    sc = dict(SC.DEFAULT_SCORING)
    sc["confidence"] = dict(sc["confidence"], medium_trades=True)
    assert any("confidence" in e for e in SC.validate_scoring(sc))


def test_varsayilan_puanlama_gecerli():
    assert SC.validate_scoring(SC.DEFAULT_SCORING) == []


def test_esit_normalizasyon_reddedilir():
    """_lin sıfıra böler; doğrulama bunu engellemeli (compute öncesi scorebook.build çağırıyor)."""
    sc = dict(SC.DEFAULT_SCORING)
    sc["normalization"] = dict(sc["normalization"], expectancy_r_min=1.0, expectancy_r_max=1.0)
    assert any("expectancy_r" in e for e in SC.validate_scoring(sc))


def test_build_gecersiz_puanlamada_hesaplamaz():
    from nmemobot.coordinator.scorebook import build
    sc = dict(SC.DEFAULT_SCORING)
    sc["normalization"] = dict(sc["normalization"], tail_r_best=2.0, tail_r_worst=2.0)
    out = build([], {}, scoring=sc)
    assert out["_meta"]["problems"], "geçersiz puanlama ile hesaplama yapıldı"
