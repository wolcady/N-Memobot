"""N4-09 haber kapısı: EVENT_GATED_V1 (nmemobot.news.policy) karar zincirinde strateji/koordinatör -> HABER -> Risk.

Kural (eski bot, yeni özellik değil): haber işlem AÇMAZ; yalnız YENİ girişi bekletir (WAIT), durdurur (HALTED) ya da
yönü sınırlar (LONG_ONLY / SHORT_ONLY).  Stop, çıkış, kapanış hiçbir zaman engellenmez; boyut/stop değişmez.

Mod (data/settings/news_gate.json, yalnız kullanıcı değiştirir; UI):
  OFF     - değerlendirilmez
  SHADOW  - VARSAYILAN: değerlendirilir, engel olacak kararlar kaydedilir, karar ETKİLENMEZ (Risk news_ok=True)
  ON      - engel Risk'e NEWS_WAIT olarak gider (yeni giriş yok)
Haber verisi data/news/state.json (Haber Actor'ü yazar; NEWS fazı).  Dosya yoksa kapsam UNKNOWN: ON'da bu da WAIT
demektir (eksik veri 'haber yok' sayılmaz).  Takvim pencereleri kullanıcı tarafından scheduled_overrides ile
(kaynak bağlantısıyla) girilebilir; Haber Actor'ü olmadan da takvim WAIT çalışır.
Kayıt: data/news/gate_YYYYMMDD.jsonl (her denetim), durum data/status/news_gate.json (UI).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

from nmemobot.news.policy import SCENARIOS, NewsPolicy

MODES = ("OFF", "SHADOW", "ON")
DEFAULT = {"mode": "SHADOW", "scenario": "EVENT_GATED_V1", "params": {}}
BLOCK_CODE = {"WAIT": "NEWS_WAIT", "HALTED": "NEWS_HALTED"}


class NewsStore:
    """Haber Actor'ünün yazdığı anlık görüntü: {"at_ms", "events": {eid: {"versions": [...]}},
    "coverage": {sembol|"*": {kaynak: {source_id, required, health, ...}}}}."""

    def __init__(self, d: dict):
        self.events = d.get("events") or {}
        self._cov = d.get("coverage") or {}
        self.at_ms = d.get("at_ms")

    def coverage(self, symbol, t) -> dict:
        return self._cov.get(symbol) or self._cov.get("*") or {}

    @classmethod
    def load(cls, path: Path):
        try:
            return cls(oku_nesne(path, ad="news_state.json")) if path.exists() else None
        except (OSError, ValueError):
            return None


def validate(d: dict) -> list[str]:
    err = []
    if d.get("mode") not in MODES:
        err.append(f"mode {MODES} olmalı")
    if d.get("scenario") not in SCENARIOS:
        err.append(f"scenario {SCENARIOS} olmalı")
    for o in (d.get("params") or {}).get("scheduled_overrides") or []:
        if not (isinstance(o, dict) and o.get("topic") and o.get("start_utc") and o.get("source_url")):
            err.append("scheduled_overrides: topic, start_utc ve source_url zorunlu (kaynaksız saat yazılmaz)")
    pr = d.get("params") or {}
    if "coverage_calendar_fallback" in pr and not isinstance(pr["coverage_calendar_fallback"], bool):
        err.append("coverage_calendar_fallback true/false olmalı")
    age = pr.get("calendar_max_age_h")
    if age is not None and (isinstance(age, bool) or not isinstance(age, (int, float)) or age <= 0):
        err.append("calendar_max_age_h pozitif sayı olmalı (saat)")
    return err


def save(path: Path, changes: dict, by: str) -> dict:
    cur = read(path)[0]
    new = {**cur, **{k: v for k, v in changes.items() if k in ("mode", "scenario", "params")}}
    err = validate(new)
    if err:
        raise ValueError("; ".join(err))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({**new, "updated_at": datetime.now(timezone.utc).isoformat(), "updated_by": by},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return new


def read(path: Path) -> tuple[dict, str | None]:
    if not path.exists():
        return dict(DEFAULT), None
    try:
        d = {**DEFAULT, **oku_nesne(path, ad="news_gate.json")}
    except (OSError, ValueError) as e:
        return dict(DEFAULT), f"okunamadı: {e}"
    err = validate(d)
    return (d, None) if not err else (dict(DEFAULT), "; ".join(err))


class NewsGate:
    def __init__(self, data_dir: str | Path):
        d = Path(data_dir)
        self.path = d / "settings" / "news_gate.json"
        self.state_path = d / "news" / "state.json"
        self.log_dir = d / "news"
        self.status_path = d / "status" / "news_gate.json"
        self._mt = ("?",)
        self.cfg, self.error = dict(DEFAULT), None
        self.policy = NewsPolicy(DEFAULT["params"], DEFAULT["scenario"])
        self.last: dict[str, dict] = {}
        self._store = None                   # NewsStore önbelleği (mtime ile)
        self._store_mt = None

    def _store_oku(self):
        """state.json'ı mtime değişmedikçe yeniden parse etmez.

        30.12.2026: `check()` her giriş denetiminde dosyayı baştan parse ediyordu. Dosya o gün **5,2 MB**
        olmuştu (30 günlük olay saklama, sürüm geçmişiyle) ve ölçüldüğünde tek parse ~7 ms sürüyor; bar
        kapanışında 35 sembol × 2 yön = 70 denetim ~0,5 sn eder. Karar gecikmesi kabulü P95 < 3 sn olduğu
        için bu küçük değil, üstelik dosya büyüdükçe pay da büyüyor. Kapı AYARI için mtime önbelleği zaten
        vardı (`_reload`); durum dosyası için yoktu — aynı desen buraya da uygulandı.

        Ajan dosyayı `os.replace` ile atomik değiştiriyor, yani yarım dosya okunmaz; mtime değişimi yeni
        içeriğin tamamının hazır olduğunu gösterir.
        """
        try:
            mt = self.state_path.stat().st_mtime_ns
        except OSError:
            self._store, self._store_mt = None, None
            return None
        if mt != self._store_mt:
            self._store_mt = mt
            self._store = NewsStore.load(self.state_path)
        return self._store

    def _reload(self) -> None:
        mt = self.path.stat().st_mtime if self.path.exists() else None
        if mt == self._mt:
            return
        self._mt = mt
        self.cfg, self.error = read(self.path)
        if self.error:                       # bozuk ayar: varsayılan (SHADOW) — kapı engellemez, hata görünür
            self.cfg["mode"] = "SHADOW"
        self.policy = NewsPolicy(self.cfg.get("params"), self.cfg.get("scenario"))

    @property
    def mode(self) -> str:
        self._reload()
        return self.cfg["mode"]

    def check(self, symbol: str, side: str, now_ms: int, source: str | None = None) -> dict:
        """Döner: {gate, policy_mode, block (kapı açık olsa engel kodu), effective (yalnız ON'da = block)}."""
        self._reload()
        mode = self.cfg["mode"]
        if mode == "OFF":
            return {"gate": "OFF", "block": None, "effective": None}
        store = self._store_oku()
        snap = self.policy.evaluate(symbol, now_ms, news=store)
        block = None if side in snap["allowed_directions"] else BLOCK_CODE.get(snap["mode"], "NEWS_DIRECTION_BLOCK")
        rec = {"at_ms": now_ms, "s": symbol, "side": side, "src": source, "gate": mode, "policy_mode": snap["mode"],
               "allowed": snap["allowed_directions"], "block": block, "effective": block if mode == "ON" else None,
               "reasons": snap["reason_codes"], "coverage": snap["coverage"].get("status"),
               "snapshot_id": snap["news_policy_snapshot_id"],
               "upcoming": {k: (snap.get("upcoming") or {}).get(k) for k in ("topic", "event_time_ms", "release_at_ms")}
               if snap.get("upcoming") else None}
        self.last[symbol] = rec
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            day = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).strftime("%Y%m%d")
            with open(self.log_dir / f"gate_{day}.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass
        self.write_status(now_ms)
        return {"gate": mode, "policy_mode": snap["mode"], "block": block, "effective": rec["effective"],
                "reasons": snap["reason_codes"], "snapshot_id": rec["snapshot_id"]}

    def write_status(self, now_ms: int) -> None:
        try:
            store = self._store_oku()
            wins, unknown = self.policy.scheduled(store, "BTCUSDT", now_ms)
            d = {"at_ms": now_ms, "mode": self.cfg["mode"], "scenario": self.cfg["scenario"], "error": self.error,
                 "news_source": "VAR" if store is not None else "YOK (Haber Actor'ü çalışmıyor: kapsam UNKNOWN)",
                 "news_at_ms": store.at_ms if store is not None else None,
                 "windows": [{k: w.get(k) for k in ("topic", "event_time_ms", "wait_start_ms", "release_at_ms", "active",
                                                    "source", "end_is_assumed")} for w in wins],
                 "time_unknown": unknown, "last_checks": list(self.last.values())[-20:]}
            self.status_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.status_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, default=str), encoding="utf-8")
            os.replace(tmp, self.status_path)
        except Exception:  # noqa: BLE001 - durum dosyası emir yolunu durdurmaz
            pass
