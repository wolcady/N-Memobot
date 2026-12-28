"""«Strateji X neden işlem açmadı?» hunisi: kayıtlardan sayım, uydurma yok (eski reports/signal_diag.py karşılığı)."""
from __future__ import annotations

import json

from nmemobot.reports.signal_funnel import ASAMALAR, huni


def _sayac(tmp_path, sayaclar):
    """funnel_counters.json: her DEĞERLENDİRME sayacı. signals.jsonl yalnız sinyalleri tuttuğu için ilk üç aşama bundan."""
    d = tmp_path / "strategy"
    d.mkdir(parents=True, exist_ok=True)
    (d / "funnel_counters.json").write_text(json.dumps({"_meta": {"since_ms": 1}, **sayaclar}, ensure_ascii=False),
                                            encoding="utf-8")


def _yaz(p, kayitlar):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kayitlar), encoding="utf-8")


def test_huni_asamalari_sirayla_daralir(tmp_path):
    """Her aşamanın girişi bir öncekinin çıkışıdır; ilk reddedilen yerde satır durur."""
    sig = []
    sig += [{"sid": "S20", "s": "BTCUSDT", "status": "WARMUP", "result": "NONE", "reason_codes": ["WARMUP"]}] * 3
    sig += [{"sid": "S20", "s": "BTCUSDT", "status": "DATA_INVALID", "result": "NONE",
             "reason_codes": ["ATR_DATA_MISSING"]}] * 2
    sig += [{"sid": "S20", "s": "BTCUSDT", "status": "EVALUATED", "result": "NONE", "reason_codes": ["NO_CROSS"]}] * 10
    sig += [{"sid": "S20", "s": "BTCUSDT", "status": "EVALUATED", "result": "LONG", "reason_codes": []}] * 5
    _yaz(tmp_path / "strategy" / "signals.jsonl", sig)
    _yaz(tmp_path / "strategy" / "coordinator.jsonl",
         [{"s": "BTCUSDT", "decision_status": "INTENT", "strategy_id": "S20"}] * 3 +
         [{"s": "BTCUSDT", "decision_status": "NO_DECISION", "strategy_id": None,
           "reason_codes": ["SCORE_MARGIN_BELOW_THRESHOLD"]}] * 2)
    _yaz(tmp_path / "ledger" / "trades_202612.jsonl",
         [{"t": "risk_decision", "strategy_id": "S20", "decision": "APPROVED"}] * 2 +
         [{"t": "risk_decision", "strategy_id": "S20", "decision": "REJECT", "reasons": ["MIN_QTY"]}] +
         [{"t": "position_opened", "strategy_id": "S20"}])

    _sayac(tmp_path, {"S20": {"degerlendirme": 20, "durum:DATA_INVALID": 2, "isinma": 3,
                              "sinyalsiz": 10, "neden:NO_CROSS": 10, "sinyal": 5}})

    r = huni(tmp_path)
    a = r["stratejiler"]["S20"]["asamalar"]
    # 20 değerlendirme -> 2 veri sorunu düşer -> 3 ısınma düşer -> 10 sinyalsiz düşer -> 5 ham sinyal
    assert [a[x]["giren"] for x in ASAMALAR[:4]] == [20, 18, 15, 5]
    assert a["degerlendirildi"]["reddedilen"] == 2 and a["isinma"]["reddedilen"] == 3
    assert a["ham_sinyal"]["gecen"] == 5 and a["ham_sinyal"]["gerekceler"]["NO_CROSS"] == 10
    assert a["degerlendirildi"]["gerekceler"]["DATA_INVALID"] == 2       # veri kodu ayrıca sayılır
    assert a["koordinator"]["gecen"] == 3 and a["risk"]["gecen"] == 2 and a["emir"]["gecen"] == 1
    assert a["risk"]["gerekceler"]["MIN_QTY"] == 1
    assert r["kaynaklar"] == {"sinyal": 20, "koordinator": 5, "defter": 4, "sayac": 1, "bozuk_satir": 0,
                             "sayac_penceresi": 1}


def test_eksik_kaynak_sifir_sayilmaz(tmp_path):
    """Kayıt yoksa oran None ve durum UNRATED: 'hiç işlem açmadı' ile 'ölçemedik' karıştırılmaz."""
    _yaz(tmp_path / "strategy" / "signals.jsonl",
         [{"sid": "S07", "s": "ETHUSDT", "status": "EVALUATED", "result": "LONG", "reason_codes": []}] * 4)
    _sayac(tmp_path, {"S07": {"degerlendirme": 4, "sinyal": 4}})
    r = huni(tmp_path)
    a = r["stratejiler"]["S07"]["asamalar"]
    assert a["ham_sinyal"]["oran"] == 1.0
    assert a["koordinator"]["durum"] == "UNRATED" and a["koordinator"]["neden"] == "KOORDINATOR_KAYDI_YOK"
    assert a["risk"]["durum"] == "UNRATED" and a["emir"]["oran"] is None
    assert "ölçülemedi" in r["stratejiler"]["S07"]["ozet"]

    bos = huni(tmp_path, sidler=["S99"])                                 # hiç kaydı olmayan strateji
    assert bos["stratejiler"]["S99"]["kayit"] == 0
    assert all(bos["stratejiler"]["S99"]["asamalar"][x]["neden"] == "DEGERLENDIRME_KAYDI_YOK" for x in ASAMALAR)


def test_istege_bagli_filtre_ham_sinyali_yutmaz(tmp_path):
    """Filtre sinyali NONE'a çevirse de ham sinyal sayılır; filtre hiç görülmediyse aşama UNRATED."""
    _yaz(tmp_path / "strategy" / "signals.jsonl",
         [{"sid": "S02", "s": "BTCUSDT", "status": "EVALUATED", "result": "NONE",
           "reason_codes": ["OPT_FILTER_BLOCKED:adx"]}] * 4 +
         [{"sid": "S02", "s": "BTCUSDT", "status": "EVALUATED", "result": "LONG", "reason_codes": []}] * 2 +
         [{"sid": "S05", "s": "BTCUSDT", "status": "EVALUATED", "result": "LONG", "reason_codes": []}] * 3)
    _sayac(tmp_path, {"S02": {"degerlendirme": 6, "filtre_kesti": 4, "sinyal": 2},
                      "S05": {"degerlendirme": 3, "sinyal": 3}})
    r = huni(tmp_path)
    a = r["stratejiler"]["S02"]["asamalar"]
    assert a["ham_sinyal"]["gecen"] == 6                                  # 4 filtrelenen de ham sinyaldi
    assert a["istege_bagli"]["gecen"] == 2 and a["istege_bagli"]["gerekceler"]["OPT_FILTER_BLOCKED:adx"] == 4
    assert r["stratejiler"]["S05"]["asamalar"]["istege_bagli"]["neden"] == "FILTRE_YOK"
    assert "NO_CROSS" not in r["bilinmeyen_kodlar"]                       # bu veri setinde yok
    assert r["bilinmeyen_kodlar"] == {}


def test_bozuk_satir_sayilir_ve_cokmez(tmp_path):
    """Bozuk jsonl satırı işi durdurmaz; kaç tane olduğu bildirilir."""
    p = tmp_path / "strategy" / "signals.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"sid": "S20", "status": "EVALUATED", "result": "LONG"}\nbozuk{\n\n', encoding="utf-8")
    _sayac(tmp_path, {"S20": {"degerlendirme": 1, "sinyal": 1}})
    r = huni(tmp_path)
    assert r["kaynaklar"]["bozuk_satir"] == 1 and r["kaynaklar"]["sinyal"] == 1
    assert r["stratejiler"]["S20"]["asamalar"]["ham_sinyal"]["gecen"] == 1
