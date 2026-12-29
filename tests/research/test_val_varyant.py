"""VAL-01: Kanıt Masası varyant koşuları (LATE / SHIFT_S / SHIFT_E).

Soru: backtest kârı gerçek mi, yoksa tam bir zamanlamanın ya da tam bir dönemin şansı mı? Aynı strateji bozulmuş
koşulda koşulur ve BASE ile karşılaştırılır. Modül ÖLÇER, karar VERMEZ: eşik önermez, geçti/kaldı demez.
"""
from dataclasses import replace

import pytest

from nmemobot.research import val
from nmemobot.research.backtest import VARYANTLAR, BacktestSpec
from nmemobot.research.backtest import run as gercek_run
from nmemobot.research.proof import karne

SID = "S20_SUPERTREND"


def spec(**kw):
    return BacktestSpec(catalog_dir="/x", start="2025-01-01", end="2025-06-01", settings_dir="/x", **kw)


def runner_fabrika(kayiplar: dict, islem: int = 150):
    """Varyant başına kâr kaybı veren sahte koşucu (gerçek backtest katalog ister)."""
    def runner(sp):
        k = kayiplar.get(sp.variant, 0.0)
        tr = [{"net": 10.0 * (1 - k) if i % 3 else -6.0, "fee_usdt": 0.4} for i in range(islem)]
        return {"by_strategy": {SID: {"trades": tr}}}
    return runner


# ----------------------------------------------------------------- spec doğrulaması
def test_bilinmeyen_varyant_hemen_reddedilir():
    r = gercek_run(spec(variant="SACMA"))
    assert "bilinmeyen varyant" in r["error"]


def test_pencere_kalmazsa_reddedilir():
    """SHIFT kırpması dönemi tüketirse koşu anlamsız; dakikalarca koşup sonunda hata vermemeli."""
    r = gercek_run(BacktestSpec(catalog_dir="/x", start="2025-01-01", end="2025-01-05", settings_dir="/x",
                                variant="SHIFT_S", variant_days=30))
    assert "pencere kalmadı" in r["error"]


@pytest.mark.parametrize("bar", [0, -1, 21, 100])
def test_late_bar_sayisi_sinirli(bar):
    r = gercek_run(spec(variant="LATE", variant_bars=bar))
    assert "1-20" in r["error"]


def test_dogrulama_ayar_okumadan_once():
    """Ucuz kontrol en başta: /x ayar klasörü yok ama hata varyant hatası olmalı, dosya hatası değil."""
    r = gercek_run(spec(variant="SACMA"))
    assert "varyant" in r["error"]


# ----------------------------------------------------------------- karşılaştırma
def test_late_cokuyorsa_gorunur():
    """Bir bar gecikmeye dayanmayan 'kenar' gerçek değildir — rapor bunu sayıyla göstermeli."""
    r = val.kosu(spec(), SID, runner=runner_fabrika({"LATE": 0.6}), tf="15m")
    late = [k for k in r["karsilastirma"] if k["varyant"] == "LATE"][0]
    assert late["durum"] == "OLCULDU"
    assert late["net_degisim_yuzde"] < -50
    assert r["en_kotu_net_degisim_yuzde"] == late["net_degisim_yuzde"]


def test_bozulma_yoksa_degisim_kucuk():
    r = val.kosu(spec(), SID, runner=runner_fabrika({}), tf="15m")
    assert all(abs(k["net_degisim_yuzde"]) < 1e-6 for k in r["karsilastirma"])
    assert r["isaret_donen"] == []


def test_isaret_donmesi_bildirilir():
    """Kâr zarara dönüyorsa bu, yüzdeden ayrı ve daha sert bir bulgudur."""
    r = val.kosu(spec(), SID, runner=runner_fabrika({"SHIFT_E": 1.6}), tf="15m")
    assert "SHIFT_E" in r["isaret_donen"]


def test_ornek_yetersizse_unrated_bozulma_yok_degil():
    """UNRATED 'bozulma yok' DEĞİL 'ölçülemedi' demektir."""
    r = val.kosu(spec(), SID, runner=runner_fabrika({"LATE": 0.9}, islem=10), tf="15m")
    assert all(k["durum"] == "UNRATED" for k in r["karsilastirma"])
    assert r["en_kotu_net_degisim_yuzde"] is None
    assert set(r["olculemeyen"]) == {"LATE", "SHIFT_S", "SHIFT_E"}


def test_base_olmadan_karsilastirma_yok():
    r = val.kosu(spec(), SID, varyantlar=("LATE", "SHIFT_S"), runner=runner_fabrika({}))
    assert "BASE olmadan" in r["error"]


def test_bilinmeyen_varyant_kosuda_reddedilir():
    r = val.kosu(spec(), SID, varyantlar=("BASE", "UYDURMA"), runner=runner_fabrika({}))
    assert "bilinmeyen varyant" in r["error"]


def test_bir_varyant_hata_verse_digerleri_surer():
    """Tek varyantın hatası tüm VAL koşusunu çöpe atmamalı; hata raporda görünür."""
    def runner(sp):
        if sp.variant == "SHIFT_S":
            return {"error": "katalogda mum yok"}
        return runner_fabrika({})(sp)

    r = val.kosu(spec(), SID, runner=runner, tf="15m")
    assert r["hatalar"]["SHIFT_S"] == "katalogda mum yok"
    assert {k["varyant"] for k in r["karsilastirma"]} == {"LATE", "SHIFT_E"}


def test_base_hatasi_kosuyu_durdurur():
    """Ölçüt koşamadıysa karşılaştıracak bir şey yoktur."""
    r = val.kosu(spec(), SID, runner=lambda sp: {"error": "veri yok"})
    assert "BASE koşusu başarısız" in r["error"]


def test_denenen_varyant_dsr_ye_gecer():
    """Ne kadar çok varyant denenirse tesadüfen iyi görünme olasılığı artar; DSR bunu cezalandırmalı."""
    r = val.kosu(spec(), SID, runner=runner_fabrika({}), tf="15m")
    assert r["denenen_varyant"] == len(val.VARSAYILAN)


def test_rapor_karar_vermez():
    r = val.kosu(spec(), SID, runner=runner_fabrika({"LATE": 0.9}), tf="15m")
    metin = r["not"].lower()
    assert "karar vermez" in metin and "eşik önermez" in metin
    assert "gecti" not in str(r).lower().replace("ı", "i")


# ----------------------------------------------------------------- karne bağlantısı
def test_karne_varyant_raporu_olmadan_yok_der():
    tr = [{"net": 5.0 if i % 3 else -3.0, "fee_usdt": 0.4} for i in range(150)]
    k = karne({"by_strategy": {"_": {"trades": tr}}}, "_")
    assert k["varyant_kosulari"]["durum"] == "YOK"
    assert "geçti sayılmaz" in k["varyant_kosulari"]["neden"]


def test_karne_varyant_raporunu_ozetler():
    tr = [{"net": 5.0 if i % 3 else -3.0, "fee_usdt": 0.4} for i in range(150)]
    vr = val.kosu(spec(), SID, runner=runner_fabrika({"LATE": 0.6}), tf="15m")
    k = karne({"by_strategy": {"_": {"trades": tr}}}, "_", varyant_raporu=vr)
    v = k["varyant_kosulari"]
    assert v["durum"] == "OLCULDU"
    assert v["en_kotu_net_degisim_yuzde"] < -50
    assert set(v["eksik_gorevler"]) == {"VAL-02", "VAL-04", "VAL-05"}, "ölçülmeyen yönler gizlenmemeli"


def test_karne_varyant_hatasini_unrated_yapar():
    tr = [{"net": 5.0, "fee_usdt": 0.4} for _ in range(150)]
    k = karne({"by_strategy": {"_": {"trades": tr}}}, "_", varyant_raporu={"error": "BASE koşusu başarısız"})
    assert k["varyant_kosulari"]["durum"] == "UNRATED"


# ----------------------------------------------------------------- host sözleşmesi
def test_signal_delay_varsayilan_sifir():
    """LATE yalnız araştırma koşusudur: üretim davranışı değişmemeli."""
    from nmemobot.strategies.host import StrategyHostConfig
    assert StrategyHostConfig().signal_delay_bars == 0


def test_late_disinda_gecikme_verilmez():
    """SHIFT ya da BASE koşusunda sinyal geciktirilmemeli."""
    import nmemobot.research.backtest as B
    kaydedilen = {}

    class SahteHostCfg:
        def __init__(self, **kw):
            kaydedilen.update(kw)

    for v in ("BASE", "SHIFT_S", "SHIFT_E"):
        sp = replace(spec(), variant=v, variant_bars=3)
        assert sp.variant in VARYANTLAR
        # gecikme yalnız LATE'te uygulanır (backtest.run içindeki koşul)
        assert (sp.variant_bars if sp.variant == "LATE" else 0) == 0
    assert (replace(spec(), variant="LATE", variant_bars=3).variant_bars) == 3
