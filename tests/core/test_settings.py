import copy
from pathlib import Path

import pytest
import yaml

from nmemobot.core.settings import DEFAULT_CONFIG, SettingsError, deep_merge, load_settings, parse_settings

BASE = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))


def raw(**over):
    return deep_merge(copy.deepcopy(BASE), over)


def test_repo_config_is_valid():
    s = parse_settings(BASE)
    assert s.binance.exec_environment == "DEMO"
    assert s.binance.data_environment == "MAINNET"          # K1 önerisi
    assert s.binance.instrument_ids == ("BTCUSDT-PERP.BINANCE", "ETHUSDT-PERP.BINANCE")
    assert isinstance(s.orders_enabled, bool)     # 26.12: Demo emir yolu açıldı (N2-03); kapalı yol test_node'da
    assert s.market_data.timeframes_min == (15, 60, 240) and s.market_data.universe_size == 100


@pytest.mark.parametrize("env", ["LIVE", "MAINNET", "TESTNET", "live", ""])
def test_exec_environment_locked_to_demo(env):
    with pytest.raises(SettingsError, match="yalnız DEMO"):
        parse_settings(raw(binance={"exec_environment": env}))


def test_data_environment_values():
    assert parse_settings(raw(binance={"data_environment": "demo"})).binance.data_environment == "DEMO"
    with pytest.raises(SettingsError):
        parse_settings(raw(binance={"data_environment": "TESTNET"}))


def test_unknown_key_rejected():
    with pytest.raises(SettingsError, match="bilinmeyen ayar: binance.symbol"):
        parse_settings(raw(binance={"symbol": ["BTCUSDT"]}))
    with pytest.raises(SettingsError, match="bilinmeyen ayar: extra"):
        parse_settings(raw(extra=1))


def test_missing_key_rejected():
    r = copy.deepcopy(BASE)
    del r["orders"]
    with pytest.raises(SettingsError, match="eksik ayar: orders"):
        parse_settings(r)


@pytest.mark.parametrize("bad", [["btc"], ["BTCUSD"], ["BTCUSDT", "BTCUSDT"], []])
def test_bad_symbols(bad):
    with pytest.raises(SettingsError):
        parse_settings(raw(binance={"symbols": bad}))


def test_bad_types():
    with pytest.raises(SettingsError):
        parse_settings(raw(orders={"enabled": "false"}))
    with pytest.raises(SettingsError):
        parse_settings(raw(market_data={"timeframes_min": [7]}))
    with pytest.raises(SettingsError):
        parse_settings(raw(market_data={"warmup_bars": [10]}))           # uzunluk uyuşmuyor
    with pytest.raises(SettingsError):
        parse_settings(raw(market_data={"subscribe_msgs_per_s": 20}))         # Binance mesaj sınırı
    with pytest.raises(SettingsError):
        parse_settings(raw(bot={"trader_id": "NMEMOBOT"}))


def test_local_overrides_and_windows_paths(tmp_path: Path):
    local = tmp_path / "config.local.yaml"
    local.write_text("paths:\n  archive_dir: 'G:\\BotArchive\\N-Memobot'\nbinance:\n  data_environment: DEMO\n",
                     encoding="utf-8")
    s = load_settings(DEFAULT_CONFIG, local, root=tmp_path)
    assert s.binance.data_environment == "DEMO"
    assert str(s.paths.archive_dir).startswith("G:")            # sürücü harfli yol köke eklenmez
    assert s.paths.data_dir == tmp_path / "data"
    assert len(s.sources) == 2


def test_missing_local_is_fine(tmp_path: Path):
    s = load_settings(DEFAULT_CONFIG, tmp_path / "yok.yaml", root=tmp_path)
    assert s.sources == (str(DEFAULT_CONFIG),)


@pytest.mark.parametrize("field", ["api_key", "api_secret", "secret", "token", "password"])
def test_secrets_in_config_rejected(tmp_path: Path, field):
    local = tmp_path / "config.local.yaml"
    local.write_text(f"binance:\n  {field}: abcdef\n", encoding="utf-8")
    with pytest.raises(SettingsError, match="gizli bilgi"):
        load_settings(DEFAULT_CONFIG, local, root=tmp_path)


def test_deep_merge_does_not_mutate():
    a = {"x": {"y": 1, "z": 2}}
    b = {"x": {"y": 3}}
    assert deep_merge(a, b) == {"x": {"y": 3, "z": 2}}
    assert a == {"x": {"y": 1, "z": 2}}


def test_cli_parses_all_commands():
    import nmemobot.__main__ as m
    import inspect
    src = inspect.getsource(m)
    for fn in ("cmd_islem_ekle", "cmd_onayla", "cmd_limit", "cmd_mod", "cmd_risk_sifirla", "cmd_kill", "cmd_kapat",
               "cmd_demo_test"):
        assert hasattr(m, fn), fn
    assert "set_defaults(fn=cmd_islem_ekle)" in src


def test_takip_command_general_and_strategy(tmp_path, monkeypatch, capsys):
    import nmemobot.__main__ as m
    from types import SimpleNamespace
    from nmemobot.risk.trailing import TrailingSettings
    s = SimpleNamespace(paths=SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(m, "_settings", lambda a: s)
    assert m.cmd_takip(SimpleNamespace(ayar=["activation_r=0.75", "atr_mult=1.0"], strateji="")) == 0
    assert m.cmd_takip(SimpleNamespace(ayar=["mode=OFF"], strateji="S20_SUPERTREND")) == 0
    ts = TrailingSettings(path=str(tmp_path / "settings" / "trailing_stop.json"))
    assert ts.general["activation_r"] == 0.75 and ts.general["atr_mult"] == 1.0
    assert ts.effective("S20_SUPERTREND", "15m")["enabled"] is False
    assert ts.effective("S01_ALPHATREND", "15m")["enabled"] is True


def test_windows_paths_map_to_wsl_mounts(tmp_path, monkeypatch):
    """WSL2: kullanıcının kayıtlı ayarları Windows diskinde; C:/... yolu /mnt/c/... olarak okunur.
    Windows'ta çeviri yapılmaz (yol zaten geçerli)."""
    import nmemobot.core.settings as st
    (tmp_path / "c" / "Bots").mkdir(parents=True)
    monkeypatch.setattr(st.sys, "platform", "linux")
    assert st._host_path("C:/Bots/risk_limits.json", str(tmp_path)) == str(tmp_path / "c" / "Bots" / "risk_limits.json")
    assert st._host_path("C:\\Bots\\risk_limits.json", str(tmp_path)) == str(tmp_path / "c" / "Bots" / "risk_limits.json")
    assert st._host_path("D:/yok/x.json", str(tmp_path)) == "D:/yok/x.json"      # bağlı değil: olduğu gibi kalır
    assert st._host_path("/etc/x.json", str(tmp_path)) == "/etc/x.json"
    assert st._host_path(None, str(tmp_path)) is None
    monkeypatch.setattr(st.sys, "platform", "win32")
    assert st._host_path("C:/Bots/risk_limits.json", str(tmp_path)) == "C:/Bots/risk_limits.json"
