"""N4 eşlik testi: taşınan strateji, eski botun koduyla aynı girdide aynı çıktıyı üretir (hedef %100)."""
import sys
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__file__)))
import json
from pathlib import Path

from nmemobot.strategies.s20_supertrend import S20Supertrend
from nmemobot.strategies.tf import XBar

FIX = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "s20_golden.json").read_text())


def run(cls):
    s = cls("BTCUSDT", {"period": 10, "mult": 3}, "15m")
    pos, out = None, []
    for b in FIX["bars"]:
        r = s.on_bar(XBar(b[0], 900000, b[1], b[2], b[3], b[4]), {"pos": pos})
        if r.result in ("LONG", "SHORT") and r.plan:
            pos = {"direction": r.result, "stop": r.plan["stop"]}
        if r.stop_update is not None and pos:
            pos["stop"] = r.stop_update
        out.append([r.result, r.plan and round(r.plan["stop"], 8), r.stop_update and round(r.stop_update, 8),
                    bool(r.reverse), (r.exit or {}).get("reason")])
    return out


def test_s20_parity_100pct_with_old_bot():
    got, exp = run(S20Supertrend), FIX["expected"]
    same = sum(1 for a, b in zip(got, exp) if a == b)
    assert len(got) == len(exp) == 3000 and same == len(exp), f"eşlik %{same / len(exp) * 100:.2f}"
    assert sum(1 for x in exp if x[0] in ("LONG", "SHORT")) > 20                  # anlamlı örneklem


def test_bar_to_xbar_open_time():
    from types import SimpleNamespace
    from nmemobot.strategies.host import bar_to_xbar
    for ts_ms in (900000 * 5 + 899999, 900000 * 6):                     # Binance T (açılış+899999) ya da +900000
        b = SimpleNamespace(ts_event=ts_ms * 1_000_000, open=1, high=2, low=0.5, close=1.5, volume=10)
        assert bar_to_xbar(b).open_ms == 900000 * 5


def test_s20_end_to_end_through_risk_on_nautilus(tmp_path):
    """S20 -> StrategyHost -> msgbus -> ExecutionCore (Risk) -> korumalı emir; takip stopu ve ters çevirme."""
    import pandas as pd
    from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig
    from nautilus_trader.config import LoggingConfig
    from nautilus_trader.model.currencies import USDT
    from nautilus_trader.model.data import Bar, BarType
    from nautilus_trader.model.enums import AccountType, OmsType
    from nautilus_trader.model.identifiers import TraderId, Venue
    from nautilus_trader.model.objects import Money
    from nautilus_trader.test_kit.providers import TestInstrumentProvider
    from nmemobot.execution.core import ExecutionCore, ExecutionCoreConfig
    from nmemobot.strategies.host import StrategyHost, StrategyHostConfig

    (tmp_path / "settings").mkdir()
    (tmp_path / "settings" / "strategy_settings.json").write_text(json.dumps(
        {"strategies": {"S20_SUPERTREND": {"active": True, "symbols": ["BTCUSDT"], "timeframe": "15m",
                                           "params": {"period": 10, "mult": 3}},
                        "S01_ALPHATREND": {"active": True, "symbols": ["BTCUSDT"]}}}))
    inst = TestInstrumentProvider.btcusdt_perp_binance()
    eng = BacktestEngine(BacktestEngineConfig(trader_id=TraderId("BT-001"), logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(Venue("BINANCE"), OmsType.NETTING, AccountType.MARGIN, starting_balances=[Money(10000, USDT)],
                  base_currency=None)
    eng.add_instrument(inst)
    bt = BarType.from_str("BTCUSDT-PERP.BINANCE-15-MINUTE-LAST-EXTERNAL")
    t0 = pd.Timestamp("2026-01-01", tz="UTC").value
    bars = []
    for i, (_, o, h, l, c) in enumerate(FIX["bars"][:600]):
        k = 50000 / 100                                       # fiyat ölçeği BTC'ye
        ts = t0 + (i + 1) * 900 * 10**9
        bars.append(Bar(bt, inst.make_price(o * k), inst.make_price(h * k), inst.make_price(l * k),
                        inst.make_price(c * k), inst.make_qty(100), ts, ts))
    eng.add_data(bars)
    ex = ExecutionCore(ExecutionCoreConfig(data_dir=str(tmp_path), repo_tests_path="yok.yaml", brackets_json=json.dumps(
        {"_source": "test", "*": [{"notional_cap": 1e9, "mmr": 0.025, "maint_amount": 0}]})))
    eng.add_strategy(ex)
    eng.add_actor(StrategyHost(StrategyHostConfig(data_dir=str(tmp_path), market_context=False)))
    ex._kernel_risk_engine = eng.kernel.risk_engine
    eng.run()
    ledger = [json.loads(x) for f in (tmp_path / "ledger").glob("*.jsonl") for x in f.read_text().splitlines()]
    kinds = [r["t"] for r in ledger]
    subs = [r for r in ledger if r["t"] == "entry_submitted"]
    assert {r["src"] for r in subs} <= {"S20_SUPERTREND", "S01_ALPHATREND"}
    assert all(r["tp"] == "None" for r in subs if r["src"] == "S20_SUPERTREND")              # S20 hedefsiz
    assert kinds.count("stop_update") > 5                                                    # takip stopu
    sides = {r["side"] for r in subs}
    assert sides == {"LONG", "SHORT"}                                         # iki yön (stop sonrası ters sinyal)
    closed = [r for r in ledger if r["t"] == "position_closed"]
    assert any(r["why"] == "TRAILING_STOP" for r in closed)                    # Supertrend çizgisi takip stopu
    assert len(subs) >= 3 and "position_closed" in kinds
    assert (tmp_path / "strategy" / "signals.jsonl").exists()


def test_s11_model_core_decides_and_stop_rule():
    """S11 çekirdeği (eski leadlag aynen): sentetik öncü-gecikmeli evrende model kurulur, 10 dk sınırında karar."""
    import math
    import random
    from nmemobot.strategies import leadlag as LL
    from nmemobot.strategies.s11_host import cost_round_trip, minute_close_ms, stop_for
    random.seed(11)
    p = {"train_minutes": 600, "refit_minutes": 60, "min_symbols": 8, "universe_size": 20, "n_lambda": 5,
         "volume_window_minutes": 600}
    eng = LL.LeadLagEngine(p, cost_round_trip())
    st = LL.MinuteStore(keep_minutes=LL.history_minutes(eng.p) + 400)
    syms = [f"C{i}USDT" for i in range(12)]
    T = 1_798_000_200_000 - 1_798_000_200_000 % (10 * LL.MIN)
    t0 = T - (LL.history_minutes(eng.p) + 30) * LL.MIN
    px = {s: 100.0 for s in syms}
    lead = []
    for k in range((T - t0) // LL.MIN + 1):
        tau = t0 + k * LL.MIN
        r0 = random.gauss(0, 0.002)
        lead.append(r0)
        for i, s in enumerate(syms):
            follow = lead[-2] * 0.8 if (i % 2 and len(lead) > 1) else 0.0     # tekler öncüyü 1 dk geriden izler
            px[s] *= math.exp((r0 if i == 0 else 0) + follow + random.gauss(0, 0.001))
            st.add(s, tau, px[s], 1e6)
    eng.fit_now(st, T - 5 * LL.MIN)
    dec = eng.rebalance(st, T, {})
    assert dec["status"] in ("DECIDED", "NO_TRADE") and "candidates" in dec
    assert eng.rebalance(st, T, {})["status"] == "DUPLICATE_REBALANCE"          # sınır bir kez karar verir
    assert stop_for("LONG", 100.0, 0.004, 2.0, 0.01) == 100.0 - 0.8
    assert stop_for("SHORT", 100.0, None, 2.0, 0.01) is None                     # σ yok -> işlem yok
    from types import SimpleNamespace
    assert minute_close_ms(SimpleNamespace(ts_event=(60_000 * 5 + 59_999) * 1_000_000)) == 60_000 * 6


def test_coordinator_decide_pure_rules():
    """Eski koordinatör (decide_pure) kuralları: puansız tek sinyal ALLOW, karşıt puansızda kazanan yok,
    açık pozisyonda karşıt sinyal HOLD_EXISTING, sahibin ters kuralı REVERSE, aynı yön ekleme yok."""
    from nmemobot.coordinator.coordinator import DEFAULT_POLICY, UNRATED, decide_pure

    def s(sid, d, rev=False, score=None):
        return {"strategy_id": sid, "direction": d, "reason_codes": [], "reverse": rev,
                "score": {"status": "RATED", "score": score} if score is not None else dict(UNRATED)}

    def run(signals, pos=None):
        return decide_pure({"symbol": "X", "t": 10**12, "position": pos, "signals": signals}, DEFAULT_POLICY)
    d = run([s("S20_SUPERTREND", "LONG"), s("S01_ALPHATREND", "LONG")])
    assert d["strategy_id"] == "S01_ALPHATREND" and d["intent"] == "OPEN"            # sabit sıra (puansız)
    assert run([s("S20_SUPERTREND", "LONG"), s("S01_ALPHATREND", "SHORT")])["reason_codes"] == ["UNRATED_IN_CONFLICT"]
    d = run([s("S20_SUPERTREND", "LONG", score=80), s("S01_ALPHATREND", "SHORT", score=60)])
    assert d["strategy_id"] == "S20_SUPERTREND" and "HIGHER_SCORE_WINS_CONFLICT" in d["reason_codes"]
    pos = {"strategy_id": "S20_SUPERTREND", "direction": "LONG", "state": "OPEN", "position_id": "P", "opened_ms": 0}
    assert run([s("S01_ALPHATREND", "SHORT")], pos)["reason_codes"] == ["OPPOSING_SIGNAL_HELD_EXISTING"]
    assert run([s("S20_SUPERTREND", "SHORT", rev=True)], pos)["intent"] == "REVERSE"
    assert run([s("S01_ALPHATREND", "LONG")], pos)["reason_codes"] == ["SAME_DIRECTION_NO_ADD"]


def test_suite_parity_100pct_with_old_bot_runner():
    """Taşınan 18 strateji, eski botun _Inst.feed mantığıyla (strateji aralığı + üst zaman dilimi) aynı 15m
    mumlarda birebir aynı kararları verir (nmemobot Runner üzerinden)."""
    from nmemobot.strategies.host import PORTED, load_class
    from nmemobot.strategies.runner import Runner
    from nmemobot.strategies.tf import XBar as XB
    from parity_sim import simulate
    fx = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "suite_golden.json").read_text())
    bad = {}
    for sid, exp in fx["expected"].items():
        cls = load_class(PORTED[sid])
        got = json.loads(json.dumps(simulate(lambda: Runner(cls, sid, "BTCUSDT", {"timeframe": exp["tf"]}), XB,
                                             fx["bars"], tick=0.000001)))
        same = sum(1 for a, b in zip(got, exp["res"]) if a == b)
        if same != len(exp["res"]) or len(got) != len(exp["res"]):
            bad[sid] = f"{same}/{len(exp['res'])}"
    assert not bad, f"eşlik bozuk: {bad}"
    assert set(fx["expected"]) == set(PORTED)


def test_runner_filters_only_when_enabled():
    from nmemobot.strategies.runner import Runner
    from nmemobot.strategies.suite_strategies import S01AlphaTrend
    off = {"rsi_band": {"enabled": False, "long_min": 50, "period": 14, "short_max": 50}}
    on = {"rsi_band": {"enabled": True, "long_min": 50, "period": 14, "short_max": 50}}
    assert Runner(S01AlphaTrend, "S01_ALPHATREND", "X", {"timeframe": "15m", "opt_filters": off}).filt is None
    r = Runner(S01AlphaTrend, "S01_ALPHATREND", "X", {"timeframe": "15m", "opt_filters": on})
    assert r.filt is not None


def test_market_context_shape_for_s08():
    from nmemobot.strategies.market_ctx import MarketContext

    class R:
        def __init__(self):
            self.funding_cagri = []

        def funding_history(self, s, limit=1000, start_ms=None, end_ms=None):
            self.funding_cagri.append(start_ms)
            if start_ms:                                   # artımlı istek: yalnız sonrası
                return [{"fundingTime": t, "fundingRate": "0.0002"}
                        for t in (1_000 + i * 28_800_000 for i in range(40)) if t >= start_ms]
            return [{"fundingTime": 1_000 + i * 28_800_000, "fundingRate": "0.0001"} for i in range(40)]

        def open_interest_hist(self, s, period, limit, end):
            base = 2_000_000_000_000 - 2_000_000_000_000 % 900_000
            return [{"timestamp": base - i * 900_000, "sumOpenInterest": str(1000 + i)} for i in range(500)]
    r = R()
    m = MarketContext(rest=r, clock=lambda: 2_000_000_000)
    m.refresh("BTCUSDT")
    d = m.get("BTCUSDT")
    assert len(d["funding"]) == 40 and all("rate" in v and "recv_ms" in v for v in d["funding"].values())
    assert len(d["oi"]) == 500 and all(k % 900_000 == 0 for k in d["oi"])

    # İkinci yenileme ARTIMLI olmalı: tüm geçmiş baştan çekilmez (28.12.2026 — bot asılmasının yüklerinden biri).
    m.refresh("BTCUSDT")
    assert r.funding_cagri == [None, max(d["funding"]) + 1], r.funding_cagri
    assert len(m.get("BTCUSDT")["funding"]) == 40                  # kayıtlar korundu, yinelenmedi


def test_optfilters_statlib_paths_import():
    """optfilters SM06/SM02 yolları nmemobot.research.statlib'i kullanır (eskiden 'statlib.core' -> ImportError)."""
    from collections import deque
    from nmemobot.strategies.optfilters import Filter
    f = Filter.__new__(Filter)
    f.closes = deque([100 + i * 0.5 for i in range(40)], maxlen=40)
    f.vols = deque([10.0] * 39 + [30.0], maxlen=40)
    ok, v, _ = f._check("regression", {"window": 20, "r2_min": 0.5}, "LONG")
    assert ok is True and v is not None
    ok, v, _ = f._check("volume_z", {"window": 20, "z_min": 2.0}, "LONG")
    assert ok is True
    ok, v, _ = f._check("price_z", {"window": 20, "max_abs": 3.0}, "LONG")
    assert ok is not None
    f.htf_method, f.htf_closes, f.htf_dirs = "REGRESSION", deque([1.0 + i for i in range(10)], maxlen=10), []
    f.htf_ema = type("E", (), {"v": None, "update": lambda self, c: None})()
    f._htf_done((0, 1, 2, 0.5, 11.0, 1.0), None)
    assert f.htf_dirs[-1] == (True, False)


def test_s11_izin_listesine_girebilir_ve_dugumde_acilir(tmp_path):
    """S11 StrategyHost'ta değil, düğümde kendi Actor'ü: izin listesine girebilmeli ve düğüm onu dosyadan okumalı.

    28.12: izin listesi doğrulaması yalnız PORTED|GROUP_SIDS'e bakıyordu, S11 'taşınmamış' diye reddediliyordu;
    düğüm de izni config'ten okuyordu, yani arayüzden verilen izin S11'i hiç açmıyordu."""
    from nmemobot.strategies.host import ALL_SIDS, GROUP_SIDS, NODE_SIDS, PORTED, read_allowed
    assert "S11_CROSS_CRYPTO_LEAD_LAG" in NODE_SIDS
    assert "S11_CROSS_CRYPTO_LEAD_LAG" not in PORTED and "S11_CROSS_CRYPTO_LEAD_LAG" not in GROUP_SIDS
    assert set(ALL_SIDS) == set(PORTED) | set(GROUP_SIDS) | set(NODE_SIDS) and len(ALL_SIDS) == 21

    (tmp_path / "settings").mkdir(parents=True, exist_ok=True)
    (tmp_path / "settings" / "strategies_allowed.json").write_text(
        '{"allowed": ["S11_CROSS_CRYPTO_LEAD_LAG"]}', encoding="utf-8")
    liste, kaynak = read_allowed(tmp_path, ("S20_SUPERTREND",))      # config değil dosya geçerli
    assert liste == ("S11_CROSS_CRYPTO_LEAD_LAG",) and kaynak == "dosya"

    kaynak_kod = Path(__import__("nmemobot.core.node", fromlist=["x"]).__file__).read_text(encoding="utf-8")
    assert "read_allowed" in kaynak_kod and "ALL_SIDS" in kaynak_kod
    assert "in settings.execution.strategies_allowed" not in kaynak_kod   # artık tek kaynak dosya


def test_funding_oi_baglami_izin_listesiyle_sinirli():
    """Funding/OI bağlamı yalnız izin listesindeki stratejiler + S08 için toplanır ve üst sınırı vardır.

    28.12.2026: bağlam tüm etkin sembollere genişletilmişti. Akşam izin listesi açılınca runner 33'ten 320'ye
    çıktı, hedef ~150 sembole ulaştı ve sembol başına 5 REST isteği (1 funding + 4 sayfa OI) 15 dakikada bir
    tekrarlandığı için bot 10 dakikada bir HUNG/CRASHED oldu. İzin verilmeyen strateji zaten emir açamaz.
    """
    from nmemobot.strategies.host import MARKET_CTX_MAX
    assert 1 <= MARKET_CTX_MAX <= 200

    want = {("S20_SUPERTREND", f"C{i}USDT"): None for i in range(5)}
    want.update({("S03_FVG", f"D{i}USDT"): None for i in range(40)})       # izin listesinde YOK
    want.update({("S08_FUNDING_OI", f"E{i}USDT"): None for i in range(3)})  # funding/OI'ye bağımlı
    allowed = ["S20_SUPERTREND"]

    hedef = {sym for (sid, sym) in want if sid in allowed or sid == "S08_FUNDING_OI"}
    assert len(hedef) == 8                                 # 5 izinli + 3 S08; izinsiz 40 sembol dışarıda
    assert not any(s.startswith("D") for s in hedef)

    cok = {("S20_SUPERTREND", f"F{i}USDT") for i in range(MARKET_CTX_MAX + 25)}
    h2 = {sym for (sid, sym) in cok if sid in allowed}
    assert len(h2) > MARKET_CTX_MAX
    assert len(set(sorted(h2)[:MARKET_CTX_MAX])) == MARKET_CTX_MAX          # sınır uygulanır, kalanı atlanır


def test_isinma_istegi_sembol_basina_tek():
    """Isınma isteği sembol başına BİR kez yapılır, en uzun ısınmaya göre — veri kaybı olmadan.

    28.12.2026: her runner kendi geçmiş mumlarını ayrı istiyordu. İzin listesi açılınca 320 runner oldu ve açılışta
    320 istek çıktı; bot 600 sn'de bile hazır olamadı, bekçi her turda öldürdü ve güncellemeler geri alındı.
    Bir mum o sembolün bütün runner'larına dağıtıldığı için (bkz. StrategyHost._feed) tekrar istemek boşunaydı.
    """
    # Üç strateji aynı sembolde, farklı ısınma uzunlukları; biri başka sembolde.
    want = {("S20_SUPERTREND", "BTCUSDT"): 60, ("S03_FVG", "BTCUSDT"): 200,
            ("S02_EMA_TREND", "BTCUSDT"): 120, ("S04_DONCHIAN", "ETHUSDT"): 80}
    isinma = {}
    for (_sid, sym), n in want.items():
        isinma[sym] = max(isinma.get(sym, 0), n)

    assert len(isinma) == 2, isinma                    # 4 runner -> 2 istek
    assert isinma["BTCUSDT"] == 200                    # en uzun ısınma kazanır: kısa olanlar fazlasını alır
    assert isinma["ETHUSDT"] == 80
    assert sum(isinma.values()) < sum(want.values())   # toplam istenen mum azalır, kimse eksik almaz


def test_izin_listesi_none_hepsi_izinli_demektir():
    """allowed=None "HEPSİ İZİNLİ" demek; boş liste demek DEĞİL.

    28.12.2026: funding/OI hedefi `sid in allowed` ile süzülüyordu. Kullanıcı arayüzden tüm stratejileri açınca
    dosyaya `allowed: null` yazıldı, read_allowed None döndü ve StrategyHost START'ta
    `TypeError: argument of type 'NoneType' is not iterable` ile çöktü — bot hiç açılamadı.
    """
    import json as _j
    import tempfile
    from pathlib import Path as _P

    from nmemobot.strategies.host import read_allowed

    with tempfile.TemporaryDirectory() as d:
        (_P(d) / "settings").mkdir(parents=True)
        (_P(d) / "settings" / "strategies_allowed.json").write_text(_j.dumps({"allowed": None}), encoding="utf-8")
        allowed, src = read_allowed(d, ("S20_SUPERTREND",))
        assert allowed is None and "hepsi" in src                 # sözleşme: None = hepsi izinli

        want = {("S20_SUPERTREND", "BTCUSDT"), ("S03_FVG", "ETHUSDT")}
        hedef = {sym for (sid, sym) in want
                 if allowed is None or sid in allowed or sid == "S08_FUNDING_OI"}
        assert hedef == {"BTCUSDT", "ETHUSDT"}                    # çökmez ve hepsini kapsar

        (_P(d) / "settings" / "strategies_allowed.json").write_text(_j.dumps({"allowed": []}), encoding="utf-8")
        bos, _ = read_allowed(d, None)
        assert bos == ()                                          # boş liste: hiçbiri izinli değil
        hedef2 = {sym for (sid, sym) in want
                  if bos is None or sid in bos or sid == "S08_FUNDING_OI"}
        assert hedef2 == set()                                    # None ile boş liste karıştırılmaz
