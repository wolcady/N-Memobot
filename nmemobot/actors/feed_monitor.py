"""Akış izleyici (N0 duman testi; N1-08 veri kalite izleyicisinin tohumu).

Yalnız OKUR: Actor sınıfının emir gönderme yeteneği yoktur (Strategy değildir).
Her sembol için Binance'in kapanmış mumunu (EXTERNAL), bookTicker'ı ve mark price/funding'i dinler;
  * mum kapanışı: her mum günlüğe yazılır (kapanış -> alma gecikmesiyle),
  * fiyat: her tik günlüğe yazılmaz; price_log_interval_s'de bir özet satırı,
  * durum: status_interval_s'de bir data/status/feed.json (UI/rapor için; veri yoksa null, uydurma yok).
Mesaj atlama/birleştirme yok: sayaçlar her mesajı sayar, yalnız GÜNLÜK özetlenir.
"""
from __future__ import annotations

import json
import os
import time
from datetime import timedelta
from pathlib import Path

from nautilus_trader.common.actor import Actor
from nautilus_trader.config import ActorConfig
from nautilus_trader.model.data import Bar, BarType, MarkPriceUpdate, QuoteTick
from nautilus_trader.model.identifiers import InstrumentId, Venue

NS = 1_000_000_000


class FeedMonitorConfig(ActorConfig, frozen=True):
    instrument_ids: tuple[str, ...]
    bar_minutes: int = 15
    warmup_bars: int = 4
    quote_ticks: bool = True
    mark_prices: bool = True
    price_log_interval_s: int = 30
    status_interval_s: int = 10
    status_path: str = "data/status/feed.json"
    data_environment: str = "MAINNET"
    exec_environment: str = "DEMO"


def bar_type_for(instrument_id: str, minutes: int) -> BarType:
    return BarType.from_str(f"{instrument_id}-{minutes}-MINUTE-LAST-EXTERNAL")


class _SymState:
    __slots__ = ("bars", "quotes", "marks", "last_bar", "last_quote", "last_mark", "bar_lag_ms")

    def __init__(self) -> None:
        self.bars = 0
        self.quotes = 0
        self.marks = 0
        self.last_bar: dict | None = None
        self.last_quote: dict | None = None
        self.last_mark: dict | None = None
        self.bar_lag_ms: list[float] = []


def _iso(ns: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ns / NS))


class FeedMonitor(Actor):
    def __init__(self, config: FeedMonitorConfig) -> None:
        super().__init__(config)
        self._ids = [InstrumentId.from_str(i) for i in config.instrument_ids]
        self._bar_types = {i: bar_type_for(str(i), config.bar_minutes) for i in self._ids}
        self._state: dict[InstrumentId, _SymState] = {i: _SymState() for i in self._ids}
        self._started_ns = 0
        self._status_path = Path(config.status_path)

    # ------------------------------------------------------------------ yaşam döngüsü
    def on_start(self) -> None:
        cfg = self.config
        self._started_ns = self.clock.timestamp_ns()
        self.log.info(
            f"N0 akış izleyici: veri={cfg.data_environment} emir/hesap={cfg.exec_environment} "
            f"semboller={[str(i) for i in self._ids]} (bu süreçte emir YOK)"
        )
        for iid in self._ids:
            if self.cache.instrument(iid) is None:
                self.log.error(f"{iid}: instrument yüklenemedi (Binance exchangeInfo?) - abone olunmadı")
                continue
            bt = self._bar_types[iid]
            if cfg.warmup_bars > 0:
                start = self.clock.utc_now() - timedelta(minutes=cfg.bar_minutes * (cfg.warmup_bars + 1))
                self.request_bars(bt, start=start, limit=cfg.warmup_bars, callback=self._on_warmup_done)
            self.subscribe_bars(bt)
            if cfg.quote_ticks:
                self.subscribe_quote_ticks(iid)
            if cfg.mark_prices:
                self.subscribe_mark_prices(iid)
        self.clock.set_timer("n0_price_log", timedelta(seconds=cfg.price_log_interval_s),
                             callback=lambda _e: self._log_prices())
        self.clock.set_timer("n0_status", timedelta(seconds=cfg.status_interval_s),
                             callback=lambda _e: self.write_status())
        self.clock.set_time_alert("n0_account", self.clock.utc_now() + timedelta(seconds=15),
                                  callback=lambda _e: self._log_account())

    def on_stop(self) -> None:
        for name in ("n0_price_log", "n0_status"):
            if name in self.clock.timer_names:
                self.clock.cancel_timer(name)
        for iid in self._ids:
            try:
                self.unsubscribe_bars(self._bar_types[iid])
                if self.config.quote_ticks:
                    self.unsubscribe_quote_ticks(iid)
                # mark price aboneliği kapatılmaz: Nautilus 1.231 Binance adaptöründe _unsubscribe_mark_prices yok
                # (NotImplementedError); akış istemci bağlantısı kesilirken zaten kapanır.
            except Exception as e:  # kapanışta abonelik zaten düşmüş olabilir
                self.log.warning(f"{iid}: abonelik kapatılamadı: {e}")
        self.write_status()
        self.log.info("N0 akış izleyici durdu; son durum yazıldı")

    # ------------------------------------------------------------------ veri
    def _on_warmup_done(self, request_id) -> None:
        self.log.info(f"ısınma mum isteği tamamlandı ({request_id})")

    def on_historical_data(self, data) -> None:
        if isinstance(data, Bar):
            self.log.info(f"[ISINMA] {self._fmt_bar(data)}")

    def on_bar(self, bar: Bar) -> None:
        st = self._state.get(bar.bar_type.instrument_id)
        if st is None:
            return
        st.bars += 1
        lag_ms = (bar.ts_init - bar.ts_event) / 1e6   # negatif = yerel saat Binance'in gerisinde (saat farkı)
        st.bar_lag_ms.append(lag_ms)
        if len(st.bar_lag_ms) > 500:
            del st.bar_lag_ms[:-500]
        st.last_bar = {
            "close_time": _iso(bar.ts_event),
            "open": str(bar.open), "high": str(bar.high), "low": str(bar.low), "close": str(bar.close),
            "volume": str(bar.volume), "recv_lag_ms": round(lag_ms, 1),
        }
        self.log.info(f"[MUM] {self._fmt_bar(bar)} alma gecikmesi={lag_ms:.0f} ms")

    def on_quote_tick(self, tick: QuoteTick) -> None:
        st = self._state.get(tick.instrument_id)
        if st is None:
            return
        st.quotes += 1
        st.last_quote = {"bid": str(tick.bid_price), "ask": str(tick.ask_price), "ts": _iso(tick.ts_event),
                         "_ts_ns": tick.ts_init}

    def on_mark_price(self, mark: MarkPriceUpdate) -> None:
        st = self._state.get(mark.instrument_id)
        if st is None:
            return
        st.marks += 1
        st.last_mark = {"mark": str(mark.value), "ts": _iso(mark.ts_event), "_ts_ns": mark.ts_init}

    # ------------------------------------------------------------------ çıktı
    def _fmt_bar(self, bar: Bar) -> str:
        return (f"{bar.bar_type.instrument_id} {self.config.bar_minutes}m kapanış={_iso(bar.ts_event)} "
                f"O={bar.open} H={bar.high} L={bar.low} C={bar.close} V={bar.volume}")

    def _log_prices(self) -> None:
        parts = []
        for iid, st in self._state.items():
            q, m = st.last_quote, st.last_mark
            parts.append(
                f"{iid.symbol}: bid/ask={q['bid'] + '/' + q['ask'] if q else 'VERİ YOK'} "
                f"mark={m['mark'] if m else 'VERİ YOK'} (tik={st.quotes} mark={st.marks} mum={st.bars})"
            )
        self.log.info("[FİYAT] " + " | ".join(parts))

    def _log_account(self) -> None:
        account = self.cache.account_for_venue(Venue("BINANCE"))
        if account is None:
            self.log.warning(f"{self.config.exec_environment} hesabı henüz cache'te yok (exec istemcisi bağlandı mı?)")
            return
        balances = ", ".join(f"{b.currency}: toplam={b.total} serbest={b.free}"
                             for b in account.balances().values()) or "bakiye yok"
        open_pos = len(self.cache.positions_open())
        self.log.info(f"[HESAP {self.config.exec_environment}] {account.id} {balances}; açık pozisyon={open_pos}")

    def status_snapshot(self) -> dict:
        now_ns = self.clock.timestamp_ns()
        symbols = {}
        for iid, st in self._state.items():
            lags = sorted(st.bar_lag_ms)
            p95 = lags[min(len(lags) - 1, int(0.95 * len(lags)))] if lags else None

            def age(d):
                return round((now_ns - d["_ts_ns"]) / NS, 1) if d else None

            symbols[str(iid)] = {
                "bars": st.bars, "quotes": st.quotes, "marks": st.marks,
                "last_bar": st.last_bar,
                "last_quote": {k: v for k, v in st.last_quote.items() if not k.startswith("_")} if st.last_quote else None,
                "last_mark": {k: v for k, v in st.last_mark.items() if not k.startswith("_")} if st.last_mark else None,
                "quote_age_s": age(st.last_quote), "mark_age_s": age(st.last_mark),
                "bar_recv_lag_p95_ms": p95,
            }
        return {
            "phase": "N0",
            "written_at": _iso(now_ns),
            "uptime_s": round((now_ns - self._started_ns) / NS, 1) if self._started_ns else None,
            "data_environment": self.config.data_environment,
            "exec_environment": self.config.exec_environment,
            "orders": "KAPALI",
            "symbols": symbols,
        }

    def write_status(self) -> None:
        try:
            self._status_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._status_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.status_snapshot(), ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self._status_path)
        except OSError as e:
            self.log.warning(f"durum dosyası yazılamadı: {e}")
