"""N-Memobot bekçisi (N0-06).  Yalnız Python standart kütüphanesi (bozuk bir bağımlılık güncellemesi bekçiyi durdurmasın).

Kaynak: wolcady/Memobot tools/supervisor.py + tools/bekci.py @ 4513deb (TAŞI).  N-Memobot uyarlaması:
  * Güncellemeyi bot istemez; bekçi takip ettiği dalı (çalışma kopyasının dalı; main) POLL_S'de bir yoklar.
    main yalnız kullanıcının "pushla" onayıyla değiştiği için yeniden başlatma kararı kullanıcıda kalır.
  * Temiz kapanış: data/control/durdur.flag (içerik = neden).  Bot 2 sn içinde görür, node.stop() yapar.
    60 sn'de kapanmazsa süreç sonlandırılır.  Açık pozisyon/Binance'teki stop emirleri kapatılmaz, iptal edilmez.
  * Sağlık: HTTP arayüzü henüz yok (UI-01) -> data/status/feed.json bot açıldıktan sonra yazıldıysa sağlıklı;
    hazır olduktan sonra HANG_S boyunca yazılmazsa (süreç açık ama asılı) öldürülüp yeniden başlatılır.
  * Yeni sürüm HEALTH_S içinde sağlıklı açılmazsa önceki commit'e döner, o commit 'kötü' işaretlenir.
  * Kilit dosyası değiştiyse pip (hash doğrulamalı).  Bekçinin kendi kodu değiştiyse 76 ile çıkar; bekci.py yeniden başlatır.

    python -m nmemobot.core.bekci            (scripts\\N_MEMOBOT_BEKCI.bat bunu çağırır)
"""
from __future__ import annotations

import json

from nmemobot.core.jsonio import coz_nesne
import os
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(ROOT, "data")
CONTROL = os.path.join(DATA, "control")
STOP_FLAG = os.path.join(CONTROL, "durdur.flag")
USER_RESTART = "YENIDEN"       # arayüzden yeniden başlatma: bot kapanır, bekçi açık kalır ve botu yeniden açar
STATE = os.path.join(DATA, "bekci_state.json")
LOG = os.path.join(DATA, "bekci.log")
FEED = os.path.join(DATA, "status", "feed.json")
LOCK = "requirements-win.lock" if sys.platform == "win32" else "requirements-linux.lock"

EXIT_RESTART_SUPERVISOR = 76
USER_STOP = "KULLANICI"
POLL_S = 180                 # güncelleme yoklama aralığı
# 28.12.2026: izin listesi açılınca strateji runner sayısı 33'ten 320'ye çıktı ve açılış bu eşiklere sığmadı; bot
# her turda öldürüldü (HUNG) ve her güncelleme sağlık kontrolünü geçemediği için geri alındı (iki ROLLED_BACK).
# Eşikler yüke göre cömertleştirildi: bot yükte çalışacak, bekçinin sabrı buna engel olmamalı. Asılı botu fark
# etmek yine de sınırlı kalır (açılış ayrı, hazır sonrası ayrı ölçülür).
HEALTH_S = 600               # yeni sürüm bu sürede sağlıklı açılmalı
HANG_S = 900                 # hazır olduktan sonra feed.json bu kadar yazılmazsa asılı say
STOP_WAIT_S = 60             # temiz kapanış beklemesi
BACKOFF = (5, 15, 30, 60, 120, 300, 600, 900)   # art arda açılamama: giderek seyrelt (istek yağmuru olmasın)
BAN_PAY_S = 30               # yasak bittikten sonra bu kadar bekle (saat kayması ve son isteklerin tahsili için)
# Binance IP yasağı 2 dakika ile 3 GÜN arasında ölçekleniyor, bu yüzden üst sınır 3 gün + pay. 29.12.2026:
# sınır 4 saatti ve gerçek bir 5 saatlik yasağa "güvenilmedi" denip bot boşuna başlatıldı. Sınır yalnız bozuk
# ya da çok eski kayda karşı; gerçek bir yasağı reddetmemeli.
BAN_AZAMI_S = 3 * 24 * 3600 + 3600
BAN_DILIM_S = 60             # yasak beklenirken uyku dilimi: her dilimde dosya yeniden okunur (elle silinebilir)
BACKUP_EVERY_S = 24 * 3600   # günlük yedeği (N0-07): açılışta ve günde bir
SELF_FILES = ("nmemobot/core/supervisor.py", "nmemobot/core/bekci.py")   # bu dosyalar değişirse bekçi kendini yeniler


def now_ms() -> int:
    return int(time.time() * 1000)


def log(msg: str) -> None:
    print("[bekçi] " + msg, flush=True)
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S") + "  " + msg + "\n")
    except OSError:
        pass


def load_state() -> dict:
    try:
        with open(STATE, encoding="utf-8") as fh:
            return coz_nesne(fh.read(), ad="bekci_state.json")
    except (OSError, ValueError):
        return {}


def save_state(st: dict) -> None:
    os.makedirs(DATA, exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def event(st: dict, kind: str, **kw) -> dict:
    e = {"kind": kind, "at_ms": now_ms(), **kw}
    st.setdefault("events", []).append(e)
    st["events"] = st["events"][-50:]
    st["last_event"] = e
    save_state(st)
    log(f"{kind}: {json.dumps(kw, ensure_ascii=False)[:400]}")
    return e


def git(*args, timeout=120) -> tuple[int, str]:
    try:
        p = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, f"{type(e).__name__}: {e}"


def read_flag() -> str | None:
    try:
        with open(STOP_FLAG, encoding="utf-8", errors="replace") as fh:
            return fh.read().strip() or USER_STOP
    except OSError:
        return None


def write_flag(reason: str) -> None:
    os.makedirs(CONTROL, exist_ok=True)
    with open(STOP_FLAG, "w", encoding="utf-8") as fh:
        fh.write(reason)


def clear_flag() -> None:
    try:
        os.remove(STOP_FLAG)
    except OSError:
        pass


def shard_count() -> int:
    """market_data.shards (her güncellemede yeniden okunur); okunamazsa 1."""
    try:
        from nmemobot.core.settings import load_settings
        return load_settings().market_data.shards
    except Exception:   # noqa: BLE001
        return 1


def feed_paths(k: int | None = None) -> list[str]:
    k = shard_count() if k is None else k
    if k <= 1:
        return [FEED]
    d = os.path.dirname(FEED)
    return [os.path.join(d, f"feed_s{i}.json") for i in range(k)]


def feed_mtime(k: int | None = None) -> float | None:
    """En eski parçanın sağlık dosyası zamanı (biri yoksa None): bir parça asılıysa bütün grup asılı sayılır."""
    ms = []
    for f in feed_paths(k):
        try:
            ms.append(os.path.getmtime(f))
        except OSError:
            return None
    return min(ms) if ms else None


# ------------------------------------------------------------------ güncelleme
def branch() -> str:
    rc, b = git("rev-parse", "--abbrev-ref", "HEAD")
    b = b.strip()
    return b if rc == 0 and b and b != "HEAD" else "main"


def remote_ahead(st: dict) -> str | None:
    """Uzak dalda ileri sarılabilir yeni commit varsa onun hash'i."""
    br = branch()
    rc, out = git("fetch", "--quiet", "origin", br)
    if rc:
        st["last_fetch_error"] = out[-300:]
        return None
    _, head = git("rev-parse", "HEAD")
    _, target = git("rev-parse", f"origin/{br}")
    if not target or target == head or target == st.get("bad_commit"):
        return None
    rc, _ = git("merge-base", "--is-ancestor", head, target)
    return target if rc == 0 else None


def ensure_requirements(py: str, force: bool = False) -> tuple[bool, str]:
    req, mark = os.path.join(ROOT, LOCK), os.path.join(DATA, ".kurulu_lock.txt")
    try:
        with open(req, "rb") as a:
            cur = a.read()
    except OSError as e:
        return False, f"{LOCK} okunamadı: {e}"
    if not force:
        try:
            with open(mark, "rb") as b:
                if b.read() == cur:
                    return True, "güncel"
        except OSError:
            pass
    log(f"bağımlılıklar kuruluyor ({LOCK}, hash doğrulamalı)")
    p = subprocess.run([py, "-m", "pip", "install", "--disable-pip-version-check", "-q", "--require-hashes",
                        "--no-deps", "-r", req], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    if p.returncode != 0:
        return False, (p.stdout + p.stderr)[-800:]
    os.makedirs(DATA, exist_ok=True)
    with open(mark, "wb") as fh:
        fh.write(cur)
    return True, "kuruldu"


def do_update(st: dict, py: str, target: str) -> bool:
    """Bot DURMUŞKEN çağrılır.  True: yeni sürüme geçildi (sağlık kontrolü bekliyor)."""
    rc, prev = git("rev-parse", "HEAD")
    if rc:
        event(st, "UPDATE_FAILED", reason=f"git rev-parse: {prev}")
        return False
    _, dirty = git("status", "--porcelain", "--untracked-files=no")
    if dirty:
        event(st, "UPDATE_BLOCKED", reason="yerelde değiştirilmiş izlenen dosya var", files=dirty.splitlines()[:10])
        return False
    rc, out = git("merge", "--ff-only", target)
    if rc:
        event(st, "UPDATE_FAILED", reason=f"ileri sarma yapılamadı: {out[-300:]}")
        return False
    ok, why = ensure_requirements(py)
    if not ok:
        git("reset", "--hard", prev)
        ensure_requirements(py, force=True)
        st["bad_commit"] = target
        event(st, "ROLLED_BACK", prev=prev, new=target, reason=f"pip başarısız: {why[-300:]}")
        return False
    _, subj = git("log", "-1", "--format=%s", target)
    st["pending_verify"] = {"prev": prev, "new": target, "subject": subj, "at_ms": now_ms()}
    _, changed = git("diff", "--name-only", prev, target, "--", *SELF_FILES)
    if changed.strip():
        st["restart_supervisor"] = True
    save_state(st)
    if (ui_err := restart_external_ui()):
        log(f"arayüz servisi yenilenemedi ({ui_err}); ekran eski sürümü gösteriyor olabilir")
    restart_side_processes()                  # haber/bildirim: yoksa eski kodla koşmaya devam ederler
    log(f"güncellendi {prev[:7]} -> {target[:7]} ({subj}); sağlık kontrolü bekleniyor")
    return True


def restart_external_ui() -> str | None:
    """Arayüz kendi systemd servisinde koşuyorsa güncellemeden sonra onu da yenile — yoksa kullanıcı eski ekranı
    görmeye devam eder. Servis yoksa ya da bu kurulumda systemd yoksa sessizce atlanır (bekçi arayüzü kendi açar)."""
    if sys.platform == "win32":
        return None
    try:                                      # try-restart: servis yoksa/pasifse hiçbir şey yapmaz
        r = subprocess.run(["systemctl", "--user", "try-restart", "nmemobot-ui.service"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        return f"{type(e).__name__}"
    if r.returncode == 0:
        log("arayüz servisi yenilendi (nmemobot-ui)")
        return None
    return (r.stderr or r.stdout or "").strip()[:200] or f"kod {r.returncode}"


def restart_side_processes() -> None:
    """Güncellemeden sonra yan süreçleri (haber, bildirim) yenile.

    28.12.2026 dersi: bot ve arayüz güncellemeden sonra yenileniyordu ama yan süreçler yenilenmiyordu; `_ensure_side`
    PID ayakta olduğu sürece hiçbir şey yapmaz. Bu yüzden User-Agent düzeltmesi yüklendiği halde haber süreci ESKİ
    kodla koşmaya devam etti ve her istek çökmeye devam etti. Süreci sonlandırmak yeterli: `_ensure_side` bir sonraki
    turda yeni kodla başlatır ve durum dosyadan geri yüklenir (kayıp yok).
    """
    for ad, pid_path in (("haber", NEWS_PID), ("bildirim", NOTIFY_PID)):
        try:
            with open(pid_path, encoding="utf-8") as fh:
                pid = int(fh.read().strip() or 0)
        except (OSError, ValueError):
            continue
        if not pid:
            continue
        try:
            import psutil
            pr = psutil.Process(pid)
            cl = " ".join(pr.cmdline())
            if "nmemobot" not in cl or ad not in cl:        # PID yeniden kullanılmış: dokunma
                continue
            pr.terminate()
            pr.wait(timeout=10)
            log(f"{ad} süreci yenilenmek üzere durduruldu (pid {pid}); yeni kodla açılacak")
        except Exception as e:                              # noqa: BLE001 - yoksa/erişilemiyorsa sorun değil
            log(f"{ad} süreci durdurulamadı (pid {pid}): {type(e).__name__}")
        try:
            os.remove(pid_path)
        except OSError:
            pass


def rollback(st: dict, py: str, reason: str, tail: str = "") -> None:
    pv = st.pop("pending_verify", None) or {}
    if pv.get("prev"):
        git("reset", "--hard", pv["prev"])
        ensure_requirements(py)
        st["bad_commit"] = pv.get("new")
    st.pop("restart_supervisor", None)
    event(st, "ROLLED_BACK", prev=pv.get("prev"), new=pv.get("new"), subject=pv.get("subject"), reason=reason,
          tail=tail[-1500:])


def maybe_backup(st: dict, py: str, clock=time.time) -> None:
    """Yedeği ayrı süreçte, düşük öncelikte başlatır; sonucu beklemez (canlı yol önce gelir)."""
    if clock() - st.get("last_backup_s", 0) < BACKUP_EVERY_S:
        return
    st["last_backup_s"] = clock()
    save_state(st)
    flags = 0x00004000 if sys.platform == "win32" else 0          # BELOW_NORMAL_PRIORITY_CLASS
    try:
        with open(LOG, "a", encoding="utf-8") as out:
            subprocess.Popen([py, "-m", "nmemobot", "yedekle"], cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                             creationflags=flags)
    except OSError as e:
        log(f"yedek başlatılamadı: {e}")


NOTIFY_PID = os.path.join(CONTROL, "bildirim.pid")
NEWS_PID = os.path.join(CONTROL, "haber.pid")


def _ensure_side(py: str, sub: str, pid_path: str) -> None:
    """Yan süreç (python -m nmemobot <sub>) ayakta mı; değilse düşük öncelikte başlat.  Bot kilitlense de çalışır."""
    try:
        with open(pid_path, encoding="utf-8") as fh:
            pid = int(fh.read().strip() or 0)
    except (OSError, ValueError):
        pid = 0
    if pid:
        try:
            import psutil
            cl = " ".join(psutil.Process(pid).cmdline())
            if "nmemobot" in cl and sub in cl:
                return
        except Exception:  # noqa: BLE001 - yok / erişilemiyor: yeniden başlat
            pass
    flags = 0x00004000 if sys.platform == "win32" else 0
    try:
        os.makedirs(CONTROL, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as out:
            p = subprocess.Popen([py, "-m", "nmemobot", sub], cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                                 creationflags=flags)
        with open(pid_path, "w", encoding="utf-8") as fh:
            fh.write(str(p.pid))
        log(f"{sub} süreci başlatıldı (pid {p.pid})")
    except OSError as e:
        log(f"{sub} süreci başlatılamadı: {e}")


def ensure_notifier(py: str) -> None:
    """N7-01/N7-04 + N7-02: bildirim + günlük rapor süreci.  Ayar kapalıyken de çalışır ama hiçbir şey göndermez."""
    _ensure_side(py, "bildirim", NOTIFY_PID)


def ensure_news(py: str) -> None:
    """NEWS: Haber Actor süreci.  Ayar kapalıyken (varsayılan) kaynak yoklamaz, yalnız durum yazar."""
    _ensure_side(py, "haber", NEWS_PID)


# ------------------------------------------------------------------ bot süreci
# Çökme teşhisinde işe yarayan satırların imzaları (nautilus INFO seli bunları gömüyordu).
HATA_IZI = ("Traceback", "Error", "Exception", "CRITICAL", "[ERR]", "raise ", "assert")


class Bot:
    def __init__(self, py: str, cmd=None):
        self.py = py
        self.cmd = cmd or [py, "-m", "nmemobot", "calistir"]
        self.p: subprocess.Popen | None = None
        self.tail: list[str] = []
        # Hata izi taşıyan satırlar AYRI tutulur: `tail` halka tamponu (son 80) ve Nautilus kapanırken her
        # bileşen için bir STOPPED/DISPOSED satırı basıyor -- 80'i rahatça aşıyor. 29/30.12.2026: bu yüzden
        # CRASHED olayına hep kapanış INFO'ları düşüyordu, asıl istisna tampondan çoktan silinmiş oluyordu.
        # Süzgeç dün eklendi ama ELENMİŞ veriyi süzüyordu: 18 çökmede sebep bir kez bile görülemedi.
        self.hata_izleri: list[str] = []
        self.started = 0.0

    def start(self) -> None:
        env = {**os.environ, "NMEMOBOT_SUPERVISED": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        self.tail, self.hata_izleri = [], []
        self.started = time.time()
        self.oldu_hazir = False        # bu ömürde hazır oldu mu (geri çekilme sayacı)
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0   # Ctrl+C yalnız bekçiye
        self.p = subprocess.Popen(self.cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=flags)
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        for line in self.p.stdout:
            print(line, end="", flush=True)
            self.tail.append(line)
            del self.tail[:-80]
            if any(iz in line for iz in HATA_IZI):
                self.hata_izleri.append(line)      # halka tamponundan BAĞIMSIZ: kapanış seli bunu silemez
                del self.hata_izleri[:-40]

    def poll(self):
        return self.p.poll() if self.p else 0

    def wait(self, timeout=None):
        try:
            return self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            return None

    def stop(self, reason: str) -> int | None:
        """Temiz kapanış (bayrak), olmazsa sonlandırma.  Çıkış kodunu döndürür."""
        if self.poll() is not None:
            return self.poll()
        write_flag(reason)
        rc = self.wait(STOP_WAIT_S)
        if rc is None:
            log(f"bot {STOP_WAIT_S} sn'de temiz kapanmadı; sonlandırılıyor")
            self.p.kill()
            rc = self.wait(20)
        return rc

    def ready(self) -> bool:
        m = feed_mtime()
        return m is not None and m >= self.started


class BotGroup:
    """Çok süreç (market_data.shards): her parça ayrı 'calistir --parca i' süreci, ayrı çekirdek.  Bekçi için tek bot
    gibi davranır: biri düşerse hepsi durdurulur ve birlikte yeniden başlatılır (parçalar birbirinden bağımsız ama
    kabul ve sağlık bütün evren için)."""

    def __init__(self, py: str, cmd=None, k: int | None = None):
        self.py = py
        self.k = shard_count() if k is None else k
        base = cmd or [py, "-m", "nmemobot", "calistir"]
        self.bots = [Bot(py, base + (["--parca", str(i)] if self.k > 1 else [])) for i in range(self.k)]
        self.started = 0.0

    HATA_IZI = HATA_IZI                      # geriye dönük: eskiden sınıf niteliğiydi

    @property
    def tail(self) -> list[str]:
        """Son satırlar + hata izi taşıyan satırlar.

        29.12.2026: CRASHED olayına yalnız son 80 satır yazılıyordu ve bunlar hep 'TradingNode: STOPPED' gibi
        kapanış INFO'larıydı — asıl istisna yukarıda kalıp görünmüyordu, çökme sebebi günlükten okunamıyordu.
        """
        hepsi = [ln for b in self.bots for ln in b.tail]
        # 30.12.2026: hatalar `hepsi`den SÜZÜLÜYORDU, ama `hepsi` zaten parça başına son 80 satıra kırpılmış
        # oluyor ve Nautilus'un kapanış seli o 80'i dolduruyordu -- yani süzgeç elenmiş veriyi süzüyordu.
        # Artık hata satırları yakalandıkları anda ayrı tamponda saklanıyor.
        hatalar = [ln for b in self.bots for ln in b.hata_izleri]
        if not hatalar:
            return hepsi[-80:]
        return (["--- hata izi ---"] + hatalar[-30:] + ["--- son satırlar ---"] + hepsi[-40:])

    def start(self) -> None:
        self.started = time.time()
        self.oldu_hazir = False        # bu ömürde hazır oldu mu (geri çekilme sayacı)
        for b in self.bots:
            b.start()

    def poll(self):
        for i, b in enumerate(self.bots):
            rc = b.poll()
            if rc is not None:
                self.dusen_parca = i          # 29.12.2026: hangi parçanın düştüğü loglanmıyordu
                return rc
        return None

    def wait(self, timeout=None):
        end = time.time() + (timeout or 0)
        while True:
            rc = self.poll()
            if rc is not None:
                if any(b.poll() is None for b in self.bots):        # bir parça düştü: diğerlerini de kapat
                    i = getattr(self, "dusen_parca", None)
                    log(f"parça {i if i is not None else '?'}/{self.k} kapandı (kod {rc}); "
                        f"diğer parçalar durduruluyor")
                    self._stop_rest("BEKCI:PARCA_DUSTU")
                return rc
            if timeout is not None and time.time() >= end:
                return None
            time.sleep(min(0.5, max(0.0, end - time.time())) if timeout is not None else 0.5)

    def _stop_rest(self, reason: str) -> None:
        write_flag(reason)
        for b in self.bots:
            if b.poll() is None:
                b.stop(reason)

    def stop(self, reason: str) -> int | None:
        rcs = []
        if any(b.poll() is None for b in self.bots):
            write_flag(reason)
        for b in self.bots:
            rcs.append(b.stop(reason))
        return next((r for r in rcs if r not in (0, None)), rcs[0] if rcs else None)

    def ready(self) -> bool:
        m = feed_mtime(self.k)
        return m is not None and m >= self.started


def ban_kalan_s(clock=time.time) -> float:
    """Binance IP yasağının bitişine kaç saniye kaldı (yoksa/bittiyse 0).

    28.12.2026: yasak sürerken bot hazır olamıyor (evren taranamıyor → veri havuzu boş), bekçi de bunu bilmediği
    için 5-900 sn'de bir yeniden başlatıyordu. Her deneme boşuna: istek zaten gönderilmiyor (binance_rest ban
    kontrolü), ama süreç açılıp kapanıyor, günlük şişiyor ve gerçek bir arıza bu gürültünün içinde kayboluyor.
    Bekçi artık yasağın bitişini bekler.
    """
    f = os.path.join(CONTROL, "binance_ban.json")
    try:
        with open(f, encoding="utf-8") as fh:
            d = coz_nesne(fh.read(), ad="bekci durumu")
        until_ms = d.get("until_ms")
        if not isinstance(until_ms, (int, float)):
            return 0.0
        kalan = until_ms / 1000.0 - clock()
    except (OSError, ValueError, AttributeError):
        return 0.0                                   # dosya yok/bozuk: yasak varsayma, normal akış sürsün
    if kalan <= 0:
        return 0.0
    if kalan > BAN_AZAMI_S:
        log(f"yasak dosyası {int(kalan)} sn bildiriyor ({BAN_AZAMI_S} sn üstü): güvenilmedi, normal akış")
        return 0.0
    return kalan + BAN_PAY_S


def binance_hazir(clock=time.time) -> tuple[bool, str]:
    """Bot başlatmadan önce Binance'e ulaşılabiliyor mu: TEK hafif istek (/fapi/v1/time, ağırlık 1).

    29.12.2026: shard 0 açılışta hesap durumunu çekmek zorunda (reconciliation, 10 sn gecikme + 30 sn timeout).
    Binance erişilemezse bu patlıyor ve nautilus TÜM süreci düşürüyor — 28-29 gecesi 15 çökme böyle oldu. Çökme
    döngüsünün maliyeti yalnız gürültü değil: her başlatma denemesi yeni bir istek demek ve IP yasağı sürerken
    her istek yasağı uzatıyor.

    Yasak dosyası doluysa BinanceRest isteği zaten göndermez (RestError) — yani bu yoklama yasağı uzatmaz.
    Dönüş: (hazır mı, sebep). Yoklamanın kendisi kurulamazsa HAZIR sayılır: bekçi, teşhis edemediği bir şey
    yüzünden botu başlatmayı reddetmemeli.
    """
    try:
        from nmemobot.core.settings import load_settings
        from nmemobot.data.binance_rest import BinanceRest, RestError
    except Exception as e:                                   # noqa: BLE001
        return True, f"yoklama kurulamadı ({type(e).__name__}): başlatmaya izin verildi"
    try:
        ortam = load_settings().binance.data_environment
    except Exception:                                        # noqa: BLE001
        ortam = "MAINNET"
    try:
        r = BinanceRest(ortam, data_dir=DATA)
        r.get("/fapi/v1/time")
        return True, "erişim var"
    except RestError as e:
        return False, str(e)[:200]
    except Exception as e:                                   # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"[:200]


def supervise_once(bot: Bot, st: dict, py: str, *, verifying: bool, poll_s=POLL_S, health_s=HEALTH_S,
                   hang_s=HANG_S, tick=5.0, clock=time.time, sleep=time.sleep,
                   kw_backup=None) -> tuple[str, int | None]:
    """Bir bot ömrünü izler.  Döner: (neden, çıkış kodu); neden ∈ EXITED / UPDATE / HUNG / UNHEALTHY."""
    started, ready_at, next_poll = clock(), None, clock() + poll_s
    while True:
        rc = bot.wait(tick)
        if rc is not None:
            return "EXITED", rc
        now = clock()
        if bot.ready():
            if ready_at is None:
                ready_at = now
                log(f"bot hazır: {int(now - started)} sn")
                bot.oldu_hazir = True                     # geri çekilme sayacı için: "çalıştı" ancak hazır olduysa
                if verifying:
                    return "VERIFIED", None
            m = feed_mtime()
            if m is not None and time.time() - m >= hang_s:
                return "HUNG", bot.stop("BEKCI:ASILI")
        elif verifying and now - started >= health_s:
            return "UNHEALTHY", bot.stop("BEKCI:SAGLIKSIZ")
        elif ready_at is None and not verifying and now - started >= hang_s:
            return "HUNG", bot.stop("BEKCI:ACILMADI")
        if now >= next_poll:
            next_poll = now + poll_s
            if kw_backup is not None:
                kw_backup()
            target = remote_ahead(st)
            if target:
                log(f"yeni commit {target[:7]}: bot temiz kapatılıp güncellenecek")
                st["update_target"] = target
                save_state(st)
                return "UPDATE", bot.stop("BEKCI:GUNCELLEME")


LOCKFILE_NAME = "bekci.pid"


def _pid_alive(pid: int) -> bool:
    """PID yaşıyor VE gerçekten bir N-Memobot bekçisi mi?  Windows PID'leri yeniden kullanır: eski kilit dosyasındaki
    numara artık başka bir programa ait olabilir (24.12.2026 hedef PC: yanlış 'zaten çalışıyor')."""
    try:
        import psutil  # venv'de var; yoksa temkinli davran (çalışıyor say)
    except ImportError:
        return True
    try:
        cmd = " ".join(psutil.Process(pid).cmdline())
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return False
    except psutil.AccessDenied:
        return True
    return "nmemobot.supervisor" in cmd or "nmemobot.core.supervisor" in cmd   # N9: eski yol (çalışan bekçi) + yeni yol


def acquire_lock() -> bool:
    """Aynı klasörde ikinci bekçi açılmasın (ikinci node aynı Demo hesabında çift emir riski demektir)."""
    path = os.path.join(CONTROL, LOCKFILE_NAME)
    os.makedirs(CONTROL, exist_ok=True)
    try:
        with open(path, encoding="utf-8") as fh:
            old = int(fh.read().strip() or 0)
        if old and old != os.getpid() and _pid_alive(old):
            return False
    except (OSError, ValueError):
        pass
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(str(os.getpid()))
    return True


def release_lock() -> None:
    try:
        os.remove(os.path.join(CONTROL, LOCKFILE_NAME))
    except OSError:
        pass


def run(py: str | None = None, cmd=None, sleep=time.sleep, max_cycles=None, bot_factory=None, **kw) -> int:
    py = py or sys.executable
    st = load_state()
    clear_flag()
    ok, why = ensure_requirements(py)
    if not ok:
        log(f"bağımlılıklar kurulamadı, mevcut kurulumla devam: {why[-300:]}")
    crashes, cycles = 0, 0
    while max_cycles is None or cycles < max_cycles:
        cycles += 1
        # Yasak sürerken bot BAŞLATILMAZ: hazır olamaz (evren taranamıyor) ve boşuna bir çökme turu yapar.
        # Döngüdeki erteleme (aşağıda) çökmeden sonra devreye giriyordu; burası ilk turu da kapsar, böylece
        # yasak bitmeden açılan bekçi sessizce bekler (29.12.2026: gece boyunca beklemesi gerekiyordu).
        ban_s = ban_kalan_s()
        if ban_s > 0:
            event(st, "BAN_BEKLEME", wait_s=int(ban_s),
                  reason="Binance IP yasağı sürüyor: bot başlatılmadı, yasağın bitişi bekleniyor")
            log(f"Binance IP yasağı: {int(ban_s // 60)} dk {int(ban_s % 60)} sn bekleniyor (bot başlatılmadı)")
            # Yan süreçler yasaktan BAĞIMSIZ çalışmalı: haber kaynakları Binance değil (13/14 kaynak yasakta da
            # yoklanıyor) ve kapı ON iken haber yoksa her giriş engellenir. 29.12.2026 07:56: bu `continue`
            # ensure_news/ensure_notifier satırının ÜSTÜNDEYDİ; yasak yazılır yazılmaz haber süreci başlatılmadı,
            # kapsam bayatladı ve 100 denetimin 98'i engellenecek duruma geldi — bot boşuna koştu.
            ensure_notifier(py)
            ensure_news(py)
            # Dilim dilim uyu: yasak dosyası elle silinebilir ya da süresi değişebilir, her dilimde yeniden okunur.
            # Her dilimde yan süreçler de yoklanır: yasak saatlerce sürebilir, haber o sürede ölü kalmamalı.
            kalan = ban_s
            while kalan > 0:
                sleep(min(BAN_DILIM_S, kalan))
                ensure_notifier(py)
                ensure_news(py)
                kalan = min(kalan - BAN_DILIM_S, ban_kalan_s())
            continue
        # Binance'e ulaşılamıyorsa botu başlatma: shard 0 reconciliation'da zaten düşecek (10+30 sn), bu da
        # yeni bir istek ve yasak sürerken her istek yasağı uzatıyor. Geri çekilerek bekle.
        hazir, neden = binance_hazir()
        if not hazir:
            bekle = BACKOFF[min(crashes, len(BACKOFF) - 1)]
            event(st, "BINANCE_ERISIM_YOK", wait_s=int(bekle), reason=neden)
            log(f"Binance'e erişilemiyor, bot başlatılmadı ({int(bekle)} sn sonra yeniden): {neden}")
            # Yan süreçler erişimden BAĞIMSIZ: haber kaynaklarının çoğu Binance değil.
            ensure_notifier(py)
            ensure_news(py)
            sleep(bekle)
            crashes += 1
            continue
        bot = (bot_factory or BotGroup)(py, cmd)
        verifying = bool(st.get("pending_verify"))
        log("bot başlatılıyor" + (" (yeni sürüm, sağlık kontrolü)" if verifying else ""))
        clear_flag()
        bot.start()
        backup = kw.pop("backup", lambda: (maybe_backup(st, py), ensure_notifier(py), ensure_news(py)))
        why, rc = supervise_once(bot, st, py, verifying=verifying, kw_backup=backup, **kw)
        if why == "VERIFIED":
            pv = st.pop("pending_verify")
            event(st, "UPDATED", prev=pv["prev"], new=pv["new"], subject=pv.get("subject"))
            if st.pop("restart_supervisor", False):
                save_state(st)
                bot.stop("BEKCI:KENDI_GUNCELLEMESI")
                log("bekçinin kendi kodu güncellendi: yeni koduyla yeniden başlatılıyor")
                return EXIT_RESTART_SUPERVISOR
            why, rc = supervise_once(bot, st, py, verifying=False, kw_backup=backup, **kw)
        flag = read_flag()
        up = time.time() - bot.started
        log(f"bot durdu: {why}, kod {rc} ({int(up)} sn)")
        if flag == USER_RESTART:
            clear_flag()                        # bayrak kalırsa bot açılır açılmaz yine kapanır
            log("kullanıcı yeniden başlatma istedi (arayüz); bot yeniden açılıyor, bekçi açık kalıyor")
            continue
        if flag == USER_STOP:
            clear_flag()
            log("kullanıcı durdurdu (N_MEMOBOT_DURDUR); bekçi kapanıyor")
            return 0
        if why == "UNHEALTHY" or (st.get("pending_verify") and why == "EXITED"):
            rollback(st, py, f"yeni sürüm sağlıklı açılmadı ({why}, kod {rc})", "".join(bot.tail))
            continue
        if why == "UPDATE":
            crashes = 0
            do_update(st, py, st.pop("update_target"))
            continue
        if why == "EXITED" and rc == 0 and flag is None:
            log("bot düzgün kapandı; bekçi kapanıyor")
            return 0
        # Sayaç YALNIZ bot hazır olup bir süre çalıştıysa sıfırlanır. Eskiden sadece `up < 600` bakılıyordu: HUNG
        # tam 605 sn'de oluştuğu için sayaç her turda sıfırlanıyor ve geri çekilme hiç devreye girmiyordu — bot
        # 5 saniyede bir yeniden denenip aynı istek yağmurunu tekrarlıyordu (28.12.2026, veri bağlantısı kurulamazken).
        calisti = getattr(bot, "oldu_hazir", False) and up >= 600
        crashes = 1 if calisti else crashes + 1
        wait_s = BACKOFF[min(crashes - 1, len(BACKOFF) - 1)]
        # IP yasağı sürüyorsa yeniden denemenin anlamı yok: bitişini bekle. Geri çekilme sayacı DOKUNULMAZ —
        # yasak bittikten sonra hâlâ açılamıyorsa seyreltme kaldığı yerden sürsün.
        ban_s = ban_kalan_s()
        if ban_s > wait_s:
            wait_s = ban_s
            event(st, "BAN_BEKLEME", wait_s=int(ban_s),
                  reason="Binance IP yasağı sürüyor: bot hazır olamaz (evren taranamıyor), yeniden başlatma ertelendi")
            log(f"Binance IP yasağı: {int(ban_s // 60)} dk {int(ban_s % 60)} sn bekleniyor "
                f"(yeniden başlatma ertelendi; istek zaten gönderilmiyor)")
        event(st, "CRASHED" if why == "EXITED" else why, code=rc, restart_in_s=wait_s, tail="".join(bot.tail)[-1500:])
        sleep(wait_s)
    return 0


def ui_listening(host: str, port: int, timeout: float = 0.5) -> bool:
    """Arayüz portunda dinleyen var mı (elle açılmış süreç varsa ikincisi başlatılmaz)."""
    import socket
    target = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    try:
        with socket.create_connection((target, port), timeout=timeout):
            return True
    except OSError:
        return False


def start_ui(every_s: float = 15.0) -> threading.Thread | None:
    """UI-01: arayüz ayrı süreçtir ve bekçi onu açmıyordu -> bot PC'si yeniden başlayınca arayüz kapalı kalıyordu.
    Artık bekçi açar ve düşerse yeniden başlatır.  Port doluysa (elle açılmış arayüz) yeni süreç başlatılmaz."""
    from nmemobot.core.settings import load_settings
    try:
        ui = load_settings().ui
    except Exception as e:  # noqa: BLE001
        log(f"arayüz ayarı okunamadı, arayüz açılmadı: {type(e).__name__}: {e}")
        return None
    if not ui.autostart:
        return None

    def run():
        said = False
        while True:
            if ui_listening(ui.host, ui.port):
                said = False
                time.sleep(every_s)
                continue
            p = subprocess.Popen([sys.executable, "-m", "nmemobot", "ui"], cwd=str(ROOT))
            log(f"arayüz başlatıldı: http://{ui.host}:{ui.port}/ (pid {p.pid})")
            rc = p.wait()
            if not said:
                log(f"arayüz süreci kapandı (çıkış {rc}); yeniden denenecek")
                said = True
            time.sleep(every_s)
    t = threading.Thread(target=run, daemon=True, name="nm-ui")
    t.start()
    return t


def start_mirror(every_s: float = 30.0) -> threading.Thread | None:
    """WSL2: NMEMOBOT_MIRROR_DIR ayarlıysa küçük durum dosyalarını Windows klasörüne aynalayan arka plan işi."""
    target = os.environ.get("NMEMOBOT_MIRROR_DIR")
    if not target:
        return None
    from nmemobot.core.mirror import mirror_once

    def run():
        last_err, seen = None, {}
        while True:
            try:
                st = mirror_once(DATA, target, seen)
                err = "; ".join(st["errors"][:3]) if st["errors"] else None
                if err and err != last_err:
                    log(f"ayna uyarısı: {err}")
                last_err = err
            except Exception as e:  # noqa: BLE001
                if str(e) != last_err:
                    log(f"ayna çalışmadı: {type(e).__name__}: {e}")
                    last_err = str(e)
            time.sleep(every_s)
    t = threading.Thread(target=run, daemon=True, name="nm-ayna")
    t.start()
    log(f"durum aynası açık: {target}")
    return t


def main() -> int:
    bot_holder = {}
    start_mirror()
    start_ui()
    if not acquire_lock():
        log("başka bir bekçi zaten çalışıyor (data/control/bekci.pid). Bu pencere kapanıyor.")
        return 2
    try:
        rc = run(bot_factory=lambda py, cmd: _track(bot_holder, BotGroup(py, cmd)))
        if rc != EXIT_RESTART_SUPERVISOR:
            release_lock()
        return rc
    except KeyboardInterrupt:
        b = bot_holder.get("b")
        if b is not None and b.poll() is None:
            log("Ctrl+C: bot temiz kapatılıyor (en fazla 60 sn)")
            write_flag(USER_STOP)
            b.stop(USER_STOP)
        clear_flag()
        release_lock()
        log("Ctrl+C: bekçi kapandı")
        return 0


def _track(holder: dict, bot: Bot) -> Bot:
    holder["b"] = bot
    return bot


if __name__ == "__main__":
    sys.exit(main())
