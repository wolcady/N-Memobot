"""Haber Actor (NEWS; gölge, karara etkisi yok).  Ayrı süreç: python -m nmemobot haber (bekçi başlatır ve ayakta tutar).

TAŞI: wolcady/Memobot news_agent/runner.py (yoklama, ETag/If-Modified-Since, geri çekilme) @ 4513deb; işleme
news_agent/engine.py (aynı kod: nmemobot/news/engine.py).  HTTP emir sürecinin dışında yapılır; canlı döngü beklemez.

Yazdıkları (bot/UI yalnız okur):
  data/news/state.json         -> haber kapısı (news/gate.NewsStore): {"at_ms", "events", "coverage": {sembol|"*": ...}}
  data/news/engine.json        -> yeniden başlatmada bilinen haber yeniden "yeni" sayılmasın (öğe/olay/kaynak durumu)
  data/news/events_YYYYMM.jsonl-> yeni olay sürümleri (denetim, rapor)
  data/status/news.json        -> kaynak sağlığı özeti (UI Haber Kaynakları, Kontrol, günlük rapor)
Ayar: data/settings/news_sources.json (UI yazar).  Varsayılan KAPALI: kaynak yoklanmaz, kapı kapsamı UNKNOWN kalır.
Sinyal/emir/risk üretmez; AL/SAT ya da puan yok.  "Haber yok" ile "kontrol edilemedi" ayrı tutulur (kapsam sağlığı).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import random
import time
import urllib.error
import urllib.request

from nmemobot.news import providers as P
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne
from types import SimpleNamespace

from nmemobot.news import sources as S
from nmemobot.news.engine import NewsEngine

MAX_BODY = 8 * 1024 * 1024
RETENTION_DAYS = 30
CHECKS_KEPT = 60
# Kapsam ZORUNLU kaynakları. binance_announcements 28.12.2026'da önce çıkarıldı, sonra kullanıcı kararıyla GERİ
# KONDU: listeleme/delist duyuruları atlanamaz. Herkese açık duyuru sayfası bot koruması yüzünden HTTP 202
# döndürüyor ve resmi yol API anahtarlı WebSocket (mainnet anahtarı yok, kilitli); yani kapsam bu kaynak yüzünden
# DEGRADED görünmeye devam edecek. Bu bilinçli: eksikliği saklamaktansa görünür tutmak yeğdir.
REQ_CORE = ["fed_monetary", "fomc_calendar", "bls_calendar", "bls_cpi", "bls_empsit", "sec_press",
            "binance_announcements", "tether_news"]
DEFAULT = {"enabled": False, "disabled_sources": [], "rss_interval_s": 60, "calendar_interval_s": 21600,
           "page_interval_s": 300, "timeout_s": 15.0, "backoff_initial_s": 30.0, "backoff_max_s": 1800.0,
           "contact": ""}
# HTTP başlıkları latin-1 ile kodlanır (urllib): UA ve contact SALT ASCII olmalı. Türkçe bir harf ('ı', 'ş', ...)
# buraya girerse her istek UnicodeEncodeError ile çöker ve haber süreci hiç çalışmaz (28.12.2026'da yaşandı).
UA = "N-Memobot-news/1.0 (Binance Demo research bot; official source polling)"


def now_ms() -> int:
    return int(time.time() * 1000)


def read_settings(d: Path) -> tuple[dict, str | None]:
    p = Path(d) / "settings" / "news_sources.json"
    try:
        v = oku_nesne(p, ad="news settings")
    except FileNotFoundError:
        return dict(DEFAULT), None
    except (OSError, ValueError) as e:
        return dict(DEFAULT), f"ayar okunamadı: {type(e).__name__}"
    return {**DEFAULT, **{k: v[k] for k in DEFAULT if k in v}}, None


def save_settings(d: Path, changes: dict, by: str) -> dict:
    cur, _ = read_settings(d)
    new = dict(cur)
    if "enabled" in changes:
        if not isinstance(changes["enabled"], bool):
            raise ValueError("enabled true/false")
        new["enabled"] = changes["enabled"]
    if "disabled_sources" in changes:
        ds = changes["disabled_sources"]
        if not isinstance(ds, list) or any(x not in S.BY_ID for x in ds):
            raise ValueError(f"disabled_sources yalnız bilinen kaynaklar: {sorted(S.BY_ID)}")
        new["disabled_sources"] = sorted(set(ds))
    if "contact" in changes:
        # Fed/BLS/SEC gibi resmi kaynaklar User-Agent'ta iletişim bilgisi bekler (nezaket kuralı);
        # boşsa yoklama yine yapılır ama engellenebilir.  Değer yalnız giden isteğin UA başlığına eklenir.
        c = str(changes["contact"] or "").strip()
        if len(c) > 120 or any(ch in c for ch in "\r\n"):
            raise ValueError("contact en çok 120 karakter, satır sonu içeremez")
        if not c.isascii():                     # HTTP başlığı latin-1: Türkçe karakter isteği çökertir
            raise ValueError("contact yalnız ASCII olabilir (Türkçe karakter HTTP başlığını bozar)")
        if c and not (("@" in c and "." in c.split("@")[-1]) or c.startswith(("http://", "https://"))):
            raise ValueError("contact e-posta ya da http(s) adresi olmalı (ör. memo@ornek.com)")
        new["contact"] = c
    for k, lo, hi in (("rss_interval_s", 30, 3600), ("page_interval_s", 120, 7200), ("calendar_interval_s", 3600, 86400)):
        if k in changes:
            try:
                v = int(changes[k])
            except (TypeError, ValueError):
                raise ValueError(f"{k} sayı olmalı") from None
            if not lo <= v <= hi:
                raise ValueError(f"{k} {lo}-{hi} sn")
            new[k] = v
    p = Path(d) / "settings" / "news_sources.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({**new, "updated_at": datetime.now(timezone.utc).isoformat(), "updated_by": by},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    return new


def make_cfg(s: dict) -> SimpleNamespace:
    news = SimpleNamespace(history_load_age_s=21600, disabled_sources=s["disabled_sources"],
                           rss_interval_s=s["rss_interval_s"], calendar_interval_s=s["calendar_interval_s"],
                           page_interval_s=s["page_interval_s"],
                           required_sources=SimpleNamespace(BTCUSDT=REQ_CORE + ["bitcoincore_announcements"],
                                                            ETHUSDT=REQ_CORE + ["ef_blog"]))
    return SimpleNamespace(news=news, scanner=SimpleNamespace(news_required_sources=REQ_CORE))


def http_get(url: str, ua: str, timeout: float, etag=None, last_modified=None) -> dict:
    if not str(ua).isascii():                   # başlık latin-1'e çevrilir: ASCII dışı karakter isteği çökertir
        return {"latency_ms": 0, "result": "CHECK_FAILED",
                "failure": {"stage": "request", "http_status": None,
                            "detail": "User-Agent ASCII değil (HTTP başlığı latin-1 ile kodlanır); "
                                      "Ayarlar › Haber Kaynakları › iletişim adresini ASCII yapın"}}
    hdr = {"User-Agent": ua, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, "
                                      "text/calendar, text/html;q=0.8, */*;q=0.5"}
    if etag:
        hdr["If-None-Match"] = etag
    if last_modified:
        hdr["If-Modified-Since"] = last_modified
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=timeout) as r:
            body = r.read(MAX_BODY + 1)
            status, headers = r.status, {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        status, headers, body = e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, b""
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return {"latency_ms": int((time.monotonic() - t0) * 1000), "result": "CHECK_FAILED",
                "failure": {"stage": "network", "detail": f"{type(e).__name__}: {e}"[:200], "http_status": None}}
    p = {"latency_ms": int((time.monotonic() - t0) * 1000), "http_status": status, "size": len(body),
         "headers": {k: headers.get(k) for k in ("etag", "last-modified", "retry-after") if headers.get(k)}}
    if status == 200:
        if len(body) > MAX_BODY:
            p.update(failure={"stage": "malformed", "detail": "gövde 8 MB'den büyük", "http_status": 200}, result="CHECK_FAILED")
            return p
        p["body_sha256"] = hashlib.sha256(body).hexdigest()
        try:
            p["body"] = body.decode("utf-8")
        except UnicodeDecodeError:
            p["body_b64"] = base64.b64encode(body).decode()
    return p


def retry_after_s(v) -> float | None:
    if not v:
        return None
    try:
        return max(0.0, float(v))
    except ValueError:
        try:
            return max(0.0, parsedate_to_datetime(v).timestamp() - time.time())
        except (TypeError, ValueError):
            return None


class NewsActor:
    def __init__(self, data_dir, fetch=http_get, clock=now_ms):
        self.d = Path(data_dir)
        self.fetch, self.clock = fetch, clock
        self.settings, self.settings_error = read_settings(self.d)
        self.cfg = make_cfg(self.settings)
        self.engine = NewsEngine(self.cfg, "LIVE")
        self.seq = 0
        self.next_due: dict[str, float] = {}
        self.fails: dict[str, int] = {}
        self.new_versions: list[dict] = []
        self._engine_yazildi_ms = 0                    # engine.json son yazım anı (seyrek yazılır, bkz. persist)
        try:                                           # şifreli anahtar deposu (NEWS-10); yoksa ortam değişkeni
            from nmemobot.core.secret_store import pick_backend
            self.secret_backend, self.secret_reason = pick_backend()
        except Exception as e:                         # noqa: BLE001 — depo yoksa haber süreci yine koşar
            self.secret_backend, self.secret_reason = None, f"{type(e).__name__}"
        self._restore()

    # ------------------------------------------------------------------ kalıcılık
    def _restore(self):
        """Kurtarma dosyasını yükler. BOZUK KAYIT SÜRECİ DÜŞÜRMEZ.

        29.12.2026: engine.json içindeki tek bozuk öğe `_index(it)` sırasında KeyError atıyor, bu da __init__'i
        düşürüyordu: süreç hiç başlamaz, bekçi yeniden başlatır, yine aynı dosyayı okur — sonsuz döngü. Kurtarma
        dosyası en iyi çabadır: okunabileni al, okunamayanı atla ve say.
        """
        try:
            st = oku_nesne(self.d / "news" / "engine.json", ad="engine.json")
            if not isinstance(st, dict):
                raise ValueError("engine.json bir nesne değil")
        except (OSError, ValueError) as e:
            self.restore_error = f"{type(e).__name__}: {e}"[:200]
            return
        self.restore_error = None
        atlanan = 0
        e = self.engine
        for it in (st.get("items") or []):
            try:
                e._index(it)
            except Exception:                              # noqa: BLE001 - bozuk öğe atlanır
                atlanan += 1
        for eid, ev in (st.get("events") or {}).items():
            try:
                if ev["versions"][-1]:                     # en az bir sürümü olmalı; yoksa kullanılamaz
                    e.events[eid] = ev
            except Exception:                              # noqa: BLE001
                atlanan += 1
        try:
            e.sources.update(st.get("sources") or {})
        except Exception:                                  # noqa: BLE001
            atlanan += 1
        self.seq = st.get("seq", 0) if isinstance(st.get("seq"), int) else 0
        e.now_ms = st.get("now_ms", 0) if isinstance(st.get("now_ms"), int) else 0
        self.restore_skipped = atlanan
        if atlanan:
            print(f"[haber] kurtarma dosyasında {atlanan} bozuk kayıt atlandı", flush=True)

    def _prune(self, t):
        cut = t - RETENTION_DAYS * 86_400_000
        e = self.engine
        for eid in [k for k, ev in e.events.items()
                    if ev["versions"][-1]["available_at_ms"] < cut
                    and ((ev["versions"][-1].get("event_time") or {}).get("ms") or 0) < t]:
            del e.events[eid]
        for iid in [k for k, it in e.items.items() if (it.get("first_seen_ms") or 0) < cut]:
            it = e.items.pop(iid)
            e.by_guid.pop((it["source_id"], it.get("guid")), None)
            if it.get("url_norm") and e.by_url.get(it["url_norm"]) == iid:
                e.by_url.pop(it["url_norm"], None)
        for h in [h for h, iid in e.by_hash.items() if iid not in e.items]:
            del e.by_hash[h]
        for st in e.sources.values():
            del st["checks"][:-CHECKS_KEPT]

    @staticmethod
    def _write(p: Path, obj):
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp, p)

    # engine.json YALNIZ yeniden başlatmada okunur (kurtarma dosyası), kapı onu okumaz. 28.12.2026'da ~6,3 MB'tı ve
    # state.json ile birlikte 30 sn'de bir tamamen yeniden yazılıyordu: günde ~31 GB disk yazımı. Kurtarma dosyası
    # için bu sıklık gereksiz; kapının okuduğu state.json güncel kalmaya devam eder.
    ENGINE_YAZ_S = 300

    def persist(self, zorla: bool = False):
        t = self.clock()
        self._prune(t)
        e = self.engine
        if zorla or t - self._engine_yazildi_ms >= self.ENGINE_YAZ_S * 1000:
            self._write(self.d / "news" / "engine.json",
                        {"seq": self.seq, "now_ms": e.now_ms, "items": list(e.items.values()),
                         "events": e.events, "sources": e.sources})
            self._engine_yazildi_ms = t
        cov = {s: e.coverage(s, t) for s in ("BTCUSDT", "ETHUSDT", "*")}
        self._write(self.d / "news" / "state.json", {"at_ms": t, "events": e.events, "coverage": cov})
        if self.new_versions:
            # Yazılamazsa listeyi SINIRLA: 29.12.2026'ya kadar hata durumunda hiç temizlenmiyordu ve her turda
            # büyüyordu (bellek sızıntısı). Denetim kaydı önemlidir ama süreci tüketmesine izin verilmez.
            try:
                f = self.d / "news" / f"events_{datetime.now(timezone.utc):%Y%m}.jsonl"
                f.parent.mkdir(parents=True, exist_ok=True)
                with open(f, "a", encoding="utf-8") as fh:
                    for v in self.new_versions:
                        fh.write(json.dumps(v, ensure_ascii=False, default=str) + "\n")
                self.new_versions = []
            except OSError as e:
                if len(self.new_versions) > 5000:
                    atilan = len(self.new_versions) - 5000
                    del self.new_versions[:atilan]
                    print(f"[haber] olay dosyası yazılamıyor ({type(e).__name__}); en eski {atilan} kayıt "
                          f"bellekten düşürüldü", flush=True)
        self._write(self.d / "status" / "news.json", self.status(t, cov))

    def status(self, t, cov=None) -> dict:
        e = self.engine
        en = S.enabled_sources(self.cfg, secrets_dir=self.d / 'secrets', backend=self.secret_backend) if self.settings["enabled"] else []
        cov = cov or {"*": e.coverage("*", t)}
        allcov = {}
        for c in cov.values():
            allcov.update(c)
        rows = []
        for s in S.SOURCES:
            st = e.sources.get(s.id) or {}
            rows.append({"source_id": s.id, "name": s.name, "publisher": s.publisher, "tier": s.tier, "kind": s.kind,
                         "url": s.url, "enabled": any(x.id == s.id for x in en),
                         "required": s.id in set(REQ_CORE) | {"bitcoincore_announcements", "ef_blog"},
                         "health": (allcov.get(s.id) or {}).get("health") or ("DISABLED" if s.kind == "binance_ws" else "NOT_YET_CHECKED"),
                         "key": (P.anahtar_durumu(s.id, secrets_dir=self.d / "secrets", backend=self.secret_backend)
                                 if getattr(s, "key_required", False) else {"gerekli": False}),
                         "last_status": st.get("last_status") or "NOT_YET_CHECKED", "last_success_ms": st.get("last_success_ms"),
                         "last_attempt_ms": st.get("last_attempt_ms"), "last_error": st.get("last_error"),
                         "items_seen": st.get("items_seen"), "consecutive_failures": st.get("consecutive_failures"),
                         "notes": s.notes or s.verified})
        day0 = int(datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
        recent = []
        for eid, ev in e.events.items():
            v = ev["versions"][-1]
            recent.append({"event_id": eid, "version": v.get("event_version"), "available_at_ms": v.get("available_at_ms"),
                           "type": v.get("news_event_type"), "lifecycle": v.get("lifecycle"), "impact": v.get("impact"),
                           "verification": v.get("verification"), "summary_tr": v.get("summary_tr"),
                           "title": (v.get("items") or [{}])[0].get("title"), "url": (v.get("items") or [{}])[0].get("url"),
                           "symbols": sorted((v.get("symbols") or {}).keys()), "calendar": bool(v.get("calendar")),
                           "event_time_ms": (v.get("event_time") or {}).get("ms"), "history_load": v.get("history_load")})
        recent.sort(key=lambda x: -(x["available_at_ms"] or 0))
        healthy = [r for r in rows if r["enabled"] and r["health"] == "HEALTHY"]
        failing = [r["source_id"] for r in rows if r["enabled"] and r["health"] in ("CHECK_FAILED", "PARSE_FAILED", "STALE")]
        # Yalnız ETKİN kaynaklar: kapalı bir kaynağın günler önceki başarısı "son başarılı kontrol" sayılırsa
        # panel haber akışını taze gösterir (29.12.2026).
        okt = [r["last_success_ms"] for r in rows if r["enabled"] and r["last_success_ms"]]
        return {"at_ms": t, "enabled": self.settings["enabled"], "settings": {k: v for k, v in self.settings.items()},
                "settings_error": self.settings_error, "news_source": "VAR (Haber Actor)" if self.settings["enabled"] else
                "KAPALI (Haber Kaynakları ayarı)", "sources": rows, "sources_enabled": len(en),
                "sources_checked": sum(1 for r in rows if r["enabled"] and r["last_attempt_ms"]),
                "sources_healthy": len(healthy), "sources_failing": failing,
                "last_successful_check_ms": max(okt) if okt else None,
                "quality": e.quality(cov.get("*", {}), 0), "events_total": len(e.events),
                "events_day": sum(1 for r in recent if (r["available_at_ms"] or 0) >= day0 and not r["history_load"]),
                "recent": recent[:60]}

    # ------------------------------------------------------------------ yoklama
    def poll_source(self, src) -> None:
        st = self.engine._src(src.id)
        url = src.url
        if getattr(src, "key_required", False):        # NEWS-10: anahtar İSTEK ANINDA eklenir (adreste tutulmaz)
            from nmemobot.news.providers import istek_adresi, istek_parametreleri
            prm = istek_parametreleri(src.id, self.cfg, secrets_dir=self.d / "secrets", backend=self.secret_backend)
            if prm is None:
                # Anahtar yok: istek atılmaz. next_due YİNE DE ileri alınır — 29.12.2026'ya kadar alınmıyordu ve
                # anahtarsız kaynak her turda (2 sn) yeniden deneniyordu (boşuna döngü).
                self.next_due[src.id] = self.clock() / 1000 + S.interval_s(self.cfg, src)
                return
            url = istek_adresi(src.url, prm)
        p = self.fetch(url, UA + (f" {self.settings['contact']}" if self.settings.get("contact") else ""),
                       self.settings["timeout_s"], st.get("etag"), st.get("last_modified"))
        p["source_id"] = src.id
        if p.get("body_sha256") and p["body_sha256"] == st.get("body_sha256"):
            p.pop("body", None)
            p.pop("body_b64", None)
            p["unchanged"] = True
        self.seq += 1
        t = self.clock()
        rec = SimpleNamespace(seq=self.seq, channel="news.fetch", payload=p, recv_ms=t, payload_text=None)
        for pk in self.engine.process(rec):
            if pk.get("event_type") == "news_event":
                self.new_versions.append(pk)
        failed = p.get("failure") is not None or p.get("http_status") not in (200, 304)
        self.fails[src.id] = self.fails.get(src.id, 0) + 1 if failed else 0
        wait = S.interval_s(self.cfg, src)
        if failed:
            n = self.fails[src.id]
            wait = max(wait, min(self.settings["backoff_max_s"], self.settings["backoff_initial_s"] * 2 ** (n - 1)))
        ra = retry_after_s((p.get("headers") or {}).get("retry-after"))
        if ra is not None:
            wait = max(wait, ra)
        self.next_due[src.id] = t / 1000 + wait

    def tick(self) -> int:
        """Vadesi gelen kaynakları yoklar.  Döner: yoklanan kaynak sayısı."""
        if not self.settings["enabled"]:
            return 0
        n = 0
        now_s = self.clock() / 1000
        for src in S.enabled_sources(self.cfg, secrets_dir=self.d / 'secrets', backend=self.secret_backend):
            if self.next_due.get(src.id, 0) <= now_s:
                try:
                    self.poll_source(src)
                    n += 1
                except Exception as e:                     # noqa: BLE001
                    # 29.12.2026: tek bir kaynağın istisnası TÜM turu düşürüyordu; kalan kaynaklar yoklanmıyor,
                    # persist çağrılmıyor, state.json bayatlıyor ve kapı ON'da her girişi engelliyordu.
                    # Bir kaynağın arızası diğerlerini durdurmaz: say, geri çekil, devam et.
                    self.fails[src.id] = self.fails.get(src.id, 0) + 1
                    bekle = max(S.interval_s(self.cfg, src),
                                min(self.settings["backoff_max_s"],
                                    self.settings["backoff_initial_s"] * 2 ** (self.fails[src.id] - 1)))
                    self.next_due[src.id] = now_s + bekle
                    st = self.engine._src(src.id)
                    st["last_status"] = "CHECK_FAILED"
                    st["last_error"] = f"{type(e).__name__}: {e}"[:200]
                    st["last_attempt_ms"] = self.clock()
                    st["consecutive_failures"] = self.fails[src.id]
                    print(f"[haber] {src.id} yoklanamadı ({type(e).__name__}), {int(bekle)} sn sonra yeniden",
                          flush=True)
        return n


def main(data_dir) -> int:
    """Süreç döngüsü (bekçi başlatır).  Ayar her 30 sn'de yeniden okunur; kapalıyken yalnız durum yazar."""
    try:
        import psutil
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 10)
    except Exception:  # noqa: BLE001
        pass
    a = NewsActor(data_dir)
    for s in S.SOURCES:                                   # ilk istekleri yay
        a.next_due[s.id] = time.time() + random.uniform(0, 5)
    last_cfg = last_write = 0.0
    son_hata, son_hata_n = None, 0                        # aynı hatanın günlüğü şişirmesini önler
    # Aynı hata ardışık bu kadar tekrarlarsa süreç ÇIKAR; bekçi onu (gerekiyorsa yeni kodla) yeniden başlatır.
    # 28.12.2026 dersi: User-Agent hatası yüzünden süreç 9 saat ayakta kaldı ve tek bir kaynak bile yoklamadı;
    # hata yakalandığı için ölmedi, ölmediği için de düzeltilmiş kod yüklenemedi. ~2 sn aralıkla 300 tur = ~10 dk.
    HATA_CIKIS = 300
    # Hata İMZASINDAN BAĞIMSIZ ardışık sayaç. 29.12.2026: yalnız aynı imza sayılıyordu; dönüşümlü iki hata
    # (A, B, A, B...) sayacı her turda sıfırlıyor ve süreç hiç çıkmıyordu — oysa hiçbir kaynak yoklanmıyor.
    ardisik_hata = 0
    while True:
        try:
            if time.time() - last_cfg >= 30:
                last_cfg = time.time()
                s, err = read_settings(Path(data_dir))
                if s != a.settings:
                    a.settings, a.settings_error = s, err
                    a.cfg = make_cfg(s)
                    a.engine.cfg = a.cfg
            n = a.tick()
            if n or time.time() - last_write >= 30:
                last_write = time.time()
                a.persist()
            ardisik_hata = 0
            if son_hata is not None:
                print(f"[haber] hata durumu bitti ({son_hata_n} tekrardan sonra)", flush=True)
                son_hata, son_hata_n = None, 0
        except Exception as e:  # noqa: BLE001 - süreç ayakta kalır
            # Aynı hata tekrarlanıyorsa her turda yazma: 28.12'de tek bir hata günlüğü 2,7 MB şişirdi.
            imza = f"{type(e).__name__}: {e}"
            ardisik_hata += 1
            if imza != son_hata:
                son_hata, son_hata_n = imza, 1
                print(f"[haber] hata: {imza}", flush=True)
            else:
                son_hata_n += 1
                if son_hata_n in (10, 100) or son_hata_n % 1000 == 0:
                    print(f"[haber] hata ({son_hata_n} kez, ayn\u0131): {imza}", flush=True)
            # Durumu YİNE DE yaz: hata sürerken persist hiç çağrılmıyordu, state.json bayatlıyor ve kapı ON'da
            # kapsamı UNKNOWN sayıp HER girişi engelliyordu (29.12.2026 sabahı: 100 denetimin 98'i).
            # Panel böylece "Actor yaşıyor ama yoklayamıyor" ile "Actor ölü"yü ayırt edebilir.
            if time.time() - last_write >= 30:
                last_write = time.time()
                try:
                    a.persist()
                except Exception as e2:                   # noqa: BLE001 - yazamıyorsa da süreç ayakta kalır
                    print(f"[haber] durum yazılamadı: {type(e2).__name__}: {e2}"[:200], flush=True)
            if ardisik_hata >= HATA_CIKIS:
                print(f"[haber] {ardisik_hata} tur \u00fcst \u00fcste hata: hi\u00e7bir kaynak yoklanam\u0131yor, "
                      f"s\u00fcre\u00e7 \u00e7\u0131k\u0131yor (bek\u00e7i yeniden ba\u015flatacak): {imza}",
                      flush=True)
                return 1
        time.sleep(2)
