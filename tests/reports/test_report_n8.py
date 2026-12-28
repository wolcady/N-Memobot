"""N8: açma ön kontrolü + kesintisiz Demo kabul raporu (salt okunur; veri yoksa geçti sayılmaz)."""
import json
import time
from datetime import datetime, timezone

from nmemobot.reports import report_n8 as R
from nmemobot.core.settings import DEFAULT_CONFIG, load_settings


def _settings(tmp_path, extra=""):
    local = tmp_path / "local.yaml"
    local.write_text(f"paths: {{data_dir: '{(tmp_path / 'data').as_posix()}'}}\n" + extra, encoding="utf-8")
    return load_settings(DEFAULT_CONFIG, local, root=tmp_path)


def _w(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj), encoding="utf-8")


def test_preflight_empty_not_ready_and_never_writes(tmp_path):
    s = _settings(tmp_path, "orders: {enabled: false}\n")
    r = R.preflight(s)
    assert r["ready"] is False
    names = {x["name"]: x["state"] for x in r["items"]}
    assert names["Demo ROUND_TRIP"] == R.NODATA and names["Yürütme durumu taze"] == R.FAIL
    assert names["Emir yolu (orders.enabled)"] == R.FAIL               # emir yolu kapalı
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
    assert r["acceptance"]["kesinti testleri (N8-02)"] == R.NODATA and r["overall"] == "EKSİK (kesinti testleri)"
    for t in R.OUTAGE_TESTS:
        _w(d / "reports" / f"n8_kesinti_{t}_20261227T000000Z.json", {"complete": True, "overall": R.PASS})
    r = R.build(d, 7, now, n1={"overall": "GEÇTİ"})
    assert r["overall"] == R.PASS and r["strategies"]["S20_SUPERTREND"]["n"] == 1
    _led(d, [{"at": iso(t0), "t": "limits"}, {"at": iso(now - 60_000), "t": "unprotected_close", "s": "X"}])
    _w(d / "bekci_state.json", {"events": [{"kind": "CRASHED", "at_ms": now - 1000, "code": 1}]})
    r = R.build(d, 7, now, n1=None)
    assert r["acceptance"]["korumasız pozisyon 0"] == R.FAIL and r["acceptance"]["bekçi çökme/yeniden başlatma 0"] == R.FAIL
    assert r["acceptance"]["N1 veri kabulü korunuyor"] == R.NODATA and r["overall"] == R.FAIL
    _led(d, [{"at": iso(now - 86_400_000), "t": "limits"}])
    assert R.build(d, 7, now, n1={"overall": "GEÇTİ"})["overall"] == "YETERSİZ SÜRE"


def _met(d, recs):
    f = d / "metrics" / "n1_20261227.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")


def miso(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_outage_measurement(tmp_path):
    d = tmp_path
    a = int(datetime(2026, 12, 27, 7, 0, tzinfo=timezone.utc).timestamp() * 1000)
    b = a + 600_000                                                    # 10 dk kesinti
    late = b + 3_600_000
    assert R.outage(d, "KT-1", a, b, late)["overall"] == R.NODATA     # veri yok -> geçti değil
    mins = [{"t": "min", "at": miso(a - 120_000 + i * 60_000), "shard": s, "pending_gaps": 0} for i in range(2) for s in (0, 1)]
    mins += [{"t": "min", "at": miso(b + 90_000 + i * 60_000), "shard": s, "pending_gaps": 0} for i in range(30) for s in (0, 1)]
    ev = [{"t": "event", "kind": "gap", "at": miso(b + 95_000), "s": "BTCUSDT", "tf": "1m", "missing": 10},
          {"t": "event", "kind": "gap_filled", "at": miso(b + 200_000), "s": "BTCUSDT", "tf": "1m"}]
    _met(d, mins + ev)
    _w(d / "status" / "execution.json", {"started_ms": a - 86_400_000, "positions": [{"symbol": "BTCUSDT", "protected": True}]})
    r = R.outage(d, "KT-1", a, b, late)
    assert r["recover_s"] == 90.0 and r["unresolved_gaps"] == [] and r["overall"] == R.PASS, r["acceptance"]
    assert R.outage(d, "KT-1", a, b, b + 120_000)["overall"] == "BEKLİYOR"       # gözlem penceresi sürüyor
    k2 = R.outage(d, "KT-2", a, b, late)                                         # bot eski başlangıçlı -> kendiliğinden başlamadı
    assert k2["acceptance"]["bot kendiliğinden başladı"] == R.FAIL and k2["overall"] == R.FAIL
    _met(d, mins + ev[:1])                                                       # boşluk doldurulmadı
    assert R.outage(d, "KT-1", a, b, late)["acceptance"]["çözülmemiş mum boşluğu 0"] == R.FAIL
    _met(d, mins + ev)
    _led(d, [{"at": iso(b + 30_000), "t": "external_position", "s": "X"}])
    assert R.outage(d, "KT-3", a, b, late)["acceptance"]["korumasız / mutabakat hatası 0"] == R.FAIL
    assert R.parse_local("2026-12-27 10:00") == a                                # İstanbul = UTC+3
    nb = int(datetime.now(timezone.utc).timestamp() * 1000)                     # pencere şimdi bitti: yerleşme süresi sürüyor
    rep, p = R.outage_run(d, "KT-1", nb - 600_000, nb)                           # (sabit tarih kullanılırsa test o gün gelince düşüyordu)
    assert p.exists() and not rep["complete"] and R.outage_summary(d)["KT-1"] == R.NODATA   # tamamlanmamış sayılmaz


def test_koruma_gecikmesi_kabule_olculdugunde_girer(tmp_path):
    """Koruma gecikmesi ölçümü 28.12'de eklendi: ölçülemezse kabulü düşürmez, ölçülürse ölçüt olur."""
    import nmemobot.reports.report_n8 as R
    d = tmp_path
    now = int(datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc).timestamp() * 1000)
    t0 = now - 7 * 86_400_000
    _led(d, [{"at": iso(t0), "t": "limits"}])
    r = R.build(d, 7, now, n1={"overall": "GEÇTİ"})
    assert "koruma gecikmesi < 60 sn" not in r["acceptance"]          # ölçüm yok: ölçüt eklenmez
    assert r["koruma_gecikmesi"]["durum"] == "UNRATED"

    _led(d, [{"at": iso(t0), "t": "limits"},
             {"at": iso(now - 600_000), "t": "position_opened", "s": "BTCUSDT"},
             {"at": iso(now - 600_000 + 4200), "t": "protection_active", "s": "BTCUSDT"}])
    r = R.build(d, 7, now, n1={"overall": "GEÇTİ"})
    assert r["acceptance"]["koruma gecikmesi < 60 sn"] == R.PASS
    assert r["koruma_gecikmesi"]["medyan_s"] == 4.2

    _led(d, [{"at": iso(t0), "t": "limits"},
             {"at": iso(now - 600_000), "t": "position_opened", "s": "ETHUSDT"},
             {"at": iso(now - 600_000 + 75_000), "t": "protection_active", "s": "ETHUSDT"}])
    r = R.build(d, 7, now, n1={"overall": "GEÇTİ"})
    assert r["acceptance"]["koruma gecikmesi < 60 sn"] == R.FAIL and r["koruma_gecikmesi"]["esigi_asan"] == 1
