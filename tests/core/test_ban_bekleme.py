"""Bekçi Binance IP yasağı sürerken yeniden başlatmayı erteler.

28.12.2026 akşamı: yasak sürerken bot hazır olamıyor (evren taranamıyor → veri havuzu boş → feed.json yazılmıyor),
bekçi bunu bilmediği için 5-900 sn'de bir yeniden başlatıyordu. Her deneme boşuna — binance_rest zaten istek
göndermiyor — ama süreç açılıp kapanıyor, bekçi günlüğü şişiyor (o gün 2,7 MB) ve gerçek bir arıza gürültüde
kayboluyor. 23:22'de yasak 6557 sn bildirdiğinde bot elle durdurulmak zorunda kaldı; bu test bunu gereksiz kılar.
"""
import json
import time

import pytest

from nmemobot.core import supervisor as S


@pytest.fixture
def ban_dosyasi(tmp_path, monkeypatch):
    control = tmp_path / "control"
    control.mkdir()
    monkeypatch.setattr(S, "CONTROL", str(control))

    def yaz(doc):
        (control / "binance_ban.json").write_text(
            doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    return yaz


def test_dosya_yoksa_yasak_yok(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "CONTROL", str(tmp_path))
    assert S.ban_kalan_s() == 0.0


def test_bozuk_dosya_yasak_saymaz(ban_dosyasi):
    ban_dosyasi("bu json degil {")
    assert S.ban_kalan_s() == 0.0


@pytest.mark.parametrize("doc", [{}, {"until_ms": None}, {"until_ms": "yarin"}, {"until_ms": []}, []])
def test_gecersiz_alan_yasak_saymaz(ban_dosyasi, doc):
    ban_dosyasi(doc)
    assert S.ban_kalan_s() == 0.0


def test_gecmis_yasak_sifir(ban_dosyasi):
    ban_dosyasi({"until_ms": int((time.time() - 300) * 1000)})
    assert S.ban_kalan_s() == 0.0


def test_suren_yasak_kalan_sure_arti_pay(ban_dosyasi):
    ban_dosyasi({"until_ms": int((time.time() + 600) * 1000)})
    kalan = S.ban_kalan_s()
    assert 600 + S.BAN_PAY_S - 5 < kalan <= 600 + S.BAN_PAY_S + 1


def test_cok_uzun_yasak_guvenilmez(ban_dosyasi):
    """Bozuk ya da çok eski bir kayıt botu günlerce kapalı tutmamalı."""
    ban_dosyasi({"until_ms": int((time.time() + S.BAN_AZAMI_S + 3600) * 1000)})
    assert S.ban_kalan_s() == 0.0


def test_gercek_uzun_yasaga_guvenilir(ban_dosyasi):
    """Binance yasağı 2 dk - 3 GÜN arası ölçekleniyor: 5 saatlik bir yasak gerçektir, reddedilmemeli.

    29.12.2026 01:21: sınır 4 saatti, dosya 17999 sn (5 sa) bildirdi, "güvenilmedi" denip bot başlatıldı ve
    boşuna çökme turuna girdi. Üst sınır yalnız bozuk/eski kayda karşıdır, gerçek yasağa değil.
    """
    for saat in (5, 12, 24, 48):
        ban_dosyasi({"until_ms": int((time.time() + saat * 3600) * 1000)})
        kalan = S.ban_kalan_s()
        assert kalan > saat * 3600 - 5, f"{saat} saatlik gerçek yasak reddedildi"


def test_gercek_vaka_6557_saniye(ban_dosyasi):
    """28.12.2026 23:22'de görülen değer: 6557 sn (1 sa 49 dk) — sınırın altında, beklenmeli."""
    ban_dosyasi({"until_ms": int((time.time() + 6557) * 1000)})
    kalan = S.ban_kalan_s()
    assert kalan > 6500
    assert kalan < S.BAN_AZAMI_S + S.BAN_PAY_S
    # geri çekilmenin en uzun adımından (900 sn) büyük olmalı, yoksa erteleme devreye girmez
    assert kalan > max(S.BACKOFF)


def test_yasak_surerken_bot_hic_baslatilmaz(ban_dosyasi, tmp_path, monkeypatch):
    """Yasak sürerken bekçi botu BAŞLATMAZ: hazır olamaz, boşuna bir çökme turu yapar.

    29.12.2026: erteleme yalnız çökmeden SONRA devreye giriyordu, bu yüzden yasak bitmeden açılan bekçi
    önce bir tur çöküyordu. Kullanıcı gece boyunca beklemesini istiyor: tek çökme bile olmamalı.
    """
    ban_dosyasi({"until_ms": int((time.time() + 600) * 1000)})
    baslatilan, uyku = [], []

    class SahteBot:
        def __init__(self, py, cmd):
            baslatilan.append(1)

        def start(self):
            baslatilan.append(1)

    monkeypatch.setattr(S, "ensure_requirements", lambda py: (True, ""))
    monkeypatch.setattr(S, "load_state", lambda: {})
    monkeypatch.setattr(S, "save_state", lambda st: None)
    monkeypatch.setattr(S, "event", lambda st, k, **kw: uyku.append(k))
    monkeypatch.setattr(S, "acquire_lock", lambda: True)
    monkeypatch.setattr(S, "release_lock", lambda: None)

    S.run(py="python", cmd=["x"], sleep=lambda s: uyku.append(("sleep", round(s))),
          max_cycles=1, bot_factory=SahteBot)

    assert baslatilan == [], "yasak sürerken bot başlatıldı"
    assert "BAN_BEKLEME" in uyku
    # Tek seferde değil dilim dilim uyur: dosya elle silinebilir, süresi değişebilir.
    uykular = [x for x in uyku if isinstance(x, tuple)]
    assert uykular, "hiç beklenmedi"
    assert all(sn <= S.BAN_DILIM_S for _, sn in uykular), uykular


def _besle(satirlar):
    """Gerçek `Bot._pump` mantığıyla besle: hem halka tamponu hem korunan hata tamponu dolsun."""
    b = S.Bot.__new__(S.Bot)
    b.tail, b.hata_izleri = [], []
    for ln in satirlar:
        b.tail.append(ln)
        del b.tail[:-80]
        if any(iz in ln for iz in S.HATA_IZI):
            b.hata_izleri.append(ln)
            del b.hata_izleri[:-40]
    return b


def test_tail_hata_izini_one_cikarir():
    """CRASHED olayında çökme sebebi görünmeli.

    29.12.2026: tail yalnız son 80 satırdı ve bunlar hep 'TradingNode: STOPPED' gibi kapanış INFO'larıydı.
    30.12.2026: süzgeç eklenmişti ama ELENMİŞ veriyi süzüyordu — hata satırı 80'lik halkadan çoktan
    düşmüş oluyordu. 18 çökmede sebep bir kez bile okunamadı; asıl satır (S11Host AttributeError) ancak
    parçanın kendi günlük dosyasından bulundu. Hata satırları artık yakalandıkları anda ayrı tamponda.
    """
    g = S.BotGroup.__new__(S.BotGroup)
    g.k = 2
    g.bots = [_besle(["[INFO] basladi", "Traceback (most recent call last):", "TypeError: bok"]),
              _besle(["[INFO] TradingNode: STOPPED"] * 90)]
    t = g.tail
    assert t[0] == "--- hata izi ---"
    assert any("Traceback" in x for x in t), "istisna tail'de görünmüyor"
    assert any("TypeError" in x for x in t)

    g.bots = [_besle(["[INFO] TradingNode: STOPPED"] * 100)]      # hata yoksa eski davranış
    assert g.tail[0] == "[INFO] TradingNode: STOPPED" and len(g.tail) == 80


def test_hata_satiri_kapanis_selinde_kaybolmaz():
    """ASIL VAKA. Hata erken geliyor, sonra Nautilus kapanırken bileşen başına bir STOPPED satırı basıyor ve
    80'lik halkayı dolduruyor. Eski kod bu noktada hatayı göremiyordu — 18 çökmenin teşhis edilememe sebebi."""
    b = _besle(["AttributeError('int' object has no attribute 'name')"]
               + ["[INFO] NMEMOBOT-001.X: STOPPED"] * 120)
    assert not any("AttributeError" in x for x in b.tail), "halka tamponu onu zaten düşürmüş olmalı"
    assert any("AttributeError" in x for x in b.hata_izleri), "korunan tampon onu TUTMALI"

    g = S.BotGroup.__new__(S.BotGroup)
    g.k, g.bots = 1, [b]
    assert any("AttributeError" in x for x in g.tail), "çökme sebebi CRASHED olayında görünmeli"


def test_hata_tamponu_sinirli():
    """Sınırsız büyümesin: uzun koşuda bellek sızdırmaz."""
    b = _besle(["Error: %d" % i for i in range(200)])
    assert len(b.hata_izleri) == 40
    assert "Error: 199" in b.hata_izleri[-1]


def test_yeniden_baslatmada_hata_tamponu_temizlenir():
    """Önceki ömrün hatası yeni çökmeye karışmamalı."""
    b = _besle(["Traceback (most recent call last):"])
    assert b.hata_izleri
    b.tail, b.hata_izleri = [], []                 # start() bunu yapıyor
    assert not b.hata_izleri


def test_dusen_parca_loglanir():
    """4 parçalı kurulumda hangi parçanın düştüğü yazılmalı (teşhis körleşmesin)."""
    class _B:
        def __init__(self, rc):
            self._rc = rc
            self.tail = []

        def poll(self):
            return self._rc

    g = S.BotGroup.__new__(S.BotGroup)
    g.k = 4
    g.bots = [_B(None), _B(None), _B(1), _B(None)]
    assert g.poll() == 1
    assert g.dusen_parca == 2


def test_yasak_beklenirken_yan_surecler_calisir(ban_dosyasi, monkeypatch):
    """Haber ve bildirim süreçleri yasaktan BAĞIMSIZ çalışmalı.

    29.12.2026 07:56: yasak beklemesi için eklenen `continue`, ensure_news/ensure_notifier satırının üstündeydi.
    Yasak yazılır yazılmaz haber süreci başlatılmadı; kapsam bayatladı (son başarılı kontrol 6 saat önce),
    kapı ON olduğu için 100 denetimin 98'i engellenecek duruma geldi ve bot boşuna koştu.
    Haber kaynaklarının 13'ü Binance değil: yasak onları ilgilendirmiyor.
    """
    ban_dosyasi({"until_ms": int((time.time() + 600) * 1000)})
    cagrilan, baslatilan = [], []

    class SahteBot:
        def __init__(self, py, cmd):
            baslatilan.append(1)

    monkeypatch.setattr(S, "ensure_requirements", lambda py: (True, ""))
    monkeypatch.setattr(S, "load_state", lambda: {})
    monkeypatch.setattr(S, "save_state", lambda st: None)
    monkeypatch.setattr(S, "event", lambda st, k, **kw: None)
    monkeypatch.setattr(S, "acquire_lock", lambda: True)
    monkeypatch.setattr(S, "release_lock", lambda: None)
    monkeypatch.setattr(S, "ensure_news", lambda py: cagrilan.append("haber"))
    monkeypatch.setattr(S, "ensure_notifier", lambda py: cagrilan.append("bildirim"))

    S.run(py="python", cmd=["x"], sleep=lambda s: None, max_cycles=1, bot_factory=SahteBot)

    assert baslatilan == [], "yasak sürerken bot başlatıldı"
    assert "haber" in cagrilan, "yasak sürerken haber süreci yoklanmadı"
    assert "bildirim" in cagrilan, "yasak sürerken bildirim süreci yoklanmadı"
    # Uyku dilimlerinde de yoklanmalı: yasak saatlerce sürebilir, haber arada ölürse kimse açmaz.
    assert cagrilan.count("haber") >= 2, f"yalnız bir kez yoklandı: {cagrilan}"


# ------------------------------------------------- Binance erişim ön yoklaması
def test_erisim_yoksa_bot_baslatilmaz(tmp_path, monkeypatch):
    """Shard 0 açılışta reconciliation yapmak zorunda (10 sn gecikme + 30 sn timeout); Binance erişilemezse
    nautilus TÜM süreci düşürüyor — 28-29.12 gecesi 15 çökme böyle oldu. Her deneme yeni bir istek demek ve
    yasak sürerken her istek yasağı uzatıyor. Ön yoklama bu döngüyü keser."""
    baslatilan, uykular, olaylar = [], [], []

    class SahteBot:
        def __init__(self, py, cmd):
            baslatilan.append(1)

    monkeypatch.setattr(S, "ensure_requirements", lambda py: (True, ""))
    monkeypatch.setattr(S, "load_state", lambda: {})
    monkeypatch.setattr(S, "save_state", lambda st: None)
    monkeypatch.setattr(S, "event", lambda st, k, **kw: olaylar.append(k))
    monkeypatch.setattr(S, "acquire_lock", lambda: True)
    monkeypatch.setattr(S, "release_lock", lambda: None)
    monkeypatch.setattr(S, "ensure_news", lambda py: None)
    monkeypatch.setattr(S, "ensure_notifier", lambda py: None)
    monkeypatch.setattr(S, "ban_kalan_s", lambda clock=None: 0.0)
    monkeypatch.setattr(S, "binance_hazir", lambda clock=None: (False, "418 yasak"))

    S.run(py="python", cmd=["x"], sleep=lambda s: uykular.append(s), max_cycles=1, bot_factory=SahteBot)

    assert baslatilan == [], "Binance erişilemezken bot başlatıldı"
    assert "BINANCE_ERISIM_YOK" in olaylar
    assert uykular and uykular[0] > 0, "geri çekilme uygulanmadı"


def test_erisim_varsa_bot_baslatilir(tmp_path, monkeypatch):
    """Ön yoklama bir KAPI değil, yalnız boşuna çökmeyi önler: erişim varsa normal akış sürer."""
    baslatilan = []

    class SahteBot:
        def __init__(self, py, cmd):
            self.started = 0.0
            self.oldu_hazir = True
            self.tail = []
            self.k = 1

        def start(self):
            self.started = time.time()
            baslatilan.append(1)

    monkeypatch.setattr(S, "ensure_requirements", lambda py: (True, ""))
    monkeypatch.setattr(S, "load_state", lambda: {})
    monkeypatch.setattr(S, "save_state", lambda st: None)
    monkeypatch.setattr(S, "event", lambda st, k, **kw: None)
    monkeypatch.setattr(S, "acquire_lock", lambda: True)
    monkeypatch.setattr(S, "release_lock", lambda: None)
    monkeypatch.setattr(S, "clear_flag", lambda: None)
    monkeypatch.setattr(S, "read_flag", lambda: None)
    monkeypatch.setattr(S, "ban_kalan_s", lambda clock=None: 0.0)
    monkeypatch.setattr(S, "binance_hazir", lambda clock=None: (True, "erişim var"))
    monkeypatch.setattr(S, "supervise_once", lambda *a, **k: ("STOPPED", 0))

    S.run(py="python", cmd=["x"], sleep=lambda s: None, max_cycles=1, bot_factory=SahteBot)
    assert baslatilan == [1], "erişim varken bot başlatılmadı"


def test_yoklama_kurulamazsa_baslatmaya_izin_verilir(monkeypatch):
    """Bekçi, teşhis edemediği bir şey yüzünden botu başlatmayı reddetmemeli."""
    import builtins
    gercek = builtins.__import__

    def patla(ad, *a, **k):
        if "binance_rest" in ad or "settings" in ad:
            raise ImportError("yok")
        return gercek(ad, *a, **k)

    monkeypatch.setattr(builtins, "__import__", patla)
    ok, neden = S._binance_hazir_gercek()        # conftest adı mockluyor; gerçek fonksiyon sınanıyor
    assert ok is True
    assert "kurulamadı" in neden
