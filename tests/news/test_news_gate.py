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


# ---- kaynak kesildiğinde takvim önbelleğiyle devam (kullanıcı kararı 26.12.2026) ----
def _cov(cal_age_h, t):
    """Zorunlu kaynak düşmüş (kapsam UNAVAILABLE) + takvim kaynağı cal_age_h saat önce başarılı."""
    cov = {"fed_monetary": {"source_id": "fed_monetary", "required": True, "health": "CHECK_FAILED",
                            "last_success_ms": None},
           "bls_calendar": {"source_id": "bls_calendar", "required": False, "health": "STALE",
                            "last_success_ms": None if cal_age_h is None else t - int(cal_age_h * 3_600_000)}}
    return G.NewsStore({"at_ms": t, "events": {}, "coverage": {"*": cov, "BTCUSDT": cov}})


def test_coverage_lost_waits_by_default():
    """Varsayılan: kaynak kesilince yeni giriş bekler ('haber yok' bilinmiyor demektir)."""
    t = iso_ms("2026-01-05T12:00:00Z")
    r = NewsPolicy({"scheduled_overrides": [WIN]}).evaluate("BTCUSDT", t, news=_cov(2, t))
    assert r["mode"] == "WAIT" and "NEWS_COVERAGE_UNAVAILABLE" in r["reason_codes"]
    assert r["coverage"]["status"] == "UNAVAILABLE" and "fallback" not in r["coverage"]


def test_coverage_lost_with_fresh_calendar_continues():
    """Yedek açıkken taze takvim önbelleğiyle devam; kapsam kaybı kayda geçer ama giriş beklemez."""
    t = iso_ms("2026-01-05T12:00:00Z")
    p = NewsPolicy({"scheduled_overrides": [WIN], "coverage_calendar_fallback": True})
    r = p.evaluate("BTCUSDT", t, news=_cov(6, t))                 # takvim 6 saat önce çekilmiş
    assert r["mode"] == "NORMAL" and r["allowed_directions"] == ["LONG", "SHORT"]
    assert "NEWS_COVERAGE_CALENDAR_FALLBACK" in r["reason_codes"]
    assert r["coverage"]["fallback"] == "CALENDAR" and r["coverage"]["calendar_age_h"] == 6.0
    # takvim penceresi yine çalışır: yedek, takvim WAIT'ini kaldırmaz
    r2 = p.evaluate("BTCUSDT", iso_ms("2026-01-01T00:00:00Z"), news=_cov(6, iso_ms("2026-01-01T00:00:00Z")))
    assert r2["mode"] == "WAIT" and "NEWS_SCHEDULED_WAIT" in r2["reason_codes"]


def test_stale_or_missing_calendar_stops_new_entries():
    """Takvim önbelleği bayatsa ya da hiç yoksa yedek devreye girmez: yeni giriş durur."""
    t = iso_ms("2026-01-05T12:00:00Z")
    p = NewsPolicy({"scheduled_overrides": [WIN], "coverage_calendar_fallback": True, "calendar_max_age_h": 168})
    bayat = p.evaluate("BTCUSDT", t, news=_cov(200, t))            # 200 saat > 168
    assert bayat["mode"] == "WAIT" and bayat["coverage"]["fallback"] == "CALENDAR_STALE"
    assert bayat["coverage"]["calendar_age_h"] == 200.0
    yok = p.evaluate("BTCUSDT", t, news=_cov(None, t))
    assert yok["mode"] == "WAIT" and yok["coverage"]["calendar_age_h"] is None
    # haber ajanı hiç çalışmıyorsa (kapsam UNKNOWN) yedek yok: takvim yaşı bilinmiyor
    assert NewsPolicy({"coverage_calendar_fallback": True}).evaluate("BTCUSDT", t)["mode"] == "WAIT"


def test_gate_settings_validate_calendar_fallback_fields(tmp_path):
    """Takvim yedeği ayarları doğrulanır: tip ve pozitiflik (API'ye bozuk değer yazılamaz)."""
    p = tmp_path / "news_gate.json"
    G.save(p, {"params": {"coverage_calendar_fallback": True, "calendar_max_age_h": 48}}, "test")
    cfg, err = G.read(p)
    assert err is None and cfg["params"]["coverage_calendar_fallback"] is True
    assert cfg["params"]["calendar_max_age_h"] == 48
    with pytest.raises(ValueError):
        G.save(p, {"params": {"coverage_calendar_fallback": "evet"}}, "test")
    with pytest.raises(ValueError):
        G.save(p, {"params": {"calendar_max_age_h": 0}}, "test")
