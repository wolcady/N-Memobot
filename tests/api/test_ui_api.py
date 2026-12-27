"""N6 UI-01..09: API köprüsü (dosyalardan eski şemalar), yazma uçları (botun okuduğu kontrol dosyaları), güvenlik."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from nmemobot.api.api import Api
from ui_fixture import build


@pytest.fixture
def api(tmp_path):
    build(tmp_path)
    return Api(tmp_path, {"orders_enabled": True, "strategies_enabled": True, "strategies_allowed": ["S20_SUPERTREND"],
                          "klines_fetch": False})


def get(api, path, **q):
    code, obj = api.handle("GET", path, {k: str(v) for k, v in q.items()}, None, True, False)
    assert code == 200, (path, obj)
    return obj


def post(api, path, body, local=True, remote=False):
    return api.handle("POST", path, {}, body, local, remote)


def test_trades_closed_and_open_shapes(api):
    d = get(api, "/api/trades", status="CLOSED", page_size=2)
    assert d["summary"]["completed"] == 3 and d["paging"]["pages"] == 2 and len(d["trades"]) == 2
    t = get(api, "/api/trades", status="CLOSED", page_size=50)["trades"][-1]
    assert t["direction"] == "LONG" and t["entry_price"] == 49000.0 and t["exit_price"] == 49600.0
    assert t["realized_usdt"] == 12.5 and t["entry_qty"] == 0.01 and t["stop"] == pytest.approx(48510.0)
    assert t["entry_fees_usdt"] == 0.25 and t["exit_fees_usdt"] == 0.25 and t["strategy_id"] == "S20_SUPERTREND"
    o = get(api, "/api/trades", status="OPEN")
    assert o["trades"][0]["symbol"] == "BTCUSDT" and o["trades"][0]["unrealized_usdt"] == 3.2
    dec = get(api, "/api/trades/decision", trade_id="P-0")
    assert dec["available"] and "APPROVE" in dec["summary"] and "risk_per_trade" in dec["summary"]


def test_stale_execution_is_unknown_not_zero(tmp_path):
    build(tmp_path)
    a = Api(tmp_path, {"orders_enabled": True}, clock=lambda: 9e12)
    o = get(a, "/api/trades", status="OPEN")
    assert o["available"] is False and o["trades"] == []
    r = get(a, "/api/risk/panel")
    assert r["state"] == "UNKNOWN" and r["equity"] is None and r["open_positions"] is None
    h = get(a, "/api/health")
    assert {c["name"]: c["state"] for c in h["checks"]}["WebSocket bağlantıları"] == "UNKNOWN"


def test_risk_panel_health_scan_pipeline(api):
    r = get(api, "/api/risk/panel")
    assert r["equity"] == 5000.0 and r["open_positions"] == 1 and r["kill_switch"] is None
    assert r["drawdown_pct"] == pytest.approx(0.9901, abs=1e-3) and r["limit_settings"]["effective"]["leverage"] == 3
    assert r["locks"] == {"drawdown_lock": None, "daily_lock_day": None} and r["unprotected"] == []
    h = get(api, "/api/health")
    names = {c["name"]: c["state"] for c in h["checks"]}
    assert names["saat (Binance)"] == "OK" and names["WebSocket bağlantıları"] == "WARN" and names["işlem mutabakatı"] == "OK"
    s = get(api, "/api/scan")
    assert s["count"] == 3 and s["by_quality"] == {"OK": 2, "STALE": 1} and s["excluded"][0]["symbol"] == "1000PEPEUSDT"
    p = get(api, "/api/data/pipeline")
    assert p["environment"]["cross_environment"] is True and p["subscriptions"]["unique_symbol_interval"] == 3


def test_strategies_roster_and_detail(api):
    r = get(api, "/api/strategies")
    it = {x["strategy_id"]: x for x in r["items"]}
    assert it["S20_SUPERTREND"]["active"] and it["S20_SUPERTREND"]["available"]
    assert it["S01_ALPHATREND"]["unavailable_reason"].startswith("Demo izin")
    assert it["S17_COINTEGRATION_PAIRS"]["research"] and not it["S17_COINTEGRATION_PAIRS"]["available"]
    assert it["S20_SUPERTREND"]["confidence"]["n"] == 3
    d = get(api, "/api/strategies/S20_SUPERTREND")
    assert "BTCUSDT" in d["open_positions"] and d["recent_signals"][0]["symbol"] == "BTCUSDT"


def test_pending_phase_endpoints_say_bekliyor(api):
    from nmemobot.api.api import PENDING
    for path, (ph, _) in PENDING.items():
        code, obj = api.handle("GET", path, {}, None, True, False)
        assert code == 501 and obj["pending_phase"] == ph and "BEKLİYOR" in obj["error"]


def test_kill_switch_close_limits_strategy_writes(api, tmp_path):
    assert post(api, "/api/control/kill-switch", {"on": True})[0] == 400          # operatör + not zorunlu
    c, o = post(api, "/api/control/kill-switch", {"on": True, "by": "w", "note": "test"})
    assert c == 200 and (tmp_path / "control" / "kill.flag").exists()
    assert get(api, "/api/risk/panel")["kill_switch"]["by"] == "w"
    assert post(api, "/api/control/kill-switch", {"on": False, "by": "w", "note": "x"})[0] == 200
    assert not (tmp_path / "control" / "kill.flag").exists()
    assert post(api, "/api/positions/close", {"position_id": "BTCUSDT-PERP.BINANCE-EXEC-1"})[0] == 400
    c, o = post(api, "/api/positions/close", {"position_id": "BTCUSDT-PERP.BINANCE-EXEC-1", "confirm": True}, False, True)
    assert c == 200 and (tmp_path / "control" / "close" / "BTCUSDT.req").exists()
    assert post(api, "/api/positions/close", {"position_id": "x", "confirm": True}, False, False)[0] == 403
    # limitler: yukarı da aşağı da (kullanıcı), artış not + onay ister
    c, pv = post(api, "/api/risk/limits/preview", {"env": "BINANCE_DEMO", "leverage": 5})
    assert c == 200 and pv["increase"] and pv["changes"][0]["direction"] == "INCREASE"
    assert post(api, "/api/risk/limits", {"env": "BINANCE_DEMO", "leverage": 5})[0] == 400
    c, o = post(api, "/api/risk/limits", {"env": "BINANCE_DEMO", "leverage": 5, "confirm": True, "note": "test"})
    assert c == 200 and o["effective"]["leverage"] == 5
    assert post(api, "/api/risk/limits", {"env": "LIVE", "leverage": 2})[0] == 409
    assert post(api, "/api/risk/limits", {"env": "BINANCE_DEMO", "leverage": 99, "confirm": True, "note": "x"})[0] == 400
    lim = get(api, "/api/risk/limits")
    assert lim["history"][-1]["changes"][0]["direction"] == "INCREASE"
    # strateji
    c, o = post(api, "/api/strategies/S01_ALPHATREND/active", {"active": True})
    assert c == 200 and json.loads((tmp_path / "settings" / "strategy_settings.json").read_text())["strategies"]["S01_ALPHATREND"]["active"]
    c, o = post(api, "/api/strategies/S20_SUPERTREND/settings", {"symbols": ["BTCUSDT", "NOPEUSDT"]})
    assert c == 400 and "NOPEUSDT" in o["errors"][0]
    c, o = post(api, "/api/strategies/S20_SUPERTREND/settings", {"params": {"multiplier": 2.5}, "timeframe": "1h"})
    assert c == 200 and "params" in o["changes"]
    assert post(api, "/api/strategies/S20_SUPERTREND/settings", {"params": {"bilinmeyen": 1}})[0] == 400
    c, o = post(api, "/api/strategies/bulk", {"active": True, "confirm": True})
    ss = json.loads((tmp_path / "settings" / "strategy_settings.json").read_text())["strategies"]
    assert not ss["S17_COINTEGRATION_PAIRS"]["active"]                              # araştırma hariç
    d = get(api, "/api/strategies/S20_SUPERTREND")
    assert d["config_history"]["records"]


def test_reset_lock_local_only_and_needs_lock(api, tmp_path):
    assert post(api, "/api/risk/reset-lock", {"confirm": True, "note": "n"}, False, True)[0] == 403
    assert post(api, "/api/risk/reset-lock", {"confirm": True, "note": "n"})[0] == 409
    ex = json.loads((tmp_path / "status" / "execution.json").read_text())
    ex["risk_state"]["dd_lock"] = {"since_ms": 1}
    (tmp_path / "status" / "execution.json").write_text(json.dumps(ex))
    assert post(api, "/api/risk/reset-lock", {"confirm": True, "note": "n"})[0] == 200
    assert (tmp_path / "control" / "risk" / "reset.json").exists()


def test_shutdown_token_never_readable(api, tmp_path):
    p = api.ensure_token()
    tok = p.read_text()
    assert post(api, "/api/control/shutdown", {"token": "yanlis"})[0] == 403
    for path in ("/api/app", "/api/risk/panel", "/api/binance/status", "/api/health"):
        assert tok not in json.dumps(get(api, path))
    assert post(api, "/api/control/shutdown", {"token": tok})[0] == 200
    assert (tmp_path / "control" / "durdur.flag").read_text() == "KULLANICI"


def test_guards_trailing_modes_and_backtest(api, tmp_path):
    c, o = post(api, "/api/risk/entry-guards", {"settings": {"enabled": True, "stops_in_row": 4}})
    assert c == 200 and get(api, "/api/risk/entry-guards")["settings"]["stops_in_row"] == 4
    assert post(api, "/api/risk/entry-guards", {"settings": {"yok": 1}})[0] == 400
    c, o = post(api, "/api/trailing", {"general": {"activation_r": 0.75}})
    assert c == 200 and get(api, "/api/trailing")["general"]["activation_r"] == 0.75
    c, o = post(api, "/api/modes", {"modes": {"operator_confirm": True}})
    assert c == 200 and get(api, "/api/modes")["modes"]["operator_confirm"] is True
    assert post(api, "/api/modes", {"modes": {"operator_confirm": "x"}})[0] == 400
    lst = get(api, "/api/backtest/list")
    assert lst[0]["portfolio"]["profit_factor"] == 2.0 and lst[0]["portfolio"]["net_return_pct"] == 1.2
    r = get(api, "/api/backtest/result", id="backtest_20261220T100000Z")
    assert r["singles"]["S20_SUPERTREND"]["metrics"]["win_rate_pct"] == 60.0
    c, o = post(api, "/api/backtest/run", {"symbols": ["BTCUSDT"], "strategies": ["S20_SUPERTREND"],
                                           "start": "2026-01-01", "end": "2026-01-02", "slippage_bps": 2})
    assert c == 400 and "kayma" in o["error"]


def test_http_server_security(api):
    from nmemobot.api.server import ThreadingHTTPServer, make_handler, port_in_use
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(api, ("100.64.0.0/10",), True))
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        assert port_in_use("127.0.0.1", port)
        base = f"http://127.0.0.1:{port}"
        assert json.loads(urllib.request.urlopen(base + "/api/app").read())["mode"] == "BINANCE_DEMO"
        assert b"<html" in urllib.request.urlopen(base + "/").read()[:2000].lower()
        req = urllib.request.Request(base + "/api/control/kill-switch", data=b"on=1", method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 415
        req = urllib.request.Request(base + "/api/control/kill-switch", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "Origin": "http://kotu.site"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 403
    finally:
        httpd.shutdown()


def test_data_screen_and_backup(api, tmp_path):
    m = get(api, "/api/data/market")
    assert m["available"] and len(m["symbols"]) == 3 and m["book"]["BTCUSDT"]["b10"]["imb"] == 0.0968
    assert m["liquidations"]["by_symbol"]["ETHUSDT"] == {"events": 3, "notional_usdt": 9000.0, "buy": 1, "sell": 2}
    assert m["k1"]["last"]["p95_bps"] == 2.1 and m["shards"][0]["clock_offset_ms"] == 12.0
    b = get(api, "/api/backup/status")
    assert b["configured"] is False and b["last_backup_ms"]
    assert post(api, "/api/backup/run", {})[0] == 409
    api.cfg["backup_dir"] = str(tmp_path / "yedek")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "nmemobot.log").write_text("x")
    c, r = post(api, "/api/backup/run", {})
    assert c == 200 and r["status"] == "TAMAM" and r["copied"] >= 1
    assert get(api, "/api/backup/status")["files"] >= 1


def test_news_gate_groups_and_tuning_endpoints(api, tmp_path):
    n = get(api, "/api/news/summary")
    assert n["mode"] == "SHADOW" and n["news_source"].startswith("KAPALI") and "ON" in n["modes"]
    assert post(api, "/api/news/gate", {"mode": "ON"})[0] == 400                      # confirm zorunlu
    assert post(api, "/api/news/gate", {"mode": "ON", "confirm": True}, local=False)[0] == 403
    assert post(api, "/api/news/gate", {"params": {"scheduled_overrides": [{"topic": "cpi", "start_utc": "2026-01-01T00:00:00Z"}]},
                                        "confirm": True})[0] == 400                    # kaynaksız saat yazılmaz
    code, r = post(api, "/api/news/gate", {"mode": "ON", "confirm": True})
    assert code == 200 and json.loads((tmp_path / "settings" / "news_gate.json").read_text())["mode"] == "ON"
    w = get(api, "/api/news/window-perf")
    assert set(w) >= {"INSIDE", "OUTSIDE", "UNKNOWN"} and w["UNKNOWN"]["trades"] >= 0
    g = get(api, "/api/groups")
    assert g["multileg_enabled"] is False and g["execution_groups"] == []
    t = get(api, "/api/tuning/status")
    assert t["pending"] == [] and t["job"]["state"] == "IDLE" and t["maturity_thresholds"]["max_pbo"] == 0.2
    assert post(api, "/api/tuning/approve", {"strategy": "S20_SUPERTREND", "version": 1, "confirm": True})[0] == 404
    assert post(api, "/api/tuning/run", {"strategy": "S20_SUPERTREND", "start": "2025-01-01", "oos": "2024-01-01",
                                         "end": "2025-06-01", "trials": 10})[0] == 400
    st = get(api, "/api/strategies")
    s17 = next(i for i in st["items"] if i["strategy_id"] == "S17_COINTEGRATION_PAIRS")
    assert "taşınmadı" not in (s17["unavailable_reason"] or "")


def test_risk_policy_get_save_user_only(api, tmp_path):
    code, v = api.handle("GET", "/api/risk/policy", {}, None, True, False)
    assert code == 200 and v["settings"]["mode"] == "OFF" and v["error"] is None
    code, r = api.handle("POST", "/api/risk/policy", {}, {"settings": {"mode": "SHADOW", "weekly_loss_limit_pct": 4}}, True, False)
    assert code == 200 and len(r["changes"]) == 2
    code, r = api.handle("POST", "/api/risk/policy", {}, {"settings": {"weekly_loss_limit_pct": 8}}, True, False)
    assert code == 400 and "not" in r["error"]                       # gevşetme: onay + not zorunlu
    code, r = api.handle("POST", "/api/risk/policy", {}, {"settings": {"weekly_loss_limit_pct": 8}, "confirm": True,
                                                          "note": "test aşaması"}, True, False)
    assert code == 200 and r["changes"][0]["direction"] == "INCREASE"
    code, r = api.handle("POST", "/api/risk/policy", {}, {"settings": {"es_limit_pct": 0.01}}, True, False)
    assert code == 400                                                # aralık dışı
    code, v = api.handle("GET", "/api/risk/policy", {}, None, True, False)
    assert v["version"] == 2 and v["history"][-1]["by"] == "KULLANICI:ui"


def _candles(n=40, t0=None, step=900_000, px=50000.0):
    import time
    t0 = t0 if t0 is not None else int(time.time() * 1000) - n * step
    return [{"t": t0 + i * step, "o": px + i, "h": px + i + 20, "l": px + i - 20, "c": px + i + 5, "v": 100 + i}
            for i in range(n)]


def test_figure_endpoint_closed_open_and_unknown(api, tmp_path, monkeypatch):
    """N6: grafik figürü sunucuda kurulur; açık pozisyon da açılabilir, bilinmeyen işlem 404."""
    monkeypatch.setattr(api, "candles", lambda q: {"candles": _candles(), "source": "test"})
    d = get(api, "/api/trades/figure", trade_id="P-0")
    names = {t.get("name") for t in d["figure"]["data"]}
    assert d["trade"]["status"] == "CLOSED" and {"giriş", "çıkış", "stop", "hacim"} <= names
    o = get(api, "/api/trades/figure", trade_id="BTCUSDT-PERP.BINANCE-EXEC-1")
    assert o["trade"]["status"] == "OPEN" and o["trade"]["strategy_id"] == "S20_SUPERTREND"
    onames = {t.get("name") for t in o["figure"]["data"]}
    assert "giriş" in onames and "çıkış" not in onames      # açık pozisyonun çıkışı yok
    code, _ = api.handle("GET", "/api/trades/figure", {"trade_id": "yok-boyle-bir-sey"}, None, True, False)
    assert code == 404
    code, _ = api.handle("GET", "/api/trades/figure", {"trade_id": "P-0", "interval": "3m"}, None, True, False)
    assert code == 400


def test_figure_uses_trailing_stop_steps_from_ledger(api, tmp_path, monkeypatch):
    """Takip stopu taşımaları işlem defterinden okunur ve grafikte basamak olarak çizilir."""
    import glob
    import json as _j
    f = glob.glob(str(tmp_path / "ledger" / "trades_*.jsonl"))[0]
    t = next(x for x in api.closed_trades() if x["trade_id"] == "P-0")
    with open(f, "a", encoding="utf-8") as fh:
        for ms, px in ((t["entry_ms"] + 600_000, 49100.0), (t["entry_ms"] + 1_200_000, 49250.0)):
            fh.write(_j.dumps({"t": "stop_update", "s": "BTCUSDT", "at_ms": ms, "old": "48510", "new": str(px),
                               "src": "TAKIP:ATR"}) + "\n")
    monkeypatch.setattr(api, "candles", lambda q: {"candles": _candles(), "source": "test"})
    st = next(x for x in get(api, "/api/trades/figure", trade_id="P-0")["figure"]["data"] if x.get("name") == "stop")
    assert 49250.0 in st["y"] and "TAKIP:ATR" in st["text"]
    assert st["y"][0] == pytest.approx(48510.0)             # ilk stop önce


def test_figure_draws_strategy_own_line(api, tmp_path, monkeypatch):
    """UI-22: grafikte stratejinin kendi çizgisi ve ürettiği AL/SAT sinyalleri var (kendi kodu koşturulur)."""
    t = next(x for x in api.closed_trades() if x["trade_id"] == "P-0")
    step, n = 900_000, 260
    base = {"symbol": "BTCUSDT", "interval": "15m"}
    cs, px = [], 48000.0
    for i in range(n):                                            # yönü dönen bir seyir: Supertrend sinyal üretsin
        px *= 1 + (0.0035 if (i // 40) % 2 == 0 else -0.0035)
        cs.append({"t": t["entry_ms"] - (n - i) * step + step, "o": px, "h": px * 1.004, "l": px * 0.996,
                   "c": px * 1.001, "v": 500 + i})
    monkeypatch.setattr(api, "candles", lambda q: {"candles": cs, "source": "test", **base})
    d = get(api, "/api/trades/figure", trade_id="P-0")
    names = {x.get("name") for x in d["figure"]["data"]}
    assert "Supertrend" in names, names                            # strateji çizgisi çizili
    assert d["strategy_layer"]["note"] is None and d["strategy_layer"]["params"]["period"] == 10
    assert {"strateji AL", "strateji SAT"} & names                 # kendi sinyalleri işaretli
    line = next(x for x in d["figure"]["data"] if x.get("name") == "Supertrend")
    assert len([y for y in line["y"] if y is not None]) > 200


def test_figure_says_why_strategy_line_missing(api, monkeypatch):
    """Çizgi çizilemiyorsa sebebi yazılır, sessizce boş bırakılmaz."""
    monkeypatch.setattr(api, "candles", lambda q: {"candles": _candles(12), "source": "test"})
    d = get(api, "/api/trades/figure", trade_id="P-0")
    note = d["strategy_layer"]["note"] or ""
    assert "mum" in note and not d["strategy_layer"]["lines"]      # ısınma için mum yetmiyor, sebebi yazılı
    assert any(note in str(a.get("text", "")) for a in d["figure"]["layout"].get("annotations", []))


def test_strategy_line_is_computed_from_15m_on_any_chart_interval(api, monkeypatch):
    """Grafik 1 saatlik olsa da strateji çizgisi botun kullandığı 15 dakikalık mumlardan gelir."""
    seen = []
    t = next(x for x in api.closed_trades() if x["trade_id"] == "P-0")

    def fake(q):
        seen.append(q.get("interval"))
        step = api.IV_MS[q.get("interval", "15m")]
        n = min(600, max(1, (int(q["to_ms"]) - int(q["from_ms"])) // step))
        px = 48000.0
        cs = []
        for i in range(n):
            px *= 1 + (0.0035 if (i // 40) % 2 == 0 else -0.0035)
            cs.append({"t": int(q["from_ms"]) + i * step, "o": px, "h": px * 1.004, "l": px * 0.996,
                       "c": px * 1.001, "v": 500})
        return {"candles": cs, "source": "test"}

    monkeypatch.setattr(api, "candles", fake)
    d = get(api, "/api/trades/figure", trade_id="P-0", interval="1h")
    assert d["interval"] == "1h" and "15m" in seen                 # grafik 1s, strateji katmanı 15d
    assert "Supertrend" in {x.get("name") for x in d["figure"]["data"]}
    assert t["symbol"] == "BTCUSDT"


def test_risk_shadow_does_not_compute_while_disabled(api):
    """Gölge ölçüm KAPALIYKEN hesaplamaz (canlı süreçte boşuna CPU yakmaz) ve uç ayar/geçmişi yine verir."""
    d = get(api, "/api/risk/shadow")
    assert d["settings"]["enabled"] is False and "okumaz" in d["note"]
    r = api.risk_shadow_runner().run_once()                   # zorlamasız: kapalıyken koşmaz
    assert r["ran"] is False and "kapalı" in r["note"]
