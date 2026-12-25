"""RISK genişletilmiş politika (risk/policy_ext.py): ayar dosyası, dönem kilitleri, VaR/ES, korelasyon — saf kurallar."""
import math
import random
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from nmemobot.risk import policy_ext as P

TZ = ZoneInfo("Europe/Istanbul")


def ms(*a):
    return int(datetime(*a, tzinfo=TZ).timestamp() * 1000)


def test_defaults_off_and_save_history_direction(tmp_path):
    f = tmp_path / "risk_policy.json"
    s, meta, err = P.read(f)
    assert err is None and s["mode"] == "OFF" and s["weekly_loss_limit_pct"] is None      # yeni özellik KAPALI
    r = P.save(f, {"mode": "SHADOW", "weekly_loss_limit_pct": 4}, by="KULLANICI:ui")
    assert {c["field"]: c["direction"] for c in r["changes"]} == {"mode": "CHANGE", "weekly_loss_limit_pct": "DECREASE"}
    r = P.save(f, {"weekly_loss_limit_pct": 6}, by="KULLANICI:ui")                        # yukarı da ayarlanır
    assert r["changes"][0]["direction"] == "INCREASE"
    r = P.save(f, {"weekly_loss_limit_pct": None}, by="KULLANICI:ui")                     # kapatmak = gevşetmek
    assert r["changes"][0]["direction"] == "INCREASE"
    s, meta, err = P.read(f)
    assert err is None and meta["version"] == 3 and len(meta["history"]) == 3
    with pytest.raises(P.PolicyError):
        P.save(f, {"var_limit_pct": 5, "es_limit_pct": 3}, by="x")                         # ES >= VaR
    with pytest.raises(P.PolicyError):
        P.save(f, {"mode": "AÇIK"}, by="x")
    with pytest.raises(P.PolicyError):
        P.save(f, {"bilinmeyen": 1}, by="x")
    f.write_text("{bozuk")
    assert P.read(f)[2] is not None                                                        # bozuk dosya: hata (çekirdek girişi durdurur)


def test_weekly_monthly_locks_reset_only_at_period_change(tmp_path):
    st = P.PolicyState(tmp_path / "ps.json")
    s = {**P.DEFAULTS, "weekly_loss_limit_pct": 3.0, "monthly_loss_limit_pct": 5.0}
    t0 = ms(2026, 12, 21, 10)                       # Pazartesi
    st.update(10000, t0, s)
    assert st.week_start == 10000 and st.month_start == 10000 and st.locks(t0) == []
    st.update(9650, t0 + 3_600_000, s)              # -%3,5 haftalık
    assert "WEEKLY_LOSS_LIMIT" in st.locks(t0 + 3_600_000)
    assert st.weekly_lock["until_ms"] == ms(2026, 12, 28)
    st.update(10100, t0 + 7_200_000, s)             # toparlanma kilidi kaldırmaz
    assert "WEEKLY_LOSS_LIMIT" in st.locks(t0 + 7_200_000)
    st2 = P.PolicyState(tmp_path / "ps.json")       # yeniden başlatmada kalıcı
    assert st2.weekly_lock is not None
    t1 = ms(2026, 12, 28, 0, 1)                     # yeni hafta
    st2.update(10100, t1, s)
    assert st2.locks(t1) == [] and st2.week_start == 10100
    st2.update(9590, t1 + 1000, s)                  # ay başı 10000 -> -%4,1 (aylık sınır 5 değil), hafta -%5
    assert st2.locks(t1 + 1000) == ["WEEKLY_LOSS_LIMIT"]
    st3 = P.PolicyState(tmp_path / "yok.json")
    st3.update(None, t0, s)                         # özsermaye bilinmiyor: başlangıç uydurulmaz
    assert st3.week_start is None and st3.losses(None)["weekly_loss_pct"] is None


def _series(n, seed, base=None, beta=1.0, noise=0.002):
    rnd = random.Random(seed)
    c, out = 100.0, []
    for i in range(n):
        r = beta * (base[i] if base else 0.0) + rnd.gauss(0, noise)
        c *= math.exp(r)
        out.append((1_700_000_000_000 + i * 900_000, c))
    return out


def test_var_es_and_correlation():
    v, e = P.var_es(list(range(-50, 50)), 0.9)
    assert v == 41 and e == 45.5
    rnd = random.Random(1)
    base = [rnd.gauss(0, 0.004) for _ in range(800)]
    a = _series(800, 2, base, 1.0, 0.001)
    b = _series(800, 3, base, 1.0, 0.001)            # a ile yüksek korelasyon
    c = _series(800, 4, None, 0.0, 0.004)            # bağımsız
    rets = {"A": P.log_returns(a), "B": P.log_returns(b), "C": P.log_returns(c), "Y": P.log_returns(a[:50])}
    pr = P.portfolio_risk([("A", 1, 1000.0)], rets, 0.95, 7, 10000)
    assert pr["status"] == "OK" and pr["es_pct"] >= pr["var_pct"] > 0
    hedged = P.portfolio_risk([("A", 1, 1000.0), ("B", -1, 1000.0)], rets, 0.95, 7, 10000)
    assert hedged["var_pct"] < pr["var_pct"]          # korelasyonlu ters pozisyon riski azaltır
    assert P.portfolio_risk([("Y", 1, 1000.0)], rets, 0.95, 7, 10000)["status"] == "UNRATED"   # eksik veri sıfır değil
    c1 = P.correlated(("A", 1), [("B", 1), ("C", 1), ("Y", 1)], rets, 0.8, 7)
    assert [h["symbol"] for h in c1["hits"]] == ["B"] and c1["unrated"] == ["Y"]
    assert P.correlated(("A", 1), [("B", -1)], rets, 0.8, 7)["hits"] == []     # ters yön = korunma, engel değil


def test_check_modes_off_shadow_on(tmp_path):
    rnd = random.Random(5)
    base = [rnd.gauss(0, 0.004) for _ in range(800)]
    rets = {"A": P.log_returns(_series(800, 2, base, 1.0, 0.001)), "B": P.log_returns(_series(800, 3, base, 1.0, 0.001))}
    st = P.PolicyState(tmp_path / "ps.json")
    pos = [{"symbol": "B", "side": 1, "notional": 3000.0}]
    cand = {"symbol": "A", "side": 1, "notional": 3000.0}
    s = {**P.DEFAULTS, "corr_threshold": 0.8, "es_limit_pct": 0.5}
    off = P.check(candidate=cand, positions=pos, rets=rets, equity=10000, s=s, state=st, now_ms=1)
    assert off["would_block"] == [] and off["block"] == []
    sh = P.check(candidate=cand, positions=pos, rets=rets, equity=10000, s={**s, "mode": "SHADOW"}, state=st, now_ms=1)
    assert "CORRELATION_LIMIT" in sh["would_block"] and "ES_LIMIT" in sh["would_block"] and sh["block"] == []
    on = P.check(candidate=cand, positions=pos, rets=rets, equity=10000, s={**s, "mode": "ON"}, state=st, now_ms=1)
    assert on["block"] == on["would_block"]
    ok = P.check(candidate={"symbol": "A", "side": 1, "notional": 100.0}, positions=[], rets=rets, equity=10000,
                 s={**s, "mode": "ON", "es_limit_pct": 50}, state=st, now_ms=1)
    assert ok["block"] == []
