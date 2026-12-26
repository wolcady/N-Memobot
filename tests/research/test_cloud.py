"""N5-04 bulut backtest: şifreleme, plan/pencere, bulut işi (sahte indirme), bot senkronu (sahte GitHub), UI uçları."""
import csv
import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from nmemobot.research.cloud import crypto as K
from nmemobot.research.cloud import job as J
from nmemobot.research.cloud import sync as CS

DAY = 86_400_000


class FakeBackend:
    name = "TEST"

    def encrypt(self, data, env):
        return b"T" + bytes(x ^ 7 for x in data)

    def decrypt(self, data, env):
        return bytes(x ^ 7 for x in data[1:])


def test_crypto_roundtrip_and_tamper():
    k = K.new_key()
    blob = K.encrypt(k, b'{"a":1}')
    assert blob[:4] == b"NMC1" and K.decrypt(k, blob) == b'{"a":1}'
    with pytest.raises(K.CloudCryptoError):
        K.decrypt(k, blob[:-1] + bytes([blob[-1] ^ 1]))
    with pytest.raises(K.CloudCryptoError):
        K.decrypt(K.new_key(), blob)


def test_plan_window_and_inputs():
    assert J.validate_plan({"strategies": ["S20_SUPERTREND"]}, {"S20_SUPERTREND"}) == []
    assert J.validate_plan({"strategies": ["X"]}, {"S20_SUPERTREND"})
    assert J.validate_plan({"strategies": ["S20_SUPERTREND"], "window_days": 60, "oos_days": 90})
    w = J.window({"window_days": 365, "oos_days": 90}, datetime(2026, 12, 25, 15, tzinfo=timezone.utc))
    assert w == {"start": "2025-12-24", "oos": "2026-09-25", "end": "2026-12-24"}
    d = {"x": "ğüş" * 100}
    assert J.decode_inputs(J.encode_inputs(d)) == d


def _zip(name, rows, header=None):
    b = io.StringIO()
    w = csv.writer(b)
    if header:
        w.writerow(header)
    w.writerows(rows)
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr(name, b.getvalue())
    return z.getvalue()


def test_run_strategy_shifts_window_to_funding_and_encrypts(tmp_path, monkeypatch):
    from nmemobot.data import catalog as C
    monkeypatch.setattr(C, "import_klines", lambda *a, **k: {})
    fend = int(datetime(2026, 11, 30, 16, tzinfo=timezone.utc).timestamp() * 1000)

    def fake_hist(dest, syms, types, a, b, **kw):
        assert "fundingRate" in types and "klines:15m" in types
        for s in syms:
            d = Path(dest) / "data" / "futures" / "um" / "monthly" / "fundingRate" / s
            d.mkdir(parents=True)
            (d / f"{s}-fundingRate-2026-11.zip").write_bytes(_zip("f.csv", [[fend - 8 * 3_600_000, 8, 0.0001], [fend, 8, 0.0002]],
                                                                  ["calc_time", "funding_interval_hours", "last_funding_rate"]))
        return {"jobs": 2, "counts": {"OK": 2}, "stopped": None}
    seen = {}

    def fake_opt(spec, sid, oos, n_trials, risk_limits, timeout_s):
        seen.update(start=spec.start, end=spec.end, oos=oos, funding=spec.funding, n=n_trials, lim=risk_limits)
        return {"strategy": sid, "gates": {"status": "REJECTED", "checks": []}, "maturity": {"candidate": {"status": "UNRATED"}}}
    inputs = {"strategy_settings": {"strategies": {"S20_SUPERTREND": {"active": False, "symbols": ["BTCUSDT"], "params": {}}}},
              "risk_limits": None, "exchange_info": {"symbols": [{"symbol": "BTCUSDT", "filters": []}]}}
    key = K.new_key()
    r = J.run_strategy("S20_SUPERTREND", {"strategies": ["S20_SUPERTREND"], "window_days": 120, "oos_days": 30,
                                          "n_trials": 5}, inputs, str(tmp_path / "out"), key, work=str(tmp_path / "w"),
                       history_run=fake_hist, optimize_fn=fake_opt, today=datetime(2026, 12, 25, tzinfo=timezone.utc))
    assert seen["end"] == "2026-11-29" and seen["n"] == 5                    # funding kapsamına çekildi
    assert seen["funding"]["BTCUSDT"][-1] == (fend, 0.0002)
    doc = json.loads(K.decrypt(key, (tmp_path / "out" / "S20_SUPERTREND.json.enc").read_bytes()))
    assert doc["cloud"]["window"]["end"] == "2026-11-29" and doc["cloud"]["window_requested"]["end"] == "2026-12-24"
    assert r["gates"] == "REJECTED"
    with pytest.raises(SystemExit):                                          # anahtarsız sonuç yazılmaz
        J.run_strategy("S20_SUPERTREND", {"strategies": ["S20_SUPERTREND"], "window_days": 120, "oos_days": 30},
                       inputs, str(tmp_path / "out2"), None, work=str(tmp_path / "w2"), history_run=fake_hist,
                       optimize_fn=fake_opt, today=datetime(2026, 12, 25, tzinfo=timezone.utc))
    assert not (tmp_path / "out2" / "S20_SUPERTREND.json.enc").exists()


def _fake_github(key, res):
    blob = K.encrypt(key, json.dumps(res).encode())
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("S20_SUPERTREND.json.enc", blob)
    calls = []

    def http(url, headers=None, timeout=60, follow_without_auth=False):
        calls.append((url, dict(headers or {})))
        if "/workflows/" in url:
            return 200, {}, json.dumps({"workflow_runs": [{"id": 11, "status": "completed", "html_url": "u", "event": "schedule"},
                                                          {"id": 12, "status": "in_progress"}]}).encode()
        if url.endswith("/runs/11/artifacts"):
            return 200, {}, json.dumps({"artifacts": [{"name": "nm-opt-S20_SUPERTREND", "expired": False,
                                                       "archive_download_url": "https://dl/11"}]}).encode()
        if url == "https://dl/11":
            assert follow_without_auth
            return 200, {}, z.getvalue()
        return 404, {}, b"{}"
    return http, calls


def test_sync_imports_decrypts_and_feeds_tuner(tmp_path):
    (tmp_path / "settings").mkdir()
    (tmp_path / "settings" / "strategy_settings.json").write_text(json.dumps({"strategies": {"S20_SUPERTREND": {"params": {}}}}))
    key = K.new_key()
    res = {"strategy": "S20_SUPERTREND", "created_utc": "2026-12-26T01:30:00Z", "n_completed": 5, "n_trials": 5,
           "gates": {"status": "PASSED", "reasons": [], "checks": [],
                     "candidate": {"params": {"atr_period": 14}, "baseline_params": {}, "diff": {"atr_period": [10, 14]}}},
           "maturity": {"candidate": {"status": "UNRATED"}}}
    http, calls = _fake_github(key, res)
    cs = CS.CloudSync(tmp_path, http=http, backend=FakeBackend(), reason=None)
    cs._put_secrets(token="ghp_" + "a" * 30, key=key)
    out = cs.sync_once()
    assert out["imported"] == [{"run_id": 11, "strategy": "S20_SUPERTREND", "gates": "PASSED", "version": 1}]
    assert (tmp_path / "tuning" / "latest_S20_SUPERTREND.json").exists()
    assert json.loads((tmp_path / "tuning" / "versions.json").read_text())["S20_SUPERTREND"][0]["live"] == "PENDING"
    assert CS.CloudSync(tmp_path, http=http, backend=FakeBackend(), reason=None).sync_once()["imported"] == []  # tekrar yok
    st = cs.status_view()
    assert st["token_stored"] and "a" * 8 not in json.dumps(st) and st["key_stored"]


def test_push_plan_sets_variables_and_rejects_bad(tmp_path):
    sent = []

    def send(method, url, headers=None, body=None, timeout=30):
        sent.append((method, url, body))
        return (404 if method == "PATCH" else 201), {}, b""
    cs = CS.CloudSync(tmp_path, send=send, backend=FakeBackend(), reason=None)
    assert cs.push_plan({"strategies": ["S20_SUPERTREND"]}, {})[0] == 409            # token yok
    cs._put_secrets(token="ghp_" + "b" * 30)
    assert cs.push_plan({"strategies": ["NOPE"]}, {})[0] == 400
    code, r = cs.push_plan({"strategies": ["S20_SUPERTREND"], "window_days": 200, "oos_days": 40, "n_trials": 20},
                           {"strategy_settings": {}, "risk_limits": None, "exchange_info": {"symbols": []}})
    assert code == 200 and r["ok"]
    names = [b["name"] for m, u, b in sent if m == "POST"]
    assert names == ["NM_PLAN", "NM_INPUTS"]
    assert J.decode_inputs(next(b["value"] for m, u, b in sent if m == "POST" and b["name"] == "NM_INPUTS"))["risk_limits"] is None


def test_ui_cloud_endpoints_local_only(tmp_path):
    from nmemobot.api.api import Api
    api = Api(tmp_path, {"cloud_backend": FakeBackend(), "secrets_dir": str(tmp_path / "secrets")})
    code, st = api.handle("GET", "/api/cloud/status", {}, None, True, False)
    assert code == 200 and st["token_stored"] is False
    assert api.handle("POST", "/api/cloud/token", {}, {"token": "ghp_" + "c" * 30}, False, True)[0] == 403
    code, st = api.handle("POST", "/api/cloud/token", {}, {"token": "ghp_" + "c" * 30}, True, False)
    assert code == 200 and st["token_stored"] and "c" * 8 not in json.dumps(st)
    assert api.handle("POST", "/api/cloud/key", {}, {"action": "generate"}, False, True)[0] == 403
    code, k = api.handle("POST", "/api/cloud/key", {}, {"action": "generate"}, True, False)
    assert code == 200 and k["secret_name"] == "NMEMOBOT_RESULT_KEY"
    assert api.handle("POST", "/api/cloud/key", {}, {"action": "generate"}, True, False)[0] == 409
    assert api.handle("POST", "/api/cloud/plan", {}, {"strategies": ["S20_SUPERTREND"]}, True, False)[0] == 400
    audit = (tmp_path / "ui" / "audit.jsonl").read_text()
    assert "c" * 8 not in audit and k["key"] not in audit                       # gizli bilgi kayda girmez
