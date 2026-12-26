"""REP-005: onay adayı + sapma (drift) kuralları, az örnek UNRATED, Telegram'a bir kez, UI ucu."""
import json
import time

from nmemobot.notify import service as NS
from nmemobot.reports import drift as DR
from tests.notify.test_notify import TOKEN, FakeBackend, FakeTg

NOW = int(time.time() * 1000)


class FakeApi:
    def __init__(self, nets, ref=None, pending=()):
        self.nets, self.ref, self.pending = nets, ref, list(pending)

    def tuning_status(self, q):
        lat = {"S20_SUPERTREND": {"created_utc": "2026-12-20", "baseline": {"metrics": self.ref}}} if self.ref else {}
        return {"latest": lat, "versions": {}, "pending": self.pending}

    def closed_trades(self):
        return [{"strategy_id": "S20_SUPERTREND", "exit_ms": NOW - (len(self.nets) - i) * 3600_000, "realized_usdt": n,
                 "risk_usdt": 5.0, "fees_usdt": 0.1} for i, n in enumerate(self.nets)]

    def _sset(self):
        return {"strategies": {"S20_SUPERTREND": {"active": True}, "S01_ALPHATREND": {"active": True}}}, None, None


def test_small_sample_unrated_but_streak_alerts():
    d = DR.compute(FakeApi([1, -1, -1, -1, -1, -1, -1]), NOW)
    s20 = next(r for r in d["strategies"] if r["strategy_id"] == "S20_SUPERTREND")
    assert s20["status"] == "DRIFT" and s20["codes"] == ["LOSS_STREAK"] and "az örnek" in s20["reason"]
    s01 = next(r for r in d["strategies"] if r["strategy_id"] == "S01_ALPHATREND")
    assert s01["status"] == "UNRATED" and s01["live"]["n"] == 0


def test_win_rate_pf_and_freq_drift():
    nets = [2, -1, -1, -1] * 6                                   # 24 işlem, isabet %25, PF 0.67
    ref = {"trades": 60, "days": 90, "win_rate": 0.55, "profit_factor_cost": 1.5}
    d = DR.compute(FakeApi(nets, ref, pending=[{"strategy_id": "S20_SUPERTREND", "version": 3, "holdout": {"metrics": {"net_return_pct": 4.2}}}]), NOW)
    codes = {a["code"] for a in d["alerts"]}
    assert {"WIN_RATE_DRIFT", "PF_DRIFT"} <= codes and "FREQ_DRIFT" not in codes   # 0.8/gün vs 0.67/gün
    assert d["candidates"][0]["version"] == 3 and d["candidates"][0]["oos_net_pct"] == 4.2
    ok = DR.compute(FakeApi([2, -1] * 12, ref), NOW)
    assert next(r for r in ok["strategies"] if r["strategy_id"] == "S20_SUPERTREND")["status"] == "OK"


def test_notify_quant_once_and_first_run_seeds(tmp_path):
    (tmp_path / "status").mkdir(parents=True)
    doc = {"at_ms": NOW, "alerts": [{"strategy_id": "S20", "code": "PF_DRIFT", "detail": "x", "ref_source": "r"}],
           "candidates": [{"strategy_id": "S20", "version": 2, "oos_net_pct": 1.0}]}
    (tmp_path / "status" / "drift.json").write_text(json.dumps(doc))
    tg = FakeTg()
    s = NS.NotifyService(tmp_path, transport=tg, backend=FakeBackend(), reason=None)
    s.save_token(TOKEN)
    s.update_settings({"chat_id": 42, "enabled": True})
    s.tick(sleep=lambda x: None)                                 # ilk tur: geçmiş gönderilmez
    assert tg.sent == []
    doc["alerts"].append({"strategy_id": "S20", "code": "LOSS_STREAK", "detail": "art arda 6 kayıp", "ref_source": None})
    (tmp_path / "status" / "drift.json").write_text(json.dumps(doc))
    for _ in range(2):
        NS.NotifyService(tmp_path, transport=tg, backend=FakeBackend(), reason=None).tick(sleep=lambda x: None)
    assert len(tg.sent) == 1 and "SAPMA" in tg.sent[0] and "LOSS_STREAK" in tg.sent[0]


def test_ui_drift_endpoint(tmp_path):
    from nmemobot.api.api import Api
    from ui_fixture import build
    build(tmp_path)
    c, d = Api(tmp_path, {"klines_fetch": False}).handle("GET", "/api/drift", {}, None, True, False)
    assert c == 200 and any(r["strategy_id"] == "S20_SUPERTREND" and r["status"] == "UNRATED" for r in d["strategies"])
