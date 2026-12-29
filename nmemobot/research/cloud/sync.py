"""N5-04 bot tarafı: bulut planını/girdilerini GitHub'a gönderir, şifreli sonuçları indirip çözer, tuner'a işler.

Kaynak: wolcady/Memobot memobot/cloud_sync.py @ 4513deb (TAŞI).  N-Memobot uyarlaması:
  * Girdiler (strateji ayarları, risk limitleri, gereken sembollerin exchangeInfo'su) ve plan Actions DEĞİŞKENLERİ
    olarak gönderilir (NM_INPUTS / NM_PLAN; git commit/push yok, bekçinin çalışma kopyası değişmez).
  * Sonuç: iş akışı bulut-backtest.yml, artifact adı nm-opt-<SID>; her sonuç Tuner.process (kapıdan geçen aday
    ONAY BEKLER; hiçbir ayar yazılmaz) + data/tuning/latest_<SID>.json (UI).
  * GitHub token'ı ve sonuç anahtarı Binance anahtarıyla AYNI güvenli depoda (DPAPI / AES-GCM), düz metin yok.
    Token izni: Actions read + Variables read/write (yalnız bu repo).  Token hiçbir yanıtta/logda görünmez.
"""
from __future__ import annotations

import io
import json
import os
import re
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from nmemobot.core.secret_store import SecretStoreError, pick_backend

from nmemobot.core.jsonio import coz_nesne, oku_nesne

WORKFLOW = "bulut-backtest.yml"
ART_PREFIX = "nm-opt-"
API = "https://api.github.com"
EVERY_MS = 30 * 60_000
TAG = "CLOUD"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _now_ms() -> int:
    return int(time.time() * 1000)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def http_get(url, headers=None, timeout=60.0, follow_without_auth=False):
    """Artifact 302 ile blob deposuna yönlenir: yönlendirme elle izlenir, token o sunucuya GÖNDERİLMEZ."""
    op = urllib.request.build_opener(_NoRedirect)
    try:
        with op.open(urllib.request.Request(url, headers=headers or {}), timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308) and follow_without_auth and e.headers.get("Location"):
            with urllib.request.urlopen(e.headers["Location"], timeout=timeout) as r2:
                return r2.status, dict(r2.headers), r2.read()
        return e.code, dict(e.headers or {}), e.read() if hasattr(e, "read") else b""


def http_send(method, url, headers=None, body=None, timeout=30.0):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={**(headers or {}), "Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read() if hasattr(e, "read") else b""


def _mask(t: str) -> str:
    t = str(t or "")
    return (t[:4] + "…" + t[-4:]) if len(t) > 12 else "…"


class CloudSync:
    def __init__(self, data_dir, http=http_get, send=http_send, backend=None, reason=None, clock=_now_ms,
                 secrets_dir=None):
        self.d = Path(data_dir)
        self.http, self.send, self.clock = http, send, clock
        if backend is None and reason is None:
            backend, reason = pick_backend()
        self.backend, self.reason = backend, reason
        self.cred = Path(secrets_dir or (self.d / "secrets")) / "cloud.cred"
        self.state_path = self.d / "settings" / "cloud.json"
        self.state = {"repo": "wolcady/N-Memobot", "enabled": False, "imported": [], "last_check_ms": None,
                      "last_error": None, "last_import": None, "plan": None, "plan_pushed": None}
        try:
            self.state.update(oku_nesne(self.state_path, ad="sync durumu"))
        except (OSError, ValueError):
            pass
        self.busy = False

    def _save_state(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.state_path)

    # ------------------------------------------------------------------ gizli bilgiler
    def _secrets(self) -> dict:
        if self.backend is None or not self.cred.exists():
            return {}
        d = coz_nesne(self.backend.decrypt(self.cred.read_bytes(), TAG).decode(), ad="bulut kimliği")
        if d.get("tag") != TAG:
            raise SecretStoreError("kayıt bulut senkronuna ait değil")
        return d

    def _put_secrets(self, **kw):
        if self.backend is None:
            raise SecretStoreError("güvenli kalıcı saklama kurulu değil: " + (self.reason or ""))
        data = json.dumps({**self._secrets(), **kw, "tag": TAG}).encode()
        enc = self.backend.encrypt(data, TAG)
        if self.backend.decrypt(enc, TAG) != data:
            raise SecretStoreError("şifreleme doğrulaması başarısız")
        self.cred.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cred.with_suffix(".tmp")
        tmp.write_bytes(enc)
        os.replace(tmp, self.cred)

    def save_token(self, token):
        t = str(token or "").strip()
        if not re.match(r"^(github_pat_|ghp_)[A-Za-z0-9_]{20,}$", t):
            return 400, {"error": "GitHub token'ı github_pat_… ya da ghp_… ile başlamalı"}
        try:
            self._put_secrets(token=t)
        except SecretStoreError as e:
            return 409, {"error": str(e)}
        return 200, self.status_view()

    def generate_key(self):
        from nmemobot.research.cloud import crypto as K
        if self._secrets().get("key"):
            return 409, {"error": "anahtar zaten var (değiştirmek GitHub secret'ını da değiştirmeyi gerektirir)"}
        k = K.new_key()
        try:
            self._put_secrets(key=k)
        except SecretStoreError as e:
            return 409, {"error": str(e)}
        return 200, {"key": k, "secret_name": K.ENV,
                     "note": "GitHub -> Settings -> Secrets and variables -> Actions -> New repository secret (bir kez)"}

    def reveal_key(self):
        from nmemobot.research.cloud import crypto as K
        k = self._secrets().get("key")
        return (200, {"key": k, "secret_name": K.ENV}) if k else (404, {"error": "anahtar yok: önce 'Anahtar üret'"})

    def save_settings(self, b):
        b = b if isinstance(b, dict) else {}
        if "repo" in b:
            if not REPO_RE.match(str(b["repo"])):
                return 400, {"error": "repo: sahip/ad (örn. wolcady/N-Memobot)"}
            self.state["repo"] = str(b["repo"])
        if "enabled" in b:
            if not isinstance(b["enabled"], bool):
                return 400, {"error": "enabled: true/false"}
            self.state["enabled"] = b["enabled"]
        self._save_state()
        return 200, self.status_view()

    # ------------------------------------------------------------------ plan + girdiler -> Actions değişkenleri
    def _h(self, token):
        return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "nmemobot"}

    def _put_var(self, token, name, value) -> int:
        repo = self.state["repo"]
        st, _, _ = self.send("PATCH", f"{API}/repos/{repo}/actions/variables/{name}", self._h(token),
                             {"name": name, "value": value})
        if st == 404:
            st, _, _ = self.send("POST", f"{API}/repos/{repo}/actions/variables", self._h(token), {"name": name, "value": value})
        return st

    def push_plan(self, plan: dict, inputs: dict) -> tuple[int, dict]:
        from nmemobot.research.cloud.job import encode_inputs, validate_plan
        from nmemobot.research.optimize.runner import GROUP_CLASSES
        from nmemobot.strategies.host import PORTED
        err = validate_plan(plan, set(PORTED) | set(GROUP_CLASSES))
        if err:
            return 400, {"error": "geçersiz plan", "errors": err}
        enc = encode_inputs(inputs)
        if len(enc) > 47_000:
            return 400, {"error": f"girdiler çok büyük ({len(enc)} bayt > 47000; Actions değişkeni sınırı)"}
        try:
            s = self._secrets()
        except SecretStoreError as e:
            return 409, {"error": str(e)}
        if not s.get("token"):
            return 409, {"error": "GitHub token'ı yok"}
        body = {k: plan[k] for k in ("strategies", "window_days", "oos_days", "n_trials") if k in plan}
        st1 = self._put_var(s["token"], "NM_PLAN", json.dumps(body))
        st2 = self._put_var(s["token"], "NM_INPUTS", enc) if st1 in (200, 201, 204) else None
        ok = st1 in (200, 201, 204) and st2 in (200, 201, 204)
        msg = "plan ve girdiler GitHub'a gönderildi (günlük koşu ve elle koşu bunu kullanır)" if ok else \
            (f"GitHub reddetti (HTTP {st1}/{st2}): token'a 'Variables: Read and write' izni verin"
             if (st1 in (401, 403) or st2 in (401, 403)) else f"gönderilemedi: HTTP {st1}/{st2}")
        self.state["plan"] = {**body, "updated_ms": self.clock()}
        self.state["plan_pushed"] = {"at_ms": self.clock(), "ok": ok, "message": msg}
        self._save_state()
        return (200 if ok else 502), {"ok": ok, "note": msg, **({} if ok else {"error": msg})}

    # ------------------------------------------------------------------ görünüm
    def status_view(self) -> dict:
        try:
            s, serr = self._secrets(), None
        except SecretStoreError as e:
            s, serr = {}, str(e)
        return {**{k: self.state.get(k) for k in ("repo", "enabled", "last_check_ms", "last_error", "last_import", "plan",
                                                  "plan_pushed")},
                "imported_count": len(self.state.get("imported") or []), "token_stored": bool(s.get("token")),
                "token_masked": _mask(s.get("token")) if s.get("token") else None, "key_stored": bool(s.get("key")),
                "secret_error": serr, "persistent_available": self.backend is not None, "persistent_reason": self.reason,
                "busy": self.busy, "every_minutes": EVERY_MS // 60_000, "workflow": WORKFLOW,
                "schedule": "her gün 01:17 UTC (04:17 TSİ)"}

    # ------------------------------------------------------------------ senkron
    def _api(self, token, path):
        st, _, body = self.http(API + path, self._h(token))
        if st != 200:
            try:
                msg = json.loads(body.decode()).get("message", "")
            except (ValueError, AttributeError):
                msg = ""
            raise RuntimeError(f"GitHub API {path.split('?')[0]}: HTTP {st} {msg}".strip())
        return json.loads(body.decode())

    def sync_once(self) -> dict:
        from nmemobot.research.cloud import crypto as K
        from nmemobot.research.optimize.tuner import Tuner
        self.busy = True
        out = {"imported": [], "skipped": []}
        try:
            s = self._secrets()
            if not s.get("token") or not s.get("key"):
                raise RuntimeError("GitHub token'ı ve sonuç anahtarı gerekli")
            repo = self.state["repo"]
            runs = self._api(s["token"], f"/repos/{repo}/actions/workflows/{WORKFLOW}/runs?per_page=15")
            done = set(self.state.get("imported") or [])
            tu = Tuner(self.d)
            for r in sorted(runs.get("workflow_runs") or [], key=lambda x: x.get("id", 0)):
                rid = r.get("id")
                if rid in done or r.get("status") != "completed":
                    continue                                # süren koşu: bittiğinde alınır (kısmi başarı da olur)
                arts = self._api(s["token"], f"/repos/{repo}/actions/runs/{rid}/artifacts")
                mine = [a for a in arts.get("artifacts") or [] if str(a.get("name", "")).startswith(ART_PREFIX)
                        and not a.get("expired")]
                if not mine:
                    out["skipped"].append({"run_id": rid, "why": "sonuç yok / süresi dolmuş / iş başarısız"})
                for a in mine:
                    st, _, z = self.http(a["archive_download_url"], {"Authorization": f"Bearer {s['token']}",
                                                                     "User-Agent": "nmemobot"}, follow_without_auth=True)
                    if st != 200:
                        raise RuntimeError(f"artifact indirilemedi: HTTP {st}")
                    with zipfile.ZipFile(io.BytesIO(z)) as zf:
                        for name in zf.namelist():
                            if not name.endswith(".json.enc"):
                                continue
                            res = json.loads(K.decrypt(s["key"], zf.read(name)).decode())
                            sid = res.get("strategy")
                            if not re.fullmatch(r"S\d\d_[A-Z0-9_]+", str(sid)) or not isinstance(res.get("gates"), dict):
                                raise RuntimeError(f"{name}: geçersiz sonuç dosyası")
                            res["cloud_run"] = {"run_id": rid, "html_url": r.get("html_url"), "event": r.get("event"),
                                                "created_at": r.get("created_at")}
                            td = self.d / "tuning"
                            (td / "cloud").mkdir(parents=True, exist_ok=True)
                            txt = json.dumps(res, ensure_ascii=False, default=str)
                            f = td / "cloud" / f"{rid}_{sid}.json"
                            f.write_text(txt, encoding="utf-8")
                            res["file"] = str(f)
                            lp = td / f"latest_{sid}.json"
                            try:
                                prev = oku_nesne(lp).get("created_utc") or ""
                            except (OSError, ValueError):
                                prev = ""
                            if (res.get("created_utc") or "") >= prev:
                                lp.write_text(json.dumps(res, ensure_ascii=False, default=str), encoding="utf-8")
                            rec = tu.process(res, run_id=f"cloud:{rid}:{sid}")
                            out["imported"].append({"run_id": rid, "strategy": sid, "gates": rec["status"],
                                                    "version": rec.get("version")})
                done.add(rid)
            self.state["imported"] = sorted(done)[-500:]
            self.state["last_error"] = None
            if out["imported"]:
                self.state["last_import"] = {"at_ms": self.clock(), **out["imported"][-1]}
        except Exception as e:  # noqa: BLE001 - görünür kalır
            self.state["last_error"] = f"{type(e).__name__}: {str(e)[:300]}"
            out["error"] = self.state["last_error"]
        finally:
            self.state["last_check_ms"] = self.clock()
            self._save_state()
            self.busy = False
        return out

    def due(self) -> bool:
        lc = self.state.get("last_check_ms")
        return bool(self.state.get("enabled")) and (lc is None or self.clock() - lc >= EVERY_MS)


def collect_inputs(data_dir, exchange_info: dict) -> dict:
    """Bulut işi için girdiler: kullanıcının strateji ayarları + risk limitleri + yalnız gereken sembollerin
    exchangeInfo satırları (gizli bilgi yok)."""
    d = Path(data_dir) / "settings"
    ss = json.loads((d / "strategy_settings.json").read_text(encoding="utf-8"))
    syms = {s for c in (ss.get("strategies") or {}).values() for s in (c.get("symbols") or [])}
    rl = None
    if (d / "risk_limits.json").exists():
        rl = json.loads((d / "risk_limits.json").read_text(encoding="utf-8"))
    return {"strategy_settings": ss, "risk_limits": rl,
            "exchange_info": {"symbols": [r for r in exchange_info.get("symbols", []) if r.get("symbol") in syms]}}
