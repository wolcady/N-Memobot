# Kaynak: wolcady/Memobot orchestrator/decision_snapshot.py + memobot/decision.py @ 4513deb (SADELEŞTİRİLDİ; karar
# anını dondurma fikri ve "sonradan hesaplanmaz / olasılık uydurulmaz" kuralları aynı. Eski sürüm orchestrator'ın
# SQLite records tablosuna yazıyor, 30'dan fazla alanı ve iki ayrı hash sürümünü taşıyordu; burada kayıt jsonl'a
# yazılır, yalnız N-Memobot'ta GERÇEKTEN var olan alanlar durur ve tek hash vardır.)
"""İşlem Karar Açıklaması: bir girişin karar anındaki değiştirilemez kaydı.

Pozisyon açıldığında BİR KEZ yazılır (data/decisions/kararlar_YYYYMM.jsonl, yalnız ekleme). Kendi klasöründedir:
data/ledger/ yalnız işlem defteridir ve oradaki her satırın bir olay türü ("t") vardır; karar kaydı bir olay değil. Sonradan güncellenmez;
kapanış sonucu buraya eklenmez — kapanış işlem defterindedir. Kayıt gösterim içindir: yazılması bir sinyali,
koordinatör seçimini, risk kararını ya da emri DEĞİŞTİRMEZ; yazılamazsa akış etkilenmez (çağıran hatayı yutar).

Neden emir anında değil de pozisyon açılınca: emir yolunda dosya okumak karar gecikmesini (N1 ölçütü) etkiler.
Kaynak kayıtlar (signals.jsonl, coordinator.jsonl, defter) yalnız eklenerek büyüdüğü için aradaki birkaç
milisaniyede değişmezler; kayıt yine karar anının değerlerini dondurur.

Donan bağlam — sonradan kurtarılamayacak olanlar:
  * kazanan stratejinin o bardaki ham sonucu (koşullar, gerekçe kodları, planı)
  * AYNI BARDA sinyal üreten RAKİP stratejiler (sonradan "kim daha iyiydi" sorusu ancak böyle yanıtlanır)
  * koordinatör kararı ve gerekçe kodları
  * risk kararı: miktar, bağlayıcı sınır, planlanan risk, özsermaye, haber kapısı durumu
  * giriş planı: referans fiyat, stop, hedef, zaman dilimi
  * ayar sürümü (config_version): ayar değişince performans eski sonuçlarla havuzlanmasın diye

Kâr olasılığı ÜRETİLMEZ: kalibre edilmiş bir model yok, bu yüzden alan "NOT_CALIBRATED" kalır.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

SEMA = "karar_anligi-1"
_HASH_HARIC = ("content_hash", "sema", "yazim_ms")
_SON_SATIR = 4000                      # kaynak defterlerin okunan son satır sayısı (karar anı yakın geçmiştedir)


def content_hash(kayit: dict) -> str:
    """Kaydın gövdesinin hash'i: sonradan bir alan değişirse fark edilir."""
    govde = {k: v for k, v in kayit.items() if k not in _HASH_HARIC}
    return hashlib.sha256(json.dumps(govde, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def _tail(f: Path, n: int) -> list[dict]:
    out: list[dict] = []
    try:
        with open(f, encoding="utf-8", errors="replace") as fh:
            for ln in fh.read().splitlines()[-n:]:
                ln = ln.strip()
                if ln:
                    try:
                        out.append(json.loads(ln))
                    except ValueError:
                        continue
    except OSError:
        return []
    return out


def _dosya(d: Path, ms: int) -> Path:
    ay = datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y%m")
    return d / "decisions" / f"kararlar_{ay}.jsonl"


def build(data_dir, *, symbol: str, side: str, source: str, at_ms: int, plan: dict,
          risk: dict | None = None, news: dict | None = None, guard: dict | None = None,
          execution: dict | None = None, bar_open_ms: int | None = None) -> dict:
    """Karar anlık görüntüsünü kurar (yazmaz). Eksik alan UYDURULMAZ: bulunamayan parça None ya da açıklamalı kalır."""
    d = Path(data_dir)
    sinyaller = _tail(d / "strategy" / "signals.jsonl", _SON_SATIR)
    kararlar = _tail(d / "strategy" / "coordinator.jsonl", _SON_SATIR)

    ayni = [r for r in sinyaller if r.get("s") == symbol and (bar_open_ms is None or r.get("bar_open_ms") == bar_open_ms)]
    kazanan = next((r for r in reversed(ayni) if (r.get("strategy_id") or r.get("sid")) == source), None)
    rakipler = {}
    for r in ayni:
        sid = r.get("strategy_id") or r.get("sid")
        if sid and sid != source and r.get("result") in ("LONG", "SHORT"):
            rakipler[sid] = {k: r.get(k) for k in ("result", "timeframe", "reason_codes", "status")}
    koord = next((r for r in reversed(kararlar) if r.get("s") == symbol), None)

    cv = None                                          # ayar sürümü: performans kartı sürümleri ayrı gruplar
    try:
        from nmemobot.coordinator.scoring import config_version
        ss = json.loads((d / "settings" / "strategies.json").read_text(encoding="utf-8"))
        entry = (ss.get("strategies") or {}).get(source)
        cv = config_version(entry) if entry else None
    except (OSError, ValueError, ImportError, KeyError, TypeError):
        cv = None                                      # okunamazsa uydurulmaz: None kalır

    kayit = {
        "sema": SEMA, "symbol": symbol, "at_ms": at_ms, "config_version": cv,
        "at_utc": datetime.fromtimestamp(at_ms / 1000, tz=timezone.utc).isoformat(timespec="milliseconds"),
        "not": "karar anındaki değiştirilemez kayıt; sonradan güncellenmez, kapanış sonucu eklenmez",
        "karar": {"yon": side, "strateji": source, "zaman_dilimi": plan.get("timeframe"),
                  "bar_open_ms": bar_open_ms},
        "plan": {k: plan.get(k) for k in ("ref_price", "stop", "target", "qty", "max_qty")},
        "strateji_sonucu": ({k: kazanan.get(k) for k in ("status", "result", "timeframe", "conditions",
                                                         "reason_codes", "plan", "strategy_version")}
                            if kazanan else {"durum": "KAYIT_YOK",
                                             "neden": "bu bar için strateji sinyal kaydı bulunamadı"}),
        "rakip_stratejiler": rakipler or {},
        "rakip_not": ("aynı barda başka strateji sinyal üretmedi" if not rakipler else
                      f"{len(rakipler)} strateji aynı barda sinyal üretti"),
        "koordinator": ({k: koord.get(k) for k in ("decision_status", "strategy_id", "target_direction",
                                                   "reason_codes", "rejected", "conflicting_strategy_ids")}
                        if koord else {"durum": "KAYIT_YOK", "neden": "koordinatör kararı bulunamadı"}),
        "risk": risk or {"durum": "KAYIT_YOK"},
        "haber_kapisi": news or {"durum": "KAYIT_YOK"},
        "giris_muhafizi": guard,
        "emir": execution,
        "olasilik": {"durum": "NOT_CALIBRATED",
                     "not": "kâr olasılığı için kalibre edilmiş model yok; yüzde üretilmez"},
        "yazim_ms": at_ms,
    }
    kayit["content_hash"] = content_hash(kayit)
    return kayit


def write(data_dir, kayit: dict) -> Path | None:
    """Kaydı aya göre jsonl'a ekler. Aynı (sembol, at_ms) için ikinci kez yazmaz. Hata durumunda None döner."""
    d = Path(data_dir)
    f = _dosya(d, int(kayit.get("at_ms") or 0))
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        for r in _tail(f, _SON_SATIR):                 # yalnız ekleme: aynı karar iki kez yazılmaz
            if r.get("symbol") == kayit.get("symbol") and r.get("at_ms") == kayit.get("at_ms"):
                return f
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(kayit, ensure_ascii=False, default=str) + "\n")
        return f
    except OSError:
        return None


def read(data_dir, *, symbol: str, entry_ms: int, tolerance_ms: int = 10_000) -> dict | None:
    """Bir girişin karar kaydını bulur: aynı sembolde, giriş anına en yakın (tolerans içinde) kayıt."""
    d = Path(data_dir)
    aday: list[dict] = []
    for f in (_dosya(d, entry_ms), _dosya(d, entry_ms - 86_400_000), _dosya(d, entry_ms + 86_400_000)):
        aday += [r for r in _tail(f, _SON_SATIR) if r.get("symbol") == symbol]
    if not aday:
        return None
    yakin = min(aday, key=lambda r: abs(int(r.get("at_ms") or 0) - entry_ms))
    if abs(int(yakin.get("at_ms") or 0) - entry_ms) > tolerance_ms:
        return None
    return yakin


def verify(kayit: dict) -> bool:
    """Kayıt yazıldığından beri değişmiş mi (hash tutuyor mu)."""
    return bool(kayit.get("content_hash")) and kayit["content_hash"] == content_hash(kayit)


def ozet(kayit: dict) -> str:
    """Kullanıcıya tek paragraf: ne, neden, hangi sınırla. Sayı uydurulmaz; olmayan alan yazılmaz."""
    k, p, r = kayit.get("karar") or {}, kayit.get("plan") or {}, kayit.get("risk") or {}
    s = [f"{k.get('strateji') or '—'} {k.get('yon') or '—'} niyeti ({k.get('zaman_dilimi') or '—'})"]
    if p.get("ref_price") is not None:
        s.append(f"referans {p['ref_price']}")
    if p.get("stop") is not None:
        s.append(f"stop {p['stop']}" + (f", hedef {p['target']}" if p.get("target") is not None else ", hedef yok"))
    if r.get("decision"):
        s.append(f"Risk {r['decision']}")
    if r.get("binding"):
        s.append(f"bağlayıcı sınır {r['binding']}")
    if r.get("planned_risk_usdt") is not None:
        s.append(f"planlanan risk {round(float(r['planned_risk_usdt']), 2)} USDT")
    out = "; ".join(s) + "."
    sr = kayit.get("strateji_sonucu") or {}
    if sr.get("reason_codes"):
        out += f" Strateji gerekçesi: {', '.join(map(str, sr['reason_codes']))}."
    rak = kayit.get("rakip_stratejiler") or {}
    if rak:
        out += f" Aynı barda sinyal üreten diğer stratejiler: {', '.join(sorted(rak))}."
    ng = kayit.get("haber_kapisi") or {}
    if ng.get("effective"):
        out += f" Haber kapısı: {ng['effective']}."
    return out
