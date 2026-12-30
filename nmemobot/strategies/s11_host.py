"""S11 Çapraz Kripto Öncü-Gecikmeli Momentum: canlı servis (ana süreç Actor'ü).

Kaynak: wolcady/Memobot memobot/s11_service.py + strategy_agent/suite/s11.py @ 4513deb (TAŞI; model çekirdeği
nmemobot.strategies.leadlag aynen).  N-Memobot uyarlaması:
  * 1 dakikalık evren akışı: ilk 100 evreninin (universe_archive/last_members.json) Binance 1m kline'ları bu
    süreçte; ısınma REST geçmişi hız sınırlı kuyrukla.
  * Model, her 10 dk sınırından fit_lead_minutes (5) önce o ana kadarki veriyle AYRI SÜREÇTE eğitilir (olay
    döngüsü bloklanmaz); sınırda yalnız tahmin.  Kaçırılan sınır geriye dönük doldurulmaz.
  * Karar: yalnız S11 COİNLER listesindeki ve açık pozisyonu olmayan semboller -> niyet (msgbus nm.strategy) ->
    ExecutionCore (Risk).  Stop = giriş ∓ max(1 tick, stop_sigma10 × σ10dk × fiyat); sabit hedef yok.
  * Eksik veri / yakınsamayan model -> tahmin yok (sıfır sayılmaz).
"""
from __future__ import annotations

import json
from collections import deque
from datetime import timedelta
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

from nautilus_trader.common.actor import Actor
from nautilus_trader.config import ActorConfig
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import BarAggregation
from nautilus_trader.model.enums import BarAggregation
from nautilus_trader.model.identifiers import InstrumentId

from nmemobot.strategies.isinma import parcala

from nmemobot.strategies import leadlag as LL

SID = "S11_CROSS_CRYPTO_LEAD_LAG"
ENGINE_KEYS = ("train_minutes", "refit_minutes", "val_frac", "n_lambda", "lambda_min_ratio", "gamma", "ridge_alpha",
               "min_symbols", "universe_size")
GRACE_S = 15
COSTS_BPS = (5.0, 2.0, 5.0)       # taker, giriş kayması, stop kayması (Risk varsayılanlarıyla aynı; sıfır sayılmaz)


def cost_round_trip(fee=COSTS_BPS[0], es=COSTS_BPS[1], ss=COSTS_BPS[2]) -> float:
    return (2 * fee + es + ss) / 10_000.0


def minute_close_ms(bar: Bar) -> int:
    ts_ms = bar.ts_event // 1_000_000
    return (ts_ms - 1) // LL.MIN * LL.MIN + LL.MIN


def stop_for(direction: str, entry: float, sigma10: float | None, k: float, tick: float) -> float | None:
    if sigma10 is None or not sigma10 > 0 or not entry > 0:
        return None
    d = max(tick, k * sigma10 * entry)
    return entry - d if direction == "LONG" else entry + d


class S11HostConfig(ActorConfig, frozen=True):
    data_dir: str = "data"
    requests_per_s: float = 2.0


class S11Host(Actor):
    def __init__(self, config: S11HostConfig) -> None:
        super().__init__(config)
        self.settings_path = Path(config.data_dir) / "settings" / "strategy_settings.json"
        self.engine: LL.LeadLagEngine | None = None
        self.params: dict | None = None
        self.symbols_sel: set[str] = set()
        self.stop_k = 2.0
        self.store: LL.MinuteStore | None = None
        self.universe: list[str] = []
        self.pool = None
        self.fit_future = None
        self.fit_state = {"state": "IDLE"}
        self.last_minute = None
        self._req_q: deque = deque()
        self.decisions = deque(maxlen=30)
        self._active = False

    # ---- ayar / evren
    def _load(self) -> dict | None:
        try:
            d = oku_nesne(self.settings_path, ad="strategy_settings.json")
            return (d.get("strategies") or {}).get(SID)
        except (OSError, ValueError):
            return None

    def on_start(self) -> None:
        self._refresh()
        self.clock.set_timer("s11_tick", timedelta(seconds=1), callback=self._tick)

    def on_stop(self) -> None:
        if "s11_tick" in self.clock.timer_names:
            self.clock.cancel_timer("s11_tick")
        if self.pool is not None:
            self.pool.shutdown(wait=False, cancel_futures=True)

    def _refresh(self) -> None:
        e = self._load()
        on = bool(e and e.get("active")) and LL.NUMPY_OK
        if not on:
            if self._active:
                self.log.info("[S11] pasif: akış ve model durdu")
            self._active = False
            return
        p = {k: e["params"][k] for k in ENGINE_KEYS if k in (e.get("params") or {})}
        self.symbols_sel = set(e.get("symbols") or [])
        self.stop_k = float((e.get("params") or {}).get("stop_sigma10", 2.0))
        if p != self.params or self.engine is None:
            done = self.engine.done if self.engine else set()
            self.params = p
            self.engine = LL.LeadLagEngine(p, cost_round_trip())
            self.engine.done = done
            keep = max(LL.history_minutes(self.engine.p), int(self.engine.p["volume_window_minutes"])) + 400
            if self.store is None:
                self.store = LL.MinuteStore(keep_minutes=keep)
            else:
                self.store.keep = max(self.store.keep, keep)
        if not self._active:
            self._active = True
            self._subscribe_universe()

    def _subscribe_universe(self) -> None:
        f = Path(self.config.data_dir) / "universe_archive" / "last_members.json"
        try:
            members = oku_nesne(f, ad="last_members.json").get("members") or []
        except (OSError, ValueError):
            members = []
        members = members[: int(self.engine.p["universe_size"])]
        hist = max(LL.history_minutes(self.engine.p), int(self.engine.p["volume_window_minutes"])) + 30
        now = self.clock.utc_now()
        for s in members:
            iid = InstrumentId.from_str(f"{s}-PERP.BINANCE")
            if self.cache.instrument(iid) is None:
                continue
            bt = BarType.from_str(f"{s}-PERP.BINANCE-1-MINUTE-LAST-EXTERNAL")
            self.subscribe_bars(bt)
            self._req_q.extend(parcala(bt, now, hist, 1))
        self.universe = members
        self.log.info(f"[S11] 1m evren akışı: {len(members)} sembol, ısınma {hist} dk (istek kuyruğu {len(self._req_q)})")

    # ---- 1m mumlar
    def on_historical_data(self, data) -> None:
        if isinstance(data, Bar):
            self._add(data)

    def on_bar(self, bar: Bar) -> None:
        # 30.12.2026: burada `aggregation.name == "MINUTE"` yazıyordu ve
        # `AttributeError('int' object has no attribute 'name')` ile parça 0'ı düşürüyordu — 29/30 Aralık'ta
        # 18 çökmenin sebebi buydu, hepsi "parça 0/4 kapandı (kod 1)" diye görünüyordu. `BinanceBar` Binance
        # uyarlayıcısının veri yolundan geliyor ve orada `aggregation` enum olarak sarılmayıp ham int
        # kalabiliyor (Nautilus'un kendi emir/olay nesnelerinde bu olmuyor, o yüzden yıllardır fark edilmedi).
        # `BarAggregation` bir IntEnum: doğrudan karşılaştırma hem enum hem int için çalışır.
        if bar.bar_type.spec.step == 1 and bar.bar_type.spec.aggregation == BarAggregation.MINUTE:
            self._add(bar)

    def _add(self, bar: Bar) -> None:
        if self.store is None:
            return
        q = getattr(bar, "quote_volume", None)
        self.store.add(bar.bar_type.instrument_id.symbol.value.removesuffix("-PERP"), minute_close_ms(bar),
                       float(bar.close), float(q) if q is not None else float(bar.volume) * float(bar.close))

    # ---- saat (eski S11Service.tick)
    def _tick(self, _e) -> None:
        if self.clock.timestamp_ns() // 1_000_000_000 % 10 == 0:
            self._refresh()
        if not self._active or self.engine is None:
            return
        for _ in range(max(1, int(self.config.requests_per_s))):
            if not self._req_q:
                break
            bt, start, end, lim = self._req_q.popleft()
            # 30.12.2026: `limit` HİÇ verilmiyordu; Nautilus varsayılanı 1000'i aşınca Binance klines
            # ağırlığı 10'a çıkıyor. Kuyruk zaten tempoluydu ama her istek pahalıydı. Artık 499'luk parça.
            self.request_bars(bt, start=start, end=end, limit=lim)
        now = self.clock.timestamp_ns() // 1_000_000
        M = now - now % LL.MIN
        if self.last_minute is None:
            self.last_minute = M
            return
        if M <= self.last_minute:
            return
        syms = self.store.symbols
        have = sum(1 for s in syms if self.store.get(s, M) is not None)
        if syms and have < len(syms) and now - M < GRACE_S * 1000:
            return
        self.last_minute = M
        t_fit_mod = (LL.REBALANCE_MIN - int(self.engine.p["fit_lead_minutes"])) % LL.REBALANCE_MIN
        if (M // LL.MIN) % LL.REBALANCE_MIN == t_fit_mod:
            self._start_fit(M)
        if M % (LL.REBALANCE_MIN * LL.MIN) == 0:
            self.decide(M, now)

    def _start_fit(self, t_fit: int) -> None:
        if self.fit_future is not None and not self.fit_future.done():
            return
        if not self.engine.refit_due(t_fit):
            return
        uni, _why = LL.universe_at(self.store, t_fit, self.engine.p)
        if len(uni) < int(self.engine.p["min_symbols"]):
            self.fit_state = {"state": "WAITING_FOR_DATA", "eligible": len(uni)}
            return
        arrays = LL.export_arrays(self.store, uni, t_fit - LL.history_minutes(self.engine.p) * LL.MIN, t_fit)
        if self.pool is None:
            from concurrent.futures import ProcessPoolExecutor
            self.pool = ProcessPoolExecutor(max_workers=1)
        self.fit_state = {"state": "RUNNING", "fit_cutoff_ms": t_fit, "eligible": len(uni)}
        self.fit_future = self.pool.submit(LL.fit_job, arrays, uni, t_fit, dict(self.engine.p))
        self.fit_future.add_done_callback(self._fit_done)

    def _fit_done(self, fut) -> None:
        try:
            res = fut.result()
        except Exception as e:  # noqa: BLE001  (model yok = işlem yok; kayıtlı)
            self.fit_state = {"state": "ERROR", "error": f"{type(e).__name__}: {str(e)[:200]}"}
            return
        self.engine.install(res)
        self.fit_state = {"state": "READY", "models": len(res["models"]), "skipped": len(res["skipped"]),
                          "fit_cutoff_ms": res["fit_cutoff_ms"]}

    def decide(self, T: int, now: int) -> dict:
        positions = {p.instrument_id.symbol.value.removesuffix("-PERP"): True for p in self.cache.positions_open()}
        dec = self.engine.rebalance(self.store, T, positions)
        nf, sent = {}, []
        for c in dec.get("candidates") or []:
            s = c["symbol"]
            if s not in self.symbols_sel:
                nf[s] = "NOT_SELECTED_IN_S11_COINS"
                continue
            inst = self.cache.instrument(InstrumentId.from_str(f"{s}-PERP.BINANCE"))
            bar = self.store.get(s, T)
            if inst is None or bar is None:
                nf[s] = "NO_LIVE_DATA_FOR_EXECUTION"
                continue
            entry = float(bar[0])
            stop = stop_for(c["direction"], entry, c.get("sigma10"), self.stop_k, float(inst.price_increment))
            if stop is None:
                nf[s] = "SIGMA10_MISSING"
                continue
            self.msgbus.publish(topic="nm.strategy", msg={"kind": "entry", "symbol": s, "intent": {
                "symbol": s, "side": c["direction"], "ref_price": repr(entry), "stop_price": repr(stop),
                "take_profit": None, "source": SID, "timeframe": "1m",
                "reason": f"tahmin {c['prediction']:.5f}, sıra {c['rank']}/{c['of']}, σ10 {c.get('sigma10')}"}})
            sent.append(s)
        dec["not_forwarded"] = nf
        self.log.info(f"[S11] karar {T}: {dec.get('status')} {dec.get('reason') or ''} aday {len(dec.get('candidates') or [])}"
                      f", iletilen {sent}")
        self.decisions.appendleft({"T": T, "status": dec.get("status"), "reason": dec.get("reason"), "sent": sent,
                                   "not_forwarded": nf})
        d = Path(self.config.data_dir) / "strategy"
        try:
            d.mkdir(parents=True, exist_ok=True)
            with open(d / "s11_decisions.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({k: dec.get(k) for k in ("decision_ms", "status", "reason", "fit_cutoff_ms",
                                                             "quantile_k", "candidates", "not_forwarded")},
                                    ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass
        return dec
