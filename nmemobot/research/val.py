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


# ---------------------------------------------------------------- VAL-02: ABL (kuralı kapat, katkısını ölç)
def _boolean_parametreler(sid: str) -> dict:
    """Stratejinin aç/kapa parametreleri: {ad: varsayilan}. ABL bunları ÇEVİRİR."""
    import importlib

    from nmemobot.strategies.host import PORTED
    yol = PORTED.get(sid)
    if not yol:
        return {}
    mod, cls = yol.split(":")
    C = getattr(importlib.import_module(mod), cls)
    return {ad: p["default"] for ad, p in (getattr(C, "PARAMS", {}) or {}).items()
            if isinstance(p, dict) and isinstance(p.get("default"), bool)}


def _etkin_filtreler(spec: BacktestSpec, sid: str) -> dict:
    """Kullanıcının ayarında bu strateji için AÇIK olan isteğe bağlı filtreler."""
    import json

    from nmemobot.strategies import optfilters as OF
    try:
        d = json.loads((Path(spec.settings_dir) / "strategy_settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    cfg = (d.get("strategies") or {}).get(sid) or {}
    return OF.enabled(cfg.get("opt_filters"))


def ablasyon(spec: BacktestSpec, sid: str, *, tf: str | None = None, runner=backtest_run) -> dict:
    """VAL-02: her kuralı tek tek kapatıp katkısını ölçer.

    İki bulgu da değerlidir ve ikisi de yorumsuz bildirilir:
      - Kapatınca sonuç DEĞİŞMİYORSA o kural pratikte ölüdür (ya hiç tetiklenmiyor ya da etkisiz).
      - Kapatınca sonuç İYİLEŞİYORSA o kural zarar veriyordur.
    Karar yine kullanıcınındır: bu fonksiyon eşik önermez, kural kaldırmayı ÖNERMEZ, yalnız ölçer.
    """
    bools = _boolean_parametreler(sid)
    filtreler = _etkin_filtreler(spec, sid)
    if not bools and not filtreler:
        return {"strategy_id": sid, "durum": "YOK",
                "neden": f"{sid} için kapatılabilir kural yok (aç/kapa parametresi ve açık filtre bulunamadı)"}

    n_kosu = 1 + len(bools) + len(filtreler)
    base_rapor = runner(replace(spec, variant="BASE", strategies=[sid],
                                param_overrides=None, filter_overrides=None))
    if base_rapor.get("error"):
        return {"strategy_id": sid, "error": f"BASE koşusu başarısız: {base_rapor['error']}"}
    base = _ozet(_trades(base_rapor, sid), tf, n_kosu)

    bulgular, hatalar = {}, {}
    for ad, d in sorted(bools.items()):
        rapor = runner(replace(spec, variant="BASE", strategies=[sid], param_overrides={sid: {ad: not d}},
                               filter_overrides=None))
        if rapor.get("error"):
            hatalar[ad] = rapor["error"]
            continue
        k = karsilastir(base, _ozet(_trades(rapor, sid), tf, n_kosu), f"{ad}={not d}")
        bulgular[ad] = {"tur": "parametre", "varsayilan": d, "denenen": not d, **k}
    for fid in sorted(filtreler):
        rapor = runner(replace(spec, variant="BASE", strategies=[sid], param_overrides=None,
                               filter_overrides={sid: {fid: {"enabled": False}}}))
        if rapor.get("error"):
            hatalar[f"opt_filters.{fid}"] = rapor["error"]
            continue
        k = karsilastir(base, _ozet(_trades(rapor, sid), tf, n_kosu), f"{fid}=kapalı")
        bulgular[f"opt_filters.{fid}"] = {"tur": "filtre", "varsayilan": True, "denenen": False, **k}

    olculen = {k: v for k, v in bulgular.items() if v["durum"] == "OLCULDU"}
    # "Etkisiz" eşiği YOK: net ve işlem sayısı BİREBİR aynıysa kural hiç tetiklenmemiş demektir — bu bir yorum
    # değil, gözlemdir. Küçük farklar yoruma açıktır ve kullanıcıya bırakılır.
    etkisiz = [k for k, v in olculen.items()
               if v["net_degisim_yuzde"] == 0 and v["varyant_islem"] == v["base_islem"]]
    iyilesen = sorted(((k, v["net_degisim_yuzde"]) for k, v in olculen.items() if v["net_degisim_yuzde"] > 0),
                      key=lambda x: -x[1])
    return {
        "strategy_id": sid, "kosu_sayisi": n_kosu, "base": base,
        "kurallar": bulgular, "hatalar": hatalar,
        "etkisiz_kurallar": etkisiz,
        "kapatinca_iyilesen": [{"kural": k, "net_degisim_yuzde": y} for k, y in iyilesen],
        "olculemeyen": [k for k, v in bulgular.items() if v["durum"] == "UNRATED"],
        "not": "Ablasyon ölçer, karar vermez: kural kaldırmayı önermez, eşik koymaz. 'Etkisiz' yalnız net ve "
               "işlem sayısı BİREBİR aynı olduğunda yazılır (kural hiç tetiklenmemiş); küçük farklar yoruma "
               "açıktır. Kapatınca iyileşen kural, o dönemde zarar vermiş demektir — başka dönemde koruyabilir.",
    }


# ---------------------------------------------------------------- VAL-06: takip stopu ızgarası
# Varsayılan ızgara. Küçük tutuldu: her hücre bir backtest koşusudur (OFF + 3×2 = 7 koşu). Kullanıcı genişletebilir.
TRAIL_AKTIVASYON = (0.5, 0.75, 1.0)
TRAIL_ATR = (0.75, 1.5)


def trailing_izgarasi(spec: BacktestSpec, sid: str, *, aktivasyon=TRAIL_AKTIVASYON, atr=TRAIL_ATR,
                      tf: str | None = None, runner=backtest_run) -> dict:
    """VAL-06: takip stopu KAPALI ile aktivasyon × ATR çarpanı kombinasyonlarını karşılaştırır.

    Ölçüt OFF'tur, çünkü sorulan şey "takip stopu katkı sağlıyor mu": eğer hiçbir hücre OFF'u geçmiyorsa takip
    stopu bu dönemde işe yaramamıştır. En iyi hücre bildirilir ama ÖNERİLMEZ — ızgaranın en iyisini seçmek
    aşırı uyumun kendisidir; bu yüzden denenen hücre sayısı DSR'ye geçer ve raporda açıkça yazılır.
    """
    if not aktivasyon or not atr:
        return {"strategy_id": sid, "error": "ızgara boş: en az bir aktivasyon ve bir ATR çarpanı gerekir"}
    for ad, dizi, lo, hi in (("aktivasyon", aktivasyon, 0.1, 10.0), ("atr", atr, 0.1, 10.0)):
        kotu = [v for v in dizi if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi]
        if kotu:
            return {"strategy_id": sid, "error": f"{ad} değerleri {lo}-{hi} arası sayı olmalı: {kotu}"}

    hucreler = [(a, m) for a in aktivasyon for m in atr]
    n_kosu = 1 + len(hucreler)
    off = runner(replace(spec, variant="BASE", strategies=[sid], trailing_overrides={"enabled": False}))
    if off.get("error"):
        return {"strategy_id": sid, "error": f"OFF koşusu başarısız: {off['error']}"}
    base = _ozet(_trades(off, sid), tf, n_kosu)

    sonuc, hatalar = {}, {}
    for a, m in hucreler:
        ad = f"aktivasyon={a}R,atr={m}"
        rapor = runner(replace(spec, variant="BASE", strategies=[sid],
                               trailing_overrides={"enabled": True, "activation_r": a, "atr_mult": m}))
        if rapor.get("error"):
            hatalar[ad] = rapor["error"]
            continue
        k = karsilastir(base, _ozet(_trades(rapor, sid), tf, n_kosu), ad)
        sonuc[ad] = {"activation_r": a, "atr_mult": m, **k}

    olculen = {k: v for k, v in sonuc.items() if v["durum"] == "OLCULDU"}
    siralama = sorted(({"hucre": k, "activation_r": v["activation_r"], "atr_mult": v["atr_mult"],
                        "net_degisim_yuzde": v["net_degisim_yuzde"], "varyant_net": v["varyant_net"]}
                       for k, v in olculen.items()), key=lambda x: -x["net_degisim_yuzde"])
    return {
        "strategy_id": sid, "olcut": "OFF (takip stopu kapalı)", "kosu_sayisi": n_kosu,
        "izgara": {"aktivasyon_r": list(aktivasyon), "atr_mult": list(atr), "hucre": len(hucreler)},
        "off": base, "hucreler": sonuc, "hatalar": hatalar,
        "siralama": siralama,
        "off_u_gecen": [h for h in siralama if h["net_degisim_yuzde"] > 0],
        "en_iyi": siralama[0] if siralama else None,
        "olculemeyen": [k for k, v in sonuc.items() if v["durum"] == "UNRATED"],
        "not": "Ölçüt OFF'tur: hiçbir hücre OFF'u geçmiyorsa takip stopu bu dönemde katkı sağlamamıştır. "
               "En iyi hücre bildirilir ama ÖNERİLMEZ — ızgaranın en iyisini seçmek aşırı uyumun kendisidir. "
               f"Denenen hücre sayısı ({len(hucreler)}) DSR'ye geçer; tek bir hücrenin öne çıkması tesadüf "
               "olabilir. Karar kullanıcınındır; takip stopu ayarını bu rapor DEĞİŞTİRMEZ.",
    }


# ---------------------------------------------------------------- VAL-04: bütçe ve karne birleştirme
# Bir aracın koşu sayısı önceden bilinebilir; bütçe aşılacaksa araç HİÇ koşulmaz (yarım koşu yanıltıcıdır).
ARAC_SIRASI = ("varyant", "ablasyon", "parametre", "trailing")


def kosu_maliyeti(spec: BacktestSpec, sid: str, *, varyantlar=VARSAYILAN, yuzde: float = 20.0,
                  aktivasyon=TRAIL_AKTIVASYON, atr=TRAIL_ATR, parametreler=None) -> dict:
    """Her aracın kaç backtest koşusu tutacağı. Bütçe kararı bu sayılara göre verilir, koşarken değil."""
    prm = _sayisal_parametreler(sid)
    if parametreler:
        prm = {k: v for k, v in prm.items() if k in parametreler}
    bools = _boolean_parametreler(sid)
    filtreler = _etkin_filtreler(spec, sid)
    return {
        "varyant": len(varyantlar),                       # BASE dahil
        "ablasyon": (1 + len(bools) + len(filtreler)) if (bools or filtreler) else 0,
        "parametre": (1 + 2 * len(prm)) if prm else 0,
        "trailing": 1 + len(aktivasyon) * len(atr),
    }


def tam_kosu(spec: BacktestSpec, sid: str, *, butce: int = 40, tf: str | None = None, runner=backtest_run,
             araclar=ARAC_SIRASI, varyantlar=VARSAYILAN, yuzde: float = 20.0,
             aktivasyon=TRAIL_AKTIVASYON, atr=TRAIL_ATR, parametreler=None) -> dict:
    """VAL-04: bütün VAL araçlarını tek bütçe altında koşar ve TEK karne üretir.

    Neden gerekli: araçlar ayrı ayrı koşulduğunda her biri DSR'ye yalnız KENDİ deneme sayısını bildirir. Oysa
    dördü birlikte koşulduğunda onlarca ayar denenmiş olur ve DSR bunu bilmezse Sharpe aşırı iyimser çıkar —
    "çok şey dene, en iyisini göster" hatası tam olarak budur. Burada toplam koşu sayısı sayılır ve karnedeki
    DSR o sayıyla hesaplanır.

    Bütçe aşılırsa araç YARIM koşulmaz, hiç koşulmaz ve `atlanan` listesinde sebebiyle görünür. Ölçülmeyen hiçbir
    şey rapordan düşmez: atlanan araç da, UNRATED varyant da raporda kalır.
    """
    bilinmeyen = [a for a in araclar if a not in ARAC_SIRASI]
    if bilinmeyen:
        return {"strategy_id": sid, "error": f"bilinmeyen araç: {bilinmeyen}; geçerli olanlar: {ARAC_SIRASI}"}
    if butce < 2:
        return {"strategy_id": sid, "error": f"bütçe en az 2 koşu olmalı (verilen: {butce})"}

    maliyet = kosu_maliyeti(spec, sid, varyantlar=varyantlar, yuzde=yuzde, aktivasyon=aktivasyon, atr=atr,
                            parametreler=parametreler)
    secilen, atlanan, harcanan = [], {}, 0
    for ad in araclar:
        m = maliyet.get(ad, 0)
        if m == 0:
            atlanan[ad] = "bu strateji için koşulacak bir şey yok (kural/parametre bulunamadı)"
        elif harcanan + m > butce:
            atlanan[ad] = f"bütçe yetmedi: {m} koşu gerekiyor, kalan {butce - harcanan}"
        else:
            secilen.append(ad)
            harcanan += m

    # DSR'ye geçecek toplam deneme sayısı: GERÇEKTEN koşulan her şey. Atlanan araç sayılmaz (denenmedi).
    toplam = harcanan
    sayac = {"n": 0}

    def sayan_runner(sp):
        sayac["n"] += 1
        return runner(sp)

    def _dsr_li(fn, **kw):
        """Araçları toplam deneme sayısıyla koştur: her araç kendi sayısını değil, bütünün sayısını kullanır."""
        return fn(spec, sid, tf=tf, runner=sayan_runner, **kw)

    sonuc = {}
    if "varyant" in secilen:
        sonuc["varyant"] = _dsr_li(kosu, varyantlar=varyantlar)
    if "ablasyon" in secilen:
        sonuc["ablasyon"] = _dsr_li(ablasyon)
    if "parametre" in secilen:
        sonuc["parametre"] = _dsr_li(param_taramasi, yuzde=yuzde, parametreler=parametreler)
    if "trailing" in secilen:
        sonuc["trailing"] = _dsr_li(trailing_izgarasi, aktivasyon=aktivasyon, atr=atr)

    base_rapor = runner(replace(spec, variant="BASE", strategies=[sid]))
    birlesik_karne = None
    if not base_rapor.get("error"):
        birlesik_karne = karne(base_rapor, sid, denenen_varyant=max(1, toplam), tf=tf,
                               varyant_raporu=sonuc.get("varyant"))

    hatalar = {a: r["error"] for a, r in sonuc.items() if r.get("error")}
    olculemeyen = {a: r.get("olculemeyen") for a, r in sonuc.items() if r.get("olculemeyen")}
    return {
        "strategy_id": sid,
        "butce": butce, "planlanan_kosu": maliyet, "harcanan_kosu_plani": harcanan,
        "gercek_kosu": sayac["n"] + (0 if base_rapor.get("error") else 1),
        "kosulan_araclar": secilen, "atlanan_araclar": atlanan,
        "dsr_deneme_sayisi": max(1, toplam),
        "sonuclar": sonuc, "hatalar": hatalar, "olculemeyen": olculemeyen,
        "karne": birlesik_karne,
        "karne_hatasi": base_rapor.get("error"),
        "not": "Tek bütçe, tek karne. DSR toplam deneme sayısıyla hesaplanır: araçlar ayrı koşulsaydı her biri "
               "yalnız kendi denemesini bildirir ve Sharpe aşırı iyimser çıkardı. Bütçe yetmeyen araç YARIM "
               "koşulmaz, hiç koşulmaz ve sebebiyle raporda kalır. Atlanan araç ve UNRATED varyant rapordan "
               "DÜŞMEZ — ölçülmeyen şey 'sorun yok' değil 'ölçülmedi'dir.",
    }


# ---------------------------------------------------------------- VAL-05: rastgele giriş ve al-tut
RASTGELE_TUR = 200          # kaç rastgele evren kurulacak (dağılım için; 200 tur yüzdelik için yeterli)
RASTGELE_TOHUM = 20261229   # sabit tohum: aynı veriyle aynı sonuç (tekrarlanabilirlik)


def _islem_profili(trades: list[dict], bar_ms: int) -> dict:
    """Stratejinin işlem profili: kaç işlem, ne kadar tutuyor, hangi yöne, ne büyüklükte, ne maliyetle.

    Rastgele girişin ADİL olması bu profile bağlı: aynı sayıda, aynı süreyle, aynı yön dağılımıyla, aynı
    büyüklükte ve aynı maliyetle girilmeli. Maliyet yüklenmezse rastgele giriş haksız avantaj alır.
    """
    if not trades:
        return {"durum": "UNRATED", "neden": "işlem yok"}
    sureler = [t["duration_ns"] / 1e6 for t in trades if isinstance(t.get("duration_ns"), (int, float))]
    if not sureler:
        sureler = [(t["at_ms"] - t["opened_ms"]) for t in trades
                   if isinstance(t.get("at_ms"), (int, float)) and isinstance(t.get("opened_ms"), (int, float))]
    notional = [abs(t["notional_usdt"]) for t in trades if isinstance(t.get("notional_usdt"), (int, float))]
    maliyet = [m for m in (_maliyet_of(t) for t in trades) if m is not None]
    shortlar = sum(1 for t in trades if str(t.get("side", "")).upper().startswith("S"))
    eksik = [ad for ad, v in (("süre", sureler), ("büyüklük", notional)) if not v]
    if eksik:
        return {"durum": "UNRATED", "neden": f"işlem kaydında {', '.join(eksik)} alanı yok: "
                                             f"rastgele giriş adil kurulamaz (tahmin EDİLMEZ)"}
    ort_bar = max(1, round(sum(sureler) / len(sureler) / bar_ms))
    return {"durum": "OK", "islem": len(trades), "ortalama_bar": ort_bar,
            "ortalama_notional": round(sum(notional) / len(notional), 4),
            "short_orani": round(shortlar / len(trades), 4),
            "ortalama_maliyet": (round(sum(maliyet) / len(maliyet), 6) if maliyet else None),
            "maliyeti_olmayan_islem": len(trades) - len(maliyet)}


def _maliyet_of(t: dict):
    from nmemobot.research.proof import _maliyet
    return _maliyet(t)


def rastgele_giris(mumlar: list[dict], profil: dict, *, tur: int = RASTGELE_TUR,
                   tohum: int = RASTGELE_TOHUM) -> dict:
    """Stratejinin profiliyle aynı ama ZAMANLAMASI rastgele evrenler kurar.

    Her turda `islem` adet rastgele giriş noktası seçilir, `ortalama_bar` kadar tutulur, yön `short_orani` ile
    atanır, büyüklük ve maliyet stratejininkiyle aynıdır. Çıktı bir DAĞILIMDIR: stratejinin neti bu dağılımın
    neresinde duruyor? Yüzdelik 50 ise strateji rastgele girişten ayırt edilemiyor demektir.
    """
    import random

    if profil.get("durum") != "OK":
        return {"durum": "UNRATED", "neden": profil.get("neden", "profil yok")}
    n_bar = len(mumlar)
    gerekli = profil["ortalama_bar"] + 1
    if n_bar < gerekli * 2:
        return {"durum": "UNRATED", "neden": f"mum yetersiz: {n_bar} bar, en az {gerekli * 2} gerekiyor"}
    kapanis = [m["close"] for m in mumlar]
    if any(not isinstance(c, (int, float)) or c <= 0 for c in kapanis):
        return {"durum": "UNRATED", "neden": "mum kapanışlarında geçersiz değer var (sıfır/negatif/eksik)"}

    rnd = random.Random(tohum)
    T, N = profil["ortalama_bar"], profil["islem"]
    notional, maliyet = profil["ortalama_notional"], (profil.get("ortalama_maliyet") or 0.0)
    netler = []
    for _ in range(tur):
        toplam = 0.0
        for _ in range(N):
            i = rnd.randrange(0, n_bar - T)
            yon = -1.0 if rnd.random() < profil["short_orani"] else 1.0
            toplam += yon * notional * (kapanis[i + T] / kapanis[i] - 1.0) - maliyet
        netler.append(toplam)
    netler.sort()
    return {"durum": "OK", "tur": tur, "tohum": tohum, "islem_basina_bar": T,
            "maliyet_yuklendi": maliyet > 0,
            "maliyet_yuklenmedi_uyari": (None if maliyet > 0 else
                                         "işlem kaydında maliyet yok: rastgele girişe maliyet yüklenmedi, "
                                         "karşılaştırma rastgele girişin LEHİNE yanlıdır"),
            "ortanca": round(netler[tur // 2], 4), "en_dusuk": round(netler[0], 4),
            "en_yuksek": round(netler[-1], 4),
            "y05": round(netler[int(tur * 0.05)], 4), "y95": round(netler[int(tur * 0.95)], 4),
            "_netler": netler}


def al_tut(mumlar: list[dict], profil: dict) -> dict:
    """Dönem başında al, sonunda sat. Stratejinin ortalama büyüklüğü ve iki işlemlik maliyetiyle."""
    if profil.get("durum") != "OK":
        return {"durum": "UNRATED", "neden": profil.get("neden", "profil yok")}
    if len(mumlar) < 2:
        return {"durum": "UNRATED", "neden": "en az iki mum gerekiyor"}
    ilk, son = mumlar[0].get("close"), mumlar[-1].get("close")
    if not all(isinstance(x, (int, float)) and x > 0 for x in (ilk, son)):
        return {"durum": "UNRATED", "neden": "ilk/son kapanış geçersiz"}
    getiri = son / ilk - 1.0
    maliyet = (profil.get("ortalama_maliyet") or 0.0) * 2          # giriş + çıkış
    return {"durum": "OK", "getiri_yuzde": round(getiri * 100, 3),
            "net": round(profil["ortalama_notional"] * getiri - maliyet, 4),
            "varsayim": "stratejinin ortalama pozisyon büyüklüğü, tek pozisyon, iki işlemlik maliyet; "
                        "kaldıraç ve bileşik getiri YOK"}


def olcut_karsilastirma(rapor: dict, sid: str, mumlar: list[dict], *, bar_ms: int = 900_000,
                        tur: int = RASTGELE_TUR, tohum: int = RASTGELE_TOHUM) -> dict:
    """VAL-05: stratejinin netini rastgele giriş dağılımı ve al-tut ile karşılaştırır.

    `yuzdelik`: stratejinin neti rastgele dağılımın kaçıncı yüzdeliğinde. 50 civarı "rastgele girişten ayırt
    edilemiyor" demektir; yüksek yüzdelik tek başına yeterli değildir (dağılımın genişliğine de bakılır).
    Bu fonksiyon da ölçer, karar vermez.
    """
    trades = _trades(rapor, sid)
    profil = _islem_profili(trades, bar_ms)
    if profil.get("durum") != "OK":
        return {"strategy_id": sid, "durum": "UNRATED", "neden": profil["neden"], "profil": profil}
    strateji_net = sum(_netler(trades))
    rg = rastgele_giris(mumlar, profil, tur=tur, tohum=tohum)
    at = al_tut(mumlar, profil)
    out = {"strategy_id": sid, "durum": "OK", "profil": profil,
           "strateji_net": round(strateji_net, 4), "rastgele_giris": {k: v for k, v in rg.items()
                                                                     if k != "_netler"},
           "al_tut": at,
           "not": "Ölçer, karar vermez. Yüzdelik 50 civarı: strateji rastgele girişten ayırt edilemiyor. Yüksek "
                  "yüzdelik tek başına yetmez — dağılımın genişliğine ve örneklem sayısına da bakılır. Al-tut "
                  "karşılaştırması tek pozisyon ve kaldıraçsız varsayımla yapılır.",
           }
    if rg.get("durum") == "OK":
        netler = rg["_netler"]
        altta = sum(1 for x in netler if x < strateji_net)
        out["yuzdelik"] = round(altta / len(netler) * 100, 1)
        out["rastgele_giristen_iyi_mi"] = strateji_net > rg["ortanca"]
        out["y95_uzerinde_mi"] = strateji_net > rg["y95"]
    if at.get("durum") == "OK":
        out["al_tuttan_iyi_mi"] = strateji_net > at["net"]
    return out
