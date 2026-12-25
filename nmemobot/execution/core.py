"""N2 yürütme çekirdeği: botun TEK emir kapısı (ana süreç, parça 0).

Kurallar (CLAUDE_NOTLAR / N_DEVAM, değişmez):
  * Risk onayı olmadan emir yok: her giriş niyeti `RiskGate.check`'ten geçer (N3 tam Risk'i buraya bağlanır).
  * Her giriş korumalıdır: market giriş + reduce-only STOP_MARKET (MARK_PRICE tetik) + reduce-only kâr al
    (MARKET_IF_TOUCHED -> Binance TAKE_PROFIT_MARKET), OUO: biri dolunca diğeri iptal (Nautilus contingency yöneticisi).
  * Kill switch yeni girişi durdurur, kapanışı engellemez, kendiliğinden sıfırlanmaz: data/control/kill.flag ->
    RiskEngine REDUCING (Nautilus yalnız pozisyon azaltan emre izin verir).  Bayrak yalnız kullanıcı komutuyla silinir.
  * Elle kapatma: data/control/close/<SEMBOL>.req (ya da ALL.req) -> market reduce-only kapanış + o coinin
    bekleyen koruma emirleri iptal.  Kill switch açıkken de çalışır.
  * Stop genişlerse miktar azalır: miktar = risk_usdt / |giriş - stop| (üst sınırlar ayrıca).
  * Eksik veri sıfır sayılmaz: fiyat/instrument yoksa niyet reddedilir (UNRATED), tahmin yapılmaz.
  * İkinci emir motoru yok: Nautilus Strategy + ExecutionEngine + RiskEngine kullanılır.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from nautilus_trader.config import StrategyConfig
from nautilus_trader.model.enums import OrderSide, OrderType, TimeInForce, TradingState, TriggerType
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.trading.strategy import Strategy

KILL_FLAG = "kill.flag"
CLOSE_DIR = "close"
TEST_DIR = "test"
ROUNDTRIP_HOLD_S = 20
INTENT_DIR = "intents"         # N2-09 Add Trade: elle işlem isteği (Risk'ten geçer)
PENDING_DIR = "pending"        # N2-09 Manuel Teyit: onay bekleyen niyetler
APPROVE_DIR = "approve"
PROTECT_GRACE_S = 30           # N2-04: kendi pozisyonumuz bu süreden uzun korumasız kalırsa kapatılır          # ROUND_TRIP: giriş dolduktan sonra bu kadar bekle, sonra elle kapat


# ------------------------------------------------------------------ saf hesaplar (test edilir)
@dataclass(frozen=True)
class EntryIntent:
    """Strateji -> yürütme niyeti.  Fiyatlar karar anındaki referans (genelde mark/son fiyat)."""
    symbol: str                 # "BTCUSDT"
    side: str                   # "LONG" | "SHORT"
    ref_price: Decimal
    stop_price: Decimal
    take_profit: Decimal | None
    risk_usdt: Decimal          # stop'a gelinirse kaybedilecek tutar (komisyon hariç)
    source: str                 # strateji / "MANUEL"
    reason: str = ""


@dataclass(frozen=True)
class RiskLimits:
    """İşlem limitleri.  Kaynak: data/settings/limits.json (kullanıcı UI'dan / 'limit' komutuyla yukarı ya da aşağı
    ayarlar; kullanıcı kararı 25.12.2026).  Dosya yoksa config.yaml orders.execution varsayılanları.  Bot ya da
    strateji bu dosyayı DEĞİŞTİRMEZ; her değişiklik işlem defterine yazılır."""
    max_order_notional_usdt: Decimal
    max_risk_per_trade_usdt: Decimal
    max_open_positions: int
    leverage: int


class IntentRejected(Exception):
    pass


def validate_intent(it: EntryIntent) -> None:
    if it.side not in ("LONG", "SHORT"):
        raise IntentRejected(f"yön geçersiz: {it.side}")
    for name in ("ref_price", "stop_price", "risk_usdt"):
        v = getattr(it, name)
        if v is None or v <= 0:
            raise IntentRejected(f"UNRATED: {name} eksik/sıfır")
    if it.side == "LONG" and not it.stop_price < it.ref_price:
        raise IntentRejected("LONG stop girişin altında olmalı")
    if it.side == "SHORT" and not it.stop_price > it.ref_price:
        raise IntentRejected("SHORT stop girişin üstünde olmalı")
    if it.take_profit is not None:
        if it.side == "LONG" and not it.take_profit > it.ref_price:
            raise IntentRejected("LONG hedef girişin üstünde olmalı")
        if it.side == "SHORT" and not it.take_profit < it.ref_price:
            raise IntentRejected("SHORT hedef girişin altında olmalı")


def size_position(it: EntryIntent, lim: RiskLimits, step: Decimal, min_qty: Decimal,
                  min_notional: Decimal | None) -> Decimal:
    """Risk tabanlı miktar: risk / stop mesafesi; tavanlar: işlem başı risk, emir büyüklüğü (notional).
    Adım boyutuna AŞAĞI yuvarlanır (yukarı yuvarlama riski aşabilir).  Alt sınırların altı -> red (büyütülmez)."""
    validate_intent(it)
    dist = abs(it.ref_price - it.stop_price)
    risk = min(it.risk_usdt, lim.max_risk_per_trade_usdt)
    qty = risk / dist
    qty = min(qty, lim.max_order_notional_usdt / it.ref_price)
    qty = (qty / step).to_integral_value(rounding=ROUND_DOWN) * step
    if qty < min_qty:
        raise IntentRejected(f"miktar {qty} < en az {min_qty} (risk/stop ile açılamaz; büyütülmez)")
    if min_notional is not None and qty * it.ref_price < min_notional:
        raise IntentRejected(f"tutar {qty * it.ref_price:.4f} < en az {min_notional} USDT (büyütülmez)")
    return qty


def round_price(p: Decimal, tick: Decimal, side_up: bool) -> Decimal:
    """Fiyatı tick'e yuvarla; koruyucu yönde (stop için güvenli taraf) seçilir."""
    q = p / tick
    q = q.to_integral_value(rounding="ROUND_CEILING" if side_up else "ROUND_FLOOR")
    return q * tick


LIMIT_FIELDS = {"max_order_notional_usdt": (Decimal("1"), Decimal("100000")),
                "max_risk_per_trade_usdt": (Decimal("0.1"), Decimal("10000")),
                "max_open_positions": (1, 100), "leverage": (1, 125)}       # yalnız teknik geçerlilik (Binance üst sınırı)


MODES = {"operator_confirm": (False, True), "external_policy": ("REPORT", "CLOSE")}
DEFAULT_MODES = {"operator_confirm": False, "external_policy": "REPORT"}


def load_modes(path: Path) -> dict:
    """N2-09 / N2-05 çalışma modları (limits.json içinde, kullanıcı ayarlar).  operator_confirm: strateji niyetleri
    onay bekler.  external_policy: bot dışı pozisyon REPORT (izle, o coinde işlem yok) ya da CLOSE (kapat)."""
    out = dict(DEFAULT_MODES)
    if path.exists():
        d = json.loads(path.read_text(encoding="utf-8")).get("modes", {})
        for k, v in d.items():
            if k not in MODES or v not in MODES[k]:
                raise ValueError(f"mod geçersiz: {k}={v} (geçerli: {MODES.get(k)})")
            out[k] = v
    return out


def validate_limits(d: dict) -> RiskLimits:
    out = {}
    for k, (lo, hi) in LIMIT_FIELDS.items():
        if k not in d:
            raise ValueError(f"limit eksik: {k}")
        v = d[k]
        if isinstance(v, bool):
            raise ValueError(f"{k} sayı olmalı")
        v = int(v) if isinstance(lo, int) else Decimal(str(v))
        if not lo <= v <= hi:
            raise ValueError(f"{k} {lo}..{hi} aralığında olmalı (gelen {v})")
        out[k] = v
    return RiskLimits(**out)


def load_limits(path: Path, defaults: RiskLimits) -> tuple[RiskLimits, str]:
    """Döner: (limitler, kaynak).  Dosya bozuksa varsayılana dönülmez -> hata (sessiz gevşeme/daralma yok)."""
    if not path.exists():
        return defaults, "config.yaml"
    d = json.loads(path.read_text(encoding="utf-8"))
    return validate_limits(d.get("limits", d)), str(path)


def save_limits(path: Path, lim: RiskLimits, by: str, modes: dict | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    prev = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"limits": {k: str(v) if isinstance(v, Decimal) else v for k, v in lim.__dict__.items()},
                               "modes": {**DEFAULT_MODES, **prev.get("modes", {}), **(modes or {})},
                               "updated_at": datetime.now(timezone.utc).isoformat(), "updated_by": by},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def kill_switch_on(control_dir: Path) -> bool:
    return (control_dir / KILL_FLAG).exists()


def set_kill_switch(control_dir: Path, on: bool, reason: str = "KULLANICI") -> None:
    control_dir.mkdir(parents=True, exist_ok=True)
    f = control_dir / KILL_FLAG
    if on:
        f.write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "reason": reason}), encoding="utf-8")
    elif f.exists():
        f.unlink()


def request_close(control_dir: Path, symbol: str | None) -> Path:
    d = control_dir / CLOSE_DIR
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{(symbol or 'ALL').upper()}.req"
    f.write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")
    return f


def request_roundtrip(control_dir: Path, symbol: str) -> Path:
    """N2-03 ROUND_TRIP bağlantı testi isteği (yalnız kullanıcı onayıyla çalıştırılır; komut: demo-test)."""
    d = control_dir / TEST_DIR
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"roundtrip_{symbol.upper()}.req"
    f.write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")
    return f


def intent_to_json(it: EntryIntent) -> dict:
    return {"symbol": it.symbol, "side": it.side, "ref_price": str(it.ref_price), "stop_price": str(it.stop_price),
            "take_profit": None if it.take_profit is None else str(it.take_profit), "risk_usdt": str(it.risk_usdt),
            "source": it.source, "reason": it.reason}


def intent_from_json(d: dict) -> EntryIntent:
    def dec(k):
        v = d.get(k)
        return None if v in (None, "") else Decimal(str(v))
    return EntryIntent(str(d["symbol"]).upper(), str(d["side"]).upper(), dec("ref_price"), dec("stop_price"),
                       dec("take_profit"), dec("risk_usdt"), str(d.get("source") or "MANUEL"), str(d.get("reason") or ""))


def write_request(control_dir: Path, sub: str, name: str, payload: dict) -> Path:
    d = control_dir / sub
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{name}.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)
    return f


def pending_close_requests(control_dir: Path) -> list[str]:
    d = control_dir / CLOSE_DIR
    return sorted(p.stem for p in d.glob("*.req")) if d.exists() else []


def fill_vs_reference(side: str, px: Decimal, quote) -> dict:
    """N2-10: Demo doluşu, aynı andaki referans (mainnet) defterin karşı tarafıyla kıyaslanır.  Pozitif kayma =
    aleyhimize (alışta daha pahalı, satışta daha ucuz).  Referans yoksa UNRATED (sıfır sayılmaz)."""
    if quote is None:
        return {"ref": "UNRATED"}
    bid, ask = quote.bid_price.as_decimal(), quote.ask_price.as_decimal()
    ref = ask if side == "BUY" else bid
    if ref <= 0:
        return {"ref": "UNRATED"}
    slip = (px - ref) / ref * 10000 if side == "BUY" else (ref - px) / ref * 10000
    return {"ref_bid": str(bid), "ref_ask": str(ask), "slip_bps": round(float(slip), 2)}


def mark_price_stop(bracket):
    """nautilus_trader 1.231.0 OrderFactory.bracket STOP_MARKET bacağında sl_trigger_type'ı yok sayıyor
    (factories.pyx: trigger_type=TriggerType.DEFAULT sabit) -> Binance'te workingType=CONTRACT_PRICE (son fiyat) olurdu.
    Stop bacağı aynı kimlik/bağlarla MARK_PRICE tetikli olarak yeniden kurulur (eski botta stop MARK_PRICE'tı)."""
    from nautilus_trader.core.uuid import UUID4
    from nautilus_trader.model.orders import OrderList, StopMarketOrder
    entry, sl, *rest = bracket.orders
    if sl.order_type != OrderType.STOP_MARKET or sl.trigger_type == TriggerType.MARK_PRICE:
        return bracket
    new_sl = StopMarketOrder(
        trader_id=sl.trader_id, strategy_id=sl.strategy_id, instrument_id=sl.instrument_id,
        client_order_id=sl.client_order_id, order_side=sl.side, quantity=sl.quantity,
        trigger_price=sl.trigger_price, trigger_type=TriggerType.MARK_PRICE, init_id=UUID4(), ts_init=sl.ts_init,
        time_in_force=sl.time_in_force, reduce_only=True, quote_quantity=sl.is_quote_quantity,
        emulation_trigger=sl.emulation_trigger, trigger_instrument_id=sl.trigger_instrument_id,
        contingency_type=sl.contingency_type, order_list_id=sl.order_list_id, linked_order_ids=sl.linked_order_ids,
        parent_order_id=sl.parent_order_id, tags=sl.tags)
    return OrderList(bracket.id, [entry, new_sl, *rest])


# ------------------------------------------------------------------ Nautilus stratejisi
class ExecutionCoreConfig(StrategyConfig, frozen=True):
    data_dir: str = "data"
    max_order_notional_usdt: float = 50.0
    max_risk_per_trade_usdt: float = 2.0
    max_open_positions: int = 3
    leverage: int = 3
    control_poll_s: int = 2
    manage_contingent_orders: bool = True        # OUO: stop ya da hedef dolunca diğeri iptal
    repo_tests_path: str = "config/demo_tests.yaml"


class ExecutionCore(Strategy):
    """Emir kapısı.  Strateji mantığı içermez: niyet alır, Risk'ten geçirir, korumalı emir gönderir, kontrol
    dosyalarını (kill switch, elle kapatma) uygular, işlem defterini yazar."""

    def __init__(self, config: ExecutionCoreConfig) -> None:
        super().__init__(config)
        self.control_dir = Path(config.data_dir) / "control"
        self.ledger_dir = Path(config.data_dir) / "ledger"
        self.default_limits = RiskLimits(Decimal(str(config.max_order_notional_usdt)),
                                         Decimal(str(config.max_risk_per_trade_usdt)),
                                         config.max_open_positions, config.leverage)
        self.limits_path = Path(config.data_dir) / "settings" / "limits.json"
        self.limits = self.default_limits
        self._limits_mtime = None
        self.limits_error: str | None = None
        self.rejected: list[tuple[EntryIntent, str]] = []
        self.roundtrip: dict | None = None          # {"s", "phase": WAIT_PRICE|OPEN|HOLD|CLOSING, "t"}
        self.modes = dict(DEFAULT_MODES)
        self._unprotected_since: dict[str, int] = {}
        self._external_seen: set[str] = set()
        self._started_ns = 0

    # ---- yaşam döngüsü
    def _reload_limits(self) -> None:
        m = self.limits_path.stat().st_mtime if self.limits_path.exists() else None
        if m == self._limits_mtime:
            return
        self._limits_mtime = m
        try:
            lim, src = load_limits(self.limits_path, self.default_limits)
        except Exception as e:  # noqa: BLE001
            # bozuk dosya: yeni giriş durur (eski ya da varsayılan limitle devam edilmez), kapanış serbest
            self.limits_error = str(e)
            self.log.error(f"[LİMİT] limits.json geçersiz, yeni giriş durduruldu: {e}")
            self._ledger({"t": "limits_error", "why": str(e)})
            return
        try:
            self.modes = load_modes(self.limits_path)
        except Exception as e:  # noqa: BLE001
            self.limits_error = str(e)
            self.log.error(f"[LİMİT] mod geçersiz, yeni giriş durduruldu: {e}")
            return
        self.limits_error = None
        if lim != self.limits or src != "config.yaml":
            self._ledger({"t": "limits", "source": src, **{k: str(v) for k, v in lim.__dict__.items()}})
            self.log.info(f"[LİMİT] {src}: emir <= {lim.max_order_notional_usdt} USDT, risk <= "
                          f"{lim.max_risk_per_trade_usdt} USDT, pozisyon <= {lim.max_open_positions}, kaldıraç {lim.leverage}x")
        self.limits = lim

    def on_start(self) -> None:
        self._started_ns = self.clock.timestamp_ns()
        self._reload_limits()
        self._apply_kill_switch()
        self._queue_repo_tests()
        from datetime import timedelta
        self.clock.set_timer("exec_control", timedelta(seconds=self.config.control_poll_s), callback=self._on_control)

    def on_stop(self) -> None:
        if "exec_control" in self.clock.timer_names:
            self.clock.cancel_timer("exec_control")
        # koruma emirleri Binance'te KALIR (bot kapalıyken de pozisyon korunur); burada iptal edilmez

    def _apply_kill_switch(self) -> None:
        on = kill_switch_on(self.control_dir)
        re = self._risk_engine()
        if re is None:
            return
        want = TradingState.REDUCING if on else TradingState.ACTIVE
        if re.trading_state != want and re.trading_state != TradingState.HALTED:
            re.set_trading_state(want)
            self.log.warning(f"[KILL SWITCH] {'AÇIK: yeni giriş yok, kapanış serbest' if on else 'kapalı'}")
            self._ledger({"t": "kill_switch", "on": on})

    def _risk_engine(self):
        """node.build() sonrası build_node bağlar (Strategy'nin RiskEngine'e doğrudan erişimi yok)."""
        return getattr(self, "_kernel_risk_engine", None)

    def _on_control(self, _event) -> None:
        self._reload_limits()
        self._apply_kill_switch()
        self._watch_positions()
        self._process_manual()
        self._roundtrip_step()
        for sym in pending_close_requests(self.control_dir):
            try:
                self.close_symbol(None if sym == "ALL" else sym, reason="ELLE")
            finally:
                try:
                    (self.control_dir / CLOSE_DIR / f"{sym}.req").unlink()
                except OSError:
                    pass

    # ---- N2-04 / N2-05: korumasız ve dış pozisyon bekçisi
    def _watch_positions(self) -> None:
        now = self.clock.timestamp_ns()
        for pos in list(self.cache.positions_open()):
            sym = pos.instrument_id.symbol.value.removesuffix("-PERP")
            own = pos.strategy_id == self.id
            if not own:
                if sym not in self._external_seen:
                    self._external_seen.add(sym)
                    self.log.warning(f"[DIŞ POZİSYON] {sym} {pos.side.name} {pos.quantity} (bot açmadı); politika "
                                     f"{self.modes['external_policy']}; bu coinde yeni giriş yok")
                    self._ledger({"t": "external_position", "s": sym, "side": pos.side.name, "qty": str(pos.quantity),
                                  "policy": self.modes["external_policy"]})
                    if self.modes["external_policy"] == "CLOSE":
                        self.cancel_all_orders(pos.instrument_id)
                        self.close_position(pos, reduce_only=True, tags=["close:DIS_POZISYON"])
                continue
            stops = [o for o in self.cache.orders_open(instrument_id=pos.instrument_id)
                     if o.is_reduce_only and o.order_type in (OrderType.STOP_MARKET, OrderType.TRAILING_STOP_MARKET)]
            inflight = [o for o in self.cache.orders_inflight(instrument_id=pos.instrument_id) if o.is_reduce_only]
            if stops or inflight:
                self._unprotected_since.pop(sym, None)
                continue
            t0 = self._unprotected_since.setdefault(sym, now)
            if (now - max(t0, self._started_ns)) / 1e9 >= PROTECT_GRACE_S:
                self.log.error(f"[KORUMASIZ] {sym}: {PROTECT_GRACE_S} sn'den uzun stop yok -> kapatılıyor")
                self._ledger({"t": "unprotected_close", "s": sym, "qty": str(pos.quantity)})
                self.close_position(pos, reduce_only=True, tags=["close:KORUMASIZ"])
                self._unprotected_since.pop(sym, None)

    # ---- N2-09: Add Trade (elle işlem) ve Manuel Teyit
    def _process_manual(self) -> None:
        for sub in (INTENT_DIR, APPROVE_DIR):
            d = self.control_dir / sub
            for f in sorted(d.glob("*.json")) if d.exists() else []:
                try:
                    if sub == INTENT_DIR:                       # elle işlem: kullanıcı kendisi istedi -> onay gerekmez
                        it = intent_from_json(json.loads(f.read_text(encoding="utf-8")))
                        self._ledger({"t": "manual_intent", **intent_to_json(it)})
                        self.submit_entry(it, confirmed=True)
                    else:                                        # onay: pending/<ad>.json -> gönder
                        p = self.control_dir / PENDING_DIR / f.name
                        if p.exists():
                            it = intent_from_json(json.loads(p.read_text(encoding="utf-8")))
                            self._ledger({"t": "intent_approved", "id": f.stem, "s": it.symbol})
                            p.unlink()
                            self.submit_entry(it, confirmed=True)
                except Exception as e:  # noqa: BLE001
                    self.log.error(f"[ELLE] {f.name} işlenemedi: {e}")
                    self._ledger({"t": "manual_error", "file": f.name, "why": str(e)})
                finally:
                    try:
                        f.unlink()
                    except OSError:
                        pass

    # ---- N2-03 ROUND_TRIP: en küçük miktarla giriş + koruma -> bekle -> elle kapat -> düz mü
    def _roundtrip_step(self) -> None:
        d = self.control_dir / TEST_DIR
        now = self.clock.timestamp_ns()
        if self.roundtrip is None:
            reqs = sorted(d.glob("roundtrip_*.req")) if d.exists() else []
            if not reqs:
                return
            sym = reqs[0].stem.removeprefix("roundtrip_")
            reqs[0].unlink()
            iid = InstrumentId.from_str(f"{sym}-PERP.BINANCE")
            self.subscribe_quote_ticks(iid)
            self.roundtrip = {"s": sym, "iid": iid, "phase": "WAIT_PRICE", "t": now}
            self._ledger({"t": "roundtrip_start", "s": sym})
            return
        rt = self.roundtrip
        age_s = (now - rt["t"]) / 1e9
        if rt["phase"] == "WAIT_PRICE":
            q = self.cache.quote_tick(rt["iid"])
            inst = self.cache.instrument(rt["iid"])
            if q is None or inst is None:
                if age_s > 60:
                    self._roundtrip_end("FAIL", "60 sn'de fiyat yok")
                return
            mid = (q.bid_price.as_decimal() + q.ask_price.as_decimal()) / 2
            min_qty = inst.min_quantity.as_decimal() if inst.min_quantity else inst.size_increment.as_decimal()
            mn = inst.min_notional.as_decimal() if inst.min_notional else Decimal(0)
            qty_need = max(min_qty, (mn * Decimal("1.05") / mid / inst.size_increment.as_decimal()).to_integral_value(
                rounding="ROUND_CEILING") * inst.size_increment.as_decimal())
            dist = mid * Decimal("0.01")                                  # stop/hedef %1
            it = EntryIntent(rt["s"], "LONG", mid, mid - dist, mid + dist, qty_need * dist * Decimal("1.0001"),
                             "ROUND_TRIP", "N2-03 bağlantı testi")
            ok = self.submit_entry(it)
            if not ok:
                return self._roundtrip_end("FAIL", self.rejected[-1][1] if self.rejected else "giriş reddi")
            rt.update(phase="OPEN", t=now)
        elif rt["phase"] == "OPEN":
            pos = self.cache.positions_open(instrument_id=rt["iid"])
            prot = [o for o in self.cache.orders_open(instrument_id=rt["iid"]) if o.is_reduce_only]
            if pos and len(prot) == 2:
                self._ledger({"t": "roundtrip_protected", "s": rt["s"], "orders": [o.order_type.name for o in prot]})
                rt.update(phase="HOLD", t=now)
            elif age_s > 60:
                self.close_symbol(rt["s"], "ROUND_TRIP_ZAMAN_ASIMI")
                rt.update(phase="CLOSING", t=now, fail="60 sn'de pozisyon + 2 koruma emri görülmedi")
        elif rt["phase"] == "HOLD" and age_s >= ROUNDTRIP_HOLD_S:
            self.close_symbol(rt["s"], "ROUND_TRIP")
            rt.update(phase="CLOSING", t=now)
        elif rt["phase"] == "CLOSING":
            flat = not self.cache.positions_open(instrument_id=rt["iid"])
            no_orders = not self.cache.orders_open(instrument_id=rt["iid"])
            if flat and no_orders:
                self._roundtrip_end("FAIL" if rt.get("fail") else "PASS", rt.get("fail", "giriş + 2 koruma + kapanış + düz"))
            elif age_s > 60:
                self._roundtrip_end("FAIL", f"kapanış sonrası düz değil (pozisyon={not flat}, emir={not no_orders})")

    def _queue_repo_tests(self) -> None:
        """config/demo_tests.yaml'daki testler (kullanıcı onaylı) bir kez çalışır; yapılanlar
        data/ledger/tests_done.json'da.  Uzaktan (repo üzerinden) Demo testi başlatmanın tek yolu."""
        import yaml
        f = Path(self.config.repo_tests_path)
        if not f.exists():
            return
        done_f = self.ledger_dir / "tests_done.json"
        done = json.loads(done_f.read_text(encoding="utf-8")) if done_f.exists() else {}
        for t in (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("tests", []):
            if t.get("id") in done or t.get("test") != "round-trip":
                continue
            request_roundtrip(self.control_dir, t["symbol"])
            self._pending_test_id = t["id"]
            self._ledger({"t": "repo_test_queued", "id": t["id"], "s": t["symbol"]})
            break                                         # aynı anda tek test

    def _roundtrip_end(self, result: str, why: str) -> None:
        tid = getattr(self, "_pending_test_id", None)
        if tid:
            done_f = self.ledger_dir / "tests_done.json"
            self.ledger_dir.mkdir(parents=True, exist_ok=True)
            done = json.loads(done_f.read_text(encoding="utf-8")) if done_f.exists() else {}
            done[tid] = {"result": result, "why": why, "at": datetime.now(timezone.utc).isoformat()}
            done_f.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
            self._pending_test_id = None
        rt = self.roundtrip or {}
        (self.log.info if result == "PASS" else self.log.error)(f"[ROUND_TRIP] {rt.get('s')}: {result} — {why}")
        self._ledger({"t": "roundtrip_result", "s": rt.get("s"), "result": result, "why": why})
        self.roundtrip = None

    # ---- giriş
    def submit_entry(self, it: EntryIntent, confirmed: bool = False) -> bool:
        """Döner: emir gönderildi mi.  Reddedilen niyet sebebiyle kaydedilir (sessiz düşmez).
        Manuel Teyit modunda (operator_confirm) onaylanmamış strateji niyeti bekleyen listeye yazılır."""
        if self.modes.get("operator_confirm") and not confirmed and it.source not in ("ROUND_TRIP",):
            pid = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}_{it.symbol}"
            write_request(self.control_dir, PENDING_DIR, pid, intent_to_json(it))
            self.log.info(f"[TEYİT BEKLİYOR] {pid}: {it.symbol} {it.side} ({it.source})")
            self._ledger({"t": "intent_pending", "id": pid, **intent_to_json(it)})
            return False
        try:
            if kill_switch_on(self.control_dir):
                raise IntentRejected("kill switch açık: yeni giriş yok")
            if self.limits_error:
                raise IntentRejected(f"limit dosyası geçersiz: {self.limits_error}")
            iid = InstrumentId.from_str(f"{it.symbol}-PERP.BINANCE")
            inst = self.cache.instrument(iid)
            if inst is None:
                raise IntentRejected(f"UNRATED: instrument yok ({iid})")
            open_n = len(self.cache.positions_open())
            if open_n >= self.limits.max_open_positions:
                raise IntentRejected(f"açık pozisyon sınırı ({open_n}/{self.limits.max_open_positions})")
            if self.cache.positions_open(instrument_id=iid):
                raise IntentRejected("bu coinde zaten açık pozisyon var")
            if self.cache.orders_open(instrument_id=iid) or self.cache.orders_inflight(instrument_id=iid):
                raise IntentRejected("bu coinde bekleyen emir var (çift giriş önlendi)")
            min_notional = Decimal(str(inst.min_notional.as_decimal())) if inst.min_notional else None
            qty = size_position(it, self.limits, inst.size_increment.as_decimal(),
                                inst.min_quantity.as_decimal() if inst.min_quantity else inst.size_increment.as_decimal(),
                                min_notional)
            long_ = it.side == "LONG"
            tick = inst.price_increment.as_decimal()
            sl = round_price(it.stop_price, tick, side_up=not long_)      # LONG stop aşağı, SHORT stop yukarı
            tp = round_price(it.take_profit, tick, side_up=long_) if it.take_profit is not None else None
            kw = dict(instrument_id=iid, order_side=OrderSide.BUY if long_ else OrderSide.SELL,
                      quantity=inst.make_qty(qty), entry_order_type=OrderType.MARKET,
                      sl_order_type=OrderType.STOP_MARKET, sl_trigger_price=inst.make_price(sl),
                      sl_trigger_type=TriggerType.MARK_PRICE, time_in_force=TimeInForce.GTC,
                      entry_tags=[f"src:{it.source}"])
            if tp is not None:
                kw.update(tp_order_type=OrderType.MARKET_IF_TOUCHED, tp_trigger_price=inst.make_price(tp),
                          tp_trigger_type=TriggerType.MARK_PRICE)
            else:
                raise IntentRejected("hedef (take_profit) zorunlu: OUO çift olmadan giriş yok")
            bracket = mark_price_stop(self.order_factory.bracket(**kw))
            if self.cache.quote_tick(iid) is None:
                self.subscribe_quote_ticks(iid)             # N2-10: doluş anındaki mainnet fiyatı için
            self.submit_order_list(bracket)
            self._ledger({"t": "entry_submitted", "s": it.symbol, "side": it.side, "qty": str(qty), "sl": str(sl),
                          "tp": str(tp), "ref": str(it.ref_price), "risk_usdt": str(it.risk_usdt),
                          "src": it.source, "reason": it.reason,
                          "orders": [str(o.client_order_id) for o in bracket.orders]})
            return True
        except IntentRejected as e:
            self.rejected.append((it, str(e)))
            self.log.warning(f"[NİYET REDDİ] {it.symbol} {it.side} ({it.source}): {e}")
            self._ledger({"t": "intent_rejected", "s": it.symbol, "side": it.side, "src": it.source, "why": str(e)})
            return False

    # ---- kapanış (kill switch açıkken de çalışır)
    def close_symbol(self, symbol: str | None, reason: str) -> int:
        n = 0
        for pos in list(self.cache.positions_open()):
            if symbol and pos.instrument_id.symbol.value.removesuffix("-PERP") != symbol:
                continue
            self.cancel_all_orders(pos.instrument_id)
            self.close_position(pos, reduce_only=True, tags=[f"close:{reason}"])
            self._ledger({"t": "close_requested", "s": pos.instrument_id.symbol.value, "reason": reason})
            n += 1
        if n == 0:
            self.log.info(f"[KAPAT] {symbol or 'TÜMÜ'}: açık pozisyon yok")
        return n

    # ---- olaylar -> işlem defteri
    def on_order_filled(self, event) -> None:
        rec = {"t": "fill", "order": str(event.client_order_id), "s": event.instrument_id.symbol.value,
               "side": event.order_side.name, "qty": str(event.last_qty), "px": str(event.last_px),
               "commission": str(event.commission), "liq": event.liquidity_side.name}
        rec.update(fill_vs_reference(event.order_side.name, event.last_px.as_decimal(),
                                     self.cache.quote_tick(event.instrument_id)))
        self._ledger(rec)

    def on_order_rejected(self, event) -> None:
        self.log.error(f"[EMİR REDDİ] {event.client_order_id}: {event.reason}")
        self._ledger({"t": "order_rejected", "order": str(event.client_order_id), "why": str(event.reason)})

    def on_order_denied(self, event) -> None:
        self.log.warning(f"[RİSK REDDİ] {event.client_order_id}: {event.reason}")
        self._ledger({"t": "order_denied", "order": str(event.client_order_id), "why": str(event.reason)})

    def on_position_closed(self, event) -> None:
        self._ledger({"t": "position_closed", "s": event.instrument_id.symbol.value,
                      "realized_pnl": str(event.realized_pnl), "duration_ns": event.duration_ns})

    def _ledger(self, rec: dict) -> None:
        rec = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), **rec}
        try:
            self.ledger_dir.mkdir(parents=True, exist_ok=True)
            with open(self.ledger_dir / f"trades_{datetime.now(timezone.utc):%Y%m}.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError as e:
            self.log.error(f"işlem defteri yazılamadı: {e}")
