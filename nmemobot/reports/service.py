"""N7-02 ReportService (TAŞI: wolcady/Memobot reports/service.py @ 4513deb — zamanlama, tek seferlik gönderim).

* Günlük rapor İstanbul günü bittikten sonra ayarlı saatte (varsayılan 00:05) üretilir; bot/süreç kapalıyken kaçırılan
  günler sonra tamamlanır (en çok 7 gün geriye, modülün ilk çalıştığı günden önceye gitmez).
* Yeniden üretim eski sürümü silmez (v2, v3 …).  Zamanlayıcı rapor varsa yeniden üretmez.
* Gönderim tek seferlik: gün için SENT varsa açık "yeniden gönder" onayı olmadan gönderilmez.  Sunucunun alıp almadığı
  belirsiz hata (UNCERTAIN) otomatik tekrarlanmaz.  Giriş/bağlantı hatası (hiçbir şey gitmedi) 3 kez geri çekilerek denenir.
* Çalıştığı yer: bildirim süreci (python -m nmemobot bildirim, bekçi başlatır) her turda tick(); UI elle üret/gönder/test.
  Süreçler arası gönderim kilidi dosyayla.  Varsayılan KAPALI (email_enabled=false): rapor üretilir, gönderilmez.
* Strateji, sinyal, emir, risk limiti, pozisyon DEĞİŞTİRMEZ; yalnız okur.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, timedelta
from pathlib import Path

from nmemobot.reports import daily as D
from nmemobot.reports.mailer import EMAIL_RE, HOST_RE, Mailer, MailError, PasswordStore, mask_email, subject_for
from nmemobot.reports.redact import redact
from nmemobot.reports.store import ReportStore

from nmemobot.core.jsonio import oku_nesne

DEFAULTS = {"daily_time": "00:05", "email_enabled": False, "sender": "", "recipient": "", "smtp_host": "smtp.gmail.com",
            "smtp_port": 587, "attach_md": True, "attach_json": False, "attach_chatgpt": False, "auto_send": True}
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
RETRY_BACKOFF_MS = (300_000, 900_000, 1_800_000)
CATCHUP_DAYS = 7


def _now():
    return int(time.time() * 1000)


class ReportService:
    def __init__(self, data_dir, api=None, backend=None, reason=None, secrets_dir=None, smtp_factory=None, clock=_now):
        self.d = Path(data_dir)
        self.clock = clock
        if backend is None and reason is None:
            from nmemobot.core.secret_store import pick_backend
            backend, reason = pick_backend()
        self.pw = PasswordStore(secrets_dir or (self.d / "secrets"), backend, reason)
        self.mailer = Mailer(self.pw, smtp_factory=smtp_factory)
        self.store = ReportStore(self.d)
        self.settings_path = self.d / "settings" / "reports.json"
        self._api = api
        if self.store.state().get("first_seen_day") is None:
            self.store.set_state(first_seen_day=D.local_day(self.clock()).isoformat())

    @property
    def api(self):
        if self._api is None:
            from nmemobot.api.api import Api
            self._api = Api(self.d)
        return self._api

    # ------------------------------------------------------------------ ayarlar
    def settings(self) -> dict:
        try:
            return {**DEFAULTS, **oku_nesne(self.settings_path, ad="rapor ayarları")}
        except (OSError, ValueError):
            return dict(DEFAULTS)

    def settings_view(self) -> dict:
        s = self.settings()
        return {"daily_time": s["daily_time"], "timezone": "Europe/Istanbul", "email_enabled": s["email_enabled"],
                "sender_masked": mask_email(s["sender"]), "sender_set": bool(s["sender"]),
                "recipient_masked": mask_email(s["recipient"]), "recipient_set": bool(s["recipient"]),
                "smtp_host": s["smtp_host"], "smtp_port": s["smtp_port"], "attach_md": s["attach_md"],
                "attach_json": s["attach_json"], "attach_chatgpt": s["attach_chatgpt"], "auto_send": s["auto_send"], "app_password": self.pw.info(),
                "method": f"SMTP {s['smtp_host']}:{s['smtp_port']} + uygulama şifresi (ana parola kullanılmaz)",
                "subject_example": subject_for(D.local_day(self.clock() - 86_400_000).isoformat()),
                "last_test": self.store.state().get("last_test")}

    def update_settings(self, body: dict) -> dict:
        s = self.settings()
        if "daily_time" in body:
            v = str(body["daily_time"]).strip()
            if not TIME_RE.match(v):
                raise ValueError("saat SS:DD biçiminde olmalı (ör. 00:05)")
            s["daily_time"] = v
        for k in ("email_enabled", "attach_md", "attach_json", "attach_chatgpt", "auto_send"):
            if k in body:
                if not isinstance(body[k], bool):
                    raise ValueError(f"{k} true/false olmalı")
                s[k] = body[k]
        for k in ("sender", "recipient"):
            if k in body and body[k] is not None:
                v = str(body[k]).strip()
                if v and not EMAIL_RE.match(v):
                    raise ValueError(f"{k}: geçerli bir e-posta adresi değil")
                s[k] = v
        if "smtp_host" in body:
            v = str(body["smtp_host"] or "").strip()
            if not HOST_RE.match(v):
                raise ValueError("SMTP sunucu adı geçersiz")
            s["smtp_host"] = v
        if "smtp_port" in body:
            try:
                p = int(body["smtp_port"])
            except (TypeError, ValueError):
                raise ValueError("SMTP port sayı olmalı") from None
            if p not in (25, 465, 587, 2525):
                raise ValueError("SMTP port 465 (SSL) / 587 (STARTTLS) / 25 / 2525")
            s["smtp_port"] = p
        if s["email_enabled"] and not (s["sender"] and s["recipient"] and self.pw.info()["stored"]):
            raise ValueError("açmak için gönderen, alıcı ve uygulama şifresi gerekli")
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.settings_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.settings_path)
        return self.settings_view()

    def save_password(self, pw) -> dict:
        v = str(pw or "").replace(" ", "")
        if not (8 <= len(v) <= 128):
            raise ValueError("uygulama şifresi 8-128 karakter (Gmail: 16 harf)")
        try:
            self.pw.save(v)
        except MailError as e:
            raise ValueError(str(e)) from None
        return self.settings_view()

    def forget_password(self) -> dict:
        self.pw.delete()
        s = self.settings()
        if s["email_enabled"]:
            s["email_enabled"] = False
            self.settings_path.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
        return self.settings_view()

    # ------------------------------------------------------------------ üretim
    def generate_daily(self, d: date, trigger="MANUAL") -> dict:
        self.store.set_state(running=True)
        try:
            body = redact(D.build(self.api, d, self.clock()))
            md = D.render(body)
            a, b = D.day_bounds(d)
            rep = self.store.add(d.isoformat(), from_ms=a, to_ms=b, title=subject_for(d.isoformat()), markdown=md,
                                 body=body, trigger=trigger, created_ms=self.clock())
            self.store.set_state(running=False, last_error=None, last_generated_ms=self.clock())
            return rep
        except Exception as e:
            self.store.set_state(running=False, last_error=f"{type(e).__name__}: {e}"[:300])
            raise

    def due_days(self, now_ms=None) -> list[date]:
        now_ms = self.clock() if now_ms is None else now_ms
        today = D.local_day(now_ms)
        hh, mm = map(int, self.settings()["daily_time"].split(":"))
        first = date.fromisoformat(self.store.state().get("first_seen_day") or today.isoformat())
        out = []
        for k in range(CATCHUP_DAYS, 0, -1):
            d = today - timedelta(days=k)
            if d < first:
                continue
            if now_ms >= D.day_bounds(d)[1] + (hh * 60 + mm) * 60_000 and not self.store.has(d.isoformat()):
                out.append(d)
        return out

    # ------------------------------------------------------------------ e-posta
    def send(self, report_id, trigger="MANUAL", confirm_resend=False) -> dict:
        rep = self.store.get(report_id)
        if rep is None:
            raise KeyError("rapor yok")
        s = self.settings()
        pk = rep["period_key"]
        prev = self.store.sent(pk)
        if prev and not confirm_resend:
            return {"status": "ALREADY_SENT", "send": prev,
                    "message": "Bu günün raporu zaten gönderildi; yeniden göndermek için açık onay gerekir."}
        if any(x["status"] == "UNCERTAIN" for x in self.store.sends(pk)) and not confirm_resend:
            return {"status": "UNCERTAIN_PENDING", "message": "Önceki gönderimin ulaşıp ulaşmadığı belirsiz; 'Gönderilenler' "
                                                              "klasörünü kontrol edip gerekirse açık onayla yeniden gönderin."}
        if not self.store.lock(pk):
            return {"status": "IN_PROGRESS"}
        try:
            t = self.clock()
            n = len(self.store.sends(pk, limit=1000)) + 1
            rec = {"send_id": f"send-{pk}-{n}", "report_id": report_id, "kind": "DAILY", "period_key": pk,
                   "recipient": mask_email(s["recipient"]), "subject": subject_for(pk), "status": "SENDING", "attempts": 1,
                   "created_ms": t, "updated_ms": t, "sent_ms": None, "error": None, "trigger": trigger}
            self.store.put_send(rec)
            try:
                att = []
                if s["attach_md"]:
                    att.append((f"nmemobot_gunluk_{pk}.md", rep["markdown"], "text/markdown"))
                if s["attach_json"]:
                    att.append((f"nmemobot_gunluk_{pk}.json", json.dumps(rep["json"], ensure_ascii=False, indent=1), "application/json"))
                if s["attach_chatgpt"]:
                    from nmemobot.reports.chatgpt import attachment
                    att.append((f"nmemobot_chatgpt_{pk}.md", attachment(rep["markdown"], pk), "text/markdown"))
                self.mailer.send(s, subject_for(pk), rep["markdown"], att)
                rec.update(status="SENT", sent_ms=self.clock(), updated_ms=self.clock())
            except MailError as e:
                rec.update(status="UNCERTAIN" if e.stage == "SEND" else "FAILED", error=str(e), updated_ms=self.clock())
            except Exception as e:  # noqa: BLE001
                rec.update(status="FAILED", error=type(e).__name__, updated_ms=self.clock())
            self.store.put_send(rec)
        finally:
            self.store.unlock(pk)
        return {"status": rec["status"], "send": rec, **({"error": rec["error"]} if rec["error"] else {})}

    def test_email(self) -> dict:
        t = self.clock()
        try:
            self.mailer.test(self.settings())
            r = {"ok": True, "at_ms": t, "message": "SMTP girişi başarılı (e-posta gönderilmedi)"}
        except MailError as e:
            r = {"ok": False, "at_ms": t, "message": str(e), "error": str(e)}
        self.store.set_state(last_test=r)
        return r

    def _retry_failed(self):
        t = self.clock()
        for x in self.store.sends(limit=50):
            if x["status"] != "FAILED" or x["trigger"] == "MANUAL" or self.store.sent(x["period_key"]):
                continue
            hist = [y for y in self.store.sends(x["period_key"], limit=100) if y["trigger"] != "MANUAL"]
            if len(hist) > len(RETRY_BACKOFF_MS) or any(y["status"] in ("UNCERTAIN", "SENDING") for y in hist):
                continue
            if t - max(y["updated_ms"] or 0 for y in hist) < RETRY_BACKOFF_MS[len(hist) - 1]:
                continue
            latest = self.store.latest(x["period_key"])
            if latest:
                self.send(latest["report_id"], trigger="AUTO_RETRY")

    def tick(self) -> list[str]:
        """Zamanlayıcı turu (bildirim süreci çağırır).  Döner: yapılanlar."""
        done = []
        s = self.settings()
        for d in self.due_days():
            rep = self.generate_daily(d, trigger="SCHEDULED")
            done.append(rep["report_id"])
            if s["email_enabled"] and s["auto_send"] and not self.store.sends(d.isoformat()):
                r = self.send(rep["report_id"], trigger="SCHEDULED")
                done.append(f"{d}:{r['status']}")
        if s["email_enabled"] and s["auto_send"]:
            self._retry_failed()
        return done

    def view(self) -> dict:
        st = self.store.state()
        return {"daily": self.store.list(), "sends": self.store.sends(limit=30), "settings": self.settings_view(),
                "due": [d.isoformat() for d in self.due_days()], "running": bool(st.get("running")),
                "last_error": st.get("last_error"), "last_generated_ms": st.get("last_generated_ms"),
                "process": {"pid_file": (self.d / "control" / "bildirim.pid").exists(),
                            "note": "zamanlayıcı bildirim sürecinde (bekçi başlatır)"}}
