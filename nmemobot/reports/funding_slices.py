"""Funding dilimleri: «funding oranı şu aralıktayken açılan işlemler nasıl bitti?» (28.12.2026)

Amaç, bir eşiği UYDURMADAN bulmak. Kullanıcı funding/OI bağlamının kararlara doğrudan etki etmesini istiyor; bunun
için "funding ne kadar aşırıysa yeni giriş açılmasın" gibi bir eşik gerekir. Eşiği gölgede günlerce beklemeden
backtest'ten çıkarmak mümkün: funding geçmişi backtest'te zaten var (BacktestSpec.funding).

Yön ayrımı şart: pozitif funding'de LONG öder, SHORT alır. Bu yüzden her dilim yöne göre de kırılır; birleştirilmiş
sayı iki zıt etkiyi birbirine yedirir.

Salt okuma: işlem defterindeki kapanışlar sayılır, hiçbir şey yeniden hesaplanmaz. Funding kaydı olmayan sembol
SIFIR SAYILMAZ — işlem "funding_bilinmiyor" kovasına düşer ve dilimlere karışmaz.

Dilimler funding oranının baz puanı (1 bps = %0.01) cinsinden; Binance USD-M'de tipik oran ±1 bps civarındadır.
"""
from __future__ import annotations

from bisect import bisect_right

MIN_ORNEKLEM = 20                 # bu sayının altındaki dilim UNRATED (diğer raporlarla aynı eşik)

# (alt_sinir_bps, etiket) — alt sınır dahil, üst sınır bir sonrakinin altıdır.
DILIMLER = ((-1e9, "<= -5 bps (çok negatif)"), (-5.0, "-5 .. -1 bps (negatif)"), (-1.0, "-1 .. +1 bps (nötr)"),
            (1.0, "+1 .. +5 bps (pozitif)"), (5.0, ">= +5 bps (çok pozitif)"))
_SINIRLAR = [d[0] for d in DILIMLER]


def _dilim(bps: float) -> str:
    return DILIMLER[max(0, bisect_right(_SINIRLAR, bps) - 1)][1]


def oran_at(funding: dict, sym: str, ms: int) -> float | None:
    """İşlem açılışında GEÇERLİ olan son funding oranı. Kayıt yoksa None (sıfır değil)."""
    rows = funding.get(sym) if funding else None
    if not rows:
        return None
    gecmis = [r for r in rows if int(r[0]) <= ms]
    return float(gecmis[-1][1]) if gecmis else None


def _kova() -> dict:
    return {"islem": 0, "net": 0.0, "kazanan": 0, "kar": 0.0, "zarar": 0.0}


def _ekle(k: dict, net: float) -> None:
    k["islem"] += 1
    k["net"] += net
    if net > 0:
        k["kazanan"] += 1
        k["kar"] += net
    else:
        k["zarar"] += -net


def _ozetle(k: dict) -> dict:
    n = k["islem"]
    if n == 0:
        return {"islem": 0, "durum": "UNRATED", "neden": "ISLEM_YOK"}
    pf = (k["kar"] / k["zarar"]) if k["zarar"] > 0 else None
    out = {"islem": n, "net_usdt": round(k["net"], 4), "kazanma_orani": round(k["kazanan"] / n, 4),
           "profit_factor": None if pf is None else round(pf, 3),
           "ortalama_net": round(k["net"] / n, 4)}
    if n < MIN_ORNEKLEM:
        out.update(durum="UNRATED", neden=f"ORNEKLEM_YETERSIZ ({n} < {MIN_ORNEKLEM})")
    elif pf is None:
        out.update(durum="UNRATED", neden="ZARAR_YOK (profit factor tanımsız)")
    else:
        out.update(durum="RATED")
    return out


def analiz(closed: list[dict], funding: dict | None) -> dict:
    """Kapanan işlemleri açılış anındaki funding oranına göre diliml[er]e ayırır.

    closed: position_closed kayıtları (sym|s, side, net, opened_ms|entry_ms)
    funding: {SEMBOL: [(fundingTime_ms, oran)]} — BacktestSpec.funding ile aynı biçim
    """
    if not funding:
        return {"durum": "UNRATED", "neden": "FUNDING_VERISI_YOK",
                "not": "funding geçmişi olmadan dilim kurulamaz; eksik veri sıfır sayılmaz"}
    dilim_all = {d[1]: _kova() for d in DILIMLER}
    dilim_yon = {d[1]: {"LONG": _kova(), "SHORT": _kova()} for d in DILIMLER}
    bilinmiyor, oranlar = _kova(), []
    for r in closed:
        sym = r.get("sym") or r.get("s")
        ms = r.get("opened_ms") or r.get("entry_ms")
        try:
            net = float(r.get("net") or 0.0)
        except (TypeError, ValueError):
            continue
        if not sym or ms is None:
            _ekle(bilinmiyor, net)
            continue
        oran = oran_at(funding, sym, int(ms))
        if oran is None:
            _ekle(bilinmiyor, net)                       # funding kaydı yok: dilimlere KARIŞMAZ
            continue
        bps = oran * 10_000
        oranlar.append(bps)
        d = _dilim(bps)
        _ekle(dilim_all[d], net)
        yon = str(r.get("side") or "").upper()
        if yon in ("LONG", "SHORT"):
            _ekle(dilim_yon[d][yon], net)
    return {"durum": "OK", "esik_notu": esik_notu(dilim_yon),
            "dilimler": {d: {**_ozetle(dilim_all[d]), "yon": {y: _ozetle(dilim_yon[d][y]) for y in ("LONG", "SHORT")}}
                         for d in dilim_all},
            "funding_bilinmiyor": _ozetle(bilinmiyor),
            "olculen_oran": ({"en_dusuk_bps": round(min(oranlar), 3), "en_yuksek_bps": round(max(oranlar), 3),
                              "ortalama_bps": round(sum(oranlar) / len(oranlar), 3)} if oranlar else None),
            "not": "salt okuma: defterdeki kapanışlar sayıldı. Yön ayrımı şart: pozitif funding'de LONG öder, "
                   "SHORT alır. Eşik ancak RATED dilimlerden çıkarılır; UNRATED dilime bakıp kural yazılmaz."}


def esik_notu(dilim_yon: dict) -> dict:
    """Eşik önerilebilir mi? Yalnız RATED ve net ZARARDA olan dilim/yön çiftlerini bildirir — kural yazmaz.

    Bilinçli olarak eşik DÖNDÜRMEZ: hangi eşiğin uygulanacağı kullanıcının kararı (ayarı yalnız o değiştirir).
    """
    adaylar = []
    for d, yonler in dilim_yon.items():
        for y, k in yonler.items():
            o = _ozetle(k)
            if o.get("durum") == "RATED" and o["net_usdt"] < 0:
                adaylar.append({"dilim": d, "yon": y, "islem": o["islem"], "net_usdt": o["net_usdt"],
                                "profit_factor": o["profit_factor"]})
    adaylar.sort(key=lambda x: x["net_usdt"])
    return {"zararli_rated_dilimler": adaylar,
            "karar": "eşik önerilmedi: kuralı ve eşiği kullanıcı belirler (UI)" if adaylar else
                     "RATED ve net zararda dilim yok: funding eşiği için kanıt yok",
            "uyari": "bir dilimin zararda olması funding'in SEBEP olduğunu göstermez; aynı dönemde başka etkenler de "
                     "vardı. Eşik koymadan önce aynı dilimi başka bir dönemde doğrulamak gerekir."}
