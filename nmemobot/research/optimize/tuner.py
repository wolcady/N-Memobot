"""N5-05 Sürüm geçmişi + 'canlıya al' onay akışı (tuner).

Kaynak: wolcady/Memobot memobot/tuner.py @ 4513deb (TAŞI).  N-Memobot uyarlaması:
  * Girdi: nmemobot.research.optimize.runner.optimize() sonucu (yerel; bulut N5-04 sonra aynı biçimle gelir).
  * Kabul kapılarından (gates.evaluate) GEÇEN aday yeni bir SÜRÜM olur (live=PENDING); eski botun "Backtest ayarı"
    katmanı N-Memobot'ta yok -> aday yalnız kayıtta bekler, hiçbir ayar dosyasına yazılmaz.
  * 'Canlıya al' (approve) YALNIZ kullanıcı (UI, confirm:true): strategy_settings.json'da o stratejinin params'ı
    sürüme göre değişir (+ strategy_settings_history.jsonl); bot 10 sn içinde uygular.  Bu, Demo'daki parametre
    sürümüdür; mainnet (LIVE) kilidi bununla AÇILMAZ (LIVE-001 ayrı).
  * §9.3 olgunluk sonucu sürümle birlikte saklanır (UI gösterir); olgunluk 'AUTO_PASSED' değilse approve yine
    mümkündür ama yanıtta açıkça uyarılır (karar kullanıcının; kapı gevşetilmez, gizlenmez).
  * Geri alma (rollback): önceki onaylı sürüme (ya da sürüm 0 = ilk kayıtlı ayar) dönmek de bir onaydır.
Kayıtlar: data/tuning/{versions,decisions}.json (atomik yazım).
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from nmemobot.research.optimize import gates as G

from nmemobot.core.jsonio import oku_nesne


def _now_ms() -> int:
    return int(time.time() * 1000)


class Tuner:
    KEEP_DECISIONS = 300

    def __init__(self, data_dir, clock=_now_ms):
        self.d = Path(data_dir)
        self.dir = self.d / "tuning"
        self.sset = self.d / "settings" / "strategy_settings.json"
        self.clock = clock
        self._lock = threading.RLock()
        self.versions = self._load("versions.json", {}) or {}
        self.decisions = self._load("decisions.json", []) or []

    def _load(self, name, default):
        try:
            return json.loads((self.dir / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return default

    def _save(self, name, obj):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / (name + ".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp, self.dir / name)

    # ------------------------------------------------------------------ sonuç işle
    def process(self, res: dict, run_id: str | None = None) -> dict:
        sid = res.get("strategy")
        run_id = run_id or f"{sid}:{res.get('created_utc')}"
        with self._lock:
            if any(d.get("run_id") == run_id for d in self.decisions):
                return next(d for d in self.decisions if d.get("run_id") == run_id)
            dec = res.get("gates") or G.evaluate(res)
            rec = {"run_id": run_id, "at_ms": self.clock(), "strategy_id": sid, "status": dec["status"],
                   "reasons": dec["reasons"], "checks": dec["checks"], "candidate": dec.get("candidate"),
                   "maturity": (res.get("maturity") or {}).get("candidate"), "window": res.get("window"),
                   "trials": [res.get("n_completed"), res.get("n_trials")], "file": res.get("file"), "version": None}
            if dec["status"] == "PASSED":
                vs = self.versions.setdefault(sid, [])
                for v in vs:
                    if v.get("live") == "PENDING":
                        v["live"], v["decided_ms"] = "SUPERSEDED", self.clock()
                cand = dec["candidate"]
                ver = {"version": (vs[-1]["version"] + 1) if vs else 1, "strategy_id": sid, "run_id": run_id,
                       "at_ms": self.clock(), "params": cand["params"], "prev_params": cand.get("baseline_params"),
                       "diff": cand.get("diff"), "in_sample": {k: cand.get(k) for k in ("metrics", "sharpe", "dsr", "pbo",
                                                                                         "consistency")},
                       "holdout": cand.get("holdout"), "baseline_holdout": cand.get("baseline_holdout"),
                       "holdout_window": cand.get("holdout_window"), "maturity": rec["maturity"],
                       "live": "PENDING", "decided_ms": None, "decided_by": None}
                vs.append(ver)
                rec["version"] = ver["version"]
                self._save("versions.json", self.versions)
            self.decisions = (self.decisions + [rec])[-self.KEEP_DECISIONS:]
            self._save("decisions.json", self.decisions)
            return rec

    # ------------------------------------------------------------------ onay / ret / geri al
    def _find(self, sid, version):
        return next((v for v in self.versions.get(sid) or [] if v.get("version") == version), None)

    def _write_params(self, sid, params, by, note) -> tuple[bool, str | None]:
        try:
            ss = oku_nesne(self.sset, ad="strategy_settings.json")
        except (OSError, ValueError) as e:
            return False, f"strategy_settings.json okunamadı: {e}"
        cur = (ss.get("strategies") or {}).get(sid)
        if cur is None:
            return False, f"ayar dosyasında yok: {sid}"
        old = dict(cur.get("params") or {})
        cur["params"] = {**old, **params}
        ss["version"] = int(ss.get("version") or 0) + 1
        tmp = self.sset.with_suffix(".tmp")
        tmp.write_text(json.dumps(ss, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.sset)
        with open(self.sset.parent / "strategy_settings_history.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at_ms": self.clock(), "sid": sid, "by": by, "version": ss["version"], "note": note,
                                 "changes": {"params": {k: [old.get(k), v] for k, v in params.items()
                                                        if old.get(k) != v}}}, ensure_ascii=False) + "\n")
        return True, None

    def approve(self, sid, version, confirm=False, by="KULLANICI:ui"):
        if confirm is not True:
            return 400, {"error": "confirm: true gerekli"}
        with self._lock:
            v = self._find(sid, version)
            if v is None:
                return 404, {"error": "sürüm yok"}
            if v.get("live") != "PENDING":
                return 409, {"error": f"bu sürüm onay beklemiyor ({v.get('live')})"}
            ok, err = self._write_params(sid, v["params"], by, f"canlıya al v{version}")
            if not ok:
                return 400, {"error": err}
            for o in self.versions[sid]:
                if o.get("live") == "APPROVED":
                    o["live"] = "RETIRED"
            v["live"], v["decided_ms"], v["decided_by"] = "APPROVED", self.clock(), by
            self._save("versions.json", self.versions)
        warn = None
        if (v.get("maturity") or {}).get("status") != "AUTO_PASSED":
            warn = (f"§9.3 olgunluk {((v.get('maturity') or {}).get('status'))}: parametre sürümü Demo'da uygulandı; "
                    "canary/LIVE için olgunluk + Demo tutarlılığı ayrıca gerekir")
        return 200, {"ok": True, "warning": warn, **self.status_view()}

    def reject(self, sid, version, confirm=False, by="KULLANICI:ui"):
        if confirm is not True:
            return 400, {"error": "confirm: true gerekli"}
        with self._lock:
            v = self._find(sid, version)
            if v is None:
                return 404, {"error": "sürüm yok"}
            if v.get("live") != "PENDING":
                return 409, {"error": f"bu sürüm onay beklemiyor ({v.get('live')})"}
            v["live"], v["decided_ms"], v["decided_by"] = "REJECTED", self.clock(), by
            self._save("versions.json", self.versions)
        return 200, self.status_view()

    def rollback(self, sid, version, confirm=False, by="KULLANICI:ui"):
        """Daha önce onaylanmış (RETIRED) bir sürüme ya da version=0 ile ilk sürümün önceki ayarına dön."""
        if confirm is not True:
            return 400, {"error": "confirm: true gerekli"}
        with self._lock:
            vs = self.versions.get(sid) or []
            if version == 0:
                first = next((v for v in vs if v.get("prev_params")), None)
                if first is None:
                    return 404, {"error": "ilk ayar kaydı yok"}
                params = first["prev_params"]
            else:
                v = self._find(sid, version)
                if v is None or v.get("live") not in ("RETIRED", "APPROVED"):
                    return 409, {"error": "yalnız daha önce onaylanmış sürüme dönülür"}
                params = v["params"]
            ok, err = self._write_params(sid, params, by, f"geri al -> v{version}")
            if not ok:
                return 400, {"error": err}
            for o in vs:
                if o.get("live") == "APPROVED":
                    o["live"] = "RETIRED"
                if version and o.get("version") == version:
                    o["live"], o["decided_ms"], o["decided_by"] = "APPROVED", self.clock(), by
            self._save("versions.json", self.versions)
        return 200, self.status_view()

    # ------------------------------------------------------------------ görünüm
    def pending(self) -> list[dict]:
        return [v for vs in self.versions.values() for v in vs if v.get("live") == "PENDING"]

    def status_view(self) -> dict:
        return {"gates": G.DEFAULTS, "maturity_thresholds": G.MATURITY, "pending": self.pending(),
                "versions": {sid: vs[-10:] for sid, vs in self.versions.items()}, "decisions": self.decisions[-40:]}

    def history_view(self, sid=None) -> dict:
        vs = [v for k, lst in self.versions.items() if sid in (None, k) for v in lst]
        ds = [d for d in self.decisions if sid in (None, d.get("strategy_id"))]
        best, live = {}, {}
        for v in vs:
            r = ((v.get("holdout") or {}).get("metrics") or {}).get("net_return_pct")
            if r is None or v.get("live") == "REJECTED":
                continue
            b = best.get(v["strategy_id"])
            if b is None or r > b["holdout_net_pct"]:
                best[v["strategy_id"]] = {"version": v["version"], "holdout_net_pct": r, "live": v.get("live")}
        for k, lst in self.versions.items():
            ap = [v for v in lst if v.get("live") == "APPROVED"]
            live[k] = ap[-1]["version"] if ap else 0
        return {"versions": sorted(vs, key=lambda v: v.get("at_ms") or 0, reverse=True),
                "decisions": sorted(ds, key=lambda d: d.get("at_ms") or 0, reverse=True), "best": best,
                "live_version": live, "strategies": sorted({d.get("strategy_id") for d in self.decisions} | set(self.versions))}
