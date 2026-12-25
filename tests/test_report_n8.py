"""N8: açma ön kontrolü + kesintisiz Demo kabul raporu (salt okunur; veri yoksa geçti sayılmaz)."""
import json
import time
from datetime import datetime, timezone

from nmemobot import report_n8 as R
from nmemobot.settings import DEFAULT_CONFIG, load_settings


def _settings(tmp_path, extra=""):
    local = tmp_path / "local.yaml"
    local.write_text(f"paths: {{data_dir: '{(tmp_path / 'data').as_posix()}'}}\n" + extra, encoding="utf-8")
    return load_settings(DEFAULT_CONFIG, local, root=tmp_path)


def _w(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj), encoding="utf-8")


def test_preflight_empty_not_ready_and_never_writes(tmp_path):
    s = _settings(tmp_path)
    r = R.preflight(s)
    assert r["ready"] is False
    names = {x["name"]: x["state"] for x in r["items"]}
    assert names["Demo ROUND_TRIP"] == R.NODATA and names["Yürütme durumu taze"] == R.FAIL
    assert names["Emir yolu (orders.enabled)"] == R.FAIL               # config varsayılanı kapalı
    assert not (tmp_path / "data" / "settings").exists()                # salt okunur: ayar dosyası üretmez


def test_preflight_ready_path(tmp_path):
    allowed = ", ".join(R.roster())
    s = _settings(tmp_path, f"orders: {{enabled: true, execution: {{strategies_allowed: [{allowed}]}}}}\n")
    d = tmp_path / "data"
    _w(d / "ledger" / "tests_done.json", {"RT-001": {"result": "PASS"}})
    _w(d / "reports" / "n1_rapor_20261226T000000Z.json", {"overall": "GEÇTİ"})
    _w(d / "status" / "execution.json", {"positions": [{"symbol": "BTCUSDT", "own": True, "protected": True}]})
    _w(d / "status" / "feed.json", {})
    r = R.preflight(s)
    names = {x["name"]: x["state"] for x in r["items"]}
    assert names["İzin listesi tüm stratejiler"] == R.PASS and names["Korumasız pozisyon yok"] == R.PASS
    assert r["ready"] is True, r["blocking"]
    _w(d / "status" / "execution.json", {"positions": [{"symbol": "XUSDT", "own": True, "protected": False}]})
    (d / "control").mkdir(parents=True)
    (d / "control" / "kill.flag").write_text("{}")
    r = R.preflight(s)
    assert {"Korumasız pozisyon yok", "Kill switch"} <= set(r["blocking"])


def _led(d, recs):
    f = d / "ledger" / f"trades_{datetime.now(timezone.utc):%Y%m}.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def test_acceptance_report(tmp_path):
    d = tmp_path
    assert R.build(d, 7)["overall"] == R.NODATA                        # veri yok -> geçti değil
    now = int(time.time() * 1000)
    t0 = now - 7 * 86_400_000 + 60_000
    _led(d, [{"at": iso(t0), "t": "limits"},
             {"at": iso(now - 3_600_000), "t": "entry_submitted", "s": "BTCUSDT"},
             {"at": iso(now - 1_800_000), "t": "position_closed", "why": "INITIAL_STOP", "net": -2.5, "src": "S20_SUPERTREND"}])
    r = R.build(d, 7, now, n1={"overall": "GEÇTİ"})
    assert r["overall"] == R.PASS and r["strategies"]["S20_SUPERTREND"]["n"] == 1
    _led(d, [{"at": iso(t0), "t": "limits"}, {"at": iso(now - 60_000), "t": "unprotected_close", "s": "X"}])
    _w(d / "bekci_state.json", {"events": [{"kind": "CRASHED", "at_ms": now - 1000, "code": 1}]})
    r = R.build(d, 7, now, n1=None)
    assert r["acceptance"]["korumasız pozisyon 0"] == R.FAIL and r["acceptance"]["bekçi çökme/yeniden başlatma 0"] == R.FAIL
    assert r["acceptance"]["N1 veri kabulü korunuyor"] == R.NODATA and r["overall"] == R.FAIL
    _led(d, [{"at": iso(now - 86_400_000), "t": "limits"}])
    assert R.build(d, 7, now, n1={"overall": "GEÇTİ"})["overall"] == "YETERSİZ SÜRE"
