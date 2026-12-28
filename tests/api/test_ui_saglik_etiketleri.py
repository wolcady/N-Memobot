"""Arayüz sağlık etiketleri gerçeği söylemeli (haber ajanı + ortak veri havuzu).

28.12.2026, kullanıcı şikâyeti: "13/14 haber ama gecikme diyor" ve "ortak veri havuzu GECİKME".
İki ayrı kusur vardı:

1. haber-ajan: durum `sources_failing` dolu mu diye bakıyordu. (a) Actor hiç çalışmamışken bu alan null gelir,
   `(n.sources_failing||[]).length` 0 olur ve panel **ONLINE** yazardı — sahte iyimserlik, en tehlikelisi.
   (b) 14 kaynaktan biri düştüğünde, o kaynak ZORUNLU olmasa bile GECİKME yazardı. Oysa engine.quality() yalnız
   zorunlu kaynakları sayar ve durumu söyler (READY/DEGRADED/STALE/WARMING_UP/INVALID).
2. ortak-havuz: `(subs.total_streams||0)>0` — null (bilinmiyor) sıfır sayılıyordu, yani bot kapalıyken bile
   GECİKME. Akış yokken sebep de görünmüyordu (o akşam sebep Binance IP yasağıydı).

Ayrıca WARN'ın tek etiketi "GECİKME"ydi: kısmi kapsam, ısınma, akış yok ve gerçek gecikme aynı sözcükle
görünüyordu. Artık her düğüm kendi etiketini veriyor.
"""
import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parents[2] / "ui" / "index.html"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node yok")


def _eval_js(tmp_path) -> Path:
    """index.html'den kontrolRealEval'ı çıkarıp çağrılabilir bir modül yapar (kopya değil, gerçek kod)."""
    s = UI.read_text(encoding="utf-8")
    body = re.findall(r"<script>(.*?)</script>", s, re.S)[0]
    i = body.index("function kontrolRealEval")
    j = body.index("\nfunction ", i + 10)
    mod = tmp_path / "eval.js"
    mod.write_text(
        "function row(k,v){return {k:k,v:v};}\n"
        "function istDate(ms){return {date:'2026-12-28',hm:'23:30'};}\n"
        "function healthCheck(){return null;}\n"
        + body[i:j] + "\nmodule.exports={kontrolRealEval};\n", encoding="utf-8")
    return mod


def calistir(tmp_path, dugum: str, veri: dict) -> dict:
    mod = _eval_js(tmp_path)
    betik = tmp_path / "run.js"
    betik.write_text(textwrap.dedent(f"""
        const {{kontrolRealEval}} = require({json.dumps(str(mod))});
        const r = kontrolRealEval({json.dumps(dugum)}, {json.dumps(veri)});
        process.stdout.write(JSON.stringify({{state: r.state, label: r.label || null}}));
    """), encoding="utf-8")
    out = subprocess.run(["node", str(betik)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[:500]
    return json.loads(out.stdout)


SIMDI = 1_798_500_000_000        # testte Date.now() gerçek saat; göreli değerler aşağıda hesaplanır


def _news(**kw):
    d = {"actor_enabled": True, "sources_checked": 14, "sources_healthy": 14,
         "sources_failing": [], "quality": {"state": "READY", "reason_codes": []}}
    d.update(kw)
    return {"news": d}


# ----------------------------------------------------------------- haber ajanı
def test_haber_actor_hic_calismadiysa_online_demez(tmp_path):
    """EN ÖNEMLİSİ: eksik veri sıfır sayılmaz. Eskiden burada ONLINE yazıyordu."""
    r = calistir(tmp_path, "haber-ajan",
                 {"news": {"sources_checked": None, "sources_failing": None, "quality": None}})
    assert r["state"] == "UNKNOWN"
    assert r["label"] == "VERİ YOK"


def test_haber_actor_kapali(tmp_path):
    r = calistir(tmp_path, "haber-ajan", {"news": {"actor_enabled": False, "sources_checked": None}})
    assert r["state"] == "UNKNOWN" and r["label"] == "KAPALI"


def test_haber_kritik_olmayan_kaynak_dustu_ama_kapsam_tam(tmp_path):
    """Kullanıcının şikâyeti: 13/14 sağlıklıyken GECİKME yazıyordu. Kapsam READY ise ONLINE olmalı."""
    import time
    r = calistir(tmp_path, "haber-ajan",
                 _news(sources_healthy=13, sources_failing=["kritik_olmayan"],
                       last_successful_check_ms=int(time.time() * 1000) - 60_000))
    assert r["state"] == "OK"
    assert r["label"] is None          # ONLINE


def test_haber_zorunlu_kaynak_dustu_kismi_kapsam(tmp_path):
    import time
    r = calistir(tmp_path, "haber-ajan",
                 _news(sources_healthy=13, sources_failing=["binance_announcements"],
                       quality={"state": "DEGRADED", "reason_codes": ["PARTIAL_COVERAGE"]},
                       last_successful_check_ms=int(time.time() * 1000) - 60_000))
    assert r["state"] == "WARN"
    assert r["label"] == "KISMİ KAPSAM"     # 'GECİKME' değil: kapsam eksik, gecikme yok


def test_haber_isinma_ayri_etiket(tmp_path):
    import time
    r = calistir(tmp_path, "haber-ajan",
                 _news(quality={"state": "WARMING_UP", "reason_codes": ["NOT_YET_CHECKED"]},
                       last_successful_check_ms=int(time.time() * 1000)))
    assert (r["state"], r["label"]) == ("WARN", "ISINMA")


def test_haber_gercek_gecikme(tmp_path):
    """Kaynaklar sağlıklı ama uzun süredir kontrol yok: İŞTE bu gecikmedir."""
    import time
    r = calistir(tmp_path, "haber-ajan",
                 _news(last_successful_check_ms=int(time.time() * 1000) - 45 * 60_000))
    assert (r["state"], r["label"]) == ("WARN", "GECİKME")


@pytest.mark.parametrize("durum,beklenen", [("INVALID", "HATA"), ("STALE", "BAYAT")])
def test_haber_agir_durumlar_fail(tmp_path, durum, beklenen):
    import time
    r = calistir(tmp_path, "haber-ajan",
                 _news(quality={"state": durum, "reason_codes": []},
                       last_successful_check_ms=int(time.time() * 1000)))
    assert (r["state"], r["label"]) == ("FAIL", beklenen)


# ----------------------------------------------------- ortak veri havuzu
def test_havuz_bot_kapaliyken_gecikme_demez(tmp_path):
    """null = bilinmiyor, 0 değil. Eskiden bot kapalıyken GECİKME yazıyordu."""
    r = calistir(tmp_path, "ortak-havuz", {"pipeline": {"subscriptions": {"total_streams": None}}})
    assert r["state"] == "UNKNOWN" and r["label"] == "VERİ YOK"


def test_havuz_ip_yasagi_sebebi_gosterir(tmp_path):
    """28.12.2026 akşamı: akış yoktu, sebebi (IP yasağı) panelde hiç görünmüyordu."""
    r = calistir(tmp_path, "ortak-havuz",
                 {"pipeline": {"subscriptions": {"total_streams": None}},
                  "scan": {"limits": {"ban": {"kalan_s": 6557}, "weight": {"durum": "UNRATED"}}}})
    assert r["state"] == "FAIL" and r["label"] == "IP YASAĞI"


def test_havuz_calisiyor_ama_akis_yok(tmp_path):
    r = calistir(tmp_path, "ortak-havuz",
                 {"pipeline": {"subscriptions": {"total_streams": 0}}, "scan": {"limits": {}}})
    assert r["state"] == "WARN" and r["label"] == "AKIŞ YOK"


def test_havuz_normal(tmp_path):
    r = calistir(tmp_path, "ortak-havuz",
                 {"pipeline": {"subscriptions": {"total_streams": 700, "unique_streams": 700}},
                  "scan": {"limits": {"weight": {"durum": "RATED", "weight": 1200, "limit": 2400, "oran": 0.5}}}})
    assert r["state"] == "OK" and r["label"] is None
