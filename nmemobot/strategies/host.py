"""StrategyHost: taşınan stratejileri ana süreçte (parça 0) çalıştıran Nautilus Actor'ü.

  * Ayar: data/settings/strategy_settings.json (eski botun dosyası ilk açılışta aynen aktarılır; kullanıcı UI'dan
    değiştirir).  Yalnız active=true ve TAŞINMIŞ stratejiler çalışır; taşınmamış aktif strateji günlüğe yazılır.
  * Her strateji kendi sembol listesi için KAPANMIŞ 15m Binance mumlarını alır (ısınma: need_15m mum), eksik mumda
    strateji sıfırlanır (eski tf.py kuralı: mum sentezlenmez).
  * Çıktılar emir değil NİYETTİR: msgbus "nm.strategy" -> ExecutionCore (Risk, limitler, kill switch).  Strateji
    Risk'i aşamaz, boyutlandırmaz.
  * Aynı sembolde aynı anda tek pozisyon (eski max_per_symbol=1): sahip strateji pozisyonun kaynağıdır.
"""
from __future__ import annotations

import json
import shutil
from datetime import timedelta
from pathlib import Path

from nautilus_trader.common.actor import Actor
from nautilus_trader.config import ActorConfig
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.identifiers import InstrumentId

from nmemobot.strategies.tf import IV, XBar

PORTED = {"S20_SUPERTREND": "nmemobot.strategies.s20_supertrend:S20Supertrend",
          **{sid: f"nmemobot.strategies.suite_strategies:{cls}" for sid, cls in (
              ("S01_ALPHATREND", "S01AlphaTrend"), ("S02_EMA_TREND", "S02EmaTrend"), ("S03_FVG", "S03Fvg"),
              ("S04_DONCHIAN", "S04Donchian"), ("S05_RANGE_MEANREV", "S05MeanRev"), ("S06_VWAP_RECLAIM", "S06Vwap"),
              ("S07_SQUEEZE", "S07Squeeze"), ("S08_FUNDING_OI", "S08FundingOi"), ("S09_PREV_DAY_FAIL", "S09PrevDay"),
              ("S10_CVD_DIVERGENCE", "S10Cvd"))},
          "S12_FIBONACCI_TREND_PULLBACK": "nmemobot.strategies.structural:S12FibPullback",
          "S13_ORDER_BLOCK_BOS_RETEST": "nmemobot.strategies.structural:S13OrderBlock",
          "S14_SUPPLY_DEMAND_RETEST": "nmemobot.strategies.structural:S14SupplyDemand",
          "S15_PIVOT_SR_BREAKOUT_RETEST": "nmemobot.strategies.structural:S15PivotSR",
          "S16_SMC_SWEEP_MSS_RETEST": "nmemobot.strategies.smc:S16SmartMoney",
          "S18_INTRADAY_MOMENTUM": "nmemobot.strategies.s17_19:S18IntradayMomentum",
          "S21_ELLIOTT_WAVE": "nmemobot.strategies.s21_elliott_wave:S21ElliottWave"}
TIMEFRAMES = ("15m", "30m", "1h", "2h", "4h")      # hepsi doğrulanmış 15m mumlardan (eski tf.Agg; mum sentezlenmez)


def load_class(path: str):
    import importlib
    mod, cls = path.split(":")
    return getattr(importlib.import_module(mod), cls)


def bar_to_xbar(bar: Bar) -> XBar:
    """Binance kline ts_event = kapanış (açılış + 15 dk - 1 ms ya da + 15 dk): açılış = (ts - 1 ms) kovası."""
    ts_ms = bar.ts_event // 1_000_000
    open_ms = (ts_ms - 1) // IV * IV
    q = getattr(bar, "quote_volume", None)                 # BinanceBar: USDT hacmi ve taker alış (S06 VWAP, S10 CVD)
    tbb = getattr(bar, "taker_buy_base_volume", None)
    return XBar(open_ms, IV, float(bar.open), float(bar.high), float(bar.low), float(bar.close), float(bar.volume),
                None if q is None else float(q), None if tbb is None else float(tbb))


def import_settings(path: Path, legacy: str | None) -> str | None:
    if path.exists() or not legacy or not Path(legacy).exists():
        return None
    json.loads(Path(legacy).read_text(encoding="utf-8"))       # biçim kontrolü
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(legacy, path)
    return legacy


class StrategyHostConfig(ActorConfig, frozen=True):
    data_dir: str = "data"
    settings_import_from: str | None = None
    warmup_extra_bars: int = 5
    allowed: tuple[str, ...] | None = None       # Demo'da çalışmasına izin verilen stratejiler (None = taşınmış hepsi)


class StrategyHost(Actor):
    def __init__(self, config: StrategyHostConfig) -> None:
        super().__init__(config)
        self.settings_path = Path(config.data_dir) / "settings" / "strategy_settings.json"
        self.runners: dict[tuple[str, str], object] = {}      # (strateji, sembol) -> örnek
        self.last_open: dict[tuple[str, str], int] = {}
        self._mtime = None

    # ---- ayar
    def on_start(self) -> None:
        try:
            src = import_settings(self.settings_path, self.config.settings_import_from)
            if src:
                self.log.warning(f"[STRATEJİ] ayarların eski bottan aynen aktarıldı: {src}")
        except Exception as e:  # noqa: BLE001
            self.log.error(f"[STRATEJİ] ayar aktarılamadı: {e}")
        self._reload()
        self.clock.set_timer("strategy_settings", timedelta(seconds=10), callback=lambda e: self._reload())

    def on_stop(self) -> None:
        if "strategy_settings" in self.clock.timer_names:
            self.clock.cancel_timer("strategy_settings")

    def _reload(self) -> None:
        m = self.settings_path.stat().st_mtime if self.settings_path.exists() else None
        if m == self._mtime:
            return
        self._mtime = m
        if m is None:
            self.log.info("[STRATEJİ] ayar dosyası yok: strateji çalışmıyor")
            return
        try:
            d = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            self.log.error(f"[STRATEJİ] ayar okunamadı, mevcut stratejiler aynen sürüyor: {e}")
            return
        want = {}
        for sid, cfg in (d.get("strategies") or {}).items():
            if not cfg.get("active"):
                continue
            if sid not in PORTED:
                self.log.warning(f"[STRATEJİ] {sid} aktif ama henüz taşınmadı (N4): çalışmıyor")
                continue
            if self.config.allowed is not None and sid not in self.config.allowed:
                self.log.info(f"[STRATEJİ] {sid} aktif ama Demo izin listesinde değil (orders.execution.strategies_allowed)")
                continue
            tf = cfg.get("timeframe", "15m")
            if tf not in TIMEFRAMES:
                self.log.warning(f"[STRATEJİ] {sid}: zaman dilimi {tf} desteklenmiyor (15m tabanlı: {TIMEFRAMES})")
                continue
            for sym in cfg.get("symbols") or []:
                want[(sid, sym)] = (cfg.get("params") or {}, tf)
        for key in [k for k in self.runners if k not in want]:
            self.runners.pop(key)
            self.log.info(f"[STRATEJİ] durdu: {key[0]} {key[1]}")
        for key, (params, tf) in want.items():
            if key in self.runners and getattr(self.runners[key], "_params_src", None) == (params, tf):
                continue
            sid, sym = key
            iid = InstrumentId.from_str(f"{sym}-PERP.BINANCE")
            if self.cache.instrument(iid) is None:
                self.log.warning(f"[STRATEJİ] {sid} {sym}: instrument yok (listelenmemiş?) — atlandı")
                continue
            from nmemobot.strategies.tf import Agg
            r = load_class(PORTED[sid])(sym, params, tf)
            r._params_src = (params, tf)
            r._agg = Agg(tf)
            self.runners[key] = r
            self.last_open.pop(key, None)
            bt = BarType.from_str(f"{sym}-PERP.BINANCE-15-MINUTE-LAST-EXTERNAL")
            self.subscribe_bars(bt)
            n = r.need_15m() + self.config.warmup_extra_bars
            now = self.clock.utc_now()
            self.request_bars(bt, start=now - timedelta(minutes=15 * n), end=now, limit=min(1500, n))
            self.log.info(f"[STRATEJİ] başladı: {sid} {sym} (ısınma {n} mum, parametreler {params})")

    # ---- mumlar
    def on_historical_data(self, data) -> None:
        if isinstance(data, Bar):
            self._feed(data, live=False)

    def on_bar(self, bar: Bar) -> None:
        self._feed(bar, live=True)

    def _feed(self, bar: Bar, live: bool) -> None:
        sym = bar.bar_type.instrument_id.symbol.value.removesuffix("-PERP")
        xb = bar_to_xbar(bar)
        for (sid, s), r in self.runners.items():
            if s != sym:
                continue
            key = (sid, s)
            last = self.last_open.get(key)
            if last is not None and xb.open_ms <= last:
                continue                                    # tekrar / eski mum
            if last is not None and xb.open_ms != last + IV:
                self.log.warning(f"[STRATEJİ] {sid} {sym}: mum boşluğu ({last} -> {xb.open_ms}), strateji sıfırlandı")
                r.reset()
                r._agg.reset()
            self.last_open[key] = xb.open_ms
            tb = r._agg.add(XBar(xb.open_ms, IV, xb.o, xb.h, xb.l, xb.c, xb.v, xb.q, xb.tbb))   # üst zaman dilimi
            if tb is None:
                continue
            r.tick = float(self.cache.instrument(bar.bar_type.instrument_id).price_increment)
            out = r.on_bar(tb, {"pos": self._pos_ctx(sym, sid), "t": tb.close_ms, "market": None, "warm": not live,
                                "tick": r.tick})
            if live:
                self._act(sid, sym, out, tb)

    def _pos_ctx(self, sym: str, sid: str) -> dict | None:
        """Eski suite agent.position(): strateji YALNIZ kendi açtığı pozisyonu görür (sahip = giriş emri etiketi
        src:<SID>); başka stratejinin / dış pozisyon None (o coinde yeni girişi Risk zaten reddeder)."""
        iid = InstrumentId.from_str(f"{sym}-PERP.BINANCE")
        pos = self.cache.positions_open(instrument_id=iid)
        if not pos:
            return None
        p = pos[0]
        o = self.cache.order(p.opening_order_id)
        owner = next((t[4:] for t in (o.tags or []) if t.startswith("src:")), None) if o is not None else None
        if owner != sid:
            return None
        long_ = p.side.name == "LONG"
        stops = [x for x in self.cache.orders_open(instrument_id=iid)
                 if x.is_reduce_only and x.order_type.name == "STOP_MARKET"]
        tps = [x for x in self.cache.orders_open(instrument_id=iid)
               if x.is_reduce_only and x.order_type.name == "MARKET_IF_TOUCHED"]
        stop = float(stops[0].trigger_price) if stops else (-1e18 if long_ else 1e18)   # stop yoksa her lehe öneri geçer
        return {"position_id": str(p.id), "strategy_id": owner, "direction": p.side.name,
                "avg_entry": float(p.avg_px_open), "stop": stop,
                "target": float(tps[0].trigger_price) if tps else None, "state": "OPEN",
                "opened_ms": p.ts_opened // 1_000_000}

    def _act(self, sid: str, sym: str, out, xb: XBar) -> None:
        def intent(plan):
            return {"symbol": sym, "side": plan["direction"], "ref_price": str(plan["entry_ref"]),
                    "stop_price": str(plan["stop"]), "take_profit": None if plan.get("target_price") is None
                    else str(plan["target_price"]), "source": sid,
                    "reason": f"{plan.get('stop_rule', '')} @ {plan.get('tf_bar_open_ms')}",
                    "timeframe": plan.get("timeframe") or "15m"}
        msg = None
        if out.reverse and out.plan:
            msg = {"kind": "reverse", "symbol": sym, "intent": intent(out.plan), "reason": (out.exit or {}).get("reason")}
        elif out.exit:
            msg = {"kind": "exit", "symbol": sym, "reason": out.exit.get("reason")}
        elif out.stop_update is not None:
            msg = {"kind": "stop", "symbol": sym, "stop": out.stop_update, "src": sid}
        elif out.result in ("LONG", "SHORT") and out.plan:
            if out.plan.get("target_r") is not None and out.plan.get("target_price") is None:
                tr = float(out.plan["target_r"])
                e, st = float(out.plan["entry_ref"]), float(out.plan["stop"])
                out.plan["target_price"] = e + (e - st) * tr
            msg = {"kind": "entry", "symbol": sym, "intent": intent(out.plan)}
        if msg is not None:
            self.log.info(f"[STRATEJİ] {sid} {sym}: {msg['kind']} ({out.result}, {out.reason_codes})")
            self.msgbus.publish(topic="nm.strategy", msg=msg)
            self._record(sid, sym, out, xb)

    def _record(self, sid: str, sym: str, out, xb: XBar) -> None:
        d = Path(self.config.data_dir) / "strategy"
        try:
            d.mkdir(parents=True, exist_ok=True)
            with open(d / "signals.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"sid": sid, "s": sym, "bar_open_ms": xb.open_ms, **out.to_dict()},
                                    ensure_ascii=False, default=str) + "\n")
        except OSError as e:
            self.log.error(f"[STRATEJİ] sinyal kaydı yazılamadı: {e}")

