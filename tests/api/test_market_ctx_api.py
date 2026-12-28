"""/api/strategies/market-context ucunun sözleşmesi: yalnız yerelden, onaylı, uyarıyı geri döner."""
import json

from nmemobot.api.api import Api


def test_get_varsayilan(tmp_path):
    api = Api(tmp_path)
    c, v = api.handle("GET", "/api/strategies/market-context", {}, None, True, False)
    assert c == 200
    assert v["enabled"] is True and v["strategies"] is None
    assert "S08_FUNDING_OI" in v["bagimli"]
    assert v["tum_stratejiler"]


def test_post_uzaktan_reddedilir(tmp_path):
    c, v = Api(tmp_path).handle("POST", "/api/strategies/market-context", {},
                                {"confirm": True, "strategies": []}, False, False)
    assert c == 403


def test_post_onaysiz_reddedilir(tmp_path):
    c, v = Api(tmp_path).handle("POST", "/api/strategies/market-context", {},
                                {"strategies": []}, True, False)
    assert c == 400 and "confirm" in v["error"]


def test_post_taninmayan_strateji_reddedilir(tmp_path):
    c, v = Api(tmp_path).handle("POST", "/api/strategies/market-context", {},
                                {"confirm": True, "strategies": ["S99_YOK"]}, True, False)
    assert c == 400 and "S99_YOK" in v["error"]


def test_post_gecersiz_tavan_reddedilir(tmp_path):
    for m in (0, 301, "60"):
        c, v = Api(tmp_path).handle("POST", "/api/strategies/market-context", {},
                                    {"confirm": True, "max_symbols": m}, True, False)
        assert c == 400, m


def test_post_kaydeder_ve_bagimli_uyarisini_dondurur(tmp_path):
    api = Api(tmp_path)
    c, v = api.handle("POST", "/api/strategies/market-context", {},
                      {"confirm": True, "strategies": ["S20_SUPERTREND"], "max_symbols": 25}, True, False)
    assert c == 200
    assert v["max_symbols"] == 25 and v["kaynak"] == "dosya (arayüz)"
    assert any("S08_FUNDING_OI" in u and "ÜRETMEZ" in u for u in v["uyarilar"])
    doc = json.loads((tmp_path / "settings" / "market_context.json").read_text(encoding="utf-8"))
    assert doc["by"] == "KULLANICI:ui" and doc["strategies"] == ["S20_SUPERTREND"]
    # her değişiklik kayda geçer
    assert (tmp_path / "settings" / "market_context_history.jsonl").exists()
