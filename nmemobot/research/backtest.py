"""N5-01: canlıyla AYNI kodla backtest (ikinci backtest motoru yok).

Nautilus BacktestEngine + katalogdaki doğrulanmış Binance 15m mumları (BinanceBar) + canlıdaki bileşenler:
StrategyHost (stratejiler + Koordinatör) -> msgbus -> ExecutionCore (Risk, limitler, ortak takip stopu, korumalı
emirler).  Ayarlar: kullanıcının kayıtlı dosyaları KOPYALANIR (risk_limits, strategy_settings, trailing_stop,
coordinator_policy); giriş korumaları backtestte KAPALI (N5-02).  Instrument tanımları Binance exchangeInfo'dan
(tickSize, stepSize, minQty, minNotional) — mainnet herkese açık REST ya da verilen JSON.

Maliyet: taker ücreti instrument üzerinde (varsayılan 5 bps, Risk maliyet modeliyle aynı); kayma Nautilus dolum
modelinde bar fiyatından (prob_slippage ile 1 tick).  Sonuç uydurulmaz: veri yoksa sembol atlanır ve raporda yazılır.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

SETTINGS_FILES = ("risk_limits.json", "strategy_settings.json", "trailing_stop.json", "coordinator_policy.json")


@dataclass
class BacktestSpec:
    catalog_dir: str
    start: str                                   # "2025-01-01"
    end: str                                     # "2025-03-01"
    settings_dir: str                            # kullanıcının data/settings klasörü
    strategies: list[str] | None = None          # None = ayarlardaki aktif + taşınmış hepsi
    symbols: list[str] | None = None             # None = stratejilerin sembolleri
    balance_usdt: float = 5000.0
    taker_fee: str = "0.0005"
    maker_fee: str = "0.0002"
    exchange_info: dict | None = None            # verilmezse mainnet REST
    out_dir: str | None = None
    funding: dict | None = None                   # {SEMBOL: [(fundingTime_ms, oran)]}; yoksa puanlar UNRATED
    notes: list[str] = field(default_factory=list)
    universe_data_dir: str | None = None          # N5-06: canlı evren arşivi (data/universe_archive)
    universe_archive_dir: str | None = None       # N5-06: yeniden kurulan arşiv (<archive>/universe_hist)
    universe_strict: bool = False                 # arşiv dönemi kapsamıyorsa S17/S19 bugünkü listeye DÜŞMEZ
    # VAL-01 varyantları (Kanıt Masası). BASE = normal koşu; diğerleri aynı stratejiyi bozulmuş koşulda dener:
    #   LATE    - giriş `variant_bars` bar geç verilir (kâr tam zamanlamaya bağlıysa buharlaşır)
    #   SHIFT_S - pencerenin BAŞINDAN `variant_days` gün kırpılır (sonuç dönem seçimine bağlı mı?)
    #   SHIFT_E - pencerenin SONUNDAN `variant_days` gün kırpılır
    # Bir varyantta sonuç çöküyorsa strateji o koşula aşırı uyumludur; karne bunu ayrıca bildirir.
    variant: str = "BASE"
    variant_bars: int = 1
    variant_days: int = 7
    # VAL-03 parametre komşuluğu: {strateji_kodu: {parametre: deger}}. Kullanıcının ayar dosyası DEĞİŞMEZ —
    # koşu geçici bir kopya üzerinde yapılır. Bilinmeyen parametre adı sessizce yok sayılmaz, raporda görünür.
    param_overrides: dict | None = None
    # VAL-02 ABL: isteğe bağlı filtreleri aç/kapat. {strateji: {filtre: {"enabled": False}}}
    filter_overrides: dict | None = None
    # VAL-06 takip stopu ızgarası: trailing_stop.json "general" bloğuna yazılacak alanlar
    # ({"enabled": False} ya da {"activation_r": 0.75, "atr_mult": 1.5}). Kullanıcının dosyası DEĞİŞMEZ.
    trailing_overrides: dict | None = None


VARYANTLAR = ("BASE", "LATE", "SHIFT_S", "SHIFT_E")
TRADE_KAYIT_MAX = 20_000        # rapora yazılacak en fazla ham işlem (Kanıt Masası eşiği 100; bu fazlasıyla yeter)


def _decimals(step: str) -> int:
    d = Decimal(step).normalize()
    return max(0, -d.as_tuple().exponent)


def instrument_from_exchange_info(sym: dict, taker: str, maker: str):
    """exchangeInfo sembol satırı -> CryptoPerpetual (canlı instrument provider ile aynı alanlar)."""
    from nautilus_trader.model.currencies import USDT
    from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue
    from nautilus_trader.model.instruments import CryptoPerpetual
    from nautilus_trader.model.objects import Currency, Money, Price, Quantity
    f = {x["filterType"]: x for x in sym.get("filters", [])}
    tick, step = f["PRICE_FILTER"]["tickSize"], f["LOT_SIZE"]["stepSize"]
    mkt = f.get("MARKET_LOT_SIZE") or f["LOT_SIZE"]
    pp, sp = _decimals(tick), _decimals(step)
    base = sym["baseAsset"]
    try:
        base_cur = Currency.from_str(base)
    except Exception:  # noqa: BLE001
        from nautilus_trader.model.enums import CurrencyType
        base_cur = Currency(base[:16], 8, 0, base, CurrencyType.CRYPTO)
    mn = f.get("MIN_NOTIONAL", {}).get("notional")
    return CryptoPerpetual(
        instrument_id=InstrumentId(Symbol(f"{sym['symbol']}-PERP"), Venue("BINANCE")), raw_symbol=Symbol(sym["symbol"]),
        base_currency=base_cur, quote_currency=USDT, settlement_currency=USDT, is_inverse=False,
        price_precision=pp, price_increment=Price(Decimal(tick), pp), size_precision=sp,
        size_increment=Quantity(Decimal(step), sp), max_quantity=Quantity(Decimal(mkt["maxQty"]), sp),
        min_quantity=Quantity(Decimal(mkt["minQty"]), sp), max_notional=None,
        min_notional=Money(Decimal(mn), USDT) if mn else None,
        max_price=Price(Decimal(f["PRICE_FILTER"]["maxPrice"]), pp), min_price=Price(Decimal(f["PRICE_FILTER"]["minPrice"]), pp),
        margin_init=Decimal("0.05"), margin_maint=Decimal("0.025"), maker_fee=Decimal(maker), taker_fee=Decimal(taker),
        ts_event=0, ts_init=0)


def fetch_funding(symbols, start: str, end: str, rest=None) -> dict:
    """Mainnet funding geçmişi (sayfalı, 1000/istek): {SEMBOL: [(fundingTime_ms, oran)]}.  Hata -> o sembol yok."""
    if rest is None:
        from nmemobot.data.binance_rest import BinanceRest
        rest = BinanceRest("MAINNET")
    a = int(datetime.fromisoformat(start).replace(tzinfo=timezone.utc).timestamp() * 1000) - 86_400_000
    b = int(datetime.fromisoformat(end).replace(tzinfo=timezone.utc).timestamp() * 1000) + 86_400_000
    out = {}
    for s in symbols:
        rows, cur = [], a
        try:
            while cur < b:
                page = rest.funding_history(s, limit=1000, start_ms=cur, end_ms=b) or []
                if not page:
                    break
                rows += [(int(r["fundingTime"]), float(r["fundingRate"])) for r in page]
                nxt = int(page[-1]["fundingTime"]) + 1
                if nxt <= cur or len(page) < 1000:
                    break
                cur = nxt
        except Exception:  # noqa: BLE001
            continue
        out[s] = sorted(set(rows))
    return out


def wanted(settings_dir: Path, strategies, symbols) -> tuple[list[str], list[str]]:
    from nmemobot.strategies.host import GROUP_SIDS, PORTED
    d = json.loads((settings_dir / "strategy_settings.json").read_text(encoding="utf-8"))
    sids, syms = [], set()
    for sid, cfg in (d.get("strategies") or {}).items():
        if (sid not in PORTED and sid not in GROUP_SIDS) or not cfg.get("active"):
            continue
        if strategies and sid not in strategies:
            continue
        sids.append(sid)
        syms.update(cfg.get("symbols") or [])
    if symbols:
        syms &= set(symbols)
    return sids, sorted(syms)


def symbols_of(settings_dir: Path, sid: str) -> list[str]:
    """Bir stratejinin ayarlı sembolleri (aktif olmasa da; optimizasyon/bulut için)."""
    d = json.loads((Path(settings_dir) / "strategy_settings.json").read_text(encoding="utf-8"))
    return sorted(((d.get("strategies") or {}).get(sid) or {}).get("symbols") or [])


def run(spec: BacktestSpec) -> dict:
    from nautilus_trader.adapters.binance.common.types import BinanceBar
    from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig
    from nautilus_trader.backtest.models import FillModel
    from nautilus_trader.config import LoggingConfig, RiskEngineConfig
    from nautilus_trader.model.currencies import USDT
    from nautilus_trader.model.enums import AccountType, OmsType
    from nautilus_trader.model.identifiers import TraderId, Venue
    from nautilus_trader.model.objects import Money
    from nautilus_trader.persistence.catalog import ParquetDataCatalog

    from nmemobot.data.catalog import bar_type_str
    from nmemobot.execution.core import ExecutionCore, ExecutionCoreConfig
    from nmemobot.strategies.host import StrategyHost, StrategyHostConfig

    # Varyant ve pencere kontrolü EN BAŞTA: ucuz kontrol, ayar/katalog okumadan önce (yanlış varyantla
    # dakikalarca koşup sonunda hata vermek yerine hemen söyle).
    if spec.variant not in VARYANTLAR:
        return {"error": f"bilinmeyen varyant: {spec.variant}; geçerli olanlar: {VARYANTLAR}"}
    _bas, _bit = datetime.fromisoformat(spec.start), datetime.fromisoformat(spec.end)
    if spec.variant == "SHIFT_S":
        _bas += timedelta(days=spec.variant_days)
    elif spec.variant == "SHIFT_E":
        _bit -= timedelta(days=spec.variant_days)
    if _bas >= _bit:
        return {"error": f"{spec.variant}: pencere kalmadı ({spec.variant_days} gün kırpıldı, toplam "
                         f"{(datetime.fromisoformat(spec.end) - datetime.fromisoformat(spec.start)).days} gün)"}
    if spec.variant == "LATE" and not 1 <= spec.variant_bars <= 20:
        return {"error": f"LATE: variant_bars 1-20 arası olmalı (verilen: {spec.variant_bars})"}

    sdir = Path(spec.settings_dir)
    sids, syms = wanted(sdir, spec.strategies, spec.symbols)
    work = Path(tempfile.mkdtemp(prefix="nm_bt_"))
    (work / "settings").mkdir(parents=True)
    for f in SETTINGS_FILES:
        if (sdir / f).exists():
            shutil.copyfile(sdir / f, work / "settings" / f)
    # yalnız seçilen stratejiler aktif (diğerleri pasif) — kullanıcının dosyası değişmez, kopya değişir
    ss = json.loads((work / "settings" / "strategy_settings.json").read_text(encoding="utf-8"))
    for sid, cfg in (ss.get("strategies") or {}).items():
        cfg["active"] = sid in sids
        if spec.symbols and cfg.get("symbols"):
            cfg["symbols"] = [s for s in cfg["symbols"] if s in syms]
    uygulanan_param, bilinmeyen_param = {}, {}
    for sid, kv in (spec.param_overrides or {}).items():
        cfg = (ss.get("strategies") or {}).get(sid)
        if cfg is None:
            bilinmeyen_param[sid] = "ayarlarda böyle bir strateji yok"
            continue
        prm = dict(cfg.get("params") or {})
        for k, v in (kv or {}).items():
            prm[k] = v
            uygulanan_param.setdefault(sid, {})[k] = v
        cfg["params"] = prm
    for sid, fv in (spec.filter_overrides or {}).items():
        cfg = (ss.get("strategies") or {}).get(sid)
        if cfg is None:
            bilinmeyen_param[sid] = "ayarlarda böyle bir strateji yok"
            continue
        flt = dict(cfg.get("opt_filters") or {})
        for fid, v in (fv or {}).items():
            flt[fid] = {**(flt.get(fid) or {}), **(v or {})}
            uygulanan_param.setdefault(sid, {})[f"opt_filters.{fid}"] = v
        cfg["opt_filters"] = flt
    if spec.trailing_overrides:
        tp = work / "settings" / "trailing_stop.json"
        try:
            ts = oku_nesne(tp, varsayilan={}, ad="trailing_stop.json")
        except ValueError:
            ts = {}
        if not isinstance(ts, dict):
            ts = {}
        ts["general"] = {**(ts.get("general") or {}), **spec.trailing_overrides}
        # Strateji bazlı override varsa genel ayarı gölgeler: ızgara ölçümü anlamsızlaşır, bu yüzden temizlenir
        # ve raporda belirtilir (sessizce bırakılırsa koşular birbirinin aynısı çıkar).
        golgeleyen = sorted(ts.get("strategies") or {})
        ts["strategies"] = {}
        uygulanan_param.setdefault("_trailing", {}).update(spec.trailing_overrides)
        if golgeleyen:
            bilinmeyen_param["_trailing_strateji_override"] = (
                f"ızgara için temizlendi (genel ayarı gölgeliyordu): {golgeleyen}")
        tp.write_text(json.dumps(ts, ensure_ascii=False), encoding="utf-8")
    (work / "settings" / "strategy_settings.json").write_text(json.dumps(ss, ensure_ascii=False), encoding="utf-8")

    xi = spec.exchange_info
    if xi is None:
        from nmemobot.data.binance_rest import BinanceRest
        xi = BinanceRest("MAINNET").exchange_info()
    rows = {s["symbol"]: s for s in xi.get("symbols", [])}
    cat = ParquetDataCatalog(spec.catalog_dir)
    t0 = int(_bas.replace(tzinfo=timezone.utc).timestamp() * 1e9)
    t1 = int(_bit.replace(tzinfo=timezone.utc).timestamp() * 1e9)

    eng = BacktestEngine(BacktestEngineConfig(trader_id=TraderId("NMBT-001"), logging=LoggingConfig(log_level="ERROR"),
                                              risk_engine=RiskEngineConfig(bypass=False)))
    eng.add_venue(Venue("BINANCE"), OmsType.NETTING, AccountType.MARGIN,
                  starting_balances=[Money(spec.balance_usdt, USDT)], base_currency=None,
                  fill_model=FillModel(prob_slippage=1.0, random_seed=42))
    used, skipped = [], {}
    for s in syms:
        if s not in rows:
            skipped[s] = "exchangeInfo'da yok"
            continue
        bars = cat.query(BinanceBar, identifiers=[bar_type_str(s, "15m")], start=t0, end=t1)
        if not bars:
            skipped[s] = "katalogda 15m mum yok"
            continue
        eng.add_instrument(instrument_from_exchange_info(rows[s], spec.taker_fee, spec.maker_fee))
        eng.add_data(bars)
        used.append(s)
    if not used:
        return {"error": "veri yok", "skipped": skipped, "strategies": sids}
    ex = ExecutionCore(ExecutionCoreConfig(data_dir=str(work), repo_tests_path="__yok__.yaml", control_poll_s=60,
                                           brackets_json=json.dumps({"_source": "backtest: muhafazakâr varsayım",
                                                                     "*": [{"notional_cap": 1e12, "mmr": 0.05,
                                                                            "maint_amount": 0}]})))
    # Düşüş kilidi backtest'te UYGULANMAZ, yalnız sayılır (28.12.2026 kullanıcı kararı): canlıda kilidi yalnız
    # kullanıcı açar, backtest'te açacak kimse olmadığı için ilk kilit pencerenin geri kalanını ölçülemez hale
    # getiriyordu. Diğer tüm risk kuralları (işlem başı risk, günlük zarar, kademe, bütçe) aynen çalışır.
    ex.risk_state.dd_lock_enabled = False
    eng.add_strategy(ex)
    eng.add_actor(StrategyHost(StrategyHostConfig(
        data_dir=str(work), market_context=False, reload_s=3600,
        signal_delay_bars=spec.variant_bars if spec.variant == "LATE" else 0)))
    from nmemobot.data.universe_hist import Membership
    mem = Membership(spec.universe_data_dir, spec.universe_archive_dir)
    ucov = mem.coverage(t0 // 1_000_000, t1 // 1_000_000, used)
    use_mem = ucov["status"] in ("OK", "PARTIAL") or (spec.universe_strict and (spec.universe_data_dir or spec.universe_archive_dir))
    from nmemobot.strategies.host import GROUP_SIDS
    if set(sids) & set(GROUP_SIDS):                  # S17/S19: canlıyla aynı GroupHost + grup yürütmesi (15m -> tam saat)
        from nmemobot.execution.core import save_modes
        from nmemobot.strategies.group_host import GroupHost, GroupHostConfig
        save_modes(work / "settings" / "execution_modes.json", {"multileg_enabled": True}, "backtest")
        eng.add_actor(GroupHost(GroupHostConfig(data_dir=str(work), aggregate_15m=True, grace_s=0, warmup=False,
                                                reload_s=3600,
                                                members_data_dir=spec.universe_data_dir if use_mem else None,
                                                members_archive_dir=spec.universe_archive_dir if use_mem else None)))
    ex._kernel_risk_engine = eng.kernel.risk_engine
    eng.run()
    rep = report(eng, work, spec, sids, used, skipped)
    from nmemobot.coordinator import scoring as SC
    from nmemobot.coordinator.scorebook import build
    closed = [json.loads(x) for f in sorted((work / "ledger").glob("*.jsonl"))
              for x in f.read_text(encoding="utf-8").splitlines() if '"position_closed"' in x]
    for t in closed:
        if t.get("src") in (ss.get("strategies") or {}):
            t["config_version"] = SC.config_version(ss["strategies"][t["src"]])
    rep["scores"] = {k: {kk: v.get(kk) for kk in ("status", "score", "confidence", "reasons")}
                     for k, v in build(closed, ss, funding=spec.funding).items() if k != "_meta"}
    rep["closed_trades"] = closed
    rep["universe"] = {**ucov, "mode": "HISTORICAL_ARCHIVE" if use_mem else "TODAY_LIST_SURVIVORSHIP",
                       "note": ucov["note"] + ("" if use_mem else "; arşiv yok: stratejilerin bugünkü sembolleri "
                                                                    "kullanıldı (hayatta kalma yanlılığı VAR)")}
    if spec.out_dir:
        od = Path(spec.out_dir)
        od.mkdir(parents=True, exist_ok=True)
        name = f"backtest_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
        (od / f"{name}.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        for f in (work / "ledger").glob("*.jsonl"):
            shutil.copyfile(f, od / f"{name}_{f.name}")
        rep["files"] = str(od / f"{name}.json")
    eng.dispose()
    shutil.rmtree(work, ignore_errors=True)          # geçici çalışma kopyası (defter out_dir'e kopyalandı)
    return rep


MIN_COVERAGE_PCT = 80.0          # bu oranın altında veri kapsamıyla çıkan sonuç karşılaştırma için kullanılmaz


def coverage(used, skipped) -> dict:
    """Veri kapsamı: istenen sembollerin kaçı gerçekten koştu.  Eksik veri sıfır sayılmaz; sonuç
    kapsamıyla birlikte okunur (katalog yarımken koşulan backtest yanıltıcıdır)."""
    want = len(used) + len(skipped)
    pct = round(len(used) / want * 100, 1) if want else 0.0
    ok = pct >= MIN_COVERAGE_PCT
    return {"symbols_requested": want, "symbols_used": len(used), "symbols_skipped": len(skipped),
            "coverage_pct": pct, "sufficient": ok,
            "verdict": "KAPSAM YETERLİ" if ok else "KAPSAM YETERSİZ",
            "note": None if ok else (f"istenen sembollerin yalnız %{pct}'i katalogda vardı; bu sonuç strateji "
                                     f"karşılaştırması ya da açma kararı için kullanılmaz — katalog tamamlanınca "
                                     f"yeniden koşulmalı")}


def gate_rows(by: dict, days: int, mdd: float, work: Path, funding_included: bool) -> dict:
    """Her stratejiye §9.3 olgunluk kapılarını uygula (optimize/gates.maturity; ikinci kapı seti yazılmaz).

    DSR/PBO yalnız optimizasyon koşusundan gelir; burada UNRATED kalır — eksik veri 'geçti' sayılmaz.
    Bu pencere optimizasyonla seçilmedi ama parametreler eski bottan geldiği için tam OOS sayılmaz; not düşülür.
    """
    from nmemobot.research.optimize.gates import maturity
    try:
        lim = json.loads((work / "settings" / "risk_limits.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        lim = {}
    for sid, b in by.items():
        m = maturity({"trades": b["trades"], "days": days, "profit_factor_cost": b["profit_factor"],
                      "funding_included": funding_included, "max_drawdown_pct": mdd,
                      "worst_day_loss_pct": None}, dsr=None, pbo=None, limits=lim)
        b["maturity"] = {"status": m.get("status"), "rows": {r["name"]: r["status"] for r in m.get("checks") or []},
                         "note": "parametreler eski bottan geldi: tam OOS sayılmaz; DSR/PBO optimizasyon koşusunda ölçülür"}
    return by


def report(eng, work: Path, spec: BacktestSpec, sids, used, skipped, param_bilgi=None) -> dict:
    ledger = [json.loads(x) for f in sorted((work / "ledger").glob("*.jsonl")) for x in f.read_text(encoding="utf-8").splitlines()]
    closed = [r for r in ledger if r["t"] == "position_closed"]
    by = {}
    for r in closed:
        b = by.setdefault(r.get("src") or "?", {"trades": 0, "wins": 0, "gross_win": 0.0, "gross_loss": 0.0, "net": 0.0})
        n = float(r.get("net") or 0)
        b["trades"] += 1
        b["wins"] += n > 0
        b["net"] += n
        if n > 0:
            b["gross_win"] += n
        else:
            b["gross_loss"] += -n
    for b in by.values():
        b["win_rate"] = round(b["wins"] / b["trades"], 4) if b["trades"] else None
        b["profit_factor"] = round(b["gross_win"] / b["gross_loss"], 4) if b["gross_loss"] > 0 else None
        b["net"] = round(b["net"], 4)
    eq, peak, mdd = spec.balance_usdt, spec.balance_usdt, 0.0
    for r in closed:
        eq += float(r.get("net") or 0)
        peak = max(peak, eq)
        mdd = max(mdd, (peak - eq) / peak * 100 if peak else 0)
    days = max(1, (datetime.fromisoformat(spec.end) - datetime.fromisoformat(spec.start)).days)   # kapı örneklemi
    # İşlem penceresi ve risk kilidi: kilit bir kez açılınca kendiliğinden sıfırlanmaz; kilit sonrası yeni giriş
    # olmazsa sonuç "87 günlük test" değil, kilide kadar olan dönemin testidir — raporda açıkça görünmeli.
    # Ledger'daki "at" koşu saatidir (simüle zaman değil), bu yüzden kilit anı girişlerin kendi zamanından ölçülür:
    # girişler pencerenin sonundan çok önce kesildiyse sonuç "87 günlük test" değil, o güne kadarki dönemin testidir.
    ex_ms = sorted(int(r["exit_ms"]) for r in closed if r.get("exit_ms"))
    en_ms = sorted(int(r["entry_ms"]) for r in closed if r.get("entry_ms"))
    end_ms = int(datetime.fromisoformat(spec.end).replace(tzinfo=timezone.utc).timestamp() * 1000)
    lock_rej = sum(1 for r in ledger if r.get("t") == "risk_decision"
                   and "DRAWDOWN_LOCK" in (r.get("reasons") or []))
    idle_days = round((end_ms - en_ms[-1]) / 86_400_000, 1) if en_ms else None
    window = {"first_entry_ms": en_ms[0] if en_ms else None, "last_entry_ms": en_ms[-1] if en_ms else None,
              "last_exit_ms": ex_ms[-1] if ex_ms else None, "window_days": days,
              "active_days": round((en_ms[-1] - en_ms[0]) / 86_400_000, 1) if len(en_ms) > 1 else 0,
              "idle_days_at_end": idle_days, "drawdown_lock_rejections": lock_rej}
    if idle_days is not None and idle_days > max(3.0, days * 0.1):
        window["note"] = (f"son girişten sonra {idle_days} gün yeni giriş yok"
                          + (f" ({lock_rej} giriş düşüş kilidine takıldı; kilit kendiliğinden sıfırlanmaz)"
                             if lock_rej else "")
                          + f": sonuç {days} günün tamamını değil, {window['active_days']} günlük etkin dönemi ölçüyor")
    shadow = [r for r in ledger if r.get("t") == "risk_state" and r.get("code") == "DRAWDOWN_LOCK_SHADOW"]
    dds = [round((float(r["peak"]) - float(r["equity"])) / float(r["peak"]) * 100, 4)
           for r in shadow if r.get("peak") and r.get("equity")]
    sh = {"count": len(shadow), "worst_dd_pct": max(dds) if dds else 0.0,
          "note": ("düşüş kilidi backtest'te uygulanmaz (yalnız sayılır); canlıda eşik aşılsaydı yeni giriş durur ve "
                   "yalnız elle açılırdı")}
    rej = {}
    for r in ledger:
        if r["t"] == "risk_decision" and r["decision"] not in ("APPROVE", "APPROVE_REDUCED"):
            for c in r.get("reasons") or []:
                rej[c] = rej.get(c, 0) + 1
    try:                                                     # huni sayaçları: "strateji neden hiç işlem açmadı" (28.12)
        huni_c = json.loads((work / "strategy" / "funnel_counters.json").read_text(encoding="utf-8"))
        huni_c = {k: v for k, v in huni_c.items() if not k.startswith("_")}
    except (OSError, ValueError):
        huni_c = {}
    acct = eng.portfolio.account(__import__("nautilus_trader.model.identifiers", fromlist=["Venue"]).Venue("BINANCE"))
    from nautilus_trader.model.currencies import USDT
    end_bal = float(acct.balance_total(USDT).as_decimal()) if acct else None
    return {"spec": {k: v for k, v in spec.__dict__.items() if k != "exchange_info"}, "strategies": sids,
            "symbols_used": used, "symbols_skipped": skipped, "coverage": coverage(used, skipped),
            "trades": len(closed), "by_strategy": gate_rows(by, days, mdd, work, bool(spec.funding)),
            # HAM işlemler: Kanıt Masası (research/proof.py) bunlar olmadan hiçbir şey ölçemez — 29.12.2026'ya
            # kadar yazılmıyordu ve beş testin beşi de UNRATED dönüyordu. Yalnız ölçüm için gereken alanlar;
            # çok uzun koşularda rapor şişmesin diye TRADE_KAYIT_MAX ile sınırlı (aşılırsa raporda belirtilir).
            "closed_trades": [{"src": r.get("src"), "sym": r.get("sym"), "net": r.get("net"),
                               "fees_usdt": r.get("fees_usdt"), "realized_pnl": r.get("realized_pnl"),
                               "opened_ms": r.get("opened_ms"), "at_ms": r.get("at_ms"),
                               "side": r.get("side"), "why": r.get("why")}
                              for r in closed[:TRADE_KAYIT_MAX]],
            "closed_trades_kirpildi": max(0, len(closed) - TRADE_KAYIT_MAX),
            "net_usdt": round(sum(float(r.get("net") or 0) for r in closed), 4), "end_balance_usdt": end_bal,
            "max_drawdown_pct_closed": round(mdd, 4), "risk_rejections": rej, "trade_window": window, "drawdown_lock_shadow": sh,
            "signal_funnel": huni_c or {"durum": "SAYAC_YOK", "not": "koşu sırasında aşama sayacı yazılmadı"},
            "funding_slices": __import__("nmemobot.reports.funding_slices", fromlist=["analiz"]).analiz(
                closed, spec.funding),
            "note": "Sonuçlar geçmiş veriyle simülasyondur; gelecekteki kârın göstergesi değildir. Kayma 1 tick varsayım, "
                    "funding dahil değil (N5 kalan)."}
