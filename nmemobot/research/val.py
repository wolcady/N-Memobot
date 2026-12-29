"""VAL-01: Kanıt Masası varyant koşuları ve karşılaştırma.

Soru şu: bir stratejinin backtest kârı GERÇEK mi, yoksa tam bir zamanlamanın ya da tam bir dönemin şansı mı?
Bunu anlamanın yolu aynı stratejiyi bozulmuş koşullarda koşmaktır:

  BASE    - normal koşu (ölçüt)
  LATE    - giriş bir bar geç verilir. Gerçek bir kenar bir mum gecikmeye dayanır; mumun tepesini yakalamaya
            dayanan "kenar" dayanmaz.
  SHIFT_S - pencerenin başından birkaç gün kırpılır
  SHIFT_E - pencerenin sonundan birkaç gün kırpılır. İkisi birlikte "sonuç dönem seçimine mi bağlı?" sorusunu
            yanıtlar; tek bir rallinin taşıdığı sonuç kırpınca çöker.

Bu modül ÖLÇER VE BİLDİRİR, geçti/kaldı DEMEZ. Eşik önermez. Olgunluk kapıları (registers: live_gates) ve
kullanıcı onayı ayrı bir karardır; buradaki sayılar o kararın girdisidir. Örneklem yetersizse sonuç UNRATED'dir —
"bozulma yok" diye okunmaz, "ölçülemedi" diye okunur.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from nmemobot.research.backtest import VARYANTLAR, BacktestSpec
from nmemobot.research.backtest import run as backtest_run
from nmemobot.research.proof import _netler, karne, ornegi_yeterli

# Varsayılan varyant kümesi: BASE önce koşar (ölçüt), diğerleri onunla karşılaştırılır.
VARSAYILAN = ("BASE", "LATE", "SHIFT_S", "SHIFT_E")


def _trades(rapor: dict, sid: str) -> list[dict]:
    """Rapordan bir stratejinin işlemleri. Biçim değişirse sessizce boş dönmez — anahtarlar burada tek yerde."""
    if not isinstance(rapor, dict):
        return []
    by = rapor.get("by_strategy") or rapor.get("by") or {}
    d = by.get(sid) or {}
    return d.get("trades") or []


def _ozet(trades: list[dict], tf: str | None, denenen_varyant: int) -> dict:
    """Bir koşunun özeti: işlem sayısı, toplam net ve Kanıt Masası karnesi (karne biçimi 'kanit_masasi-1')."""
    yeterli, n, esik = ornegi_yeterli(trades, tf)
    k = karne({"by_strategy": {"_": {"trades": trades}}}, "_", denenen_varyant=denenen_varyant, tf=tf)
    return {"islem": n, "ornek_yeterli": yeterli, "ornek_esigi": esik,
            "net": round(sum(_netler(trades)), 4) if trades else None, "karne": k}


def _dsr(k: dict):
    d = (k.get("testler") or {}).get("dsr") or {}
    return d.get("dsr") if d.get("durum") == "OK" else None


def _cift_maliyet_net(k: dict):
    m = (k.get("testler") or {}).get("maliyet_x2") or {}
    return m.get("cift_maliyet_net") if m.get("durum") == "OK" else None


def karsilastir(base: dict, varyant: dict, ad: str) -> dict:
    """Bir varyantı BASE ile karşılaştırır: yüzde değişim verir, YORUM VERMEZ.

    `durum`: UNRATED (bir taraf ölçülemedi) | OLCULDU. Eşik yok — "şu kadar düşüş kötüdür" demek kullanıcının
    kararıdır. Karşılaştırmanın ekseni NET: Kanıt Masası'nın kendi ölçütleri (maliyet ×2, DSR) yanında taşınır.
    """
    if not base.get("ornek_yeterli") or not varyant.get("ornek_yeterli"):
        return {"varyant": ad, "durum": "UNRATED",
                "neden": ("BASE örneklemi yetersiz" if not base.get("ornek_yeterli")
                          else f"{ad} örneklemi yetersiz"),
                "base_islem": base.get("islem"), "varyant_islem": varyant.get("islem"),
                "ornek_esigi": base.get("ornek_esigi")}
    bn, vn = base.get("net"), varyant.get("net")
    if bn in (None, 0) or vn is None:
        return {"varyant": ad, "durum": "UNRATED", "neden": "net hesaplanamadı (işlemlerde 'net' alanı yok)",
                "base_islem": base.get("islem"), "varyant_islem": varyant.get("islem")}
    bk, vk = base.get("karne") or {}, varyant.get("karne") or {}
    return {"varyant": ad, "durum": "OLCULDU",
            "base_net": bn, "varyant_net": vn,
            "net_degisim_yuzde": round((vn - bn) / abs(bn) * 100, 1),
            "isaret_dondu": (bn > 0) != (vn > 0),
            "base_islem": base.get("islem"), "varyant_islem": varyant.get("islem"),
            "base_dsr": _dsr(bk), "varyant_dsr": _dsr(vk),
            "base_cift_maliyet_net": _cift_maliyet_net(bk),
            "varyant_cift_maliyet_net": _cift_maliyet_net(vk)}


def kosu(spec: BacktestSpec, sid: str, varyantlar=VARSAYILAN, *, tf: str | None = None,
         runner=backtest_run) -> dict:
    """Varyantları sırayla koşar ve karşılaştırır.

    `denenen_varyant` DSR'ye koşu sayısı olarak geçer: ne kadar çok varyant denenirse tesadüfen iyi görünme
    olasılığı artar, DSR bunu cezalandırır. Bir varyant hata verirse diğerleri sürer; hata raporda görünür.
    """
    if "BASE" not in varyantlar:
        return {"error": "BASE olmadan karşılaştırma yapılamaz (ölçüt odur)"}
    bilinmeyen = [v for v in varyantlar if v not in VARYANTLAR]
    if bilinmeyen:
        return {"error": f"bilinmeyen varyant: {bilinmeyen}; geçerli olanlar: {VARYANTLAR}"}

    n_varyant = len(varyantlar)
    sonuc, hatalar = {}, {}
    for v in ("BASE", *[x for x in varyantlar if x != "BASE"]):
        rapor = runner(replace(spec, variant=v, strategies=[sid]))
        if rapor.get("error"):
            hatalar[v] = rapor["error"]
            continue
        sonuc[v] = _ozet(_trades(rapor, sid), tf, n_varyant)

    if "BASE" not in sonuc:
        return {"strategy_id": sid, "error": f"BASE koşusu başarısız: {hatalar.get('BASE', 'bilinmiyor')}",
                "hatalar": hatalar}

    kars = [karsilastir(sonuc["BASE"], sonuc[v], v) for v in sonuc if v != "BASE"]
    olculen = [k for k in kars if k["durum"] == "OLCULDU"]
    return {
        "strategy_id": sid, "denenen_varyant": n_varyant,
        "base": sonuc["BASE"], "varyantlar": {v: sonuc[v] for v in sonuc if v != "BASE"},
        "karsilastirma": kars, "hatalar": hatalar,
        "en_kotu_net_degisim_yuzde": min((k["net_degisim_yuzde"] for k in olculen), default=None),
        "isaret_donen": [k["varyant"] for k in olculen if k["isaret_dondu"]],
        "olculemeyen": [k["varyant"] for k in kars if k["durum"] == "UNRATED"],
        "not": "Bu rapor ölçer, karar vermez: eşik önermez, geçti/kaldı demez. Örneklem yetersizse UNRATED "
               "'bozulma yok' DEĞİL 'ölçülemedi' demektir. Varyantta sonucun çökmesi, kârın o koşula aşırı "
               "uyumlu olduğunu düşündürür; kararı olgunluk kapıları ve kullanıcı verir.",
    }


def yaz(rapor: dict, yol: str | Path) -> Path:
    import json
    p = Path(yol)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rapor, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return p
