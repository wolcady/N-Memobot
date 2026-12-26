"""N4-09 haber kapısı: EVENT_GATED_V1 (eski policy.py TAŞI) + modlar (OFF / SHADOW varsayılan / ON) + Risk zinciri."""
import json
from pathlib import Path

import pytest

from nmemobot.news import gate as G
from nmemobot.news.policy import NewsPolicy, iso_ms

WIN = {"topic": "cpi", "start_utc": "2026-01-01T00:05:00Z", "known_from_utc": "2025-12-20T00:00:00Z",
       "source_url": "https://www.bls.gov/schedule/news_release/cpi.htm"}
P_NOCOV = {"scheduled_overrides": [WIN], "coverage_required": False}


def test_calendar_wait_window_and_release():
    p = NewsPolicy(P_NOCOV)
    r = p.evaluate("BTCUSDT", iso_ms("2026-01-01T00:00:00Z"))
    assert r["mode"] == "WAIT" and r["allowed_directions"] == [] and "NEWS_SCHEDULED_WAIT" in r["reason_codes"]
    assert p.evaluate("BTCUSDT", iso_ms("2025-12-31T23:40:00Z"))["mode"] == "NORMAL"      # 15 dk önce başlar
    assert p.evaluate("BTCUSDT", iso_ms("2026-01-01T00:30:01Z"))["mode"] == "NORMAL"      # ilk tam 15m kapanışı sonrası
    # pencere, bilindiği andan önce uygulanmaz (geriye dönük bilgi yok)
    late = NewsPolicy({"scheduled_overrides": [{**WIN, "known_from_utc": "2026-01-01T00:02:00Z"}],
                       "coverage_required": False})
    assert late.evaluate("BTCUSDT", iso_ms("2026-01-01T00:00:00Z"))["mode"] == "NORMAL"


def test_missing_news_source_is_unknown_not_no_news():
    r = NewsPolicy().evaluate("BTCUSDT", iso_ms("2026-01-01T00:00:00Z"))
    assert r["mode"] == "WAIT" and r["coverage"]["status"] == "UNKNOWN"


def test_halt_from_store_event():
    t = iso_ms("2026-01-01T12:00:00Z")
    v = {"event_id": "e1", "event_version": 1, "available_at_ms": t - 60_000, "first_seen_at_ms": t - 60_000,
         "symbols": {"BTCUSDT": {}, "ETHUSDT": {}}, "news_event_type": "EXCHANGE_MAINTENANCE", "lifecycle": "ONGOING",
         "impact": "HIGH", "verification": "PRIMARY_SUPPORTED", "claims": [], "items": [
             {"title": "Binance futures maintenance", "published_at_ms": t - 120_000, "first_seen_at_ms": t - 60_000,
              "tier": "primary"}]}
    st = G.NewsStore({"events": {"e1": {"versions": [v]}}, "coverage": {}})
    r = NewsPolicy({"coverage_required": False}).evaluate("SOLUSDT", t, news=st)       # piyasa geneli -> tarama coini
    assert r["mode"] == "HALTED" and "NEWS_HALT" in r["reason_codes"]


def test_gate_modes(tmp_path):
    gpath = Path(tmp_path) / "settings" / "news_gate.json"
    t = iso_ms("2026-01-01T00:00:00Z")
    ng = G.NewsGate(tmp_path)
    assert ng.mode == "SHADOW"                                        # varsayılan: gölge
    G.save(gpath, {"params": P_NOCOV}, "test")
    r = ng.check("BTCUSDT", "LONG", t, "S20")
    assert r["block"] == "NEWS_WAIT" and r["effective"] is None       # gölge: karar etkilenmez
    G.save(gpath, {"mode": "ON"}, "test")
    assert ng.check("BTCUSDT", "LONG", t, "S20")["effective"] == "NEWS_WAIT"
    G.save(gpath, {"mode": "OFF"}, "test")
    assert ng.check("BTCUSDT", "LONG", t, "S20") == {"gate": "OFF", "block": None, "effective": None}
    logs = [json.loads(x) for f in (Path(tmp_path) / "news").glob("gate_*.jsonl") for x in f.read_text().splitlines()]
    assert [x["gate"] for x in logs] == ["SHADOW", "ON"]
    st = json.loads((Path(tmp_path) / "status" / "news_gate.json").read_text())
    assert st["windows"] and st["windows"][0]["topic"] == "cpi"


def test_gate_rejects_unsourced_window(tmp_path):
    with pytest.raises(ValueError, match="source_url"):
        G.save(Path(tmp_path) / "n.json", {"params": {"scheduled_overrides": [{"topic": "cpi",
                                                                                "start_utc": "2026-01-01T00:00:00Z"}]}}, "t")


def test_execution_core_news_gate_on_blocks_shadow_does_not(tmp_path):
    from tests.execution.test_execution import intent, run_engine
    for mode, expect in (("SHADOW", True), ("ON", False)):
        d = Path(tmp_path) / mode
        G.save(d / "settings" / "news_gate.json", {"mode": mode, "params": P_NOCOV}, "test")
        eng, s, out, ledger = run_engine(d, [(1, "e", lambda s: s.submit_entry(intent()))], [50000.0] * 20)
        assert out["e"] is expect, mode
        rd = next(r for r in ledger if r["t"] == "risk_decision")
        assert rd["news_gate"]["block"] == "NEWS_WAIT"
        if mode == "ON":
            assert "NEWS_WAIT" in rd["reasons"]
