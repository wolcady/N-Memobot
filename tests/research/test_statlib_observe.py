"""RES (UI-13/14): istatistik modelleri gerçek mum girdisiyle gözlem; karar yolu yok; UI uçları; Quant Lab görünümü."""
import json
import time

import numpy as np

from nmemobot.research.statlib import observe as O
from nmemobot.research.statlib.engine import StatEngine
from nmemobot.api.api import Api
from ui_fixture import build


def fake_candles(q):
    rng = np.random.default_rng(3 if q["symbol"] == "BTCUSDT" else 4)
    t1 = int(q["to_ms"])
    n = 800
    px = (50000 if q["symbol"] == "BTCUSDT" else 3000) * np.exp(np.cumsum(rng.normal(0, 0.003, n)))
    t0 = (t1 // O.BAR_MS) * O.BAR_MS - n * O.BAR_MS
    return {"candles": [{"t": t0 + i * O.BAR_MS, "c": float(p)} for i, p in enumerate(px)]}


def test_every_live_input_runs_ok():
    rng = np.random.default_rng(1)
    btc = 50000 * np.exp(np.cumsum(rng.normal(0, 0.003, 900)))
    eth = 3000 * np.exp(np.cumsum(rng.normal(0, 0.004, 900)))
    e = StatEngine(None)
    for mid, (args, _) in O.live_inputs(btc, eth).items():
        assert e.run(mid, *args, force=True)["status"] in ("OK", "INSUFFICIENT_SAMPLE"), mid
    assert not set(O.NOT_ON_PRICES) & set(O.live_inputs(btc, eth))


def test_observer_runs_only_enabled_and_writes(tmp_path):
    e = StatEngine(str(tmp_path))
    ob = O.StatObserver(tmp_path, e, fake_candles)
    assert ob.run_once()["ran"] == 0                                    # hepsi KAPALI (varsayılan)
    code, _ = e.apply({"global_enabled": True, "models": {"SM01": {"enabled": True}, "SM18": {"enabled": True, "mode": "SHADOW"},
                                                          "SM06": {"enabled": True}, "SM05": {"enabled": True},
                                                          "SM13": {"enabled": True}, "SM31": {"enabled": True}}, "confirm": True})
    assert code == 200
    r = ob.run_once()
    assert r["ran"] == 6
    lat = json.loads((tmp_path / "statlib" / "observe_latest.json").read_text(encoding="utf-8"))
    assert lat["models"]["SM18"]["result"]["status"] in ("OK", "INSUFFICIENT_SAMPLE")
    assert lat["models"]["SM31"]["status"] == "INPUT_NOT_PRICE"           # backtest girdisi uydurulmaz
    assert lat["models"]["SM01"]["n"] < 800 + 1                           # yalnız kapanmış mumlar


def test_api_stats_and_quant(tmp_path):
    build(tmp_path)
    api = Api(tmp_path, {"orders_enabled": True, "klines_fetch": False})
    api.candles = fake_candles
    c, v = api.handle("GET", "/api/stats/models", {}, None, True, False)
    assert c == 200 and v["summary"]["total"] == 35 and v["global_enabled"] is False and "fn" not in v["models"][0]
    assert api.handle("POST", "/api/stats/models", {}, {"models": {"SM01": {"mode": "ACTIVE"}}, "confirm": True}, True, False)[0] == 400
    assert api.handle("POST", "/api/stats/models", {}, {"global_enabled": True, "models": {"SM01": {"enabled": True}},
                                                        "confirm": True}, True, False)[0] == 200
    c, r = api.handle("POST", "/api/stats/observe", {}, {}, True, False)
    assert c == 200 and r["ran"] == 1
    assert api.handle("GET", "/api/stats/models", {}, None, True, False)[1]["observe"]["models"]["SM01"]["result"]["status"] == "OK"
    assert api.handle("POST", "/api/stats/test", {}, {"model_id": "SM14"}, True, False)[1]["result"]["status"] == "OK"
    c, q = api.handle("GET", "/api/quant", {}, None, True, False)
    assert c == 200 and q["live_perf_30d"]["S20_SUPERTREND"]["n"] == 3 and q["active"]["S20_SUPERTREND"] is True
    assert "stats_apply" in (tmp_path / "ui" / "audit.jsonl").read_text(encoding="utf-8")
