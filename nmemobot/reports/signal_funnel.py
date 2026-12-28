# Kaynak: wolcady/Memobot reports/signal_diag.py @ 4513deb (SADELEŞTİRİLDİ; 8 aşamalı huni fikri aynı, kod yeniden
# yazıldı: eski sürüm orchestrator'ın SQLite `run` kayıtları üzerinde SQL koşuyordu, N-Memobot'ta kaynak kendi
# jsonl defterleridir ve "enabled"/"data" ayrı aşama değil, sinyal kaydının status alanıdır).
"""«Strateji X neden işlem açmadı?» — kayıtlı verilerden huni.

SALT OKUMA. Bar döngüsü, stratejiler, koordinatör, risk ve emir yolu burayı ÇAĞIRMAZ; yeni değerlendirme yapılmaz,
tek bir API isteği atılmaz. Her sayı, zaten yazılmış kayıtların sayımıdır:

  data/strategy/funnel_counters.json  her DEĞERLENDİRME sayacı (ilk üç aşamanın gerçek sayıları)
  data/strategy/signals.jsonl      SİNYAL ÜRETİLEN barlar: status, result, reason_codes (sinyal sonrası aşamalar)
  data/strategy/coordinator.jsonl  her sembol kararı: decision_status, strategy_id (kazanan), rejected, reason_codes
  data/ledger/trades_*.jsonl       risk kararları (risk_decision) ve açılan pozisyonlar (position_opened)

ÖNEMLİ: `signals.jsonl` yalnız sinyal üretilen barları tutar (StrategyHost kaydı yalnız yayın anında yazar), bu
yüzden ilk üç aşama `funnel_counters.json` sayaçlarından okunur. Sayaç yoksa o aşamalar UNRATED olur — sinyal
kayıtlarından "değerlendirildi" sayısı çıkarmak yanıltır (sinyalsiz barlar orada hiç yoktur).

Bir (strateji, bar) satırı aşamalara sırayla girer ve ilk reddedildiği yerde durur:

  degerlendirildi  giren: her sinyal kaydı.  reddeden: status EVALUATED ve WARMUP dışında bir şey
                   (DATA_INVALID, PAUSED …) — ısınma AYRI aşamadır, burada reddedilmez.
  isinma           reddeden: status WARMUP ya da reason_codes'ta WARMUP / HTF_WARMUP.
  ham_sinyal       geçen: result LONG/SHORT (isteğe bağlı filtreler NONE'a çevirmiş olsa da ham sinyal sayılır).
  istege_bagli     reddeden: OPT_FILTER_BLOCKED:* / OPT_CONFIRM_*.  Hiç filtre görülmediyse UNRATED (FILTRE_YOK).
  koordinator      geçen: o sembolün kararında kazanan bu strateji.  reddeden: başka strateji kazandı ya da karar
                   açılmadı (NO_ELIGIBLE, SCORE_MARGIN_BELOW_THRESHOLD, haber kapısı …).
  risk             geçen: APPROVED / APPROVED_REDUCED.  reddeden: risk motorunun kendi gerekçe kodları.
  emir             geçen: defterde position_opened.  Risk onayı verip emir açılmadıysa burada durur.

Payda sıfırsa oran **None** ve durum UNRATED'dir (sıfır sayılmaz). Tanınmayan gerekçe kodları
`bilinmeyen_kodlar`'a düşer; bir kod elendiği için sessizce yutulmaz.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

SEMA = "HUNI.v1"
ASAMALAR = ("degerlendirildi", "isinma", "ham_sinyal", "istege_bagli", "koordinator", "risk", "emir")
ETIKET = {"degerlendirildi": "Değerlendirildi", "isinma": "Isınma", "ham_sinyal": "Ham sinyal",
          "istege_bagli": "İsteğe bağlı filtre", "koordinator": "Koordinatör", "risk": "Risk", "emir": "Emir"}

ISINMA = frozenset({"WARMUP", "HTF_WARMUP"})
FILTRE_RE = re.compile(r"^(OPT_FILTER_BLOCKED|OPT_CONFIRM_)")
VERI_RE = re.compile(r"(_DATA_MISSING|_HISTORY_INSUFFICIENT|_UNKNOWN|_STALE|_INCOMPLETE)$|^(DATA_|INSUFFICIENT_DATA$)")
ONAY = frozenset({"APPROVED", "APPROVED_REDUCED"})
# Koordinatör kaydında "kazanan" alanı; strateji seçilmediyse karar kodları burada toplanır.
KOORD_ACILDI = frozenset({"INTENT", "OPEN", "REPLACE", "REVERSE"})


def _satirlar(f: Path, limit: int | None = None) -> list[dict]:
    """jsonl oku; bozuk satır atlanır (sayısı ayrıca bildirilir), dosya yoksa boş liste."""
    out: list[dict] = []
    try:
        with open(f, encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    out.append({"_bozuk": True})
    except OSError:
        return []
    return out[-limit:] if limit else out


def _asama(giren: int, gecen: int, gerekceler: Counter, *, unrated: str | None = None) -> dict:
    """Bir aşamanın kutusu. Payda sıfır ya da kaynak yoksa oran None + UNRATED (sıfır sayılmaz)."""
    if unrated or giren == 0:
        return {"giren": giren, "gecen": gecen, "reddedilen": giren - gecen, "oran": None,
                "durum": "UNRATED", "neden": unrated or "GIRDI_YOK", "gerekceler": {}}
    return {"giren": giren, "gecen": gecen, "reddedilen": giren - gecen, "oran": round(gecen / giren, 4),
            "durum": "OK", "neden": None, "gerekceler": dict(gerekceler.most_common(6))}


def _sayaclar(d: Path) -> dict:
    """funnel_counters.json: her strateji DEĞERLENDİRMESİNİN sayaçları (signals.jsonl'da olmayan sinyalsiz barlar)."""
    try:
        v = json.loads((d / "strategy" / "funnel_counters.json").read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def huni(data_dir: str | Path, sidler: list[str] | None = None, limit_sinyal: int = 200_000) -> dict:
    """Her strateji için huni. Dönüş: {"sema", "kaynaklar", "stratejiler": {sid: {"asamalar": {...}, ...}}}"""
    d = Path(data_dir)
    sayac = _sayaclar(d)
    sinyaller = _satirlar(d / "strategy" / "signals.jsonl", limit_sinyal)
    kararlar = _satirlar(d / "strategy" / "coordinator.jsonl")
    defter: list[dict] = []
    for f in sorted((d / "ledger").glob("trades_*.jsonl")) if (d / "ledger").exists() else []:
        defter += _satirlar(f)

    bozuk = sum(1 for r in sinyaller if r.get("_bozuk")) + sum(1 for r in kararlar if r.get("_bozuk"))
    sinyaller = [r for r in sinyaller if not r.get("_bozuk")]
    kararlar = [r for r in kararlar if not r.get("_bozuk")]

    kazanan = Counter()                       # sid -> koordinatörün seçtiği karar sayısı
    karar_kodu = Counter()                    # strateji seçilmeyen kararların gerekçeleri
    for r in kararlar:
        sid = r.get("strategy_id")
        if r.get("decision_status") in KOORD_ACILDI and sid:
            kazanan[sid] += 1
        else:
            for c in r.get("reason_codes") or []:
                karar_kodu[str(c)] += 1

    risk_onay, risk_red, acilan = Counter(), {}, Counter()
    for r in defter:
        t = r.get("t")
        if t == "risk_decision":
            sid = r.get("strategy_id") or r.get("src")
            if r.get("decision") in ONAY:
                risk_onay[sid] += 1
            else:
                risk_red.setdefault(sid, Counter()).update(str(c) for c in (r.get("reasons") or []) or ["BELİRTİLMEMİŞ"])
        elif t in ("position_opened", "entry_filled"):
            acilan[r.get("strategy_id") or r.get("src")] += 1

    bilinmeyen: Counter = Counter()
    hepsi = sidler or sorted({r.get("sid") for r in sinyaller if r.get("sid")} |
                             {k for k in sayac if not k.startswith("_")})
    out: dict[str, dict] = {}
    for sid in hepsi:
        kayit = [r for r in sinyaller if r.get("sid") == sid]
        n = len(kayit)
        c = {k: int(v) for k, v in (sayac.get(sid) or {}).items() if isinstance(v, (int, float))}
        if n == 0 and not c:
            out[sid] = {"asamalar": {a: _asama(0, 0, Counter(), unrated="DEGERLENDIRME_KAYDI_YOK") for a in ASAMALAR},
                        "ozet": "bu pencerede hiç değerlendirme kaydı yok", "kayit": 0, "degerlendirme": 0}
            continue
        if c:                                           # SAYAÇ VARSA ilk üç aşama ondan: gerçek değerlendirme sayıları
            deg = c.get("degerlendirme", 0) - c.get("isinma_beslemesi", 0)
            durum_red = Counter({k.split(":", 1)[1]: v for k, v in c.items() if k.startswith("durum:")})
            durum_red["cikti_yok"] = c.get("cikti_yok", 0)
            durum_red = Counter({k: v for k, v in durum_red.items() if v})
            gecen1 = deg - sum(durum_red.values())
            isinma_red = Counter({"WARMUP": c.get("isinma", 0)}) if c.get("isinma") else Counter()
            gecen2 = gecen1 - c.get("isinma", 0)
            ham_red = Counter({k.split(":", 1)[1]: v for k, v in c.items() if k.startswith("neden:")})
            if not ham_red and c.get("sinyalsiz"):
                ham_red["SINYAL_YOK"] = c["sinyalsiz"]
            gecen3 = c.get("sinyal", 0) + c.get("filtre_kesti", 0)   # filtrelenen de HAM sinyaldi
            ilk_uc = {"degerlendirildi": _asama(deg, gecen1, durum_red),
                      "isinma": _asama(gecen1, gecen2, isinma_red),
                      "ham_sinyal": _asama(gecen2, gecen3, ham_red)}
        else:
            ilk_uc = None

        kodlar = [[str(c) for c in (r.get("reason_codes") or [])] for r in kayit]
        durum = [r.get("status") or "EVALUATED" for r in kayit]
        sonuc = [r.get("result") or "NONE" for r in kayit]

        # 1) değerlendirildi: ısınma AYRI aşamadır, burada reddedilmez — veri/durum engelleri ayrılır.
        degerlendirildi_red = Counter()
        gecen1 = 0
        calisti = []                                           # ısınma aşamasına girecek satırların indeksleri
        for i, (st, ks) in enumerate(zip(durum, kodlar)):
            if st in ("EVALUATED", "WARMUP"):
                gecen1 += 1
                calisti.append(i)
            else:
                degerlendirildi_red[st] += 1
                for k in ks:
                    if VERI_RE.search(k):
                        degerlendirildi_red[k] += 1

        # 2) ısınma: status WARMUP ya da reason_codes'ta WARMUP / HTF_WARMUP
        isinma_red = Counter()
        gectiler = []
        for i in calisti:
            isinma_kod = ISINMA & set(kodlar[i])
            if durum[i] == "WARMUP" or isinma_kod:
                isinma_red[next(iter(isinma_kod), "WARMUP")] += 1
            else:
                gectiler.append(i)
        gecen2 = len(gectiler)

        # 3) ham sinyal: filtre NONE'a çevirmiş olsa da sinyal vardı sayılır
        ham_red, gecen3, filtre_gorulen, sinyalli = Counter(), 0, 0, []
        for i in gectiler:
            filtreli = [k for k in kodlar[i] if FILTRE_RE.match(k)]
            filtre_gorulen += bool(filtreli)
            if sonuc[i] in ("LONG", "SHORT") or filtreli:
                gecen3 += 1
                sinyalli.append(i)
            else:
                for k in kodlar[i] or ["SINYAL_YOK"]:
                    ham_red[k] += 1

        # 4) isteğe bağlı filtre: sinyal üretildi ama filtre/onay engelledi mi
        filtre_red, gecen4 = Counter(), 0
        for i in sinyalli:
            filtreli = [k for k in kodlar[i] if FILTRE_RE.match(k)]
            if filtreli and sonuc[i] not in ("LONG", "SHORT"):
                filtre_red.update(filtreli)
            else:
                gecen4 += 1

        for ks in kodlar:                                      # tanınmayan kodlar sessizce yutulmaz
            for k in ks:
                if not (FILTRE_RE.match(k) or VERI_RE.search(k) or k in ISINMA):
                    bilinmeyen[k] += 1

        kz = kazanan.get(sid, 0)
        koord = _asama(gecen4, min(kz, gecen4), karar_kodu,
                       unrated="KOORDINATOR_KAYDI_YOK" if not kararlar else None)
        onay = risk_onay.get(sid, 0)
        risk = _asama(koord["gecen"], min(onay, koord["gecen"]) if koord["gecen"] else onay,
                      risk_red.get(sid, Counter()), unrated="RISK_KAYDI_YOK" if not defter else None)
        emir = _asama(risk["gecen"], min(acilan.get(sid, 0), risk["gecen"]) if risk["gecen"] else acilan.get(sid, 0),
                      Counter(), unrated="DEFTER_YOK" if not defter else None)

        asamalar = {**(ilk_uc or {
            "degerlendirildi": _asama(0, 0, Counter(), unrated="SAYAC_YOK"),
            "isinma": _asama(0, 0, Counter(), unrated="SAYAC_YOK"),
            "ham_sinyal": _asama(0, 0, Counter(), unrated="SAYAC_YOK")}),
                    "istege_bagli": _asama(gecen3, gecen4, filtre_red,
                                           unrated="FILTRE_YOK" if filtre_gorulen == 0 else None),
                    "koordinator": koord, "risk": risk, "emir": emir}
        out[sid] = {"asamalar": asamalar, "kayit": n, "ozet": _ozet(asamalar),
                    "degerlendirme": (ilk_uc or {}).get("degerlendirildi", {}).get("giren", 0)}

    return {"sema": SEMA, "stratejiler": out, "bilinmeyen_kodlar": dict(bilinmeyen.most_common(12)),
            "kaynaklar": {"sinyal": len(sinyaller), "koordinator": len(kararlar), "defter": len(defter),
                          "sayac": len([k for k in sayac if not k.startswith("_")]), "bozuk_satir": bozuk,
                          "sayac_penceresi": (sayac.get("_meta") or {}).get("since_ms")},
            "not": "salt okuma: hiçbir sayı yeniden hesaplanmadı, yalnız kayıtlar sayıldı"}


def _ozet(asamalar: dict) -> str:
    """İlk tıkanan aşama tek cümlede: kullanıcı tabloyu okumadan sebebi görsün."""
    for a in ASAMALAR:
        k = asamalar[a]
        if k["durum"] == "UNRATED":
            return f"{ETIKET[a]}: ölçülemedi ({k['neden']})"
        if k["giren"] and k["gecen"] == 0:
            ilk = next(iter(k["gerekceler"]), None)
            return f"{ETIKET[a]} aşamasında tamamen durdu" + (f" — en sık: {ilk}" if ilk else "")
    son = asamalar["emir"]
    if son["gecen"]:
        return f"{son['gecen']} emir açıldı"
    return "huninin sonuna ulaşıldı ama emir açılmadı"
