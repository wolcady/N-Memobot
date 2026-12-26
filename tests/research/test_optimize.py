"""N5-03 Otomatik Backtest / Optuna + kabul kapıları + §9.3 olgunluk."""
import json
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest

from nmemobot.research import backtest as B
from nmemobot.research.optimize import gates as GT
from nmemobot.research.optimize import runner as RN

ROOT = Path(__file__).resolve().parents[2]
DAY = 86_400_000
T0 = 1_767_225_600_000           # 2026-01-01


def test_maturity_thresholds_match_register():
    lg = json.loads((ROOT / "registers" / "N_TASK_REGISTER.json").read_text(encoding="utf-8"))["live_gates"]
    assert GT.MATURITY["min_dsr"] == lg["dsr_min"] and GT.MATURITY["max_pbo"] == lg["pbo_max"]
    assert GT.MATURITY["min_cost_pf"] == lg["maliyetli_kar_faktoru_min"]
    assert ">= 100 OOS" in lg["ornekleme"] and "3 aylık" in lg["ornekleme"]
    assert GT.MATURITY["min_oos_trades"] == 100 and GT.MATURITY["min_oos_days"] == 90


LIM = {"drawdown_lock_pct": 6.0, "daily_loss_limit_pct": 7.0}


def test_maturity_rules():
    ok = {"trades": 120, "days": 60, "profit_factor_cost": 1.4, "funding_included": True, "max_drawdown_pct": 3.0,
          "worst_day_loss_pct": 1.0}
    m = GT.maturity(ok, 0.97, 0.1, LIM)
    assert m["status"] == "AUTO_PASSED"
    assert {r["name"]: r["status"] for r in m["checks"]}["process"] == "BEKLİYOR"
    assert GT.maturity({**ok, "trades": 40, "days": 95}, 0.97, 0.1, LIM)["status"] == "AUTO_PASSED"   # 3 ay OOS
    assert GT.maturity({**ok, "trades": 40, "days": 60}, 0.97, 0.1, LIM)["status"] == "FAILED"
    assert GT.maturity({**ok, "funding_included": False}, 0.97, 0.1, LIM)["status"] == "UNRATED"      # sıfır sayılmaz
    assert GT.maturity(ok, None, 0.1, LIM)["status"] == "UNRATED"
    assert GT.maturity(ok, 0.97, 0.3, LIM)["status"] == "FAILED"
    assert GT.maturity({**ok, "max_drawdown_pct": 6.5}, 0.97, 0.1, LIM)["status"] == "FAILED"


def test_stats_funding_and_daily_grid():
    tr = [{"src": "S", "sym": "BTCUSDT", "side": "LONG", "qty": 1.0, "avg_px_open": 100.0, "net": 10.0,
           "opened_ms": T0 + 1000, "at_ms": T0 + DAY + 1000},
          {"src": "S", "sym": "BTCUSDT", "side": "SHORT", "qty": 1.0, "avg_px_open": 100.0, "net": -4.0,
           "opened_ms": T0 + 3 * DAY, "at_ms": T0 + 3 * DAY + 5000}]
    fund = {"BTCUSDT": [(T0 + 8 * 3_600_000, 0.001), (T0 + 3 * DAY + 2000, 0.001)]}
    st = RN.stats(tr, T0, T0 + 5 * DAY, 1000.0, fund)
    assert st["funding_included"] and st["net_usdt"] == pytest.approx(10 - 0.1 - 4 + 0.1)
    assert st["profit_factor_cost"] == pytest.approx(9.9 / 3.9, rel=1e-3)
    assert len(st["daily_returns"]) == 5 and st["daily_returns"][2] == 0.0
    assert RN.stats(tr, T0, T0 + 5 * DAY, 1000.0, None)["profit_factor_cost"] is None


def _fake_run_factory():
    """Sahte motor: S20 atr_period'a bağlı deterministik işlemler (Optuna akışını hızlı test etmek için)."""
    calls = []

    def run(spec):
        ss = json.loads((Path(spec.settings_dir) / "strategy_settings.json").read_text())
        p = ss["strategies"]["S20_SUPERTREND"]["params"]
        calls.append((spec.start, spec.end, dict(p)))
        s, e = RN.ms(spec.start), RN.ms(spec.end)
        rng = np.random.default_rng(int(p.get("atr_period", 10)) * 7 + (s // DAY) % 97)
        edge = 1.0 - abs(int(p.get("atr_period", 10)) - 14) * 0.15
        out, t = [], s
        while t + DAY // 2 < e:
            out.append({"t": "position_closed", "src": "S20_SUPERTREND", "sym": "BTCUSDT", "side": "LONG",
                        "qty": 0.01, "avg_px_open": 50000.0, "net": float(rng.normal(edge, 3.0)),
                        "opened_ms": t, "at_ms": t + DAY // 2})
            t += DAY // 2
        return {"closed_trades": out}
    return run, calls


def test_optimize_flow_with_fake_engine_never_writes_settings(tmp_path):
    sd = tmp_path / "settings"
    sd.mkdir()
    orig = {"strategies": {"S20_SUPERTREND": {"active": True, "symbols": ["BTCUSDT"], "timeframe": "15m",
                                              "params": {"atr_period": 10, "multiplier": 3.0}}}}
    (sd / "strategy_settings.json").write_text(json.dumps(orig))
    run, calls = _fake_run_factory()
    spec = B.BacktestSpec(catalog_dir="x", start="2025-01-01", end="2025-07-01", settings_dir=str(sd),
                          funding={"BTCUSDT": []})
    res = RN.optimize(spec, "S20_SUPERTREND", "2025-04-01", n_trials=12, backtest_run=run, risk_limits=LIM,
                      out_dir=str(tmp_path / "tuning"))
    assert json.loads((sd / "strategy_settings.json").read_text()) == orig          # kullanıcı ayarı değişmez
    assert calls[0][2]["atr_period"] == 10                                          # ilk deneme = mevcut ayar
    assert all(c[1] <= "2025-04-01" for c in calls[:12])                           # arama OOS'u görmez
    assert any(c[0] == "2025-04-01" for c in calls)                                # OOS ayrı koşturuldu
    assert res["best"] and res["pbo"]["status"] in ("OK", "INSUFFICIENT")
    assert res["gates"]["status"] in ("PASSED", "REJECTED", "NO_DATA") and res["gates"]["checks"]
    assert res["maturity"]["candidate"]["checks"][0]["name"] == "sample"
    assert Path(tmp_path / "tuning" / "latest_S20_SUPERTREND.json").exists()


def test_optimize_real_engine_small(tmp_path):
    """Gerçek Nautilus backtest'iyle 2 deneme (tek motor; uçtan uca)."""
    from nautilus_trader.persistence.catalog import ParquetDataCatalog

    from nmemobot.data import catalog as C
    from tests.research.test_backtest import FIX, xi_row
    cat = ParquetDataCatalog(str(tmp_path / "cat"))
    rows = [(T0 + i * 900_000, T0 + i * 900_000 + 899_999, Decimal(str(round(o * 500, 1))), Decimal(str(round(h * 500, 1))),
             Decimal(str(round(l * 500, 1))), Decimal(str(round(c * 500, 1))), Decimal("100"),
             Decimal(str(round(c * 500 * 100, 2))), 10, Decimal("55"), Decimal(str(round(c * 500 * 55, 2))))
            for i, (_, o, h, l, c, *_r) in enumerate(FIX["bars"][:1500])]
    cat.write_data(C.to_bars(rows, "BTCUSDT", "15m", 1, 3), skip_disjoint_check=True)
    sd = tmp_path / "settings"
    sd.mkdir()
    (sd / "strategy_settings.json").write_text(json.dumps({"strategies": {
        "S20_SUPERTREND": {"active": True, "symbols": ["BTCUSDT"], "timeframe": "15m", "params": {}}}}))
    spec = B.BacktestSpec(catalog_dir=str(tmp_path / "cat"), start="2026-01-01", end="2026-01-16", settings_dir=str(sd),
                          exchange_info={"symbols": [xi_row("BTCUSDT")]})
    res = RN.optimize(spec, "S20_SUPERTREND", "2026-01-11", n_trials=2, risk_limits=LIM)
    assert res["n_completed"] >= 1 and res["best"]
    assert res["best"][0]["metrics"]["trades"] > 0
    assert res["holdout"]["candidates"][0].get("metrics") is not None
