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
from nmemobot.research.proof import _netler, islemleri_al, karne, ornegi_yeterli

# Varsayılan varyant kümesi: BASE önce koşar (ölçüt), diğerleri onunla karşılaştırılır.
VARSAYILAN = ("BASE", "LATE", "SHIFT_S", "SHIFT_E")


def _trades(rapor: dict, sid: str) -> list[dict]:
    """Rapordan bir stratejinin ham işlemleri (biçim bilgisi proof.islemleri_al içinde, tek yerde)."""
    return islemleri_al(rapor, sid)


def _ozet(trades: list[dict], tf: str | None, denenen_varyant: int) -> dict:
    """Bir koşunun özeti: işlem sayısı, toplam net ve Kanıt Masası karnesi (karne biçimi 'kanit_masasi-1')."""
    yeterli, n, esik = ornegi_yeterli(trades, tf)
    k = karne({"by_strategy": {"_": {"trades": trades}}}, "_", denenen_varyant=denenen_varyant, tf=tf)
    return {"islem": n, "ornek_yeterli": yeterli, "ornek_esigi": esik,
            "net": round(sum(_netler(trades)), 4) if trades else None, "karne": k}


def _dsr(k: dict):
    """DSR değeri. statlib `durum` alanı döndürmüyor; UNRATED ise `neden` yazıyor — ölçüt o."""
    d = (k.get("testler") or {}).get("dsr") or {}
    return None if d.get("durum") == "UNRATED" else d.get("dsr")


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


# ---------------------------------------------------------------- VAL-03: parametre komşuluğu
def _sayisal_parametreler(sid: str) -> dict:
    """Stratejinin ayarlanabilir SAYISAL parametreleri: {ad: (varsayilan, lo, hi, kind)}.

    Seçimlik (choices) ve boolean parametreler taranmaz: onların "±%20 komşuluğu" yoktur — onlar VAL-02 (ABL,
    kuralı aç/kapat) işidir.
    """
    import importlib

    from nmemobot.strategies.host import PORTED
    yol = PORTED.get(sid)
    if not yol:
        return {}
    mod, cls = yol.split(":")
    C = getattr(importlib.import_module(mod), cls)
    out = {}
    for ad, p in (getattr(C, "PARAMS", {}) or {}).items():
        d = p.get("default") if isinstance(p, dict) else None
        if isinstance(d, bool) or not isinstance(d, (int, float)):
            continue
        if isinstance(p, dict) and p.get("choices"):
            continue
        # kind verilmemişse VARSAYILANIN tipinden çıkar: P() varsayılanı "float" ama default=10 bir tam sayıdır
        # ve 8.0/12.0 diye taranırsa strateji float periyot alır (29.12.2026).
        kind = (p.get("kind") if isinstance(p, dict) else None) or ("int" if isinstance(d, int) else "float")
        out[ad] = (d, p.get("lo") if isinstance(p, dict) else None,
                   p.get("hi") if isinstance(p, dict) else None, kind)
    return out


def _komsu_degerler(varsayilan, lo, hi, kind, yuzde: float) -> dict:
    """Varsayılanın ±yüzde komşusu. Sınır varsa KIRPILIR; tam sayıda en az 1 birim oynatılır.

    Kırpma sessizce yapılmaz: değer varsayılana eşit kalırsa o yön "taranamadı" olarak bildirilir.
    """
    out = {}
    for yon, carpan in (("asagi", 1 - yuzde / 100.0), ("yukari", 1 + yuzde / 100.0)):
        v = varsayilan * carpan
        if kind == "int":
            v = int(round(v))
            if v == varsayilan:                       # ±%20 bir birimden küçükse en az 1 birim oynat
                v = varsayilan - 1 if yon == "asagi" else varsayilan + 1
        else:
            v = round(v, 6)
        if lo is not None and v < lo:
            v = lo
        if hi is not None and v > hi:
            v = hi
        out[yon] = v
    return out


def param_taramasi(spec: BacktestSpec, sid: str, *, yuzde: float = 20.0, tf: str | None = None,
                   runner=backtest_run, parametreler=None) -> dict:
    """VAL-03: her sayısal parametrenin ±%yuzde komşuluğunda sonuç nasıl değişiyor.

    Bir parametrenin tek bir değerinde kâr edip komşusunda çökmesi aşırı uyumun en net işaretidir ("uçurum").
    Bu fonksiyon da ÖLÇER, karar VERMEZ: eşik önermez. Koşu sayısı 1 + 2×parametre olduğu için pahalıdır;
    `parametreler` ile daraltılabilir.
    """
    prm = _sayisal_parametreler(sid)
    if parametreler:
        bilinmeyen = [p for p in parametreler if p not in prm]
        if bilinmeyen:
            return {"strategy_id": sid, "error": f"bu stratejide böyle sayısal parametre yok: {bilinmeyen}; "
                                                 f"taranabilenler: {sorted(prm)}"}
        prm = {k: v for k, v in prm.items() if k in parametreler}
    if not prm:
        return {"strategy_id": sid, "durum": "YOK",
                "neden": f"{sid} için taranacak sayısal parametre yok (seçimlik/boolean parametreler VAL-02 işidir)"}

    n_kosu = 1 + 2 * len(prm)
    base_rapor = runner(replace(spec, variant="BASE", strategies=[sid], param_overrides=None))
    if base_rapor.get("error"):
        return {"strategy_id": sid, "error": f"BASE koşusu başarısız: {base_rapor['error']}"}
    base = _ozet(_trades(base_rapor, sid), tf, n_kosu)

    bulgular, hatalar, taranamayan = {}, {}, {}
    for ad, (d, lo, hi, kind) in sorted(prm.items()):
        komsu = _komsu_degerler(d, lo, hi, kind, yuzde)
        satir = {"varsayilan": d, "lo": lo, "hi": hi, "kind": kind, "denenen": komsu, "yonler": {}}
        for yon, v in komsu.items():
            if v == d:
                taranamayan[f"{ad}.{yon}"] = f"sınır nedeniyle varsayılana eşit kaldı ({v})"
                continue
            rapor = runner(replace(spec, variant="BASE", strategies=[sid], param_overrides={sid: {ad: v}}))
            if rapor.get("error"):
                hatalar[f"{ad}.{yon}"] = rapor["error"]
                continue
            satir["yonler"][yon] = karsilastir(base, _ozet(_trades(rapor, sid), tf, n_kosu), f"{ad}={v}")
        bulgular[ad] = satir

    olculen = [k for s in bulgular.values() for k in s["yonler"].values() if k["durum"] == "OLCULDU"]
    ucurumlar = sorted(({"parametre": ad, "yon": yon, "deger": s["denenen"][yon],
                         "net_degisim_yuzde": k["net_degisim_yuzde"], "isaret_dondu": k["isaret_dondu"]}
                        for ad, s in bulgular.items() for yon, k in s["yonler"].items()
                        if k["durum"] == "OLCULDU"), key=lambda x: x["net_degisim_yuzde"])
    return {
        "strategy_id": sid, "yuzde": yuzde, "kosu_sayisi": n_kosu, "base": base,
        "parametreler": bulgular, "hatalar": hatalar, "taranamayan": taranamayan,
        "en_kotu": ucurumlar[0] if ucurumlar else None,
        "siralama": ucurumlar,
        "isaret_donen": [u for u in ucurumlar if u["isaret_dondu"]],
        "olculemeyen": [k["varyant"] for s in bulgular.values() for k in s["yonler"].values()
                        if k["durum"] == "UNRATED"],
        "not": "Komşuluk taraması ölçer, karar vermez: eşik önermez. Bir parametrenin komşusunda sonucun çökmesi "
               "(özellikle işaretin dönmesi) kârın o değere aşırı uyumlu olduğunu düşündürür. Örneklem yetersizse "
               "UNRATED 'uçurum yok' DEĞİL 'ölçülemedi' demektir.",
    }
