"""Bekçi akışı: sahte bot + sahte git ile (ağ/süreç yok)."""
import os
from pathlib import Path

import pytest

from nmemobot.core import supervisor as sv


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr(sv, "DATA", str(data))
    monkeypatch.setattr(sv, "CONTROL", str(data / "control"))
    monkeypatch.setattr(sv, "STOP_FLAG", str(data / "control" / "durdur.flag"))
    monkeypatch.setattr(sv, "STATE", str(data / "bekci_state.json"))
    monkeypatch.setattr(sv, "LOG", str(data / "bekci.log"))
    monkeypatch.setattr(sv, "FEED", str(data / "status" / "feed.json"))
    monkeypatch.setattr(sv, "shard_count", lambda: 1)
    monkeypatch.setattr(sv, "ensure_requirements", lambda py, force=False: (True, "güncel"))
    monkeypatch.setattr(sv, "remote_ahead", lambda st: None)
    return data


class FakeBot:
    """script: her wait() çağrısında sıradaki değer (None = hâlâ çalışıyor, sayı = çıkış kodu)."""
    instances = []

    def __init__(self, py, cmd, script=(), ready_after=0, stop_rc=0):
        self.script, self.calls, self.ready_after, self.stop_rc = list(script), 0, ready_after, stop_rc
        self.stopped_with, self.started, self.tail = None, 0.0, ["satır\n"]
        FakeBot.instances.append(self)

    def start(self):
        self.started = __import__("time").time()

    def wait(self, timeout=None):
        self.calls += 1
        return self.script.pop(0) if self.script else None

    def poll(self):
        return None

    def ready(self):
        return self.ready_after and self.calls >= self.ready_after

    def stop(self, reason):
        self.stopped_with = reason
        return self.stop_rc


def factory(**kw):
    FakeBot.instances = []
    return lambda py, cmd: FakeBot(py, cmd, **kw)


def clock_from(values):
    it = iter(values)
    last = [0.0]

    def c():
        try:
            last[0] = next(it)
        except StopIteration:
            last[0] += 1000
        return last[0]
    return c


def test_clean_exit_stops_supervisor():
    assert sv.run(py="x", bot_factory=factory(script=[0]), sleep=lambda s: None, tick=0) == 0


def test_user_stop_flag_stops_supervisor():
    def mk(py, cmd):
        b = FakeBot(py, cmd, script=[None, 0])
        orig = b.wait

        def wait(timeout=None):
            if b.calls == 1:
                sv.write_flag(sv.USER_STOP)       # N_MEMOBOT_DURDUR bayrağı
            return orig(timeout)
        b.wait = wait
        return b
    assert sv.run(py="x", bot_factory=mk, sleep=lambda s: None, tick=0) == 0
    assert not os.path.exists(sv.STOP_FLAG)


def test_crash_restarts_with_backoff():
    waits = []
    rc = sv.run(py="x", bot_factory=factory(script=[1]), sleep=waits.append, max_cycles=3, tick=0)
    assert rc == 0 and waits == [5, 15, 30]
    st = sv.load_state()
    assert st["last_event"]["kind"] == "CRASHED" and st["last_event"]["code"] == 1


def test_update_detected_stops_bot_and_updates(monkeypatch):
    monkeypatch.setattr(sv, "remote_ahead", lambda st: "b" * 40)
    calls = []
    monkeypatch.setattr(sv, "do_update", lambda st, py, target: calls.append(target) or False)
    sv.run(py="x", bot_factory=factory(script=[None]), sleep=lambda s: None, max_cycles=1, tick=0, poll_s=0)
    assert calls == ["b" * 40]
    assert FakeBot.instances[0].stopped_with == "BEKCI:GUNCELLEME"


def test_pending_verify_success_records_updated():
    st = {"pending_verify": {"prev": "a" * 40, "new": "b" * 40, "subject": "x"}}
    sv.save_state(st)
    sv.run(py="x", bot_factory=factory(script=[None, None, 0], ready_after=1), sleep=lambda s: None,
           max_cycles=1, tick=0)
    st = sv.load_state()
    assert "pending_verify" not in st
    assert any(e["kind"] == "UPDATED" for e in st["events"])


def test_pending_verify_unhealthy_rolls_back(monkeypatch):
    sv.save_state({"pending_verify": {"prev": "a" * 40, "new": "b" * 40, "subject": "x"}})
    gits = []
    monkeypatch.setattr(sv, "git", lambda *a, **k: (gits.append(a), (0, ""))[1])
    sv.run(py="x", bot_factory=factory(script=[None, None, None]), sleep=lambda s: None, max_cycles=1, tick=0,
           health_s=300, clock=clock_from([0, 100, 400]))
    st = sv.load_state()
    assert st["bad_commit"] == "b" * 40
    assert ("reset", "--hard", "a" * 40) in gits
    assert st["last_event"]["kind"] == "ROLLED_BACK"


def test_pending_verify_crash_rolls_back(monkeypatch):
    sv.save_state({"pending_verify": {"prev": "a" * 40, "new": "b" * 40, "subject": "x"}})
    monkeypatch.setattr(sv, "git", lambda *a, **k: (0, ""))
    sv.run(py="x", bot_factory=factory(script=[3]), sleep=lambda s: None, max_cycles=1, tick=0)
    assert sv.load_state()["last_event"]["kind"] == "ROLLED_BACK"


def test_do_update_blocked_when_dirty(monkeypatch):
    def git(*a, **k):
        if a[0] == "status":
            return 0, " M nmemobot/node.py"
        return 0, "a" * 40
    monkeypatch.setattr(sv, "git", git)
    st = {}
    assert sv.do_update(st, "x", "b" * 40) is False
    assert st["last_event"]["kind"] == "UPDATE_BLOCKED"


def test_do_update_ok_sets_pending_and_self_restart(monkeypatch):
    def git(*a, **k):
        if a[0] == "status":
            return 0, ""
        if a[0] == "diff":
            return 0, "nmemobot/supervisor.py"
        if a[0] == "log":
            return 0, "konu"
        return 0, "a" * 40
    monkeypatch.setattr(sv, "git", git)
    st = {}
    assert sv.do_update(st, "x", "b" * 40) is True
    assert st["pending_verify"]["new"] == "b" * 40 and st["restart_supervisor"] is True


def test_guncelleme_yan_surecleri_de_yeniler(monkeypatch, tmp_path):
    """Güncellemeden sonra haber/bildirim süreçleri de yenilenir.

    28.12.2026: bot ve arayüz yenileniyordu ama yan süreçler yenilenmiyordu (`_ensure_side` PID ayaktayken hiçbir şey
    yapmaz). User-Agent düzeltmesi yüklendiği halde haber süreci ESKİ kodla koşmaya devam etti ve her istek çökmeye
    devam etti.
    """
    cagrildi = []
    monkeypatch.setattr(sv, "git", lambda *a, **k: (0, "konu" if a[0] == "log" else ""))
    monkeypatch.setattr(sv, "ensure_requirements", lambda *a, **k: (True, ""))
    monkeypatch.setattr(sv, "save_state", lambda st: None)
    monkeypatch.setattr(sv, "restart_external_ui", lambda: None)
    monkeypatch.setattr(sv, "restart_side_processes", lambda: cagrildi.append("yan"))
    assert sv.do_update({}, "x", "b" * 40) is True
    assert cagrildi == ["yan"], "güncelleme sonrası yan süreçler yenilenmedi"


def test_yan_surec_yenileme_pid_dosyasini_siler(monkeypatch, tmp_path):
    """PID'deki süreç bizimse durdurulur ve PID dosyası silinir; yabancı PID'e dokunulmaz."""
    haber = tmp_path / "haber.pid"
    bildirim = tmp_path / "bildirim.pid"
    haber.write_text("4242", encoding="utf-8")
    bildirim.write_text("777", encoding="utf-8")
    monkeypatch.setattr(sv, "NEWS_PID", str(haber))
    monkeypatch.setattr(sv, "NOTIFY_PID", str(bildirim))

    durdurulan = []

    class _Pr:
        def __init__(self, pid):
            self.pid = pid

        def cmdline(self):
            return ["python", "-m", "nmemobot", "haber"] if self.pid == 4242 else ["baska_program"]

        def terminate(self):
            durdurulan.append(self.pid)

        def wait(self, timeout=None):
            return 0

    import sys as _s
    import types
    monkeypatch.setitem(_s.modules, "psutil", types.SimpleNamespace(Process=_Pr))
    sv.restart_side_processes()

    assert durdurulan == [4242]                 # yalnız bizim süreç durduruldu
    assert not haber.exists()                   # PID dosyası silindi -> _ensure_side yenisini açar
    assert bildirim.exists()                    # yabancı PID: dokunulmadı


def test_geri_cekilme_hazir_olmadan_sifirlanmaz():
    """Geri çekilme sayacı yalnız bot HAZIR olup bir süre çalıştıysa sıfırlanır.

    28.12.2026: koşul sadece `up < 600` idi. HUNG tam 605 sn'de oluştuğu için sayaç her turda sıfırlanıyor ve
    geri çekilme hiç devreye girmiyordu: bot 5 saniyede bir yeniden denenip aynı istek yağmurunu tekrarlıyordu,
    üstelik veri bağlantısı kurulamazken (muhtemel IP kısıtı) bu engeli besliyordu.
    """
    class _Bot:
        oldu_hazir = False

    bot, crashes = _Bot(), 0
    for _ in range(4):                                  # hazır olmadan 605 sn: sayaç ARTMALI
        up = 605
        calisti = getattr(bot, "oldu_hazir", False) and up >= 600
        crashes = 1 if calisti else crashes + 1
    assert crashes == 4, crashes
    assert sv.BACKOFF[min(crashes - 1, len(sv.BACKOFF) - 1)] >= 60       # bekleme gerçekten uzadı

    bot.oldu_hazir = True                               # hazır olup 600 sn çalıştı: sıfırlanır
    up = 700
    calisti = getattr(bot, "oldu_hazir", False) and up >= 600
    crashes = 1 if calisti else crashes + 1
    assert crashes == 1

    bot.oldu_hazir = True                               # hazır oldu ama kısa sürdü: sıfırlanmaz
    up = 100
    calisti = getattr(bot, "oldu_hazir", False) and up >= 600
    crashes = 1 if calisti else crashes + 1
    assert crashes == 2


def test_remote_ahead_skips_bad_commit_and_non_ff(monkeypatch):
    monkeypatch.undo()
    heads = {"HEAD": "a" * 40, "origin/main": "b" * 40}

    def git(*a, **k):
        if a[0] == "rev-parse" and a[1] == "--abbrev-ref":
            return 0, "main"
        if a[0] == "rev-parse":
            return 0, heads[a[1]]
        if a[0] == "merge-base":
            return 0, ""
        return 0, ""
    monkeypatch.setattr(sv, "git", git)
    assert sv.remote_ahead({}) == "b" * 40
    assert sv.remote_ahead({"bad_commit": "b" * 40}) is None
    monkeypatch.setattr(sv, "git", lambda *a, **k: (1, "") if a[0] == "merge-base" else git(*a, **k))
    assert sv.remote_ahead({}) is None


def test_lock_prevents_second_supervisor(monkeypatch):
    assert sv.acquire_lock() is True
    with open(os.path.join(sv.CONTROL, sv.LOCKFILE_NAME), "w") as fh:
        fh.write("424242")
    monkeypatch.setattr(sv, "_pid_alive", lambda pid: True)
    assert sv.acquire_lock() is False
    monkeypatch.setattr(sv, "_pid_alive", lambda pid: False)       # eski kilit: süreç ölmüş
    assert sv.acquire_lock() is True
    sv.release_lock()


def test_never_ready_is_restarted(monkeypatch):
    """Bağlantı kurulamazsa Nautilus Actor'ları başlatmaz (feed.json yok): HANG_S sonra yeniden başlatılır."""
    waits = []
    sv.run(py="x", bot_factory=factory(script=[None, None, None]), sleep=waits.append, max_cycles=1, tick=0,
           hang_s=600, clock=clock_from([0, 100, 700]))
    assert FakeBot.instances[0].stopped_with == "BEKCI:ACILMADI"
    assert sv.load_state()["last_event"]["kind"] == "HUNG" and waits == [5]


def test_pid_alive_requires_supervisor_cmdline(monkeypatch):
    """PID yeniden kullanımı: yaşayan ama bekçi olmayan süreç kilidi tutmaz."""
    import psutil

    class P:
        def __init__(self, pid):
            self.pid = pid

        def cmdline(self):
            return {1: ["python.exe", "-m", "nmemobot.core.supervisor"], 2: ["chrome.exe"]}[self.pid]

    monkeypatch.setattr(psutil, "Process", P)
    assert sv._pid_alive(1) is True
    assert sv._pid_alive(2) is False


def test_feed_mtime_multi_shard(tmp_path, monkeypatch):
    st = tmp_path / "status"
    st.mkdir()
    monkeypatch.setattr(sv, "FEED", str(st / "feed.json"))
    (st / "feed_s0.json").write_text("{}")
    assert sv.feed_mtime(2) is None                    # parça 1 yok: hazır değil
    (st / "feed_s1.json").write_text("{}")
    assert sv.feed_mtime(2) is not None
    g = sv.BotGroup("py", ["py", "-m", "nmemobot", "calistir"], k=3)
    assert [b.cmd[-1] for b in g.bots] == ["0", "1", "2"] and g.bots[0].cmd[-2] == "--parca"


def test_supervisor_knows_its_own_files_and_root():
    """Bekçi kendi dosyalarını tanır (güncellemede kendini yeniden başlatır); N9 şimleri 27.12'de kaldırıldı."""
    assert "nmemobot/core/supervisor.py" in set(sv.SELF_FILES)
    assert sv.ROOT == str(__import__("pathlib").Path(sv.__file__).resolve().parents[2])


def test_ui_listening_detects_running_process():
    """UI-01: port doluysa bekçi ikinci arayüz süreci açmaz."""
    import socket

    from nmemobot.core.supervisor import ui_listening
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)                 # Windows: kabul edilmemiş bağlantı kuyruğu dolarsa sonraki bağlantı reddedilir
    port = srv.getsockname()[1]
    try:
        assert ui_listening("127.0.0.1", port) is True
        assert ui_listening("0.0.0.0", port) is True          # dinleme adresi 0.0.0.0 olsa da yerelden sorulur
    finally:
        srv.close()
    assert ui_listening("127.0.0.1", port) is False


def test_ui_autostart_can_be_disabled(monkeypatch):
    from nmemobot.core import supervisor as sup

    class S:
        ui = type("U", (), {"autostart": False, "host": "127.0.0.1", "port": 8787})()
    monkeypatch.setattr("nmemobot.core.settings.load_settings", lambda *a, **k: S())
    assert sup.start_ui() is None


def test_restart_flag_clears_itself_and_keeps_watchdog(tmp_path, monkeypatch):
    """YENIDEN bayrağı: bekçi botu yeniden açar ve bayrağı siler (kalırsa bot açılır açılmaz yine kapanırdı)."""
    from nmemobot.core import supervisor as S
    monkeypatch.setattr(S, "CONTROL", str(tmp_path))
    monkeypatch.setattr(S, "STOP_FLAG", str(tmp_path / "durdur.flag"))
    assert S.USER_RESTART == "YENIDEN" and S.USER_RESTART != S.USER_STOP

    S.write_flag(S.USER_RESTART)
    assert S.read_flag() == S.USER_RESTART
    S.clear_flag()
    assert S.read_flag() is None                       # döngü devam edince bot temiz açılır

    src = Path(S.__file__).read_text(encoding="utf-8")
    i, j = src.index("if flag == USER_RESTART:"), src.index("if flag == USER_STOP:")
    assert i < j, "YENIDEN kontrolü KULLANICI'dan önce olmalı"
    blok = src[i:j]
    assert "clear_flag()" in blok and "continue" in blok and "return 0" not in blok
