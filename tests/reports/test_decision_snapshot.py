"""İşlem Karar Açıklaması: karar anı bir kez dondurulur, sonradan değişmez, olasılık uydurulmaz."""
from __future__ import annotations

import json

from nmemobot.reports.decision_snapshot import SEMA, build, content_hash, ozet, read, verify, write


def _kayitlar(d, sinyaller, kararlar=()):
    (d / "strategy").mkdir(parents=True, exist_ok=True)
    (d / "strategy" / "signals.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in sinyaller), encoding="utf-8")
    if kararlar:
        (d / "strategy" / "coordinator.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kararlar), encoding="utf-8")


def test_karar_ani_rakip_stratejileri_de_dondurur(tmp_path):
    """Asıl değer: aynı barda sinyal üreten RAKİPLER sonradan kurtarılamaz, burada donar."""
    bar = 1_700_000_000_000
    _kayitlar(tmp_path,
              [{"sid": "S20_SUPERTREND", "s": "BTCUSDT", "bar_open_ms": bar, "status": "EVALUATED", "result": "LONG",
                "conditions": ["supertrend flip"], "reason_codes": ["ST_FLIP_UP"], "plan": {"stop": 99.0}},
               {"sid": "S02_EMA_TREND", "s": "BTCUSDT", "bar_open_ms": bar, "status": "EVALUATED", "result": "LONG",
                "reason_codes": ["EMA_CROSS"], "timeframe": "15m"},
               {"sid": "S07_SQUEEZE", "s": "BTCUSDT", "bar_open_ms": bar, "status": "EVALUATED", "result": "NONE",
                "reason_codes": ["NO_SQUEEZE"]},
               {"sid": "S02_EMA_TREND", "s": "ETHUSDT", "bar_open_ms": bar, "status": "EVALUATED", "result": "SHORT"}],
              [{"s": "BTCUSDT", "decision_status": "INTENT", "strategy_id": "S20_SUPERTREND",
                "reason_codes": ["SCORE_MARGIN_OK"], "conflicting_strategy_ids": ["S02_EMA_TREND"]}])

    k = build(tmp_path, symbol="BTCUSDT", side="LONG", source="S20_SUPERTREND", at_ms=bar + 900_000,
              bar_open_ms=bar,
              plan={"ref_price": 100.0, "stop": 99.0, "target": 103.0, "qty": 0.5, "timeframe": "15m"},
              risk={"decision": "APPROVED", "reasons": [], "qty": 0.5, "binding": "RISK_PER_TRADE",
                    "planned_risk_usdt": 25.0, "equity": 5000.0},
              news={"gate": "SHADOW", "effective": None})

    assert k["sema"] == SEMA and k["karar"]["strateji"] == "S20_SUPERTREND"
    assert set(k["rakip_stratejiler"]) == {"S02_EMA_TREND"}          # sinyal üreten rakip; NONE olan sayılmaz
    assert k["rakip_stratejiler"]["S02_EMA_TREND"]["result"] == "LONG"
    assert k["strateji_sonucu"]["reason_codes"] == ["ST_FLIP_UP"]
    assert k["koordinator"]["conflicting_strategy_ids"] == ["S02_EMA_TREND"]
    assert k["olasilik"]["durum"] == "NOT_CALIBRATED"                # yüzde uydurulmaz
    assert "değiştirilemez" in k["not"] and verify(k)

    s = ozet(k)
    assert "S20_SUPERTREND LONG" in s and "planlanan risk 25.0 USDT" in s
    assert "bağlayıcı sınır RISK_PER_TRADE" in s and "S02_EMA_TREND" in s


def test_eksik_kayit_uydurulmaz(tmp_path):
    """Strateji ya da koordinatör kaydı yoksa alan KAYIT_YOK der; sayı icat edilmez."""
    k = build(tmp_path, symbol="SOLUSDT", side="SHORT", source="S04_DONCHIAN", at_ms=1_700_000_000_000,
              plan={"ref_price": 20.0, "stop": 21.0, "target": None, "qty": 3.0, "timeframe": "1h"})
    assert k["strateji_sonucu"]["durum"] == "KAYIT_YOK" and k["koordinator"]["durum"] == "KAYIT_YOK"
    assert k["risk"] == {"durum": "KAYIT_YOK"} and k["rakip_stratejiler"] == {}
    assert "sinyal üretmedi" in k["rakip_not"]
    assert "hedef yok" in ozet(k)


def test_bir_kez_yazilir_ve_degisiklik_anlasilir(tmp_path):
    """Yalnız ekleme: aynı karar iki kez yazılmaz. Bir alan sonradan değişirse hash tutmaz."""
    bar = 1_700_000_000_000
    k = build(tmp_path, symbol="BTCUSDT", side="LONG", source="S20_SUPERTREND", at_ms=bar,
              plan={"ref_price": 100.0, "stop": 99.0, "target": None, "qty": 1.0, "timeframe": "15m"})
    f = write(tmp_path, k)
    assert f.parent.name == "decisions"          # işlem defterine karışmaz (ledger/ yalnız olay kaydıdır)
    assert f and f.exists() and f.name == "kararlar_202311.jsonl"
    write(tmp_path, k)
    assert len(f.read_text(encoding="utf-8").strip().splitlines()) == 1

    bulunan = read(tmp_path, symbol="BTCUSDT", entry_ms=bar + 2000)      # tolerans içinde
    assert bulunan and bulunan["content_hash"] == k["content_hash"] and verify(bulunan)
    assert read(tmp_path, symbol="BTCUSDT", entry_ms=bar + 60_000) is None   # tolerans dışı: uydurma eşleşme yok
    assert read(tmp_path, symbol="ETHUSDT", entry_ms=bar) is None

    bozuk = {**bulunan, "plan": {**bulunan["plan"], "stop": 1.0}}        # sonradan değiştirilmiş kayıt
    assert not verify(bozuk) and content_hash(bozuk) != bulunan["content_hash"]


def test_karar_kaydi_emri_dusuremez():
    """ExecutionCore'da karar kaydı hata verse de akış sürer (gösterim içindir)."""
    from pathlib import Path
    src = Path("nmemobot/execution/core.py").read_text(encoding="utf-8")
    i = src.index("def _karar_yaz")
    govde = src[i:i + 1400]
    assert "except Exception" in govde and "karar kaydı yazılamadı" in govde
    assert src.index("self._karar_yaz(sym, event, init_stop)") < src.index("self._start_trail(sym, iid, self._trail_pos(event), init_stop)")
    # emir yolunda dosya okunmaz: bağlam yalnız belleğe yazılır
    j = src.index("self._karar_baglam[it.symbol]")
    assert "signals.jsonl" not in src[j:j + 900] and "open(" not in src[j:j + 900]
