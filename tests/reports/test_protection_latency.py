"""Koruma gecikmesi: giriş dolumundan aktif stopa. Eski bottaki yanlış ölçümün tekrarlanmadığı da kontrol edilir."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nmemobot.reports.protection_latency import ESIK_MS, olc

T0 = datetime(2026, 12, 28, 10, 0, 0, tzinfo=timezone.utc)


def _at(sn: float) -> str:
    return (T0 + timedelta(seconds=sn)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _defter(d: Path, kayitlar):
    (d / "ledger").mkdir(parents=True, exist_ok=True)
    (d / "ledger" / "trades_202612.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kayitlar), encoding="utf-8")


def test_gecikme_ilk_koruma_kabulunden_olculur(tmp_path):
    """Takip stopu güncellemeleri gecikmeyi büyütmez: ölçüm İLK koruma kabulüyle yapılır."""
    _defter(tmp_path, [
        {"t": "position_opened", "s": "BTCUSDT", "at": _at(0)},
        {"t": "protection_submitted", "s": "BTCUSDT", "at": _at(3.5)},
        {"t": "protection_active", "s": "BTCUSDT", "at": _at(4.2)},
        {"t": "stop_update", "s": "BTCUSDT", "at": _at(900)},          # takip stopu: ölçümü etkilememeli
        {"t": "position_opened", "s": "ETHUSDT", "at": _at(10)},
        {"t": "protection_active", "s": "ETHUSDT", "at": _at(14.5)},
    ])
    r = olc(tmp_path)
    assert r["durum"] == "OK" and r["olculen"] == 2 and r["eslesmeyen"] == 0
    assert r["medyan_s"] in (4.2, 4.5) and r["maks_s"] == 4.5          # 900 sn'lik güncelleme sayılmadı
    assert r["esigi_asan"] == 0 and r["esik_s"] == 60
    assert "ezmez" in r["kaynak"] and "gönderilmedi" in r["not"]


def test_esigi_asan_ve_korumasiz_kapanis_ayri_sayilir(tmp_path):
    """60 sn üstü ayrı sayılır; korumasız kapanış işletim olayıdır, strateji sonucu değildir."""
    _defter(tmp_path, [
        {"t": "position_opened", "s": "SOLUSDT", "at": _at(0)},
        {"t": "protection_active", "s": "SOLUSDT", "at": _at(75)},     # eşiği aşan
        {"t": "position_opened", "s": "XRPUSDT", "at": _at(100)},
        {"t": "protection_active", "s": "XRPUSDT", "at": _at(103)},
        {"t": "unprotected_close", "s": "DOGEUSDT", "at": _at(200)},
    ])
    r = olc(tmp_path)
    assert r["olculen"] == 2 and r["esigi_asan"] == 1 and r["maks_s"] == 75.0
    assert r["korumasiz_kapanis"] == 1 and "strateji sonucu sayılmaz" in r["korumasiz_not"]
    assert ESIK_MS == 60_000


def test_eslesmeyen_giris_sifir_sayilmaz(tmp_path):
    """Koruma kaydı olmayan giriş 'gecikme 0' sayılmaz; ölçülemeyen olarak bildirilir."""
    _defter(tmp_path, [
        {"t": "position_opened", "s": "BTCUSDT", "at": _at(0)},        # koruma kaydı yok
        {"t": "position_opened", "s": "ETHUSDT", "at": _at(5)},
        {"t": "protection_active", "s": "ETHUSDT", "at": _at(9)},
        {"t": "protection_active", "s": "BTCUSDT", "at": _at(-30)},    # girişten ÖNCE: eşleşmez
    ])
    r = olc(tmp_path)
    assert r["olculen"] == 1 and r["eslesmeyen"] == 1 and r["medyan_s"] == 4.0

    bos = olc(tmp_path / "yok")
    assert bos["durum"] == "UNRATED" and "ölçüm yeni eklendi" in bos["neden"]


def test_ilk_kayit_ezilmez_ve_akis_dusmez():
    """ExecutionCore: ilk koruma kaydı güncellemelerle ezilmez, hatası emir akışını düşürmez."""
    src = Path("nmemobot/execution/core.py").read_text(encoding="utf-8")
    i = src.index("def _protection_active")
    govde = src[i:i + 1700]
    assert "if sym in self._protect_active:" in govde and "return" in govde    # ilk kayıt korunur
    assert "except Exception" in govde and "aktiflik kaydı yazılamadı" in govde
    assert "is_reduce_only" in govde                                           # yalnız koruyucu emirler
    assert "self._protect_active.pop(sym, None)" in src                        # kapanışta sıfırlanır
