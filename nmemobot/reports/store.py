"""Rapor deposu (eski reports/store.py SQLite yerine dosya; anlamı aynı).

data/reports/daily/<gün>_v<n>.json (+ .md)  — yeniden üretim eski sürümü silmez, yeni sürüm ekler
data/reports/sends.jsonl                    — gönderim denemeleri (aynı send_id'nin son satırı geçerli)
data/reports/state.json                     — ilk gün, son hata, son test
Süreçler arası gönderim kilidi: data/reports/sending_<gün>.lock (O_EXCL; 15 dk'dan eskisi bayat sayılır).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

LOCK_STALE_S = 900


class ReportStore:
    def __init__(self, data_dir):
        self.root = Path(data_dir) / "reports"
        self.dd = self.root / "daily"
        self.sends_path = self.root / "sends.jsonl"
        self.state_path = self.root / "state.json"

    # ---- durum
    def state(self) -> dict:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def set_state(self, **kw) -> None:
        st = {**self.state(), **kw}
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.state_path)

    # ---- raporlar
    def _versions(self, day: str) -> list[Path]:
        return sorted(self.dd.glob(f"{day}_v*.json"), key=lambda p: int(p.stem.rsplit("_v", 1)[1])) if self.dd.exists() else []

    def add(self, day: str, *, from_ms, to_ms, title, markdown, body, trigger, created_ms) -> dict:
        self.dd.mkdir(parents=True, exist_ok=True)
        v = len(self._versions(day)) + 1
        rid = f"RPT-{day}-v{v}"
        rec = {"report_id": rid, "kind": "DAILY", "period_key": day, "version": v, "from_ms": from_ms, "to_ms": to_ms,
               "title": title, "trigger": trigger, "created_ms": created_ms, "json": body}
        (self.dd / f"{day}_v{v}.md").write_text(markdown, encoding="utf-8")
        tmp = self.dd / f"{day}_v{v}.tmp"
        tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.dd / f"{day}_v{v}.json")
        return {**rec, "markdown": markdown}

    def get(self, rid: str, full=True) -> dict | None:
        try:
            day, v = rid.removeprefix("RPT-").rsplit("-v", 1)
            p = self.dd / f"{day}_v{int(v)}.json"
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if full:
            rec["markdown"] = p.with_suffix(".md").read_text(encoding="utf-8")
        else:
            rec.pop("json", None)
        return rec

    def has(self, day: str) -> bool:
        return bool(self._versions(day))

    def latest(self, day: str) -> dict | None:
        vs = self._versions(day)
        return self.get(f"RPT-{day}-v{vs[-1].stem.rsplit('_v', 1)[1]}") if vs else None

    def list(self, limit=60) -> list[dict]:
        if not self.dd.exists():
            return []
        out = []
        for p in sorted(self.dd.glob("*_v*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
            try:
                r = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            r.pop("json", None)
            out.append(r)
        return sorted(out, key=lambda r: (r["period_key"], r["version"]), reverse=True)

    # ---- gönderimler
    def put_send(self, s: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.sends_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")

    def sends(self, period_key=None, limit=30) -> list[dict]:
        by = {}
        try:
            for ln in self.sends_path.read_text(encoding="utf-8").splitlines():
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                by[r["send_id"]] = r
        except OSError:
            return []
        out = [r for r in by.values() if period_key is None or r["period_key"] == period_key]
        return sorted(out, key=lambda r: r.get("created_ms") or 0, reverse=True)[:limit]

    def sent(self, period_key) -> dict | None:
        return next((r for r in self.sends(period_key, 1000) if r["status"] == "SENT"), None)

    # ---- süreçler arası kilit
    def lock(self, day: str) -> bool:
        self.root.mkdir(parents=True, exist_ok=True)
        p = self.root / f"sending_{day}.lock"
        try:
            if time.time() - p.stat().st_mtime > LOCK_STALE_S:
                p.unlink()
        except OSError:
            pass
        try:
            os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except OSError:
            return False

    def unlock(self, day: str) -> None:
        try:
            (self.root / f"sending_{day}.lock").unlink()
        except OSError:
            pass
