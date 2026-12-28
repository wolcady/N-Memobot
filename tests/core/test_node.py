"""TradingNode yapılandırması ve emir kilitleri (ağsız: build bağlanmaz, start edilmez)."""
import copy
import json

import pytest
import yaml
from nautilus_trader.adapters.binance.common.enums import BinanceEnvironment
from nautilus_trader.model.enums import TradingState

from nmemobot.core import node as nodemod
from nmemobot.core.settings import DEFAULT_CONFIG, deep_merge, parse_settings

BASE = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))


@pytest.fixture
def settings(tmp_path):
    r = deep_merge(copy.deepcopy(BASE), {"orders": {"enabled": False}, "market_data": {"shards": 1}, "paths": {"data_dir": str(tmp_path / "data"),
                                                    "log_dir": str(tmp_path / "data" / "logs"),
                                                    "secrets_dir": str(tmp_path / "data" / "secrets")}})
    return parse_settings(r, root=tmp_path)


def test_config_environments_and_no_keys(settings):
    cfg = nodemod.build_node_config(settings)
    data, exe = cfg.data_clients["BINANCE"], cfg.exec_clients["BINANCE"]
    assert data.environment == BinanceEnvironment.LIVE         # MAINNET veri (K1)
    assert exe.environment == BinanceEnvironment.DEMO
    assert data.api_key is None and data.api_secret is None
    assert exe.api_key is None and exe.api_secret is None      # anahtar config'e/repr'a girmez
    assert exe.futures_leverages is None and exe.futures_margin_types is None   # N0: hesap ayarına yazma yok
    assert cfg.strategies == []
    assert [a.actor_path for a in cfg.actors] == ["nmemobot.data.market_data:MarketData",
                                                  "nmemobot.data.market_extras:MarketExtras"]
    assert data.instrument_provider.load_all is True                # evren dinamik + dış pozisyonlar görünür


def test_data_env_demo(settings):
    s = parse_settings(deep_merge(copy.deepcopy(BASE), {"binance": {"data_environment": "DEMO"}}))
    assert nodemod.build_node_config(s).data_clients["BINANCE"].environment == BinanceEnvironment.DEMO


def test_exec_env_second_lock(settings):
    object.__setattr__(settings.binance, "exec_environment", "LIVE")   # ayar kilidi aşılmış olsa bile
    with pytest.raises(nodemod.NodeBuildError, match="mainnet"):
        nodemod.build_node_config(settings)


def test_orders_enabled_builds_exec_core_and_kill_switch(settings, monkeypatch):
    """N2: emir yolu açıkken yalnız ana süreçte ExecutionCore; kill switch bayrağı varsa REDUCING (sıfırlanmaz)."""
    monkeypatch.setenv(nodemod.DEMO_KEY_ENV, "TESTKEY_ORNEK_0000000")
    monkeypatch.setenv(nodemod.DEMO_SECRET_ENV, "TESTSECRET_ORNEK_000000")
    object.__setattr__(settings, "orders_enabled", True)
    led = settings.paths.data_dir / "ledger"
    led.mkdir(parents=True, exist_ok=True)
    (led / "trades_202612.jsonl").write_text(
        '{"t": "entry_submitted", "s": "ETHUSDT", "src": "S20_SUPERTREND", "orders": ["O-2"]}\n'
        '{"t": "fill", "order": "O-2"}\n', encoding="utf-8")
    cfg = nodemod.build_node_config(settings)
    assert [str(x.strategy_path) for x in cfg.strategies] == ["nmemobot.execution.core:ExecutionCore"]
    assert cfg.strategies[0].config["external_order_claims"] == ["ETHUSDT-PERP.BINANCE"]   # yalnız defterdeki bizimkiler
    ec = cfg.exec_clients["BINANCE"]
    assert set(ec.futures_leverages.values()) == {3} and ec.environment.name == "DEMO"
    assert ec.futures_margin_types is None        # açık pozisyonda Binance reddeder -> bağlantı düşerdi (26.12)
    n = nodemod.build_node(settings)
    try:
        assert n.kernel.risk_engine.trading_state == TradingState.ACTIVE
    finally:
        n.dispose()
    from nmemobot.execution.core import set_kill_switch
    set_kill_switch(settings.paths.data_dir / "control", True)
    n = nodemod.build_node(settings)
    try:
        assert n.kernel.risk_engine.trading_state == TradingState.REDUCING
    finally:
        n.dispose()


def test_build_node_halted_and_status_file(settings, monkeypatch):
    monkeypatch.setenv(nodemod.DEMO_KEY_ENV, "TESTKEY_ORNEK_0000000")
    monkeypatch.setenv(nodemod.DEMO_SECRET_ENV, "TESTSECRET_ORNEK_000000")
    monkeypatch.setenv("BINANCE_API_KEY", "mainnet-olmamali")
    n = nodemod.build_node(settings)
    try:
        assert n.kernel.risk_engine.trading_state == TradingState.HALTED
        assert n.trader.strategy_ids() == []
        import os
        assert "BINANCE_API_KEY" not in os.environ                  # mainnet anahtarı süreçten temizlendi
        actor = n.trader.actors()[0]
        actor.write_status()
        st = json.loads((settings.paths.status_dir / "feed.json").read_text(encoding="utf-8"))
        # "orders" VERİ sürecinin kendi raporu: o süreç hiç emir göndermez. Gerçek emir durumu execution.json'da;
        # alan adı yanıltmasın diye metin bunu söylüyor (28.12.2026).
        assert st["orders"].startswith("KAPALI") and "execution.json" in st["orders"]
        assert st["exec_environment"] == "DEMO" and st["phase"] == "N1"
        assert st["symbols"] == {} and st["clock_offset_ms"] is None and st["account"] is None   # veri yok: uydurma yok
    finally:
        n.dispose()


def test_load_demo_credentials_missing(settings, monkeypatch):
    monkeypatch.delenv(nodemod.DEMO_KEY_ENV, raising=False)
    monkeypatch.delenv(nodemod.DEMO_SECRET_ENV, raising=False)

    class NoStore:
        persistent = False

    with pytest.raises(nodemod.NodeBuildError, match="anahtar"):
        nodemod.load_demo_credentials(settings, store=NoStore())


def test_load_demo_credentials_from_store(settings, monkeypatch):
    monkeypatch.delenv(nodemod.DEMO_KEY_ENV, raising=False)
    monkeypatch.delenv(nodemod.DEMO_SECRET_ENV, raising=False)

    class Store:
        persistent = True

        def load(self, env):
            assert env == "DEMO"
            return ("ABCDEFGHIJKLMNOP", "SECRETSECRETSECRET")

    masked = nodemod.load_demo_credentials(settings, store=Store())
    import os
    assert masked == "ABCD…MNOP" and "SECRET" not in masked
    assert os.environ[nodemod.DEMO_SECRET_ENV] == "SECRETSECRETSECRET"


def test_anahtar_clipboard_flow(monkeypatch, tmp_path, capsys):
    import nmemobot.__main__ as m
    clips = iter(["DEMOKEY1234567890ABCD", "DEMOSECRET1234567890XYZ"])
    monkeypatch.setattr(m, "_read_clipboard", lambda: next(clips))
    monkeypatch.setattr(m, "_clear_clipboard", lambda: None)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert m._ask_secrets(True) == ("DEMOKEY1234567890ABCD", "DEMOSECRET1234567890XYZ")
    out = capsys.readouterr().out
    assert "DEMOSECRET" not in out and "DEMOKEY1234567890ABCD" not in out     # ekrana yalnız maskeli


def test_extras_members_from_universe_archive(settings, monkeypatch):
    monkeypatch.setenv(nodemod.DEMO_KEY_ENV, "TESTKEY_ORNEK_0000000")
    monkeypatch.setenv(nodemod.DEMO_SECRET_ENV, "TESTSECRET_ORNEK_000000")
    n = nodemod.build_node(settings)
    try:
        ex = [a for a in n.trader.actors() if type(a).__name__ == "MarketExtras"][0]
        assert ex.members() == {"BTCUSDT", "ETHUSDT"}                  # arşiv yok: çekirdek
        p = settings.paths.data_dir / "universe_archive"
        p.mkdir(parents=True)
        (p / "last_members.json").write_text(json.dumps({"members": ["SOLUSDT"]}), encoding="utf-8")
        assert ex.members() == {"BTCUSDT", "ETHUSDT", "SOLUSDT"}
    finally:
        n.dispose()
