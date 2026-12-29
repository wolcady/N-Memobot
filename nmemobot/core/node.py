"""Settings -> Nautilus TradingNodeConfig / TradingNode (N0-03).

Kilitler (ayar dosyasından bağımsız, kodda):
  * Emir istemcisi yalnız BinanceEnvironment.DEMO ile kurulur.
  * orders.enabled=false iken hiçbir Strategy kaydedilmez ve RiskEngine build sonrası HALTED'a alınır.
  * API anahtarı config nesnesine konmaz (günlüğe/repr'a sızmasın): DPAPI deposundan okunup yalnız bu sürecin
    ortam değişkenine (BINANCE_DEMO_API_KEY/SECRET) yazılır; Nautilus exec fabrikası oradan okur.
  * MAINNET veri istemcisi anahtarsızdır (herkese açık akış); mainnet anahtarı hiçbir yerde kullanılmaz.
"""
from __future__ import annotations

import asyncio
import json
import os

from nautilus_trader.adapters.binance import (
    BINANCE,
    BinanceAccountType,
    BinanceDataClientConfig,
    BinanceExecClientConfig,
    BinanceLiveDataClientFactory,
    BinanceLiveExecClientFactory,
)
from nautilus_trader.adapters.binance.common.enums import BinanceEnvironment
from nautilus_trader.adapters.binance.common.symbol import BinanceSymbol
from nautilus_trader.adapters.binance.config import BinanceInstrumentProviderConfig
from nautilus_trader.config import (
    CacheConfig,
    ImportableActorConfig,
    ImportableStrategyConfig,
    LiveDataEngineConfig,
    LiveExecEngineConfig,
    LiveRiskEngineConfig,
    LoggingConfig,
    TradingNodeConfig,
)
from nautilus_trader.live.node import TradingNode
from nautilus_trader.model.enums import TradingState
from nautilus_trader.model.identifiers import TraderId

from nmemobot.core.settings import LOCKED_EXEC_ENV, Settings
from nmemobot.execution.owned import owned_positions

DEMO_KEY_ENV = "BINANCE_DEMO_API_KEY"
DEMO_SECRET_ENV = "BINANCE_DEMO_API_SECRET"
MAINNET_KEY_ENVS = ("BINANCE_API_KEY", "BINANCE_API_SECRET", "BINANCE_ED25519_API_KEY", "BINANCE_ED25519_API_SECRET")

_DATA_ENV = {"MAINNET": BinanceEnvironment.LIVE, "DEMO": BinanceEnvironment.DEMO}


class NodeBuildError(RuntimeError):
    pass


def exec_environment(settings: Settings) -> BinanceEnvironment:
    if settings.binance.exec_environment != LOCKED_EXEC_ENV:  # settings zaten reddeder; ikinci kilit
        raise NodeBuildError("emir ortamı DEMO değil: mainnet kilitli")
    return BinanceEnvironment.DEMO


def _user_leverage(settings: Settings) -> int:
    """Kullanıcının risk profilindeki kaldıraç (yoksa eski bottan aktarılacak dosya, o da yoksa varsayılan 3)."""
    from pathlib import Path
    from nmemobot.risk.limits import DEFAULTS, LimitsError, effective
    for p in (settings.paths.data_dir / "settings" / "risk_limits.json",
              Path(settings.execution.risk_import_from) if settings.execution.risk_import_from else None):
        if p is not None and p.exists():
            try:
                return int(effective(p)[0]["leverage"])
            except LimitsError:
                break
    return int(DEFAULTS["leverage"])


def shard_trader_id(base: str, shard: int) -> str:
    """Parça 0 ana süreçtir (emir istemcisi, ek veriler): taban kimlik.  Diğerleri AD-00(1+i)."""
    if shard == 0:
        return base
    name, num = base.rsplit("-", 1)
    return f"{name}-{int(num) + shard:03d}"


def build_node_config(settings: Settings, shard: int = 0) -> TradingNodeConfig:
    # Bot süreci (her parça ayrı süreç): yasak/ağırlık dosyalarının yeri süreç genelinde kurulur, çünkü
    # execution/core.py emir yolunda BinanceRest'i data_dir VERMEDEN kuruyor (margin kurulumu, borsa fiyatı,
    # kademeler) ve o örnekler yasak kaydını göremiyordu — yasak sürerken istek atıp yasağı uzatıyorlardı.
    try:
        from nmemobot.data.binance_rest import BinanceRest
        BinanceRest.varsayilan_data_dir(str(settings.paths.data_dir))
    except Exception:                                    # noqa: BLE001
        pass
    b = settings.binance
    k = settings.market_data.shards
    if not 0 <= shard < k:
        raise NodeBuildError(f"parça {shard} geçersiz (market_data.shards={k})")
    sfx = f"_s{shard}" if k > 1 else ""
    # Tüm USD-M instrument'ları yüklenir: evren dinamik (ilk 100 değişir) ve hesaptaki dış pozisyonlar da
    # görünür olmalı (24.12.2026: INITUSDT pozisyonu instrument yüklü olmadığı için Portfolio'da görünmedi; N2-05).
    provider = BinanceInstrumentProviderConfig(load_all=True)

    data_client = BinanceDataClientConfig(
        api_key=None,             # MAINNET: anahtarsız; DEMO: herkese açık akış için de anahtar gerekmez
        api_secret=None,
        account_type=BinanceAccountType.USDT_FUTURES,
        environment=_DATA_ENV[b.data_environment],
        instrument_provider=provider,
        update_instruments_interval_mins=b.update_instruments_interval_mins,
    )
    exec_client = BinanceExecClientConfig(
        api_key=None,             # ortam değişkeninden (bkz. modül notu)
        api_secret=None,
        account_type=BinanceAccountType.USDT_FUTURES,
        environment=exec_environment(settings),
        instrument_provider=provider,
        use_reduce_only=True,
        # N2-01: kaldıraç/marjin türü yalnız emir yolu açıkken ve yalnız çekirdek semboller için bağlantıda yazılır;
        # evrendeki diğer coinler için ilk girişten önce (N2-01 kalan, register'da)
        futures_leverages=({BinanceSymbol(s): _user_leverage(settings) for s in b.symbols}
                           if settings.orders_enabled else None),
        # 26.12: marjin türü bağlantıda YAZILMAZ: o coinde açık pozisyon varsa Binance reddeder ve Nautilus bunu
        # yakalamadan bağlantıyı düşürür (TaskGroup) -> emir istemcisi hiç bağlanmadı, bot açılmadı (geri alındı).
        futures_margin_types=None,
    )

    md = settings.market_data
    batch_ok = False
    if md.ws_batch_subscriptions:
        from nmemobot.data import ws_batch
        batch_ok = ws_batch.apply()["applied"]
    actors = [ImportableActorConfig(
        actor_path="nmemobot.data.market_data:MarketData",
        config_path="nmemobot.data.market_data:MarketDataConfig",
        config={
            "core_symbols": list(b.symbols),
            "universe_enabled": md.universe_enabled,
            "universe_size": md.universe_size,
            "universe_hysteresis": md.universe_hysteresis,
            "universe_refresh_s": md.universe_refresh_s,
            "timeframes_min": list(md.timeframes_min),
            "warmup_bars": list(md.warmup_bars),
            "warmup_requests_per_s": max(1, md.warmup_requests_per_s // k),   # REST ağırlığı parçalar arasında bölünür
            "subscribe_msgs_per_s": md.subscribe_msgs_per_s,
            "ws_batch": batch_ok,
            "quote_ticks": md.quote_ticks,
            "trade_ticks": md.trade_ticks,
            "mark_prices": md.mark_prices,
            "stale_mark_s": md.stale_mark_s,
            "stale_quote_s": md.stale_quote_s,
            "status_interval_s": md.status_interval_s,
            "order_book": md.order_book,
            "book_depth": md.book_depth,
            "book_speed_ms": md.book_speed_ms,
            "book_bands_bps": list(md.book_bands_bps),
            "data_dir": str(settings.paths.data_dir),
            "status_path": str(settings.paths.status_dir / f"feed{sfx}.json"),   # bekçinin sağlık dosyası
            "shard_index": shard,
            "shard_count": k,
            "metrics_dir": str(settings.paths.data_dir / "metrics"),
            "data_environment": b.data_environment,
            "exec_environment": b.exec_environment,
        },
    )]
    ex = settings.market_extras
    if shard == 0 and (ex.k1_enabled or ex.funding_enabled or ex.oi_enabled or ex.liquidations):   # yalnız ana süreç
        actors.append(ImportableActorConfig(
            actor_path="nmemobot.data.market_extras:MarketExtras",
            config_path="nmemobot.data.market_extras:MarketExtrasConfig",
            config={"core_symbols": list(b.symbols), "data_dir": str(settings.paths.data_dir),
                    "k1_enabled": ex.k1_enabled, "funding_enabled": ex.funding_enabled, "oi_enabled": ex.oi_enabled,
                    "requests_per_s": ex.requests_per_s, "liquidations": ex.liquidations,
                    "data_environment": b.data_environment},
        ))

    strategies = []
    if settings.orders_enabled and settings.execution.strategies_enabled and shard == 0:   # stratejiler ana süreçte
        actors.append(ImportableActorConfig(
            actor_path="nmemobot.strategies.host:StrategyHost",
            config_path="nmemobot.strategies.host:StrategyHostConfig",
            config={"data_dir": str(settings.paths.data_dir),
                    "settings_import_from": settings.execution.strategy_import_from,
                    "allowed": list(settings.execution.strategies_allowed)},
        ))                                     # StrategyHost izin listesini kendisi tazeler (read_allowed)
        # Demo izin listesi tek kaynaktan: data/settings/strategies_allowed.json varsa o, yoksa config. Düğümdeki
        # Actor'ler bot açılırken kurulduğu için S11/S17/S19 izni değişince bot YENİDEN BAŞLATILMALIDIR (arayüzde
        # "Botu Yeniden Başlat"); StrategyHost'takiler 10 sn içinde kendiliğinden uygulanır.
        from nmemobot.strategies.host import ALL_SIDS, read_allowed
        allowed, _src = read_allowed(settings.paths.data_dir, tuple(settings.execution.strategies_allowed))
        allowed = set(ALL_SIDS if allowed is None else allowed)      # None = taşınmış stratejilerin hepsi
        if "S11_CROSS_CRYPTO_LEAD_LAG" in allowed:   # 1m evren + ayrı süreçte model
            actors.append(ImportableActorConfig(
                actor_path="nmemobot.strategies.s11_host:S11Host",
                config_path="nmemobot.strategies.s11_host:S11HostConfig",
                config={"data_dir": str(settings.paths.data_dir)},
            ))
        if {"S17_COINTEGRATION_PAIRS", "S19_CROSS_SECTIONAL_MOMENTUM"} & allowed:
            actors.append(ImportableActorConfig(                  # çok bacaklı (varsayılan GÖLGE: multileg_enabled=false)
                actor_path="nmemobot.strategies.group_host:GroupHost",
                config_path="nmemobot.strategies.group_host:GroupHostConfig",
                config={"data_dir": str(settings.paths.data_dir),
                        "allowed": sorted(allowed)},
            ))
    if settings.orders_enabled and shard == 0:                  # emir kapısı yalnız ana süreçte
        ex = settings.execution
        strategies.append(ImportableStrategyConfig(
            strategy_path="nmemobot.execution.core:ExecutionCore",
            config_path="nmemobot.execution.core:ExecutionCoreConfig",
            config={"data_dir": str(settings.paths.data_dir), "risk_import_from": ex.risk_import_from,
                    "brackets_json": json.dumps(ex.brackets) if ex.brackets else None, "order_id_tag": "001",
                    "fetch_brackets": True, "margin_mode": ex.margin_mode, "auto_align": ex.auto_align,
                    "venue_price_check": b.data_environment != b.exec_environment,
                    # 26.12: yeniden başlatmada kendi pozisyonlarımız EXTERNAL sayılıyordu (takip/çıkış yönetilmiyordu) ->
                    # yalnız defterimize göre bizim açtığımız coinler sahiplenilir; elle açılan dış pozisyon dış kalır
                    "external_order_claims": [f"{s}-PERP.BINANCE" for s in sorted(owned_positions(settings.paths.data_dir))]},
        ))

    lg = settings.logging
    logging = LoggingConfig(
        log_level=lg.level,
        log_level_file=lg.file_level,
        log_directory=str(settings.paths.log_dir),
        log_file_name=f"nmemobot{sfx}",
        log_file_format=None,
        log_file_max_size=lg.file_max_mb * 1024 * 1024,
        log_file_max_backup_count=lg.file_backups,
        log_colors=lg.colors,
    )

    return TradingNodeConfig(
        trader_id=TraderId(shard_trader_id(settings.trader_id, shard)),
        cache=CacheConfig(tick_capacity=1_000, bar_capacity=2_000),   # 100+ coin: RAM bütçesi (canlı <= 4 GB)
        logging=logging,
        data_engine=LiveDataEngineConfig(),
        risk_engine=LiveRiskEngineConfig(bypass=False),
        exec_engine=LiveExecEngineConfig(reconciliation=shard == 0, reconciliation_lookback_mins=1440),
        data_clients={BINANCE: data_client},
        exec_clients={BINANCE: exec_client} if shard == 0 else {},   # emir yolu yalnız ana süreçte (tek node, çift emir yok)
        actors=actors,
        strategies=strategies,
        timeout_connection=settings.timeouts.connection,
        timeout_reconciliation=settings.timeouts.reconciliation,
        timeout_disconnection=settings.timeouts.disconnection,
    )


def load_demo_credentials(settings: Settings, store=None) -> str:
    """DPAPI deposundaki DEMO anahtarını bu sürecin ortamına koyar. Döner: maskeli anahtar (günlük için)."""
    from nmemobot.core.secret_store import SecretStore, mask_key

    store = store or SecretStore(str(settings.paths.secrets_dir))
    creds = store.load("DEMO") if store.persistent else None
    if creds is None:
        if os.environ.get(DEMO_KEY_ENV) and os.environ.get(DEMO_SECRET_ENV):
            return mask_key(os.environ[DEMO_KEY_ENV]) + " (ortam değişkeni)"
        raise NodeBuildError(
            "Demo anahtarı yok. Önce: python -m nmemobot anahtar   (anahtar DPAPI ile şifreli saklanır)"
        )
    key, secret = creds
    os.environ[DEMO_KEY_ENV] = key
    os.environ[DEMO_SECRET_ENV] = secret
    return mask_key(key)


def build_node(settings: Settings, shard: int = 0) -> TradingNode:
    for k in MAINNET_KEY_ENVS:                 # mainnet anahtarı bu süreçte bulunmasın
        os.environ.pop(k, None)
    for d in (settings.paths.data_dir, settings.paths.log_dir, settings.paths.status_dir):
        d.mkdir(parents=True, exist_ok=True)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    node = TradingNode(config=build_node_config(settings, shard), loop=loop)
    node.add_data_client_factory(BINANCE, BinanceLiveDataClientFactory)
    if shard == 0:
        node.add_exec_client_factory(BINANCE, BinanceLiveExecClientFactory)
    node.build()
    re = node.kernel.risk_engine
    if not settings.orders_enabled or shard != 0:
        if node.trader.strategy_ids():
            raise NodeBuildError("emir yolu kapalıyken strateji kayıtlı olmamalı")
        re.set_trading_state(TradingState.HALTED)       # her emir RiskEngine'de reddedilir
        return node
    from nmemobot.execution.core import kill_switch_on
    for st in node.trader.strategies():
        st._kernel_risk_engine = re                       # kill switch -> REDUCING (Strategy'nin RiskEngine erişimi yok)
    on = kill_switch_on(settings.paths.data_dir / "control")
    re.set_trading_state(TradingState.REDUCING if on else TradingState.ACTIVE)   # kill switch kendiliğinden sıfırlanmaz
    return node
