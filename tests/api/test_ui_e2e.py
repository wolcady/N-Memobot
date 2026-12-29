"""N6 UI-19: UI-V2 uçtan uca (Playwright).  Kabul: envanterdeki her öğe ekranda ve durumu tutuyor; her GERÇEK buton
gerçek bir istek ya da görünür değişiklik üretir (ölü buton = kırmızı); 1360 + 390 px'te sıfır sayfa hatası ve sıfır
yatay taşma; backend yokken (file://) sıfır hata ve uydurma sayı yok.  Playwright/Chromium yoksa atlanır."""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from ui_e2e_lib import SCAN_JS, goto, keep_fresh, scan, screens, start_server  # noqa: E402
from ui_fixture import build  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
INV = json.loads((ROOT / "registers" / "ui_inventory.json").read_text(encoding="utf-8"))
INDEX = ROOT / "ui" / "index.html"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    d = build(tmp_path_factory.mktemp("uidata"))
    stop = threading.Event()
    keep_fresh(d, stop)
    httpd, url = start_server(d)
    try:
        pw = sync_api.sync_playwright().start()
        browser = pw.chromium.launch(**({"executable_path": os.environ["NM_CHROME"]} if os.environ.get("NM_CHROME") else {}))
    except Exception as e:  # noqa: BLE001
        httpd.shutdown()
        pytest.skip(f"Chromium yok: {e}")
    yield url, browser, d
    browser.close()
    pw.stop()
    httpd.shutdown()
    stop.set()


def _page(browser, url, width):
    pg = browser.new_page(viewport={"width": width, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("dialog", lambda d: d.dismiss())
    pg.goto(url)
    pg.wait_for_timeout(1500)
    return pg, errs


def test_inventory_matches_screen(env):
    url, browser, _ = env
    pg, errs = _page(browser, url, 1360)
    found = scan(pg)
    inv = {i["id"]: i for i in INV["items"]}
    missing = sorted(k for k in found if k not in inv)
    assert not missing, f"envanterde olmayan öğe (tools/ui_inventory.py çalıştırın): {missing[:20]}"
    wrong = [k for k, v in found.items() if inv[k]["status"] != v["status"]]
    assert not wrong, f"durum değişti: {wrong[:20]}"
    gone = [k for k, v in inv.items() if v["status"] != "KALDIRILDI" and k not in found]
    assert not gone, f"envanterde var, ekranda yok: {gone[:20]}"
    for v in inv.values():
        assert v["status"] in ("GERÇEK", "BEKLİYOR", "KALDIRILDI")
        if v["status"] == "BEKLİYOR":
            assert v["phase"], v
    assert not errs, errs
    pg.close()


def test_no_sample_values_anywhere(env):
    url, browser, _ = env
    pg, errs = _page(browser, url, 1360)
    for k in screens(pg):
        goto(pg, k)
        t = pg.evaluate("() => document.querySelector('section.scr.on').innerText")
        assert "ÖRNEK" not in t, f"{k}: ÖRNEK etiketi kaldı"
    top = pg.evaluate("() => document.getElementById('top').innerText + document.querySelector('.sample-bar').innerText")
    assert "ÖRNEK" not in top
    assert not errs, errs


@pytest.mark.parametrize("width", [1360, 390])
def test_every_screen_no_errors_no_overflow(env, width):
    url, browser, _ = env
    pg, errs = _page(browser, url, width)
    for k in screens(pg):
        goto(pg, k)
        over = pg.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 1")
        assert not over, f"{k} @ {width}px yatay taşma"
    assert not errs, errs
    pg.close()


@pytest.mark.parametrize("width", [1360, 390])
def test_offline_backend_shows_no_data_not_fake(env, width):
    _, browser, _ = env
    pg, errs = _page(browser, INDEX.as_uri(), width)
    for k in screens(pg):
        goto(pg, k, 500)
        t = pg.evaluate("() => document.querySelector('section.scr.on').innerText")
        assert not re.search(r"[+-]?\$\d", t), f"{k}: backend yokken para değeri gösterildi"
        assert not pg.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 1"), k
    assert not errs, errs
    pg.close()


def test_every_real_button_does_something(env):
    """Her GERÇEK ve etkin buton: /api isteği, DOM değişikliği ya da onay penceresi (yazma onaysız gitmez)."""
    url, browser, d = env
    pg, errs = _page(browser, url, 1360)
    reqs, dialogs = [], []
    pg.on("request", lambda r: reqs.append(r.url) if "/api/" in r.url else None)
    pg.on("dialog", lambda dl: dialogs.append(dl.message))
    dead = []
    for k in screens(pg):
        goto(pg, k)
        n = pg.evaluate("() => document.querySelectorAll('section.scr.on button').length")
        for i in range(n):
            goto(pg, k, 350)
            info = pg.evaluate("""(i) => { const b = document.querySelectorAll('section.scr.on button')[i];
                if (!b) return null; const r = b.getBoundingClientRect();
                if (b.disabled || r.width === 0 || b.closest('.nm-pending')) return null;
                window.__mut = 0; if (!window.__mo) { window.__mo = new MutationObserver(m => { window.__mut += m.length; });
                window.__mo.observe(document.body, {subtree: true, childList: true, attributes: true, characterData: true}); }
                return b.textContent.trim().slice(0, 40); }""", i)
            if info is None:
                continue
            r0, d0 = len(reqs), len(dialogs)
            pg.evaluate("(i) => document.querySelectorAll('section.scr.on button')[i].click()", i)
            pg.wait_for_timeout(250)
            if len(reqs) == r0 and len(dialogs) == d0 and pg.evaluate("() => window.__mut") == 0:
                dead.append(f"{k}: {info}")
            pg.evaluate("document.querySelectorAll('.modal.show').forEach(m=>m.classList.remove('show')); "
                        "const s=document.getElementById('nmSearch'); if(s) s.remove();")
    for sel in ("#top .gbtn", "#mdUsd", "#mdR", "#top .srch"):
        for i in range(pg.evaluate(f"() => document.querySelectorAll('{sel}').length")):
            r0 = len(reqs)
            pg.evaluate("() => window.__mut = 0")
            pg.evaluate(f"(i) => document.querySelectorAll('{sel}')[i].click()", i)
            pg.wait_for_timeout(300)
            if len(reqs) == r0 and pg.evaluate("() => window.__mut") == 0:
                dead.append(f"topbar: {sel}[{i}]")
            pg.evaluate("document.querySelectorAll('.modal.show').forEach(m=>m.classList.remove('show')); "
                        "const s=document.getElementById('nmSearch'); if(s) s.remove();")
    assert not dead, f"ölü buton: {dead}"
    assert not errs, errs
    assert not (d / "control" / "kill.flag").exists() and not (d / "control" / "durdur.flag").exists()


def test_kill_switch_and_close_from_phone_width(env):
    """Telefon (390 px): kill switch aç/kapat ve pozisyon kapatma gerçek uca gider (onay adımlarıyla)."""
    url, browser, d = env
    pg = browser.new_page(viewport={"width": 390, "height": 844})
    answers = iter(["telefon", "test notu"])
    pg.on("dialog", lambda dl: dl.accept(next(answers, "")) if dl.type == "prompt" else dl.accept())
    pg.goto(url)
    pg.wait_for_timeout(1200)
    goto(pg, "kontrol", 1200)
    pg.evaluate("kontrolToggleKillSwitch(true)")
    pg.wait_for_timeout(800)
    assert (d / "control" / "kill.flag").exists()
    pg.evaluate("kontrolClosePosition('BTCUSDT-PERP.BINANCE-EXEC-1','BTCUSDT')")
    pg.wait_for_timeout(800)
    assert (d / "control" / "close" / "BTCUSDT.req").exists()
    answers = iter(["telefon", "kapat"])
    pg.evaluate("kontrolToggleKillSwitch(false)")
    pg.wait_for_timeout(800)
    assert not (d / "control" / "kill.flag").exists()
    pg.close()


def test_open_position_opens_detail_with_plotly_chart(env):
    """UI-20: ana sayfada açık pozisyon satırı tıklanabilir, detay açılır ve grafik Plotly ile çizilir."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1360, "height": 900})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="load")
    page.wait_for_timeout(900)
    assert page.evaluate("typeof Plotly") == "object", "plotly.js yerelden yüklenmedi"
    row = page.locator("#openBox .oprow").first
    assert row.count() == 1 and "clk" in (row.get_attribute("class") or "")
    row.click()
    page.wait_for_selector("#modal-trade.show", timeout=5000)
    # 29.12.2026: burada yalnız modalın AÇILMASI bekleniyordu ve CI'da kırılgandı (`tmSym` boş geliyordu).
    # `renderPositionModal` async: /api/trades yanıtı gelmeden alanları doldurmuyor, yani modal göründüğünde
    # içerik henüz boş olabilir. Ürün hatası değil, yarış durumu — içeriğin DOLMASI beklenir.
    # Pozisyon bulunamasaydı '—' yazardı, boş string tam da doldurmanın hiç koşmadığını gösteriyordu.
    page.wait_for_function("document.getElementById('tmSym').textContent.trim() !== ''", timeout=8000)
    assert "BTCUSDT" in page.inner_text("#tmSym")
    assert "AÇIK" in page.inner_text("#tmOv")                       # kapalı işlem modalı değil
    txt = page.inner_text("#tmOv")                                  # etiketler CSS ile büyük harfe çevriliyor
    for lbl in ("İLK STOP", "GÜNCEL STOP", "KORUMA", "PLANLANAN R:R"):
        assert lbl in txt, lbl
    page.wait_for_selector("#tmPreviewChart.js-plotly-plot", timeout=8000)
    page.evaluate("tmTab('ch')")
    page.wait_for_selector("#tmFullChart.js-plotly-plot", timeout=8000)
    assert not errs, errs[:3]
    page.close()


def test_screens_refresh_themselves(env):
    """UI-21: ekranlar kendi kendini güncelliyor — elle yenileme gerekmiyor."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1360, "height": 900})
    page.goto(url, wait_until="load")
    page.wait_for_timeout(600)
    assert page.evaluate("typeof nmLiveTick") == "function"
    before = page.evaluate("JSON.stringify(NM_LIVE.last)")
    page.evaluate("NM_LIVE.last={}; nmLiveTick()")                   # döngünün bir turu
    page.wait_for_timeout(1500)
    after = page.evaluate("NM_LIVE.last.pano || 0")
    assert after > 0 and before is not None
    assert page.locator("#openBox .oprow").count() == 1              # yeniden çizim veriyi korudu
    page.close()


def test_extended_risk_shadow_panel(env):
    """RISK gölge ölçümleri panelde görünür: ölçüm kapalı gelir, açma anahtarı kullanıcıda, karar yolu okumaz."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="load")
    page.wait_for_timeout(500)
    page.evaluate("goNav('risk')")
    page.wait_for_function("[...document.querySelectorAll('#riskBody h3')].some(h=>h.textContent.includes('GÖLGE'))",
                           timeout=8000)
    govde = page.inner_text("#riskBody")
    assert "RİSK GÖLGE ÖLÇÜMLERİ" in govde
    assert "KAPALI" in govde                                   # varsayılan: ölçüm kapalı
    assert "OKUMAZ" in govde.upper()                           # emir/risk motoru bu ölçümleri okumaz
    # ölçüm yoksa sayı uydurulmaz; ölçüm varsa kartlar görünür — iki durum da geçerli
    assert ("VERİ YOK" in govde or "henüz ölçüm yok" in govde) or "VaR" in govde
    assert page.locator("#riskBody button", has_text="Gölge ölçümü kaydet").count() == 1   # anahtar kullanıcıda
    assert page.locator("#riskBody button", has_text="Şimdi hesapla").count() == 1
    assert not errs, errs[:3]                                  # ilk yüklemede boş yanıt / JS hatası olmamalı
    page.close()


def test_demo_allowed_list_panel_is_real(env):
    """Demo izin listesi paneli gerçek: liste /api/strategies'den gelir, kaydetme gerçek uca gider (28.12)."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="load")
    page.wait_for_timeout(500)
    page.evaluate("goNav('strat-temel')")
    page.wait_for_function("document.body.innerText.includes('DEMO İZİN LİSTESİ')", timeout=10000)
    govde = page.inner_text("body")
    assert "emir göndermez" in govde                            # iki kapı: aktiflik + izin listesi
    assert "Taşınmamış kod listeye giremez" in govde
    assert page.locator("input.nmAllowCk").count() >= 18         # taşınmış stratejiler + S17/S19
    for lbl in ("Hepsine izin ver", "Seçtiklerimi kaydet", "Hiçbirine izin verme"):
        assert page.locator("button", has_text=lbl).count() >= 1
    assert "ÖRNEK" not in govde
    assert not errs, errs[:3]
    page.close()


def test_veri_isleri_paneli_gercek(env):
    """Geçmiş indirme ve katalog arayüzden başlatılıp durdurulabilir; sayı uydurulmaz (28.12 'her şey UI'dan')."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="load")
    page.wait_for_timeout(500)
    page.evaluate("goNav('backtest-dash')")
    page.wait_for_function("document.body.innerText.includes('VERİ İŞLERİ')", timeout=10000)
    panel = page.locator("#btDashBody .panel", has_text="VERİ İŞLERİ").first
    assert panel.is_visible()                                   # .lbl metni CSS ile büyükharf: DOM üzerinden bak
    for ad in ("Geçmiş veri indirme", "Katalog kurulumu"):
        assert panel.locator(".card .lbl", has_text=ad).first.is_visible(), ad
    assert "eksik veriyle koşar" in panel.inner_text()           # katalog yarımken backtest uyarısı
    for lbl, n in (("Başlat", 2), ("Durdur", 2)):
        düğme = panel.locator("button", has_text=lbl)
        assert düğme.count() == n and düğme.first.is_visible()
    assert panel.locator("button:has-text('Durdur'):not([disabled])").count() == 0   # boştayken durdurma kapalı
    assert "ÖRNEK" not in panel.inner_text()                     # koşmayan iş için sayı uydurulmaz
    assert not errs, errs[:3]
    page.close()


def test_yeniden_baslat_dugmesi(env):
    """Kontrol sayfasında yeniden başlatma: anahtar istemez, bekçiyi kapatmaz; durdurmanın yanında ve ayrı (28.12)."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.on("dialog", lambda dl: dl.dismiss())                  # onay sorusu: gerçekten yeniden başlatma
    page.goto(url, wait_until="load")
    page.wait_for_timeout(500)
    page.evaluate("goNav('kontrol')")
    page.wait_for_function("document.body.innerText.includes('ACİL KONTROLLER')", timeout=10000)
    yb = page.locator("button", has_text="Botu Yeniden Başlat")
    assert yb.count() == 1 and yb.first.is_visible()
    govde = page.inner_text("#kontrolBody")
    assert "arayüz ve bekçi açık kalır" in govde                # durdurmadan farkı ekranda yazıyor
    assert "arayüz de kapanır" in govde                         # durdurmanın sonucu da yazıyor
    assert "N_MEMOBOT_WSL_BASLAT.bat" in govde                  # durdurduktan sonra nasıl açılacağı
    yb.first.click()                                            # onay reddedilince istek gitmez
    page.wait_for_timeout(400)
    assert not errs, errs[:3]
    page.close()


def test_bot_durumu_ve_baslat_paneli(env):
    """Kontrol sayfası bekçi durumunu gösterir; bot kapalıyken 'Botu Başlat' çıkar, koşarken çıkmaz (28.12)."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="load")
    page.wait_for_timeout(500)
    page.evaluate("goNav('kontrol')")
    page.wait_for_function("document.querySelector('#kontrolBotState') && document.querySelector('#kontrolBotState').innerHTML.length > 20",
                           timeout=10000)
    kutu = page.locator("#kontrolBotState")
    metin = kutu.inner_text()
    assert "Bekçi" in metin
    assert any(x in metin for x in ("KOŞUYOR", "DURDU", "BİLİNMİYOR"))      # durum uydurulmaz
    assert any(x in metin for x in ("arayüz kendi servisinde", "arayüzü bekçi açıyor"))
    assert not errs, errs[:3]
    page.close()


def test_asama_hunisi_strateji_kartinda(env):
    """«Neden işlem açmadı» hunisi strateji detayında: kayıtlardan gelir, yoksa UNRATED der (28.12)."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="load")
    page.wait_for_timeout(500)
    page.evaluate("goNav('strat-temel')")
    page.wait_for_function("document.body.innerText.includes('DEMO İZİN LİSTESİ')", timeout=10000)
    page.evaluate("openStratDetailReal('temel','S20_SUPERTREND')")
    page.wait_for_function("document.body.innerText.includes('AŞAMA HUNİSİ')", timeout=10000)
    govde = page.inner_text("body")
    assert "neden işlem açmadı" in govde
    # Fikstürde sinyal kaydı yoksa UNRATED gerekçesi yazar; varsa tablo çıkar — ikisi de geçerli, uydurma yok
    assert ("Aşama hunisi hesaplanamadı" in govde) or ("Ham sinyal" in govde and "Koordinatör" in govde)
    assert "ÖRNEK" not in govde
    assert not errs, errs[:3]
    page.close()


def test_karar_kaydi_donduruldu_rozeti(env):
    """İşlem detayındaki Karar Kaydı: donmuş kayıt varsa rozet, yoksa 'defterden çıkarıldı' der (28.12)."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="load")
    page.wait_for_timeout(500)
    assert page.evaluate("typeof nmKararDetay") == "function"
    # donmuş kayıt: rozet + rakip tablosu; imza tutmuyorsa uyarı
    html = page.evaluate("""nmKararDetay({frozen:true, hash_ok:true, source:'test',
        snapshot:{rakip_stratejiler:{S02_EMA_TREND:{result:'LONG',timeframe:'15m',reason_codes:['EMA_CROSS']}},
                  strateji_sonucu:{conditions:['supertrend flip']},
                  olasilik:{durum:'NOT_CALIBRATED', not:'yüzde üretilmez'}}})""")
    assert "karar anında donduruldu" in html and "S02_EMA_TREND" in html
    assert "supertrend flip" in html and "yüzde üretilmez" in html
    bozuk = page.evaluate("nmKararDetay({frozen:true, hash_ok:false, snapshot:{}})")
    assert "içerik imzası tutmuyor" in bozuk
    eski = page.evaluate("nmKararDetay({frozen:false, snapshot:{}})")
    assert "defterden çıkarıldı" in eski and "donduruldu" not in eski
    assert not errs, errs[:3]
    page.close()


def test_kanit_masasi_karnesi(env):
    """Kanıt Masası karnesi sonuç ekranından açılır; ölçülemeyen test UNRATED der, varyantlar 'geçti' sayılmaz."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="load")
    page.wait_for_timeout(500)
    assert page.evaluate("typeof nmKanitMasasi") == "function"
    page.evaluate("""document.body.insertAdjacentHTML('beforeend','<div id="nmProofBox"></div>')""")
    page.evaluate("""window.fetchJSON = async () => ({
        islem: 120, ornek_esigi: 100, ornek_yeterli: true,
        testler: {maliyet_x2:{durum:'OK',taban_net:60,cift_maliyet_net:30,hala_artida:true},
                  en_iyiler_cik:{durum:'OK',n:5,taban_net:60,kalan_net:-4,hala_artida:false},
                  monte_carlo:{durum:'OK',dusus_p95:12.5,negatif_bitirme_olasiligi:0.08},
                  seri_bagimli:{durum:'UNRATED',neden:'seri bağımlılık için en az 30 işlem gerekir (12)'},
                  dsr:{status:'OK',dsr:0.91,denenen_varyant:12}},
        varyant_kosulari:{durum:'YOK',neden:'LATE / SHIFT / ABL / PARAM varyantları bağlanmadı; geçti sayılmaz'},
        not:'karne gösterim içindir'})""")
    page.evaluate("nmKanitMasasi('X','S20_SUPERTREND')")
    page.wait_for_function("document.querySelector('#nmProofBox').innerText.includes('KANIT MASASI')", timeout=5000)
    t = page.inner_text("#nmProofBox")
    assert "120 işlem / eşik 100" in t
    assert "hâlâ artıda" in t and "eksiye düşüyor" in t            # iki yönlü sonuç okunabiliyor
    assert "%8" in t                                              # negatif bitirme olasılığı yüzdeye çevrildi
    assert "UNRATED" in t and "en az 30 işlem" in t                # ölçülemeyen test gerekçesiyle
    assert "geçti sayılmaz" in t
    assert not errs, errs[:3]
    page.close()


def test_koruma_gecikmesi_kontrol_sayfasinda(env):
    """Koruma gecikmesi Kontrol sayfasında: ölçülmemişse 'ÖLÇÜLMEDİ', eşik aşılmışsa kırmızı (28.12)."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="load")
    page.wait_for_timeout(500)
    page.evaluate("goNav('kontrol')")
    page.wait_for_function("document.querySelector('#nmKorumaKutu')", timeout=10000)
    t = page.inner_text("#nmKorumaKutu")
    assert "Koruma gecikmesi" in t
    assert ("ÖLÇÜLMEDİ" in t) or ("medyan" in t)                 # fikstürde kayıt yoksa dürüstçe ölçülmedi der

    page.evaluate("""window.fetchJSON = async () => ({durum:'OK', olculen:12, esigi_asan:2, esik_s:60,
        medyan_s:4.2, p95_s:5.1, maks_s:75.3, eslesmeyen:1, korumasiz_kapanis:1})""")
    page.evaluate("nmKorumaGecikmesi()")
    page.wait_for_function("document.querySelector('#nmKorumaKutu').innerText.includes('medyan')", timeout=5000)
    t = page.inner_text("#nmKorumaKutu")
    assert "2 işlem > 60 sn" in t and "medyan 4.2 sn" in t and "maks 75.3 sn" in t
    assert "1 giriş ölçülemedi" in t                              # eşleşmeyen giriş sıfır sayılmaz
    assert "korumasız kapanış" in t and "strateji sonucu değil" in t
    assert not errs, errs[:3]
    page.close()


def test_performans_ayar_surumlerine_gore(env):
    """Strateji kartında performans ayar sürümlerine göre gruplu; örneklem altında 'hazır' denmez (28.12)."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="load")
    page.wait_for_timeout(500)
    assert page.evaluate("typeof nmPerfKartRender") == "function"
    page.evaluate("""document.body.insertAdjacentHTML('beforeend','<div id="nmPerfKart_S20"></div>')""")
    page.evaluate("""window.fetchJSON = async () => ({min_orneklem:20, stratejiler:{S20:{
        islem:52, puanlanabilir:50, disarida_birakilan:2, disarida_neden:'riski bilinmeyen işlem: ortalamaya girmez',
        surum_sayisi:2,
        surumler:{v1:{n:25,hit_pct:12.0,net_usdt:-125.0,pf:0.3,avg_r:-0.5,hazir:true,gereken_islem:0,not:null,
                      koken:{DONDURULMUS:20,KURTARILDI:5}, takip_stopu:'KARISIK',
                      takip_stopu_not:'bu grupta 2 farklı takip stopu ayarı kullanılmış: sonuçlar tek bir ayarın sonucu değildir'},
                  bilinmiyor:{n:7,hit_pct:57.1,net_usdt:14.0,pf:1.8,avg_r:0.2,hazir:false,gereken_islem:13,
                              not:'ayar sürümü kayıtlı değil'}},
        toplam:{n:50,net_usdt:-111.0},
        puan:{durum:'OK',rated_cift:1,toplam_cift:2,en_iyi:['S20|BTCUSDT',71.5],kaynak:'coordinator/scoring (0-100, kazanma olasılığı DEĞİL)'}}}})""")
    page.evaluate("nmPerfKartRender('S20')")
    page.wait_for_function("document.querySelector('#nmPerfKart_S20').innerText.includes('AYAR SÜRÜMLERİ')", timeout=5000)
    t = page.inner_text("#nmPerfKart_S20")
    assert "v1" in t and "bilinmiyor" in t                       # sürümler ayrı satır
    assert "-125" in t and "14" in t
    assert "hazır" in t and "13 işlem daha" in t                 # örneklem altı: hazır denmiyor
    assert "ortalamaya girmez" in t                              # dışarıda bırakılan işlemler
    assert "olasılığı DEĞİL" in t
    assert "takip stopu karışık" in t and "köken: DONDURULMUS×20" in t   # kohort: köken ve karışıklık görünür
    assert not errs, errs[:3]
    page.close()


def test_tani_paketi_dugmesi(env):
    """Tanı paketi düğmesi: pano başarısızsa metni kutuda gösterir, ölçülmeyenleri söyler (28.12)."""
    url, browser, d = env
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(url, wait_until="load")
    page.wait_for_timeout(500)
    page.evaluate("goNav('kontrol')")
    page.wait_for_function("document.body.innerText.includes('Tanı Paketi')", timeout=10000)
    assert "hiçbir yere gönderilmez" in page.inner_text("#kontrolBody")

    page.evaluate("""window.fetchJSON = async () => ({metin:'# N-Memobot tanı paketi\\n{"sema":"tani_paketi-1"}',
                                                     paket:{eksikler:['N8 raporu']}})""")
    page.evaluate("""Object.defineProperty(navigator,'clipboard',{value:{writeText:()=>Promise.reject(new Error('yok'))},configurable:true})""")
    page.evaluate("nmTaniPaketi()")
    page.wait_for_function("document.querySelector('#nmTaniMsg').innerText.includes('Ölçülmeyen')", timeout=5000)
    t = page.inner_text("#nmTaniMsg")
    assert "Kopyalanamadı" in t and "N8 raporu" in t
    assert page.locator("#nmTaniMsg textarea").count() == 1          # kopyalanamazsa metin kutuda
    assert not errs, errs[:3]
    page.close()
