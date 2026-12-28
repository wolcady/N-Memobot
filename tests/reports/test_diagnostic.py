"""Tanı paketi: arındırılmış, salt okuma, eksik alan 'ölçülmedi' der ve sıfır sayılmaz."""
from __future__ import annotations

import json

from nmemobot.reports.diagnostic import OLCULMEDI, metin, topla


def test_eksik_olcumler_sifir_sayilmaz(tmp_path):
    """Rapor yoksa 'ölçülmedi' yazar ve eksikler listesine girer."""
    p = topla(tmp_path)
    assert p["n1_veri_kabulu"] == OLCULMEDI and p["n8_kabul"] == OLCULMEDI
    assert "N1 raporu" in p["eksikler"] and "N8 raporu" in p["eksikler"]
    assert "sıfır ya da başarı sayılmamalıdır" in p["eksik_notu"]
    assert p["son_hatalar"]["toplam_okunan"] == 0
    assert "otomatik gönderilmez" in p["not"]


def test_gizli_bilgi_pakete_girmez(tmp_path):
    """Raporda anahtar/token geçse bile paket arındırılır; anahtar dosyası hiç okunmaz, yalnız var/yok yazılır."""
    (tmp_path / "reports").mkdir(parents=True, exist_ok=True)
    (tmp_path / "reports" / "N1_rapor_28-12-2026.json").write_text(json.dumps({
        "overall": "GEÇTİ", "api_key": "ABC123SECRET", "detay": {"authorization": "Bearer XYZ"}}), encoding="utf-8")
    p = topla(tmp_path)
    metni = json.dumps(p, ensure_ascii=False)
    assert "ABC123SECRET" not in metni and "Bearer XYZ" not in metni
    assert p["n1_veri_kabulu"]["overall"] == "GEÇTİ"              # arındırma içeriği silmez, sırrı siler
    assert set(p["anahtar_dosyasi_var"]) == {"env", "config.local.yaml"}
    assert all(isinstance(v, bool) or v is None for v in p["anahtar_dosyasi_var"].values())


def test_son_hatalar_defterden_okunur(tmp_path):
    """Hata olayları defterden toplanır; pencere içi ayrı sayılır."""
    (tmp_path / "ledger").mkdir(parents=True, exist_ok=True)
    (tmp_path / "ledger" / "trades_202612.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"t": "order_rejected", "s": "BTCUSDT", "at_ms": 10, "reason": "MIN_NOTIONAL"},
        {"t": "position_closed", "s": "BTCUSDT", "at_ms": 20},          # hata değil: sayılmaz
        {"t": "unprotected_close", "s": "ETHUSDT", "at_ms": 30},
    ]), encoding="utf-8")
    p = topla(tmp_path)
    assert p["son_hatalar"]["toplam_okunan"] == 2
    assert {k["t"] for k in p["son_hatalar"]["kayitlar"]} == {"order_rejected", "unprotected_close"}
    assert p["son_hatalar"]["pencere_ici"] == 0                         # eski kayıtlar pencere dışında


def test_metin_kopyalanabilir(tmp_path):
    """Metin başlığı ölçülmeyenleri de söyler: paketi yapıştıran kişi neyin eksik olduğunu görür."""
    t = metin(topla(tmp_path))
    assert t.startswith("# N-Memobot tanı paketi")
    assert "ÖLÇÜLMEDİ:" in t and "N1 raporu" in t
    assert json.loads(t.split("\n\n", 1)[1])["sema"] == "tani_paketi-1"
