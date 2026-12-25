"""RISK gölge ölçümleri (RISK-001/004/006): statlib ile hesap, eksik veri UNRATED, karar yolu okumaz, varsayılan KAPALI."""
from __future__ import annotations

import math

import numpy as np
import pytest

from nmemobot.risk import shadow as S

BAR = S.BAR_MS


def _closes(n=900, seed=1):
    rng = np.random.default_rng(seed)
    t0 = 1_700_000_000_000 // BAR * BAR
    btc = 40000 * np.exp(np.cumsum(rng.normal(0, 0.003, n)))
    eth = 2000 * np.exp(np.cumsum(0.8 * np.log(np.r_[1, btc[1:] / btc[:-1]]) + rng.normal(0, 0.002, n)))
    sol = 100 * np.exp(np.cumsum(1.5 * np.log(np.r_[1, btc[1:] / btc[:-1]]) + rng.normal(0, 0.004, n)))
    mk = lambda a: [(t0 + i * BAR, float(x)) for i, x in enumerate(a)]
    return {"BTCUSDT": mk(btc), "ETHUSDT": mk(eth), "SOLUSDT": mk(sol)}


def test_compute_full_and_consistent():
    cl = _closes()
    pos = [{"symbol": "SOLUSDT", "side": 1, "notional": 600.0, "liq_px": cl["SOLUSDT"][-1][1] * 0.7, "stop": cl["SOLUSDT"][-1][1] * 0.97},
           {"symbol": "BTCUSDT", "side": -1, "notional": 300.0, "liq_px": None}]
    fund = {"SOLUSDT": [{"fundingTime": 8 * 3_600_000 * i, "fundingRate": "0.0001"} for i in range(5)],
            "BTCUSDT": [{"fundingTime": 4 * 3_600_000 * i, "fundingRate": "-0.0002"} for i in range(5)]}
    r = S.compute(pos, cl, 1000.0, list(np.random.default_rng(3).normal(1, 5, 60)), fund)
    assert r["status"] == "OK" and r["covariance"]["status"] == "OK"
    est = r["covariance"]["estimators"]
    assert set(est) == {"klasik", "ewma", "ledoit_wolf"} and all(e["status"] == "OK" for e in est.values())
    assert 0 <= r["covariance"]["shrinkage"] <= 1
    b, m = r["portfolio"]["bootstrap"]["0.95"], r["portfolio"]["monte_carlo"]["0.99"]
    assert b["es_pct"] >= b["var_pct"] > 0 and m["es_pct"] >= m["var_pct"] > 0
    assert r["portfolio"]["bootstrap"]["0.99"]["var_pct"] >= b["var_pct"]
    sol_b = r["beta"]["symbols"]["SOLUSDT"]["BTCUSDT"]["beta"]
    assert 1.2 < sol_b < 1.8                                          # sentetik beta 1,5
    assert r["capital"]["status"] == "OK" and set(r["capital"]["methods"]) == {"iid", "block"}
    f = r["funding"]
    assert f["status"] == "OK" and [x["interval_h"] for x in f["positions"]] == [8, 4]
    # uzun pozitif oranda öder; kısa negatif oranda öder (4 saatlik: günde 6)
    assert math.isclose(f["total_usdt_day"], 600 * 0.0001 * 3 + 300 * 0.0002 * 6)
    f2 = S.funding(pos, {"SOLUSDT": fund["SOLUSDT"]}, 1000.0)
    assert f2["status"] == "PARTIAL" and f2["total_usdt_day"] is None and f2["missing"] == ["BTCUSDT"]
    lq = r["liquidation"]
    assert lq["status"] == "PARTIAL" and lq["missing"] == ["BTCUSDT"] and 29 < lq["min_distance_pct"] < 31
    sc = {x["scenario"]: x for x in r["stress"]["scenarios"]}
    assert sc["BTC -20%"]["pnl_usdt"] < 0 and sc["BTC -20%"]["liquidated"] == ["SOLUSDT"]   # 1,5 x %20 = %30 -> tasfiye
    assert sc["hepsi aleyhine 10% (korelasyon 1)"]["pnl_usdt"] == pytest.approx(-90.0)


def test_missing_data_is_unrated_not_zero():
    cl = _closes(n=300)                                               # < MIN_BARS ortak mum
    pos = [{"symbol": "SOLUSDT", "side": 1, "notional": 600.0}]
    r = S.compute(pos, cl, 1000.0, [1.0] * 5, {})
    assert r["covariance"]["status"] == "UNRATED" and r["portfolio"]["status"] == "UNRATED"
    assert r["capital"]["status"] == "UNRATED" and "30" in r["capital"]["why"]
    assert r["funding"]["status"] == "UNRATED" and r["funding"]["total_usdt_day"] is None
    assert r["liquidation"]["status"] == "UNRATED"
    cl2 = _closes()
    del cl2["SOLUSDT"]                                                # pozisyonun mumu hiç yok
    r = S.compute(pos, cl2, 1000.0, [], {})
    assert r["portfolio"]["status"] == "UNRATED" and "SOLUSDT" in r["portfolio"]["why"]
    assert S.compute(pos, cl2, None, [], {})["status"] == "UNRATED"   # özsermaye bilinmiyor


def test_gap_returns_not_bridged():
    cl = _closes(n=10)
    cl["BTCUSDT"].pop(5)                                              # boşluk: 4->6 getirisi sayılmaz
    ts, R = S.aligned_returns(cl, ["BTCUSDT"])
    assert len(ts) == 7 and cl["BTCUSDT"][5][0] not in ts and R.shape == (7, 1)


def test_settings_default_off_and_runner(tmp_path):
    assert S.read_settings(tmp_path)["enabled"] is False
    cl = _closes()

    class FakeApi:
        def execution(self):
            return {"equity": 1000.0, "positions": [{"symbol": "SOLUSDT", "side": "LONG", "qty": 6.0,
                                                     "avg_px": 100.0, "liq_px": None, "stop": 97.0}]}, None

        def candles(self, q):
            return {"candles": [{"t": t, "c": c} for t, c in cl.get(q["symbol"], [])]}

        def closed_trades(self):
            return []

    now = cl["BTCUSDT"][-1][0] + BAR + 50_000
    rs = S.RiskShadow(tmp_path, FakeApi(), clock=lambda: now)
    assert rs.run_once() == {"ran": False, "note": "kapalı (Risk › Risk gölge ölçümleri)"} and not rs.due()
    assert rs.run_once(force=True)["ran"] is True                     # elle "şimdi hesapla" kapalıyken de
    lat = rs.latest()
    assert lat["status"] == "OK" and lat["positions"][0]["side"] == 1 and "GÖLGE" in lat["note"]
    S.save_settings(tmp_path, True, by="KULLANICI:test")
    rs.last_bar = None
    assert rs.due() and S.read_settings(tmp_path)["history"][-1]["enabled"] is True
    assert (tmp_path / "risk" / "shadow_latest.json").exists()


def test_decision_path_does_not_import_shadow():
    import pathlib
    root = pathlib.Path(S.__file__).resolve().parents[1]
    for mod in ("execution/core.py", "risk/engine.py", "risk/policy_ext.py", "execution/groups.py"):
        assert "risk.shadow" not in (root / mod).read_text(encoding="utf-8"), mod


def test_api_shadow_user_toggle(tmp_path):
    from nmemobot.ui.api import Api
    from ui_fixture import build
    build(tmp_path)
    api = Api(tmp_path, {"orders_enabled": True, "klines_fetch": False})
    code, v = api.handle("GET", "/api/risk/shadow", {}, None, True, False)
    assert code == 200 and v["settings"]["enabled"] is False
    code, r = api.handle("POST", "/api/risk/shadow", {}, {"enabled": "evet"}, True, False)
    assert code == 400
    code, r = api.handle("POST", "/api/risk/shadow", {}, {"enabled": True}, True, False)
    assert code == 200 and r["enabled"] is True
    code, r = api.handle("POST", "/api/risk/shadow", {}, {"run": True}, True, False)
    assert code == 200 and "run" in r                                 # sonuç ya ölçüm ya da nedenli hata (uydurma yok)
    code, v = api.handle("GET", "/api/risk/shadow", {}, None, True, False)
    assert v["settings"]["enabled"] is True and v["history"][-1]["by"] == "KULLANICI:ui"
