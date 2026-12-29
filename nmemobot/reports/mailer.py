"""SMTP gönderimi (TAŞI: wolcady/Memobot reports/mailer.py @ 4513deb).

Değişen: sunucu/port ayarlı (varsayılan Gmail smtp.gmail.com:587 STARTTLS; 465 = SSL); parola N-Memobot güvenli
deposunda (DPAPI / AES-GCM, data/secrets/smtp.cred), yanıtlarda yalnız maskeli; loglanmaz.  Gmail'de ana parola
DEĞİL, 2 adımlı doğrulamayla üretilen 16 haneli uygulama şifresi kullanılır.
"""
from __future__ import annotations

import json
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

from nmemobot.core.jsonio import coz_nesne

TAG = "SMTP"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HOST_RE = re.compile(r"^[A-Za-z0-9.-]{3,253}$")


class MailError(Exception):
    """stage: LOGIN (hiçbir şey gönderilmedi -> tekrar güvenli) · SEND (sunucu almış olabilir -> UNCERTAIN, otomatik
    tekrarlanmaz) · REFUSED (alıcı reddedildi)."""
    def __init__(self, msg, stage="LOGIN"):
        super().__init__(msg)
        self.stage = stage


def mask_email(a: str | None) -> str | None:
    if not a or "@" not in a:
        return None
    u, d = a.split("@", 1)
    return (u[:2] + "…" if len(u) > 2 else u[:1] + "…") + "@" + d


def subject_for(day: str) -> str:
    return f"N-Memobot Günlük Rapor | {day}"


def _clean_err(e: Exception) -> str:
    s = f"{type(e).__name__}: {e}"
    s = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<EMAIL>", s)
    return s[:300]


class PasswordStore:
    """Uygulama şifresi: güvenli depoda tek dosya.  backend None -> kalıcı saklama yok (kaydetme reddedilir)."""
    def __init__(self, secrets_dir, backend, reason=None):
        self.path = Path(secrets_dir) / "smtp.cred"
        self.backend, self.reason = backend, reason

    def load(self) -> str | None:
        if self.backend is None or not self.path.exists():
            return None
        d = coz_nesne(self.backend.decrypt(self.path.read_bytes(), TAG).decode(), ad="posta kimliği")
        return d.get("pw") if d.get("tag") == TAG else None

    def save(self, pw: str) -> None:
        if self.backend is None:
            raise MailError("güvenli kalıcı saklama yok: " + (self.reason or ""))
        data = json.dumps({"pw": pw, "tag": TAG}).encode()
        enc = self.backend.encrypt(data, TAG)
        if self.backend.decrypt(enc, TAG) != data:
            raise MailError("şifreleme doğrulaması başarısız")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(enc)
        os.replace(tmp, self.path)

    def delete(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass

    def info(self) -> dict:
        try:
            pw = self.load()
            err = None
        except Exception as e:  # noqa: BLE001
            pw, err = None, type(e).__name__
        return {"stored": bool(pw), "masked": ("••••" + pw[-2:]) if pw else None, "error": err,
                "persistent_available": self.backend is not None, "persistent_reason": self.reason}


class Mailer:
    def __init__(self, pwstore: PasswordStore, smtp_factory=None, timeout=30):
        self.pw = pwstore
        self.timeout = timeout
        self.smtp_factory = smtp_factory or self._default_factory

    def _default_factory(self, host, port):
        if int(port) == 465:
            return smtplib.SMTP_SSL(host, port, timeout=self.timeout, context=ssl.create_default_context())
        return smtplib.SMTP(host, port, timeout=self.timeout)

    def _login(self, cfg):
        sender = cfg.get("sender")
        pw = self.pw.load()
        if not sender or not EMAIL_RE.match(sender):
            raise MailError("gönderen adresi ayarlı değil")
        if not pw:
            raise MailError("uygulama şifresi kayıtlı değil")
        host, port = cfg.get("smtp_host") or "smtp.gmail.com", int(cfg.get("smtp_port") or 587)
        try:
            s = self.smtp_factory(host, port)
        except Exception as e:  # noqa: BLE001
            raise MailError("SMTP bağlantısı kurulamadı: " + _clean_err(e)) from None
        try:
            s.ehlo()
            if port != 465:
                s.starttls(context=ssl.create_default_context())
                s.ehlo()
            s.login(sender, pw.replace(" ", ""))
        except smtplib.SMTPAuthenticationError as e:
            try:
                s.quit()
            except Exception:  # noqa: BLE001
                pass
            raise MailError("SMTP girişi reddedildi (uygulama şifresi / 2 adımlı doğrulama kontrol edin) "
                            f"[{getattr(e, 'smtp_code', '')}]") from None
        except Exception as e:  # noqa: BLE001
            try:
                s.close()
            except Exception:  # noqa: BLE001
                pass
            raise MailError("SMTP bağlantısı kurulamadı: " + _clean_err(e)) from None
        return s

    def test(self, cfg) -> dict:
        s = self._login(cfg)
        try:
            s.noop()
        finally:
            try:
                s.quit()
            except Exception:  # noqa: BLE001
                pass
        return {"ok": True}

    def send(self, cfg, subject, body, attachments=()) -> dict:
        rcpt = cfg.get("recipient")
        if not rcpt or not EMAIL_RE.match(rcpt):
            raise MailError("alıcı adresi ayarlı değil")
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = cfg.get("sender"), rcpt, subject
        m["X-NMemobot-Report"] = subject.rsplit("|", 1)[-1].strip()
        m.set_content(body, subtype="plain", charset="utf-8")
        for name, data, mime in attachments:
            main, sub = mime.split("/", 1)
            m.add_attachment(data.encode("utf-8") if isinstance(data, str) else data, maintype=main, subtype=sub, filename=name)
        s = self._login(cfg)
        try:
            refused = s.send_message(m)
        except Exception as e:  # noqa: BLE001
            raise MailError("gönderim hatası: " + _clean_err(e), stage="SEND") from None
        finally:
            try:
                s.quit()
            except Exception:  # noqa: BLE001
                pass
        if refused:
            raise MailError("alıcı reddedildi", stage="REFUSED")
        return {"ok": True}
