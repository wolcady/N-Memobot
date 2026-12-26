"""N5-05 sürüm geçmişi + canlıya al (tuner) ve N5-06 tarihsel evren üyeliği."""
import io
import json
import zipfile
from pathlib import Path

from nmemobot.data import universe_hist as U
from nmemobot.research.optimize.tuner import Tuner

DAY = U.DAY
T0 = 1_735_689_600_000           # 2025-01-01


def _res(status="PASSED", params=None, maturity="UNRATED"):
    return {"strategy": "S20_SUPERTREND", "created_utc": f"2026-12-25T00:00:0{1 if params else 0}Z",
            "n_completed": 10, "n_trials": 10, "window": {"start": "2025-01-01"},
            "gates": {"status": status, "reasons": [], "checks": [{"name": "dsr", "ok": True}],
                      "candidate": {"params": params or {"atr_period": 14, "multiplier": 3.0},
                                    "baseline_params": {"atr_period": 10, "multiplier": 3.0},
                                    "diff": {"atr_period": [10, 14]}, "holdout": {"metrics": {"net_return_pct": 2.0}}}},
            "maturity": {"candidate": {"status": maturity, "checks": []}}}


def _settings(tmp_path):
    sd = Path(tmp_path) / "settings"
    sd.mkdir(parents=True)
    (sd / "strategy_settings.json").write_text(json.dumps({"version": 3, "strategies": {
        "S20_SUPERTREND": {"active": True, "symbols": ["BTCUSDT"], "params": {"atr_period": 10, "multiplier": 3.0}}}}))
    return sd


def test_tuner_version_pending_then_user_approves(tmp_path):
    sd = _settings(tmp_path)
    tu = Tuner(tmp_path)
    rec = tu.process(_res())
    assert rec["version"] == 1 and tu.pending()[0]["live"] == "PENDING"
    assert json.loads((sd / "strategy_settings.json").read_text())["strategies"]["S20_SUPERTREND"]["params"]["atr_period"] == 10
    assert tu.process(_res())["version"] == 1                               # aynı koşu iki kez işlenmez
    assert tu.approve("S20_SUPERTREND", 1)[0] == 400                        # confirm zorunlu
    code, body = tu.approve("S20_SUPERTREND", 1, confirm=True)
    assert code == 200 and body["warning"]                                  # olgunluk geçmedi: açık uyarı
    ss = json.loads((sd / "strategy_settings.json").read_text())
    assert ss["strategies"]["S20_SUPERTREND"]["params"]["atr_period"] == 14 and ss["version"] == 4
    hist = [json.loads(x) for x in (sd / "strategy_settings_history.jsonl").read_text().splitlines()]
    assert hist[-1]["changes"]["params"]["atr_period"] == [10, 14]
    assert Tuner(tmp_path).history_view()["live_version"]["S20_SUPERTREND"] == 1   # kalıcı


def test_tuner_reject_supersede_and_rollback(tmp_path):
    sd = _settings(tmp_path)
    tu = Tuner(tmp_path)
    tu.process(_res())
    tu.process(_res(params={"atr_period": 12, "multiplier": 2.5}))
    vs = tu.versions["S20_SUPERTREND"]
    assert [v["live"] for v in vs] == ["SUPERSEDED", "PENDING"]
    assert tu.process({**_res("REJECTED"), "created_utc": "x"})["version"] is None
    tu.approve("S20_SUPERTREND", 2, confirm=True)
    code, _ = tu.rollback("S20_SUPERTREND", 0, confirm=True)
    assert code == 200
    assert json.loads((sd / "strategy_settings.json").read_text())["strategies"]["S20_SUPERTREND"]["params"]["atr_period"] == 10
    assert tu.reject("S20_SUPERTREND", 2, confirm=True)[0] == 409


def _snap(t, members):
    return json.dumps({"fetched_at_ms": t, "members": members}) + "\n"


def test_membership_live_first_then_hist_never_today(tmp_path):
    (Path(tmp_path) / "data" / U.LIVE_DIR).mkdir(parents=True)
    (Path(tmp_path) / "data" / U.LIVE_DIR / "2025-01-10.jsonl").write_text(_snap(T0 + 10 * DAY, ["BTCUSDT", "LIVEUSDT"]))
    (Path(tmp_path) / "arch" / U.HIST_DIR).mkdir(parents=True)
    (Path(tmp_path) / "arch" / U.HIST_DIR / "2025-01.jsonl").write_text(
        _snap(T0 + DAY, ["BTCUSDT", "OLDUSDT"]) + _snap(T0 + 3 * DAY, ["BTCUSDT", "OLD2USDT"]))
    m = U.Membership(str(Path(tmp_path) / "data"), str(Path(tmp_path) / "arch"))
    assert m.on(T0) is None                                                  # arşiv öncesi: yok (bugünkü liste değil)
    assert m.on(T0 + 2 * DAY)["members"] == ["BTCUSDT", "OLDUSDT"]
    assert m.on(T0 + 4 * DAY)["source"] == "BINANCE_PUBLIC_1D"
    assert m.on(T0 + 8 * DAY) is None                                        # 3 günden eski kurulum boşluğu
    assert m.on(T0 + 11 * DAY)["source"] == "LIVE_ARCHIVE"
    cov = m.coverage(T0, T0 + 12 * DAY, ["BTCUSDT", "OLDUSDT"])
    assert cov["status"] == "PARTIAL" and cov["symbols_not_members_days"]["OLDUSDT"] > 0
    fn = m.members_fn()
    assert fn(T0) is None and "OLDUSDT" in fn(T0 + 2 * DAY)


def _zip(rows):
    csv = "".join(",".join(str(x) for x in r) + "\n" for r in rows)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", csv)
    return b.getvalue()


def test_rebuild_includes_delisted_and_no_lookahead(tmp_path):
    dest = Path(tmp_path) / "bp"
    vols = {"BTCUSDT": [900, 900, 900], "ETHUSDT": [800, 800, 800], "DEADUSDT": [700, 0, 0], "NEWUSDT": [0, 50, 990]}
    for s, vs in vols.items():
        rows = [(T0 + i * DAY, 1, 1, 1, 1, 1, T0 + (i + 1) * DAY - 1, v, 1, 0, 0, 0) for i, v in enumerate(vs) if v]
        d = dest / "data" / "futures" / "um" / "monthly" / "klines" / s / "1d"
        d.mkdir(parents=True)
        (d / f"{s}-1d-2025-01.zip").write_bytes(_zip(rows))
    by = U.daily_volumes(str(dest), list(vols))
    snaps = U.rebuild(by, size=3, hysteresis=0)
    assert snaps[0]["fetched_at_ms"] == T0 + DAY                             # gün kapanışında bilinir
    assert "DEADUSDT" in snaps[0]["members"]                                 # listeden çıkmış coin dahil
    assert "NEWUSDT" in snaps[-1]["members"] and "DEADUSDT" not in snaps[-1]["members"]
    assert U.write_hist(str(Path(tmp_path) / "arch"), snaps) == len(snaps)
    assert U.Membership(None, str(Path(tmp_path) / "arch")).on(T0 + DAY + 1)["members"] == snaps[0]["members"]


def test_list_symbols_parses_s3_and_paginates():
    p1 = (b'<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
          b'<IsTruncated>true</IsTruncated><NextMarker>m1</NextMarker>'
          b'<CommonPrefixes><Prefix>data/futures/um/monthly/klines/BTCUSDT/</Prefix></CommonPrefixes>'
          b'<CommonPrefixes><Prefix>data/futures/um/monthly/klines/BTCUSDT_240628/</Prefix></CommonPrefixes>'
          b'</ListBucketResult>')
    p2 = (b'<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
          b'<IsTruncated>false</IsTruncated>'
          b'<CommonPrefixes><Prefix>data/futures/um/monthly/klines/LUNAUSDT/</Prefix></CommonPrefixes>'
          b'<CommonPrefixes><Prefix>data/futures/um/monthly/klines/ETHBUSD/</Prefix></CommonPrefixes>'
          b'</ListBucketResult>')
    calls = []

    def fetch(u):
        calls.append(u)
        return 200, {}, p2 if "marker=m1" in u else p1
    assert U.list_symbols(fetch) == ["BTCUSDT", "LUNAUSDT"] and len(calls) == 2
