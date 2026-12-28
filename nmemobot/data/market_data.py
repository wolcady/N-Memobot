"""Piyasa verisi Actor'ü (N1-02 abonelikler, N1-03 evren, N1-04 ısınma, N1-08 veri kalitesi, N1-09 canlı ölçüm).

Yalnız OKUR (Actor emir gönderemez).  Tek 1 sn'lik zamanlayıcı her şeyi sürer:
  * olay döngüsü gecikmesi (zamanlayıcının planlanan ile gerçek ateşleme farkı),
  * abonelik kuyruğu (Binance: bağlantı başına sn'de 10 gelen mesaj; Nautilus abonelikleri sınırsız gönderir ->
    burada sn'de en çok `subscribe_msgs_per_s` komut),
  * ısınma isteği kuyruğu (REST ağırlığı için sn'de en çok `warmup_requests_per_s`),
  * arka plan iş parçacığının sonuçları (evren, saat farkı) - Actor iş parçacığına kuyruktan alınır,
  * bayatlık kontrolü, durum dosyası, kaynak ölçümü, metrik dosyası.
Mesaj atlama/birleştirme YOK: her mesaj işlenir ve sayılır; yalnız günlük ve metrik özetlenir.
Veri yoksa alanlar null/VERİ YOK; hiçbir değer uydurulmaz.
"""
from __future__ import annotations

import json
import os
import queue
import threading
import time
from bisect import bisect_left
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nautilus_trader.adapters.binance.futures.types import BinanceFuturesMarkPriceUpdate
from nautilus_trader.common.actor import Actor
from nautilus_trader.config import ActorConfig
from nautilus_trader.model.data import Bar, BarType, DataType, QuoteTick, TradeTick
from nautilus_trader.model.enums import BookType
from nautilus_trader.model.identifiers import ClientId, InstrumentId, Venue

NS = 1_000_000_000
MS = 1_000_000
BINANCE = ClientId("BINANCE")   # özel veri (mark+funding) client_id'siz yönlendirilmez (25.12.2026 hedef PC)
LAG_BUCKETS_MS = (1, 2, 5, 10, 20, 50, 100, 200, 300, 500, 750, 1000, 2000, 5000)   # son kova: > 5000


class MarketDataConfig(ActorConfig, frozen=True):
    core_symbols: tuple[str, ...] = ("BTCUSDT", "ETHUSDT")
    universe_enabled: bool = True
    universe_size: int = 100
    universe_hysteresis: int = 10
    universe_refresh_s: int = 300
    timeframes_min: tuple[int, ...] = (15, 60, 240)
    warmup_bars: tuple[int, ...] = (1000, 1000, 500)
    warmup_requests_per_s: int = 4
    subscribe_msgs_per_s: int = 6
    ws_batch: bool = False                     # True: ws_batch yaması uygulandı -> abonelikler toplu, hızlı tempo
    quote_ticks: bool = True
    trade_ticks: bool = True
    mark_prices: bool = True
    stale_mark_s: float = 5.0
    stale_quote_s: float = 30.0
    stale_grace_s: float = 60.0
    recon_delay_s: float = 3.0                 # mum kapanışından sonra geç gelen aggTrade için bekleme
    order_book: bool = True                    # DATA-010: kısmi derinlik (ilk N seviye) -> mum kapanışında defter özellikleri
    book_depth: int = 20
    book_speed_ms: int = 500
    book_bands_bps: tuple[int, ...] = (10, 25)
    stale_book_s: float = 10.0
    clock_offset_refresh_s: int = 300
    status_interval_s: int = 10
    data_dir: str = "data"
    status_path: str = "data/status/feed.json"
    shard_index: int = 0                       # çok süreç: coinler crc32(sembol) % shard_count ile paylaşılır
    shard_count: int = 1
    metrics_dir: str = "data/metrics"
    data_environment: str = "MAINNET"
    exec_environment: str = "DEMO"


def bar_type_for(instrument_id: str, minutes: int) -> BarType:
    if minutes % 60 == 0:
        return BarType.from_str(f"{instrument_id}-{minutes // 60}-HOUR-LAST-EXTERNAL")
    return BarType.from_str(f"{instrument_id}-{minutes}-MINUTE-LAST-EXTERNAL")


def shard_of(symbol: str, count: int) -> int:
    """Sembolün parçası: kararlı (sıra değişse de coin aynı süreçte kalır; devir/çift abonelik yok)."""
    import zlib
    return zlib.crc32(symbol.encode("utf-8")) % count if count > 1 else 0


def _iso(ns: int | None) -> str | None:
    return None if not ns else datetime.fromtimestamp(ns / NS, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class LagHist:
    """Sabit kovalı gecikme histogramı (her örnek sayılır; örnek atlanmaz)."""
    __slots__ = ("counts", "n", "max")

    def __init__(self) -> None:
        self.counts = [0] * (len(LAG_BUCKETS_MS) + 1)
        self.n = 0
        self.max = 0.0

    def add(self, ms: float) -> None:
        self.counts[bisect_left(LAG_BUCKETS_MS, ms)] += 1
        self.n += 1
        if ms > self.max:
            self.max = ms

    def snapshot_reset(self) -> dict:
        d = {"n": self.n, "max_ms": round(self.max, 1), "buckets_ms": list(LAG_BUCKETS_MS), "counts": self.counts}
        self.counts = [0] * (len(LAG_BUCKETS_MS) + 1)
        self.n, self.max = 0, 0.0
        return d


class SymState:
    __slots__ = ("iid", "subscribed_at_ns", "quotes", "trades", "marks", "last_quote_ns", "last_mark_ns",
                 "last_quote", "last_mark", "funding_rate", "next_funding_ns", "stale", "bars", "bar_src",
                 "basis_bps", "last_trade_id", "first_trade_ns", "agg_gaps", "missing_trades", "vol",
                 "books", "last_book_ns")

    def __init__(self, iid: InstrumentId) -> None:
        self.iid = iid
        self.subscribed_at_ns = 0
        self.quotes = self.trades = self.marks = 0
        self.last_quote_ns = self.last_mark_ns = 0
        self.last_quote: tuple[str, str] | None = None
        self.last_mark: str | None = None
        self.funding_rate: str | None = None
        self.next_funding_ns = 0
        self.stale: dict[str, int] = {}          # tür -> başlangıç ns
        self.bars: dict[int, int] = {}           # tf -> son kapanış ns
        self.bar_src: dict[int, str] = {}        # tf -> 'H' (ısınma/geri doldurma) | 'L' (canlı)
        self.basis_bps: float | None = None      # (mark - index) / index
        self.last_trade_id: int | None = None    # aggTrade kimliği (ardışık olmalı)
        self.first_trade_ns = 0                  # ilk aggTrade'in borsa zamanı (mutabakat kapsamı)
        self.agg_gaps = 0
        self.missing_trades = 0
        self.vol: dict[int, int] = {}            # mutabakat kovası açılışı (ns) -> aggTrade miktarı toplamı (ham sabit nokta)
        self.books = 0
        self.last_book_ns = 0


class MarketData(Actor):
    def __init__(self, config: MarketDataConfig) -> None:
        super().__init__(config)
        self.syms: dict[str, SymState] = {}
        self.members: set[str] = set()
        self.universe_state = {"status": "BEKLENİYOR", "fetched_ms": None, "problems": [], "error": None}
        self.offset_ms: float | None = None        # Binance - yerel (ms); None = ölçülmedi
        self.offset_info: dict | None = None
        self._sub_q: deque = deque()
        self._warm_q: deque = deque()
        self._results: queue.Queue = queue.Queue()
        self._bg_stop = threading.Event()
        self._bg: threading.Thread | None = None
        self._bt_tf: dict[BarType, int] = {}
        self._pending_gaps: dict[tuple[str, int], set[int]] = {}
        self._metrics_buf: list[str] = []
        self._features_buf: list[str] = []
        self._loop_lag = LagHist()
        self._tick_lag = LagHist()
        self._bar_lags: list[tuple[float, float]] = []
        self._counts = {"quotes": 0, "trades": 0, "marks": 0, "bars": 0, "gaps": 0, "dups": 0, "stale_events": 0, "books": 0,
                        "agg_gaps": 0, "missing_trades": 0, "recon_total": 0, "recon_match": 0, "recon_partial": 0}
        self._recon_q: deque = deque()          # (vade ns, sembol, kova açılışı ns, mum hacmi ham, kapanış ns)
        self._ticks = 0
        self._last_loop_lag_ms = 0.0
        self._prev_tick_pc: int | None = None   # döngü gecikmesi: iki tik arası gerçek süre - 1 sn
        self._timer_drift_ms = 0.0              # bilgi: ts_event (planlanan) birikimli kayma; gecikme değildir
        self._proc = None
        self.res = {"rss_mb": None, "cpu_pct": None}
        self._status_path = Path(config.status_path)
        self._sfx = f"_s{config.shard_index}" if config.shard_count > 1 else ""
        self.universe_all: set[str] = set()     # tüm parçaların ortak evreni (histerezis bunun üzerinden; parçalar tutarlı)
        self._metrics_dir = Path(config.metrics_dir)
        self._started_ns = 0

    # ================================================================== yaşam döngüsü
    def on_start(self) -> None:
        cfg = self.config
        self._started_ns = self.clock.timestamp_ns()
        if len(cfg.warmup_bars) != len(cfg.timeframes_min):
            self.log.error("warmup_bars ile timeframes_min aynı uzunlukta olmalı; ısınma kapalı")
        self.log.info(f"Piyasa verisi: veri={cfg.data_environment} hesap={cfg.exec_environment} "
                      f"evren={'ilk ' + str(cfg.universe_size) if cfg.universe_enabled else 'yalnız çekirdek'} "
                      f"zaman dilimleri={cfg.timeframes_min} (emir YOK)")
        self._apply_members({c for c in cfg.core_symbols if shard_of(c, cfg.shard_count) == cfg.shard_index},
                            reason="çekirdek")
        try:
            import psutil
            self._proc = psutil.Process()
            self._proc.cpu_percent(None)
        except Exception:
            self._proc = None
        self._bg = threading.Thread(target=self._background, name="nmemobot-md-rest", daemon=True)
        self._bg.start()
        self.clock.set_timer("md_tick", timedelta(seconds=1), callback=self._on_tick)

    def on_stop(self) -> None:
        self._bg_stop.set()
        if "md_tick" in self.clock.timer_names:
            self.clock.cancel_timer("md_tick")
        self._flush_metrics(final=True)
        self.write_status()
        self.log.info("Piyasa verisi Actor'ü durdu; son durum ve metrikler yazıldı")

    # ================================================================== arka plan (REST)
    def _background(self) -> None:
        from nmemobot.data.binance_rest import BinanceRest, RestError, measure_clock_offset_ms
        from nmemobot.data.universe import build_universe, quantity_max
        qmax = quantity_max()

        cfg = self.config
        rest = BinanceRest(cfg.data_environment, data_dir=cfg.data_dir)   # 418/429 yasağı parçalar arasında paylaşılır
        next_uni = 0.0 if cfg.universe_enabled else float("inf")
        next_off = 0.0
        while not self._bg_stop.is_set():
            now = time.time()
            if now >= next_off:
                next_off = now + cfg.clock_offset_refresh_s
                try:
                    self._results.put(("offset", measure_clock_offset_ms(rest)))
                except RestError as e:
                    self._results.put(("offset_err", str(e)))
            if now >= next_uni:
                next_uni = now + cfg.universe_refresh_s
                try:
                    rows, problems = build_universe(rest.exchange_info(), rest.tickers_24h(), cfg.universe_size, qmax)
                    self._results.put(("universe", (int(now * 1000), rows, problems)))
                except RestError as e:
                    self._results.put(("universe_err", str(e)))
            self._bg_stop.wait(1.0)

    def _drain_results(self) -> None:
        from nmemobot.data.universe import archive_universe, select_members

        while True:
            try:
                kind, val = self._results.get_nowait()
            except queue.Empty:
                return
            if kind == "offset":
                prev = self.offset_ms
                self.offset_ms, self.offset_info = val["offset_ms"], val
                if prev is None or abs(prev - val["offset_ms"]) > 50:
                    self.log.info(f"Saat farkı (Binance - yerel): {val['offset_ms']:+.0f} ms (rtt {val['rtt_ms']:.0f} ms)")
                self._event("clock_offset", **val)
            elif kind == "offset_err":
                self.log.warning(f"Saat farkı ölçülemedi: {val}")
            elif kind == "universe":
                fetched_ms, rows, problems = val
                if not rows:
                    self.universe_state.update(status="HATA", error="boş liste", problems=problems)
                    self.log.error(f"Evren alınamadı (boş): {problems}")
                    continue
                cfg = self.config
                qty = [x for x in problems if x.startswith("QTY_")]
                if qty != self.universe_state.get("qty_excluded"):
                    self.universe_state["qty_excluded"] = qty
                    if qty:
                        self.log.warning(f"Evren dışı (Nautilus miktar sınırı, 1s/4s mum temsil edilemez): {'; '.join(qty)}")
                        self._event("universe_qty_excluded", items=qty)
                full, _, _ = select_members(rows, self.universe_all, cfg.core_symbols, cfg.universe_size,
                                            cfg.universe_hysteresis)
                self.universe_all = full
                new = {x for x in full if shard_of(x, cfg.shard_count) == cfg.shard_index}
                added, removed = new - self.members, self.members - new
                self.universe_state.update(status="GÜNCEL", fetched_ms=fetched_ms, problems=problems, error=None)
                if added or removed:
                    self._apply_members(new, reason="evren")
                    path = (archive_universe(cfg.data_dir, fetched_ms, full, rows)         # arşiv: tüm evren, yalnız parça 0
                            if cfg.shard_index == 0 else None)
                    self._event("universe", size=len(self.members), added=sorted(added), removed=sorted(removed),
                                archived=bool(path))
            elif kind == "universe_err":
                self.universe_state.update(status="ESKİ" if self.universe_state["fetched_ms"] else "HATA", error=val)
                self.log.warning(f"Evren yenilenemedi: {val}")

    # ================================================================== evren / abonelik
    def _apply_members(self, new: set[str], reason: str) -> None:
        added = sorted(new - self.members)
        removed = sorted(self.members - new)
        keep = []
        for s in removed:                       # açık pozisyonu olan coin aboneliği bırakılmaz
            iid = InstrumentId.from_str(f"{s}-PERP.BINANCE")
            if ((s in self.config.core_symbols and shard_of(s, self.config.shard_count) == self.config.shard_index)
                    or self.cache.positions_open(instrument_id=iid)):
                keep.append(s)
        removed = [s for s in removed if s not in keep]
        self.members = (self.members | set(added)) - set(removed)
        for s in added:
            self._sub_q.append(("sub", s))
        for s in removed:
            self._sub_q.append(("unsub", s))
        if added or removed:
            self.log.info(f"Evren ({reason}): +{len(added)} -{len(removed)} -> {len(self.members)} coin"
                          + (f" (pozisyon nedeniyle tutulan: {keep})" if keep else ""))

    def _subscribe_symbol(self, s: str) -> bool:
        iid = InstrumentId.from_str(f"{s}-PERP.BINANCE")
        if self.cache.instrument(iid) is None:
            self.log.warning(f"{iid}: instrument cache'te yok (yeni listeleme?); sonraki evren turunda denenecek")
            self.members.discard(s)
            return False
        st = self.syms.get(s) or SymState(iid)
        self.syms[s] = st
        st.subscribed_at_ns = self.clock.timestamp_ns()
        cfg = self.config
        for i, tf in enumerate(cfg.timeframes_min):
            bt = bar_type_for(str(iid), tf)
            self._bt_tf[bt] = tf
            self.subscribe_bars(bt)
            if len(cfg.warmup_bars) == len(cfg.timeframes_min) and cfg.warmup_bars[i] > 0:
                self._warm_q.append((s, tf, cfg.warmup_bars[i]))
        if cfg.quote_ticks:
            self.subscribe_quote_ticks(iid)
        if cfg.trade_ticks:
            self.subscribe_trade_ticks(iid)
        if cfg.mark_prices:
            self.subscribe_data(DataType(BinanceFuturesMarkPriceUpdate, metadata={"instrument_id": iid}), client_id=BINANCE)
        if cfg.order_book:
            self.subscribe_order_book_deltas(iid, book_type=BookType.L2_MBP, depth=cfg.book_depth,
                                             params={"update_speed": cfg.book_speed_ms})
        return True

    def _unsubscribe_symbol(self, s: str) -> None:
        st = self.syms.pop(s, None)
        if st is None:
            return
        cfg = self.config
        try:
            for tf in cfg.timeframes_min:
                self.unsubscribe_bars(bar_type_for(str(st.iid), tf))
            if cfg.quote_ticks:
                self.unsubscribe_quote_ticks(st.iid)
            if cfg.trade_ticks:
                self.unsubscribe_trade_ticks(st.iid)
            if cfg.mark_prices:
                self.unsubscribe_data(DataType(BinanceFuturesMarkPriceUpdate, metadata={"instrument_id": st.iid}),
                                     client_id=BINANCE)
            if cfg.order_book:
                self.unsubscribe_order_book_deltas(st.iid)
        except Exception as e:
            self.log.warning(f"{s}: abonelik kapatılamadı: {e}")

    @property
    def _recon_step(self) -> int:
        return min(self.config.timeframes_min) * 60 * NS

    def _process_recon(self, now: int) -> None:
        """DATA-007: kapanmış mumun hacmi == o aralıktaki aggTrade miktarları toplamı (ham sabit nokta, birebir).
        Abonelikten önce başlayan kova sayılmaz (PARTIAL).  Fark varsa olay yazılır."""
        while self._recon_q and self._recon_q[0][0] <= now:
            _due, s, b, bar_raw, close_ns = self._recon_q.popleft()
            st = self.syms.get(s)
            if st is None:
                continue
            got = st.vol.pop(b, 0)
            for k in [k for k in st.vol if k < b]:          # geç kalmış eski kovalar
                st.vol.pop(k, None)
            # kapsam: abonelik kova başından en az 5 sn önce gönderilmiş olmalı (akışın gerçekten başlaması için pay)
            if not st.first_trade_ns or not st.subscribed_at_ns or st.subscribed_at_ns + 5 * NS > b:
                self._counts["recon_partial"] += 1
                continue
            self._counts["recon_total"] += 1
            if got == bar_raw:
                self._counts["recon_match"] += 1
                continue
            self._event("recon_mismatch", s=s, close=_iso(close_ns), kline_raw=bar_raw, trades_raw=got,
                        diff_pct=round((got - bar_raw) / bar_raw * 100, 4) if bar_raw else None,
                        agg_gaps_total=st.agg_gaps)

    def streams_per_symbol(self) -> int:
        c = self.config
        return len(c.timeframes_min) + int(c.quote_ticks) + int(c.trade_ticks) + int(c.mark_prices) + int(c.order_book)

    # ================================================================== zamanlayıcı
    def _on_tick(self, event) -> None:
        now = self.clock.timestamp_ns()
        # N1 düzeltme 26.12: (now - ts_event) Nautilus zamanlayıcısının birikimli kaymasını ölçüyordu (20 sa'te ~3,4 sn,
        # doğrusal artış; tik sayısı dakikada 60 kaldı). Gerçek döngü takılması = iki tik arası süre - aralık.
        pc = time.perf_counter_ns()
        lag = 0.0 if self._prev_tick_pc is None else max(0.0, (pc - self._prev_tick_pc) / MS - 1000.0)
        self._prev_tick_pc = pc
        self._timer_drift_ms = max(0.0, (now - event.ts_event) / MS)
        self._loop_lag.add(lag)
        self._last_loop_lag_ms = lag
        self._ticks += 1
        cfg = self.config
        self._drain_results()
        # toplu abonelik yamasıyla Nautilus akışları <=100'lük mesajlara toplar: sn'de 50 coin (~350 akış) güvenli;
        # yama yoksa her akış ayrı mesaj -> bütçe subscribe_msgs_per_s
        budget = 50 * self.streams_per_symbol() if cfg.ws_batch else cfg.subscribe_msgs_per_s
        cost = self.streams_per_symbol()
        full = budget
        while self._sub_q and (budget >= cost or budget == full):
            op, s = self._sub_q.popleft()
            if op == "sub":
                self._subscribe_symbol(s)
            else:
                self._unsubscribe_symbol(s)
            budget -= cost
        for _ in range(cfg.warmup_requests_per_s):
            if not self._warm_q:
                break
            s, tf, n = self._warm_q.popleft()
            st = self.syms.get(s)
            if st is None:
                continue
            bt = bar_type_for(str(st.iid), tf)
            self.request_bars(bt, start=self.clock.utc_now() - timedelta(minutes=tf * (n + 1)), limit=n)
        self._process_recon(now)
        if self._ticks % 5 == 0:
            self._check_stale(now)
        if self._ticks % cfg.status_interval_s == 0:
            self._measure_resources()
            self.write_status()
        if self._ticks % 60 == 0:
            self._minute_metrics()
        self._flush_metrics()

    # ================================================================== veri
    def on_quote_tick(self, tick: QuoteTick) -> None:
        st = self.syms.get(tick.instrument_id.symbol.value.removesuffix("-PERP"))
        now = self.clock.timestamp_ns()
        self._tick_lag.add((now - tick.ts_init) / MS)
        self._counts["quotes"] += 1
        if st is not None:
            st.quotes += 1
            st.last_quote_ns = now
            st.last_quote = (str(tick.bid_price), str(tick.ask_price))

    def on_trade_tick(self, tick: TradeTick) -> None:
        st = self.syms.get(tick.instrument_id.symbol.value.removesuffix("-PERP"))
        self._tick_lag.add((self.clock.timestamp_ns() - tick.ts_init) / MS)
        self._counts["trades"] += 1
        if st is None:
            return
        st.trades += 1
        try:
            tid = int(tick.trade_id.value)
        except ValueError:
            tid = None
        if tid is not None:
            if st.last_trade_id is not None and tid > st.last_trade_id + 1:     # DATA-007: kaçan aggTrade
                miss = tid - st.last_trade_id - 1
                st.agg_gaps += 1
                st.missing_trades += miss
                self._counts["agg_gaps"] += 1
                self._counts["missing_trades"] += miss
                self._event("agg_gap", s=st.iid.symbol.value, missing=miss, after_id=st.last_trade_id,
                            loop_lag_ms=round(self._last_loop_lag_ms, 1))
            if st.last_trade_id is not None and tid <= st.last_trade_id:
                self._counts["dups_trades"] = self._counts.get("dups_trades", 0) + 1
                return                                                        # tekrar: hacme ikinci kez eklenmez
            st.last_trade_id = tid
        if not st.first_trade_ns:
            st.first_trade_ns = tick.ts_event
        step = self._recon_step
        b = tick.ts_event // step * step
        st.vol[b] = st.vol.get(b, 0) + tick.size.raw

    def on_order_book_deltas(self, deltas) -> None:
        st = self.syms.get(deltas.instrument_id.symbol.value.removesuffix("-PERP"))
        self._counts["books"] = self._counts.get("books", 0) + 1
        if st is not None:
            st.books += 1
            st.last_book_ns = self.clock.timestamp_ns()

    def book_features(self, st: SymState) -> dict | None:
        """DATA-010: mum kapanışında defter özellikleri (orta fiyat bantlarında alış/satış miktarı ve dengesizlik).
        Defter yoksa/boşsa None (uydurma yok)."""
        book = self.cache.order_book(st.iid)
        if book is None:
            return None
        bids, asks = book.bids(), book.asks()
        if not bids or not asks:
            return None
        bb, ba = float(bids[0].price), float(asks[0].price)
        mid = (bb + ba) / 2
        out = {"mid": round(mid, 10), "spread_bps": round((ba - bb) / mid * 10_000, 3),
               "levels": [len(bids), len(asks)], "book_age_ms": round((self.clock.timestamp_ns() - st.last_book_ns) / MS, 0)
               if st.last_book_ns else None}
        for band in self.config.book_bands_bps:
            lo, hi = mid * (1 - band / 10_000), mid * (1 + band / 10_000)
            bq = sum(lv.size() for lv in bids if float(lv.price) >= lo)
            aq = sum(lv.size() for lv in asks if float(lv.price) <= hi)
            # derinlik bandı ilk N seviyenin ötesine taşıyorsa (kısmi defter) işaretlenir: değer eksik olabilir
            full = float(bids[-1].price) < lo and float(asks[-1].price) > hi
            out[f"b{band}"] = {"bid": round(bq, 8), "ask": round(aq, 8),
                               "imb": round((bq - aq) / (bq + aq), 4) if bq + aq > 0 else None, "covered": full}
        return out

    def on_data(self, data) -> None:
        if isinstance(data, BinanceFuturesMarkPriceUpdate):
            st = self.syms.get(data.instrument_id.symbol.value.removesuffix("-PERP"))
            self._counts["marks"] += 1
            if st is not None:
                st.marks += 1
                st.last_mark_ns = self.clock.timestamp_ns()
                st.last_mark = str(data.mark)
                st.funding_rate = str(data.funding_rate)
                st.next_funding_ns = data.next_funding_ns
                try:
                    idx = float(data.index)
                    st.basis_bps = round((float(data.mark) - idx) / idx * 10_000, 2) if idx > 0 else None
                except (TypeError, ValueError):
                    st.basis_bps = None

    def on_bar(self, bar: Bar) -> None:
        now = self.clock.timestamp_ns()            # 'karar' anı vekili: strateji on_bar'ı aynı döngüde çalışacak
        bt = bar.bar_type
        tf = self._bt_tf.get(bt)
        s = bt.instrument_id.symbol.value.removesuffix("-PERP")
        st = self.syms.get(s)
        if tf is None or st is None:
            return
        self._counts["bars"] += 1
        pkt_ms = (now - bar.ts_init) / MS
        close_ms = (now - bar.ts_event) / MS + (self.offset_ms or 0.0)
        self._bar_lags.append((close_ms, pkt_ms))
        close_pkt_ms = (bar.ts_init - bar.ts_event) / MS + (self.offset_ms or 0.0)   # Binance kapanış mesajı gecikmesi
        self._metric({"t": "bar", "s": s, "tf": tf, "close": _iso(bar.ts_event),
                      "close_to_dec_ms": round(close_ms, 1), "pkt_to_dec_ms": round(pkt_ms, 2),
                      "close_to_pkt_ms": round(close_pkt_ms, 1), "offset_known": self.offset_ms is not None})
        self._check_continuity(st, tf, bar, live=True)
        if self.config.order_book and tf * 60 * NS == self._recon_step:
            feat = self.book_features(st)
            rec = {"s": s, "tf": tf, "close": _iso(bar.ts_event), "at": _iso(now)}
            if feat is None:
                rec["book"] = None
            else:
                rec.update(feat)
            self._features_buf.append(json.dumps(rec, ensure_ascii=False))
        if self.config.trade_ticks and tf * 60 * NS == self._recon_step:
            self._recon_q.append((now + int(self.config.recon_delay_s * NS), s, bar.ts_event // self._recon_step * self._recon_step,
                                  bar.volume.raw, bar.ts_event))

    def on_historical_data(self, data) -> None:
        if not isinstance(data, Bar):
            return
        tf = self._bt_tf.get(data.bar_type)
        s = data.bar_type.instrument_id.symbol.value.removesuffix("-PERP")
        st = self.syms.get(s)
        if tf is None or st is None:
            return
        key = (s, tf)
        pend = self._pending_gaps.get(key)
        if pend and data.ts_event in pend:
            pend.discard(data.ts_event)
            if not pend:
                del self._pending_gaps[key]
                self._event("gap_filled", s=s, tf=tf)
                self.log.info(f"[BOŞLUK DOLDU] {s} {tf}m")
        if data.ts_event > st.bars.get(tf, 0):
            st.bars[tf] = data.ts_event
            st.bar_src[tf] = "H"

    def _check_continuity(self, st: SymState, tf: int, bar: Bar, live: bool) -> None:
        step = tf * 60 * NS
        last = st.bars.get(tf)
        if last is not None:
            diff = bar.ts_event - last
            if diff == 0 and st.bar_src.get(tf) == "H":   # ısınma aynı mumu canlıdan önce getirdi: tekrar değil
                st.bar_src[tf] = "L"
                return
            if diff == 0:
                self._counts["dups"] += 1
                self._event("dup", s=st.iid.symbol.value, tf=tf, close=_iso(bar.ts_event))
                return
            if diff < 0:
                self._event("out_of_order", s=st.iid.symbol.value, tf=tf, close=_iso(bar.ts_event))
                return
            if diff > step:
                missing = [last + k * step for k in range(1, diff // step)]
                if missing:
                    s = st.iid.symbol.value.removesuffix("-PERP")
                    self._counts["gaps"] += 1
                    self._pending_gaps.setdefault((s, tf), set()).update(missing)
                    self._event("gap", s=s, tf=tf, missing=len(missing), first=_iso(missing[0]),
                                loop_lag_ms=round(self._last_loop_lag_ms, 1))
                    self.log.warning(f"[BOŞLUK] {s} {tf}m {len(missing)} mum eksik ({_iso(missing[0])}…); geri dolduruluyor")
                    self.request_bars(bar.bar_type, start=datetime.fromtimestamp((missing[0] - step) / NS, tz=timezone.utc),
                                      end=datetime.fromtimestamp(bar.ts_event / NS, tz=timezone.utc))
        st.bars[tf] = bar.ts_event
        st.bar_src[tf] = "L"

    # ================================================================== bayatlık
    def _check_stale(self, now: int) -> None:
        cfg = self.config
        grace = cfg.stale_grace_s * NS
        newly = []
        eligible = [st for st in self.syms.values() if st.subscribed_at_ns and now - st.subscribed_at_ns > grace]
        for st in eligible:
            for kind, last, limit in (("mark", st.last_mark_ns, cfg.stale_mark_s), ("quote", st.last_quote_ns, cfg.stale_quote_s),
                                      ("book", st.last_book_ns, cfg.stale_book_s)):
                if ((kind == "mark" and not cfg.mark_prices) or (kind == "quote" and not cfg.quote_ticks)
                        or (kind == "book" and not cfg.order_book)):
                    continue
                ref = last or st.subscribed_at_ns
                is_stale = now - ref > limit * NS
                if is_stale and kind not in st.stale:
                    st.stale[kind] = ref
                    newly.append((st, kind))
                elif not is_stale and kind in st.stale:
                    start = st.stale.pop(kind)
                    self._event("stale_end", s=st.iid.symbol.value, stream=kind, duration_s=round((now - start) / NS, 1))
        if newly:
            # neden akış türü başına: aynı türde coinlerin >= %80'i bayatsa bağlantı (25.12.2026: hiç gelmeyen mark
            # akışı her coini 'bayat' gösterip her olayı CONNECTION'a yazıyordu)
            by_kind = {k: sum(1 for st in eligible if k in st.stale) for k in {kd for _, kd in newly}}
            causes = {}
            for k, n in by_kind.items():
                frac = n / max(1, len(eligible))
                causes[k] = "LOCAL" if self._last_loop_lag_ms > 1000 else "CONNECTION" if frac >= 0.8 else "SYMBOL"
            for st, kind in newly:
                self._counts["stale_events"] += 1
                self._event("stale_start", s=st.iid.symbol.value, stream=kind, cause=causes[kind],
                            stale_symbols=by_kind[kind], of=len(eligible), loop_lag_ms=round(self._last_loop_lag_ms, 1))
            summ = ", ".join(f"{k} {by_kind[k]}/{len(eligible)} {causes[k]}" for k in sorted(by_kind))
            self.log.warning(f"[BAYAT] {len(newly)} akış ({summ})")

    # ================================================================== ölçüm / çıktı
    def _measure_resources(self) -> None:
        if self._proc is None:
            return
        try:
            self.res = {"rss_mb": round(self._proc.memory_info().rss / 2**20, 1),
                        "cpu_pct": round(self._proc.cpu_percent(None), 1)}
        except Exception:
            self.res = {"rss_mb": None, "cpu_pct": None}

    def _event(self, kind: str, **kw) -> None:
        self._metric({"t": "event", "kind": kind, "at": _iso(self.clock.timestamp_ns()), **kw})

    def _metric(self, rec: dict) -> None:
        self._metrics_buf.append(json.dumps(rec, ensure_ascii=False))

    def _minute_metrics(self) -> None:
        bl = self._bar_lags
        self._bar_lags = []
        c = self._counts
        prev = getattr(self, "_prev_counts", {})
        self._prev_counts = dict(c)
        d = {k: c.get(k, 0) - prev.get(k, 0) for k in ("quotes", "trades", "marks", "books", "bars")}
        n_stale = sum(1 for st in self.syms.values() if st.stale)
        self.log.info(f"[ÖZET] parça {self.config.shard_index}/{self.config.shard_count}: {len(self.syms)} coin | dk: tik {d['quotes'] + d['trades']} mark {d['marks']} defter "
                      f"{d['books']} mum {d['bars']} | döngü maks {self._loop_lag.max:.0f} ms | bayat coin {n_stale} | "
                      f"RAM {self.res.get('rss_mb')} MB")
        self._metric({"t": "min", "at": _iso(self.clock.timestamp_ns()), "shard": self.config.shard_index,
                      "symbols": len(self.syms),
                      "loop_lag": self._loop_lag.snapshot_reset(), "tick_lag": self._tick_lag.snapshot_reset(),
                      "bars": len(bl), "counts": dict(self._counts), **self.res,
                      "offset_ms": self.offset_ms, "sub_queue": len(self._sub_q), "warmup_queue": len(self._warm_q),
                      "pending_gaps": sum(len(v) for v in self._pending_gaps.values())})

    def _flush_metrics(self, final: bool = False) -> None:
        if self._features_buf:
            try:
                fdir = Path(self.config.data_dir) / "market" / "features"
                fdir.mkdir(parents=True, exist_ok=True)
                with open(fdir / f"book_{datetime.now(timezone.utc):%Y%m%d}{self._sfx}.jsonl", "a", encoding="utf-8") as fh:
                    fh.write("\n".join(self._features_buf) + "\n")
                self._features_buf.clear()
            except OSError as e:
                if final or self._ticks % 60 == 0:
                    self.log.warning(f"defter özellik dosyası yazılamadı: {e}")
        if not self._metrics_buf:
            return
        try:
            self._metrics_dir.mkdir(parents=True, exist_ok=True)
            day = datetime.now(timezone.utc).strftime("%Y%m%d")
            with open(self._metrics_dir / f"n1_{day}{self._sfx}.jsonl", "a", encoding="utf-8") as fh:
                fh.write("\n".join(self._metrics_buf) + "\n")
            self._metrics_buf.clear()
        except OSError as e:
            if final or self._ticks % 60 == 0:
                self.log.warning(f"metrik dosyası yazılamadı: {e}")

    def status_snapshot(self) -> dict:
        now = self.clock.timestamp_ns()

        def age(ns):
            return round((now - ns) / NS, 1) if ns else None

        symbols = {}
        for s, st in sorted(self.syms.items()):
            symbols[s] = {
                "quotes": st.quotes, "trades": st.trades, "marks": st.marks,
                "bid_ask": list(st.last_quote) if st.last_quote else None, "mark": st.last_mark,
                "funding_rate": st.funding_rate, "next_funding": _iso(st.next_funding_ns), "basis_bps": st.basis_bps,
                "agg_gaps": st.agg_gaps, "missing_trades": st.missing_trades, "books": st.books,
                "book_age_s": age(st.last_book_ns),
                "quote_age_s": age(st.last_quote_ns), "mark_age_s": age(st.last_mark_ns),
                "last_bar_close": {str(tf): _iso(ts) for tf, ts in st.bars.items()} or None,
                "stale": sorted(st.stale) or None,
            }
        account = None
        try:
            acc = self.cache.account_for_venue(Venue("BINANCE"))
            if acc is not None:
                usdt = [b for b in acc.balances().values() if str(b.currency) == "USDT"]
                account = {"id": str(acc.id), "usdt_total": str(usdt[0].total) if usdt else None,
                           "usdt_free": str(usdt[0].free) if usdt else None}
        except Exception:
            account = None
        return {
            "phase": "N1", "written_at": _iso(now),
            "uptime_s": round((now - self._started_ns) / NS, 1) if self._started_ns else None,
            "data_environment": self.config.data_environment, "exec_environment": self.config.exec_environment,
            # Bu VERİ sürecinin raporu: veri süreci hiçbir zaman emir göndermez. Gerçek emir durumu
            # status/execution.json'dadır (trading_state / kill_switch); alan adı yanıltmasın diye açıkça yazılır.
            "orders": "KAPALI (veri süreci emir göndermez; emir durumu: status/execution.json)",
            "account": account,
            "universe": {**self.universe_state, "members": len(self.members), "subscribed": len(self.syms),
                         "sub_queue": len(self._sub_q), "warmup_queue": len(self._warm_q)},
            "clock_offset_ms": self.offset_ms, "loop_lag_last_ms": round(self._last_loop_lag_ms, 1),
            "timer_drift_ms": round(self._timer_drift_ms, 1),
            "resources": self.res, "counts": dict(self._counts),
            "recon_match_pct": (round(self._counts["recon_match"] / self._counts["recon_total"] * 100, 3)
                                if self._counts["recon_total"] else None),
            "pending_gaps": {f"{k[0]}:{k[1]}m": len(v) for k, v in self._pending_gaps.items()} or None,
            "symbols": symbols,
        }

    def write_status(self) -> None:
        try:
            self._status_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._status_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.status_snapshot(), ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self._status_path)
            if self.config.shard_index == 0 and self.config.shard_count > 1:
                # eski adlı sağlık dosyası: tek süreçli bekçi sürümü yeni sürümü doğrularken buna bakar (geçiş)
                legacy = self._status_path.parent / "feed.json"
                ltmp = legacy.with_suffix(".ltmp")
                ltmp.write_text(json.dumps(self.status_snapshot(), ensure_ascii=False, indent=1), encoding="utf-8")
                os.replace(ltmp, legacy)
        except OSError as e:
            self.log.warning(f"durum dosyası yazılamadı: {e}")
