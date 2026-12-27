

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
