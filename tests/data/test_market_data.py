"""N1 piyasa verisi: evren, REST yardımcısı, Actor mantığı (ağsız; Actor build edilmiş node üzerinden, başlatılmadan)."""
import copy
import io
import json

import pytest
import yaml
from nautilus_trader.model.data import Bar
from nautilus_trader.model.objects import Price, Quantity

from nmemobot.core import node as nodemod
from nmemobot.data.market_data import NS, LagHist, SymState, bar_type_for
from nmemobot.data.binance_rest import BinanceRest, RestError, measure_clock_offset_ms
from nmemobot.core.settings import DEFAULT_CONFIG, deep_merge, parse_settings
from nmemobot.data.universe import archive_universe, build_universe, select_members

BASE = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))

EXINFO = {"symbols": [
    {"symbol": s, "contractType": "PERPETUAL", "status": "TRADING", "quoteAsset": "USDT"} for s in
    ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "INITUSDT")
] + [{"symbol": "BTCUSDT_261231", "contractType": "CURRENT_QUARTER", "status": "TRADING", "quoteAsset": "USDT"},
     {"symbol": "OLDUSDT", "contractType": "PERPETUAL", "status": "SETTLING", "quoteAsset": "USDT"}]}
TICKERS = [{"symbol": "BTCUSDT", "quoteVolume": "9e9"}, {"symbol": "ETHUSDT", "quoteVolume": "5e9"},
           {"symbol": "SOLUSDT", "quoteVolume": "3e9"}, {"symbol": "XRPUSDT", "quoteVolume": "2e9"},
           {"symbol": "DOGEUSDT", "quoteVolume": "bozuk"}, {"symbol": "INITUSDT", "quoteVolume": "1e6"},
           {"symbol": "BTCUSDT_261231", "quoteVolume": "1e12"}, {"symbol": "OLDUSDT", "quoteVolume": "1e12"}]


# ------------------------------------------------------------------ evren
def test_build_universe_filters_and_never_zero_fills():
    rows, problems = build_universe(EXINFO, TICKERS)
    assert [r["symbol"] for r in rows] == ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "INITUSDT"]
    assert rows[0]["rank"] == 1 and "QUOTE_VOLUME_UNPARSEABLE:1" in problems      # DOGE: sıfır sayılmadı


def test_build_universe_schema_errors():
    assert build_universe({}, [])[1] == ["EXCHANGE_INFO_SCHEMA"]
    assert build_universe(EXINFO, None)[1] == ["TICKER_24HR_SCHEMA"]


def test_select_members_core_size_and_hysteresis():
    rows, _ = build_universe(EXINFO, TICKERS)
    core = ("BTCUSDT", "ETHUSDT")
    m, add, rem = select_members(rows, set(), core, size=3, hysteresis=0)
    assert m == {"BTCUSDT", "ETHUSDT", "SOLUSDT"} and add == m and rem == set()
    # INITUSDT (sıra 5) evrende: size=3 + histerezis 2 = 5 içinde kaldığı için tutulur
    m2, add2, rem2 = select_members(rows, {"BTCUSDT", "ETHUSDT", "INITUSDT"}, core, size=3, hysteresis=2)
    assert m2 == {"BTCUSDT", "ETHUSDT", "INITUSDT"} and not add2 and not rem2
    m3, add3, rem3 = select_members(rows, {"BTCUSDT", "ETHUSDT", "INITUSDT"}, core, size=3, hysteresis=0)
    assert rem3 == {"INITUSDT"} and add3 == {"SOLUSDT"}


def test_core_kept_even_if_not_listed():
    m, _, _ = select_members([], set(), ("BTCUSDT", "ETHUSDT"), size=100)
    assert m == {"BTCUSDT", "ETHUSDT"}


def test_archive_only_on_change(tmp_path):
    rows, _ = build_universe(EXINFO, TICKERS)
    p1 = archive_universe(str(tmp_path), 1_798_000_000_000, {"BTCUSDT", "ETHUSDT"}, rows)
    assert p1 and archive_universe(str(tmp_path), 1_798_000_300_000, {"BTCUSDT", "ETHUSDT"}, rows) is None
    archive_universe(str(tmp_path), 1_798_000_600_000, {"BTCUSDT", "SOLUSDT"}, rows)
    lines = [json.loads(x) for x in open(p1, encoding="utf-8")]
    assert lines[-1]["added"] == ["SOLUSDT"] and lines[-1]["removed"] == ["ETHUSDT"]


# ------------------------------------------------------------------ REST
class FakeResp:
    def __init__(self, body, weight="10"):
        self._b, self.headers = json.dumps(body).encode(), {"X-MBX-USED-WEIGHT-1M": weight}

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_rest_get_and_weight():
    seen = []
    r = BinanceRest("MAINNET", opener=lambda req, timeout: (seen.append(req.full_url), FakeResp({"serverTime": 5}))[1])
    assert r.server_time_ms() == 5 and r.used_weight == 10
    assert seen == ["https://fapi.binance.com/fapi/v1/time"]
    assert BinanceRest("DEMO").base == "https://demo-fapi.binance.com"
    with pytest.raises(ValueError):
        BinanceRest("LIVE")


def test_rest_errors_raise():
    def boom(req, timeout):
        raise OSError("ağ yok")
    with pytest.raises(RestError):
        BinanceRest(opener=boom).server_time_ms()


def test_clock_offset_midpoint():
    ticks = iter([100.000, 100.010, 200.000, 200.100])      # ilk örnek rtt 10 ms, ikinci 100 ms

    class R:
        calls = iter([100_005 + 112, 200_050 + 999])

        def server_time_ms(self, **kw):
            return next(self.calls)
    off = measure_clock_offset_ms(R(), samples=2, clock=lambda: next(ticks))
    assert off == {"offset_ms": 112.0, "rtt_ms": 10.0}        # düşük rtt'li örnek seçildi; yerel 112 ms geride


# ------------------------------------------------------------------ Actor mantığı
@pytest.fixture
def actor(tmp_path, monkeypatch):
    monkeypatch.setenv(nodemod.DEMO_KEY_ENV, "TESTKEY_ORNEK_0000000")
    monkeypatch.setenv(nodemod.DEMO_SECRET_ENV, "TESTSECRET_ORNEK_000000")
    r = deep_merge(copy.deepcopy(BASE), {"market_data": {"shards": 1}, "paths": {"data_dir": str(tmp_path / "data"),
                                                    "log_dir": str(tmp_path / "data" / "logs"),
                                                    "secrets_dir": str(tmp_path / "data" / "secrets")}})
    n = nodemod.build_node(parse_settings(r, root=tmp_path))
    a = n.trader.actors()[0]
    a.requests = []
    a.request_bars = lambda bt, start=None, end=None, limit=0, **k: a.requests.append((str(bt), start, end, limit))
    yield a
    n.dispose()


def mkbar(bt, close_ns):
    p, q = Price.from_str("100.0"), Quantity.from_str("1.0")
    return Bar(bt, p, p, p, p, q, close_ns, close_ns + 50 * 1_000_000)


def test_gap_detected_and_backfill_requested_then_filled(actor):
    iid = actor.cache  # noqa: F841  (cache erişilebilir)
    from nautilus_trader.model.identifiers import InstrumentId
    st = SymState(InstrumentId.from_str("BTCUSDT-PERP.BINANCE"))
    actor.syms["BTCUSDT"] = st
    bt = bar_type_for("BTCUSDT-PERP.BINANCE", 15)
    actor._bt_tf[bt] = 15
    step = 15 * 60 * NS
    t0 = 1_798_000_000 * NS
    actor._check_continuity(st, 15, mkbar(bt, t0), live=True)
    actor._check_continuity(st, 15, mkbar(bt, t0 + 3 * step), live=True)          # 2 mum eksik
    assert actor._counts["gaps"] == 1 and len(actor.requests) == 1
    assert actor._pending_gaps[("BTCUSDT", 15)] == {t0 + step, t0 + 2 * step}
    actor.on_historical_data(mkbar(bt, t0 + step))
    actor.on_historical_data(mkbar(bt, t0 + 2 * step))
    assert ("BTCUSDT", 15) not in actor._pending_gaps
    recs = [json.loads(x) for x in actor._metrics_buf]
    assert [r["kind"] for r in recs if r["t"] == "event"] == ["gap", "gap_filled"]


def test_dup_vs_warmup_same_bar(actor):
    from nautilus_trader.model.identifiers import InstrumentId
    st = SymState(InstrumentId.from_str("ETHUSDT-PERP.BINANCE"))
    actor.syms["ETHUSDT"] = st
    bt = bar_type_for("ETHUSDT-PERP.BINANCE", 60)
    actor._bt_tf[bt] = 60
    t0 = 1_798_000_000 * NS
    actor.on_historical_data(mkbar(bt, t0))                 # ısınma bu mumu getirdi
    actor._check_continuity(st, 60, mkbar(bt, t0), live=True)  # canlı aynı mum: tekrar SAYILMAZ
    assert actor._counts["dups"] == 0
    actor._check_continuity(st, 60, mkbar(bt, t0), live=True)  # canlı ikinci kez: tekrar
    assert actor._counts["dups"] == 1


def test_bar_types_hour_naming():
    assert str(bar_type_for("BTCUSDT-PERP.BINANCE", 240)) == "BTCUSDT-PERP.BINANCE-4-HOUR-LAST-EXTERNAL"
    assert str(bar_type_for("BTCUSDT-PERP.BINANCE", 15)) == "BTCUSDT-PERP.BINANCE-15-MINUTE-LAST-EXTERNAL"


def test_stale_classification(actor):
    from nautilus_trader.model.identifiers import InstrumentId
    now = 10_000 * NS
    for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        st = SymState(InstrumentId.from_str(f"{s}-PERP.BINANCE"))
        st.subscribed_at_ns = now - 300 * NS
        st.last_mark_ns = st.last_quote_ns = st.last_book_ns = now - 1 * NS
        actor.syms[s] = st
    actor.syms["SOLUSDT"].last_mark_ns = now - 20 * NS        # yalnız SOL mark bayat
    actor._check_stale(now)
    ev = [json.loads(x) for x in actor._metrics_buf if '"stale_start"' in x]
    assert len(ev) == 1 and ev[0]["cause"] == "SYMBOL" and ev[0]["stream"] == "mark"
    for st in actor.syms.values():                              # hepsi bayat -> bağlantı
        st.last_mark_ns = now - 20 * NS
    actor._metrics_buf.clear()
    actor._check_stale(now)
    ev = [json.loads(x) for x in actor._metrics_buf if '"stale_start"' in x]
    assert ev and all(e["cause"] == "CONNECTION" for e in ev)
    actor.syms["BTCUSDT"].last_mark_ns = now                    # toparlandı
    actor._check_stale(now)
    assert any('"stale_end"' in x for x in actor._metrics_buf)


def test_universe_result_applies_and_queues_subscriptions(actor):
    rows, problems = build_universe(EXINFO, TICKERS, 4)
    actor._results.put(("universe", (1_798_000_000_000, rows, problems)))
    actor._drain_results()
    assert actor.members == {"BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "INITUSDT"}   # size=100: uygunların hepsi
    queued = {s for op, s in actor._sub_q if op == "sub"}
    assert {"SOLUSDT", "XRPUSDT"} <= queued


def test_lag_hist():
    h = LagHist()
    for v in (0.5, 3, 7000):
        h.add(v)
    snap = h.snapshot_reset()
    assert snap["n"] == 3 and snap["counts"][0] == 1 and snap["counts"][-1] == 1 and snap["max_ms"] == 7000
    assert h.n == 0


# ------------------------------------------------------------------ N1-06 / N1-07
from nmemobot.data.market_extras import compare_filters, compare_marks, symbol_filters  # noqa: E402


def test_compare_marks_bps_and_missing():
    main = [{"symbol": "BTCUSDT", "markPrice": "50000"}, {"symbol": "ETHUSDT", "markPrice": "2000"},
            {"symbol": "XUSDT", "markPrice": "bozuk"}]
    demo = [{"symbol": "BTCUSDT", "markPrice": "50005"}, {"symbol": "ETHUSDT", "markPrice": "2000"},
            {"symbol": "XUSDT", "markPrice": "1"}]
    d = compare_marks(main, demo)
    assert round(d["BTCUSDT"], 3) == 1.0 and d["ETHUSDT"] == 0.0 and "XUSDT" not in d
    assert set(compare_marks(main, demo, {"ETHUSDT"})) == {"ETHUSDT"}


def _info(tick):
    return {"symbols": [{"symbol": "BTCUSDT", "contractType": "PERPETUAL", "quoteAsset": "USDT", "status": "TRADING",
                         "filters": [{"filterType": "PRICE_FILTER", "tickSize": tick},
                                     {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001"},
                                     {"filterType": "MIN_NOTIONAL", "notional": "100"}]}]}


def test_compare_filters():
    assert symbol_filters(_info("0.10"))["BTCUSDT"]["tickSize"] == "0.10"
    same = compare_filters(_info("0.10"), _info("0.10"), {"BTCUSDT", "ETHUSDT"})
    assert same == {"checked": 1, "missing_on_demo": [], "mismatches": {}}
    diff = compare_filters(_info("0.10"), _info("0.01"), {"BTCUSDT"})
    assert diff["mismatches"]["BTCUSDT"]["tickSize"] == {"mainnet": "0.10", "demo": "0.01"}
    assert compare_filters(_info("0.1"), {"symbols": []}, {"BTCUSDT"})["missing_on_demo"] == ["BTCUSDT"]


def _pacing(a, n=3):
    calls = []
    a._subscribe_symbol = lambda s: calls.append(s) or True
    for s in ("SOLUSDT", "XRPUSDT", "INITUSDT")[:n]:
        a._sub_q.append(("sub", s))

    class Ev:
        ts_event = a.clock.timestamp_ns()
    a._on_tick(Ev())
    return calls


def test_subscription_batched_mode_all_in_one_tick(actor):
    """Toplu yama açık (varsayılan): sn'de 50 coin -> 3 coin tek turda."""
    assert actor.config.ws_batch is True and actor.streams_per_symbol() == 7
    assert _pacing(actor) == ["SOLUSDT", "XRPUSDT", "INITUSDT"]


def test_subscription_pacing_without_batch(tmp_path, monkeypatch):
    """Yama kapalı: coin başı 7 akış, bütçe 6 msj/sn -> tur başına 1 coin (market 5 + public 2 mesaj)."""
    monkeypatch.setenv(nodemod.DEMO_KEY_ENV, "TESTKEY_ORNEK_0000000")
    monkeypatch.setenv(nodemod.DEMO_SECRET_ENV, "TESTSECRET_ORNEK_000000")
    r = deep_merge(copy.deepcopy(BASE), {"market_data": {"shards": 1}, "paths": {"data_dir": str(tmp_path / "data"),
                                                    "log_dir": str(tmp_path / "data" / "logs"),
                                                    "secrets_dir": str(tmp_path / "data" / "secrets")},
                                          "market_data": {"ws_batch_subscriptions": False}})
    n = nodemod.build_node(parse_settings(r, root=tmp_path))
    try:
        a = [x for x in n.trader.actors() if type(x).__name__ == "MarketData"][0]
        assert a.config.ws_batch is False
        assert _pacing(a) == ["SOLUSDT"] and len(a._sub_q) == 2
    finally:
        n.dispose()

def _trade(iid, tid, ts_ns, qty="1.000"):
    from nautilus_trader.model.data import TradeTick
    from nautilus_trader.model.enums import AggressorSide
    from nautilus_trader.model.identifiers import TradeId
    return TradeTick(iid, Price.from_str("100.0"), Quantity.from_str(qty), AggressorSide.BUYER,
                     TradeId(str(tid)), ts_ns, ts_ns + 1_000_000)


def test_agg_gap_and_kline_trade_reconciliation(actor):
    from nautilus_trader.model.identifiers import InstrumentId
    iid = InstrumentId.from_str("BTCUSDT-PERP.BINANCE")
    st = SymState(iid)
    step = 15 * 60 * NS
    b = 1_798_000_200 * NS // step * step                   # 15m kova başı
    st.subscribed_at_ns = b - 10 * NS
    actor.syms["BTCUSDT"] = st
    actor.on_trade_tick(_trade(iid, 100, b + NS))
    actor.on_trade_tick(_trade(iid, 101, b + 2 * NS, "2.000"))
    actor.on_trade_tick(_trade(iid, 105, b + 3 * NS))         # 102-104 kaçtı
    assert st.agg_gaps == 1 and st.missing_trades == 3
    vol_raw = Quantity.from_str("4.000").raw                  # kline hacmi = 1 + 2 + 1
    actor._recon_q.append((0, "BTCUSDT", b, vol_raw, b + step - 1_000_000))
    actor._process_recon(1)
    assert actor._counts["recon_total"] == 1 and actor._counts["recon_match"] == 1
    actor.on_trade_tick(_trade(iid, 106, b + step + NS))      # sonraki kova: kline 5 ama trade 1 -> uyuşmazlık
    actor._recon_q.append((0, "BTCUSDT", b + step, Quantity.from_str("5.000").raw, b + 2 * step - 1_000_000))
    actor._process_recon(1)
    assert actor._counts["recon_total"] == 2 and actor._counts["recon_match"] == 1
    assert any('"recon_mismatch"' in x for x in actor._metrics_buf)


def test_recon_partial_bucket_not_counted(actor):
    from nautilus_trader.model.identifiers import InstrumentId
    iid = InstrumentId.from_str("ETHUSDT-PERP.BINANCE")
    st = SymState(iid)
    step = 15 * 60 * NS
    b = 1_798_000_200 * NS // step * step
    st.subscribed_at_ns = b + 60 * NS                         # kova ortasında abone olundu
    actor.syms["ETHUSDT"] = st
    actor.on_trade_tick(_trade(iid, 1, b + 70 * NS))
    actor._recon_q.append((0, "ETHUSDT", b, Quantity.from_str("9.000").raw, b + step - 1_000_000))
    actor._process_recon(1)
    assert actor._counts["recon_total"] == 0 and actor._counts["recon_partial"] == 1


# ------------------------------------------------------------------ DATA-010: defter + likidasyon
def test_book_features_from_cache(actor):
    from nautilus_trader.model.book import OrderBook
    from nautilus_trader.model.data import BookOrder
    from nautilus_trader.model.enums import BookType, OrderSide
    from nautilus_trader.model.identifiers import InstrumentId
    iid = InstrumentId.from_str("BTCUSDT-PERP.BINANCE")
    st = SymState(iid)
    assert actor.book_features(st) is None                        # defter yok: uydurma yok
    book = OrderBook(iid, BookType.L2_MBP)
    for side, px, q in [(OrderSide.BUY, "99.95", "2"), (OrderSide.BUY, "99.50", "3"),
                        (OrderSide.SELL, "100.05", "1"), (OrderSide.SELL, "101.00", "5")]:
        book.add(BookOrder(side, Price.from_str(px), Quantity.from_str(q), 0), 0, 0)
    actor.cache.add_order_book(book)
    f = actor.book_features(st)
    assert f["mid"] == 100.0 and round(f["spread_bps"], 2) == 10.0
    assert f["b10"]["bid"] == 2.0 and f["b10"]["ask"] == 1.0 and f["b10"]["imb"] == round(1 / 3, 4)
    assert f["b25"]["covered"] is True                           # defter 25 bps bandının ötesine uzanıyor: tam kapsam
    assert actor.streams_per_symbol() == 7


def test_parse_force_order():
    from nmemobot.data.liquidations import parse_force_order, ws_url
    raw = json.dumps({"stream": "!forceOrder@arr", "data": {"e": "forceOrder", "E": 1, "o": {
        "s": "BTCUSDT", "S": "SELL", "o": "LIMIT", "q": "0.014", "p": "9910", "ap": "9910", "X": "FILLED",
        "l": "0.014", "z": "0.014", "T": 1798000000000}}})
    r = parse_force_order(raw)
    assert r["symbol"] == "BTCUSDT" and r["notional_usdt"] == 138.74 and r["kind"] == "snapshot_1s"
    assert parse_force_order("bozuk") is None
    assert ws_url("MAINNET").endswith("/market/stream?streams=!forceOrder@arr")


def test_liquidation_feed_writes(tmp_path):
    from nmemobot.data.liquidations import LiquidationFeed
    f = LiquidationFeed("MAINNET", tmp_path)
    f.handle(json.dumps({"data": {"o": {"s": "ETHUSDT", "S": "BUY", "q": "1", "z": "1", "p": "2000", "ap": "2000",
                                        "X": "FILLED", "T": 1798000000000}}}))
    f.handle("{}")
    assert f.counts["events"] == 1 and f.counts["bad"] == 1
    assert len(list(tmp_path.glob("liquidations_*.jsonl"))) == 1


def test_universe_qty_limit_excludes_and_reports():
    from nmemobot.data.universe import build_universe, select_members
    info = {"symbols": [{"symbol": s, "contractType": "PERPETUAL", "status": "TRADING", "quoteAsset": "USDT"}
                        for s in ("BTCUSDT", "ETHUSDT", "ZILUSDT", "AAAUSDT", "BBBUSDT")]}
    tick = [{"symbol": "BTCUSDT", "quoteVolume": "9e9", "volume": "1e5"},
            {"symbol": "ETHUSDT", "quoteVolume": "5e9", "volume": "2e6"},
            {"symbol": "ZILUSDT", "quoteVolume": "4e9", "volume": "2.5e11"},
            {"symbol": "AAAUSDT", "quoteVolume": "3e9"},
            {"symbol": "BBBUSDT", "quoteVolume": "1e9", "volume": "1e6"}]
    rows, probs = build_universe(info, tick, 100, qty_max=18446744073.0)
    assert [r["symbol"] for r in rows] == ["BTCUSDT", "ETHUSDT", "BBBUSDT"]
    assert "QTY_LIMIT:ZILUSDT" in probs and "QTY_UNVERIFIED:AAAUSDT" in probs
    new, added, removed = select_members(rows, {"BTCUSDT", "ETHUSDT", "ZILUSDT"}, ("BTCUSDT", "ETHUSDT"), 3, 1)
    assert "ZILUSDT" in removed and new == {"BTCUSDT", "ETHUSDT", "BBBUSDT"}
    rows2, _ = build_universe(info, tick, 100)          # sınır yoksa (yüksek hassasiyet) dışlama yok
    assert "ZILUSDT" in {r["symbol"] for r in rows2}


def test_actors_do_not_shadow_component_methods():
    """25.12.2026 hedef PC: MarketExtras.self._stop (threading.Event) Component._stop'u gölgeledi -> STOP hatası."""
    import inspect
    from nautilus_trader.common.actor import Actor
    from nmemobot.data import market_data, market_extras
    names = {n for n, _ in inspect.getmembers(Actor)}
    for mod in (market_data, market_extras):
        src = inspect.getsource(mod)
        for n in names:
            if n.startswith("_") and not n.startswith("__"):
                assert f"self.{n} =" not in src, f"{mod.__name__}: self.{n} Actor üyesini gölgeliyor"


def test_mark_subscription_has_client_id():
    """25.12.2026: subscribe_data client_id'siz -> 'client_id or instrument_id need to be specified', mark hiç gelmedi."""
    import inspect
    from nmemobot.data import market_data
    src = inspect.getsource(market_data)
    assert src.count("BinanceFuturesMarkPriceUpdate, metadata") == 2
    assert src.count("client_id=BINANCE") >= 2


def test_performance_cpus_picks_p_cores():
    import struct
    from nmemobot.__main__ import performance_cpus

    def core(eff, mask):
        b = bytearray(48)
        struct.pack_into("<II", b, 0, 0, 48)
        b[9] = eff
        struct.pack_into("<H", b, 30, 1)
        struct.pack_into("<QH", b, 32, mask, 0)
        return bytes(b)
    buf = core(1, 0b11) + core(1, 0b1100) + core(0, 0b10000) + core(0, 0b100000)   # 2 P (HT) + 2 E
    assert performance_cpus(buf) == [0, 1, 2, 3]
    assert performance_cpus(core(0, 1) + core(0, 2)) == []                        # hibrit değil


def test_sharding_stable_and_complete():
    from nmemobot.data.market_data import shard_of
    syms = [f"C{i}USDT" for i in range(100)] + ["BTCUSDT", "ETHUSDT", "龙虾USDT"]
    parts = [[s for s in syms if shard_of(s, 4) == i] for i in range(4)]
    assert sum(map(len, parts)) == len(syms) and all(10 <= len(p) <= 45 for p in parts)
    assert all(shard_of(s, 4) == shard_of(s, 4) for s in syms) and shard_of("X", 1) == 0


def test_node_config_shards():
    from nmemobot.core.node import build_node_config, shard_trader_id
    from nmemobot.core.settings import load_settings
    s = load_settings()
    assert s.market_data.shards == 4
    c0, c2 = build_node_config(s, 0), build_node_config(s, 2)
    assert str(c0.trader_id) == "NMEMOBOT-001" and str(c2.trader_id) == "NMEMOBOT-003"
    assert c0.exec_clients and not c2.exec_clients
    p0 = [a.actor_path for a in c0.actors]
    assert p0[:2] == ["nmemobot.data.market_data:MarketData", "nmemobot.data.market_extras:MarketExtras"]
    assert len(c2.actors) == 1               # ek veriler + strateji çalıştırıcıları yalnız ana süreçte
    md2 = c2.actors[0].config
    assert md2["shard_index"] == 2 and md2["shard_count"] == 4 and md2["status_path"].endswith("feed_s2.json")
    assert shard_trader_id("AB-001", 3) == "AB-004"


def test_loop_lag_is_real_stall_not_timer_drift(actor, monkeypatch):
    """26.12: zamanlayıcının birikimli kayması (now - ts_event) döngü gecikmesi sayılmaz; iki tik arası süre - 1 sn sayılır."""
    import nmemobot.data.market_data as md
    t = iter([0, 1_000_000_000, 2_600_000_000])
    monkeypatch.setattr(md.time, "perf_counter_ns", lambda: next(t))

    class Ev:
        ts_event = actor.clock.timestamp_ns() - 5_000_000_000   # 5 sn eski plan zamanı (kayma)
    lags = []
    for _ in range(3):
        actor._on_tick(Ev())
        lags.append(round(actor._last_loop_lag_ms))
    assert lags == [0, 0, 600]
    assert actor._timer_drift_ms >= 5000
