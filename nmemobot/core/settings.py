"""Ayar sistemi (N0-03): config/config.yaml + config/config.local.yaml -> doğrulanmış Settings.

Kurallar:
  * Yerel dosya repodaki dosyanın üstüne derin birleştirilir (sözlükler birleşir, diğerleri ezilir).
  * Bilinmeyen anahtar hata verir (yazım hatası sessizce yok sayılmaz).
  * Emir ortamı yalnız DEMO olabilir: mainnet emri ayarla açılamaz (plan, Değişmez kurallar).
  * Ayar dosyalarında API anahtarı olamaz; anahtara benzeyen bir alan görülürse açılış reddedilir.
"""
from __future__ import annotations

import copy
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config" / "config.yaml"
DEFAULT_LOCAL = REPO_ROOT / "config" / "config.local.yaml"

ALLOWED_DATA_ENVS = ("MAINNET", "DEMO")
LOCKED_EXEC_ENV = "DEMO"
_SECRET_KEY_RE = re.compile(r"(api[_-]?key|api[_-]?secret|secret|password|token)$", re.IGNORECASE)
_SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,20}USDT$")
_TRADER_ID_RE = re.compile(r"^[A-Za-z0-9]+-[A-Za-z0-9]+$")


class SettingsError(ValueError):
    pass


@dataclass(frozen=True)
class Paths:
    data_dir: Path
    log_dir: Path
    secrets_dir: Path
    archive_dir: Path | None
    backup_dir: Path | None

    @property
    def status_dir(self) -> Path:
        return self.data_dir / "status"


@dataclass(frozen=True)
class BinanceSettings:
    account_type: str
    data_environment: str
    exec_environment: str
    symbols: tuple[str, ...]
    update_instruments_interval_mins: int

    @property
    def instrument_ids(self) -> tuple[str, ...]:
        return tuple(f"{s}-PERP.BINANCE" for s in self.symbols)


@dataclass(frozen=True)
class MarketDataSettings:
    universe_enabled: bool
    universe_size: int
    universe_hysteresis: int
    universe_refresh_s: int
    timeframes_min: tuple[int, ...]
    warmup_bars: tuple[int, ...]
    warmup_requests_per_s: int
    subscribe_msgs_per_s: int
    quote_ticks: bool
    trade_ticks: bool
    mark_prices: bool
    stale_mark_s: float
    stale_quote_s: float
    status_interval_s: int
    ws_batch_subscriptions: bool = True
    order_book: bool = True
    book_depth: int = 20
    book_speed_ms: int = 500
    book_bands_bps: tuple[int, ...] = (10, 25)
    shards: int = 1


@dataclass(frozen=True)
class MarketExtrasSettings:
    k1_enabled: bool
    funding_enabled: bool
    oi_enabled: bool
    requests_per_s: float
    liquidations: bool = True


@dataclass(frozen=True)
class ExecutionSettings:
    """Emir yolu yapılandırması.  Limitlerin kendisi data/settings/risk_limits.json'da (kullanıcı, UI)."""
    risk_import_from: str | None = None      # ilk açılış: eski botun risk_limits.json'u (aynen aktarılır)
    strategy_import_from: str | None = None  # ilk açılış: eski botun strategy_settings.json'u (aynen aktarılır)
    strategies_enabled: bool = False         # StrategyHost (stratejiler Demo'da işlem açar); ROUND_TRIP sonrası açılır
    strategies_allowed: tuple = ()           # Demo izin listesi (boş = hiçbiri); kullanıcı onayıyla genişler
    brackets: dict = field(default_factory=dict)   # bakım marjı kademeleri {"SEMBOL"|"*": [...], "_source": "..."}
    margin_mode: str = "ISOLATED"            # eski bot risk_cfg.margin_mode varsayılanı
    auto_align: bool = True                  # eski bot testnet_prefs.json auto_align (kullanıcı onayı: true)


@dataclass(frozen=True)
class LoggingSettings:
    level: str
    file_level: str
    file_max_mb: int
    file_backups: int
    colors: bool = False


@dataclass(frozen=True)
class Timeouts:
    connection: float
    reconciliation: float
    disconnection: float


@dataclass(frozen=True)
class UiSettings:
    """N6 UI-01: ayrı süreç ('nmemobot ui').  host 127.0.0.1 = yalnız bu bilgisayar; Tailscale için 0.0.0.0 ya da
    Tailscale adresi (istek yine yalnız yerel + Tailscale ağından kabul edilir)."""
    host: str = "127.0.0.1"
    port: int = 8787
    allow_remote_writes: bool = True     # kullanıcı 22.12.2026: telefondan tam kontrol (Tailscale)
    autostart: bool = True               # bekçi arayüz sürecini de açar ve düşerse yeniden başlatır
    remote_networks: tuple = ("100.64.0.0/10", "fd7a:115c:a1e0::/48")


@dataclass(frozen=True)
class Settings:
    trader_id: str
    paths: Paths
    binance: BinanceSettings
    orders_enabled: bool
    market_data: MarketDataSettings
    market_extras: MarketExtrasSettings
    logging: LoggingSettings
    timeouts: Timeouts
    sources: tuple[str, ...] = field(default_factory=tuple)
    execution: ExecutionSettings = field(default_factory=ExecutionSettings)
    ui: UiSettings = field(default_factory=UiSettings)


# ----------------------------------------------------------------------------- yükleme
def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _read_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise SettingsError(f"{path}: kök bir sözlük olmalı")
    return data


def _scan_for_secrets(node: Any, where: str = "") -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            here = f"{where}.{k}" if where else str(k)
            if _SECRET_KEY_RE.search(str(k)) and v not in (None, "", False):
                raise SettingsError(
                    f"ayar dosyasında gizli bilgi alanı var ({here}). Anahtar dosyaya yazılmaz; "
                    "'python -m nmemobot anahtar' ile DPAPI deposuna girin."
                )
            _scan_for_secrets(v, here)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _scan_for_secrets(v, f"{where}[{i}]")


def _take(section: dict, key: str, where: str):
    if key not in section:
        raise SettingsError(f"eksik ayar: {where + '.' if where else ''}{key}")
    return section.pop(key)


def _no_leftovers(section: dict, where: str) -> None:
    if section:
        names = ", ".join(f"{where + '.' if where else ''}{k}" for k in section)
        raise SettingsError(f"bilinmeyen ayar: {names}")


def _path(value, root: Path, *, optional: bool = False) -> Path | None:
    if value in (None, ""):
        if optional:
            return None
        raise SettingsError("yol boş olamaz")
    p = Path(os.path.expandvars(str(value))).expanduser()
    return p if p.is_absolute() or re.match(r"^[A-Za-z]:[\\/]", str(value)) else (root / p)


def _pos_int(v, where: str, minimum: int = 1) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < minimum:
        raise SettingsError(f"{where} >= {minimum} tam sayı olmalı (gelen: {v!r})")
    return v


def _bool(v, where: str) -> bool:
    if not isinstance(v, bool):
        raise SettingsError(f"{where} true/false olmalı (gelen: {v!r})")
    return v


def _host_path(p: str | None, mnt_root: str = "/mnt") -> str | None:
    """Windows sürücü yolunu WSL/Linux karşılığına çevirir (C:/Bots/... -> /mnt/c/Bots/...).

    Kullanıcının kayıtlı ayarları Windows diskinde duruyor; bot WSL2'ye taşındığında aynı config dosyası iki
    ortamda da çalışmalı.  Yalnız sürücü harfiyle başlayan yollar çevrilir ve yalnız /mnt/<harf> gerçekten varsa;
    yoksa yol olduğu gibi bırakılır (sessiz yanlış yola düşmesin, hata ayarları okuyan yerde görünsün).
    """
    if not p or sys.platform.startswith("win"):
        return p
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", p)
    if not m:
        return p
    mnt = Path(mnt_root) / m.group(1).lower()
    return str(mnt / m.group(2).replace("\\", "/")) if mnt.is_dir() else p


def load_settings(
    config_path: Path | str | None = None,
    local_path: Path | str | None = None,
    root: Path | None = None,
) -> Settings:
    config_path = Path(config_path) if config_path else DEFAULT_CONFIG
    local_path = Path(local_path) if local_path else DEFAULT_LOCAL
    root = root or REPO_ROOT

    raw = _read_yaml(config_path)
    sources = [str(config_path)]
    if local_path.exists():
        local = _read_yaml(local_path)
        _scan_for_secrets(local)
        raw = deep_merge(raw, local)
        sources.append(str(local_path))
    _scan_for_secrets(raw)
    return parse_settings(raw, root=root, sources=tuple(sources))


def parse_settings(raw: dict, root: Path = REPO_ROOT, sources: tuple[str, ...] = ()) -> Settings:
    raw = copy.deepcopy(raw)

    bot = dict(_take(raw, "bot", "") or {})
    trader_id = str(_take(bot, "trader_id", "bot"))
    if not _TRADER_ID_RE.match(trader_id):
        raise SettingsError(f"bot.trader_id 'AD-001' biçiminde olmalı (gelen: {trader_id!r})")
    _no_leftovers(bot, "bot")

    p = dict(_take(raw, "paths", "") or {})
    paths = Paths(
        data_dir=_path(_take(p, "data_dir", "paths"), root),
        log_dir=_path(_take(p, "log_dir", "paths"), root),
        secrets_dir=_path(_take(p, "secrets_dir", "paths"), root),
        archive_dir=_path(p.pop("archive_dir", None), root, optional=True),
        backup_dir=_path(p.pop("backup_dir", None), root, optional=True),
    )
    _no_leftovers(p, "paths")

    b = dict(_take(raw, "binance", "") or {})
    account_type = str(_take(b, "account_type", "binance")).upper()
    if account_type != "USDT_FUTURES":
        raise SettingsError("binance.account_type şimdilik yalnız USDT_FUTURES")
    data_env = str(_take(b, "data_environment", "binance")).upper()
    if data_env not in ALLOWED_DATA_ENVS:
        raise SettingsError(f"binance.data_environment {ALLOWED_DATA_ENVS} içinden olmalı (gelen: {data_env!r})")
    exec_env = str(_take(b, "exec_environment", "binance")).upper()
    if exec_env != LOCKED_EXEC_ENV:
        raise SettingsError(
            f"binance.exec_environment yalnız {LOCKED_EXEC_ENV} olabilir (gelen: {exec_env!r}). "
            "Mainnet emri kilitli (plan: Değişmez kurallar; açılması LIVE fazında ayrı onayla)."
        )
    symbols = _take(b, "symbols", "binance")
    if not isinstance(symbols, list) or not symbols:
        raise SettingsError("binance.symbols boş olmayan bir liste olmalı")
    symbols = [str(s).upper() for s in symbols]
    bad = [s for s in symbols if not _SYMBOL_RE.match(s)]
    if bad:
        raise SettingsError(f"geçersiz sembol(ler): {bad} (örnek: BTCUSDT)")
    if len(set(symbols)) != len(symbols):
        raise SettingsError("binance.symbols tekrar içeriyor")
    binance = BinanceSettings(
        account_type=account_type,
        data_environment=data_env,
        exec_environment=exec_env,
        symbols=tuple(symbols),
        update_instruments_interval_mins=_pos_int(
            _take(b, "update_instruments_interval_mins", "binance"), "binance.update_instruments_interval_mins"
        ),
    )
    _no_leftovers(b, "binance")

    o = dict(_take(raw, "orders", "") or {})
    orders_enabled = _bool(_take(o, "enabled", "orders"), "orders.enabled")
    ex_raw = dict(o.pop("execution", None) or {})
    ex = ExecutionSettings(risk_import_from=_host_path(ex_raw.pop("risk_import_from", None)),
                           strategy_import_from=_host_path(ex_raw.pop("strategy_import_from", None)),
                           strategies_enabled=bool(ex_raw.pop("strategies_enabled", False)),
                           strategies_allowed=tuple(ex_raw.pop("strategies_allowed", None) or ()),
                           brackets=dict(ex_raw.pop("brackets", None) or {}),
                           margin_mode=str(ex_raw.pop("margin_mode", "ISOLATED")).upper(),
                           auto_align=bool(ex_raw.pop("auto_align", True)))
    if ex.margin_mode not in ("ISOLATED", "CROSS", "CROSSED"):
        raise SettingsError("orders.execution.margin_mode ISOLATED ya da CROSS olmalı")
    _no_leftovers(ex_raw, "orders.execution")
    for k, v in ex.brackets.items():
        if k.startswith("_"):
            continue
        if not isinstance(v, list) or not v or any(not {"notional_cap", "mmr"} <= set(b) for b in v):
            raise SettingsError(f"orders.execution.brackets.{k}: [{{notional_cap, mmr, maint_amount}}] listesi olmalı")
    if ex.brackets and not ex.brackets.get("_source"):
        raise SettingsError("orders.execution.brackets._source zorunlu (kaynağı belirtilmemiş kademe kullanılmaz)")
    _no_leftovers(o, "orders")

    m = dict(_take(raw, "market_data", "") or {})
    w = "market_data"
    tfs = _take(m, "timeframes_min", w)
    warm = _take(m, "warmup_bars", w)
    if not isinstance(tfs, list) or not tfs or any(t not in (1, 3, 5, 15, 30, 60, 120, 240) for t in tfs):
        raise SettingsError("market_data.timeframes_min Binance aralıklarından bir liste olmalı (1,3,5,15,30,60,120,240)")
    if not isinstance(warm, list) or len(warm) != len(tfs) or any(not isinstance(x, int) or not 0 <= x <= 1500 for x in warm):
        raise SettingsError("market_data.warmup_bars timeframes_min ile aynı uzunlukta, 0..1500 tam sayı listesi olmalı")

    def _secs_pos(k):
        v = _take(m, k, w)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
            raise SettingsError(f"{w}.{k} pozitif sayı olmalı")
        return float(v)

    md = MarketDataSettings(
        universe_enabled=_bool(_take(m, "universe_enabled", w), f"{w}.universe_enabled"),
        universe_size=_pos_int(_take(m, "universe_size", w), f"{w}.universe_size", minimum=2),
        universe_hysteresis=_pos_int(_take(m, "universe_hysteresis", w), f"{w}.universe_hysteresis", minimum=0),
        universe_refresh_s=_pos_int(_take(m, "universe_refresh_s", w), f"{w}.universe_refresh_s", minimum=60),
        timeframes_min=tuple(tfs), warmup_bars=tuple(warm),
        warmup_requests_per_s=_pos_int(_take(m, "warmup_requests_per_s", w), f"{w}.warmup_requests_per_s"),
        subscribe_msgs_per_s=_pos_int(_take(m, "subscribe_msgs_per_s", w), f"{w}.subscribe_msgs_per_s"),
        quote_ticks=_bool(_take(m, "quote_ticks", w), f"{w}.quote_ticks"),
        trade_ticks=_bool(_take(m, "trade_ticks", w), f"{w}.trade_ticks"),
        mark_prices=_bool(_take(m, "mark_prices", w), f"{w}.mark_prices"),
        stale_mark_s=_secs_pos("stale_mark_s"), stale_quote_s=_secs_pos("stale_quote_s"),
        status_interval_s=_pos_int(_take(m, "status_interval_s", w), f"{w}.status_interval_s"),
        ws_batch_subscriptions=_bool(_take(m, "ws_batch_subscriptions", w), f"{w}.ws_batch_subscriptions"),
        order_book=_bool(_take(m, "order_book", w), f"{w}.order_book"),
        book_depth=_take(m, "book_depth", w),
        book_speed_ms=_take(m, "book_speed_ms", w),
        book_bands_bps=tuple(_take(m, "book_bands_bps", w) or ()),
        shards=_pos_int(_take(m, "shards", w) if "shards" in m else 1, f"{w}.shards"),
    )
    if not 1 <= md.shards <= 8:
        raise SettingsError("market_data.shards 1..8 olmalı (her parça ayrı süreç / çekirdek)")
    if md.book_depth not in (5, 10, 20):
        raise SettingsError("market_data.book_depth 5, 10 ya da 20 olmalı (Binance kısmi defter)")
    if md.book_speed_ms not in (100, 250, 500):
        raise SettingsError("market_data.book_speed_ms 100, 250 ya da 500 olmalı")
    if not md.book_bands_bps or any(not isinstance(x, int) or not 1 <= x <= 500 for x in md.book_bands_bps):
        raise SettingsError("market_data.book_bands_bps 1..500 tam sayı listesi olmalı")
    if md.subscribe_msgs_per_s > 8:
        raise SettingsError("market_data.subscribe_msgs_per_s en çok 8 (Binance: bağlantı başına sn'de 10 gelen mesaj)")
    if md.universe_size > 200:
        raise SettingsError("market_data.universe_size en çok 200 (kaynak bütçesi; ölçmeden artırılmaz)")
    _no_leftovers(m, w)

    x = dict(_take(raw, "market_extras", "") or {})
    rps = _take(x, "requests_per_s", "market_extras")
    if isinstance(rps, bool) or not isinstance(rps, (int, float)) or not 0 < rps <= 10:
        raise SettingsError("market_extras.requests_per_s 0 < x <= 10 olmalı")
    extras = MarketExtrasSettings(
        k1_enabled=_bool(_take(x, "k1_enabled", "market_extras"), "market_extras.k1_enabled"),
        funding_enabled=_bool(_take(x, "funding_enabled", "market_extras"), "market_extras.funding_enabled"),
        oi_enabled=_bool(_take(x, "oi_enabled", "market_extras"), "market_extras.oi_enabled"),
        requests_per_s=float(rps),
        liquidations=_bool(_take(x, "liquidations", "market_extras"), "market_extras.liquidations"),
    )
    _no_leftovers(x, "market_extras")

    lg = dict(_take(raw, "logging", "") or {})
    levels = ("TRACE", "DEBUG", "INFO", "WARNING", "ERROR", "OFF")
    log = LoggingSettings(
        level=str(_take(lg, "level", "logging")).upper(),
        file_level=str(_take(lg, "file_level", "logging")).upper(),
        file_max_mb=_pos_int(_take(lg, "file_max_mb", "logging"), "logging.file_max_mb"),
        file_backups=_pos_int(_take(lg, "file_backups", "logging"), "logging.file_backups", minimum=0),
        colors=_bool(lg.pop("colors", False), "logging.colors"),
    )
    for name, lv in (("logging.level", log.level), ("logging.file_level", log.file_level)):
        if lv not in levels:
            raise SettingsError(f"{name} {levels} içinden olmalı")
    _no_leftovers(lg, "logging")

    t = dict(_take(raw, "timeouts", "") or {})

    def _secs(k):
        v = _take(t, k, "timeouts")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
            raise SettingsError(f"timeouts.{k} pozitif sayı olmalı")
        return float(v)

    timeouts = Timeouts(connection=_secs("connection"), reconciliation=_secs("reconciliation"),
                        disconnection=_secs("disconnection"))
    _no_leftovers(t, "timeouts")

    u = dict(_take(raw, "ui", "") or {}) if "ui" in raw else {}
    raw.pop("ui", None)
    ui = UiSettings(autostart=bool(u.pop("autostart", True)),
                    host=str(u.pop("host", "127.0.0.1")), port=_pos_int(u.pop("port", 8787), "ui.port"),
                    allow_remote_writes=_bool(u.pop("allow_remote_writes", True), "ui.allow_remote_writes"),
                    remote_networks=tuple(u.pop("remote_networks", None) or UiSettings.remote_networks))
    if not 1024 <= ui.port <= 65535:
        raise SettingsError("ui.port 1024..65535 olmalı")
    _no_leftovers(u, "ui")

    _no_leftovers(raw, "")
    return Settings(trader_id=trader_id, paths=paths, binance=binance, orders_enabled=orders_enabled, execution=ex,
                    market_data=md, market_extras=extras, logging=log, timeouts=timeouts, sources=sources, ui=ui)
