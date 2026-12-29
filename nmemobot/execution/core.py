"""N2 yürütme çekirdeği: botun TEK emir kapısı (ana süreç, parça 0).

Kurallar (CLAUDE_NOTLAR / N_DEVAM, değişmez):
  * Risk onayı olmadan emir yok: her giriş niyeti `RiskGate.check`'ten geçer (N3 tam Risk'i buraya bağlanır).
  * Her giriş korumalıdır: market giriş + reduce-only STOP_MARKET (MARK_PRICE tetik) + reduce-only kâr al
    (MARKET_IF_TOUCHED -> Binance TAKE_PROFIT_MARKET).  26.12: Nautilus Binance istemcisi bağlı emir listesini
    (OTO/OUO) reddediyor (UNSUPPORTED_OCO_CONDITIONAL_ORDERS) -> giriş tek emir; koruma emirleri giriş dolunca
    ayrı reduce-only emirler olarak gönderilir; pozisyon kapanınca kalan koruma iptal edilir (OUO yerine).
  * Kill switch yeni girişi durdurur, kapanışı engellemez, kendiliğinden sıfırlanmaz: data/control/kill.flag ->
    RiskEngine REDUCING (Nautilus yalnız pozisyon azaltan emre izin verir).  Bayrak yalnız kullanıcı komutuyla silinir.
  * Elle kapatma: data/control/close/<SEMBOL>.req (ya da ALL.req) -> market reduce-only kapanış + o coinin
    bekleyen koruma emirleri iptal.  Kill switch açıkken de çalışır.
  * Miktarı N3 Risk belirler (nmemobot.risk.engine, kullanıcının risk_limits.json profili); strateji aşamaz.
    Stop genişlerse miktar azalır (risk / stop mesafesi).
  * Eksik veri sıfır sayılmaz: fiyat/instrument yoksa niyet reddedilir (UNRATED), tahmin yapılmaz.
  * İkinci emir motoru yok: Nautilus Strategy + ExecutionEngine + RiskEngine kullanılır.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

from nautilus_trader.config import StrategyConfig
from nautilus_trader.model.enums import OrderSide, OrderType, TimeInForce, TradingState, TriggerType
from nautilus_trader.model.identifiers import ClientOrderId, InstrumentId
from nautilus_trader.trading.strategy import Strategy

KILL_FLAG = "kill.flag"
CLOSE_DIR = "close"
TEST_DIR = "test"
ROUNDTRIP_HOLD_S = 20
INTENT_DIR = "intents"         # N2-09 Add Trade: elle işlem isteği (Risk'ten geçer)
PENDING_DIR = "pending"        # N2-09 Manuel Teyit: onay bekleyen niyetler
APPROVE_DIR = "approve"
STOP_STEP_PCT = 0.05            # takip stopu: en az %0,05 iyileşme (başabaş hariç)
STOP_MIN_INTERVAL_S = 5         # sembol başına en sık 5 sn'de bir değiştirme
STOP_FAIL_BACKOFF_S = 60        # reddedilen stop sonrası o sembolde bekleme (Binance -2021 sağanağı olmasın)
STOP_PAY_MAX_TICK = 8           # -2021 sonrası güvenlik payı tavanı (tick): mark bayatlığına karşı uyarlamalı pay
PROTECT_GRACE_S = 30           # N2-04: kendi pozisyonumuz bu süreden uzun korumasız kalırsa kapatılır
# Kapatma emri reddedilirse (ör. borsada pozisyon yok: -2022 ReduceOnly) eskiden sonsuz denenirdi: 28.12.2026'da
# ZILUSDT'de çift kayıt (BOTH + EXTERNAL, zıt yön, net sıfır) yüzünden 7,5 saatte ~900 reddedilen emir oluştu.
# Bu sayıdan sonra denemeyi bırak, durumu yaz ve uyar: emir akışını boşa harcamaktansa kullanıcı karar versin.
# Giriş emri gönderildi ama cache'te hiç görünmediyse bu kadar sonra kayıt yetim sayılır.
# Kısa tutulmaz: emrin cache'e düşmesi ve borsa yanıtı gecikebilir; 180 sn hem güvenli hem
# bir sembolü saatlerce kilitlemeyecek kadar kısa.
PROTECT_YETIM_S = 180
# Stop değiştirme olayı bu kadar gelmezse kayıt yetim sayılır. Daha kısa: stop değiştirme iki istek sürer ve
# gecikirse takip stopu durur, oysa koruma zaten yerinde — beklemenin maliyeti düşük, kilitlenmenin yüksek.
STOP_REPLACE_YETIM_S = 90
# Senkron bir istek olay döngüsünü bu kadar bloke ederse uyarılır. 1 sn seçildi: 15m bar işlemesi için fazla,
# ama ağ gecikmesi için normal sayılabilecek sınırın hemen üstü (gürültü yapmasın).
BLOKAJ_UYARI_S = 1.0
UNPROTECTED_MAX_TRIES = 3          # ROUND_TRIP: giriş dolduktan sonra bu kadar bekle, sonra elle kapat


# ------------------------------------------------------------------ saf hesaplar (test edilir)
@dataclass(frozen=True)
class EntryIntent:
    """Strateji -> yürütme niyeti.  Fiyatlar karar anındaki referans (genelde mark/son fiyat)."""
    symbol: str                 # "BTCUSDT"
    side: str                   # "LONG" | "SHORT"
    ref_price: Decimal
    stop_price: Decimal
    take_profit: Decimal | None
    source: str                 # strateji / "MANUEL" / "ROUND_TRIP"
    reason: str = ""
    max_qty: Decimal | None = None   # isteğe bağlı üst sınır (yalnız küçültür; ör. ROUND_TRIP en küçük miktar)
    timeframe: str = "15m"           # stratejinin mum aralığı (ortak takip stopunun ATR aralığı)


class IntentRejected(Exception):
    pass


def validate_intent(it: EntryIntent) -> None:
    if it.side not in ("LONG", "SHORT"):
        raise IntentRejected(f"yön geçersiz: {it.side}")
    for name in ("ref_price", "stop_price"):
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


def round_price(p: Decimal, tick: Decimal, side_up: bool) -> Decimal:
    """Fiyatı tick'e yuvarla; koruyucu yönde (stop için güvenli taraf) seçilir."""
    q = p / tick
    q = q.to_integral_value(rounding="ROUND_CEILING" if side_up else "ROUND_FLOOR")
    return q * tick


MODES = {"operator_confirm": (False, True), "external_policy": ("REPORT", "CLOSE"), "multileg_enabled": (False, True)}
DEFAULT_MODES = {"operator_confirm": False, "external_policy": "REPORT", "multileg_enabled": False}   # S17/S19 grupları: kapalı = gölge


def load_modes(path: Path) -> dict:
    """N2-09 / N2-05 çalışma modları (data/settings/execution_modes.json, kullanıcı ayarlar).  operator_confirm:
    strateji niyetleri onay bekler (varsayılan KAPALI).  external_policy: bot dışı pozisyon REPORT ya da CLOSE."""
    # 29.12.2026: try/except yoktu ve dosya nesne değilse `.items()` AttributeError atıyordu.  Bu işlev
    # `_reload_limits` içinden çağrılıyor; oradaki except (LimitsError, ValueError, OSError) onu
    # yakalamadığı için bozuk execution_modes.json botu AÇILIŞTA düşürüyordu (on_start:497 bilerek
    # korumasız: hatası limits_error'a yazılsın diye).  oku_nesne biçim hatasını ValueError verir.
    out = dict(DEFAULT_MODES)
    if path.exists():
        for k, v in oku_nesne(path, ad="execution_modes.json").items():
            if k in ("updated_at", "updated_by"):
                continue
            if k not in MODES or v not in MODES[k]:
                raise ValueError(f"mod geçersiz: {k}={v} (geçerli: {MODES.get(k)})")
            out[k] = v
    return out


def save_modes(path: Path, changes: dict, by: str) -> dict:
    cur = load_modes(path)
    for k, v in changes.items():
        if k not in MODES or v not in MODES[k]:
            raise ValueError(f"mod geçersiz: {k}={v}")
        cur[k] = v
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({**cur, "updated_at": datetime.now(timezone.utc).isoformat(), "updated_by": by},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return cur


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
            "take_profit": None if it.take_profit is None else str(it.take_profit),
            "source": it.source, "reason": it.reason, "max_qty": None if it.max_qty is None else str(it.max_qty),
            "timeframe": it.timeframe}


def intent_from_json(d: dict) -> EntryIntent:
    def dec(k):
        v = d.get(k)
        return None if v in (None, "") else Decimal(str(v))
    return EntryIntent(str(d["symbol"]).upper(), str(d["side"]).upper(), dec("ref_price"), dec("stop_price"),
                       dec("take_profit"), str(d.get("source") or "MANUEL"), str(d.get("reason") or ""), dec("max_qty"),
                       str(d.get("timeframe") or "15m"))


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


def entry_and_protection(factory, kw):
    """Bağsız giriş (market) + giriş dolunca gönderilecek koruma tanımı (stop MARK_PRICE, isteğe bağlı hedef).
    Binance istemcisi bağlı emir listesini kabul etmediği için koruma emirleri ayrı gönderilir (submit_protection)."""
    entry = factory.market(instrument_id=kw["instrument_id"], order_side=kw["order_side"], quantity=kw["quantity"],
                           time_in_force=TimeInForce.GTC, tags=kw.get("entry_tags"))
    spec = {"sl": kw["sl_trigger_price"], "tp": kw.get("tp_trigger_price"), "side": kw["order_side"],
            "iid": kw["instrument_id"], "qty": kw["quantity"], "ref": kw.get("ref_price")}
    return entry, spec


def protection_orders(factory, spec, qty, parent_id):
    """Reduce-only STOP_MARKET (MARK_PRICE) + varsa reduce-only MARKET_IF_TOUCHED (MARK_PRICE); bağ (contingency) yok."""
    opp = OrderSide.SELL if spec["side"] == OrderSide.BUY else OrderSide.BUY
    out = [factory.stop_market(instrument_id=spec["iid"], order_side=opp, quantity=qty, trigger_price=spec["sl"],
                               trigger_type=TriggerType.MARK_PRICE, time_in_force=TimeInForce.GTC, reduce_only=True,
                               tags=[f"parent:{parent_id}", "prot:sl"])]
    if spec.get("tp") is not None:
        out.append(factory.market_if_touched(instrument_id=spec["iid"], order_side=opp, quantity=qty,
                                             trigger_price=spec["tp"], trigger_type=TriggerType.MARK_PRICE,
                                             time_in_force=TimeInForce.GTC, reduce_only=True,
                                             tags=[f"parent:{parent_id}", "prot:tp"]))
    return out


# ------------------------------------------------------------------ Nautilus stratejisi
class ExecutionCoreConfig(StrategyConfig, frozen=True):
    data_dir: str = "data"
    risk_import_from: str | None = None          # ilk açılış: eski botun risk_limits.json'u (kullanıcı ayarları)
    brackets_json: str | None = None             # {"SEMBOL"|"*": [{"notional_cap","mmr","maint_amount"}], "_source": ...}
    control_poll_s: int = 2
    fetch_brackets: bool = False                 # canlı node'da True (Demo leverageBracket); testlerde ağ yok
    manage_contingent_orders: bool = True        # OUO: stop ya da hedef dolunca diğeri iptal
    repo_tests_path: str = "config/demo_tests.yaml"
    margin_mode: str | None = None               # canlı: ISOLATED (eski bot); None = hizalama yok (backtest/test)
    auto_align: bool = False
    venue_price_check: bool = False              # veri ve emir ortamı farklıysa (mainnet veri + Demo emir) açılır


from nmemobot.execution.groups import GroupMixin  # noqa: E402


class ExecutionCore(GroupMixin, Strategy):
    """Emir kapısı.  Strateji mantığı içermez: niyet alır, Risk'ten geçirir, korumalı emir gönderir, kontrol
    dosyalarını (kill switch, elle kapatma) uygular, işlem defterini yazar."""

    def __init__(self, config: ExecutionCoreConfig) -> None:
        super().__init__(config)
        self.control_dir = Path(config.data_dir) / "control"
        self.ledger_dir = Path(config.data_dir) / "ledger"
        self.status_path = Path(config.data_dir) / "status" / "execution.json"   # N6 UI-01: anlık görüntü (UI okur)
        self._entry_plan: dict[str, dict] = {}       # sembol -> giriş planı (stop/hedef/kaynak; UI + kapanış kaydı)
        from nmemobot.risk.engine import RiskState
        self.risk_limits_path = Path(config.data_dir) / "settings" / "risk_limits.json"
        self.modes_path = Path(config.data_dir) / "settings" / "execution_modes.json"
        self.risk_state = RiskState(Path(config.data_dir) / "risk" / "state.json")
        self.limits: dict | None = None
        self.limits_info: dict = {}
        self._limits_mtime = ("?",)
        self.limits_error: str | None = None
        self.brackets = json.loads(config.brackets_json) if config.brackets_json else {}
        from nmemobot.risk.guards import EntryGuards
        self.guards_path = Path(config.data_dir) / "settings" / "entry_guards.json"
        self.guards = EntryGuards()                    # varsayılan KAPALI (eski bot; kullanıcı dosyası yoksa)
        from nmemobot.risk.policy_ext import DEFAULTS as _PD, PolicyState
        self.policy_path = Path(config.data_dir) / "settings" / "risk_policy.json"   # RISK: genişletilmiş politika
        self.policy: dict = dict(_PD)                  # varsayılan OFF; yalnız kullanıcı (UI) değiştirir
        self.policy_state = PolicyState(Path(config.data_dir) / "risk" / "policy_state.json")
        self._policy_metrics: dict | None = None
        self._policy_last_ms = 0
        self._planned_risk: dict[str, tuple[float, str]] = {}   # sembol -> (planlanan risk USDT, kaynak strateji)
        self._pending_reverse: dict[str, tuple[EntryIntent, int]] = {}
        self._trailed: set[str] = set()
        from nmemobot.risk.trailing import TrailingEngine, TrailingSettings
        self.trail = TrailingEngine(TrailingSettings(path=str(Path(config.data_dir) / "settings" / "trailing_stop.json")),
                                    costs=None)
        self.trail_state: dict[str, dict] = {}        # sembol -> takip durumu (ortak takip stopu, N3-04)
        self._entry_meta: dict[str, tuple[str, str]] = {}   # sembol -> (kaynak strateji, mum aralığı)
        self._karar_baglam: dict[str, dict] = {}    # sembol -> karar anı bağlamı (pozisyon açılınca dondurulur)
        self._protect_active: dict[str, bool] = {}  # sembol -> ilk koruyucu emir kabul edildi (gecikme ölçümü)
        self.rejected: list[tuple[EntryIntent, str]] = []
        self.roundtrip: dict | None = None          # {"s", "phase": WAIT_PRICE|OPEN|HOLD|CLOSING, "t"}
        self.modes = dict(DEFAULT_MODES)
        self._unprotected_since: dict[str, int] = {}
        self._unprotected_tries: dict[str, int] = {}  # sembol -> korumasız kapatma denemesi (sonsuz döngü koruması)
        self._protect: dict[str, dict] = {}           # giriş emri kimliği -> koruma tanımı (giriş dolunca gönderilir)
        self._stop_replacing: dict[str, tuple[str, str]] = {}   # sembol -> (eski stop, yeni stop): iptal-yeniden gönder
        self._stop_replacing_at: dict[str, int] = {}   # sembol -> değiştirme başlangıcı (yetim kayıt temizliği)
        self._stop_last_ns: dict[str, int] = {}
        self._mark: dict[str, Decimal] = {}             # son mark fiyatı (stop anında tetiklenir mi kontrolü)
        self._venue_px: dict[str, tuple[float, Decimal, Decimal]] = {}   # sembol -> (zaman, bid, ask) emir borsası
        self._venue_check = bool(config.venue_price_check)
        self._stop_fail_until: dict[str, int] = {}      # reddedilen stop sonrası sembol başına bekleme
        self._stop_fail_n: dict[str, int] = {}         # ardışık -2021 reddi: güvenlik payı büyütülür
        self._aligned: dict[str, tuple] = {}         # sembol -> (marjin türü, kaldıraç) bu oturumda doğrulandı
        self._external_seen: set[str] = set()
        self._dup_pos_seen: set[str] = set()        # aynı sembolde birden çok pozisyon kaydı (mutabakat anomalisi)
        self._started_ns = 0
        from nmemobot.news.gate import NewsGate
        self.news_gate = NewsGate(config.data_dir)        # N4-09: varsayılan GÖLGE (karar etkilenmez)
        self._group_init()                            # S17/S19 çok bacaklı gruplar (groups.py)

    # ---- yaşam döngüsü
    def _reload_limits(self) -> None:
        from nmemobot.risk.limits import LimitsError, effective
        mt = tuple(p.stat().st_mtime if p.exists() else None
                   for p in (self.risk_limits_path, self.modes_path, self.guards_path, self.policy_path))
        if mt == self._limits_mtime:
            return
        self._limits_mtime = mt
        try:
            lim, info = effective(self.risk_limits_path)
            self.modes = load_modes(self.modes_path)
            from nmemobot.risk.guards import read_file, settings_from
            gs, gerr = read_file(str(self.guards_path))
            if gerr:
                raise ValueError(f"entry_guards.json: {gerr}")
            self.guards.apply(settings_from(gs or {}))
            from nmemobot.risk.policy_ext import read as _pread
            pol, _pm, perr = _pread(self.policy_path)
            if perr:
                raise ValueError(f"risk_policy.json: {perr}")
            if pol != self.policy:
                self._ledger({"t": "risk_policy", **pol})
                self.log.info(f"[RİSK POLİTİKASI] mod {pol['mode']}: haftalık {pol['weekly_loss_limit_pct']}, aylık "
                              f"{pol['monthly_loss_limit_pct']}, VaR {pol['var_limit_pct']}, ES {pol['es_limit_pct']}, "
                              f"korelasyon {pol['corr_threshold']}/{pol['max_correlated_positions']}")
            self.policy = pol
        except (LimitsError, ValueError, OSError) as e:
            # bozuk dosya: yeni giriş durur (eski ya da varsayılan limitle devam edilmez), kapanış serbest
            self.limits_error = str(e)
            self.log.error(f"[LİMİT] risk ayarı geçersiz, yeni giriş durduruldu: {e}")
            self._ledger({"t": "limits_error", "why": str(e)})
            return
        self.limits_error = None
        if lim != self.limits:
            self._ledger({"t": "limits", "source": info.get("source"), "version": info.get("version"), **lim,
                          "modes": self.modes})
            self.log.info(f"[LİMİT] v{info.get('version')} ({info.get('source')}): risk %{lim['risk_per_trade_pct']}, "
                          f"günlük %{lim['daily_loss_limit_pct']}, toplam %{lim['total_reserved_risk_pct']}, brüt "
                          f"{lim['max_gross_notional_x_equity']}x, teminat {lim['max_margin_per_trade_usdt']} USDT, "
                          f"pozisyon {lim['max_positions']}, kaldıraç {lim['leverage']}x, düşüş kilidi %{lim['drawdown_lock_pct']}")
        self.limits, self.limits_info = lim, info

    # ---- hesap görünümü (Nautilus hesabı + cache; ikinci defter yok)
    def account_view(self):
        from nmemobot.risk.engine import AccountView, OpenPos
        from nautilus_trader.model.identifiers import Venue
        eq = None
        acct = self.portfolio.account(Venue("BINANCE"))
        if acct is not None:
            from nautilus_trader.model.currencies import USDT
            bal = acct.balance_total(USDT)
            if bal is not None:
                upnl = self.portfolio.unrealized_pnls(Venue("BINANCE")) or {}
                eq = float(bal.as_decimal()) + sum(float(m.as_decimal()) for c, m in upnl.items() if str(c) == "USDT")
        poss = []
        for p in self.cache.positions_open():
            stops = [o for o in self.cache.orders_open(instrument_id=p.instrument_id)
                     if o.is_reduce_only and o.order_type == OrderType.STOP_MARKET]
            poss.append(OpenPos(p.instrument_id.symbol.value.removesuffix("-PERP"), 1 if p.side.name == "LONG" else -1,
                                float(p.quantity), float(p.avg_px_open),
                                float(stops[0].trigger_price) if stops else None))
        # 26.12: gönderilmiş ama henüz pozisyona dönmemiş girişler de sayılır (aynı mumda 4 niyet -> 2 pozisyon sınırı
        # aşılmıştı: her biri boş defterle değerlendirildi).  Eksik fiyat sıfır sayılmaz: ref yoksa stop fiyatı.
        have = {p.symbol for p in poss}
        for spec in list(self._protect.values()):
            sym = spec["iid"].symbol.value.removesuffix("-PERP")
            if sym in have:
                continue
            ref = spec.get("ref") if spec.get("ref") is not None else spec["sl"]
            poss.append(OpenPos(sym, 1 if spec["side"] == OrderSide.BUY else -1, float(spec["qty"]), float(ref),
                                float(spec["sl"])))
            have.add(sym)
        return AccountView(eq, poss)

    def _brackets_for(self, symbol: str):
        """Önce Binance'in gerçek kademeleri (Demo leverageBracket), yoksa config'teki kaynaklı varsayım."""
        live = getattr(self, "brackets_live", None) or {}
        return live.get(symbol) or self.brackets.get(symbol) or self.brackets.get("*")

    def _ensure_margin(self, symbol: str, iid) -> str | None:
        """Eski bot auto_align: girişten önce, pozisyon yokken coinin marjin türü + kaldıracı kullanıcı ayarına
        (margin_mode, risk limitlerindeki kaldıraç) getirilir.  Oturumda bir kez; başarısızsa giriş yok."""
        if not self.config.margin_mode or self.limits is None:
            return None
        lev = int(self.limits["leverage"])
        want = (self.config.margin_mode, lev)
        if self._aligned.get(symbol) == want:
            return None
        if not self.config.auto_align:
            return "MARGIN_ALIGN_OFF: marjin türü/kaldıraç hizalama kapalı"
        if self.cache.positions_open(instrument_id=iid):
            return None                                 # açık pozisyonda değiştirilemez (zaten yeni giriş olmaz)
        key, sec = os.environ.get("BINANCE_DEMO_API_KEY"), os.environ.get("BINANCE_DEMO_API_SECRET")
        if not key or not sec:
            return "MARGIN_ALIGN_FAILED: Demo anahtarı yok"
        from nmemobot.data.binance_rest import BinanceRest
        from nmemobot.execution.margin import align_symbol
        t0 = time.monotonic()
        try:
            ok, notes = align_symbol(BinanceRest("DEMO", timeout_s=3.0), key, sec, symbol, *want)
        finally:
            self._blokaj_olc("marjin hizalama", symbol, time.monotonic() - t0)
        self._ledger({"t": "margin_align", "s": symbol, "ok": ok, "want": list(want), "notes": notes})
        if not ok:
            return "MARGIN_ALIGN_FAILED: " + "; ".join(notes)
        self._aligned[symbol] = want
        self.log.info(f"[MARJİN] {symbol}: {'; '.join(notes)}")
        return None

    def _blokaj_olc(self, ad: str, symbol: str, sure_s: float) -> None:
        """Olay döngüsünü bloke eden senkron isteklerin süresini biriktirir ve eşiği aşanı bildirir.

        29.12.2026: giriş öncesi iki kontrol (borsa fiyatı, marjin hizalama) olay döngüsünde senkron REST isteği
        yapıyor. İkisi de değerli korumalar, ama Nautilus tek thread olduğu için bot o süre boyunca durur ve bu
        hiçbir yerde görünmüyordu. Görünmeyen maliyet ölçülemez: önce ölç, sonra mimariye karar ver.
        """
        self._blokaj_toplam = getattr(self, "_blokaj_toplam", 0.0) + sure_s
        self._blokaj_n = getattr(self, "_blokaj_n", 0) + 1
        if sure_s >= BLOKAJ_UYARI_S:
            self.log.warning(f"[BLOKAJ] {ad} ({symbol}) olay döngüsünü {sure_s:.2f} sn bloke etti "
                             f"(oturum toplamı {self._blokaj_toplam:.1f} sn / {self._blokaj_n} istek)")
            self._ledger({"t": "event_loop_blocked", "what": ad, "s": symbol, "seconds": round(sure_s, 3),
                          "session_total_s": round(self._blokaj_toplam, 1), "session_calls": self._blokaj_n})

    def _venue_price_block(self, symbol: str, long_: bool, stop: Decimal) -> str | None:
        """N2-10: Demo borsasının kendi defteri mainnet fiyatından çok sapabiliyor (26.12 INITUSDT: mainnet 0,1775,
        Demo doluşu 0,1965).  Stop o fiyatın yanlış tarafına düşerse koruma emri -2021 ile reddediliyor ve pozisyon
        korumasız açılıp 30 sn sonra kapatılıyordu.  Bu yüzden giriş ÖNCESİNDE emir borsasının fiyatına bakılır;
        stop yanlış taraftaysa giriş yapılmaz.  Fiyat okunamazsa engellenmez (uydurma yok); koruma bekçisi devrede."""
        if not self._venue_check:
            return None
        now = self.clock.timestamp_ns() / 1e9
        hit = self._venue_px.get(symbol)
        if hit is None or now - hit[0] > 5.0:
            # DİKKAT: bu SENKRON bir REST isteğidir ve Nautilus olay döngüsünde koşar (tek thread). Aynı barda çok
            # sembol gelirse bot bu süre boyunca bloke olur. Koruma değerli (26.12 INITUSDT: stop yanlış tarafta
            # kaldığı için -2021 ile reddedildi ve pozisyon korumasız açıldı), bu yüzden kaldırılmadı; ama maliyeti
            # ÖLÇÜLÜR. Asenkron hale getirmek mimari değişikliktir ve sahada ölçmeden yapılmaz.
            t0 = time.monotonic()
            try:
                from nmemobot.data.binance_rest import OLAY_DONGUSU_MAX_BEKLE_S, BinanceRest
                # max_bekle: hız sınırı freni burada UYUMAMALI (olay döngüsü). Hata hâlinde aşağıdaki except
                # girişi engellemez -- fiyat okunamazsa engelleme yok kuralı; koruma bekçisi devrede kalır.
                r = BinanceRest("DEMO", timeout_s=3.0).get("/fapi/v1/ticker/bookTicker", {"symbol": symbol},
                                                          max_bekle=OLAY_DONGUSU_MAX_BEKLE_S)
                hit = (now, Decimal(str(r["bidPrice"])), Decimal(str(r["askPrice"])))
                self._venue_px[symbol] = hit
            except Exception as e:  # noqa: BLE001
                self.log.warning(f"[BORSA FİYATI] {symbol} okunamadı: {type(e).__name__}")
                return None
            finally:
                self._blokaj_olc("borsa fiyatı", symbol, time.monotonic() - t0)
        bid, ask = hit[1], hit[2]
        if (long_ and stop < bid) or (not long_ and stop > ask):
            return None
        self._ledger({"t": "venue_price_block", "s": symbol, "side": "LONG" if long_ else "SHORT",
                      "stop": str(stop), "venue_bid": str(bid), "venue_ask": str(ask)})
        return (f"VENUE_PRICE: emir borsası {bid}/{ask}, stop {stop} yanlış tarafta "
                f"(koruma emri reddedilirdi)")

    def _fetch_brackets_bg(self) -> None:
        """N3-06: gerçek bakım marjı kademeleri arka planda (olay döngüsü beklemez); hata -> config varsayımı kalır."""
        import threading

        def run():
            key, sec = os.environ.get("BINANCE_DEMO_API_KEY"), os.environ.get("BINANCE_DEMO_API_SECRET")
            if not key or not sec:
                return
            try:
                from nmemobot.data.binance_rest import BinanceRest, parse_leverage_brackets
                br = parse_leverage_brackets(BinanceRest("DEMO").get_signed("/fapi/v1/leverageBracket", key, sec))
                if br:
                    self.brackets_live = br                 # tek atama (GIL altında atomik)
                    self._bracket_msg = f"gerçek kademeler alındı: {len(br)} sembol (Demo leverageBracket)"
            except Exception as e:  # noqa: BLE001
                self._bracket_msg = f"kademeler alınamadı, config varsayımı kullanılıyor: {type(e).__name__}"
        threading.Thread(target=run, daemon=True, name="nm-brackets").start()

    def on_start(self) -> None:
        from nmemobot.risk.limits import import_legacy
        self._started_ns = self.clock.timestamp_ns()
        try:
            src = import_legacy(self.risk_limits_path, self.config.risk_import_from)
            if src:
                self.log.warning(f"[LİMİT] kayıtlı risk ayarların eski bottan aynen aktarıldı: {src}")
                self._ledger({"t": "limits_imported", "from": src})
        except Exception as e:  # noqa: BLE001
            self.log.error(f"[LİMİT] eski risk ayarı aktarılamadı: {e}")
        self._reload_limits()                    # KRİTİK: hata burada limits_error'a yazılır, giriş durur
        # 29.12.2026: aşağıdaki adımlar korumasızdı. Hiçbiri bot AÇILIŞINI engellemeyi hak etmiyor — koruma
        # sayaçları, test kuyruğu ve sahiplenme "iyi olurdu" işlerdir. Bozuk bir trades_*.jsonl ya da
        # tests_done.json yüzünden bot hiç açılmamalı (bekçi yeniden başlatır, aynı dosyayı okur: kurtulamaz).
        for ad, fn in (("koruma sayaçları", self._replay_guards),
                       ("risk güncelleme", self._risk_update),
                       ("kill switch", self._apply_kill_switch),
                       ("depo testleri", self._queue_repo_tests),
                       ("sahiplenme", self._adopt_positions)):
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                self.log.error(f"[AÇILIŞ] '{ad}' yapılamadı ({type(e).__name__}: {e}); bot açılmaya devam ediyor")
                self._ledger({"t": "startup_step_failed", "step": ad, "why": f"{type(e).__name__}: {e}"[:300]})
        if self.config.fetch_brackets:
            self._fetch_brackets_bg()
        self.msgbus.subscribe(topic="nm.strategy", handler=self._on_strategy_msg)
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

    def _risk_update(self) -> None:
        if self.limits is None:
            return
        av = self.account_view()
        for code in self.risk_state.update(av.equity, self.clock.timestamp_ns() // 1_000_000, self.limits):
            lvl = self.log.error if code in ("DRAWDOWN_LOCK", "DAILY_LOSS_LIMIT") else self.log.info
            lvl(f"[RİSK] {code} (özsermaye {av.equity})")
            self._ledger({"t": "risk_state", "code": code, "equity": av.equity, "day_start": self.risk_state.day_start,
                          "peak": self.risk_state.peak, "mode": self.risk_state.mode})
        now_ms = self.clock.timestamp_ns() // 1_000_000
        for code in self.policy_state.update(av.equity, now_ms, self.policy):
            lvl = self.log.error if code.endswith("_LOSS_LIMIT") else self.log.info
            lvl(f"[RİSK POLİTİKASI] {code} (mod {self.policy['mode']}, özsermaye {av.equity})")
            self._ledger({"t": "risk_policy_state", "code": code, "mode": self.policy["mode"], "equity": av.equity,
                          **self.policy_state.view(av.equity)})
        if self.policy["mode"] != "OFF" and now_ms - self._policy_last_ms >= 60_000:
            self._policy_last_ms = now_ms
            try:
                self._policy_metrics = self._policy_eval(None, av, now_ms)["metrics"]
            except Exception as e:  # noqa: BLE001 — ölçüm hatası kararı durdurmaz, kayda geçer
                self._policy_metrics = {"at_ms": now_ms, "error": type(e).__name__}

    # ---- RISK genişletilmiş politika (risk.policy_ext; ikinci motor değil, onay sonrası ek kural)
    def _policy_rets(self, symbols) -> dict:
        from nautilus_trader.model.data import BarType
        from nmemobot.risk.policy_ext import log_returns
        out = {}
        for sym in symbols:
            try:
                bars = self.cache.bars(BarType.from_str(f"{sym}-PERP.BINANCE-15-MINUTE-LAST-EXTERNAL")) or []
            except Exception:  # noqa: BLE001
                bars = []
            out[sym] = log_returns([(b.ts_event // 1_000_000, float(b.close)) for b in bars])
        return out

    def _policy_eval(self, cand: dict | None, av, now_ms: int) -> dict:
        from nmemobot.risk.policy_ext import check
        pos = [{"symbol": p.symbol, "side": p.side, "notional": p.qty * p.entry} for p in av.positions]
        syms = {p["symbol"] for p in pos} | ({cand["symbol"]} if cand else set())
        return check(candidate=cand, positions=pos, rets=self._policy_rets(syms), equity=av.equity, s=self.policy,
                     state=self.policy_state, now_ms=now_ms)

    def policy_lock_codes(self, now_ms: int) -> list[str]:
        """ON modunda haftalık/aylık kilit kodları (çok bacaklı gruplar da kullanır)."""
        return self.policy_state.locks(now_ms) if self.policy.get("mode") == "ON" else []

    def _on_control(self, _event) -> None:
        msg = getattr(self, "_bracket_msg", None)
        if msg:
            self._bracket_msg = None
            (self.log.info if msg.startswith("gerçek") else self.log.warning)(f"[RİSK] {msg}")
            self._ledger({"t": "brackets", "msg": msg})
        # 29.12.2026: bu adımlar art arda, korumasız çağrılıyordu. Biri istisna atarsa SONRAKİLER HİÇ ÇALIŞMIYOR —
        # yani bozuk bir reset.json yüzünden kill switch uygulanmayabilir, korumasız pozisyon kapatılmayabilir ve
        # durum dosyası yazılmayabilirdi (panel "bot yanıt vermiyor" der, sebep görünmez). Her adım kendi başına
        # yürür; biri düşerse sebebi yazılır ve kalanlar koşar. Haber modülündeki aynı kusurun eşi.
        for ad, fn in (("limit yükleme", self._reload_limits),
                       ("risk sıfırlama isteği", self._risk_reset_istegi),
                       ("risk güncelleme", self._risk_update),
                       ("kill switch", self._apply_kill_switch),
                       ("pozisyon izleme", self._watch_positions),
                       ("elle işlem", self._process_manual),
                       ("bekleyen ters dönüş", self._do_pending_reverse),
                       ("gidiş-dönüş testi", self._roundtrip_step),
                       ("grup turu", self._groups_tick),
                       ("elle kapatma istekleri", self._kapatma_istekleri)):
            try:
                fn()
            except Exception as e:  # noqa: BLE001 - bir adımın arızası diğerlerini durdurmaz
                self.log.error(f"[KONTROL] '{ad}' adımı düştü ({type(e).__name__}: {e}); diğer adımlar sürüyor")
                self._ledger({"t": "control_step_failed", "step": ad, "why": f"{type(e).__name__}: {e}"[:300]})
        try:
            self._write_status()                 # en son: önceki adımların sonucunu da yazsın
        except Exception as e:  # noqa: BLE001
            self.log.error(f"[KONTROL] durum yazılamadı ({type(e).__name__}: {e})")

    def _risk_reset_istegi(self) -> None:
        """Düşüş kilidini elle sıfırlama isteği (yalnız kullanıcı komutu yazar).

        Bozuk dosya bir zamanlar tüm kontrol döngüsünü düşürüyordu; artık dosya okunamazsa istek reddedilir,
        dosya silinir ve kilit OLDUĞU GİBİ KALIR — kilidi kaldırmak kullanıcının açık komutunu gerektirir,
        okunamayan bir dosya o komut sayılmaz.
        """
        rr = self.control_dir / "risk" / "reset.json"
        if not rr.exists():
            return
        try:
            req = oku_nesne(rr, ad="risk/reset.json")
            if not isinstance(req, dict):
                raise ValueError("istek bir nesne değil")
        except (OSError, ValueError) as e:
            self.log.error(f"[RİSK] sıfırlama isteği okunamadı ({type(e).__name__}: {e}); kilit KALDIRILMADI")
            self._ledger({"t": "risk_manual_reset_rejected", "why": f"{type(e).__name__}: {e}"[:200]})
            try:
                rr.unlink()
            except OSError:
                pass
            return
        rr.unlink()
        av = self.account_view()
        prev = self.risk_state.dd_lock
        self.risk_state.manual_reset(av.equity)
        self.log.warning(f"[RİSK] düşüş kilidi elle sıfırlandı ({req.get('by')}); zirve = {av.equity}")
        self._ledger({"t": "risk_manual_reset", "by": req.get("by"), "note": req.get("note"), "prev_lock": prev,
                      "equity": av.equity})

    def _kapatma_istekleri(self) -> None:
        for sym in pending_close_requests(self.control_dir):
            try:
                self.close_symbol(None if sym == "ALL" else sym, reason="ELLE")
            finally:
                try:
                    (self.control_dir / CLOSE_DIR / f"{sym}.req").unlink()
                except OSError:
                    pass

    # ---- N6 UI-01: yürütme anlık görüntüsü (data/status/execution.json; UI yalnız okur, emir yolu etkilenmez)
    def status_snapshot(self) -> dict:
        from nautilus_trader.model.identifiers import Venue
        av = self.account_view()
        bal = None
        acct = self.portfolio.account(Venue("BINANCE"))
        if acct is not None:
            from nautilus_trader.model.currencies import USDT
            b = acct.balance_total(USDT)
            bal = float(b.as_decimal()) if b is not None else None
        poss = []
        for p in self.cache.positions_open():
            sym = p.instrument_id.symbol.value.removesuffix("-PERP")
            oo = self.cache.orders_open(instrument_id=p.instrument_id)
            stops = [o for o in oo if o.is_reduce_only and o.order_type in (OrderType.STOP_MARKET, OrderType.TRAILING_STOP_MARKET)]
            tps = [o for o in oo if o.is_reduce_only and o.order_type == OrderType.MARKET_IF_TOUCHED]
            try:
                up = self.portfolio.unrealized_pnl(p.instrument_id)
                upnl = float(up.as_decimal()) if up is not None else None
            except Exception:  # noqa: BLE001
                upnl = None
            plan = self._entry_plan.get(sym) or {}
            ts = self.trail_state.get(sym) or {}
            poss.append({"position_id": str(p.id), "symbol": sym, "side": p.side.name, "qty": float(p.quantity),
                         "avg_px": float(p.avg_px_open), "unrealized_usdt": upnl,
                         "stop": float(stops[0].trigger_price) if stops else None,
                         "target": float(tps[0].trigger_price) if tps else (float(plan["tp"]) if plan.get("tp") else None),
                         "initial_stop": plan.get("sl"), "opened_ms": p.ts_opened // 1_000_000,
                         "strategy_id": plan.get("src") or (self._entry_meta.get(sym) or (None,))[0],
                         "own": p.strategy_id == self.id, "protected": bool(stops),
                         "planned_risk_usdt": (self._planned_risk.get(sym) or (None,))[0],
                         "liq_px": self._liq_px(sym, 1 if p.side.name == "LONG" else -1, float(p.quantity), float(p.avg_px_open)),
                         "trail": {"status": ts.get("status"), "stage": ts.get("stage")} if ts else None})
        orders = [{"id": str(o.client_order_id), "symbol": o.instrument_id.symbol.value.removesuffix("-PERP"),
                   "type": o.order_type.name, "side": o.side.name, "qty": float(o.quantity),
                   "trigger": float(o.trigger_price) if getattr(o, "trigger_price", None) is not None else None,
                   "status": o.status.name, "reduce_only": bool(o.is_reduce_only)} for o in self.cache.orders_open()]
        re = self._risk_engine()
        pend = self.control_dir / PENDING_DIR
        rs = self.risk_state
        return {"at_ms": self.clock.timestamp_ns() // 1_000_000, "started_ms": self._started_ns // 1_000_000,
                "environment": "BINANCE_DEMO", "trading_state": re.trading_state.name if re is not None else None,
                "kill_switch": kill_switch_on(self.control_dir), "equity": av.equity, "balance": bal,
                "positions": poss, "orders": orders, "limits": self.limits, "limits_info": self.limits_info,
                "limits_error": self.limits_error, "modes": self.modes, "guards_enabled": bool(self.guards.enabled),
                "risk_state": {"day_key": rs.day_key, "day_start": rs.day_start, "peak": rs.peak, "dd_lock": rs.dd_lock,
                               "daily_lock_day": rs.daily_lock_day, "mode": rs.mode},
                "risk_policy": {"mode": self.policy.get("mode"), "state": self.policy_state.view(av.equity),
                                "locks_active": self.policy_state.locks(self.clock.timestamp_ns() // 1_000_000),
                                "metrics": self._policy_metrics},
                "groups": self.groups_view(), "news_gate": self.news_gate.mode,
                "pending_intents": sorted(x.stem for x in pend.glob("*.json")) if pend.exists() else [],
                "roundtrip": (self.roundtrip or {}).get("phase"),
                "brackets": "Demo leverageBracket" if getattr(self, "brackets_live", None) else "config varsayımı"}

    def _liq_px(self, sym: str, side: int, qty: float, entry: float) -> float | None:
        """Görüntü/gölge için tahmini izole tasfiye fiyatı (Risk ile aynı formül: bot kaldıracı + bakım marjı kademesi).
        Kademe ya da kaldıraç bilinmiyorsa None (uydurma yok).  Karar yolu kullanmaz."""
        try:
            from nmemobot.risk.sizing import bracket_for, liquidation_price
            lev = float((self.limits or {}).get("leverage") or 0)
            brk = self._brackets_for(sym)
            b = bracket_for(brk, qty * entry) if brk and lev > 0 else None
            if b is None:
                return None
            return liquidation_price(side, qty, entry, qty * entry / lev, float(b["mmr"]), float(b.get("maint_amount", 0)))
        except Exception:  # noqa: BLE001 - görüntü alanı, emir yolunu etkilemez
            return None

    def _write_status(self) -> None:
        try:
            snap = self.status_snapshot()
            self.status_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.status_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(snap, ensure_ascii=False, default=str), encoding="utf-8")
            os.replace(tmp, self.status_path)
        except Exception as e:  # noqa: BLE001  (UI görüntüsü emir yolunu asla durdurmaz)
            if not getattr(self, "_status_err_logged", False):
                self._status_err_logged = True
                self.log.warning(f"[UI] yürütme anlık görüntüsü yazılamadı: {e}")

    # ---- StrategyHost -> yürütme (msgbus "nm.strategy"); strateji emir vermez, niyet yayınlar
    def _on_strategy_msg(self, msg: dict) -> None:
        try:
            kind, sym = msg.get("kind"), msg.get("symbol")
            if kind == "entry":
                self.submit_entry(intent_from_json(msg["intent"]))
            elif kind == "stop":
                self.update_stop(sym, Decimal(str(msg["stop"])), msg.get("src", "?"))
            elif kind == "exit":
                self.close_symbol(sym, f"STRATEJI:{msg.get('reason')}")
            elif kind == "group_entry":               # S17/S19 (GroupHost): tek Risk kararı, bacak başına stop
                self.submit_group(msg["group"])
            elif kind == "group_exit":
                self.close_group(msg["group_id"], f"STRATEJI:{msg.get('reason')}")
            elif kind == "group_leg_exit":
                self.close_group_leg(msg["group_id"], sym, str(msg.get("reason")))
            elif kind == "reverse":                   # önce kapat, düz olunca ters niyet (Risk yeniden karar verir)
                self._pending_reverse[sym] = (intent_from_json(msg["intent"]), self.clock.timestamp_ns())
                self.close_symbol(sym, f"STRATEJI:{msg.get('reason')}")
                self._do_pending_reverse()
        except Exception as e:  # noqa: BLE001
            self.log.error(f"[STRATEJİ MESAJI] işlenemedi {msg.get('kind')} {msg.get('symbol')}: {e}")
            self._ledger({"t": "strategy_msg_error", "msg": str(msg)[:300], "why": str(e)})

    def _do_pending_reverse(self) -> None:
        """Ters çevirme: eski pozisyon kapanıp emirleri temizlenince yeni yön Risk'e gider (30 sn içinde, yoksa düşer)."""
        now = self.clock.timestamp_ns()
        for sym, (it, t0) in list(self._pending_reverse.items()):
            iid = InstrumentId.from_str(f"{sym}-PERP.BINANCE")
            flat = not self.cache.positions_open(instrument_id=iid)
            clean = not self.cache.orders_open(instrument_id=iid) and not self.cache.orders_inflight(instrument_id=iid)
            if flat and clean:
                self._pending_reverse.pop(sym)
                self.submit_entry(it)
            elif (now - t0) / 1e9 > 30:
                self._pending_reverse.pop(sym)
                self._ledger({"t": "reverse_expired", "s": sym})
                self.log.warning(f"[TERS] {sym}: 30 sn'de düz olunmadı, ters giriş yapılmadı")

    def update_stop(self, symbol: str, new_stop: Decimal, src: str) -> bool:
        """Takip eden stop: yalnız pozisyon LEHİNE (LONG yukarı, SHORT aşağı); mevcut stop emri değiştirilir."""
        iid = InstrumentId.from_str(f"{symbol}-PERP.BINANCE")
        pos = self.cache.positions_open(instrument_id=iid, strategy_id=self.id)
        stops = [o for o in self.cache.orders_open(instrument_id=iid)
                 if o.is_reduce_only and o.order_type == OrderType.STOP_MARKET and not o.is_pending_cancel]
        inst = self.cache.instrument(iid)
        if not pos or not stops or inst is None:
            return False
        long_ = pos[0].side.name == "LONG"
        # en sıkı stop esas (iptal bekleyen eski stop yeniden seçilmez -> çoğalma yok)
        stops.sort(key=lambda o: o.trigger_price.as_decimal(), reverse=long_)
        cur = stops[0].trigger_price.as_decimal()
        new = round_price(new_stop, inst.price_increment.as_decimal(), side_up=not long_)
        if (long_ and new <= cur) or (not long_ and new >= cur):
            return False                                          # gevşetme yok
        # Binance -2021 "Order would immediately trigger": piyasanın yanlış tarafına stop konulmaz.  Fiyat başabaş
        # seviyesine geri döndüğünde takip stopu bunu saniyede bir deniyor ve her seferinde reddediliyordu.
        # Pay UYARLAMALI: tek tick'lik pay, bizim mark fiyatımız borsanınkinden bir an geride kaldığında yetmiyor
        # ve emir -2021 ile reddediliyor (28.12.2026: ZILUSDT ve 1000FLOKIUSDT'de dörder kez). Her ardışık reddde
        # pay bir tick büyür; emir kabul edilince sıfırlanır. Mark yoksa kontrol atlanır (fiyat uydurulmaz).
        mark = self._mark.get(symbol)
        if mark is not None:
            tick = inst.price_increment.as_decimal()
            pay = tick * (1 + min(self._stop_fail_n.get(symbol, 0), STOP_PAY_MAX_TICK))
            if (long_ and new > mark - pay) or (not long_ and new < mark + pay):
                return False
        if self.clock.timestamp_ns() < self._stop_fail_until.get(symbol, 0):
            return False                                          # son deneme reddedildi: bekle (istek sağanağı yok)
        if symbol in self._stop_replacing:
            return False                                          # önceki değiştirme sürüyor
        # Binance'e her değiştirme 2 istek: en az STOP_STEP_PCT iyileşme ve sembol başına STOP_MIN_INTERVAL_S aralık
        now = self.clock.timestamp_ns()
        if abs(new - cur) / cur * 100 < STOP_STEP_PCT and not src.startswith("TAKIP:BREAKEVEN"):
            return False
        if (now - self._stop_last_ns.get(symbol, 0)) / 1e9 < STOP_MIN_INTERVAL_S:
            return False
        self._stop_last_ns[symbol] = now
        # 26.12: Nautilus Binance istemcisi STOP_MARKET değiştirmeyi desteklemiyor ("only LIMIT orders") ->
        # yeni stop gönderilir, borsa kabul edince eski iptal edilir (arada iki reduce-only stop: pozisyon korumasız kalmaz).
        old = stops[0]
        nw = self.order_factory.stop_market(instrument_id=iid, order_side=old.side, quantity=pos[0].quantity,
                                            trigger_price=inst.make_price(new), trigger_type=TriggerType.MARK_PRICE,
                                            time_in_force=TimeInForce.GTC, reduce_only=True, tags=old.tags)
        self._stop_replacing[symbol] = (str(old.client_order_id), str(nw.client_order_id))
        self._stop_replacing_at[symbol] = now            # yetim kayıt temizliği (bkz. _stop_replace_temizle)
        self.submit_order(nw)
        self._trailed.add(symbol)
        self._ledger({"t": "stop_update", "s": symbol, "old": str(cur), "new": str(new), "src": src,
                      "old_order": str(old.client_order_id), "new_order": str(nw.client_order_id)})
        return True

    def _resize_protection(self, iid) -> bool:
        """N2-08: giriş parça parça dolarsa koruma ilk parçanın miktarında kalır -> pozisyonun kalanı korumasız.
        Stop pozisyonun tamamına göre yeniden kurulur (önce yeni gönderilir, borsa kabul edince eski iptal)."""
        sym = iid.symbol.value.removesuffix("-PERP")
        pos = self.cache.positions_open(instrument_id=iid)
        if not pos or sym in self._stop_replacing:
            return False
        want = pos[0].quantity
        long_ = pos[0].side.name == "LONG"
        opens = [o for o in self.cache.orders_open(instrument_id=iid) if o.is_reduce_only and not o.is_pending_cancel]
        stops = sorted([o for o in opens if o.order_type == OrderType.STOP_MARKET],
                       key=lambda o: o.trigger_price.as_decimal(), reverse=long_)
        if not stops or stops[0].quantity >= want:
            return False                                  # koruma yok (korumasız bekçisi) ya da zaten tam miktar
        old = stops[0]
        nw = self.order_factory.stop_market(instrument_id=iid, order_side=old.side, quantity=want,
                                            trigger_price=old.trigger_price, trigger_type=TriggerType.MARK_PRICE,
                                            time_in_force=TimeInForce.GTC, reduce_only=True, tags=old.tags)
        self._stop_replacing[sym] = (str(old.client_order_id), str(nw.client_order_id))
        self._stop_replacing_at[sym] = self.clock.timestamp_ns()
        self.submit_order(nw)
        self._ledger({"t": "protection_resized", "s": sym, "was": str(old.quantity), "qty": str(want),
                      "stop": str(old.trigger_price), "new_order": str(nw.client_order_id)})
        self.log.warning(f"[KORUMA] {sym} kısmi dolum: stop {old.quantity} -> {want}")
        for tp in [o for o in opens if o.order_type == OrderType.MARKET_IF_TOUCHED and o.quantity < want]:
            self.submit_order(self.order_factory.market_if_touched(
                instrument_id=iid, order_side=tp.side, quantity=want, trigger_price=tp.trigger_price,
                trigger_type=TriggerType.MARK_PRICE, time_in_force=TimeInForce.GTC, reduce_only=True, tags=tp.tags))
            self.cancel_order(tp)
        return True

    def on_position_changed(self, event) -> None:
        self._resize_protection(event.instrument_id)

    def _stop_replace_event(self, cid: str, accepted: bool) -> None:
        for sym, (old_id, new_id) in list(self._stop_replacing.items()):
            if cid != new_id:
                continue
            self._stop_replacing.pop(sym)
            if accepted:
                self._stop_fail_until.pop(sym, None)
                self._stop_fail_n.pop(sym, None)       # kabul edildi: güvenlik payı sıfırlanır
                o = self.cache.order(ClientOrderId(new_id))
                if o is not None:                          # yeni stop dışındaki tüm stoplar iptal (tek stop kalır)
                    for x in self.cache.orders_open(instrument_id=o.instrument_id):
                        if (x.client_order_id != o.client_order_id and x.is_reduce_only
                                and x.order_type == OrderType.STOP_MARKET and not x.is_pending_cancel):
                            self.cancel_order(x)
            else:
                self._stop_fail_until[sym] = self.clock.timestamp_ns() + STOP_FAIL_BACKOFF_S * 1_000_000_000
                self._stop_fail_n[sym] = self._stop_fail_n.get(sym, 0) + 1
                self._ledger({"t": "stop_update_failed", "s": sym, "order": new_id,
                              "bekleme_s": STOP_FAIL_BACKOFF_S, "ardisik_red": self._stop_fail_n.get(sym)})
            return

    def on_order_accepted(self, event) -> None:
        self._protection_active(event)
        self._stop_replace_event(str(event.client_order_id), True)

    def _protection_active(self, event) -> None:
        """Koruma gecikmesi ölçümü: bir pozisyonun İLK koruyucu emri borsada kabul edildiğinde bir kez yazılır.

        Takip stopu güncellemeleri de buraya düşer; ilk kayıt EZİLMEZ — eski bottaki yanlış ölçümün sebebi tam
        buydu (60 sn'lik yeniden doğrulama, stop kaydının zamanını ezip gecikmeyi olduğundan büyük gösteriyordu)."""
        try:
            if not getattr(event, "order_type", None) or not str(event.order_type.name).endswith(("STOP_MARKET",
                                                                                                  "LIMIT")):
                return
            o = self.cache.order(event.client_order_id)
            if o is None or not o.is_reduce_only:            # yalnız koruyucu (reduce-only) emirler
                return
            sym = str(event.instrument_id.symbol.value)
            if sym in self._protect_active:
                return                                       # ilk koruma yazıldı; güncellemeler ezmez
            self._protect_active[sym] = True
            self._ledger({"t": "protection_active", "s": sym, "order": str(event.client_order_id),
                          "order_type": str(event.order_type.name),
                          "not": "ilk koruyucu emir borsada kabul edildi (güncellemeler bu kaydı ezmez)"})
        except Exception as e:                               # noqa: BLE001 — ölçüm kaydı emir akışını düşüremez
            self.log.warning(f"[KORUMA] aktiflik kaydı yazılamadı: {type(e).__name__}: {e}")

    def on_order_canceled(self, event) -> None:
        self._protect.pop(str(event.client_order_id), None)
        self._stop_replace_event(str(event.client_order_id), False)

    def on_order_expired(self, event) -> None:
        self._protect.pop(str(event.client_order_id), None)
        self._stop_replace_event(str(event.client_order_id), False)

    # ---- N2-04 / N2-05: korumasız ve dış pozisyon bekçisi
    def _watch_positions(self) -> None:
        now = self.clock.timestamp_ns()
        acik = list(self.cache.positions_open())
        # Mutabakat anomalisi: Binance one-way modunda bir sembolde tek net pozisyon olmalı. İki kayıt çıkarsa
        # (28.12.2026: ZILUSDT'de BOTH + EXTERNAL, zıt yön, net sıfır) kapatma emirleri -2022 ile reddedilir ve
        # slotlar boşuna dolar. Bot bunu kendi görüp bir kez bildirir; sessizce sürüklenmez.
        say: dict[str, list] = {}
        for p in acik:
            say.setdefault(p.instrument_id.symbol.value.removesuffix("-PERP"), []).append(p)
        for sym, ps in say.items():
            if len(ps) > 1 and sym not in self._dup_pos_seen:
                self._dup_pos_seen.add(sym)
                self.log.error(f"[ÇİFT POZİSYON KAYDI] {sym}: {len(ps)} kayıt "
                               f"({', '.join(str(p.id) for p in ps)}) -> aynı sembolde tek net pozisyon olmalı; "
                               f"kapatma emirleri reddedilebilir, bot yeniden başlatılmalı")
                self._ledger({"t": "duplicate_position_records", "s": sym, "n": len(ps),
                              "ids": [str(p.id) for p in ps],
                              "sides": [p.side.name for p in ps], "qtys": [str(p.quantity) for p in ps],
                              "why": "mutabakat aynı sembol için birden çok kayıt üretti (one-way modda tek net "
                                     "pozisyon beklenir); bot yeniden başlatılınca kayıt borsadan taze okunur"})
        for sym in [x for x in self._dup_pos_seen if len(say.get(x) or []) <= 1]:
            self._dup_pos_seen.discard(sym)             # düzeldi: tekrar olursa yeniden bildirilsin
        self._protect_temizle(now, say)
        self._stop_replace_temizle(now)
        for pos in acik:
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
                self._unprotected_tries.pop(sym, None)              # koruma geldi: deneme sayacı sıfırlanır
                continue
            t0 = self._unprotected_since.setdefault(sym, now)
            if (now - max(t0, self._started_ns)) / 1e9 < PROTECT_GRACE_S:
                continue
            tries = self._unprotected_tries.get(sym, 0)
            if tries >= UNPROTECTED_MAX_TRIES:
                if tries == UNPROTECTED_MAX_TRIES:                  # bir kez yaz, sonra sus (günlük şişmesin)
                    self._unprotected_tries[sym] = tries + 1
                    self.log.error(f"[KORUMASIZ] {sym}: {tries} kapatma denemesi de başarısız -> VAZGEÇİLDİ; "
                                   f"pozisyon kaydı borsayla uyuşmuyor olabilir (bot yeniden başlatılmalı)")
                    self._ledger({"t": "unprotected_close_gaveup", "s": sym, "qty": str(pos.quantity),
                                  "tries": tries,
                                  "why": "kapatma emri üst üste reddedildi; pozisyon kaydı borsayla uyuşmuyor "
                                         "olabilir (ör. aynı sembolde BOTH + EXTERNAL çift kayıt, net sıfır)"})
                continue
            self._unprotected_tries[sym] = tries + 1
            self.log.error(f"[KORUMASIZ] {sym}: {PROTECT_GRACE_S} sn'den uzun stop yok -> kapatılıyor "
                           f"({tries + 1}/{UNPROTECTED_MAX_TRIES})")
            self._ledger({"t": "unprotected_close", "s": sym, "qty": str(pos.quantity), "try": tries + 1})
            self.close_position(pos, reduce_only=True, tags=["close:KORUMASIZ"])
            self._unprotected_since.pop(sym, None)

    # ---- N2-09: Add Trade (elle işlem) ve Manuel Teyit
    def _giris_meta_temizle(self, event) -> None:
        """Giriş emri reddedildiyse o sembolün planlanan risk / kaynak kaydını düşür.

        29.12.2026: `_planned_risk` ve `_entry_meta` yalnız pozisyon KAPANINCA temizleniyordu. Emir reddedilince
        pozisyon hiç açılmadığı için kayıt kalıyordu; `_adopt_positions` `setdefault` kullandığından sonradan
        benimsenen bir dış pozisyona reddedilmiş girişin kaynağı atfedilebiliyordu (status_snapshot bunu okur).
        Pozisyon açıksa DOKUNULMAZ: o kayıt gerçek pozisyona aittir.
        """
        try:
            iid = event.instrument_id
            sym = iid.symbol.value.removesuffix("-PERP")
        except Exception:                                # noqa: BLE001 - olay biçimi beklenmedikse bırakılır
            return
        if self.cache.positions_open(instrument_id=iid):
            return
        self._planned_risk.pop(sym, None)
        self._entry_meta.pop(sym, None)

    def _stop_replace_temizle(self, now_ns: int) -> None:
        """Yetim stop-değiştirme kaydı: yeni stop gönderildi ama kabul/ret olayı hiç dönmedi.

        29.12.2026: `_stop_replacing` yalnız olayla temizleniyordu. Olay gelmezse (ağ koptu, yanıt kayboldu)
        kayıt kalıcı olur ve `update_stop` o sembolde BİR DAHA çalışmaz — pozisyon korunur (eski stop yerinde)
        ama takip stopu kalıcı olarak durur ve kâr kilitlenmez. Sessiz bir arıza: hiçbir hata görünmez.

        Emir cache'ten doğrulanır: yeni stop hâlâ açık/yolda ise kayıt korunur.
        """
        if not self._stop_replacing:
            return
        from nautilus_trader.model.identifiers import ClientOrderId
        for sym, (old_id, new_id) in list(self._stop_replacing.items()):
            yas_s = (now_ns - self._stop_replacing_at.get(sym, now_ns)) / 1e9
            try:
                o = self.cache.order(ClientOrderId(new_id))
            except Exception:                            # noqa: BLE001
                continue
            if o is not None and not o.is_closed:
                continue                                 # yeni stop açık/yolda: değiştirme sürüyor
            if o is None and yas_s < STOP_REPLACE_YETIM_S:
                continue                                 # emir henüz cache'e düşmemiş olabilir
            self._stop_replacing.pop(sym, None)
            self._stop_replacing_at.pop(sym, None)
            neden = (f"yeni stop kapandı ({o.status.name})" if o is not None
                     else f"yeni stop cache'te görünmedi, {int(yas_s)} sn geçti")
            self.log.warning(f"[YETİM STOP DEĞİŞTİRME] {sym}: {neden}; kayıt temizlendi "
                             f"(aksi halde takip stopu bu sembolde kalıcı dururdu)")
            self._ledger({"t": "orphan_stop_replace_cleared", "s": sym, "old": old_id, "new": new_id,
                          "why": neden, "age_s": round(yas_s, 1)})

    def _protect_temizle(self, now_ns: int, acik_say: dict) -> None:
        """Yetim koruma kaydı: giriş emri gönderildi ama hiçbir olay dönmedi (ağ koptu, yanıt kayboldu).

        29.12.2026: `_protect` beş yoldan temizleniyordu (dolum, iptal, süre dolması, ret, reddetme) ama hiçbir
        olay gelmezse kayıt SONSUZA KADAR kalıyordu. account_view bu kayıtları açık pozisyon gibi saydığı için
        (26.12 düzeltmesi, doğru) o sembol kalıcı olarak slot tutar ve yeni giriş DUPLICATE_OR_EXISTING_POSITION
        ya da POSITION_LIMIT ile reddedilir — sessizce, sebebi görünmeden.

        Zaman aşımına körü körüne güvenilmez: önce emir borsadan (cache'ten) doğrulanır. Emir hâlâ açık ya da
        yolda ise kayıt KORUNUR, çünkü dolarsa koruma emri ondan üretilecek. Yalnız emir kapanmış ve pozisyon
        yoksa, ya da emir hiç görünmüyor ve kayıt eskimişse temizlenir.
        """
        if not self._protect:
            return
        from nautilus_trader.model.identifiers import ClientOrderId
        for cid, spec in list(self._protect.items()):
            sym = spec["iid"].symbol.value.removesuffix("-PERP")
            if acik_say.get(sym):
                continue                                 # pozisyon açıldı: dolum yolu zaten kaydı kaldıracak
            try:
                o = self.cache.order(ClientOrderId(cid))
            except Exception:                            # noqa: BLE001 - kimlik biçimi beklenmedikse kayıt bırakılır
                continue
            yas_s = (now_ns - spec.get("at_ns", now_ns)) / 1e9
            if o is not None:
                if not o.is_closed or o.filled_qty > 0:
                    continue                             # açık/yolda ya da kısmi dolu: koruma hâlâ gerekli
                neden = f"emir kapandı ({o.status.name}), pozisyon yok"
            elif yas_s < PROTECT_YETIM_S:
                continue                                 # emir henüz cache'e düşmemiş olabilir: bekle
            else:
                neden = f"emir cache'te hiç görünmedi, {int(yas_s)} sn geçti"
            self._protect.pop(cid, None)
            self.log.warning(f"[YETİM KORUMA KAYDI] {sym} ({cid}): {neden}; kayıt temizlendi "
                             f"(aksi halde bu sembol kalıcı olarak slot tutardı)")
            self._ledger({"t": "orphan_protect_cleared", "s": sym, "entry": cid, "why": neden,
                          "age_s": round(yas_s, 1)})

    def _process_manual(self) -> None:
        for sub in (INTENT_DIR, APPROVE_DIR):
            d = self.control_dir / sub
            for f in sorted(d.glob("*.json")) if d.exists() else []:
                try:
                    if sub == INTENT_DIR:                       # elle işlem: kullanıcı kendisi istedi -> onay gerekmez
                        it = intent_from_json(oku_nesne(f, ad="niyet dosyası"))
                        self._ledger({"t": "manual_intent", **intent_to_json(it)})
                        self.submit_entry(it, confirmed=True)
                    else:                                        # onay: pending/<ad>.json -> gönder
                        p = self.control_dir / PENDING_DIR / f.name
                        if p.exists():
                            it = intent_from_json(oku_nesne(p, ad="niyet dosyası"))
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
            it = EntryIntent(rt["s"], "LONG", mid, mid - dist, mid + dist, "ROUND_TRIP", "N2-03 bağlantı testi",
                             max_qty=qty_need)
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
        done = oku_nesne(done_f, varsayilan={}, ad="tests_done.json")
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
            done = oku_nesne(done_f, varsayilan={}, ad="tests_done.json")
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
            iid = InstrumentId.from_str(f"{it.symbol}-PERP.BINANCE")
            inst = self.cache.instrument(iid)
            if inst is None:
                raise IntentRejected(f"UNRATED: instrument yok ({iid})")
            validate_intent(it)
            if self.limits_error or self.limits is None:
                raise IntentRejected(f"risk ayarı geçersiz: {self.limits_error}")
            if self.cache.orders_open(instrument_id=iid) or self.cache.orders_inflight(instrument_id=iid):
                raise IntentRejected("bu coinde bekleyen emir var (çift giriş önlendi)")
            from nmemobot.risk.engine import Filters, evaluate
            av = self.account_view()
            mq = inst.min_quantity.as_decimal() if inst.min_quantity else inst.size_increment.as_decimal()
            flt = Filters(float(inst.size_increment.as_decimal()), float(mq),
                          float(inst.min_notional.as_decimal()) if inst.min_notional else None,
                          float(inst.max_quantity.as_decimal()) if inst.max_quantity else float("inf"))
            now_ms = self.clock.timestamp_ns() // 1_000_000
            gb = self.guards.blocked(it.symbol, now_ms, it.source) if self.guards.enabled else None
            ng = self._news_check(it.symbol, it.side, now_ms, it.source)
            dec = evaluate(symbol=it.symbol, side=it.side, entry=float(it.ref_price), stop=float(it.stop_price),
                           acct=av, lim=self.limits, state=self.risk_state, filters=flt,
                           brackets=self._brackets_for(it.symbol), now_ms=now_ms,
                           existing_symbols={p.symbol for p in av.positions}, guard_block=gb,
                           news_ok=ng.get("effective") is None)
            self._ledger({"t": "risk_decision", "s": it.symbol, "side": it.side, "src": it.source,
                          "decision": dec.decision, "reasons": dec.reasons, "qty": dec.quantity,
                          "binding": dec.detail.get("binding"), "equity": dec.detail.get("equity"),
                          "planned_risk_usdt": dec.detail.get("planned_risk_usdt"),
                          "news_gate": {k: ng.get(k) for k in ("gate", "policy_mode", "block", "effective")}})
            if not dec.approved:
                raise IntentRejected(f"Risk {dec.decision}: {', '.join(dec.reasons)}")
            qty = Decimal(str(dec.quantity))
            if it.max_qty is not None and it.max_qty < qty:
                step = inst.size_increment.as_decimal()
                qty = (it.max_qty / step).to_integral_value(rounding=ROUND_DOWN) * step
                if qty < mq:
                    raise IntentRejected(f"max_qty {it.max_qty} en küçük miktarın altında")
            if self.policy.get("mode") != "OFF" and it.source not in ("ROUND_TRIP",):
                pr = self._policy_eval({"symbol": it.symbol, "side": 1 if it.side == "LONG" else -1,
                                        "notional": float(qty) * float(it.ref_price)}, av, now_ms)
                if pr["would_block"]:
                    self._ledger({"t": "risk_policy_check", "s": it.symbol, "side": it.side, "src": it.source,
                                  "mode": pr["mode"], "would_block": pr["would_block"], "unrated": pr["unrated"],
                                  "after": (pr["metrics"].get("after") or {}).get("es_pct")})
                if pr["block"]:
                    raise IntentRejected(f"Risk politikası: {', '.join(pr['block'])}")
            long_hint, sl_hint = it.side == "LONG", Decimal(str(it.stop_price))
            why = self._ensure_margin(it.symbol, iid) or self._venue_price_block(it.symbol, long_hint, sl_hint)
            if why:
                raise IntentRejected(why)
            long_ = it.side == "LONG"
            tick = inst.price_increment.as_decimal()
            sl = round_price(it.stop_price, tick, side_up=not long_)      # LONG stop aşağı, SHORT stop yukarı
            tp = round_price(it.take_profit, tick, side_up=long_) if it.take_profit is not None else None
            kw = dict(instrument_id=iid, order_side=OrderSide.BUY if long_ else OrderSide.SELL,
                      quantity=inst.make_qty(qty), entry_order_type=OrderType.MARKET,
                      sl_order_type=OrderType.STOP_MARKET, sl_trigger_price=inst.make_price(sl),
                      sl_trigger_type=TriggerType.MARK_PRICE, time_in_force=TimeInForce.GTC,
                      entry_tags=[f"src:{it.source}"], ref_price=it.ref_price)
            self._planned_risk[it.symbol] = (float(dec.detail.get("planned_risk_usdt") or 0), it.source)
            self._entry_meta[it.symbol] = (it.source, it.timeframe)
            # Karar Açıklaması için bağlam: pozisyon açılınca dondurulur (burada dosya OKUNMAZ, gecikme etkilenmesin).
            self._karar_baglam[it.symbol] = {
                "side": it.side, "source": it.source, "at_ms": now_ms, "bar_open_ms": getattr(it, "bar_open_ms", None),
                "plan": {"ref_price": float(it.ref_price), "stop": float(it.stop_price),
                         "target": float(it.take_profit) if it.take_profit is not None else None,
                         "qty": float(qty), "max_qty": float(it.max_qty) if it.max_qty is not None else None,
                         "timeframe": it.timeframe},
                "risk": {"decision": dec.decision, "reasons": list(dec.reasons), "qty": dec.quantity,
                         "binding": dec.detail.get("binding"), "equity": dec.detail.get("equity"),
                         "planned_risk_usdt": dec.detail.get("planned_risk_usdt")},
                "news": {k: ng.get(k) for k in ("gate", "policy_mode", "block", "effective")},
                "guard": gb}
            if tp is not None:
                kw.update(tp_trigger_price=inst.make_price(tp))
            entry, spec = entry_and_protection(self.order_factory, kw)
            if self.cache.quote_tick(iid) is None:
                self.subscribe_quote_ticks(iid)             # N2-10: doluş anındaki mainnet fiyatı için
            self.submit_protected(entry, spec)
            bracket_ids = [str(entry.client_order_id)]
            self._entry_plan[it.symbol] = {"sl": float(sl), "tp": float(tp) if tp is not None else None,
                                           "ref": float(it.ref_price), "src": it.source, "reason": it.reason,
                                           "qty": float(qty), "at_ms": now_ms}
            self._ledger({"t": "entry_submitted", "s": it.symbol, "side": it.side, "qty": str(qty), "sl": str(sl),
                          "tp": str(tp), "ref": str(it.ref_price),
                          "src": it.source, "reason": it.reason,
                          "orders": bracket_ids})
            return True
        except IntentRejected as e:
            self.rejected.append((it, str(e)))
            self.log.warning(f"[NİYET REDDİ] {it.symbol} {it.side} ({it.source}): {e}")
            self._ledger({"t": "intent_rejected", "s": it.symbol, "side": it.side, "src": it.source, "why": str(e)})
            return False

    # ---- N4-09 haber kapısı (yalnız yeni giriş; hata kararı durdurmaz, kayda geçer)
    def _news_check(self, symbol: str, side: str, now_ms: int, source: str | None) -> dict:
        if source in ("ROUND_TRIP",):
            return {"gate": "SKIP"}
        try:
            return self.news_gate.check(symbol, side, now_ms, source)
        except Exception as e:  # noqa: BLE001
            self.log.error(f"[HABER KAPISI] değerlendirilemedi {symbol}: {e}")
            self._ledger({"t": "news_gate_error", "s": symbol, "why": str(e)})
            return {"gate": "ERROR", "effective": "NEWS_WAIT" if self.news_gate.mode == "ON" else None}

    def news_block_for(self, legs, sid) -> dict:
        now_ms = self.clock.timestamp_ns() // 1_000_000
        out = {}
        for lg in legs:
            ng = self._news_check(lg["symbol"], lg["side"], now_ms, sid)
            if ng.get("effective"):
                out[lg["symbol"]] = ng["effective"]
        return out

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

    # ---- koruma (bağsız): giriş dolunca stop + hedef ayrı reduce-only emirler
    def submit_protected(self, entry, spec: dict) -> None:
        spec["at_ns"] = self.clock.timestamp_ns()        # yetim kayıt temizliği için (bkz. _protect_temizle)
        self._protect[str(entry.client_order_id)] = spec
        self.submit_order(entry)

    def submit_protection(self, entry_id, qty) -> list:
        spec = self._protect.pop(str(entry_id), None)
        if spec is None:
            return []
        orders = protection_orders(self.order_factory, spec, qty, entry_id)
        for o in orders:
            self.submit_order(o)
        self._ledger({"t": "protection_submitted", "s": spec["iid"].symbol.value, "entry": str(entry_id),
                      "qty": str(qty), "orders": [f"{o.order_type.name}:{o.client_order_id}" for o in orders]})
        return orders

    def _protection_on_fill(self, event) -> None:
        if str(event.client_order_id) not in self._protect:
            return
        o = self.cache.order(event.client_order_id)
        if o is not None and o.is_closed:              # tam doldu (kısmi doluşta pozisyon olayı da tetikler)
            pos = self.cache.position(event.position_id) if event.position_id else None
            self.submit_protection(event.client_order_id, pos.quantity if pos is not None else o.filled_qty)

    # ---- olaylar -> işlem defteri
    def on_order_filled(self, event) -> None:
        self._protection_on_fill(event)
        rec = {"t": "fill", "order": str(event.client_order_id), "s": event.instrument_id.symbol.value,
               "side": event.order_side.name, "qty": str(event.last_qty), "px": str(event.last_px),
               "commission": str(event.commission), "liq": event.liquidity_side.name}
        rec.update(fill_vs_reference(event.order_side.name, event.last_px.as_decimal(),
                                     self.cache.quote_tick(event.instrument_id)))
        self._ledger(rec)

    def on_order_rejected(self, event) -> None:
        self.log.error(f"[EMİR REDDİ] {event.client_order_id}: {event.reason}")
        self._ledger({"t": "order_rejected", "order": str(event.client_order_id), "why": str(event.reason)})
        self._giris_meta_temizle(event)
        self._protect.pop(str(event.client_order_id), None)
        self._stop_replace_event(str(event.client_order_id), False)
        self._group_leg_failed(str(event.client_order_id), str(event.reason))

    def on_order_denied(self, event) -> None:
        self.log.warning(f"[RİSK REDDİ] {event.client_order_id}: {event.reason}")
        self._ledger({"t": "order_denied", "order": str(event.client_order_id), "why": str(event.reason)})
        self._giris_meta_temizle(event)
        self._protect.pop(str(event.client_order_id), None)
        self._stop_replace_event(str(event.client_order_id), False)
        self._group_leg_failed(str(event.client_order_id), str(event.reason))

    # ---- N3-04 ortak takip eden stop (eski risk_agent/trailing.py, aynı kural)
    def on_position_opened(self, event) -> None:
        self.submit_protection(event.opening_order_id, event.quantity)   # pozisyon olayı doluş olayından önce gelir
        if self._group_leg_opened(event):            # grup bacağı: takip stopu grup düzeyinde (bacak başına yok)
            return
        sym = event.instrument_id.symbol.value.removesuffix("-PERP")
        iid = event.instrument_id
        stops = [o for o in self.cache.orders(instrument_id=iid) if o.is_reduce_only and o.order_type == OrderType.STOP_MARKET
                 and f"parent:{event.opening_order_id}" in (o.tags or [])] or \
                [o for o in self.cache.orders_open(instrument_id=iid) if o.is_reduce_only and o.order_type == OrderType.STOP_MARKET]
        init_stop = float(stops[0].trigger_price) if stops else None
        self._karar_yaz(sym, event, init_stop)
        try:
            self._start_trail(sym, iid, self._trail_pos(event), init_stop)
        except Exception as e:  # noqa: BLE001 - takip stopu kurulamazsa pozisyon KORUNUR (stop emri Binance'te),
            # yalnız kâr kilitleme çalışmaz. Olay işleyicisini düşürmek koruma akışını da bozardı.
            self.log.error(f"[TAKİP] {sym} takip stopu kurulamadı ({type(e).__name__}: {e}); "
                           f"koruma emri yerinde, kâr kilitleme bu pozisyonda çalışmayacak")
            self._ledger({"t": "trail_start_failed", "s": sym, "why": f"{type(e).__name__}: {e}"[:200]})

    def _karar_yaz(self, sym: str, event, init_stop) -> None:
        """İşlem Karar Açıklaması: karar anını BİR KEZ dondurur. Gösterim içindir; yazılamazsa akış etkilenmez."""
        ctx = self._karar_baglam.pop(sym, None)
        if ctx is None:
            return                                   # sahiplenilen/elle açılan pozisyon: dondurulacak karar yok
        try:
            from nmemobot.reports.decision_snapshot import build, write
            kayit = build(self.config.data_dir, symbol=sym, side=ctx["side"], source=ctx["source"],
                          at_ms=ctx["at_ms"], plan=ctx["plan"], risk=ctx["risk"], news=ctx["news"],
                          guard=ctx["guard"], bar_open_ms=ctx.get("bar_open_ms"),
                          execution={"order_id": str(event.opening_order_id), "qty": str(event.quantity),
                                     "initial_stop": init_stop})
            write(self.config.data_dir, kayit)
        except Exception as e:                       # noqa: BLE001 — karar kaydı emri ya da takip stopunu düşüremez
            self.log.warning(f"[KARAR] {sym} karar kaydı yazılamadı: {type(e).__name__}: {e}")

    def _adopt_positions(self) -> None:
        """Yeniden başlatma: uzlaştırmada sahiplenilen (defterimize göre bizim) açık pozisyonlar için kaynak strateji
        ve ortak takip stopu yeniden kurulur.  Koruma emri Binance'te zaten var; yenisi gönderilmez."""
        from nmemobot.execution.owned import owned_positions
        own = owned_positions(self.config.data_dir)
        for p in self.cache.positions_open(strategy_id=self.id):
            sym = p.instrument_id.symbol.value.removesuffix("-PERP")
            meta = own.get(sym)
            if meta is None or sym in self.trail_state:
                continue
            self._entry_meta.setdefault(sym, (meta.get("src"), "15m"))
            stops = [o for o in self.cache.orders_open(instrument_id=p.instrument_id)
                     if o.is_reduce_only and o.order_type == OrderType.STOP_MARKET]
            stops.sort(key=lambda o: o.trigger_price.as_decimal(), reverse=p.side.name == "LONG")
            for extra in stops[1:]:                    # kopya stoplar: en sıkı kalır, diğerleri iptal
                self.cancel_order(extra)
            self._ledger({"t": "position_adopted", "s": sym, "src": meta.get("src"), "side": p.side.name,
                          "qty": str(p.quantity), "stop": str(stops[0].trigger_price) if stops else None,
                          "dup_stops_cancelled": len(stops[1:])})
            self.log.warning(f"[SAHİPLENME] {sym} {p.side.name} {p.quantity} ({meta.get('src')}) yeniden yönetimde")
            self._start_trail(sym, p.instrument_id, self._trail_pos(p), float(stops[0].trigger_price) if stops else None)
            self._resize_protection(p.instrument_id)       # kısmi dolum sonrası yeniden başlatma

    def _start_trail(self, sym: str, iid, pos: dict, init_stop) -> None:
        src, tf = self._entry_meta.get(sym, (None, "15m"))
        st = self.trail.start(pos, init_stop, self.clock.timestamp_ns() // 1_000_000, False, src, tf)
        self.trail_state[sym] = st
        self._ledger({"t": "trail_start", "s": sym, "src": src, "tf": tf, "status": st["status"],
                      "initial_stop": init_stop, "params": {k: st["params"].get(k) for k in
                                                            ("enabled", "activation_r", "atr_mult", "atr_period", "atr_timeframe")}})
        if st["status"] in ("DISABLED", "ERROR_NO_INITIAL_STOP"):
            return
        from nautilus_trader.adapters.binance.futures.types import BinanceFuturesMarkPriceUpdate
        from nautilus_trader.model.data import BarType, DataType
        from nautilus_trader.model.identifiers import ClientId
        bt = BarType.from_str(f"{sym}-PERP.BINANCE-15-MINUTE-LAST-EXTERNAL")
        self.subscribe_bars(bt)
        from nmemobot.strategies.tf import TF_MS
        need = int(st["params"]["atr_period"]) * (TF_MS.get(st["params"]["atr_timeframe"], 900_000) // 900_000) + 40
        now = self.clock.utc_now()
        from datetime import timedelta
        self.request_bars(bt, start=now - timedelta(minutes=15 * need), end=now, limit=min(1500, need))
        self.subscribe_data(DataType(BinanceFuturesMarkPriceUpdate, metadata={"instrument_id": iid}),
                            client_id=ClientId("BINANCE"))

    def _trail_pos(self, p_or_event) -> dict:
        iid = p_or_event.instrument_id
        pos = self.cache.position(p_or_event.position_id) if hasattr(p_or_event, "position_id") else p_or_event
        stops = [o for o in self.cache.orders_open(instrument_id=iid)
                 if o.is_reduce_only and o.order_type == OrderType.STOP_MARKET]
        return {"side": 1 if pos.side.name == "LONG" else -1, "avg_entry": float(pos.avg_px_open),
                "qty": float(pos.quantity), "entry_qty": float(pos.quantity),
                "stop": float(stops[0].trigger_price) if stops else None, "opened_ms": pos.ts_opened // 1_000_000,
                "trigger_source": "MARK_PRICE"}

    def _trail_costs(self, pos) -> dict:
        """Başabaş maliyeti: giriş komisyonu (USDT, Nautilus doluşu), çıkış ücreti ve kayma (Risk maliyet modeli),
        funding: açılıştan beri funding saati (00/08/16 UTC) geçmediyse 0 (bilinen), geçtiyse BİLİNMİYOR -> başabaş
        uygulanmaz (eski kural: bilinmeyen sıfır sayılmaz)."""
        from nmemobot.risk.trailing import cost_inputs
        fee = None
        fee_status = "UNKNOWN"
        comm = pos.commissions()
        if comm and all(str(m.currency) == "USDT" for m in comm):
            fee, fee_status = sum(float(m.as_decimal()) for m in comm), "OK"
        elif comm:
            fee_status = "NON_USDT"
        opened = pos.ts_opened // 1_000_000
        now = self.clock.timestamp_ns() // 1_000_000
        eight_h = 8 * 3_600_000
        crossed = (now // eight_h) > (opened // eight_h)
        funding, f_status = (0.0, "OK") if not crossed else (None, "UNKNOWN_AFTER_FUNDING_TIME")
        return cost_inputs(fee, fee_status, funding, f_status, 0.0005, 0.0005, fee_rate_source="Risk maliyet modeli (5 bps)")

    def on_data(self, data) -> None:
        from nautilus_trader.adapters.binance.futures.types import BinanceFuturesMarkPriceUpdate
        if not isinstance(data, BinanceFuturesMarkPriceUpdate):
            return
        sym = data.instrument_id.symbol.value.removesuffix("-PERP")
        self._mark[sym] = Decimal(str(data.mark))
        st = self.trail_state.get(sym)
        if st is None:
            return
        poss = self.cache.positions_open(instrument_id=data.instrument_id, strategy_id=self.id)
        if not poss:
            return
        pos = self._trail_pos(poss[0])
        if pos["stop"] is None:
            return
        inst = self.cache.instrument(data.instrument_id)
        st2, upd = self.trail.on_mark(st, pos, sym, float(data.mark), data.ts_event // 1_000_000,
                                      self._trail_costs(poss[0]), float(inst.price_increment) if inst else None)
        self.trail_state[sym] = st2
        if upd is not None and upd.get("new_stop") is not None:
            if self.update_stop(sym, Decimal(str(upd["new_stop"])), f"TAKIP:{upd.get('kind')}"):
                self._trailed.add(sym)

    def on_bar(self, bar) -> None:
        sym = bar.bar_type.instrument_id.symbol.value.removesuffix("-PERP")
        if sym in self.trail_state:
            self.trail.feed(sym, {"open_time_ms": (bar.ts_event // 1_000_000 - 1) // 900_000 * 900_000,
                                  "high": float(bar.high), "low": float(bar.low), "close": float(bar.close)})

    def on_historical_data(self, data) -> None:
        from nautilus_trader.model.data import Bar
        if isinstance(data, Bar):
            self.on_bar(data)

    def close_reason(self, event) -> str:
        """Kapanış nedeni (giriş korumaları için, eski botun adlandırmasıyla)."""
        o = self.cache.order(event.closing_order_id) if event.closing_order_id else None
        tags = " ".join(o.tags or []) if o is not None else ""
        if "KORUMASIZ" in tags:
            return "PROTECTION_FAILED"
        if "ELLE" in tags or "MANUEL" in tags:
            return "MANUAL_CLOSE"
        if o is not None and o.order_type == OrderType.STOP_MARKET:
            sym = event.instrument_id.symbol.value.removesuffix("-PERP")
            return "TRAILING_STOP" if sym in self._trailed else "INITIAL_STOP"
        if o is not None and o.order_type == OrderType.TRAILING_STOP_MARKET:
            return "TRAILING_STOP"
        if o is not None and o.order_type == OrderType.MARKET_IF_TOUCHED:
            return "TARGET"
        return "OTHER:" + tags

    def on_position_closed(self, event) -> None:
        sym = event.instrument_id.symbol.value.removesuffix("-PERP")
        self._protect_active.pop(sym, None)            # sonraki giriş için koruma gecikmesi yeniden ölçülür
        self._unprotected_tries.pop(sym, None)         # kapandı: korumasız kapatma denemeleri sıfırlanır
        left = [o for o in self.cache.orders_open(instrument_id=event.instrument_id) if o.is_reduce_only] + \
               [o for o in self.cache.orders_inflight(instrument_id=event.instrument_id) if o.is_reduce_only]
        for o in left:                                 # OUO yerine: kalan koruma emri iptal (yetim kalmaz)
            self.cancel_order(o)
        if left:
            self._ledger({"t": "protection_cancelled", "s": sym, "orders": [str(o.client_order_id) for o in left]})
        why = self.close_reason(event)
        self._trailed.discard(sym)
        self._stop_replacing.pop(sym, None)
        self._stop_fail_until.pop(sym, None)
        self.trail_state.pop(sym, None)
        self._entry_meta.pop(sym, None)
        net = float(event.realized_pnl.as_decimal()) if event.realized_pnl is not None else None
        risk, src = self._planned_risk.pop(sym, (None, None))
        plan = self._entry_plan.pop(sym, None) or {}
        fees = None
        try:
            pos = self.cache.position(event.position_id)
            comm = pos.commissions() if pos is not None else []
            if comm and all(str(m.currency) == "USDT" for m in comm):
                fees = sum(float(m.as_decimal()) for m in comm)
        except Exception:  # noqa: BLE001
            fees = None
        t_ms = self.clock.timestamp_ns() // 1_000_000
        self.guards.on_close(sym, t_ms, why, net, strategy=src, key=str(event.position_id), risk_usdt=risk)
        self._ledger({"t": "position_closed", "s": event.instrument_id.symbol.value, "sym": sym, "why": why,
                      "net": net, "risk_usdt": risk, "src": src, "at_ms": t_ms, "pos": str(event.position_id),
                      "opened_ms": event.ts_opened // 1_000_000, "side": event.entry.name,
                      "notional_usdt": float(event.peak_qty) * float(event.avg_px_open),
                      "avg_px_open": float(event.avg_px_open), "avg_px_close": float(event.avg_px_close),
                      "realized_pnl": str(event.realized_pnl), "duration_ns": event.duration_ns,
                      "qty": float(event.peak_qty), "fees_usdt": fees, "initial_stop": plan.get("sl"),
                      "target": plan.get("tp"), "entry_reason": plan.get("reason"), "group_id": plan.get("group_id")})
        self._group_leg_closed(sym, why)

    def _replay_guards(self) -> None:
        """Yeniden başlatmada giriş koruması sayaçları işlem defterinden yeniden kurulur (son 3 gün)."""
        recs = []
        for f in sorted(self.ledger_dir.glob("trades_*.jsonl"))[-2:] if self.ledger_dir.exists() else []:
            for ln in f.read_text(encoding="utf-8").splitlines():
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if r.get("t") == "position_closed" and r.get("at_ms"):
                    recs.append(r)
        cutoff = self.clock.timestamp_ns() // 1_000_000 - 3 * 86_400_000
        for r in recs:
            if r["at_ms"] >= cutoff:
                self.guards.on_close(r["sym"], r["at_ms"], r["why"], r.get("net"), strategy=r.get("src"),
                                     key=r.get("pos"), risk_usdt=r.get("risk_usdt"))

    def _ledger(self, rec: dict) -> None:
        rec = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), **rec}
        try:
            self.ledger_dir.mkdir(parents=True, exist_ok=True)
            with open(self.ledger_dir / f"trades_{datetime.now(timezone.utc):%Y%m}.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError as e:
            self.log.error(f"işlem defteri yazılamadı: {e}")
