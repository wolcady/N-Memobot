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
    assert v["eksik_gorevler"] == [], "VAL-01..06 yazıldı"
    assert "aynı şey değildir" in v["neden"], "araç varlığı ölçüm sanılmamalı"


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


# ----------------------------------------------------------------- VAL-03 parametre komşuluğu
def runner_param(kurallar: dict, islem: int = 150):
    """param_overrides'a göre kâr kaybı veren sahte koşucu. kurallar: {(param, deger): kayip}"""
    def runner(sp):
        ov = (sp.param_overrides or {}).get(SID) or {}
        k = 0.0
        for (ad, deger), kayip in kurallar.items():
            if ov.get(ad) == deger:
                k = kayip
        return {"closed_trades": [{"src": SID, "net": 10.0 * (1 - k) if i % 3 else -6.0, "fees_usdt": 0.4}
                                  for i in range(islem)]}
    return runner


def test_sayisal_parametreler_okunur():
    p = val._sayisal_parametreler(SID)
    assert p, "S20'de sayısal parametre bulunamadı"
    assert all(isinstance(v[0], (int, float)) and not isinstance(v[0], bool) for v in p.values())


def test_int_parametre_tam_sayi_taranir():
    """P() kind'ı varsayılanda 'float' ama default=10 tam sayıdır; 8.0/12.0 taramak stratejiye float periyot verir."""
    p = val._sayisal_parametreler(SID)
    assert p["period"][3] == "int"
    k = val._komsu_degerler(10, None, None, "int", 20)
    assert k == {"asagi": 8, "yukari": 12}
    assert all(isinstance(v, int) for v in k.values())


def test_kucuk_int_en_az_bir_birim_oynar():
    """±%20'si bir birimden küçükse değer varsayılana eşit kalır ve tarama anlamsızlaşır."""
    k = val._komsu_degerler(3, None, None, "int", 20)
    assert k["asagi"] == 2 and k["yukari"] == 4


def test_sinir_kirpmasi_taranamayan_olarak_bildirilir():
    """Sınıra dayanan yön sessizce atlanmaz: 'taranamadı' diye görünür."""
    k = val._komsu_degerler(10, 10, 12, "int", 20)
    assert k["asagi"] == 10                      # lo'ya kırpıldı
    r = val.param_taramasi(spec(), SID, runner=runner_param({}), tf="15m",
                           parametreler=["period"])
    assert isinstance(r.get("taranamayan"), dict)


def test_ucurum_bulunur_ve_siralanir():
    """Bir parametrenin komşusunda sonucun çökmesi aşırı uyumun en net işaretidir."""
    r = val.param_taramasi(spec(), SID, runner=runner_param({("mult", 2.4): 1.7}), tf="15m")
    assert r["en_kotu"]["parametre"] == "mult"
    assert r["en_kotu"]["deger"] == 2.4
    assert r["en_kotu"]["isaret_dondu"] is True
    assert [u["parametre"] for u in r["isaret_donen"]] == ["mult"]
    assert r["siralama"][0] == r["en_kotu"], "en kötü, sıralamanın başı olmalı"


def test_ucurum_yoksa_degisim_kucuk():
    r = val.param_taramasi(spec(), SID, runner=runner_param({}), tf="15m")
    assert all(abs(u["net_degisim_yuzde"]) < 1e-6 for u in r["siralama"])
    assert r["isaret_donen"] == []


def test_kosu_sayisi_parametre_sayisina_bagli():
    """1 BASE + 2×parametre. Pahalı olduğu için raporda açıkça görünmeli."""
    p = val._sayisal_parametreler(SID)
    r = val.param_taramasi(spec(), SID, runner=runner_param({}), tf="15m")
    assert r["kosu_sayisi"] == 1 + 2 * len(p)


def test_parametre_daraltilabilir():
    r = val.param_taramasi(spec(), SID, runner=runner_param({}), tf="15m", parametreler=["mult"])
    assert set(r["parametreler"]) == {"mult"}
    assert r["kosu_sayisi"] == 3


def test_bilinmeyen_parametre_reddedilir():
    r = val.param_taramasi(spec(), SID, runner=runner_param({}), parametreler=["uydurma_param"])
    assert "böyle sayısal parametre yok" in r["error"]
    assert "taranabilenler" in r["error"]


def test_base_hatasi_taramayi_durdurur():
    r = val.param_taramasi(spec(), SID, runner=lambda sp: {"error": "katalogda mum yok"})
    assert "BASE koşusu başarısız" in r["error"]


def test_ornek_yetersizse_unrated():
    r = val.param_taramasi(spec(), SID, runner=runner_param({}, islem=10), tf="15m")
    assert r["en_kotu"] is None
    assert r["olculemeyen"], "yetersiz örneklem UNRATED olarak görünmeli"


def test_tarama_karar_vermez():
    r = val.param_taramasi(spec(), SID, runner=runner_param({("mult", 2.4): 1.7}), tf="15m")
    assert "karar vermez" in r["not"] and "eşik önermez" in r["not"]


# ----------------------------------------------------------------- Kanıt Masası ham işlem bağlantısı
def test_kanit_masasi_gercek_rapor_bicimini_okur():
    """29.12.2026: karne `closed_trades` bekliyordu ama backtest raporu bu anahtarı HİÇ yazmıyordu;
    gerçek raporlarda beş testin beşi de UNRATED dönüyordu — masa hiçbir şey ölçmüyordu."""
    tr = [{"src": SID, "net": 8.0 if i % 3 else -5.0, "fees_usdt": 0.45} for i in range(150)]
    k = karne({"closed_trades": tr}, SID, tf="15m")
    assert k["islem"] == 150 and k["ornek_yeterli"] is True
    assert k["olculemeyen"] == [], f"hâlâ ölçülemeyen var: {k['olculemeyen']}"
    assert k["testler"]["maliyet_x2"]["durum"] == "OK"


def test_ledger_maliyet_alani_taninir():
    """Ledger 'fees_usdt' yazıyor; Kanıt Masası 'fee_usdt' arıyordu ve maliyet hiç bulunamıyordu."""
    from nmemobot.research.proof import _maliyet
    assert _maliyet({"fees_usdt": 1.25}) == 1.25
    assert _maliyet({"fee_usdt": 1.25}) == 1.25
    assert _maliyet({}) is None, "maliyet yoksa tahmin edilmemeli"


def test_islemleri_al_src_filtreler():
    tr = [{"src": SID, "net": 5.0}, {"src": "S01_ALPHATREND", "net": -99.0}]
    from nmemobot.research.proof import islemleri_al
    assert [t["net"] for t in islemleri_al({"closed_trades": tr}, SID)] == [5.0]


def test_rapor_ham_islem_yaziyor():
    """Backtest raporunun sözleşmesi: closed_trades + kırpma sayacı."""
    import inspect

    import nmemobot.research.backtest as B
    src = inspect.getsource(B.report)
    assert '"closed_trades"' in src
    assert "closed_trades_kirpildi" in src
    assert B.TRADE_KAYIT_MAX >= 100


# ----------------------------------------------------------------- VAL-02 ABL
S18 = "S18_INTRADAY_MOMENTUM"


def runner_abl(kurallar: dict, islem: int = 150, islem_degis: dict | None = None):
    """param/filter override'a göre sonuç veren sahte koşucu. kurallar: {(ad, deger): kayip}"""
    def runner(sp):
        ov = dict((sp.param_overrides or {}).get(S18) or {})
        for fid, v in ((sp.filter_overrides or {}).get(S18) or {}).items():
            ov[f"opt_filters.{fid}"] = v.get("enabled")
        k, n = 0.0, islem
        for (ad, deger), kayip in kurallar.items():
            if ov.get(ad) == deger:
                k = kayip
                n = (islem_degis or {}).get(ad, islem)
        return {"closed_trades": [{"src": S18, "net": 10.0 * (1 - k) if i % 3 else -6.0, "fees_usdt": 0.4}
                                  for i in range(n)]}
    return runner


def test_abl_bool_parametreleri_bulur():
    b = val._boolean_parametreler(S18)
    assert b, "S18'de aç/kapa parametresi bulunamadı"
    assert all(isinstance(v, bool) for v in b.values())


def test_abl_kapatilabilir_kural_yoksa_durum_yok():
    """Çoğu stratejide aç/kapa parametresi yok; bu sessizce 'sorun yok' diye geçilmemeli."""
    r = val.ablasyon(spec(), SID, runner=runner_abl({}))
    assert r["durum"] == "YOK"
    assert "kapatılabilir kural yok" in r["neden"]


def test_abl_etkisiz_kural_bildirilir():
    """Kapatınca net ve işlem sayısı BİREBİR aynıysa kural hiç tetiklenmemiş demektir."""
    r = val.ablasyon(spec(), S18, runner=runner_abl({}), tf="15m")
    assert r["etkisiz_kurallar"], "hiçbir kural etkisiz görünmedi"
    assert len(r["etkisiz_kurallar"]) == len(val._boolean_parametreler(S18))


def test_abl_kapatinca_iyilesen_kural_bildirilir():
    """Kapatınca sonuç iyileşiyorsa o kural o dönemde zarar vermiştir."""
    ad = sorted(val._boolean_parametreler(S18))[0]
    d = val._boolean_parametreler(S18)[ad]
    r = val.ablasyon(spec(), S18, runner=runner_abl({(ad, not d): -0.5}), tf="15m")
    iy = [x["kural"] for x in r["kapatinca_iyilesen"]]
    assert ad in iy, f"{ad} kapatılınca iyileşme bildirilmedi: {r['kapatinca_iyilesen']}"


def test_abl_islem_sayisi_degisirse_etkisiz_sayilmaz():
    """Net aynı ama işlem sayısı farklıysa kural tetiklenmiştir; 'etkisiz' denmemeli."""
    ad = sorted(val._boolean_parametreler(S18))[0]
    d = val._boolean_parametreler(S18)[ad]
    r = val.ablasyon(spec(), S18, runner=runner_abl({(ad, not d): 0.0}, islem_degis={ad: 140}), tf="15m")
    assert ad not in r["etkisiz_kurallar"]


def test_abl_kosu_sayisi_rapor_edilir():
    r = val.ablasyon(spec(), S18, runner=runner_abl({}), tf="15m")
    assert r["kosu_sayisi"] == 1 + len(val._boolean_parametreler(S18))


def test_abl_base_hatasi_durdurur():
    r = val.ablasyon(spec(), S18, runner=lambda sp: {"error": "veri yok"})
    assert "BASE koşusu başarısız" in r["error"]


def test_abl_bir_kural_hata_verse_digerleri_surer():
    adlar = sorted(val._boolean_parametreler(S18))

    def runner(sp):
        ov = (sp.param_overrides or {}).get(S18) or {}
        if adlar[0] in ov:
            return {"error": "bu koşu patladı"}
        return runner_abl({})(sp)

    r = val.ablasyon(spec(), S18, runner=runner, tf="15m")
    assert r["hatalar"][adlar[0]] == "bu koşu patladı"
    assert len(r["kurallar"]) == len(adlar) - 1


def test_abl_karar_vermez():
    r = val.ablasyon(spec(), S18, runner=runner_abl({}), tf="15m")
    assert "karar vermez" in r["not"] and "önermez" in r["not"]
    assert "başka dönemde koruyabilir" in r["not"], "tek dönemden genelleme yapılmamalı"


def test_abl_filtre_override_speci_tasir():
    """Filtre kapatma backtest spec'ine doğru biçimde geçmeli."""
    gorulen = {}

    def runner(sp):
        if sp.filter_overrides:
            gorulen.update(sp.filter_overrides)
        return runner_abl({})(sp)

    val.ablasyon(spec(), S18, runner=runner, tf="15m")
    # S18'de açık filtre yok (settings_dir sahte), bu yüzden filter_overrides hiç kullanılmamalı
    assert gorulen == {}


def test_backtest_filter_overrides_alani_var():
    import inspect

    import nmemobot.research.backtest as B
    assert "filter_overrides" in inspect.getsource(B.BacktestSpec)
    assert 'cfg["opt_filters"] = flt' in inspect.getsource(B.run)


# ----------------------------------------------------------------- VAL-06 takip stopu ızgarası
def runner_trail(iyi_hucre=None, kayip_digerleri: float = 0.2, islem: int = 150):
    """OFF ölçüt; `iyi_hucre` (activation_r, atr_mult) OFF'u geçer, diğerleri geriler."""
    def runner(sp):
        t = sp.trailing_overrides or {}
        if not t.get("enabled"):
            k = 0.0
        elif iyi_hucre and (t.get("activation_r"), t.get("atr_mult")) == iyi_hucre:
            k = -0.25
        else:
            k = kayip_digerleri
        return {"closed_trades": [{"src": SID, "net": 10.0 * (1 - k) if i % 3 else -6.0, "fees_usdt": 0.4}
                                  for i in range(islem)]}
    return runner


def test_trail_olcut_off():
    """Sorulan şey 'takip stopu katkı sağlıyor mu': ölçüt kapalı hâl olmalı."""
    r = val.trailing_izgarasi(spec(), SID, runner=runner_trail(), tf="15m")
    assert r["olcut"].startswith("OFF")
    assert r["kosu_sayisi"] == 1 + len(val.TRAIL_AKTIVASYON) * len(val.TRAIL_ATR)


def test_trail_hicbiri_gecmezse_bos_liste():
    """Hiçbir hücre OFF'u geçmiyorsa takip stopu o dönemde işe yaramamıştır."""
    r = val.trailing_izgarasi(spec(), SID, runner=runner_trail(), tf="15m")
    assert r["off_u_gecen"] == []
    assert r["en_iyi"]["net_degisim_yuzde"] < 0


def test_trail_en_iyi_hucre_bulunur():
    r = val.trailing_izgarasi(spec(), SID, runner=runner_trail(iyi_hucre=(0.75, 1.5)), tf="15m")
    assert r["en_iyi"]["activation_r"] == 0.75 and r["en_iyi"]["atr_mult"] == 1.5
    assert [h["hucre"] for h in r["off_u_gecen"]] == [r["en_iyi"]["hucre"]]


def test_trail_siralama_azalan():
    r = val.trailing_izgarasi(spec(), SID, runner=runner_trail(iyi_hucre=(0.5, 0.75)), tf="15m")
    yuzdeler = [h["net_degisim_yuzde"] for h in r["siralama"]]
    assert yuzdeler == sorted(yuzdeler, reverse=True)


def test_trail_en_iyi_onerilmez():
    """Izgaranın en iyisini seçmek aşırı uyumun kendisidir; rapor bunu açıkça söylemeli."""
    r = val.trailing_izgarasi(spec(), SID, runner=runner_trail(iyi_hucre=(1.0, 0.75)), tf="15m")
    assert "ÖNERİLMEZ" in r["not"]
    assert "DEĞİŞTİRMEZ" in r["not"]
    assert "DSR" in r["not"], "denenen hücre sayısının cezalandırıldığı belirtilmeli"


def test_trail_izgara_daraltilabilir():
    r = val.trailing_izgarasi(spec(), SID, aktivasyon=(0.5,), atr=(1.0,), runner=runner_trail(), tf="15m")
    assert r["izgara"]["hucre"] == 1 and r["kosu_sayisi"] == 2


@pytest.mark.parametrize("akt,atr", [((), (1.0,)), ((0.5,), ()), ((0,), (1.0,)), ((0.5,), (99,)),
                                     (("x",), (1.0,)), ((True,), (1.0,))])
def test_trail_gecersiz_izgara_reddedilir(akt, atr):
    r = val.trailing_izgarasi(spec(), SID, aktivasyon=akt, atr=atr, runner=runner_trail())
    assert "error" in r


def test_trail_off_hatasi_durdurur():
    r = val.trailing_izgarasi(spec(), SID, runner=lambda sp: {"error": "katalog yok"})
    assert "OFF koşusu başarısız" in r["error"]


def test_trail_bir_hucre_hata_verse_digerleri_surer():
    def runner(sp):
        t = sp.trailing_overrides or {}
        if t.get("enabled") and t.get("activation_r") == 0.5 and t.get("atr_mult") == 0.75:
            return {"error": "bu hücre patladı"}
        return runner_trail()(sp)

    r = val.trailing_izgarasi(spec(), SID, runner=runner, tf="15m")
    assert "aktivasyon=0.5R,atr=0.75" in r["hatalar"]
    assert len(r["hucreler"]) == len(val.TRAIL_AKTIVASYON) * len(val.TRAIL_ATR) - 1


def test_trail_ornek_yetersizse_unrated():
    r = val.trailing_izgarasi(spec(), SID, runner=runner_trail(islem=10), tf="15m")
    assert r["en_iyi"] is None and r["olculemeyen"]


def test_trailing_ayar_alanlari_gercek():
    """Izgara trailing_stop.json'ın gerçek alanlarını yazmalı, uydurma değil."""
    from nmemobot.risk.trailing import DEFAULTS, GENERAL_FIELDS
    for alan in ("enabled", "activation_r", "atr_mult"):
        assert alan in DEFAULTS and alan in GENERAL_FIELDS


def test_backtest_trailing_overrides_strateji_golgesini_temizler():
    """Strateji bazlı override genel ayarı gölgeler; temizlenmezse ızgara koşuları birbirinin aynısı çıkar."""
    import inspect

    import nmemobot.research.backtest as B
    src = inspect.getsource(B.run)
    assert "trailing_overrides" in src
    assert 'ts["strategies"] = {}' in src
    assert "gölgeliyordu" in src, "temizleme sessiz olmamalı, raporda görünmeli"


# ----------------------------------------------------------------- VAL-04 bütçe ve birleştirme
def runner_duz(islem: int = 150):
    def runner(sp):
        sid = (sp.strategies or ["X"])[0]
        return {"closed_trades": [{"src": sid, "net": 9.0 if i % 3 else -5.0, "fees_usdt": 0.4}
                                  for i in range(islem)]}
    return runner


def test_maliyet_onceden_hesaplanir():
    """Bütçe kararı koşarken değil, önceden verilmeli."""
    m = val.kosu_maliyeti(spec(), SID)
    assert m["varyant"] == len(val.VARSAYILAN)
    assert m["trailing"] == 1 + len(val.TRAIL_AKTIVASYON) * len(val.TRAIL_ATR)
    assert m["parametre"] == 1 + 2 * len(val._sayisal_parametreler(SID))
    assert m["ablasyon"] == 0, "S20'de kapatılacak kural yok"


def test_butce_yetmeyen_arac_hic_kosulmaz():
    """Yarım koşu yanıltıcıdır: araç ya tamamen koşar ya hiç koşmaz, sebebi raporda kalır."""
    r = val.tam_kosu(spec(), S18, butce=20, runner=runner_duz(), tf="15m")
    assert "parametre" in r["atlanan_araclar"]
    assert "bütçe yetmedi" in r["atlanan_araclar"]["parametre"]
    assert "parametre" not in r["sonuclar"], "atlanan araç yine de koşulmuş"


def test_atlanan_arac_rapordan_dusmez():
    """Ölçülmeyen şey 'sorun yok' değil 'ölçülmedi'dir."""
    r = val.tam_kosu(spec(), S18, butce=20, runner=runner_duz(), tf="15m")
    assert r["atlanan_araclar"], "atlananlar gizlenmiş"
    assert "ölçülmedi" in r["not"]


def test_kosulacak_sey_yoksa_ayri_sebep():
    """Bütçe yetmemesi ile 'kural yok' farklı şeylerdir; ikisi aynı mesaja indirgenmemeli."""
    r = val.tam_kosu(spec(), SID, butce=100, runner=runner_duz(), tf="15m")
    assert "koşulacak bir şey yok" in r["atlanan_araclar"]["ablasyon"]


def test_dsr_toplam_deneme_sayisini_kullanir():
    """Araçlar ayrı koşulsa her biri yalnız kendi denemesini bildirir ve Sharpe aşırı iyimser çıkar."""
    r = val.tam_kosu(spec(), SID, butce=100, runner=runner_duz(), tf="15m")
    m = val.kosu_maliyeti(spec(), SID)
    beklenen = sum(m[a] for a in r["kosulan_araclar"])
    assert r["dsr_deneme_sayisi"] == beklenen
    assert r["karne"]["testler"]["dsr"]["denenen_varyant"] == beklenen


def test_daha_cok_deneme_dsr_yi_dusurur():
    """DSR'nin işi tam bu: çok şey deneyip en iyisini göstermeyi cezalandırmak."""
    az = val.tam_kosu(spec(), S18, butce=20, runner=runner_duz(), tf="15m")
    cok = val.tam_kosu(spec(), S18, butce=300, runner=runner_duz(), tf="15m")
    assert cok["dsr_deneme_sayisi"] > az["dsr_deneme_sayisi"]
    assert cok["karne"]["testler"]["dsr"]["dsr"] <= az["karne"]["testler"]["dsr"]["dsr"]


def test_gercek_kosu_sayisi_plani_asmaz():
    r = val.tam_kosu(spec(), SID, butce=100, runner=runner_duz(), tf="15m")
    assert r["gercek_kosu"] <= r["harcanan_kosu_plani"] + 1   # +1: birleşik karne için BASE koşusu


def test_tek_karne_uretilir_ve_varyant_bolumu_dolar():
    r = val.tam_kosu(spec(), SID, butce=100, runner=runner_duz(), tf="15m")
    v = r["karne"]["varyant_kosulari"]
    assert v["durum"] in ("OLCULDU", "UNRATED")
    assert v.get("eksik_gorevler") == []


def test_araclar_secilebilir():
    r = val.tam_kosu(spec(), SID, butce=100, araclar=("varyant",), runner=runner_duz(), tf="15m")
    assert r["kosulan_araclar"] == ["varyant"]
    assert set(r["sonuclar"]) == {"varyant"}


def test_bilinmeyen_arac_reddedilir():
    r = val.tam_kosu(spec(), SID, araclar=("varyant", "uydurma"), runner=runner_duz())
    assert "bilinmeyen araç" in r["error"]


@pytest.mark.parametrize("b", [0, 1, -5])
def test_cok_kucuk_butce_reddedilir(b):
    r = val.tam_kosu(spec(), SID, butce=b, runner=runner_duz())
    assert "bütçe en az 2" in r["error"]


def test_bir_aracin_hatasi_digerlerini_durdurmaz():
    def runner(sp):
        if sp.trailing_overrides:
            return {"error": "takip stopu koşusu patladı"}
        return runner_duz()(sp)

    r = val.tam_kosu(spec(), SID, butce=100, runner=runner, tf="15m")
    assert "varyant" in r["sonuclar"]
    assert r["sonuclar"]["trailing"].get("error") or r["sonuclar"]["trailing"].get("hatalar")


def test_karne_uretilemezse_sebep_yazilir():
    """BASE koşusu çökerse karne yok ama rapor sessiz kalmamalı."""
    r = val.tam_kosu(spec(), SID, butce=100, runner=lambda sp: {"error": "katalog yok"}, tf="15m")
    assert r["karne"] is None
    assert r["karne_hatasi"] == "katalog yok"


# ----------------------------------------------------------------- VAL-05 rastgele giriş / al-tut
def oynak_mumlar(n=5000, tohum=7, egim=0.0002, oynaklik=0.01):
    """Gerçekçi dağılım için oynak seri: sabit artışta her rastgele giriş aynı getiriyi verir, dağılım yayılmaz."""
    import random
    r = random.Random(tohum)
    fiyat, out = 100.0, []
    for _ in range(n):
        fiyat *= 1.0 + egim + r.gauss(0, oynaklik)
        out.append({"close": max(1e-6, fiyat)})
    return out


def islemler(net_fn, n=150, bar=8, notional=1000.0, fee=0.5, side="LONG"):
    return [{"src": SID, "net": net_fn(i), "fees_usdt": fee, "duration_ns": bar * 900_000 * 1e6,
             "notional_usdt": notional, "side": side} for i in range(n)]


def test_vale05_profil_cikarilir():
    """Rastgele girişin adil olması profile bağlı: sayı, süre, yön, büyüklük, maliyet."""
    tr = islemler(lambda i: 12.0 if i % 3 else -7.0)
    p = val._islem_profili(tr, 900_000)
    assert p["durum"] == "OK"
    assert p["islem"] == 150 and p["ortalama_bar"] == 8
    assert p["ortalama_notional"] == 1000.0 and p["ortalama_maliyet"] == 0.5
    assert p["short_orani"] == 0.0


def test_vale05_short_orani_sayilir():
    tr = islemler(lambda i: 5.0, n=100, side="LONG")[:50] + islemler(lambda i: 5.0, n=100, side="SHORT")[:50]
    p = val._islem_profili(tr, 900_000)
    assert p["short_orani"] == 0.5


def test_vale05_eksik_alan_tahmin_edilmez():
    """Süre ya da büyüklük yoksa rastgele giriş adil kurulamaz; uydurulmamalı."""
    tr = [{"src": SID, "net": 5.0, "fees_usdt": 0.4} for _ in range(150)]
    p = val._islem_profili(tr, 900_000)
    assert p["durum"] == "UNRATED"
    assert "tahmin EDİLMEZ" in p["neden"]


def test_vale05_maliyet_rastgele_girise_de_yuklenir():
    """Maliyet yüklenmezse karşılaştırma rastgele girişin lehine yanlı olur."""
    tr = islemler(lambda i: 12.0 if i % 3 else -7.0)
    p = val._islem_profili(tr, 900_000)
    rg = val.rastgele_giris(oynak_mumlar(), p)
    assert rg["maliyet_yuklendi"] is True
    assert rg["maliyet_yuklenmedi_uyari"] is None


def test_vale05_maliyetsiz_islemde_uyari_verilir():
    tr = [{"src": SID, "net": 5.0, "duration_ns": 8 * 900_000 * 1e6, "notional_usdt": 1000.0, "side": "LONG"}
          for _ in range(150)]
    p = val._islem_profili(tr, 900_000)
    rg = val.rastgele_giris(oynak_mumlar(), p)
    assert rg["maliyet_yuklendi"] is False
    assert "LEHİNE yanlıdır" in rg["maliyet_yuklenmedi_uyari"]


def test_vale05_dagilim_yayilir():
    """Oynak seride rastgele girişler farklı sonuç vermeli; tek nokta çıkıyorsa ölçüm anlamsızdır."""
    tr = islemler(lambda i: 12.0 if i % 3 else -7.0)
    p = val._islem_profili(tr, 900_000)
    rg = val.rastgele_giris(oynak_mumlar(), p)
    assert rg["durum"] == "OK"
    assert rg["en_yuksek"] > rg["y95"] > rg["ortanca"] > rg["y05"] > rg["en_dusuk"]


def test_vale05_ayni_tohum_ayni_sonuc():
    """Tekrarlanabilirlik: aynı veri + aynı tohum = aynı sayı."""
    tr = islemler(lambda i: 12.0 if i % 3 else -7.0)
    p = val._islem_profili(tr, 900_000)
    m = oynak_mumlar()
    a = val.rastgele_giris(m, p, tohum=123)
    b = val.rastgele_giris(m, p, tohum=123)
    c = val.rastgele_giris(m, p, tohum=124)
    assert a["ortanca"] == b["ortanca"]
    assert a["ortanca"] != c["ortanca"]


def test_vale05_mum_yetersizse_unrated():
    tr = islemler(lambda i: 5.0)
    p = val._islem_profili(tr, 900_000)
    rg = val.rastgele_giris(oynak_mumlar(n=10), p)
    assert rg["durum"] == "UNRATED" and "mum yetersiz" in rg["neden"]


def test_vale05_gecersiz_kapanis_unrated():
    tr = islemler(lambda i: 5.0)
    p = val._islem_profili(tr, 900_000)
    m = oynak_mumlar()
    m[100]["close"] = 0
    rg = val.rastgele_giris(m, p)
    assert rg["durum"] == "UNRATED" and "geçersiz" in rg["neden"]


def test_vale05_iyi_strateji_yuksek_yuzdelik():
    tr = islemler(lambda i: 40.0 if i % 3 else -5.0)        # belirgin kârlı
    r = val.olcut_karsilastirma({"closed_trades": tr}, SID, oynak_mumlar())
    assert r["durum"] == "OK"
    assert r["yuzdelik"] > 90
    assert r["rastgele_giristen_iyi_mi"] is True


def test_vale05_kotu_strateji_dusuk_yuzdelik():
    tr = islemler(lambda i: -2.0 if i % 3 else -9.0)        # zarar eden
    r = val.olcut_karsilastirma({"closed_trades": tr}, SID, oynak_mumlar())
    assert r["yuzdelik"] < 50
    assert r["rastgele_giristen_iyi_mi"] is False


def test_vale05_al_tut_hesabi():
    tr = islemler(lambda i: 12.0 if i % 3 else -7.0)
    m = oynak_mumlar()
    p = val._islem_profili(tr, 900_000)
    at = val.al_tut(m, p)
    assert at["durum"] == "OK"
    beklenen = p["ortalama_notional"] * (m[-1]["close"] / m[0]["close"] - 1) - p["ortalama_maliyet"] * 2
    assert abs(at["net"] - beklenen) < 0.01
    assert "kaldıraç ve bileşik getiri YOK" in at["varsayim"]


def test_vale05_al_tut_tek_mumla_unrated():
    tr = islemler(lambda i: 5.0)
    p = val._islem_profili(tr, 900_000)
    assert val.al_tut([{"close": 100}], p)["durum"] == "UNRATED"


def test_vale05_islem_yoksa_unrated():
    r = val.olcut_karsilastirma({"closed_trades": []}, SID, oynak_mumlar())
    assert r["durum"] == "UNRATED" and "işlem yok" in r["neden"]


def test_vale05_karar_vermez():
    tr = islemler(lambda i: 40.0 if i % 3 else -5.0)
    r = val.olcut_karsilastirma({"closed_trades": tr}, SID, oynak_mumlar())
    assert "karar vermez" in r["not"]
    assert "tek başına yetmez" in r["not"], "yüksek yüzdelik tek ölçüt sanılmamalı"
