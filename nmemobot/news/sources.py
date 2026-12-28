"""TAŞI: wolcady/Memobot news_agent/sources.py @ 4513deb. enabled_sources: WS kaynağı çıkarıldı. Source registry.  Every entry records how its address was checked during development.

``verified`` describes the documentation check done while writing the code (via the
publisher's own page); it is NOT a live-connection result.  Live reachability is
reported separately by ``python -m news_agent.check_sources``.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    publisher: str
    tier: str                    # primary | secondary
    kind: str                    # rss | atom | feed (auto) | ics | fomc_html | binance_page | tether_page | binance_ws
    url: str
    interval: str                # rss | calendar | page
    assets: tuple = ()           # default asset scope implied by the source ("BTC", "ETH", "MACRO", "SYSTEMIC")
    topic: str = ""
    verified: str = ""
    notes: str = ""
    tags: tuple = field(default_factory=tuple)
    key_required: bool = False   # anahtar isteyen kaynak: anahtar yoksa KAPALI kalır (news/providers.py)


SOURCES: tuple[Source, ...] = (
    Source("fed_monetary", "Federal Reserve – Monetary Policy press releases", "Federal Reserve Board", "primary",
           "feed", "https://www.federalreserve.gov/feeds/press_monetary.xml", "rss", ("MACRO",), "monetary_policy",
           "listed on federalreserve.gov/feeds; RSS 2.0 (format checked on press_other.xml)"),
    Source("fed_all", "Federal Reserve – All press releases", "Federal Reserve Board", "primary",
           "feed", "https://www.federalreserve.gov/feeds/press_all.xml", "rss", ("MACRO",), "fed_all",
           "listed on federalreserve.gov/feeds"),
    Source("fomc_calendar", "FOMC meeting calendar", "Federal Reserve Board", "primary", "fomc_html",
           "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", "calendar", ("MACRO",), "fomc",
           "page checked: month + day-range per meeting, '*' = SEP meeting, no release times published"),
    Source("bls_calendar", "BLS release calendar (iCalendar)", "U.S. Bureau of Labor Statistics", "primary", "ics",
           "https://www.bls.gov/schedule/news_release/bls.ics", "calendar", ("MACRO",), "bls_schedule",
           "URL given on bls.gov schedule pages; VEVENT DTSTART;TZID=US-Eastern"),
    Source("bls_cpi", "BLS – Consumer Price Index news release", "U.S. Bureau of Labor Statistics", "primary",
           "feed", "https://www.bls.gov/feed/cpi.rss", "rss", ("MACRO",), "cpi",
           "listed on bls.gov/feed; served as Atom despite the .rss name"),
    Source("bls_empsit", "BLS – Employment Situation news release", "U.S. Bureau of Labor Statistics", "primary",
           "feed", "https://www.bls.gov/feed/empsit.rss", "rss", ("MACRO",), "empsit", "listed on bls.gov/feed"),
    Source("bls_ppi", "BLS – Producer Price Index news release", "U.S. Bureau of Labor Statistics", "primary",
           "feed", "https://www.bls.gov/feed/ppi.rss", "rss", ("MACRO",), "ppi", "listed on bls.gov/feed"),
    Source("sec_press", "SEC – Press releases", "U.S. Securities and Exchange Commission", "primary", "feed",
           "https://www.sec.gov/news/pressreleases.rss", "rss", (), "sec",
           "listed on sec.gov/about/secrss.shtml; RSS 2.0 with dc namespace; SEC fair access: <=10 req/s"),
    Source("ef_blog", "Ethereum Foundation Blog (English)", "Ethereum Foundation", "primary", "feed",
           "https://blog.ethereum.org/en/feed.xml", "rss", ("ETH",), "ethereum",
           "RSS 2.0 checked; pubDate often 00:00:00 GMT (day precision in practice)"),
    Source("bitcoincore_announcements", "Bitcoin Core – security & release announcements", "Bitcoin Core project",
           "primary", "feed", "https://bitcoincore.org/en/announcements.xml", "rss", ("BTC",), "bitcoin_core",
           "listed on bitcoincore.org/en/rss as 'Security announcements and release announcements'; RSS 2.0"),
    Source("tether_news", "Tether News", "Tether", "primary", "tether_page", "https://tether.io/news/", "page",
           ("USDT",), "tether",
           "NO official RSS URL could be confirmed; keyless page adapter reads the public listing page",
           "page structure not documented; if links cannot be extracted the source reports PARSER_ERROR"),
    Source("binance_announcements", "Binance announcements (public page)", "Binance", "primary", "binance_page",
           "https://www.binance.com/en/support/announcement", "page", ("SYSTEMIC",), "binance",
           "public page lists titles + /support/announcement/detail/<32 hex> links (checked via text rendering)",
           "keyless HTML adapter; NOT an official API.  Titles' (YYYY-MM-DD) is an event date, not a publish time"),
    Source("binance_announcements_ws", "Binance announcements (official WebSocket, API key)", "Binance", "primary",
           "binance_ws", "wss://api.binance.com/sapi/wss", "stream", ("SYSTEMIC",), "binance",
           "documented: topic com_announcement_en, HMAC-SHA256 signed params, X-MBX-APIKEY header, PING every 30s",
           "enabled only when BINANCE_API_KEY and BINANCE_API_SECRET are set"),
    Source("coindesk", "CoinDesk RSS", "CoinDesk", "secondary", "feed",
           "https://www.coindesk.com/arc/outboundfeeds/rss/", "rss", (), "news",
           "URL from CoinDesk's own RSS announcement article; live response not verified here"),
    Source("cointelegraph", "Cointelegraph RSS", "Cointelegraph", "secondary", "feed",
           "https://cointelegraph.com/rss", "rss", (), "news",
           "cointelegraph.com/editors_pick_rss checked (RSS 2.0); /rss listed by a third-party directory only"),
    # NEWS-10 toplayıcılar. ADRESTE ANAHTAR YOK: anahtar istek anında eklenir (news/providers.py), çünkü bu alan
    # arayüzün Haber Kaynakları tablosuna verilir.
    Source("cryptopanic", "CryptoPanic (toplayıcı haber akışı)", "CryptoPanic", "secondary", "cryptopanic_api",
           "https://cryptopanic.com/api/developer/v2/posts/", "rss", (), "news",
           "uç nokta ve auth_token/public parametreleri yayımlanmış istemcilerden; doküman sayfası JS ile yüklendiği "
           "için bu ortamdan okunamadı, canlı yanıt doğrulanmadı",
           "API anahtarı gerekir; ücretsiz geliştirici planının kaldırıldığı bildiriliyor. Anahtar yoksa KAPALI.",
           key_required=True),
    Source("whale_alert", "Whale Alert (zincir üstü büyük transferler)", "Whale Alert", "secondary",
           "whale_alert_api", "https://api.whale-alert.io/v1/transactions", "rss", (), "onchain",
           "docs.whale-alert.io: api_key sorgu parametresi, min_value (Ücretsiz 500k / Kişisel 100k USD), "
           "limit en fazla 100; canlı yanıt doğrulanmadı",
           "Abonelik + API anahtarı gerekir. WebSocket akışı taşınmadı (anahtarsız doğrulanamaz); REST ucu çevrilir.",
           key_required=True),
)

BY_ID = {s.id: s for s in SOURCES}


def enabled_sources(cfg, env=None, secrets_dir=None, backend=None) -> list[Source]:
    """N-Memobot: anahtarlı Binance WS kaynağı alınmaz (mainnet anahtarı yok/kilitli); kapatılanlar ayarla.

    Anahtar isteyen kaynak (NEWS-10) anahtar girilene kadar KAPALI kalır — sessizce düşmez, sebebi
    kaynak satırında 'anahtar yok' olarak görünür (bkz. news/providers.anahtar_durumu).
    """
    from nmemobot.news.providers import anahtar_var
    off = set(getattr(cfg.news, "disabled_sources", []) or [])
    return [s for s in SOURCES if s.id not in off and s.kind != "binance_ws"
            and (not s.key_required or anahtar_var(s.id, env, secrets_dir, backend))]


def interval_s(cfg, s: Source) -> float:
    n = cfg.news
    return {"rss": n.rss_interval_s, "calendar": n.calendar_interval_s, "page": n.page_interval_s}.get(
        s.interval, n.rss_interval_s)
