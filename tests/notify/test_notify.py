"""N7-01 Telegram bildirimleri + N7-04 bot yanıt vermiyor: defter/bekçi/sağlık -> mesaj, kuyruk, yeniden deneme, gizlilik."""
import json
import os
import time
from pathlib import Path

from nmemobot.notify import service as NS

TOKEN = "123456789:" + "A" * 35


class FakeBackend:
    name = "TEST"

    def encrypt(self, data, env):
        return b"T" + bytes(x ^ 5 for x in data)

    def decrypt(self, data, env):
        return bytes(x ^ 5 for x in data[1:])


class FakeTg:
    def __init__(self, fail=None):
        self.sent, self.fail = [], list(fail or [])

    def __call__(self, url, body, timeout):
        assert TOKEN in url
        m = url.rsplit("/", 1)[1]
        if m == "sendMessage":
            if self.fail:
                code, txt = self.fail.pop(0)
                return code, txt
            self.sent.append(json.loads(body)["text"])
            return 200, json.dumps({"ok": True, "result": {}})
        if m == "getMe":
            return 200, json.dumps({"ok": True, "result": {"username": "nm_bot"}})
        if m == "getUpdates":
            return 200, json.dumps({"ok": True, "result": [{"message": {"chat": {"id": 42, "type": "private", "first_name": "W"}}}]})
        return 404, json.dumps({"ok": False, "error_code": 404})


def svc(tmp_path, tg):
    return NS.NotifyService(tmp_path, transport=tg, backend=FakeBackend(), reason=None)


def ledger(tmp_path, *recs):
    d = Path(tmp_path) / "ledger"
    d.mkdir(exist_ok=True)
    with open(d / "trades_20261225.jsonl", "a", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r) + "\n")


def setup(tmp_path, tg):
    s = svc(tmp_path, tg)
    assert s.save_token(TOKEN)[0] == 200
    assert s.update_settings({"enabled": True})[0] == 400              # sohbet seçilmeden açılmaz
    assert s.update_settings({"chat_id": 42, "enabled": True})[0] == 200
    return s


def test_first_run_skips_history_then_sends_new_events(tmp_path):
    tg = FakeTg()
    ledger(tmp_path, {"t": "entry_submitted", "s": "OLD", "side": "LONG"})
    s = setup(tmp_path, tg)
    s.tick(sleep=lambda x: None)
    assert tg.sent == []                                                # geçmiş gönderilmez
    ledger(tmp_path, {"t": "entry_submitted", "s": "BTCUSDT", "side": "LONG", "qty": "0.01", "ref": "50000", "sl": "49500",
                      "tp": "None", "src": "S20_SUPERTREND"},
           {"t": "kill_switch", "on": True}, {"t": "intent_rejected", "s": "X", "why": "Risk"},
           {"t": "position_closed", "s": "BTCUSDT-PERP", "side": "LONG", "net": -3.2, "why": "INITIAL_STOP",
            "avg_px_open": 50000, "avg_px_close": 49500, "src": "S20_SUPERTREND"})
    NS.NotifyService(tmp_path, transport=tg, backend=FakeBackend(), reason=None).tick(sleep=lambda x: None)
    assert len(tg.sent) == 3 and "GİRİŞ BTCUSDT" in tg.sent[0] and "hedef" not in tg.sent[0]
    assert "KILL SWITCH" in tg.sent[1] and "net -3.2" in tg.sent[2]       # reddedilenler varsayılan kapalı
    NS.NotifyService(tmp_path, transport=tg, backend=FakeBackend(), reason=None).tick(sleep=lambda x: None)
    assert len(tg.sent) == 3                                            # bir kez


def test_retry_and_config_error(tmp_path):
    tg = FakeTg(fail=[(502, "bad gateway")])
    s = setup(tmp_path, tg)
    s.tick(sleep=lambda x: None)
    ledger(tmp_path, {"t": "limits_error", "why": "bozuk"})
    s.tick(sleep=lambda x: None)
    assert tg.sent == [] and len(s.state["queue"]) == 1 and s.state["queue"][0]["attempts"] == 1
    s.state["queue"][0]["next_s"] = 0
    s.tick(sleep=lambda x: None)
    assert len(tg.sent) == 1 and "Risk ayarı geçersiz" in tg.sent[0]
    tg.fail = [(403, json.dumps({"ok": False, "error_code": 403, "description": f"bot{TOKEN} blocked"}))]
    ledger(tmp_path, {"t": "kill_switch", "on": False})
    s.tick(sleep=lambda x: None)
    assert "FORBIDDEN" not in s.state["last_error"] and TOKEN not in s.state["last_error"]   # token temizlenir


def test_bot_not_responding_alert_and_recovery(tmp_path):
    tg = FakeTg()
    s = setup(tmp_path, tg)
    st = Path(tmp_path) / "status"
    st.mkdir()
    (st / "feed.json").write_text("{}")
    (st / "execution.json").write_text(json.dumps({"positions": [{"symbol": "ETHUSDT", "side": "SHORT", "qty": 1, "stop": 3100,
                                                                  "own": True, "protected": True}]}))
    s.tick(sleep=lambda x: None)
    old = time.time() - 600
    os.utime(st / "feed.json", (old, old))
    s.tick(sleep=lambda x: None)
    assert len(tg.sent) == 1 and "YANIT VERMİYOR" in tg.sent[0] and "ETHUSDT SHORT 1 · stop 3100" in tg.sent[0]
    s.tick(sleep=lambda x: None)
    assert len(tg.sent) == 1                                            # tekrar etmez
    os.utime(st / "feed.json", None)
    s.tick(sleep=lambda x: None)
    assert "yeniden yanıt" in tg.sent[-1]


def test_disabled_does_not_queue(tmp_path):
    tg = FakeTg()
    s = svc(tmp_path, tg)
    s.save_token(TOKEN)
    s.tick(sleep=lambda x: None)
    ledger(tmp_path, {"t": "kill_switch", "on": True})
    s.tick(sleep=lambda x: None)
    assert s.state["queue"] == [] and tg.sent == []


def test_bekci_event_and_ui_endpoints(tmp_path):
    tg = FakeTg()
    s = setup(tmp_path, tg)
    s.tick(sleep=lambda x: None)
    (Path(tmp_path) / "bekci_state.json").write_text(json.dumps({"events": [{"kind": "ROLLED_BACK", "at_ms": NS.now_ms(),
                                                                              "reason": "sağlıksız", "tail": "x" * 50}]}))
    s.tick(sleep=lambda x: None)
    assert "GERİ ALDI" in tg.sent[-1] and "x" * 50 not in tg.sent[-1]
    from nmemobot.api.api import Api
    api = Api(tmp_path, {"cloud_backend": FakeBackend(), "telegram_transport": tg})
    code, v = api.handle("GET", "/api/notify", {}, None, True, False)
    assert code == 200 and v["token"]["stored"] and "A" * 20 not in json.dumps(v)
    assert api.handle("POST", "/api/notify/token", {}, {"token": TOKEN}, False, True)[0] == 403
    code, r = api.handle("POST", "/api/notify/chats", {}, {}, True, False)
    assert code == 200 and r["chats"][0]["chat_id"] == 42
    code, r = api.handle("POST", "/api/notify/test", {}, {}, True, False)
    assert code == 200 and r["sent"] and "test mesajı" in tg.sent[-1]
    assert api.handle("POST", "/api/notify/settings", {}, {"categories": {"nope": True}}, True, False)[0] == 400
    assert "A" * 20 not in (Path(tmp_path) / "ui" / "audit.jsonl").read_text()
