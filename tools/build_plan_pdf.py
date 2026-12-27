"""N-Memobot Ana Plan v2.0 PDF üreticisi.

    python tools/build_plan_pdf.py [--mqtp-register PATH] [--out docs/plan/N-Memobot_Ana_Plan_v2.0.pdf]

İçerik bu dosyadadır (tek kaynak); MQTP görev eşleme eki MQTP_TASK_REGISTER.json'dan (eski repo, mqtp @ 4513deb)
okunur — verilmezse docs/ref/mqtp_tasks_4513deb.json + registers/N_*_REGISTER.json kullanılır.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
for name, f in (("DV", "DejaVuSans.ttf"), ("DVB", "DejaVuSans-Bold.ttf"), ("DVI", "DejaVuSans-Oblique.ttf"),
                ("DVM", "DejaVuSansMono.ttf")):
    pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / f)))
pdfmetrics.registerFontFamily("DV", normal="DV", bold="DVB", italic="DVI", boldItalic="DVB")

INK, MUTED, ACCENT, RULE, SOFT = (colors.HexColor(x) for x in ("#1B2430", "#5B6573", "#1F5FAD", "#C9D2DE", "#EEF3F9"))
SS = {
    "title": ParagraphStyle("title", fontName="DVB", fontSize=26, leading=32, textColor=INK, alignment=TA_CENTER),
    "subtitle": ParagraphStyle("subtitle", fontName="DV", fontSize=12.5, leading=18, textColor=MUTED, alignment=TA_CENTER),
    "h1": ParagraphStyle("h1", fontName="DVB", fontSize=16, leading=21, textColor=ACCENT, spaceBefore=6, spaceAfter=8),
    "h2": ParagraphStyle("h2", fontName="DVB", fontSize=12.5, leading=17, textColor=INK, spaceBefore=10, spaceAfter=4, keepWithNext=1),
    "h3": ParagraphStyle("h3", fontName="DVB", fontSize=10.8, leading=14.5, textColor=INK, spaceBefore=6, spaceAfter=2, keepWithNext=1),
    "p": ParagraphStyle("p", fontName="DV", fontSize=10.2, leading=14.6, textColor=INK, spaceAfter=5),
    "small": ParagraphStyle("small", fontName="DV", fontSize=8.6, leading=11.6, textColor=MUTED),
    "cell": ParagraphStyle("cell", fontName="DV", fontSize=8.6, leading=11.2, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="DVB", fontSize=8.6, leading=11.2, textColor=INK),
    "bullet": ParagraphStyle("bullet", fontName="DV", fontSize=10.2, leading=14.4, textColor=INK, leftIndent=12,
                             bulletIndent=2, spaceAfter=2.5),
    "mono": ParagraphStyle("mono", fontName="DVM", fontSize=8.4, leading=11.2, textColor=INK, leftIndent=6),
    "box": ParagraphStyle("box", fontName="DV", fontSize=9.8, leading=14, textColor=INK),
}
W = A4[0] - 36 * mm


def P(t, s="p"):
    return Paragraph(t, SS[s])


def B(items, s="bullet"):
    return [Paragraph(x, SS[s], bulletText="•") for x in items]


def H1(t):
    return [PageBreak(), Paragraph(t, SS["h1"])]


def T(rows, widths, head=True, zebra=True):
    data = [[c if not isinstance(c, str) else Paragraph(c, SS["cellb" if (head and i == 0) else "cell"])
             for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=[w * W for w in widths], repeatRows=1 if head else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.4, RULE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
          ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if head:
        st.append(("BACKGROUND", (0, 0), (-1, 0), SOFT))
    if zebra:
        for i in range(2 if head else 1, len(rows), 2):
            st.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#F8FAFC")))
    t.setStyle(TableStyle(st))
    return t


def BOX(t):
    tb = Table([[Paragraph(t, SS["box"])]], colWidths=[W])
    tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SOFT), ("BOX", (0, 0), (-1, -1), 0.6, ACCENT),
                            ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return tb


def footer(c, doc):
    c.saveState()
    c.setFont("DV", 7.8)
    c.setFillColor(MUTED)
    c.drawString(18 * mm, 10 * mm, "N-Memobot Ana Plan v2.0 · 25.12.2026 · MQTP-2026'nın NautilusTrader üzerinde tam karşılığı")
    c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"{doc.page}")
    c.restoreState()


# ============================================================================== içerik
def cover():
    s = [Spacer(1, 52 * mm), P("N-Memobot", "title"), Spacer(1, 4 * mm),
         P("Ana Plan v3.0", "subtitle"),
         P("MQTP-2026 (MemoBot Quant Transformation Master Plan) — NautilusTrader üzerinde tam karşılığı", "subtitle"),
         Spacer(1, 14 * mm)]
    meta = [["Sürüm", "3.0 — v2.0'ın yerini alır; farkı: N-Memobot'un kendi 92 görevi de tek tek listelenir (Ek C)"],
            ["Tarih", "28.12.2026"],
            ["Kapsam", "Temel bot (N0–N9), MQTP quant fazları (RES…LIVE, 17 faz, 107 görev), canlıya hazırlık, "
                       "UI-V2 bağlama, GitHub dosya düzeni (son faz)"],
            ["Kaynaklar", "MQTP_MASTER_PLAN.md, MQTP_TASK_REGISTER.json (119 görev), MQTP_EXPERIMENT_REGISTER.json "
                          "(94 deney), MQTP_REPO_REGISTER.json (53 repo), MQTP_STRATEGY_INVENTORY, MQTP_MODEL_INVENTORY, "
                          "MQTP_SYSTEM_MAP, MQTP_DONANIM.md, MQTP_DEVAM.md, CLAUDE_NOTLAR.md (wolcady/Memobot mqtp @ 4513deb), "
                          "UIV2_PLAN.md (ui-v2 @ fde4a57), N-Memobot_Plan v1.0, N0/N1 gerçek ölçümleri, "
                          "registers/N_TASK_REGISTER.json (92 N görevi, Ek C)"],
            ["Motor", "nautilus_trader 1.231.0 (sürüm sabit; yükseltme ayrı görev + tam test + 24 saat kabul)"],
            ["Repo", "github.com/wolcady/N-Memobot (public) · bu belge: docs/plan/N-Memobot_Ana_Plan_v3.0.pdf"]]
    s.append(T(meta, [0.18, 0.82], head=False))
    s += [Spacer(1, 10 * mm),
          BOX("<b>Bu plan neden var:</b> v1.0, MQTP'yi Nautilus'a göre kısaltılmış biçimde taşıdı. Kullanıcı 25.12.2026'da "
              "MQTP'deki çalışma düzeninin, repo araştırmasının ve bütün amaçların aynen sürmesini; UI-V2 bağlamasının, "
              "canlıya hazırlığın ve GitHub dosya düzeninin plana açıkça eklenmesini istedi. Bu belge MQTP'nin her "
              "görevini (119), deneyini (94) ve repo kararını (53) N-Memobot'taki yerine bağlar; hiçbir MQTP öğesi "
              "düşürülmez — her biri bir N/quant görevine, ya da gerekçeli 'HAZIR (Nautilus yapıyor)' kararına eşlenir.")]
    return s


def toc():
    rows = [["Bölüm", "İçerik"],
            ["1", "Karar geçmişi ve durum (N0 kapandı, N1 yazıldı)"],
            ["2", "Amaçlar"],
            ["3", "Çalışma düzeni (MQTP'den aynen) ve kayıtlar"],
            ["4", "Değişmez kurallar"],
            ["5", "Donanım ve kaynak bütçesi"],
            ["6", "Repo araştırması (53 repo, N-Memobot kararları)"],
            ["7", "Mimari: Nautilus üzerinde Memobot (7.3: eski iş akışı haritası → yeni)"],
            ["8", "Veri tasarımı: hız, 1m/çok zaman dilimi, defter + likidasyon özellikleri"],
            ["9", "Canlıya (LIVE) hazırlık: baştan tasarım"],
            ["10", "Faz haritası ve bağımlılıklar"],
            ["11", "Temel fazlar N0–N8 (ayrıntılı)"],
            ["12", "N6: UI-V2 bağlama (ayrıntılı)"],
            ["13", "Quant fazları (RES … AUTO, INFRA, REP) — görevler, deneyler, repolar, kapılar"],
            ["14", "LIVE fazı: kontrollü canlıya geçiş"],
            ["15", "Son faz N9: GitHub dosya düzeni"],
            ["16", "Kilometre taşları, süre tahmini, riskler, açık kararlar"],
            ["Ek A", "MQTP görev eşleme tablosu (119 görevin tamamı)"],
            ["Ek B", "Deney kaydı (94 deney) — faz eşlemesi"],
            ["Ek C", "N-Memobot görev kaydı (92 görev) — faz faz, durum ve türüyle"]]
    return [PageBreak(), P("İçindekiler", "h1"), T(rows, [0.12, 0.88])]


def s1():
    s = H1("1. Karar geçmişi ve bugünkü durum")
    s += [T([["Tarih", "Karar / olay"],
             ["08.12.2026", "MQTP-2026 başladı (19 faz, 119 görev, 94 deney, 53 repo adayı). Çalışma mqtp dalında."],
             ["13.12.2026", "DATA fazı kapısı: hedef PC'de gerçek veriyle doğrulanmadan başka faza geçilmez."],
             ["18–19.12.2026", "Yeni masaüstü PC kuruldu (i7-14700F, 32 GB). Laptoptan hiçbir veri taşınmadı."],
             ["20–23.12.2026", "DATA-011 çok çekirdek, DATA-013 unicorn WS denemeleri; 24 saat kabul ölçümleri."],
             ["24.12.2026", "DATA-001 raporu WARN: 22/71 sembol hazır değil, mutabakat %99,72 (hedef ≥ %99,9), BTC/ETH "
                            "olaylarının %95'i LOCAL_PROCESSING_LAG. Karar: el yapımı mimariyi yamamak yerine "
                            "NautilusTrader üzerinde sıfırdan kuruluş (N-Memobot). Plan v1.0 onaylandı."],
             ["24.12.2026", "<b>N0 KAPANDI</b> (hedef PC): node açılıp temiz kapandı; BTC/ETH 15m mum + fiyat akışı + Demo "
                            "hesap + mutabakat doğrulandı; CI Linux+Windows yeşil; anahtar DPAPI; bekçi main'den yeni "
                            "commit'i çekip botu yeniden başlattı (UPDATED, 25 sn)."],
             ["25.12.2026", "N1 kodu n1-veri dalında yazıldı (ilk 100 evren, abonelik, ısınma, kalite, ölçüm, K1, funding/OI, "
                            "toplu geçmiş veri, defter + likidasyon özellikleri, toplu WS aboneliği). 24 saat kabul bekliyor."],
             ["25.12.2026", "Kullanıcı: MQTP çalışma düzeni + repo araştırması + bütün amaçlar korunacak; UI-V2 bağlama, LIVE "
                            "hazırlığı ve dosya düzeni plana girecek → bu belge (v2.0)."],
             ["25.12.2026", "Kullanıcı: erken canlı yolu (strateji başına), olgunluk eşikleri, Demo doluş gerçekçiliği, 'bot yanıt "
                            "vermiyor' uyarısı ve tarihli ara hedefler plana doğrudan eklendi; UI'da 'çalışmayan öğe yok' kuralı."]], [0.16, 0.84])]
    s += [P("N0/N1'de hedef PC'de görülen gerçek bulgular (plan kararlarını etkiler)", "h2")]
    s += B(["Nautilus 1.231 Binance WS istemcisi her akış için ayrı SUBSCRIBE gönderiyor ve hız sınırlamıyor → "
            "Binance'in 10 msj/sn/bağlantı sınırı aşılır. Çözüm: <b>ws_batch</b> yaması (≤100 akış/mesaj, ≤4 msj/sn; "
            "MQTP DATA-003 kuralı). 100 coin ~700 akış ~2–3 sn'de açılır.",
            "Mainnet veri istemcisi ve Demo emir istemcisi aynı instrument kimliğini aynı cache'e yazıyor; iki ortamın "
            "tick/lot filtreleri farklıysa sonra yazan kazanır. N1-06 bunu ölçer; N2'de emir hassasiyeti Demo'ya göre zorlanır.",
            "Yalnız istenen sembolleri yükleyince Demo'daki dış pozisyon (INITUSDT) görünmedi → tüm instrument'lar yüklenir; "
            "dış pozisyon politikası N2-05.",
            "Hedef PC saati Binance'ten ~112 ms geride → gecikme ölçümleri saat farkıyla düzeltilir; w32time kontrolü.",
            "Nautilus bağlantı kuramazsa Actor'ları hiç başlatmaz (node 'RUNNING' ama boşta) → bekçi 10 dk'da yeniden başlatır.",
            "Binance mark price aboneliği Nautilus'ta kapatılamıyor (NotImplementedError) → kapatılmaz.",
            "Mevcut stratejilerin hiçbiri emir defteri dengesizliğini ya da piyasa likidasyon akışını kullanmıyor (S10 CVD'yi "
            "kline taker alanından alıyor). Bu veriler ALPHA-003, NEWS-004, EXEC-002 için toplanıyor (bkz. §8.4)."])
    return s


def s2():
    s = H1("2. Amaçlar")
    s += B(["<b>Nihai amaç:</b> stratejiler ve istatistikler istenen olgunluğa (ekonomik fayda kanıtı) ulaşınca botu "
            "kontrollü biçimde gerçek paraya (Binance USD-M mainnet) almak. Bot bugünden buna hazır tasarlanır (§9).",
            "<b>Quant dönüşüm (MQTP):</b> kural tabanlı 21 stratejiyi ve 35 istatistik modelini; araştırma laboratuvarı, "
            "istatistiksel doğrulama, volatilite/rejim/olasılık/risk/faktör/portföy/ML/haber/yürütme/orkestratör "
            "katmanlarıyla ölçülebilir ve kanıtlanabilir hale getirmek.",
            "<b>Veri güveni:</b> 100+ coin verisi eksiksiz, zamanında ve bütçe içinde; mesaj atlama/birleştirme yok. "
            "Bir hafta uğraşılan veri sorunlarının mimariden çıkması (Nautilus Rust çekirdeği).",
            "<b>Tek kod canlı + backtest:</b> aynı strateji kodu canlıda ve backtest'te; canlı/backtest farkı yalnız veri kaynağı.",
            "<b>Her coini stratejisi seçer:</b> stratejiler ilk 100 hacim evreninden kendi coinlerini seçer; BTC/ETH çekirdek.",
            "<b>Uzaktan tam kontrol:</b> iPhone ve iş laptopundan Tailscale ile; telefonla pozisyon kapatma ve kill switch.",
            "<b>Paylaşılan makine:</b> hisse botuyla aynı PC; kaynak bütçesi, port ve zamanlanmış iş çakışması yok.",
            "<b>Raporlama:</b> günlük e-posta raporu (ChatGPT yorumu), Telegram uyarıları, bulut optimizasyon özeti.",
            "<b>Token ekonomisi:</b> yalnız gereken dosya okunur; tam test CI'da; büyük iş yeni sohbette devir notuyla.",
            "<b>Düzenli repo:</b> GitHub'da dosyalar, belgeler ve kayıtlar düzenli; eski repo arşiv (son faz N9)."])
    return s


def s3():
    s = H1("3. Çalışma düzeni (MQTP'den aynen) ve kayıtlar")
    s += [P("3.1 Görev akışı", "h2")]
    s += B(["Her görevde önce mevcut durum kaynaktan tespit edilir (N-Memobot kodu, Nautilus'un yaptığı, eski bottaki karşılığı), "
            "sonra karar yazılır. Karar kümesi MQTP'ninkiyle birleşik:",
            "<b>HAZIR</b> — Nautilus zaten yapıyor, yalnız ayar/doğrulama · <b>TAŞI</b> — eski repodan kopyala + uyarla "
            "(kaynak commit not edilir) · <b>TUT</b> — N-Memobot'ta zaten var · <b>GELİŞTİR</b> · <b>DEĞİŞTİR</b> · "
            "<b>SİL</b> · <b>YENİ</b> · <b>ERTELE</b> (hedef görevi yazılarak).",
            "Durum kümesi (MQTP): Planlandı · İnceleniyor · Geliştiriliyor · Test ediliyor · Gölge mod · Onay bekliyor · "
            "Tamamlandı · Reddedildi · Geri alındı. N-Memobot ek: YAZILDI (kod tamam, hedef PC kabulü bekliyor) · DOĞRULANDI.",
            "<b>Her görev başında</b> ilgili MQTP envanterinde (SYSTEM_MAP, STRATEGY/MODEL_INVENTORY) ve bu planın Ek A'sında "
            "görev kodu aranır: AUD bulguları ve kullanıcı istekleri orada hedef görevle yazılı.",
            "Atlanan / devredilen her iş hedef görevine yazılır; ileri tarihli işler zamanlayıcıya kurulur.",
            "Kullanıcının planı esastır; repolar 'iyi mi / alalım mı' sorusu için listelenir (repo kaydı, §6)."])
    s += [P("3.2 Kayıtlar (repo kökünde, kalıcı kodlar)", "h2"),
          T([["Dosya", "İçerik", "MQTP karşılığı"],
             ["N_TASK_REGISTER.json", "Bütün temel + quant görevleri: kod, faz, karar, durum, sonuç, commit, test, kaynak", "MQTP_TASK_REGISTER.json"],
             ["N_EXPERIMENT_REGISTER.json", "94 MQTP deneyi + yeni deneyler: yöntem, kontrol grubu, veri aralığı, sonuç, karar", "MQTP_EXPERIMENT_REGISTER.json"],
             ["N_REPO_REGISTER.json", "53 repo + yeni adaylar: puanlama, öneri (AL/DEĞERLENDİR/ALMA), benchmark, karar", "MQTP_REPO_REGISTER.json"],
             ["N_DEVAM.md", "Yeni sohbete devir notu (faz kapanışında güncellenir) + yeni sohbet promptu", "MQTP_DEVAM.md + CLAUDE_NOTLAR.md"],
             ["docs/KAYNAK_KOPYALAR.md", "Eski repodan kopyalanan her dosya → kaynak commit + uyarlama", "—"],
             ["docs/ref/", "MQTP_DONANIM.md, strateji/model envanterleri (referans)", "aynı dosyalar"]], [0.25, 0.5, 0.25])]
    s += [P("3.3 Dal, birleştirme, yeniden başlatma", "h2")]
    s += B(["<b>main</b> = botun çalıştırdığı dal; bekçi yalnız bunu izler (3 dk). İşler görev/faz dallarında (n1-veri, n2-yurutme…).",
            "main'e birleştirme: <b>tam test CI'da yeşil (Linux + Windows) + kullanıcının 'pushla' onayı</b>. main'e giden her "
            "commit botu yeniden başlatır; bu nedenle 'pushla' aynı zamanda yeniden başlatma kararıdır (karar kullanıcının).",
            "Kilometre taşları (MS-N1, MS-Q1…): faz grubu kapanışında kullanıcı onayıyla.",
            "Acil düzeltme main'e, sonra main → faz dalı birleştirme.",
            "Eski repo wolcady/Memobot yalnız okunur (N9'da arşiv). wolcady/Memobot-Hisse'ye asla dokunulmaz."])
    s += [P("3.4 Test, CI, commit", "h2")]
    s += B(["Claude yerelde yalnız değişen dosyaların testlerini koşar; tam set GitHub Actions'ta (Linux + Windows, Python 3.12, "
            "hash'li kilit dosyaları). Repo public: dakika sınırı yok.",
            "CI sonucu yalnız özetten okunur: <font name='DVM'>gh api repos/wolcady/N-Memobot/actions/jobs/&lt;id&gt;/logs | grep -E \"^FAILED|passed|failed\"</font>.",
            "Çalıştırılmayan test 'geçti' denmez; hedef PC'de gerçek veriyle yapılmayan doğrulama 'doğrulandı' denmez.",
            "Commit sonu: <font name='DVM'>Co-Authored-By: Claude Opus 5.5 &lt;noreply@anthropic.com&gt;</font> + "
            "<font name='DVM'>Claude-Session: &lt;oturum&gt;</font>.",
            "Faz kapısı: her faz kendi kabul ölçütleri hedef PC'de gerçek veriyle sağlanmadan kapanmaz; sonraki faz başlamaz "
            "(UI fazı N6 ve dosya düzeni N9 hariç: paralel yürüyebilir, aşağıda)."])
    s += [P("3.5 İletişim ve token", "h2")]
    s += B(["Yanıtlar Türkçe, kısa ve net. Çok adımlı işlerde onay beklemeden devam; yalnız gerçekten kullanıcı kararı/eylemi "
            "gerektiğinde dur. Çıktıda/günlükte zaten görünen şeyi kullanıcıya tekrar kontrol ettirme.",
            "Her faz sonunda N_DEVAM.md güncellenir ve yeni sohbet promptu verilir.",
            "Geliştirme alt ajanları (.claude/agents): architect (opus, plan/mimari/zor hata), coder (sonnet, varsayılan), "
            "grunt (haiku, mekanik). Değişmez kurallar hangisi çalışırsa çalışsın geçerli."])
    return s


def s4():
    s = H1("4. Değişmez kurallar (MQTP + CLAUDE_NOTLAR + v1.0, birleşik)")
    s += B(["Yeni özellik ayar anahtarıyla <b>KAPALI</b> gelir, önce <b>gölge</b> modda çalışır; ekonomik fayda kanıtlanmadan canlı karar vermez.",
            "Araştırma kodu emir gönderemez; canlı kodu, risk limitlerini ve anahtarları değiştiremez (Nautilus'ta: araştırma "
            "Actor'dür, Strategy değildir; ayrı süreçte koşar).",
            "Risk onayı olmadan emir yok. Strateji Risk'i/Haber'i aşamaz. İkinci risk/emir/stop/backtest motoru kurulmaz (motor Nautilus).",
            "Kill switch yeni girişi durdurur, kapanışı engellemez, kendiliğinden sıfırlanmaz.",
            "Stop, kaldıraç, günlük kayıp ve mevcut risk limitleri korunur; kullanıcının kayıtlı ayarları onaysız değişmez, "
            "<b>asla gevşetilmez</b>; stop genişlerse miktar azalır.",
            "Birden fazla doğrulanmamış değişiklik aynı anda canlıya girmez.",
            "Eksik veri sıfır sayılmaz (UNRATED + gerekçe). Fiyat, sonuç, test sonucu uydurulmaz. Sentetik veri yalnız testte, etiketli.",
            "Piyasa verisi eksiksiz: yük azaltmak için mesaj atlama/birleştirme yok; gerekirse coin/strateji sayısı azaltılır.",
            "UI'da örnek veri 'ÖRNEK' etiketli; veri yoksa '—' / 'VERİ YOK' / 'UNKNOWN'. Yazma uçları onay adımlı.",
            "API anahtarı/token loglara, UI'ya, rapora, repoya girmez; kullanıcı yerelde girer (DPAPI). İşlem geçmişi repoya girmez.",
            "Mainnet kilitli; yalnız Binance Demo. Demo'ya test emri yalnız kullanıcı onayıyla. Mainnet yalnız LIVE fazında, "
            "§9'daki çok adımlı kilit açma ile.",
            "Hazır kütüphane varsa bağlanır, yeniden yazılmaz (temel kütüphane Nautilus; diğerleri repo kaydına göre).",
            "Yeni yerel bileşen RAM/CPU/GPU ölçülmeden açılmaz; canlı yol hiçbir ağır işle yarışmaz (BELOW_NORMAL, ayrı süreç).",
            "Önceki raporların üzerine yazılmaz. Kârlılık iddiası yok. Botu yeniden başlatma kararı kullanıcının."])
    return s


def s5():
    s = H1("5. Donanım ve kaynak bütçesi (MQTP_DONANIM.md, değişmeden)")
    s += [T([["Kaynak", "Windows + günlük", "N-Memobot", "Hisse botu", "Not"],
             ["RAM 32 GB", "5 GB", "≤ 12 GB (canlı ≤ 4 GB, yerel backtest/ML ≤ 8 GB)", "≤ 12 GB", "3 GB boş"],
             ["CPU 28 iş parçacığı (8P+12E)", "2", "canlı node 1 süreç (Rust iş parçacıkları) + ağır iş ≤ 4 işçi", "aynı", "≥ 12 boş"],
             ["GPU RTX 3060 Ti 8 GB", "oyun/ekran", "≤ 3 GB (FinBERT, küçük model)", "≤ 3 GB", "isteğe bağlı (CUDA yoksa CPU)"],
             ["Disk", "C: Windows", "C:\\Bots\\N-Memobot ≤ 200 GB sıcak", "F: ≤ 150 GB", "G: arşiv (yeniden indirilebilir), H: yedek"]],
            [0.2, 0.13, 0.33, 0.12, 0.22])]
    s += B(["Yerel: bütçeye sığan, ≲ 30 dk işler (tek strateji backtest, küçük Optuna, GARCH/HMM fit, LightGBM, FinBERT). "
            "Bulut (GitHub Actions, ücretsiz, public repo): çok saatlik taramalar, uzun walk-forward, büyük Monte Carlo, günlük optimizasyon.",
            "Disk rolleri: C: canlı yol + sıcak veri (data/, metrikler, defter özellikleri); G:\\BotArchive\\N-Memobot: Binance "
            "arşivi + ParquetDataCatalog (yeniden üretilebilir); H:\\BotBackup\\N-Memobot: günlükler, kayıtlar, yeri doldurulamayan "
            "veri (canlı kayıtlı defter/likidasyon özellikleri, işlem defteri) + Google Drive.",
            "Port 8787 (UI köprüsü); hisse botuyla port ve zamanlanmış iş tablosu INFRA-005'te.",
            "N1 kabulü canlı süreç ≤ 4 GB RAM ve olay döngüsü P95 < 500 ms; aşılırsa defter hızı/coin sayısı ayardan düşürülür."])
    return s


REPO_N = {
    "REPO-001": ("ALMA", "Nautilus Binance adaptörü"), "REPO-002": ("AL", "N1-05 history.py (kullanılıyor)"),
    "REPO-003": ("ALMA", "Nautilus"), "REPO-004": ("ALMA", "Nautilus"),
    "REPO-005": ("AL (24.12 kararı)", "Temel motor; MQTP'de 'ALMA' idi, DATA-001 sonrası değişti"),
    "REPO-006": ("DEĞERLENDİR", "Nautilus pandas/pyarrow getiriyor; araştırma veri çerçevesi RES-001'de Polars vs pandas"),
    "REPO-007": ("DEĞERLENDİR", "ParquetDataCatalog var; DuckDB yalnız ad-hoc sorgu gerekirse (RES)"),
    "REPO-008": ("TUT (Nautilus bağımlılığı)", "pyarrow zaten kurulu"), "REPO-009": ("ALMA", "Nautilus msgspec kullanıyor"),
    "REPO-010": ("ALMA", "AUTO-001'de izole deney olarak kalır"), "REPO-011": ("DEĞERLENDİR", "VAL hızlı tarama; ana backtest Nautilus"),
    "REPO-012": ("ALMA", "JSON kayıtlar"), "REPO-013": ("AL", "N5-03"), "REPO-014": ("DEĞERLENDİR", "VAL-003"),
    "REPO-018": ("AL", "VOL-002"), "REPO-019": ("AL", "VOL/STAT"), "REPO-020": ("AL", "REG"), "REPO-021": ("AL", "REG/PROB/ML"),
    "REPO-022": ("AL", "VAL"), "REPO-024": ("DEĞERLENDİR", "PROB-005"), "REPO-025": ("AL", "PORT/RISK tek kütüphane"),
    "REPO-029": ("DEĞERLENDİR", "RISK-007"), "REPO-031": ("DEĞERLENDİR", "ALPHA-005"), "REPO-032": ("AL", "ALPHA/ML tek GBM"),
    "REPO-034": ("DEĞERLENDİR", "STAT-003"), "REPO-039": ("AL", "NEWS (N7 sonrası gölge Actor)"),
    "REPO-040": ("AL", "NEWS"), "REPO-041": ("DEĞERLENDİR", "NEWS-E03"), "REPO-049": ("DEĞERLENDİR", "INFRA-002, ölçülen sıcak döngü varsa"),
    "REPO-050": ("AL", "kurulu"), "REPO-051": ("AL", "kurulu"),
}


def s6(repo_reg):
    s = H1("6. Repo araştırması (MQTP_REPO_REGISTER, 53 repo) — N-Memobot kararları")
    s += [P("Puanlama (MQTP): işlevsel katkı %20 · matematiksel doğruluk %20 · güvenilirlik/test %15 · CPU/RAM %15 · mimari uyum %10 · "
            "bakım %10 · lisans/güvenlik %10. Öneri: <b>AL</b> (kullan/bağla) · <b>DEĞERLENDİR</b> (görevi gelince benchmark ile karar) · "
            "<b>ALMA</b>. Süreç aynen sürer: her quant fazının başında o fazın repoları ölçülür, karar N_REPO_REGISTER.json'a yazılır. "
            "Nautilus'un geldiği yerde (veri, yürütme, backtest, olay yolu) çerçeve/kütüphane adayları kapanır.")]
    rows = [["Kod", "Repo", "Faz", "MQTP", "N-Memobot", "Not"]]
    for code, r in repo_reg.items():
        nd, note = REPO_N.get(code, (r.get("recommendation"), r.get("note") or ""))
        rows.append([code.replace("REPO-", ""), r["name"], ",".join(r["phases"]), r["recommendation"], nd or "", note or ""])
    s += [T(rows, [0.06, 0.18, 0.12, 0.12, 0.16, 0.36])]
    s += [P("Yeni adaylar (N-Memobot ile doğan ihtiyaç; kayda eklenir, kararı görevinde)", "h3")]
    s += [T([["Aday", "İhtiyaç", "Faz", "Öneri"],
             ["websockets", "forceOrder likidasyon akışı (Nautilus Python adaptöründe yok)", "N1", "AL (kuruldu, 17.4)"],
             ["nautilus_trader BacktestNode + ParquetDataCatalog", "Canlıyla aynı kodla backtest", "N5/VAL", "AL (temel)"],
             ["PyO3 Binance veri istemcisi (Nautilus Rust)", "Python adaptör darboğazı ölçülürse", "N1/INFRA", "DEĞERLENDİR (ölçümle)"]],
            [0.3, 0.42, 0.12, 0.16])]
    return s


def s7():
    s = H1("7. Mimari: Nautilus üzerinde Memobot")
    s += [T([["Katman", "Eski Memobot", "N-Memobot (Nautilus)", "Durum"],
             ["Veri", "data_agent (engine, workerproc, mirror, sharded, ws)", "DataEngine + BinanceFuturesDataClient (Rust) + MarketData Actor "
              "(evren, abonelik, ısınma, kalite, ölçüm) + MarketExtras Actor (K1, funding/OI, likidasyon)", "N1 YAZILDI"],
             ["Yürütme", "execution_agent + testnet_exec + ledger + reconcile", "ExecutionEngine + BinanceFuturesExecutionClient (DEMO; LIVE "
              "fazında mainnet) + başlangıç mutabakatı + Algo API stop + N-Defter", "N2"],
             ["Risk", "risk_agent (manager, sizing, guards, trailing)", "RiskEngine (hız, notional, HALTED/REDUCING) + N-Risk modülü "
              "(boyutlandırma, slot, günlük kayıp, düşüş kilidi, takip eden stop, giriş korumaları)", "N3"],
             ["Strateji", "strategy_agent/suite S01–S21", "Her strateji bir Nautilus Strategy; ortak taban + eşlik testi", "N4"],
             ["Orkestratör / Koordinatör", "orchestrator (durum makinesi), coordinator", "Olay tabanlı akış + ince Koordinatör Actor "
              "(HOLD_EXISTING, puan farkı, sinyal yaşı, sıralama); Quant Orkestratör ORCH fazında", "N4 → ORCH"],
             ["Haber", "news_agent, newshub, FinBERT gölge", "Haber Actor (gölge, karara etkisi yok)", "NEWS"],
             ["İstatistik", "statlib SM01–SM35 (motor + doğrudan kullanım)", "statlib taşınır; model arayüzü/kayıt RES-001/002; çağrı "
              "yolları ayrı süreç veya Actor (gölge)", "RES"],
             ["Backtest / optimizer", "backtest/, optimizer/, cloud/", "BacktestNode + katalog + Optuna + gates.py + GitHub Actions", "N5"],
             ["UI / komuta", "data_agent/server.py + ui/v2.html", "API köprüsü Actor (127.0.0.1:8787) + UI-V2; uç adları/JSON "
              "eskiyle uyumlu", "N6"],
             ["Bekçi / updater", "tools/supervisor.py, bekci.py", "nmemobot/supervisor.py + bekci.py (main izleme, geri alma)", "N0 DOĞRULANDI"],
             ["Bildirim / rapor", "notify/, reports/", "Telegram + günlük e-posta (veri: Nautilus defteri + N1 metrikleri)", "N7"]],
            [0.13, 0.25, 0.47, 0.15])]
    s += [P("7.1 Süreç ve iş parçacığı yerleşimi", "h2")]
    s += B(["<b>Canlı süreç</b> (python -m nmemobot calistir): Nautilus kernel (Rust olay döngüsü + ağ), MarketData, MarketExtras "
            "(REST + likidasyon iş parçacıkları), stratejiler, N-Risk, Koordinatör, API köprüsü. Hedef ≤ 4 GB RAM.",
            "<b>Ağır işler ayrı süreç, BELOW_NORMAL</b>: backtest/optimizasyon, statlib çevrimdışı modeller, ML eğitimi, toplu indirme.",
            "<b>Bekçi</b> (stdlib): canlı süreci başlatır/izler, main güncellemesi, geri alma, günlük yedek.",
            "<b>Araştırma</b> (RES/AUTO): emir yetkisi olmayan ayrı süreç; çıktısı yalnız kayıt ve öneri (canlıya geçiş kullanıcı onayıyla)."])
    s += [P("7.2 Karar zinciri (her kapanan mum)", "h2"),
          P("Veri (Nautilus mum/tik) → Strateji on_bar (sinyal) → Koordinatör (çakışma, HOLD_EXISTING, sıralama penceresi) → N-Risk "
            "(boyut, limitler, korumalar) → Nautilus RiskEngine (emir hızı, notional, TradingState) → ExecutionClient (market giriş + "
            "reduce-only STOP_MARKET MARK_PRICE). Her adım karar kaydına (decision snapshot) yazılır; gölge katmanlar (statlib, "
            "PROB, REG, ALPHA, NEWS) aynı kayda 'applied_to_decision: false' ile eklenir.")]
    return s


def s7b():
    s = [P("7.3 Eski iş akışı haritası → N-Memobot (Kontrol ekranındaki 29 düğüm)", "h2"),
         P("Eski botta her düğüm ayrı bir ajan/servisti ve orkestratör durum makinesi zaman aşımlarıyla zinciri sürüyordu. "
           "N-Memobot'ta aynı işler Nautilus'un olay yolunda: kapanan mum gelir gelmez strateji → koordinatör → haber kapısı → "
           "N-Risk → RiskEngine → yürütme aynı süreçte, sırayla, beklemesiz çalışır. Kontrol ekranı (UI-06) bu tablodaki düğümleri "
           "gösterecek; arkasında gerçek bileşen olmayan düğüm gösterilmez.")]
    rows = [["Eski düğüm", "N-Memobot karşılığı", "Faz / durum"],
            ["Binance Veri Akışı", "BinanceFuturesDataClient (Rust) + MarketData Actor", "N1 yazıldı"],
            ["Top-100 Coin Tarayıcı", "MarketData evreni (5 dk, histerezis, arşiv)", "N1-03 yazıldı"],
            ["Haber Kaynakları", "Haber Actor (resmî kaynaklar + CoinDesk/Cointelegraph)", "N4-09 (kapı) · NEWS"],
            ["Haber Ajanı (EVENT_GATED_V1)", "Haber kapısı karar zincirinde", "N4-09"],
            ["Mail / Telegram", "Bildirim + günlük rapor", "N7"],
            ["Backtest / Quant Lab", "BacktestNode + Optuna; Quant Lab ekranı", "N5 · UI-14 (RES/REP)"],
            ["Veri Doğrulama", "Kalite: boşluk/geri doldurma, mutabakat, bayatlık", "N1-08 yazıldı"],
            ["Ortak Veri Havuzu", "Nautilus Cache + ParquetDataCatalog", "N1 yazıldı"],
            ["Feature Store", "Defter/likidasyon özellikleri (başlangıç) + özellik sözleşmesi", "N1 · ALPHA-001"],
            ["İstatistik Kütüphanesi", "statlib SM01–SM35 (gölge) + model kaydı", "RES · UI-13"],
            ["Piyasa Rejimi Tespiti", "Sinyal puanında rejim uyumu (taşınır) · HMM/rejim Actor", "N4-04 · REG"],
            ["Haber Bağlamı / Politika", "WAIT / HALTED kapıları", "N4-09"],
            ["Strateji Motoru", "S01–S21 Nautilus Strategy'leri", "N4"],
            ["Sinyal Puanlama", "Sinyal puanı (0–100) + koordinatör strateji puanı", "N4-04 · ORCH"],
            ["Watchlist / Aday Coinler", "Stratejinin evrenden seçtiği coinler", "N4-01"],
            ["Karar Motoru (Orkestratör)", "Olay akışı + Koordinatör Actor (Quant Orkestratör sonra)", "N4-04 · ORCH"],
            ["Strateji Versiyonları", "Sürüm geçmişi (tuner)", "N5-05 · RES-007"],
            ["Kontrollü Aktivasyon", "'Canlıya al' onay akışı; LIVE kilit açma", "N5-05 · LIVE"],
            ["Risk Motoru", "N-Risk + Nautilus RiskEngine", "N3"],
            ["Risk Veto / Bekleme", "Günlük kayıp, azaltılmış mod, düşüş kilidi", "N3-03"],
            ["Zorunlu Risk Kapıları", "Giriş korumaları + tasfiye tamponu + limitler", "N3-05/07"],
            ["Yürütme Ajanı", "BinanceFuturesExecutionClient (DEMO; LIVE kilitli)", "N2"],
            ["Açık Pozisyon Takibi", "OUO stop/hedef + takip eden stop", "N2-02 · N3-04"],
            ["Çıkış & Mutabakat", "Nautilus başlangıç + sürekli mutabakat", "N2-04"],
            ["İşlem Defteri (Ortak)", "N-Defter (dolum, komisyon, funding)", "N2-07"],
            ["Manuel Teyit / Add Trade", "Operatör onayı modu + elle işlem", "N2-09"],
            ["Local / Cloud Router", "Yerel ≲30 dk / GitHub Actions ayrımı", "N5-04 · INFRA-001"],
            ["Bilimsel Doğrulama", "7 güven kapısı (gates.py) + VAL", "N5-03 · VAL"],
            ["Raporlama Ajanı", "Günlük e-posta raporu", "N7-02"]]
    s.append(T(rows, [0.28, 0.5, 0.22]))
    return s


def s8():
    s = H1("8. Veri tasarımı")
    s += [P("8.1 Açılış hızı (kullanıcı sorusu, 25.12.2026)", "h2")]
    s += B(["Bekleme yalnız <b>açılışta bir kez</b> yaşanır; akışlar sonra sürekli açıktır. Evrene sonradan giren coin tek başına anında abone olur.",
            "Nautilus her akışa ayrı mesaj gönderdiği için ilk çözüm sn'de 1 coin (~100 sn) idi. <b>ws_batch</b> yamasıyla akışlar ≤100'lük "
            "toplu mesajla, bağlantı başına sn'de ≤4 mesajla açılır: 100 coin × 7 akış ≈ 2–3 sn. Yalnız sabit Nautilus sürümünde "
            "uygulanır; değilse güvenli yavaş tempoya düşer.",
            "Isınma (geçmiş mum) REST ağırlığına bağlı: 499 mum = ağırlık 2, sn'de 8 istek → 300 istek ~40 sn. Bir coinin stratejisi "
            "yalnız kendi ısınması bitince karar verir; canlı akış ısınmayı beklemez.",
            "Dakikalık strateji (S11 lead-lag, 1m): ısınma ihtiyacı kısa (dakikalar); 1m akışı açılışta aynı toplu abonelikle gelir."])
    s += [P("8.2 Akışlar ve zaman dilimleri", "h2"),
          T([["Akış", "Kaynak", "Kullanan", "Not"],
             ["15m / 1h / 4h mum", "Binance kline (EXTERNAL)", "S01–S21", "N1'de açık"],
             ["30m / 2h mum", "Nautilus iç birleştirme (15m→30m, 1h→2h) ya da Binance kline", "stratejilerin seçilebilir zaman dilimleri", "N4-01'de karar (ölçümle)"],
             ["1m mum", "Binance kline (EXTERNAL), S11 evreni", "S11", "N4-06; +100 akış, yük ölçülür"],
             ["bookTicker", "WS public", "spread, giriş kalitesi, bayatlık", "N1"],
             ["aggTrade", "WS market", "mutabakat, CVD/delta, order flow", "N1"],
             ["mark + index + funding", "WS markPrice@1s", "stop tetiği, baz, S08", "N1"],
             ["defter (20 seviye, 500 ms)", "WS depth20", "defter özellikleri (OBI)", "N1 (kullanıcı kararı)"],
             ["likidasyon", "WS !forceOrder@arr (ayrı bağlantı)", "NEWS-004, ALPHA-003", "N1 (kullanıcı kararı)"],
             ["funding geçmişi, OI", "REST (5–30 dk)", "S08, ALPHA-003", "N1-07"]], [0.2, 0.3, 0.27, 0.23])]
    s += [P("8.3 Kalite ve ölçüm (MQTP DATA-001/007/009/012 karşılıkları)", "h2")]
    s += B(["Mum boşluğu → otomatik geri doldurma; tekrar/sıra dışı; aggTrade kimlik boşluğu (kaçan işlem); mum hacmi == aggTrade toplamı "
            "mutabakatı (birebir, kabul ≥ %99,9); bayatlık (mark 5 sn, quote 30 sn, defter 10 sn; neden SYMBOL/CONNECTION/LOCAL).",
            "Gecikme: mum kapanışı→karar (P95 < 3 sn), paket→karar (P95 < 1 sn), Binance kapanış mesajı gecikmesi ayrı (bilgi), "
            "olay döngüsü P95 < 500 ms; saat farkı NTP orta noktasıyla düzeltilir.",
            "Rapor: <font name='DVM'>python -m nmemobot n1-rapor --saat 24</font> → kabul tablosu; veri yoksa 'VERİ YOK', geçti sayılmaz."])
    s += [P("8.4 Defter ve likidasyon kullanan stratejiler için güvenli tasarım", "h2")]
    s += [BOX("<b>Sorun:</b> canlıda defter dengesizliği ve likidasyon var; ama geçmişte (backtest) bu veriler Binance arşivinde birebir yok "
              "(bookDepth farklı biçim, likidasyon arşivi yok). Yanlış tasarımda strateji canlıda başka, backtest'te başka davranır ya da "
              "eksik veride sıfır varsayar. <b>Çözüm: Özellik Deposu sözleşmesi (ALPHA-001'in temeli, N1'den başlar).</b>")]
    s += B(["<b>Kayıt:</b> ham defter/tik kaydedilmez (kullanıcı kararı). Her mum kapanışında aynı Actor kodu özet özellikleri yazar: "
            "orta fiyat, spread, 10/25 bps bant alış/satış miktarı, dengesizlik, kapsam bayrağı; likidasyon olayları (snapshot_1s). "
            "Günde birkaç MB; C:'de sıcak, H: yedek (yeri doldurulamaz veri).",
            "<b>Özellik kimliği:</b> her özelliğin adı, sürümü, kaynağı (LIVE_RECORDED / ARCHIVE / DERIVED), <b>available_since</b> "
            "(ilk kayıt tarihi) ve kapsam kuralı vardır (feature_registry.json).",
            "<b>Strateji beyanı:</b> her Strategy hangi özellikleri istediğini beyan eder (requires). Backtest ancak tüm gereken özelliklerin "
            "kayıtlı olduğu tarih aralığında koşar; dışında sonuç <b>UNRATED (FEATURE_HISTORY_MISSING)</b>.",
            "<b>Canlı/backtest aynı yol:</b> canlıda özellik Actor'den, backtest'te kayıttan (katalog) okunur; hesap kodu tek. Eşlik testi "
            "(N4-03) canlı kayıt ile backtest okumasını karşılaştırır.",
            "<b>Eksik/bayat özellik:</b> canlıda özellik yoksa, bayatsa ya da kapsamı yetersizse sinyal yok (FEATURE_MISSING), sıfır varsayılmaz.",
            "<b>Olgunluk kapısı:</b> defter/likidasyon kullanan bir strateji, özellik geçmişi en az VAL kapılarının istediği örneklemi "
            "(varsayılan ≥ 60 gün kayıt) doldurana kadar yalnız gölgede çalışır; sonra VAL → kullanıcı onayı.",
            "<b>Arşiv tamamlayıcı:</b> Binance bookDepth (günlük, yüzde bantlı) ve aggTrades arşivi DERIVED özellikler için ayrı sürüm olarak "
            "değerlendirilir (ALPHA-003); canlı özellikle karıştırılmaz."])
    return s


def s9():
    s = H1("9. Canlıya (LIVE) hazırlık — baştan tasarım")
    s += [P("Bot bugün yalnız Demo'da çalışır; ama mimari mainnet'e geçişte kod değişikliği gerektirmeyecek biçimde kurulur. "
            "Geçiş bir <b>yapılandırma + onay</b> olayıdır, yeniden yazım değil.")]
    s += [T([["Konu", "Bugün (Demo)", "LIVE'da", "Hazırlık nerede"],
             ["Ortam ayrımı", "data_environment (MAINNET/DEMO), exec_environment = DEMO kilitli (ayar + kod)", "exec_environment = LIVE yalnız kilit açma prosedürüyle", "N0 (var) → LIVE-004"],
             ["Anahtar", "DPAPI, yalnız DEMO kaydı", "Ayrı LIVE kaydı, ayrı entropi; yalnız işlem izni, para çekme izni KAPALI", "LIVE-001"],
             ["Emir hassasiyeti", "K1: mainnet veri, Demo emir; filtre farkı ölçülür", "Veri ve emir aynı ortam (mainnet); filtre tek kaynak", "N1-06 → N2"],
             ["Sermaye", "Demo bakiyesi", "Canary: kullanıcının belirlediği tavan (ör. toplam ≤ X USDT), işlem başı marjin ayarlanabilir", "LIVE-004"],
             ["Risk", "N-Risk + RiskEngine", "Aynı + canlıya özel daha sıkı başlangıç (canary); gevşetme yok", "N3 → LIVE"],
             ["Mutabakat", "Başlangıç + sürekli (Nautilus)", "Aynı + emir/pozisyon farkında otomatik HALTED + uyarı", "N2 → LIVE-005"],
             ["Kill switch / rollback", "UI + Telegram", "Aynı + otomatik tetik (drawdown, veri kesintisi, mutabakat hatası)", "N2/N3/N7 → LIVE-005"],
             ["İzleme", "N1 metrikleri, günlük rapor", "Gerçek zamanlı performans/risk/emir takibi + günlük kapanış raporu", "N7 → LIVE-005"],
             ["Kayıt", "N-Defter (Demo)", "Ayrı LIVE defteri; Demo ve LIVE karışmaz; vergi/dışa aktarım", "N2-07 → LIVE"]],
            [0.15, 0.27, 0.36, 0.22])]
    s += [P("9.1 Mainnet kilit açma prosedürü (LIVE-004'te uygulanır, şimdiden kodlanır)", "h2")]
    s += B(["1) Ön koşul: ilgili stratejiler VAL kapılarını geçti (OOS, PBO, DSR, maliyetli), en az N gün Demo + gölge kayıt, kullanıcı onayı (yazılı).",
            "2) config.local.yaml'da <font name='DVM'>live.enabled: true</font> + sermaye tavanı + izinli strateji listesi.",
            "3) Yerelde LIVE anahtarı girişi (DPAPI, ayrı kayıt). Anahtar sohbete/repoya/UI'ya gelmez.",
            "4) UI'da yerel (127.0.0.1) iki adımlı onay: tavan + strateji listesi + 'CANLI' yazımı; uzaktan (Tailscale) açılamaz.",
            "5) Bot açılışta tüm koşulları doğrular; biri eksikse DEMO'da kalır ve nedeni yazar (fail-closed).",
            "6) Canary süresince tavan aşılamaz; tavan artışı ayrı onay. Her an tek komutla Demo'ya dönüş (rollback)."])
    s += [P("9.2 Erken canlı yolu: strateji başına hazırlık (kullanıcı kararı, 25.12.2026)", "h2"),
          BOX("Canlıya geçiş bütün quant fazlarının bitmesine bağlı <b>değildir</b>. Her strateji kendi başına canary adayı olur: "
              "<b>temel fazlar N0–N8 (MS-N1) + RES-001/002 kayıt + VAL kapıları (aşağıdaki olgunluk eşikleri) + gerçekçi maliyet ölçümü "
              "(N2-10, EXEC-001/002)</b> tamamsa LIVE-004 canary'ye girer. REG, PROB, RISK, ALPHA, STAT, PORT, ML, NEWS, ORCH, AUTO canary "
              "sürerken gölgede devam eder ve kendi kapılarından geçtikçe canlı stratejilere eklenir. Değişmez kurallar aynen: gölge önce, "
              "kullanıcı onayı, sermaye tavanı, gevşetme yok.")]
    s += [P("9.3 Olgunluk eşikleri (VAL kapısı ve LIVE-001 ön koşulu; strateji başına)", "h2"),
          T([["Ölçüt", "Eşik"],
             ["Örneklem", "Maliyetler dahil en az 100 OOS işlem ya da en az 3 aylık OOS dönemi — OOS, Binance arşivinin hiç "
              "kullanılmamış geçmiş dönemidir (takvimde bekleme değil)"],
             ["Aşırı uyum", "Deflated Sharpe (DSR) ≥ 0,95 · PBO ≤ 0,2 · komşu parametrelerde kararlılık (VAL-006)"],
             ["Getiri", "Maliyetli (komisyon, funding, kayma) kâr faktörü ≥ 1,2"],
             ["Risk", "En büyük düşüş, risk limitlerinin (günlük %1,5, düşüş kilidi %6) içinde; kuyruk kaybı raporlu"],
             ["Tutarlılık", "Demo sonuçları backtest ile tutarlı; fark N4-03/N2-10 ile açıklanmış"],
             ["Süreç", "Gölge/Demo kaydı tamam, karar kaydı eksiksiz, kullanıcının yazılı onayı"]], [0.2, 0.8]),
          P("Eşikler N_TASK_REGISTER.json 'live_gates' alanında tutulur; değişikliği yalnız kullanıcı yapar ve gevşetme gerekçesiyle kaydedilir.", "small")]
    return s


def s10():
    s = H1("10. Faz haritası ve bağımlılıklar")
    s += [T([["Grup", "Fazlar", "Bağımlılık / not"],
             ["Temel bot", "N0 Kurulum ✔ · N1 Veri · N2 Yürütme · N3 Risk · N4 Stratejiler · N5 Backtest/optimizasyon · N7 Bildirim/rapor · N8 Kabul", "Sıralı; her faz kapısı hedef PC'de gerçek veriyle"],
             ["UI", "N6 UI-V2 bağlama", "N2 bitince başlar, N3–N8 ile paralel; RES/REP'e bağlı ekranlar o fazlar bitince"],
             ["Kilometre taşı", "MS-N1: N-Memobot eski botun yerini aldı", "N8 + kullanıcı onayı; quant fazları bundan sonra"],
             ["Quant temel", "RES → VAL", "Her quant fazının ön koşulu (kayıt, deney altyapısı, doğrulama kapıları)"],
             ["Quant katmanlar", "VOL · REG · PROB · RISK · ALPHA · STAT · PORT · ML · NEWS · EXEC", "VAL sonrası; aynı anda en çok 2 faz (kaynak + 'tek değişiklik' kuralı)"],
             ["Birleştirme", "ORCH", "PROB, REG, ALPHA, NEWS, VOL çıktıları gölgede hazır olunca"],
             ["Otonom", "AUTO", "VAL + RES + ORCH; emir yetkisi yok"],
             ["Destek (sürekli)", "INFRA · REP", "Görevleri ilgili fazlarla birlikte"],
             ["Canlı (erken yol)", "LIVE-001…004 strateji başına", "MS-N1 + RES-001/002 + VAL kapıları (§9.3) + maliyet ölçümü; diğer quant fazları canary sırasında gölgede"],
             ["Canlı (tam)", "LIVE-005/006", "Olgunlaşan katmanlar eklendikçe; kontrollü üretim"],
             ["Düzen", "N9 Dosya düzeni", "İlk canary'den önce kapanır (canlı kod düzenli repoda koşar); ara temizlikler her faz sonunda"]],
            [0.15, 0.5, 0.35])]
    s += [P("Sıra: N1 → N2 → N3 → N4 (S20) → N5 → N7 → N8 Demo koşusu (arka planda) ∥ S20 VAL ∥ sonraki işler → <b>MS-N1</b> → RES-001/002 → VAL → N9 → <b>LIVE canary (strateji başına, "
            "§9.2)</b>; canary ile paralel ve gölgede: VOL ∥ REG → PROB ∥ RISK → ALPHA → STAT ∥ EXEC → PORT → ML → NEWS → ORCH → AUTO; "
            "olgunlaşan katmanlar canlı stratejilere tek tek eklenir. N6 N2'den sonra paralel.")]
    return s


def phase_table(rows):
    return T([["Görev", "İş", "Tür", "MQTP"]] + rows, [0.1, 0.62, 0.11, 0.17])


def s11():
    s = H1("11. Temel fazlar N0–N8")
    s += [P("N0 — Kurulum ve iskelet: <b>KAPANDI (24.12.2026)</b>", "h2"),
          phase_table([["N0-01", "Repo, dal düzeni, .gitignore, README, kayıtlar, devir notu, alt ajanlar", "YENİ", "—"],
                       ["N0-02", "Python 3.12 venv, hash'li kilit (Win/Linux), kurulum betiği", "YENİ", "INFRA-004"],
                       ["N0-03", "Ayar sistemi (config.yaml + config.local.yaml), mainnet kilidi, emirsiz TradingNode", "YENİ", "INFRA-001"],
                       ["N0-04", "DPAPI anahtar deposu (yalnız DEMO), --pano girişi", "TAŞI", "INFRA-005"],
                       ["N0-05", "CI Linux + Windows (public repo)", "TAŞI", "INFRA-004"],
                       ["N0-06", "Bekçi: main izleme, temiz kapanış, geri alma, çift bekçi kilidi, otomatik başlatma", "TAŞI", "INFRA-005"],
                       ["N0-07", "Günlük döndürme + H: yedeği", "HAZIR", "INFRA-005"]])]
    s += [P("N1 — Veri: YAZILDI (n1-veri), 24 saat kabul bekliyor", "h2"),
          phase_table([["N1-01", "Tüm USD-M instrument'ları (dinamik evren + dış pozisyon görünürlüğü)", "HAZIR", "DATA-003"],
                       ["N1-02", "15m/1h/4h mum, bookTicker, aggTrade, mark+funding+index, defter 20@500ms; ws_batch toplu abonelik", "HAZIR+YENİ", "DATA-001/003/010"],
                       ["N1-03", "İlk 100 evren (histerezis, arşiv, pozisyonlu coin tutulur)", "TAŞI", "DATA-003"],
                       ["N1-04", "Isınma (499 mum, ağırlık 2, sn'de 8)", "HAZIR", "DATA-008"],
                       ["N1-05", "Binance Public Data (SHA-256) → ParquetDataCatalog (G:)", "TAŞI+YENİ", "DATA-004/006"],
                       ["N1-06", "K1: mainnet vs Demo mark farkı + filtre karşılaştırması", "YENİ", "—"],
                       ["N1-07", "Funding geçmişi + OI + baz; likidasyon akışı", "TAŞI+YENİ", "DATA-009/010"],
                       ["N1-08", "Kalite: boşluk/geri doldurma, tekrar, aggTrade kimlik boşluğu, mutabakat, bayatlık, saat farkı", "YENİ", "DATA-007/008/012"],
                       ["N1-09", "Ölçüm + n1-rapor (kabul tablosu)", "TAŞI", "DATA-001/012"]]),
          P("Kabul: 24 saat, 100 coin; kapanış→karar P95 < 3 sn; paket→karar P95 < 1 sn; çözülmemiş mum boşluğu 0; mum-aggTrade mutabakatı "
            "≥ %99,9; olay döngüsü P95 < 500 ms; canlı RAM ≤ 4 GB; eski DATA-001 raporuyla karşılaştırma N_DEVAM.md'de. "
            "HAZIR sayılan MQTP işleri: DATA-002 (benchmark → Nautilus kararı), DATA-005 (mum türetme → Nautilus aggregation), "
            "DATA-006 (katman → katalog), DATA-008 (reconnect/backoff → Nautilus; N8-02'de kesinti testiyle doğrulanır), DATA-011 (EventBus → MessageBus).", "small")]
    s += [P("N2 — Yürütme ve mutabakat (Binance Demo)", "h2"),
          phase_table([["N2-01", "Exec DEMO; ISOLATED + 3x sembol başı (futures_leverages/margin_types); K1 filtre farkında emir hassasiyeti Demo'ya göre", "HAZIR+YENİ", "LIVE-003"],
                       ["N2-02", "Market giriş + reduce-only STOP_MARKET (MARK_PRICE, Algo API) + hedef (reduce-only TAKE_PROFIT) birbirini iptal eden çift "
                        "(eski bottaki OCO stop/hedef; Nautilus OUO bağlı emirler); Demo'da doğrulama", "HAZIR", "EXEC-005"],
                       ["N2-03", "ROUND_TRIP bağlantı testi (kullanıcı onayıyla, en küçük miktar, 3/3)", "TAŞI", "LIVE-003"],
                       ["N2-04", "Başlangıç mutabakatı senaryoları (açık pozisyon + stop ile 5 yeniden başlatma, yinelenen emir yok); bekçi 'güvenli an' kontrolü", "HAZIR+YENİ", "EXEC-005"],
                       ["N2-05", "Dış pozisyon politikası: göster, dokunma, yeni girişi engelle (INITUSDT bulgusu)", "YENİ", "—"],
                       ["N2-06", "Kill switch (HALTED) + elle kapatma uç noktası + otomatik tetikler", "HAZIR", "LIVE-005"],
                       ["N2-07", "N-Defter: dolum, komisyon, funding → işlem döngüsü (UI, rapor, LIVE ayrımı)", "YENİ", "EXEC-001/002"],
                       ["N2-08", "Kısmi dolum, idempotency, kesinti senaryoları (EXEC-005 kalan)", "HAZIR+test", "EXEC-005"],
                       ["N2-10", "Demo doluş gerçekçiliği: her Demo doluşu, aynı andaki mainnet defterine (K1 akışı) göre 'gerçekte ne kadar "
                        "kayardı' diye ölçülür; strateji başına kayma dağılımı backtest maliyet modeline girer", "YENİ", "EXEC-001/002"],
                       ["N2-09", "Manuel Teyit / Add Trade (eski USER_PRIORITY adımı): ayarla açılan 'operatör onayı' modu (sinyal emre "
                        "dönüşmeden UI/Telegram onayı) + elle işlem ekleme; her ikisi de Risk'ten geçer", "TAŞI", "—"]]),
          P("Kabul: ROUND_TRIP 3/3, stop Binance'te doğrulanmış; 5 yeniden başlatmada pozisyon+stop doğru, yinelenen emir yok; kill switch "
            "yeni girişi anında durdurur, stop yerinde kalır.", "small")]
    s += [P("N3 — Risk (kullanıcının gerçek ayar JSON'larıyla)", "h2"),
          phase_table([["N3-01", "Boyutlandırma %0,25 risk (stop mesafesinden) + ayarlanabilir işlem başı marjin (~200 USDT, 3x)", "TAŞI", "VOL-001"],
                       ["N3-02", "Slot ve maruziyet: ≤ 2 pozisyon, sembol başı 1, toplam ayrılmış %0,5, brüt ≤ 1× sermaye", "TAŞI", "RISK-005 (temel)"],
                       ["N3-03", "Günlük kayıp %1,5 (İstanbul günü), %3 azaltılmış mod (%2 altında çıkış), %6 düşüş kilidi (elle)", "TAŞI", "RISK-007 (temel)"],
                       ["N3-04", "Takip eden stop: 0,5R, ATR14 × 0,75, 15m yönetim", "TAŞI", "EXEC-004 (temel)"],
                       ["N3-05", "Giriş korumaları (kullanıcının son ayarı)", "TAŞI", "—"],
                       ["N3-06", "RiskEngine sınırları (emir hızı, emir başı notional, REDUCING)", "HAZIR", "—"],
                       ["N3-07", "Tasfiye fiyatı tamponu (risk_agent/sizing.liquidation_price, Binance kademeleri)", "TAŞI", "RISK-006 (temel)"]]),
          P("Girdi: data\\risk_limits.json, entry_guards.json, strategy_settings.json, coordinator_policy.json (kullanıcıdan, N3 öncesi). "
            "Kabul: eski risk_agent testlerinin karşılıkları geçer; backtest senaryolarında günlük kayıp/düşüş kilidi doğru anda tetiklenir.", "small")]
    s += [P("N4 — Stratejiler", "h2"),
          phase_table([["N4-01", "Ortak strateji tabanı: ayar, sinyal kaydı, özellik beyanı (requires), risk/koordinatör çağrısı; 30m/2h kaynağı", "YENİ", "ORCH-001"],
                       ["N4-02", "S20 Supertrend (ATR 10 × 3) — ilk strateji", "TAŞI", "—"],
                       ["N4-03", "Eşlik testi aracı (eski vs yeni sinyal; zaman, yön, stop) + canlı/backtest özellik eşliği", "YENİ", "VAL-008"],
                       ["N4-04", "Koordinatör Actor (HOLD_EXISTING, puan farkı 10, sinyal yaşı ≤ 120 sn, sıralama 1,5 sn) + sinyal puanı", "TAŞI", "ORCH-001"],
                       ["N4-05", "Çekirdek S01–S10 (gruplar hâlinde)", "TAŞI", "AUD-003"],
                       ["N4-06", "Araştırma S11–S21; S11 için 1m akış (yük ölçümüyle); S17/S19 çok bacaklı STAT ile", "TAŞI", "STAT-001"],
                       ["N4-07", "Strateji filtreleri (optfilters 16 filtre, varsayılan OFF)", "TAŞI", "—"],
                       ["N4-08", "Puan ailesi eksikleri (S06, S11, S17–S21) — ORCH-002 bulgusu", "GELİŞTİR", "ORCH-002"],
                       ["N4-09", "Haber kapısı EVENT_GATED_V1 karar zincirine (takvim WAIT, fiyat teyitli yön sınırı, HALTED) — mevcut kural, "
                        "yeni özellik değil; resmî kaynaklar Haber Actor'ünde. FinBERT ve haber faktörleri gölgede kalır (NEWS fazı)", "TAŞI", "NEWS-005 (temel)"]]),
          P("Kabul (N4 faz kapısı, MS-N1 için): S20 eşlik testi ≥ %99 ve Demo'da tam bir işlem döngüsü. S01–S21'in kalanı MS-N1 sonrası "
            "gruplar hâlinde eklenir; her strateji kendi eşlik testi (≥ %99, farklar açıklanmış) geçmeden Demo'da işlem açmaz.", "small")]
    s += [P("N5 — Backtest ve optimizasyon", "h2"),
          phase_table([["N5-01", "BacktestNode + katalog + maliyet modeli (taker %0,05, funding, kayma ≤ 10 bps) + instrument'lar kataloğa", "HAZIR", "VAL-007"],
                       ["N5-02", "Backtest'te giriş korumaları her zaman kapalı (eski hata)", "TAŞI", "—"],
                       ["N5-03", "Optuna + kabul kapıları (gates.py, 7 güven kapısı)", "TAŞI", "AUTO-003"],
                       ["N5-04", "GitHub Actions bulut backtest, şifreli sonuç, bot otomatik çeker", "TAŞI", "INFRA-001"],
                       ["N5-05", "Sürüm geçmişi ve 'canlıya al' onay akışı (tuner)", "TAŞI", "RES-007"],
                       ["N5-06", "Hayatta kalma yanlılığı: evren arşivi (universe_archive) ile tarihsel üyelik", "YENİ", "VAL-008"]]),
          P("Kabul: aynı dönemde eski motorla karşılaştırma, farklar açıklanmış; tek strateji 1 yıl backtest hedef PC'de ≲ 30 dk.", "small")]
    s += [P("N7 — Bildirim ve rapor", "h2"),
          phase_table([["N7-01", "Telegram: korumasız pozisyon, kill switch, düşüş kilidi, veri kesintisi, günlük özet (yeniden bağlantı)", "TAŞI", "REP-005"],
                       ["N7-02", "Günlük e-posta raporu (Nautilus defteri + N1 metrikleri + bulut optimizasyon özeti)", "TAŞI", "REP-003"],
                       ["N7-03", "ChatGPT günlük yorum şablonu", "TAŞI", "—"],
                       ["N7-04", "Bot yanıt vermiyor uyarısı: canlı süreç X dakika (ayar) sağlık dosyası yazmazsa ya da bekçi yeniden "
                        "başlatamazsa telefona Telegram uyarısı (açık pozisyon ve stop durumuyla); koruyucu stoplar Binance'te durur", "YENİ", "INFRA-005"]]),
          P("Kabul: test uyarısı telefona ulaşır; günlük rapor 3 gün üst üste doğru gönderilir.", "small")]
    s += [P("N8 — Kabul ve geçiş", "h2"),
          phase_table([["N8-01", "7 gün kesintisiz Demo (bekçi + otomatik başlatma dahil)", "YENİ", "LIVE-002"],
                       ["N8-02", "Kesinti testleri: internet kopması, PC yeniden başlatma, Binance bakımı", "TAŞI", "DATA-008/012"],
                       ["N8-03", "Kapanış raporu: veri, emir, risk, UI metrikleri; eski botla karşılaştırma", "YENİ", "—"],
                       ["N8-04", "Eski botun kalıntılarının kapatılması (eski repo N9'da arşiv)", "YENİ", "—"]]),
          P("Kabul: kesintisiz Demo koşusunda korumasız pozisyon 0, mutabakat hatası 0, N1 veri kabulü korunuyor → kullanıcı onayı → MS-N1. "
            "Koşu arka planda sürer; bu sırada sonraki işler görev dallarında devam eder, koşu yalnız canary'yi bekletir.", "small")]
    return s


def s12():
    s = H1("12. N6 — UI-V2 bağlama (ui-v2 @ fde4a57)")
    s += [P("UI-V2 tasarımı ve büyük kısmının eski bota bağlanması ui-v2 dalında bitti (UIV2_PLAN.md: 17 tamamlanmış madde; Orca Investment "
            "tarzı, hisse botunun v6 UXF tasarımından). <b>Bağlanmamış olan şey N-Memobot arka ucu</b>: ekranlar eski "
            "<font name='DVM'>/api/*</font> uçlarını bekliyor. N6 ön yüzü aynen taşır ve aynı uç adları/JSON şekilleriyle Nautilus "
            "Cache/Portfolio + N-Defter + N1 metriklerinden beslenen yeni API köprüsünü yazar; ön yüz değişikliği en azda kalır.")]
    s += [T([["Görev", "Ekran / iş", "UIV2 durumu (eski bot)", "N-Memobot veri kaynağı", "Bağımlılık"],
             ["UI-01", "API köprüsü Actor + HTTP 127.0.0.1:8787 (okuma uçları)", "—", "Cache, Portfolio, N-Defter, feed.json, metrikler", "N2"],
             ["UI-02", "v2.html → '/' ; örnek veri fonksiyonları korunur, gerçek paralel fonksiyonlar", "rota /v2", "—", "UI-01"],
             ["UI-03", "Ana Sayfa, Takvim, İşlemler, İşlem detayı (mum + karar kaydı)", "BİTTİ (1–5, 8–9)", "/api/trades, /candles, /decision", "N2-07"],
             ["UI-04", "Performans 7 alt sayfa", "BİTTİ (10–11)", "N-Defter", "N2-07"],
             ["UI-05", "Risk ekranı + kilit açma (yalnız yerel)", "BİTTİ (7)", "N-Risk, /api/risk/panel", "N3"],
             ["UI-06", "Kontrol / Sistem odası: 22 düğüm, olay akışı, acil kontroller", "BİTTİ (14)", "Nautilus bileşen durumları, feed.json, k1.json, /api/health", "N2/N3"],
             ["UI-07", "Stratejiler: aktif/pasif, ayar, güven skoru, ayar geçmişi", "BİTTİ (13, 17)", "N4 strateji kayıtları", "N4"],
             ["UI-08", "Backtest dashboard + manuel + Rapor merkezi", "BİTTİ (12)", "N5, N7", "N5/N7"],
             ["UI-09", "Ayarlar: Protection, Connections (maskeli), Kill Switch, Demo anahtar girişi", "BİTTİ (15)", "N-Risk, secret_store", "N3"],
             ["UI-10", "Uzaktan erişim (Tailscale izinli hesap), iPhone düzeni", "var", "—", "UI-01"],
             ["UI-11", "Veri ekranı: evren, abonelik, kalite, K1, defter/likidasyon özellikleri (YENİ)", "—", "N1 çıktıları", "N1"],
             ["UI-12", "Bildirimler zengin sürüm (onay adayları, drift)", "temel BİTTİ (16)", "REP-005", "REP"],
             ["UI-13", "İstatistik Kütüphanesi (35 model durum paneli)", "bekliyor", "RES-001/002/008", "RES"],
             ["UI-14", "Quant Lab (champion–challenger, model registry)", "bekliyor (statik mi gerçek mi: kullanıcı kararı)", "RES + REP-001/002", "RES/REP"],
             ["UI-15", "Ayarlar: Backup / Appearance / Sistem tercihleri", "onay bekliyor", "—", "kullanıcı kapsamı"],
             ["UI-16", "LIVE ekranları: canary tavanı, LIVE/DEMO ayrımı, iki adımlı yerel onay", "—", "§9", "LIVE"],
             ["UI-17", "Ana Sayfa alt sayfaları: Equity &amp; Edge, Seasonality, Fees, Timing", "prototipte ÖRNEK", "N-Defter (komisyon/funding dahil)", "N2-07"],
             ["UI-18", "Üst çubuk: Set 1R, Senkronize, $/R, Ara (⌘K), bot bağlantı ve bilgisayar kullanımı (CPU/RAM/GPU/disk) noktaları", "kısmen ÖRNEK", "API köprüsü, psutil, nvidia-smi", "UI-01"],
             ["UI-19", "Öğe envanteri + her öğenin otomatik testi (aşağıdaki 'çalışmayan öğe yok' kuralı)", "—", "ui_inventory.json + Playwright", "her UI görevi"]],
            [0.07, 0.31, 0.17, 0.27, 0.18])]
    s += [P("12.1 Son aşama kuralı: çalışmayan öğe yok (kullanıcı şartı, 25.12.2026)", "h2"),
          BOX("Prototipteki (Memobot UI-V2 Prototip artifact'ı = ui/v2.html) <b>her ekran, sekme, buton, filtre, grafik ve gösterge</b> "
              "ui_inventory.json'da tek satırdır ve üç durumdan birindedir: <b>GERÇEK</b> (gerçek uca bağlı ve testli) · <b>BEKLİYOR</b> "
              "(arkasındaki faz yazılı; ekranda dürüstçe 'bu özellik X fazında' yazar, sahte değer göstermez) · <b>KALDIRILDI</b> (gerekçesi "
              "yazılı; kullanıcı onayıyla). MS-N1'de temel ekranlarda (Ana Sayfa ve alt sayfaları, Takvim, İşlemler, Performans, Risk, "
              "Kontrol, Stratejiler, Backtest/Rapor, Ayarlar, üst çubuk) BEKLİYOR kalamaz; <b>LIVE öncesi son kontrolde envanterde tek bir "
              "BEKLİYOR ya da ÖRNEK kalmaz</b> ve 'ÖRNEK VERİ' şeridi kaldırılır. Her UI görevinin kabulü: Playwright envanterdeki her "
              "öğeye tıklar/doldurur; her buton gerçek bir istek ya da görünür bir değişiklik üretmeli (ölü buton = test kırmızı), sıfır "
              "sayfa hatası, çevrimdışı senaryoda her öğe 'VERİ YOK/UNKNOWN' gösterir."),
          P("Prototipteki ekranlar ve bağlanacakları faz: Ana Sayfa + Equity &amp; Edge, Seasonality, Fees, Timing (N2-07) · Takvim, İşlemler "
            "(N2-07) · Haberler (N4-09; makro takvim tablosu NEWS) · Performans 7 alt sayfa (N2-07; AI Insights istatistik şablonları) · "
            "Quant Lab: Genel Bakış, Faktörler, Optimizasyon, Doğrulama, Öğrenme, Model Registry (N5 + RES/VAL/ALPHA/ML/REP) · Stratejiler "
            "Temel/Teknik (N4) · İstatistik Kütüphanesi (RES) · Backtest Dashboard, Manuel, Otomatik, Rapor Merkezi (N5, N7; Otomatik = "
            "N5-03/04 + AUTO) · Risk (N3) · Kontrol (N2/N3, UI-06) · Bildirimler (N7 + REP-005) · Ayarlar (N3, UI-09/15) · üst çubuk (UI-18).", "small"),
          P("Kurallar (UIV2_PLAN): örnek veri 'ÖRNEK'; veri yoksa '—'/'VERİ YOK'/'UNKNOWN'; yazma uçları onay adımlı; durdurma anahtarı UI "
            "tarafından asla doldurulmaz; her değişiklik node --check + Playwright (1360 px + 390 px, çevrimiçi + çevrimdışı); ui-v2 dalına "
            "test edilen her panel doğrudan, main'e yalnız 'pushla'. Kabul: uçlar node'u yavaşlatmıyor (P95 etkisi ölçülür), sıfır sayfa "
            "hatası, sıfır yatay taşma, anahtar hiçbir GET ucundan okunamıyor, telefonla pozisyon kapatma + kill switch çalışıyor.", "small")]
    return s


QUANT = [
    ("RES", "Quant Research Laboratory", "Model arayüzü + merkezi envanter, sürümlü girdi/çıktı kayıtları, champion–challenger, gölge kararlar, "
     "A/B, rollback. Nautilus'ta: gölge stratejiler emir göndermeyen ayrı Strategy/Actor örnekleri (sinyal kaydı); statlib SM01–SM35 "
     "taşınır, motor OFF/OBSERVE/SHADOW kuralı aynen; 'doğrudan çağrı' teknik borcu (S17/S19, optfilters) kayda bağlanır.",
     "Polars/DuckDB (DEĞERLENDİR), MLflow (ALMA)", "35 model kayıtlı, sürümlü; aynı veri/koşulda A/B koşturulabiliyor; araştırma paneli + otomatik rapor"),
    ("VAL", "İstatistiksel doğrulama", "IS/Validation/dokunulmamış OOS; rolling/anchored walk-forward; purged K-fold, embargo, CPCV; PBO, DSR, PSR, çoklu hipotez; "
     "Monte Carlo + block bootstrap; parametre hassasiyeti; maliyetler (N5 modeli); look-ahead/survivorship/leakage + canlı/backtest tutarlılığı. "
     "Nautilus BacktestNode toplu koşu; ağır taramalar bulutta. proof.py'deki mükerrer MC/DSR tek koda iner (SM25/SM31).",
     "SciPy, Optuna (AL); purged-cv, VectorBT (DEĞERLENDİR)", "Her strateji için doğrulama raporu; §9.3 olgunluk eşikleri (≥100 OOS işlem ya da 3 ay, DSR ≥ 0,95, PBO ≤ 0,2, maliyetli PF ≥ 1,2, düşüş limit içinde, Demo/backtest tutarlı) canary'nin zorunlu ön koşulu"),
    ("VOL", "Volatilite ve pozisyon boyutlandırma", "Mevcut boyut referansı sabit (VOL-001 = N3-01); ATR, EWMA, GARCH/EGARCH/GJR; volatilite hedefleme, dinamik "
     "kaldıraç (üst sınır korunur); sabit stop/TP ile gölge karşılaştırma; ekonomik fayda + kontrollü aktivasyon. N-Risk'e gölge alternatif.",
     "arch, statsmodels (AL)", "Gölgede en az VAL örneklemi; risk sınırları gevşemeden fayda kanıtı → kullanıcı onayı"),
    ("REG", "Piyasa rejimi ve strateji seçimi", "Mevcut HMM'nin (SM28) matematiksel/ekonomik performansı; HMM/GMM/Markov switching/kural tabanlı; strateji-rejim "
     "performans matrisi; yumuşak/sert filtre ve ağırlık; geçiş, belirsizlik, yanlış veto oranı. Rejim Actor'ı → Koordinatör'e gölge ağırlık.",
     "hmmlearn, scikit-learn (AL)", "Yanlış veto oranı ölçülü; gölge ağırlık OOS'ta faydalı"),
    ("PROB", "Olasılık kalibrasyonu ve beklenen getiri", "Sinyal/koşul/sonuç standardı; logistic ve isotonic (SM22/23); Brier, log loss, ECE, güvenilirlik diyagramı; "
     "EV motoru (komisyon, funding, kayma); Bayesian olasılık + aralık (SM20/21); kalibre olasılık + EV'nin orkestratöre gölge entegrasyonu "
     "(karar kaydında yeri var; UI işlem detayında gösterilir).",
     "scikit-learn (AL), MAPIE (DEĞERLENDİR)", "Kalibrasyon hataları ölçülü; EV gölgede raporlanıyor"),
    ("RISK", "Kantitatif risk yönetimi", "Ledoit-Wolf/EWMA/klasik kovaryans; dinamik korelasyon, kümeler, yoğunlaşma; VaR/CVaR/ES; MC + bootstrap sermaye riski; "
     "fractional Kelly + risk bütçesi; BTC/ETH beta, funding, tasfiye mesafesi, stres; CUSUM/drawdown/drift ile otomatik risk azaltma "
     "(yalnız azaltma yönünde). Portfolio verisinden; N-Risk'e gölge sinyal.",
     "skfolio, statsmodels (AL); ruptures (DEĞERLENDİR)", "Gölge risk sinyalleri raporlu; otomatik azaltma testli ve yalnız azaltır"),
    ("ALPHA", "Faktör bazlı getiri tahmini", "Merkezi Özellik Deposu (§8.4 sözleşmesi: available_since, kaynak, kapsam) + faktör kütüphanesi; momentum, reversal, "
     "volatilite, likidite, hacim; funding, carry, baz, OI, order flow (defter dengesizliği, CVD, likidasyon); standardizasyon, winsorize, "
     "nötralizasyon; IC/Rank IC/ICIR, decay, turnover; Linear/Ridge/Lasso/ElasticNet/LightGBM; çok faktörlü skor vs SM24.",
     "LightGBM (AL); Alphalens (DEĞERLENDİR)", "Faktörlerin IC'si OOS'ta anlamlı; skor gölgede"),
    ("STAT", "İstatistiksel arbitraj", "S17/S19 matematiksel/ekonomik denetim; Engle-Granger/Johansen/ADF/KPSS/half-life; Kalman/rolling OLS hedge oranı; PCA rezidü, "
     "OU, basket; funding, iki bacaklı emir riski, eşbütünleşme kırılması, likidite. Çok bacaklı emirler Nautilus emir listeleriyle.",
     "statsmodels (AL); FilterPy (DEĞERLENDİR)", "Bacak riski ve kırılma testli; gölgede ekonomik fayda"),
    ("PORT", "Portföy optimizasyonu", "Eşit ağırlık referansı; mean-variance/min var/max çeşitlendirme; risk parity/HRP/HERC; CVaR/robust/Black-Litterman; strateji × coin "
     "iki katmanlı sermaye dağıtımı; long/short, kaldıraç, korelasyon, funding, likidite, turnover kısıtları; dinamik rebalancing + minimum emir + "
     "güvenli fallback. Koordinatör'de.",
     "skfolio (AL)", "Dağıtım gölgede; kısıtlar ihlalsiz; fallback testli"),
    ("ML", "Makine öğrenmesi ve meta-labeling", "Triple-barrier etiketleme; Logistic/RF/XGB/LightGBM/CatBoost karşılaştırması (tek GBM: LightGBM); meta-labeling ile kabul/ret/"
     "boyut azaltma; özellik önemi/açıklanabilirlik; rolling eğitim, drift, yeniden eğitim politikası; gölge ekonomik doğrulama. GPU isteğe bağlı.",
     "LightGBM, scikit-learn (AL); SHAP (ALMA→ yerleşik önem)", "Meta-labeling gölgede fayda; drift izleniyor"),
    ("NEWS", "Haber ve alternatif veri", "FinBERT gölge incelemesi; coin/konu/önem/kaynak/yenilik sınıflandırması; event study (15m/1h/4h/24h anormal getiri); duygu, makro, "
     "likidasyon (N1 likidasyon özellikleri), erişilebilir on-chain; haber filtresi + duygu faktörlerinin gölge orkestratör entegrasyonu. news_agent burada "
     "gölge Actor olarak taşınır (EVENT_GATED_V1 politikası korunur).",
     "FinBERT, Transformers (AL); VADER (DEĞERLENDİR)", "Event study sonuçları; gölge veto oranı ve faydası"),
    ("EXEC", "Quant Execution Engine", "Sinyal/emir/gerçekleşme farkları; spread, kayma, maker/taker, funding, implementation shortfall; market/limit/post-only/TWAP/VWAP (Nautilus "
     "emir türleri + exec algoritmaları hazır; ölçüm bizim); ATR/EWMA/GARCH/yapı/MFE-MAE stop-TP-trailing; reconciliation/idempotency (N2'de temel).",
     "Nautilus (AL)", "IS ölçülü; alternatif yürütme gölgede maliyet düşürüyor"),
    ("ORCH", "Quant Orkestratör", "Mevcut vs quant orkestratör; teknik sinyal + faktör + rejim + olasılık + EV + haber + likidite birleştirme; korelasyon/mükerrer bilgi engeli; "
     "rolling performans ve rejime göre ağırlık; Quant Opportunity Radar (net getiri, güven, risk sıralaması); karar açıklaması, veto, model katkısı, fallback. "
     "Koordinatör Actor genişletilir.",
     "— (kendi kodumuz; VW ALMA)", "Gölge orkestratör OOS'ta mevcut kural tabanlıyı geçiyor; açıklanabilir"),
    ("AUTO", "Otonom Quant araştırma", "RD-Agent/Qlib izole kurulum ve test (emir yetkisi yok); otomatik faktör keşfi; Optuna'yı model/faktör optimizasyonuna genişletme; adayları "
     "backtest/OOS/PBO/DSR/güvenlik kapılarına gönderme; champion–challenger ve onay adayları; araştırma bütçesi, mükerrer deney kontrolü, insan onayı.",
     "Optuna (AL); Qlib/RD-Agent (ALMA→izole deney)", "Adaylar yalnız kapılardan geçip onay listesine düşer; otonom aktivasyon yok"),
    ("INFRA", "Altyapı ve kaynak optimizasyonu", "Yerel/GitHub görev dağılımı; NumPy/Numba/Polars/multiprocessing/async benchmark (yalnız ölçülen sıcak döngü); model önbelleği, artımlı hesap, "
     "iş kuyruğu + öncelik; CI/CD + bağımlılık sabitleme + model artifact (N0-05 temel); watchdog, secrets, yedek, rollback, kaynak limitleri, kesinti "
     "(N0-06/07 temel); hisse botuyla port + zamanlanmış iş tablosu.",
     "NumPy (AL); Numba (DEĞERLENDİR)", "Kaynak bütçesi ölçülü; iki bot çakışmasız"),
    ("REP", "Panel, raporlama ve takip", "Quant model registry + 35 model durum paneli (UI-13); champion–challenger, equity, risk, ekonomik fayda (UI-14); günlük JSON/Markdown quant "
     "bölümleri (N7-02 üstüne); GitHub Issues ile görev/deney/model takibi (N9 ile); Telegram onay adayları, veri ve drift uyarıları (UI-12).",
     "—", "Paneller gerçek veriyle; Issues düzeni oturmuş"),
]


def s13(tasks_by_phase, exps_by_phase):
    s = H1("13. Quant fazları (MQTP, Nautilus'a göre)")
    s += [P("Her quant fazının görev listesi MQTP_TASK_REGISTER.json'daki gibi kalır (kodlar kalıcı). Değişen yalnız üzerine kuruldukları altyapı. "
            "MS-N1 ve RES+VAL bitmeden katman fazları başlamaz; hepsi önce gölge. Her fazın başında repo ölçümü, sonunda kullanıcı onayı.")]
    for code, name, how, repos, gate in QUANT:
        block = [P(f"{code} — {name}", "h2"), P(how), P(f"<b>Repolar:</b> {repos} · <b>Faz kapısı:</b> {gate}", "small")]
        rows = [["Görev", "MQTP başlığı"]] + [[t["code"], t["title"]] for t in tasks_by_phase.get(code, [])]
        block.append(T(rows, [0.13, 0.87]))
        ex = exps_by_phase.get(code, [])
        if ex:
            block.append(P("<b>Deneyler:</b> " + "; ".join(f"{e['code']} {e['method']}" for e in ex), "small"))
        s += [KeepTogether(block[:3])] + block[3:]
    return s


def s14(tasks_by_phase):
    s = H1("14. LIVE — kontrollü canlıya geçiş")
    s += [P("Ön koşul (strateji başına, §9.2): MS-N1 + RES-001/002 + VAL kapıları (§9.3 olgunluk eşikleri) + N2-10 maliyet ölçümü + N9 + "
            "kullanıcının yazılı kararı. Diğer quant fazları canary sürerken gölgede devam eder. Tasarım §9'da; bu faz uygular.")]
    s += [T([["Görev", "MQTP başlığı", "N-Memobot uygulaması"]] +
            [[t["code"], t["title"], m] for t, m in zip(tasks_by_phase.get("LIVE", []), [
                "Champion stratejiler + risk parametreleri sürüm etiketiyle dondurulur; olgunluk eşikleri (§9.3) raporu; LIVE anahtar kaydı "
                "(ayrı DPAPI, para çekme kapalı); 'bot yanıt vermiyor' uyarısı (N7-04) canlıda zorunlu",
                "Tarihsel replay (BacktestNode) + gölge + alternatif portföy; Demo'da en az N gün paralel",
                "Binance Demo entegrasyon ve emir testleri (N2'de yapıldı → yeniden doğrulama)",
                "Canary: §9.1 kilit açma; sınırlı sermaye tavanı + izinli strateji listesi; yerel iki adımlı onay. İlk hafta en küçük "
                "miktarla: maliyet modeli (komisyon, kayma, funding) gerçek doluşlarla kalibre edilir, sonra tavan içinde normal boyut",
                "Sürekli izleme, otomatik HALTED tetikleri, tek komutla Demo'ya dönüş (rollback)",
                "Tam sistem doğrulaması; tavan artışları ayrı onaylarla; kontrollü üretim"])], [0.1, 0.35, 0.55])]
    return s


def s15():
    s = H1("15. Son faz N9 — GitHub dosya düzeni")
    s += [P("Amaç: repo, ilk bakışta anlaşılır, belgeleri ve kayıtları tek yerde, eski/geçici dosyalardan arınmış olsun. Ara temizlikler her faz "
            "sonunda yapılır; N9 kalıcı düzeni kurar ve LIVE'dan önce kapanır (canlı kod düzenli repoda koşar).")]
    s += [P("Hedef yapı", "h2"),
          P("<font name='DVM'>"
            "N-Memobot/<br/>"
            "├─ README.md · CHANGELOG.md · LICENSE (karar)<br/>"
            "├─ nmemobot/ — paket<br/>"
            "│  ├─ core/ (settings, secret_store, node, supervisor, bekci)<br/>"
            "│  ├─ data/ (actors/market_data, market_extras, universe, history, catalog, ws_batch, liquidations, features)<br/>"
            "│  ├─ execution/ (defter, mutabakat yardımcıları) · risk/ (N-Risk) · strategies/ (s01…s21, base, filters)<br/>"
            "│  ├─ coordinator/ · research/ (statlib, RES/VAL araçları) · api/ (UI köprüsü) · notify/ · reports/<br/>"
            "├─ ui/ (v2.html, varlıklar) · config/ (config.yaml, config.local.example.yaml)<br/>"
            "├─ scripts/ (Windows .ps1/.bat) · tools/ (rapor, plan üretici, tek seferlik araçlar)<br/>"
            "├─ tests/ (paket yapısını yansıtır: tests/data, tests/risk …)<br/>"
            "├─ docs/<br/>"
            "│  ├─ plan/ (bu plan + sürümleri) · adr/ (mimari karar kayıtları) · ref/ (MQTP referansları)<br/>"
            "│  ├─ runbooks/ (kurulum, kesinti, canlıya geçiş, geri dönüş) · reports/ (faz kapanış raporları)<br/>"
            "├─ registers/ (N_TASK_REGISTER.json, N_EXPERIMENT_REGISTER.json, N_REPO_REGISTER.json, feature_registry.json)<br/>"
            "└─ .github/ (workflows, ISSUE_TEMPLATE, PULL_REQUEST_TEMPLATE, CODEOWNERS)"
            "</font>", "mono")]
    s += [P("N9 görevleri", "h2"),
          phase_table([["N9-01", "Paket yeniden yerleşimi (yukarıdaki yapı) — import yolları + testler + bekçi uyumu; tek commit serisi", "DEĞİŞTİR", "—"],
                       ["N9-02", "Kayıtların registers/ altına taşınması; N_DEVAM.md kökte kalır", "DEĞİŞTİR", "—"],
                       ["N9-03", "docs/ düzeni: plan sürümleri, ADR'ler (Nautilus kararı, K1, ws_batch, ham kayıt kararı…), runbook'lar", "YENİ", "—"],
                       ["N9-04", "GitHub Issues/etiketler (faz, görev kodu, deney), şablonlar, milestone = faz", "YENİ", "REP-004"],
                       ["N9-05", "Sürüm etiketleri (v0.N0, v0.N1 …, v1.0 = MS-N1) + CHANGELOG", "YENİ", "INFRA-004"],
                       ["N9-06", "Kullanılmayan/geçici dosyaların temizliği; büyük dosya ve gizli bilgi taraması (gitleaks benzeri, CI'da)", "YENİ", "INFRA-005"],
                       ["N9-07", "Eski repo wolcady/Memobot: README'ye yönlendirme + GitHub 'archived' (silinmez); Memobot-Hisse'ye dokunulmaz", "YENİ", "—"],
                       ["N9-08", "Adlandırma kuralları (Türkçe kullanıcı metinleri, İngilizce kod adları, dosya adları ASCII) belgelenir", "YENİ", "—"]]),
          P("Kabul: CI yeşil, bekçi yeni yapıyla botu güncelleyip yeniden başlatıyor, docs/ ve registers/ tek kaynak, kök dizinde yalnız "
            "README/CHANGELOG/N_DEVAM ve yapılandırma dosyaları.", "small")]
    return s


def s16():
    s = H1("16. Kilometre taşları, süre, riskler, açık kararlar")
    s += [P("Ara hedefler (tarih yok: her hedef, koşulu sağlandığı an kapanır)", "h2"),
          T([["Hedef", "Kapanış koşulu", "Zorunlu bekleme"],
             ["N1 kabul", "24 saat raporu kabul ölçütlerini geçer; eski DATA-001 ile karşılaştırma", "Ölçüm süresi (24 saat)"],
             ["N2 + N3", "Demo'da ROUND_TRIP 3/3, OUO stop+hedef, risk kuralları testli", "Yok: testler geçince kapanır"],
             ["S20 Demo'da işlemde", "Eşlik testi ≥ %99 + Demo'da tam döngü (giriş → takip eden stop → çıkış)", "İlk sinyale kadar"],
             ["N5 + N7", "Canlıyla aynı kodla backtest; Telegram + günlük rapor (eski çalışan parçalar taşınır)", "Yok"],
             ["S20 VAL", "Geçmiş arşivin ayrılmış OOS dönemiyle §9.3 olgunluk raporu", "Yok (geçmiş veri)"],
             ["MS-N1", "Kesintisiz Demo koşusu: korumasız pozisyon 0, mutabakat hatası 0", "Koşu arka planda; iş durmaz"],
             ["İlk canary adayı", "§9.3 eşikleri + yeterli Demo işlemiyle Demo/backtest tutarlılığı + kullanıcı onayı", "Demo işlem sayısına bağlı"]],
            [0.2, 0.55, 0.25]),
          P("Bekleme yalnız ölçümün kendisi gerektirdiğinde vardır. MS-N1 Demo koşusu sürerken sonraki işler (S01–S21 kalanı, RES, VAL, "
            "katman fazları) görev dallarında devam eder; koşu yalnız canary'yi bekletir. Koşu süresi kabulde kullanıcı kararıdır.", "small")]
    s += [P("Riskler", "h2"),
          T([["Risk", "Önlem"],
             ["Nautilus Windows'ta Linux kadar yaygın değil", "N0 hedef PC doğrulandı; CI Windows; sürüm sabit"],
             ["Nautilus iç yapısına yama (ws_batch)", "Sürüm korumalı; değişirse güvenli yavaş tempoya düşer; yükseltme ayrı görev"],
             ["100 coin + defter + 1m yükü", "N1/N4 ölçümleri; aşılırsa defter hızı/coin/strateji sayısı azaltılır (mesaj atlanmaz)"],
             ["K1 mainnet/Demo farkı", "N1-06 ölçüm; N2 emir hassasiyeti Demo; LIVE'da tek ortam"],
             ["Defter/likidasyon geçmişi kısa", "§8.4 özellik sözleşmesi; olgunluk kapısı; UNRATED"],
             ["Strateji taşımada davranış farkı", "N4-03 eşlik testi zorunlu"],
             ["Overfitting / yanlış canlıya geçiş", "§9.3 olgunluk eşikleri, gölge süresi, canary tavanı"],
             ["Demo doluşları gerçek piyasadan iyimser", "N2-10 mainnet defterine göre kayma ölçümü; canary ilk hafta en küçük miktarla kalibrasyon"],
             ["İki bot aynı makinede", "Bütçe + port + zamanlanmış iş tablosu (INFRA-005)"]], [0.4, 0.6])]
    s += [P("Açık kararlar (kullanıcı)", "h2")]
    s += B(["K1 sonucu (N1-06 ölçümünden sonra): sinyal verisi mainnet mi kalsın?",
            "Gerçek ayar JSON'ları (risk_limits, entry_guards, strategy_settings, coordinator_policy) — N3 öncesi.",
            "30m/2h kaynağı: Nautilus iç birleştirme mi, Binance kline mı (N4-01, ölçümle önerilecek).",
            "UI: Quant Lab statik mi kısmen gerçek mi; Backup/Appearance/Sistem tercihleri kapsamı.",
            "Telegram yeniden bağlantısı (N7) ve günlük rapor saatleri (hisse botuyla çakışmasız).",
            "LIVE: canary sermaye tavanı ve izinli stratejiler (olgunluk eşikleri §9.3'te sabit; değişikliği yalnız kullanıcı yapar).",
            "N9: lisans seçimi (public repo) ve paket yeniden yerleşiminin zamanı."])
    return s


N_MAP = {
    "AUD": "Tamamlandı (eski bot); bulgular referans (docs/ref)",
    "DATA-001": "N1 kabul ölçütü (N1-09)", "DATA-002": "HAZIR: karar Nautilus", "DATA-003": "N1-01/02/03 + ws_batch",
    "DATA-004": "N1-05", "DATA-005": "HAZIR: Nautilus aggregation (N4-01)", "DATA-006": "N1-05 katalog + disk rolleri",
    "DATA-007": "N1-08", "DATA-008": "HAZIR (Nautilus) + N1-04 + N8-02", "DATA-009": "N1-02/07",
    "DATA-010": "N1-02/07 (defter, likidasyon) + ALPHA-003", "DATA-011": "HAZIR: MessageBus", "DATA-012": "N1-08/09 + UI-06 + N8-02",
    "INFRA-001": "N0-03 + N5-04 + INFRA", "INFRA-004": "N0-05 (temel) + N9-05", "INFRA-005": "N0-04/06/07 (temel) + INFRA",
    "EXEC-005": "N2-02/04/08 (temel) + EXEC", "LIVE-003": "N2-01/03 + LIVE", "REP-001": "UI-13 + REP", "REP-002": "UI-14 + REP",
    "REP-003": "N7-02 + REP", "REP-004": "N9-04", "REP-005": "N7-01 + UI-12", "VOL-001": "N3-01 (referans)",
    "ORCH-001": "N4-01/04 + ORCH", "ORCH-002": "N4-08 + ORCH", "STAT-001": "N4-06 + STAT", "VAL-007": "N5-01 + VAL",
    "VAL-008": "N4-03 + N5-06 + VAL", "AUTO-003": "N5-03 + AUTO", "RES-007": "N5-05 + RES",
}


def appendix_a(tasks):
    s = H1("Ek A — MQTP görev eşleme tablosu (119 görev)")
    s += [P("Her MQTP görevi N-Memobot'taki yerine eşlenir. 'MQTP durumu' eski bottaki son durumdur (mqtp @ 4513deb); N-Memobot'ta "
            "yeniden doğrulanır. Quant fazları kendi kodlarıyla aynen sürer.", "small")]
    rows = [["Kod", "Başlık", "MQTP durumu", "N-Memobot yeri"]]
    for t in tasks:
        loc = N_MAP.get(t["code"]) or N_MAP.get(t["phase"]) or f"{t['phase']} fazı (aynı kod)"
        rows.append([t["code"], t["title"], (t.get("status") or "—")[:60], loc])
    s += [T(rows, [0.125, 0.435, 0.2, 0.24])]
    return s


def appendix_b(exps):
    s = H1("Ek B — Deney kaydı (94 deney)")
    s += [P("Deneyler kontrol grubuyla (mevcut sistem) aynı veri ve koşulda koşulur; sonuç ve karar N_EXPERIMENT_REGISTER.json'a yazılır. "
            "DATA-E01..E04 (WS kütüphane benchmark) Nautilus kararıyla kapandı: 'HAZIR (Nautilus)'.", "small")]
    rows = [["Kod", "Faz", "Yöntem", "N-Memobot"]]
    for e in exps:
        rows.append([e["code"], e["phase"], e["method"], "Kapandı: Nautilus" if e["phase"] == "DATA" else f"{e['phase']} fazında"])
    s += [T(rows, [0.14, 0.1, 0.52, 0.24])]
    return s


PHASE_TITLE = {"N0": "Kurulum ve kayıt", "N1": "Veri yolu", "N2": "Emir ve defter", "N3": "Risk",
               "N4": "Stratejiler", "N5": "Backtest", "N6": "Arayüz ve grafikler", "N7": "Rapor ve bildirim",
               "N8": "Dayanıklılık", "N9": "Dosya düzeni ve bakım", "NEWS": "Haber kapısı", "RISK": "Risk quant fazı"}


def appendix_c(phases: dict):
    """v3.0: N-Memobot'un kendi 92 görevi tek tek (N_TASK_REGISTER.json 'phases').  Kaynak tek: register."""
    n = sum(len(v) for v in phases.values())
    s = H1(f"Ek C — N-Memobot görev kaydı ({n} görev)")
    s += [P("Botun kendi görevleri, fazlarına göre. Durum ve sonuç sütunları <font name='DVM'>registers/N_TASK_REGISTER.json</font> "
            "'phases' alanından olduğu gibi gelir; bu belge ikinci bir görev listesi tutmaz. 'Tür': YENİ = sıfırdan yazıldı, "
            "HAZIR = Nautilus'un yaptığı iş, TAŞI = eski bottan taşındı.", "small")]
    for code in list(PHASE_TITLE) + [k for k in phases if k not in PHASE_TITLE]:
        rows_src = phases.get(code) or []
        if not rows_src:
            continue
        rows = [["Görev", "İş", "Tür", "Durum"]]
        for t in rows_src:
            rows.append([t.get("id", "—"), t.get("task", "—"), (t.get("kind") or "—")[:12],
                         (t.get("status") or "—")[:42]])
        block = [P(f"{code} — {PHASE_TITLE.get(code, code)} ({len(rows_src)} görev)", "h2"),
                 T(rows, [0.1, 0.56, 0.1, 0.24])]
        s += [KeepTogether(block[:2])] if len(rows_src) <= 6 else block
    return s


def build(out: Path, reg_dir: Path):
    # N9: görev listesi docs/ref/, depo ve deney kayıtları registers/ (yeniden adlandırıldı)
    tasks = json.loads((ROOT / "docs" / "ref" / "mqtp_tasks_4513deb.json").read_text(encoding="utf-8"))["tasks"]
    repos = json.loads((reg_dir / "N_REPO_REGISTER.json").read_text(encoding="utf-8"))["repos"]
    exps = json.loads((reg_dir / "N_EXPERIMENT_REGISTER.json").read_text(encoding="utf-8"))["experiments"]
    phases = json.loads((reg_dir / "N_TASK_REGISTER.json").read_text(encoding="utf-8")).get("phases") or {}
    by_phase, ex_phase = {}, {}
    for t in tasks:
        by_phase.setdefault(t["phase"], []).append(t)
    for e in exps:
        ex_phase.setdefault(e["phase"], []).append(e)
    story = cover() + toc() + s1() + s2() + s3() + s4() + s5() + s6(repos) + s7() + s7b() + s8() + s9() + s10() + s11() + s12()
    story += s13(by_phase, ex_phase) + s14(by_phase) + s15() + s16() + appendix_a(tasks) + appendix_b(exps)
    story += appendix_c(phases)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=18 * mm, title="N-Memobot Ana Plan v3.0", author="wolcady + Claude",
                            subject="MQTP-2026'nın NautilusTrader üzerinde tam karşılığı")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "plan" / "N-Memobot_Ana_Plan_v3.0.pdf"))
    ap.add_argument("--registers", default=str(ROOT / "registers"), help="N_REPO_REGISTER / N_EXPERIMENT_REGISTER klasörü")
    a = ap.parse_args()
    print(build(Path(a.out), Path(a.registers)))
