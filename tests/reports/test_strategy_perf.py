"""Strateji performans kartı: ayar sürümleri ayrı gruplanır, örneklem altında HAZIR denmez, sayı uydurulmaz."""
from __future__ import annotations

import json

from nmemobot.reports.strategy_perf import MIN_ORNEKLEM, SURUM_BILINMIYOR, kartlar


def _kararlar(d, kayitlar):
    (d / "decisions").mkdir(parents=True, exist_ok=True)
    (d / "decisions" / "kararlar_202612.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kayitlar), encoding="utf-8")


def _tr(ms, net, risk=10.0, sym="BTCUSDT", sid="S20"):
    return {"strategy_id": sid, "symbol": sym, "entry_ms": ms, "realized_usdt": net, "risk_usdt": risk}


def test_ayar_surumleri_ayri_gruplanir(tmp_path):
    """Eski ayarın zararı yeni ayarın kârıyla gizlenmez: her sürüm kendi grubu."""
    eski = [_tr(1_000_000 + i * 1000, -5.0) for i in range(25)]        # v1: 25 işlem, hepsi zarar
    yeni = [_tr(2_000_000 + i * 1000, 8.0) for i in range(25)]         # v2: 25 işlem, hepsi kâr
    _kararlar(tmp_path, [{"symbol": "BTCUSDT", "at_ms": t["entry_ms"], "config_version": "v1"} for t in eski] +
                        [{"symbol": "BTCUSDT", "at_ms": t["entry_ms"], "config_version": "v2"} for t in yeni])

    k = kartlar(tmp_path, eski + yeni)["stratejiler"]["S20"]
    assert k["surum_sayisi"] == 2 and set(k["surumler"]) == {"v1", "v2"}
    assert k["surumler"]["v1"]["net_usdt"] == -125.0 and k["surumler"]["v1"]["hazir"] is True
    assert k["surumler"]["v2"]["net_usdt"] == 200.0
    assert k["toplam"]["net_usdt"] == 75.0                            # toplamda kârlı görünür...
    assert k["surumler"]["v1"]["hit_pct"] == 0.0                      # ...ama v1 tamamen zararda
    assert "sürüm gruplarına bakılmalı" in k["toplam"]["not"]


def test_orneklem_altinda_hazir_denmez(tmp_path):
    """20 işlemin altında sonuç HAZIR sayılmaz; kaç işlem gerektiği yazar."""
    az = [_tr(1_000 + i, 3.0) for i in range(7)]
    _kararlar(tmp_path, [{"symbol": "BTCUSDT", "at_ms": t["entry_ms"], "config_version": "v1"} for t in az])
    g = kartlar(tmp_path, az)["stratejiler"]["S20"]["surumler"]["v1"]
    assert g["n"] == 7 and g["hazir"] is False and g["gereken_islem"] == MIN_ORNEKLEM - 7
    assert g["small_sample"] is True


def test_surumu_bilinmeyen_islemler_karistirilmaz(tmp_path):
    """Karar kaydı olmayan (28.12 öncesi) işlemler ayrı grupta kalır."""
    bilinen = [_tr(5_000 + i, 2.0) for i in range(3)]
    eski = [_tr(90_000 + i, -1.0) for i in range(4)]                  # karar kaydı yok
    _kararlar(tmp_path, [{"symbol": "BTCUSDT", "at_ms": t["entry_ms"], "config_version": "v9"} for t in bilinen])
    k = kartlar(tmp_path, bilinen + eski)["stratejiler"]["S20"]
    assert set(k["surumler"]) == {"v9", SURUM_BILINMIYOR}
    assert k["surumler"]["v9"]["n"] == 3 and k["surumler"][SURUM_BILINMIYOR]["n"] == 4
    assert "karıştırılmadı" in k["surumler"][SURUM_BILINMIYOR]["not"]
    assert k["surumler"]["v9"]["not"] is None


def test_riski_bilinmeyen_islem_ortalamaya_girmez(tmp_path):
    """Kapanmamış ya da riski olmayan işlem ayrı sayılır, ortalamayı bozmaz."""
    iyi = [_tr(1_000 + i, 4.0) for i in range(5)]
    bozuk = [{"strategy_id": "S20", "symbol": "BTCUSDT", "entry_ms": 2_000, "realized_usdt": None, "risk_usdt": 10.0},
             {"strategy_id": "S20", "symbol": "BTCUSDT", "entry_ms": 2_001, "realized_usdt": 5.0, "risk_usdt": None}]
    k = kartlar(tmp_path, iyi + bozuk)["stratejiler"]["S20"]
    assert k["islem"] == 7 and k["puanlanabilir"] == 5 and k["disarida_birakilan"] == 2
    assert "ortalamaya girmez" in k["disarida_neden"]
    assert k["toplam"]["net_usdt"] == 20.0                            # bozuk işlemler toplamda yok


def test_puan_scoring_modulunden_gelir(tmp_path):
    """Puan coordinator/scoring'den okunur; ikinci puanlama motoru yok. Puanlanan çift yoksa UNRATED."""
    tr = [_tr(1_000 + i, 2.0) for i in range(3)]
    skorlar = {"S20|BTCUSDT": {"status": "RATED", "score": 71.5},
               "S20|ETHUSDT": {"status": "UNRATED", "score": None},
               "S04|BTCUSDT": {"status": "RATED", "score": 90.0}}
    k = kartlar(tmp_path, tr, skorlar=skorlar)["stratejiler"]["S20"]
    assert k["puan"]["durum"] == "OK" and k["puan"]["rated_cift"] == 1 and k["puan"]["toplam_cift"] == 2
    assert k["puan"]["en_iyi"] == ("S20|BTCUSDT", 71.5)
    assert "olasılığı DEĞİL" in k["puan"]["kaynak"]
    assert kartlar(tmp_path, tr)["stratejiler"]["S20"]["puan"]["durum"] == "UNRATED"


def test_koken_ve_karisik_takip_stopu(tmp_path):
    """Kohort fikri: sürümü nereden bildiğimiz yazılır ve grup içinde takip stopu değiştiyse uyarılır (7/9)."""
    from nmemobot.reports.strategy_perf import KOKEN_BILINMIYOR, KOKEN_DONDURULMUS, KOKEN_KURTARILDI

    dondurulmus = [_tr(10_000 + i, 2.0) for i in range(3)]
    kurtarilan = [{**_tr(50_000 + i, 1.0), "config_version": "v7"} for i in range(2)]   # defterden
    bilinmeyen = [_tr(90_000 + i, -1.0) for i in range(2)]                              # hiçbir yerde yok
    _kararlar(tmp_path, [{"symbol": "BTCUSDT", "at_ms": t["entry_ms"], "config_version": "v7"}
                         for t in dondurulmus])
    # aynı gruptaki işlemlerde farklı takip stopu ayarı
    (tmp_path / "ledger").mkdir(parents=True, exist_ok=True)
    (tmp_path / "ledger" / "trades_202612.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"t": "trail_start", "s": "BTCUSDT", "at_ms": 10_000,
         "params": {"enabled": True, "activation_r": 0.5, "atr_mult": 1.0, "atr_period": 14, "atr_timeframe": "15m"}},
        {"t": "trail_start", "s": "BTCUSDT", "at_ms": 10_001,
         "params": {"enabled": True, "activation_r": 1.0, "atr_mult": 1.5, "atr_period": 14, "atr_timeframe": "15m"}},
    ]), encoding="utf-8")

    k = kartlar(tmp_path, dondurulmus + kurtarilan + bilinmeyen)["stratejiler"]["S20"]
    v7 = k["surumler"]["v7"]
    assert v7["koken"] == {KOKEN_DONDURULMUS: 3, KOKEN_KURTARILDI: 2}   # ikisi de aynı sürüme yazıldı
    assert v7["takip_stopu"] == "KARISIK" and "tek bir ayarın sonucu değildir" in v7["takip_stopu_not"]
    assert k["surumler"][SURUM_BILINMIYOR]["koken"] == {KOKEN_BILINMIYOR: 2}
    assert k["surumler"][SURUM_BILINMIYOR]["takip_stopu"] == "KAYIT_YOK"
