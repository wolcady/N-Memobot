"""N5-01: canlıyla aynı kodla (StrategyHost + Koordinatör + ExecutionCore + Risk + takip stopu) backtest."""
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from nmemobot.research import backtest as B
from nmemobot.data import catalog as C

FIX = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "suite_golden.json").read_text())


def xi_row(sym, tick="0.1", step="0.001"):
    return {"symbol": sym, "baseAsset": sym[:-4], "filters": [
        {"filterType": "PRICE_FILTER", "tickSize": tick, "minPrice": "0.1", "maxPrice": "1000000"},
        {"filterType": "LOT_SIZE", "stepSize": step, "minQty": "0.001", "maxQty": "1000"},
        {"filterType": "MARKET_LOT_SIZE", "stepSize": step, "minQty": "0.001", "maxQty": "1000"},
        {"filterType": "MIN_NOTIONAL", "notional": "5"}]}


def test_backtest_same_code_produces_report(tmp_path):
    from nautilus_trader.persistence.catalog import ParquetDataCatalog
    cat = ParquetDataCatalog(str(tmp_path / "cat"))
    t0 = 1_767_225_600_000                                    # 2026-01-01 UTC
    for sym, k in (("BTCUSDT", 500), ("ETHUSDT", 30)):
        rows = [(t0 + i * 900_000, t0 + i * 900_000 + 899_999, Decimal(str(round(o * k, 1))), Decimal(str(round(h * k, 1))),
                 Decimal(str(round(l * k, 1))), Decimal(str(round(c * k, 1))), Decimal("100"), Decimal(str(round(c * k * 100, 2))),
                 10, Decimal("55"), Decimal(str(round(c * k * 55, 2)))) for i, (_, o, h, l, c, *_r) in enumerate(FIX["bars"][:1500])]
        cat.write_data(C.to_bars(rows, sym, "15m", 1, 3), skip_disjoint_check=True)
    sd = tmp_path / "settings"
    sd.mkdir()
    (sd / "strategy_settings.json").write_text(json.dumps({"strategies": {
        "S20_SUPERTREND": {"active": True, "symbols": ["BTCUSDT", "ETHUSDT"], "timeframe": "15m", "params": {}},
        "S01_ALPHATREND": {"active": True, "symbols": ["BTCUSDT"], "timeframe": "15m", "params": {}},
        "S03_FVG": {"active": False, "symbols": ["BTCUSDT"]}}}))
    rep = B.run(B.BacktestSpec(catalog_dir=str(tmp_path / "cat"), start="2026-01-01", end="2026-01-20",
                               settings_dir=str(sd), exchange_info={"symbols": [xi_row("BTCUSDT"), xi_row("ETHUSDT")]},
                               out_dir=str(tmp_path / "out")))
    assert rep.get("error") is None, rep
    assert set(rep["strategies"]) == {"S20_SUPERTREND", "S01_ALPHATREND"} and rep["symbols_used"] == ["BTCUSDT", "ETHUSDT"]
    assert rep["trades"] > 5 and set(rep["by_strategy"]) <= {"S20_SUPERTREND", "S01_ALPHATREND"}
    assert rep["end_balance_usdt"] is not None and Path(rep["files"]).exists()
    assert not (sd / "ledger").exists()                       # kullanıcının ayar klasörüne yazılmaz
    # Aşama sayacı koşuda dolar: "strateji neden hiç işlem açmadı" backtest raporundan da cevaplanır (28.12).
    hc = rep["signal_funnel"]
    assert hc.get("durum") != "SAYAC_YOK", hc
    assert hc["S20_SUPERTREND"]["degerlendirme"] > 100        # her bar sayılır, yalnız sinyal üretenler değil
    assert sum(v for k, v in hc["S20_SUPERTREND"].items() if k == "sinyal") < hc["S20_SUPERTREND"]["degerlendirme"]


def test_scorebook_funding_rule_and_rating():
    from nmemobot.coordinator.scorebook import build, funding_for
    t = {"opened_ms": 8 * 3_600_000 - 10, "at_ms": 8 * 3_600_000 + 10, "side": "LONG", "notional_usdt": 1000}
    rr = [(0, 0.0), (8 * 3_600_000, 0.0001), (16 * 3_600_000, 0.0)]
    assert funding_for(t, rr) == (-0.1, "COMPLETE")                               # LONG öder
    assert funding_for(t, [])[1] == "INCOMPLETE" and funding_for(t, None)[1] == "MISSING"
    settings = {"strategies": {"S20_SUPERTREND": {"timeframe": "15m", "params": {}}}}
    day = 86_400_000
    trades = [{"src": "S20_SUPERTREND", "sym": "BTCUSDT", "net": (5 if i % 3 else -4), "risk_usdt": 10,
               "notional_usdt": 500, "opened_ms": i * day // 2 + 1000, "at_ms": i * day // 2 + 2000, "side": "LONG"}
              for i in range(200)]
    rates = [(k * 8 * 3_600_000, 0.0) for k in range(0, 400)]
    book = build(trades, settings, funding={"BTCUSDT": rates})
    r = book["S20_SUPERTREND|BTCUSDT"]
    assert r["status"] == "RATED" and 0 <= r["score"] <= 100
    nofund = build(trades, settings)
    assert nofund["S20_SUPERTREND|BTCUSDT"]["status"] == "UNRATED"
    assert "FUNDING_NOT_INCLUDED" in nofund["S20_SUPERTREND|BTCUSDT"]["reasons"]


def test_coverage_marks_half_catalog_as_insufficient():
    """Katalog yarımken çıkan sonuç 'kapsam yetersiz' damgası taşır: karşılaştırma/açma kararına girmez."""
    from nmemobot.research.backtest import MIN_COVERAGE_PCT, coverage
    tam = coverage(["BTCUSDT", "ETHUSDT"], {})
    assert tam["sufficient"] and tam["coverage_pct"] == 100.0 and tam["note"] is None
    # 27.12 pilotundaki durum: 23 sembol koştu, 64'ü katalogda yoktu
    yarim = coverage([f"S{i}USDT" for i in range(23)], {f"X{i}USDT": "katalogda 15m mum yok" for i in range(64)})
    assert not yarim["sufficient"] and yarim["verdict"] == "KAPSAM YETERSİZ"
    assert yarim["coverage_pct"] < MIN_COVERAGE_PCT and "yeniden koşulmalı" in yarim["note"]
    assert yarim["symbols_requested"] == 87 and yarim["symbols_used"] == 23
    assert coverage([], {})["coverage_pct"] == 0.0            # sembol yoksa sıfır, bölme hatası yok


def test_strategy_gates_use_single_maturity_source(tmp_path):
    """Her strateji §9.3 olgunluk kapılarından geçer (ikinci kapı seti yok); eksik ölçüt UNRATED kalır."""
    from nmemobot.research.backtest import gate_rows
    (tmp_path / "settings").mkdir()
    (tmp_path / "settings" / "risk_limits.json").write_text(
        json.dumps({"drawdown_lock_pct": 10, "daily_loss_limit_pct": 3}), encoding="utf-8")
    by = {"S20": {"trades": 118, "profit_factor": 0.70},      # örneklem var, maliyetli PF düşük
          "S01": {"trades": 140, "profit_factor": 1.43},      # ikisi de iyi; DSR/PBO yok -> UNRATED
          "S09": {"trades": 3, "profit_factor": None}}        # örneklem yok
    out = gate_rows(by, days=87, mdd=5.72, work=tmp_path, funding_included=True)
    assert out["S20"]["maturity"]["rows"]["cost_pf"] == "FAILED" and out["S20"]["maturity"]["status"] == "FAILED"
    assert out["S01"]["maturity"]["rows"]["cost_pf"] == "PASSED"
    assert out["S01"]["maturity"]["status"] == "UNRATED"      # DSR/PBO ölçülmeden geçti denmez
    assert out["S09"]["maturity"]["rows"]["sample"] == "FAILED"
    for b in out.values():
        assert b["maturity"]["rows"]["dsr"] == "UNRATED" and b["maturity"]["rows"]["pbo"] == "UNRATED"
        assert "tam OOS sayılmaz" in b["maturity"]["note"]


def test_trade_window_flags_entries_stopping_early():
    """Girişler pencerenin sonundan çok önce kesildiyse (ör. düşüş kilidi) rapor bunu söyler."""
    import nmemobot.research.backtest as B
    gun = 86_400_000
    t0 = int(datetime(2026, 10, 1, tzinfo=timezone.utc).timestamp() * 1000)
    closed = [{"t": "position_closed", "entry_ms": t0 + i * gun, "exit_ms": t0 + i * gun + 3600_000, "net": -1.0,
               "src": "S20"} for i in range(38)]                       # 1 Ekim - 8 Kasım arası girişler
    ledger = closed + [{"t": "risk_decision", "decision": "REJECT", "reasons": ["DRAWDOWN_LOCK"]} for _ in range(12)]
    spec = B.BacktestSpec(catalog_dir="x", start="2026-10-01", end="2026-12-27", settings_dir="y")

    class FakeEng:
        class portfolio:
            @staticmethod
            def account(_v):
                return None
        @staticmethod
        def dispose():
            pass
    import json as _j
    import tempfile
    w = Path(tempfile.mkdtemp())
    (w / "ledger").mkdir()
    (w / "settings").mkdir()
    (w / "ledger" / "trades_202610.jsonl").write_text("\n".join(_j.dumps(r) for r in ledger), encoding="utf-8")
    rep = B.report(FakeEng, w, spec, ["S20"], ["BTCUSDT"], {})
    tw = rep["trade_window"]
    assert tw["drawdown_lock_rejections"] == 12 and tw["idle_days_at_end"] > 40
    assert "yeni giriş yok" in tw["note"] and "kendiliğinden sıfırlanmaz" in tw["note"]
    assert tw["active_days"] == 37.0 and tw["window_days"] == 87
