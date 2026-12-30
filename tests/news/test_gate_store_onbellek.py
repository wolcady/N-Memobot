"""Kapı: state.json mtime değişmedikçe yeniden parse edilmez.

30.12.2026 — ÖLÇÜLEN. `NewsGate.check()` her giriş denetiminde `news/state.json`'ı baştan parse ediyordu.
O gün dosya **5,2 MB** olmuştu (30 günlük olay saklama, sürüm geçmişiyle birlikte); ölçümde tek parse ~7 ms,
bar kapanışında 35 sembol × 2 yön = 70 denetim ~0,5 sn ediyor. Karar gecikmesi kabulü P95 < 3 sn olduğu için
bu küçük bir pay değil ve dosya büyüdükçe büyüyor. Kapı AYARI için mtime önbelleği zaten vardı (`_reload`),
durum dosyası için yoktu.

Dosya 5,2 MB'a çıkınca ayrıca aynaya da kopyalanmaz oldu (ayna tek dosya sınırı 4 MB) — teşhis sırasında
6 saat eski bir kopya okunduğu için yanlış yola sapıldı. Bu test boyut sorununu çözmüyor, yalnız her
denetimde yeniden parse edilmesini engelliyor.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from nmemobot.news.gate import NewsGate


def _kur(tmp_path: Path, mode: str = "ON") -> NewsGate:
    (tmp_path / "settings").mkdir(parents=True, exist_ok=True)
    (tmp_path / "news").mkdir(parents=True, exist_ok=True)
    (tmp_path / "settings" / "news_gate.json").write_text(json.dumps({"mode": mode}), encoding="utf-8")
    return NewsGate(tmp_path)


def _durum_yaz(tmp_path: Path, at_ms: int) -> Path:
    p = tmp_path / "news" / "state.json"
    p.write_text(json.dumps({"at_ms": at_ms, "events": {}, "coverage": {}}), encoding="utf-8")
    return p


def test_ayni_dosya_bir_kez_parse_edilir(tmp_path: Path, monkeypatch):
    """ASIL KUSUR: her denetimde yeniden parse ediliyordu."""
    g = _kur(tmp_path)
    _durum_yaz(tmp_path, 1)
    sayac = {"n": 0}
    gercek = type(g)._store_oku

    import nmemobot.news.gate as G
    asil_load = G.NewsStore.load
    monkeypatch.setattr(G.NewsStore, "load", classmethod(
        lambda cls, p: (sayac.__setitem__("n", sayac["n"] + 1), asil_load.__func__(cls, p))[1]))

    for _ in range(20):
        g.check("BTCUSDT", "LONG", 1_798_000_000_000)
    assert sayac["n"] == 1, f"20 denetimde {sayac['n']} kez parse edildi; bir kez olmalıydı"
    assert gercek is type(g)._store_oku


def test_dosya_degisince_yeniden_okunur(tmp_path: Path):
    """Önbellek bayatlamamalı: ajan yeni durum yazınca kapı onu görmeli."""
    g = _kur(tmp_path)
    p = _durum_yaz(tmp_path, 1)
    g.check("BTCUSDT", "LONG", 1_798_000_000_000)
    ilk = g._store

    os.utime(p, ns=(2_000_000_000 * 10**9, 2_000_000_000 * 10**9))   # mtime değişti
    _durum_yaz(tmp_path, 2)
    g.check("BTCUSDT", "LONG", 1_798_000_000_000)
    assert g._store is not ilk, "dosya değiştiği hâlde eski önbellek kullanıldı"


def test_dosya_yoksa_none_ve_cokmez(tmp_path: Path):
    """Dosya yoksa kapsam UNKNOWN olur (ON'da WAIT) — çökme değil."""
    g = _kur(tmp_path)
    assert g._store_oku() is None
    r = g.check("BTCUSDT", "LONG", 1_798_000_000_000)
    assert r["gate"] == "ON"


def test_dosya_sonradan_silinirse_onbellek_birakilir(tmp_path: Path):
    g = _kur(tmp_path)
    p = _durum_yaz(tmp_path, 1)
    g.check("BTCUSDT", "LONG", 1_798_000_000_000)
    assert g._store is not None
    p.unlink()
    assert g._store_oku() is None
    assert g._store_mt is None, "silinen dosyanın mtime'ı önbellekte kalmamalı"


@pytest.mark.parametrize("ham", ["[1,2]", "{bozuk", '"metin"'])
def test_bozuk_dosya_fail_closed(tmp_path: Path, ham: str):
    """Bozuk durum dosyası çökme üretmez; store None olur, kapsam UNKNOWN sayılır ve ON'da giriş engellenir.
    Güvenli yön bu: okunamayan haber durumunda işleme girilmez."""
    g = _kur(tmp_path)
    (tmp_path / "news" / "state.json").write_text(ham, encoding="utf-8")
    assert g._store_oku() is None
    r = g.check("BTCUSDT", "LONG", 1_798_000_000_000)
    assert r["gate"] == "ON" and r["effective"], "bozuk durumda ON girişi engellemeliydi"


def test_off_modda_durum_hic_okunmaz(tmp_path: Path, monkeypatch):
    """OFF'ta kapı hiç değerlendirmiyor; dosyayı parse etmesi de gereksiz."""
    g = _kur(tmp_path, mode="OFF")
    _durum_yaz(tmp_path, 1)
    import nmemobot.news.gate as G
    monkeypatch.setattr(G.NewsStore, "load", classmethod(
        lambda cls, p: (_ for _ in ()).throw(AssertionError("OFF'ta okunmamalıydı"))))
    assert g.check("BTCUSDT", "LONG", 1_798_000_000_000)["gate"] == "OFF"
