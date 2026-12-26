"""N7-02 günlük rapor + e-posta: içerik (gerçek defter), zamanlama/telafi, tek seferlik gönderim, UNCERTAIN, gizlilik, UI uçları."""
import json
import smtplib
import time
from datetime import timedelta

import pytest

from nmemobot.reports import daily as D
from nmemobot.reports.service import ReportService
from nmemobot.api.api import Api
from ui_fixture import build

PW = "abcd efgh ijkl mnop"


class FakeBackend:
    name = "TEST"

    def encrypt(self, data, env):
        return b"T" + bytes(x ^ 7 for x in data)

    def decrypt(self, data, env):
        return bytes(x ^ 7 for x in data[1:])


class FakeSMTP:
    log = []

    def __init__(self, host, port, fail=None):
        self.host, self.port, self.fail = host, port, fail

    def ehlo(self): pass
    def starttls(self, context=None): pass
    def noop(self): pass
    def quit(self): pass
    def close(self): pass

    def login(self, u, p):
        if self.fail == "auth":
            raise smtplib.SMTPAuthenticationError(535, b"bad")
        assert p == PW.replace(" ", "")

    def send_message(self, m):
        if self.fail == "send":
            raise smtplib.SMTPServerDisconnected("kopma")
        FakeSMTP.log.append(m)
        return {}


def svc(tmp_path, clock=None, fail=None):
    build(tmp_path)
    api = Api(tmp_path, {"orders_enabled": True, "klines_fetch": False})
    return ReportService(tmp_path, api=api, backend=FakeBackend(), reason=None,
                         smtp_factory=lambda h, p: FakeSMTP(h, p, fail), clock=clock or (lambda: int(time.time() * 1000)))


def ready(s):
    s.save_password(PW)
    return s.update_settings({"sender": "bot@gmail.com", "recipient": "me@example.com", "email_enabled": True})


def test_build_uses_real_ledger(tmp_path):
    s = svc(tmp_path)
    t = s.api.closed_trades()
    day = D.local_day(max(x["exit_ms"] for x in t))
    rep = s.generate_daily(day)
    b = rep["json"]
    on_day = [x for x in t if D.local_day(x["exit_ms"]) == day]
    assert b["summary"]["n"] == len(on_day) >= 1
    assert b["summary"]["net_usdt"] == pytest.approx(sum(x["realized_usdt"] for x in on_day))
    assert b["summary"]["small_sample"] is True
    assert b["summary30"]["n"] == 3
    assert "AZ ÖRNEK" in rep["markdown"] and "FinBERT" in rep["markdown"] and "VERİ YOK" in rep["markdown"]
    assert rep["report_id"] == f"RPT-{day}-v1"
    assert s.generate_daily(day)["version"] == 2        # eski sürüm silinmez


def test_empty_day_no_fake_zero(tmp_path):
    s = svc(tmp_path)
    rep = s.generate_daily(D.local_day(int(time.time() * 1000)) - timedelta(days=20))
    assert rep["json"]["summary"] == {"n": 0}
    assert "işlem yok" in rep["markdown"]


def test_due_days_and_tick_sends_once(tmp_path):
    now = int(time.time() * 1000)
    s = svc(tmp_path, clock=lambda: now)
    s.store.set_state(first_seen_day=(D.local_day(now) - timedelta(days=3)).isoformat())
    assert len(s.due_days()) == 3 or len(s.due_days()) == 2      # bugünün 00:05'i geçmemiş olabilir
    FakeSMTP.log.clear()
    s.tick()                                                    # kapalıyken üretir, göndermez
    assert not FakeSMTP.log and not s.due_days()
    ready(s)
    s.tick()
    assert not FakeSMTP.log                                     # zaten üretilmiş günler otomatik gönderilmez


def test_send_once_and_resend_confirm(tmp_path):
    s = svc(tmp_path)
    ready(s)
    FakeSMTP.log.clear()
    rid = s.generate_daily(D.local_day(int(time.time() * 1000)))["report_id"]
    assert s.send(rid)["status"] == "SENT"
    m = FakeSMTP.log[-1]
    assert m["To"] == "me@example.com" and "N-Memobot Günlük Rapor" in m["Subject"]
    assert s.send(rid)["status"] == "ALREADY_SENT" and len(FakeSMTP.log) == 1
    assert s.send(rid, confirm_resend=True)["status"] == "SENT" and len(FakeSMTP.log) == 2


def test_uncertain_not_retried_and_login_fail_retries(tmp_path):
    now = [int(time.time() * 1000)]
    s = svc(tmp_path, clock=lambda: now[0], fail="send")
    ready(s)
    rid = s.generate_daily(D.local_day(now[0]))["report_id"]
    assert s.send(rid, trigger="SCHEDULED")["status"] == "UNCERTAIN"
    assert s.send(rid)["status"] == "UNCERTAIN_PENDING"
    s2 = svc(tmp_path / "b", clock=lambda: now[0], fail="auth")
    ready(s2)
    rid2 = s2.generate_daily(D.local_day(now[0]))["report_id"]
    r = s2.send(rid2, trigger="SCHEDULED")
    assert r["status"] == "FAILED" and "reddedildi" in r["error"]
    now[0] += 301_000
    s2._retry_failed()
    assert len(s2.store.sends(rid2.split("-v")[0].removeprefix("RPT-"))) == 2


def test_settings_validation_and_secret_never_returned(tmp_path):
    s = svc(tmp_path)
    with pytest.raises(ValueError):
        s.update_settings({"email_enabled": True})              # şifre/adres yok
    with pytest.raises(ValueError):
        s.update_settings({"daily_time": "25:00"})
    v = ready(s)
    blob = json.dumps(v)
    assert "abcd" not in blob and "efgh" not in blob and v["app_password"]["stored"]
    assert (tmp_path / "secrets" / "smtp.cred").exists()
    assert b"abcd" not in (tmp_path / "secrets" / "smtp.cred").read_bytes()
    assert s.forget_password()["email_enabled"] is False


def test_ui_endpoints(tmp_path):
    build(tmp_path)
    api = Api(tmp_path, {"orders_enabled": True, "klines_fetch": False, "cloud_backend": FakeBackend(),
                         "smtp_factory": lambda h, p: FakeSMTP(h, p)})
    code, v = api.handle("GET", "/api/reports", {}, None, True, False)
    assert code == 200 and v["daily"] == [] and v["settings"]["email_enabled"] is False
    code, r = api.handle("POST", "/api/reports/password", {}, {"password": PW}, False, True)
    assert code == 403                                          # uzaktan şifre girilmez
    assert api.handle("POST", "/api/reports/password", {}, {"password": PW}, True, False)[0] == 200
    assert api.handle("POST", "/api/reports/settings", {}, {"sender": "bot@gmail.com", "recipient": "me@example.com",
                                                            "email_enabled": True}, True, False)[0] == 200
    code, g = api.handle("POST", "/api/reports/generate", {}, {}, True, False)
    assert code == 200
    code, it = api.handle("GET", "/api/reports/item", {"id": g["report_id"]}, None, True, False)
    assert code == 200 and it["markdown"].startswith("N-Memobot Günlük Rapor")
    code, r = api.handle("POST", "/api/reports/send", {}, {"report_id": g["report_id"]}, True, False)
    assert code == 200 and r["status"] == "SENT"
    assert api.handle("POST", "/api/reports/email/test", {}, {}, True, False)[1]["ok"] is True
    assert api.handle("POST", "/api/reports/generate", {}, {"day": "2999-01-01"}, True, False)[0] == 400
    audit = (tmp_path / "ui" / "audit.jsonl").read_text(encoding="utf-8")
    assert "report_send" in audit and "me@example.com" not in audit


def test_chatgpt_template_attachment_and_endpoint(tmp_path):
    from nmemobot.reports import chatgpt as G
    assert "yalnız kullanıcı UI'dan" in G.SABIT and "N_DEVAM.md" in G.SABIT
    assert G.daily_prompt("X").startswith("RAPOR:\nX") and "ÖNCELİK" in G.daily_prompt("X", "bak")
    s = svc(tmp_path)
    ready(s)
    assert s.settings()["attach_chatgpt"] is False              # yeni özellik varsayılan KAPALI
    s.update_settings({"attach_chatgpt": True})
    FakeSMTP.log.clear()
    rid = s.generate_daily(D.local_day(int(time.time() * 1000)))["report_id"]
    assert s.send(rid)["status"] == "SENT"
    names = [p.get_filename() for p in FakeSMTP.log[-1].iter_attachments()]
    assert any(n and n.startswith("nmemobot_chatgpt_") for n in names)
    code, v = s.api.handle("GET", "/api/reports/chatgpt", {}, None, True, False)
    assert code == 200 and v["fixed"] == G.SABIT and v["daily"].startswith("RAPOR:\nN-Memobot Günlük Rapor")
    assert s.api.handle("GET", "/api/reports/chatgpt", {"id": "yok"}, None, True, False)[0] == 404
