"""Haber Actor (NEWS, gölge): yoklama, kapsam sağlığı, takvim, yeniden başlatma, geri çekilme, kapıyla bağ.  İçerik SENTETİK."""
import hashlib
import json

import pytest

from nmemobot.news import actor as A
from nmemobot.news import sources as S
from nmemobot.news.gate import NewsStore
from nmemobot.news.parse import ParseError, parse_feed
from nmemobot.news.policy import NewsPolicy
from news_fixtures import BINANCE_PAGE, FOMC, ICS, MALFORMED, XXE, rss

T = 1765000000000                       # 2025-12-06 (sabit)


def body_for(url):
    sid = next(s.id for s in S.SOURCES if s.url == url)
    if sid == "fomc_calendar":
        return FOMC
    if sid == "bls_calendar":
        return ICS
    if sid == "binance_announcements":
        return BINANCE_PAGE
    if sid == "tether_news":
        return b'<html><a href="/news/fixture-tether-update/">Fixture Tether corporate update article</a></html>'
    if sid == "sec_press":
        return rss([("FIXTURE SEC approves spot bitcoin ETF listing rule", "https://example.invalid/sec1", "sec-1",
                     "Fri, 05 Dec 2025 20:00:00 GMT", "fixture", [])])
    return rss([])


class Fetch:
    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def __call__(self, url, ua, timeout, etag=None, lm=None):
        sid = next(s.id for s in S.SOURCES if s.url == url)
        self.calls.append(sid)
        assert "N-Memobot" in ua
        if sid in self.fail:
            return {"latency_ms": 5, "result": "CHECK_FAILED", "failure": {"stage": "network", "detail": "x", "http_status": None}}
        b = body_for(url)
        return {"latency_ms": 5, "http_status": 200, "headers": {}, "size": len(b), "body": b.decode("utf-8"),
                "body_sha256": hashlib.sha256(b).hexdigest()}


def actor(tmp_path, fetch, t=T, enabled=True):
    if enabled:
        A.save_settings(tmp_path, {"enabled": True}, "test")
    clock = {"t": t}
    a = A.NewsActor(tmp_path, fetch=fetch, clock=lambda: clock["t"])
    return a, clock


def test_parse_rejects_malformed_and_xxe():
    with pytest.raises(ParseError):
        parse_feed(MALFORMED)
    with pytest.raises(ParseError):
        parse_feed(XXE)


def test_disabled_by_default_no_requests(tmp_path):
    f = Fetch()
    a, _ = actor(tmp_path, f, enabled=False)
    assert a.tick() == 0 and f.calls == []
    a.persist()
    st = json.loads((tmp_path / "status" / "news.json").read_text(encoding="utf-8"))
    assert st["enabled"] is False and st["sources_enabled"] == 0 and "KAPALI" in st["news_source"]


def test_poll_all_coverage_complete_and_gate_reads(tmp_path):
    f = Fetch()
    a, c = actor(tmp_path, f)
    assert a.tick() == len(S.enabled_sources(a.cfg)) == 14       # WS kaynağı yok
    a.persist()
    st = json.loads((tmp_path / "status" / "news.json").read_text(encoding="utf-8"))
    assert st["sources_healthy"] == 14 and not st["sources_failing"] and st["quality"]["state"] == "READY"
    news = NewsStore.load(tmp_path / "news" / "state.json")
    ev = NewsPolicy().evaluate("BTCUSDT", c["t"] + 1000, news=news)
    assert ev["coverage"]["status"] == "COMPLETE"
    ev2 = NewsPolicy().evaluate("SOLUSDT", c["t"] + 1000, news=news)          # taranan coin: makro profil
    assert ev2["coverage"]["scope"] == "MACRO_AND_MARKET_WIDE_ONLY"
    assert a.tick() == 0                                                     # vadesi gelmedi


def test_outage_is_not_no_news(tmp_path):
    a, c = actor(tmp_path, Fetch(fail={s.id for s in S.SOURCES}))
    a.tick()
    a.persist()
    news = NewsStore.load(tmp_path / "news" / "state.json")
    ev = NewsPolicy().evaluate("BTCUSDT", c["t"] + 1000, news=news)
    assert ev["coverage"]["status"] == "UNAVAILABLE" and ev["mode"] == "WAIT"
    st = json.loads((tmp_path / "status" / "news.json").read_text(encoding="utf-8"))
    assert st["sources_healthy"] == 0 and "sec_press" in st["sources_failing"]


def test_backoff_on_failure(tmp_path):
    a, c = actor(tmp_path, Fetch(fail={"sec_press"}))
    a.tick()
    assert a.next_due["sec_press"] - c["t"] / 1000 >= 60
    c["t"] += 61_000
    a.tick()
    assert a.fails["sec_press"] == 2 and a.next_due["sec_press"] - c["t"] / 1000 >= 60


def test_calendar_events_and_restart_dedupe(tmp_path):
    f = Fetch()
    a, c = actor(tmp_path, f, t=1767000000000)          # 2025-12-29: ocak CPI takvimde ileride
    a.tick()
    a.persist()
    news = NewsStore.load(tmp_path / "news" / "state.json")
    topics = {(v["versions"][-1].get("calendar") or {}).get("topic") for v in news.events.values()}
    assert "cpi" in topics
    wins, _ = NewsPolicy().scheduled(news, "BTCUSDT", c["t"])
    assert any(w["topic"] == "cpi" for w in wins)
    n_events = len(news.events)
    logged = (tmp_path / "news").glob("events_*.jsonl")
    assert sum(len(p.read_text(encoding="utf-8").splitlines()) for p in logged) >= n_events
    b, c2 = actor(tmp_path, f, t=1767000000000 + 120_000)     # yeniden başlatma: bilinen haber yeni sayılmaz
    b.tick()
    assert b.new_versions == [] and len(b.engine.events) == n_events


def test_settings_validation(tmp_path):
    with pytest.raises(ValueError):
        A.save_settings(tmp_path, {"disabled_sources": ["yok_boyle"]}, "t")
    with pytest.raises(ValueError):
        A.save_settings(tmp_path, {"rss_interval_s": 5}, "t")
    s = A.save_settings(tmp_path, {"disabled_sources": ["coindesk"], "enabled": True}, "t")
    a = A.NewsActor(tmp_path, fetch=Fetch(), clock=lambda: T)
    assert "coindesk" not in {x.id for x in S.enabled_sources(a.cfg)} and s["enabled"]


def test_ui_news_sources_endpoints(tmp_path):
    from nmemobot.api.api import Api
    api = Api(tmp_path, {"klines_fetch": False})
    code, v = api.handle("GET", "/api/news/sources", {}, None, True, False)
    assert code == 200 and v["enabled"] is False and len(v["sources"]) == 17 and "KAPALI" in v["news_source_live"]
    # NEWS-10: anahtar isteyen toplayıcılar listede GÖRÜNÜR ama anahtar girilene kadar kapalı (sessizce düşmez)
    anahtarli = {r["source_id"]: r for r in v["sources"] if (r.get("key") or {}).get("gerekli")}
    assert set(anahtarli) == {"cryptopanic", "whale_alert"}
    assert all(not r["enabled"] and r["key"]["girilmis"] is False for r in anahtarli.values())
    assert all("api_key" not in r["url"] and "auth_token" not in r["url"] for r in v["sources"])  # adreste anahtar yok
    assert api.handle("POST", "/api/news/sources", {}, {"rss_interval_s": 1}, True, False)[0] == 400
    assert api.handle("POST", "/api/news/sources", {}, {"enabled": True}, True, False)[0] == 200
    a = A.NewsActor(tmp_path, fetch=Fetch(), clock=lambda: T)
    a.tick()
    a.persist()
    v = api.handle("GET", "/api/news/sources", {}, None, True, False)[1]
    assert v["sources_healthy"] == 14 and v["process_alive"] in (True, False)
    s = api.handle("GET", "/api/news/summary", {}, None, True, False)[1]
    assert s["sources_enabled"] == 14 and isinstance(s["recent_events"], list)

    # Kapı SHADOW: karar etkilenmez, ama "açık olsaydı ne olurdu" bildirilir (tahmin değil, politika değerlendirmesi)
    assert s["entry"]["durum"] == "ETKISIZ" and "SHADOW" in s["entry"]["neden"]
    assert isinstance(s["entry"]["engellerdi"], bool)


def test_kapi_acikken_kapsam_yoksa_yeni_giris_engelli_gorunur(tmp_path):
    """ON + kapsam yok -> politika WAIT der; özet bunu ENGELLI olarak bildirir (sıfır işlem sürpriz olmasın)."""
    import json as _j

    from nmemobot.api.api import Api
    api = Api(tmp_path)
    (tmp_path / "settings").mkdir(parents=True, exist_ok=True)
    (tmp_path / "settings" / "news_gate.json").write_text(
        _j.dumps({"mode": "ON", "scenario": "EVENT_GATED_V1", "params": {}}), encoding="utf-8")

    s = api.handle("GET", "/api/news/summary", {}, None, True, False)[1]
    e = s["entry"]
    assert s["mode"] == "ON"
    assert e["durum"] == "ENGELLI", e                      # Haber Actor koşmuyor -> kapsam UNKNOWN -> WAIT
    assert "YENİ GİRİŞ AÇILMIYOR" in e["neden"] and "engellenmez" in e["neden"]
    assert e["kapsam"] in ("UNKNOWN", "UNAVAILABLE")

    # OFF: kapı hiç değerlendirilmez -> giriş serbest, uyarı yok
    (tmp_path / "settings" / "news_gate.json").write_text(
        _j.dumps({"mode": "OFF", "scenario": "EVENT_GATED_V1", "params": {}}), encoding="utf-8")
    s = api.handle("GET", "/api/news/summary", {}, None, True, False)[1]
    assert s["entry"]["durum"] == "ETKISIZ" and "OFF" in s["entry"]["neden"]


def test_contact_goes_into_user_agent_and_is_validated(tmp_path):
    """Resmi kaynaklar User-Agent'ta iletişim bekler: adres ayardan gelir, doğrulanır, UA'ya eklenir."""
    for bozuk in ("satır\nsonu", "sadece-metin", "x" * 130):
        with pytest.raises(ValueError):
            A.save_settings(tmp_path, {"contact": bozuk}, "t")
    s = A.save_settings(tmp_path, {"contact": "memo@ornek.com", "enabled": True}, "t")
    assert s["contact"] == "memo@ornek.com"

    uas = []

    class UAFetch(Fetch):
        def __call__(self, url, ua, timeout, etag=None, lm=None):
            uas.append(ua)
            return super().__call__(url, ua, timeout, etag, lm)

    a = A.NewsActor(tmp_path, fetch=UAFetch(), clock=lambda: T)
    a.tick()
    assert uas and all(u.endswith("memo@ornek.com") and "N-Memobot" in u for u in uas)
    assert A.save_settings(tmp_path, {"contact": ""}, "t")["contact"] == ""      # boşaltılabilir
    assert A.save_settings(tmp_path, {"contact": "https://ornek.com/iletisim"}, "t")["contact"]


def test_contact_saved_via_api_but_not_written_to_audit_log(tmp_path):
    """Uçtan kaydedilir (UI alanı), denetim kaydına adres değil yalnız 'ayarlandı mı' bilgisi geçer."""
    import json as _j

    from nmemobot.api.api import Api
    api = Api(tmp_path, {"klines_fetch": False})
    code, v = api.handle("POST", "/api/news/sources", {}, {"contact": "memo@ornek.com"}, True, False)
    assert code == 200 and v["settings"]["contact"] == "memo@ornek.com"
    assert api.handle("POST", "/api/news/sources", {}, {"contact": "yanlis"}, True, False)[0] == 400
    assert api.handle("GET", "/api/news/sources", {}, None, True, False)[1]["settings"]["contact"] == "memo@ornek.com"
    satirlar = [_j.loads(x) for x in (tmp_path / "ui" / "audit.jsonl").read_text(encoding="utf-8").splitlines()
                if x.strip()]
    ns = [r for r in satirlar if r.get("action") == "news_sources"]
    assert ns and all("memo@ornek.com" not in _j.dumps(r, ensure_ascii=False) for r in ns)
    assert [r for r in ns if r["code"] == 200][-1]["contact_set"] is True
