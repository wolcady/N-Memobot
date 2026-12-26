"""N-Memobot Ana Plan v3.0 — TAM GÖREV DÖKÜMÜ (takip için).

    python tools/build_master_plan_pdf.py [--out docs/plan/N-Memobot_Ana_Plan_v3.0.pdf]

v2.0'dan farkı: anlatı değil, DÖKÜM.  İki plan da görev görev yazılır, hiçbir madde atlanmaz:
  * N-planı (N0–N9 + NEWS + RISK) — registers/N_TASK_REGISTER.json (92 görev)
  * MQTP-2026 (19 faz) — docs/ref/mqtp_tasks_4513deb.json (119 görev) + her birinin N-Memobot karşılığı
Durumlar koddan ve çalışan botun kayıtlarından doğrulanmıştır (26.12.2026 denetimi: docs/ref/DENETIM_2026-12-26.md).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from tools.build_plan_pdf import ACCENT, B, BOX, MUTED, P, ROOT, RULE, SOFT, SS, T, W

# ---------------------------------------------------------------- durum kodları
DURUM = {
    "TAMAM": ("Tamam", "#1B7F4B"),
    "YAZILDI": ("Yazıldı + testli (ölçüm/koşu bekliyor)", "#1F5FAD"),
    "GÖLGE": ("Yazıldı, gölgede (karar vermiyor)", "#7A5AC7"),
    "KISMİ": ("Kısmi (bir bölümü var)", "#B8860B"),
    "YOK": ("Yok (yazılmadı)", "#B23B3B"),
    "BEKLİYOR": ("Bekliyor (başka fazın işi)", "#5B6573"),
    "DÜŞTÜ": ("Düştü (karar: gereksiz)", "#5B6573"),
    "ERTELENDİ": ("Ertelendi (MS-N1 sonrası)", "#5B6573"),
}


def badge(code: str) -> Paragraph:
    col = DURUM.get(code, ("", "#5B6573"))[1]
    return Paragraph(f'<font color="{col}"><b>{code}</b></font>', SS["cell"])


def H(t: str, sub: str = ""):
    out = [PageBreak(), Paragraph(t, SS["h1"])]
    if sub:
        out.append(P(sub, "small"))
        out.append(Spacer(1, 4))
    return out


def H2(t: str):
    return Paragraph(t, SS["h2"])


# ---------------------------------------------------------------- MQTP -> N-Memobot eşlemesi (26.12.2026 denetimi)
# (durum, karşılık/kanıt).  "YOK" = hiç yazılmadı; "KISMİ" = bir bölümü var, eksiği yazılıdır.
MAP: dict[str, tuple[str, str]] = {
    # --- AUD: eski botta tamamlanmıştı; kayıtları kaynak olarak taşındı
    "AUD-001": ("TAMAM", "Eski botta tamamlandı; sistem haritası taşıma kaynağı (docs/ref/)"),
    "AUD-002": ("TAMAM", "35 model envanteri taşındı: nmemobot/research/statlib/registry.py"),
    "AUD-003": ("TAMAM", "21 strateji + koordinatör kuralları taşındı (strategies/host.py PORTED)"),
    "AUD-004": ("TAMAM", "Donanım kaydı docs/ref/MQTP_DONANIM.md; ölçüm N1 altyapısı"),
    "AUD-005": ("TAMAM", "Referans commit 4513deb sabit; kopyalar docs/ref/KAYNAK_KOPYALAR.md"),
    # --- DATA: N1'in tamamı
    "DATA-001": ("TAMAM", "N1-02/03: Nautilus REST+WS; eski BTC/ETH hataları motor değişimiyle düştü"),
    "DATA-002": ("DÜŞTÜ", "ADR 0001: tek motor NautilusTrader seçildi; kütüphane kıyaslaması gereksiz"),
    "DATA-003": ("TAMAM", "N1-03 + 4 süreçli dağıtım (shards) + toplu SUBSCRIBE; 100 coin ~3 sn"),
    "DATA-004": ("TAMAM", "N1-05 nmemobot/data/history.py — data.binance.vision + SHA-256; doğrulanmayan yazılmaz"),
    "DATA-005": ("TAMAM", "strategies/tf.py — doğrulanmış 15m'den 30m/1h/2h/4h; eksik 15m'de mum üretilmez"),
    "DATA-006": ("KISMİ", "Parquet katalog (data/catalog.py) + Nautilus cache var; DuckDB yok (gerek görülmedi)"),
    "DATA-007": ("TAMAM", "N1-07: eksik/gecikmiş/tekrar/bayat tespiti, boşluk takibi, dups_trades"),
    "DATA-008": ("TAMAM", "Nautilus reconnect + REST ısınma/backfill + istek ağırlığı yönetimi"),
    "DATA-009": ("TAMAM", "market_extras: funding, Open Interest, mark/index, basis"),
    "DATA-010": ("TAMAM", "aggTrade/CVD, spread, defter dengesizliği, data/liquidations.py"),
    "DATA-011": ("TAMAM", "Nautilus MessageBus: tek alım, bütün tüketicilere dağıtım"),
    "DATA-012": ("TAMAM", "feed.json sağlık + K1 saat senkronu + N7 kesinti/geçiş testleri"),
    # --- RES
    "RES-001": ("TAMAM", "statlib/registry.py: 35 model tek arayüz + envanter"),
    "RES-002": ("TAMAM", "registry + statlib/engine.py: girdi/çıktı/parametre/sürüm kaydı"),
    "RES-003": ("YOK", "Champion–Challenger karşılaştırma altyapısı yazılmadı"),
    "RES-004": ("KISMİ", "Gölge kayıt var (stat_shadow, risk/shadow.py, haber kapısı); alternatif boyut/risk kararı yok"),
    "RES-005": ("YOK", "Kontrollü A/B deney altyapısı yok"),
    "RES-006": ("YOK", "Model ailesi karşılaştırması / gereksiz model ayıklama yok"),
    "RES-007": ("KISMİ", "Strateji ve filtre aç-kapa UI'dan var; model sürümleme ve rollback yok"),
    "RES-008": ("KISMİ", "UI Quant Lab + istatistik paneli (UI-13/14); otomatik araştırma raporu N5/N7'de"),
    # --- VAL: kod hazır, katalog olmadığı için HİÇ KOŞMADI
    "VAL-001": ("YAZILDI", "N5-01: IS / doğrulama / dokunulmamış OOS (arşivin kullanılmamış dönemi)"),
    "VAL-002": ("YAZILDI", "research/optimize/runner.py: rolling + anchored walk-forward"),
    "VAL-003": ("KISMİ", "CSCV (statlib pbo_cscv) var; Purged K-Fold ve embargo yok"),
    "VAL-004": ("YAZILDI", "DSR (deflated_sharpe), PBO, çoklu hipotez (bh_fdr); PSR kısmi"),
    "VAL-005": ("YAZILDI", "monte_carlo + block bootstrap + güven aralıkları (statlib/core2.py)"),
    "VAL-006": ("YAZILDI", "Parametre hassasiyeti ve kararlılık: optimize/perf.py + gates.py"),
    "VAL-007": ("YAZILDI", "Maliyet modeli: komisyon 5 bps, slippage 2, spread 5, funding 1 (research/backtest.py)"),
    "VAL-008": ("KISMİ", "Eşlik testleri + altın fikstürler + evren arşivi (survivorship); leakage denetimi tam değil"),
    # --- VOL
    "VOL-001": ("TAMAM", "Mevcut boyutlandırma birebir taşındı: risk/sizing.py (eşlik testli)"),
    "VOL-002": ("KISMİ", "ATR/EWMA/GARCH kütüphanede (statlib garch11, ewma_vol); kıyaslama yapılmadı"),
    "VOL-003": ("YOK", "Volatilite hedefleme / dinamik kaldıraç yok"),
    "VOL-004": ("YOK", "Sabit stop-TP'ye karşı gölge alternatif boyut karşılaştırması yok"),
    "VOL-005": ("YOK", "Ekonomik fayda ölçümü ve kontrollü aktivasyon yok"),
    # --- REG
    "REG-001": ("KISMİ", "HMM taşındı (statlib hmm_gaussian); matematiksel/ekonomik performans denetimi yok"),
    "REG-002": ("KISMİ", "HMM + kural tabanlı (market_regime, AdaptiveRegime); GMM / Markov Switching yok"),
    "REG-003": ("YOK", "Strateji × rejim performans matrisi yok"),
    "REG-004": ("KISMİ", "Soft/hard filtre strategies/optfilters.py (kullanıcı ayarında kapalı); dinamik ağırlık yok"),
    "REG-005": ("YOK", "Rejim geçişi, belirsizlik ve yanlış veto oranı ölçümü yok"),
    # --- PROB
    "PROB-001": ("KISMİ", "Sinyal ve sonuç kaydı puan defterinde (coordinator/scorebook.py); tam standardizasyon yok"),
    "PROB-002": ("YAZILDI", "logistic_calibration + isotonic_calibration (statlib/core2.py)"),
    "PROB-003": ("YAZILDI", "Brier, Log Loss, ECE, güvenilirlik ölçümü (core2 _cal_metrics)"),
    "PROB-004": ("YOK", "Beklenen getiri (EV) motoru yok — maliyet dahil EV hesabı kurulmadı"),
    "PROB-005": ("KISMİ", "Bayesçi aralıklar var (beta_binomial_shrink, wilson_interval); karar hattına bağlı değil"),
    "PROB-006": ("YOK", "Kalibre olasılık / EV'nin orkestratöre gölge entegrasyonu yok"),
    # --- RISK (hepsi gölge: ölçüyor, karar vermiyor; açma kararı kullanıcıda, UI'dan)
    "RISK-001": ("GÖLGE", "risk/shadow.py covariances: EWMA + Ledoit-Wolf + klasik kovaryans"),
    "RISK-002": ("GÖLGE", "Dinamik korelasyon, küme ve yoğunlaşma (RISK-002a)"),
    "RISK-003": ("GÖLGE", "VaR / CVaR / Expected Shortfall (shadow.py _var_es)"),
    "RISK-004": ("GÖLGE", "Monte Carlo + block bootstrap sermaye riski (shadow.py capital_risk)"),
    "RISK-005": ("YOK", "Fractional Kelly / risk bütçesi — 26.12 denetiminde bulundu, yapılacak"),
    "RISK-006": ("GÖLGE", "BTC/ETH beta, funding, tasfiye mesafesi, stres (shadow.py betas)"),
    "RISK-007": ("YAZILDI", "CUSUM, düşüş, drift ve otomatik risk azaltma (risk/policy_ext.py + drift.json)"),
    # --- ALPHA: faz hiç açılmadı
    "ALPHA-001": ("YOK", "Merkezi feature store ve faktör kütüphanesi yok"),
    "ALPHA-002": ("KISMİ", "Momentum/reversal/volatilite/hacim göstergeleri stratejilerde var; faktör olarak yok"),
    "ALPHA-003": ("KISMİ", "Funding, basis, OI, order flow verisi akıyor; faktöre dönüştürülmüyor"),
    "ALPHA-004": ("YOK", "Standardizasyon, winsorization, neutralization yok"),
    "ALPHA-005": ("YOK", "IC, Rank IC, ICIR, decay, turnover ölçümü yok"),
    "ALPHA-006": ("YOK", "Ridge/Lasso/ElasticNet/LightGBM getiri tahmini yok"),
    "ALPHA-007": ("YOK", "Çok faktörlü alfa skoru yok"),
    # --- STAT
    "STAT-001": ("KISMİ", "S17/S19 taşındı, eşlik %100; matematiksel ve ekonomik denetim yapılmadı"),
    "STAT-002": ("KISMİ", "ADF, Engle-Granger, yarı ömür var; Johansen ve KPSS yok"),
    "STAT-003": ("KISMİ", "Rolling OLS var (statlib ols/slope_r2); Kalman filtresiyle dinamik hedge oranı yok"),
    "STAT-004": ("YOK", "PCA artık ortalamaya dönüş, Ornstein-Uhlenbeck, sepet yok"),
    "STAT-005": ("KISMİ", "Çok bacaklı emir riski N3-06/07 (multileg.py, group_host.py); cointegration breakdown izleme yok"),
    # --- PORT: faz hiç açılmadı
    "PORT-001": ("TAMAM", "Mevcut dağıtım referansı: strateji başına risk + toplam ayrılmış risk (risk/limits.py)"),
    "PORT-002": ("YOK", "Ortalama-varyans / minimum varyans / maksimum çeşitlendirme yok"),
    "PORT-003": ("YOK", "Risk Parity, HRP, HERC yok"),
    "PORT-004": ("YOK", "CVaR optimizasyonu, robust optimizasyon, Black-Litterman yok"),
    "PORT-005": ("YOK", "Stratejiler ve coinler arası iki katmanlı sermaye dağıtımı yok"),
    "PORT-006": ("KISMİ", "Kaldıraç, brüt nominal, teminat kısıtları risk motorunda var; korelasyon/turnover kısıtı yok"),
    "PORT-007": ("YOK", "Dinamik yeniden dengeleme ve güvenli fallback yok"),
    # --- ML: faz hiç açılmadı
    "ML-001": ("YOK", "Triple-Barrier etiketleme yok"),
    "ML-002": ("YOK", "Model karşılaştırması (RF/XGBoost/LightGBM/CatBoost) yok"),
    "ML-003": ("YOK", "Meta-Labeling (kabul/ret/boyut azaltma) yok"),
    "ML-004": ("YOK", "Feature importance / SHAP yok"),
    "ML-005": ("YOK", "Rolling eğitim ve yeniden eğitim politikası yok"),
    "ML-006": ("YOK", "Gölge modda ekonomik performans doğrulaması yok"),
    # --- NEWS
    "NEWS-001": ("DÜŞTÜ", "FinBERT kullanıcı kararıyla yok; günlük rapor 'VERİ YOK' yazar, uydurmaz"),
    "NEWS-002": ("YAZILDI", "Kaynak güvenilirliği, konu, önem, yenilik: news/rules.py + parse.py (15 kaynak)"),
    "NEWS-003": ("YOK", "Olay çalışması (15m/1h/4h/24h anormal getiri) yok"),
    "NEWS-004": ("KISMİ", "Makro olaylar + likidasyon var; duygu ve on-chain faktörler yok"),
    "NEWS-005": ("GÖLGE", "Haber kapısı news/gate.py (SHADOW). 26.12 kararı: kaynaklar açılıp kapı karar verir hale gelecek"),
    # --- EXEC
    "EXEC-001": ("TAMAM", "Doluş–referans farkı: fill_vs_reference (slip_bps, ölçülemezse UNRATED)"),
    "EXEC-002": ("KISMİ", "Spread/slippage/funding/komisyon ölçülüyor; Implementation Shortfall raporu yok"),
    "EXEC-003": ("YOK", "Yalnız market emri; limit, post-only, TWAP/VWAP yok"),
    "EXEC-004": ("KISMİ", "ATR tabanlı stop/TP/takip var (trailing.py); GARCH ve MFE/MAE kalibrasyonu yok"),
    "EXEC-005": ("TAMAM", "N2-08: mutabakat, idempotency, kısmi dolum, kesinti, acil kapatma"),
    # --- ORCH
    "ORCH-001": ("KISMİ", "Mevcut koordinatör taşındı (coordinator/); quant orkestratörle kıyaslama yok"),
    "ORCH-002": ("KISMİ", "Teknik sinyal + funding + haber (gölge) birleşiyor; faktör, rejim, olasılık, EV yok"),
    "ORCH-003": ("YOK", "Sinyal korelasyonu ve mükerrer bilgi puanlaması yok"),
    "ORCH-004": ("YOK", "Rolling performansa ve rejime göre ağırlıklandırma yok"),
    "ORCH-005": ("YOK", "Quant Opportunity Radar yok"),
    "ORCH-006": ("TAMAM", "Karar açıklaması, veto ve fallback: coordinator.jsonl + risk_decision gerekçeleri"),
    # --- AUTO
    "AUTO-001": ("YOK", "RD-Agent ve Qlib kurulmadı"),
    "AUTO-002": ("YOK", "Otomatik faktör keşfi ve hipotez üretimi yok"),
    "AUTO-003": ("TAMAM", "Optuna: research/optimize (parametre optimizasyonu)"),
    "AUTO-004": ("TAMAM", "Kapılar: OOS, PBO, DSR, maliyetli PF, olgunluk (optimize/gates.py)"),
    "AUTO-005": ("KISMİ", "Aday önerisi + insan onayı var; champion–challenger değerlendirmesi yok"),
    "AUTO-006": ("KISMİ", "İnsan onayı ve deney geçmişi var; araştırma bütçesi ve mükerrer deney kontrolü yok"),
    # --- INFRA
    "INFRA-001": ("TAMAM", "Yerel bot + GitHub Actions bulut backtest (iş dağıtımı)"),
    "INFRA-002": ("YOK", "Numba/Polars/async kıyaslaması yapılmadı (çok süreç uygulandı, gecikme 2 ms)"),
    "INFRA-003": ("KISMİ", "İş kuyruğu var (api/bt_job.py, opt_job.py); model cache ve öncelik yok"),
    "INFRA-004": ("TAMAM", "CI: Linux + Windows zorunlu kapı, hash kilitli bağımlılıklar, gizli bilgi taraması"),
    "INFRA-005": ("TAMAM", "Bekçi, gizli bilgi düzeni, yedek, rollback, kaynak ayarı, kesinti testleri"),
    # --- REP
    "REP-001": ("TAMAM", "Model durum paneli: UI istatistik paneli + Quant Lab (registry üzerinden)"),
    "REP-002": ("KISMİ", "Equity ve risk paneli var; champion–challenger ve ekonomik fayda karşılaştırması yok"),
    "REP-003": ("TAMAM", "Günlük JSON/Markdown rapor: reports/daily.py + rapor merkezi"),
    "REP-004": ("KISMİ", "GitHub konu şablonları (N9-04); otomatik issue/deney akışı yok"),
    "REP-005": ("KISMİ", "E-posta + rapor merkezi + drift uyarısı var; Telegram kullanıcı kararıyla yok"),
    # --- LIVE
    "LIVE-001": ("BEKLİYOR", "Champion ve risk parametrelerini sabitleme: doğrulama bitince"),
    "LIVE-002": ("KISMİ", "Tarihsel replay altyapısı (backtest) var; gölge portföy simülasyonu yok"),
    "LIVE-003": ("TAMAM", "Demo entegrasyonu + emir testleri: RT-002 PASS, S20 Demo'da işlemde (26.12)"),
    "LIVE-004": ("BEKLİYOR", "Canary: yalnız kullanıcının yazılı onayıyla, en küçük miktarla"),
    "LIVE-005": ("KISMİ", "Kill switch, rollback, izleme var; canlı performans takibi canary ile"),
    "LIVE-006": ("BEKLİYOR", "Tam sistem doğrulaması ve kontrollü üretim kullanımı"),
}

PHASE_TITLES = {
    "N0": "Temel: depo, bağımlılıklar, CI, bekçi, yedek",
    "N1": "Veri katmanı: evren, abonelik, ısınma, veri kalitesi, ölçüm",
    "N2": "Emir yolu: giriş, koruma, kill switch, mutabakat, işlem defteri",
    "N3": "Strateji katmanı: 21 strateji, koordinatör, puanlama, çok bacaklı",
    "N4": "Ek veri: K1 saat, funding/OI geçmişi, likidasyon, piyasa bağlamı, haber kapısı",
    "N5": "Araştırma hattı: backtest, Optuna, kapılar, bulut",
    "N6": "Arayüz (UI-V2): izleme, ayar, onay, mobil erişim",
    "N7": "Dayanıklılık: rapor merkezi, bildirim, kesinti ve geçiş testleri",
    "N8": "Demo koşusu: ön kontrol, koşu, kapanış raporu",
    "N9": "Depo düzeni: belgeler, sürüm, şablon, tarama, arşiv",
    "NEWS": "Haber fazı: kaynaklar, sınıflandırma, kapı",
    "RISK": "Genişletilmiş risk: kovaryans, VaR/ES, Monte Carlo, beta, drift",
}


def cover(n_count: int, m_count: int):
    return [
        Spacer(1, 42 * mm),
        Paragraph("N-Memobot Ana Plan v3.0", SS["title"]),
        Spacer(1, 6),
        Paragraph("Tam görev dökümü — takip için", SS["subtitle"]),
        Spacer(1, 14),
        Paragraph("26.12.2026 · wolcady + Claude · motor: NautilusTrader 1.231.0 · ortam: Binance Demo (mainnet kilitli)",
                  SS["subtitle"]),
        Spacer(1, 22),
        BOX(f"Bu belge iki planın <b>tamamını</b> görev görev içerir ve hiçbir maddeyi atlamaz: "
            f"<b>N-planı {n_count} görev</b> (N0–N9 + NEWS + RISK) ve <b>MQTP-2026 {m_count} görev</b> (19 faz). "
            f"MQTP'nin her görevinin N-Memobot'taki karşılığı ve durumu yazılıdır. Durumlar koddan, testlerden ve "
            f"çalışan botun kayıtlarından doğrulanmıştır."),
        Spacer(1, 16),
        P("<b>Ana amaç (MQTP-2026'dan devralındı):</b> teknik sinyalle çalışan bir botu, istatistiksel olarak "
          "doğrulanmış, riski ölçülen ve kararını gerekçelendiren bir quant sistemine dönüştürmek. N-Memobot bunu "
          "tek motor (NautilusTrader) üzerinde, canlı ile backtest aynı kodu çalıştıracak şekilde yapar."),
        P("<b>Bugünkü gerçek durum:</b> altyapı çalışıyor ve Demo'da gerçek işlem açıp kapatıyor; quant araştırma "
          "katmanı ise henüz hiç koşmadı — geçmiş veri katalogu indirilmediği için tek bir backtest bile yapılmadı, "
          "dolayısıyla hiçbir strateji olgunluk kapılarından geçmedi.", "p"),
    ]


def legend():
    rows = [["Kod", "Anlamı"]] + [[k, v[0]] for k, v in DURUM.items()]
    return [PageBreak(), Paragraph("Nasıl okunur", SS["h1"]),
            P("Her görev satırında bir durum kodu vardır. Kodların anlamı:"),
            T(rows, [0.18, 0.82]),
            Spacer(1, 8),
            BOX("<b>Önemli ayrım:</b> “Yazıldı + testli” kod hazır ve testleri geçiyor demektir, sonuç üretti demek "
                "değildir. “Gölge” ise hesaplanıyor ama karara etki etmiyor demektir — açma kararı kullanıcıya aittir "
                "ve arayüzden yapılır.")]


def summary(nreg, mtasks):
    rows = [["Faz", "Konu", "Görev", "Tamam", "Yazıldı/gölge", "Kısmi/yok/bekliyor"]]
    for ph, v in nreg["phases"].items():
        ts = v["tasks"] if isinstance(v, dict) and "tasks" in v else v
        done = sum(1 for t in ts if str(t.get("status", "")).startswith(("TAMAM", "DOĞRULANDI", "GEÇERLİ")))
        writ = sum(1 for t in ts if str(t.get("status", "")).startswith(("YAZILDI", "HAZIRLIK")))
        rest = len(ts) - done - writ
        rows.append([ph, PHASE_TITLES.get(ph, ""), str(len(ts)), str(done), str(writ), str(rest)])
    out = [PageBreak(), Paragraph("Özet", SS["h1"]), H2("A bölümü — N-planı"), T(rows, [0.08, 0.46, 0.1, 0.1, 0.14, 0.12])]

    by = {}
    for t in mtasks:
        by.setdefault(t["phase"], []).append(t)
    rows2 = [["Faz", "Görev", "Tamam", "Yazıldı/gölge", "Kısmi", "Yok", "Diğer"]]
    for ph, ts in by.items():
        c = {k: 0 for k in ("TAMAM", "YAZILDI", "GÖLGE", "KISMİ", "YOK", "D")}
        for t in ts:
            s = MAP.get(t["code"], ("YOK", ""))[0]
            c[s if s in c else "D"] += 1
        rows2.append([ph, str(len(ts)), str(c["TAMAM"]), str(c["YAZILDI"] + c["GÖLGE"]), str(c["KISMİ"]),
                      str(c["YOK"]), str(c["D"])])
    out += [Spacer(1, 10), H2("B bölümü — MQTP-2026"), T(rows2, [0.14, 0.12, 0.13, 0.19, 0.13, 0.13, 0.16]),
            Spacer(1, 8),
            P("MQTP'nin ayrılma anındaki (eski repo @ 4513deb) gerçek durumu: 119 görevin <b>101'i hiç "
              "başlanmamıştı</b> (“Planlandı”). İlerleme görmüş 18 görevin tamamı denetim (AUD) ve veri (DATA) "
              "fazlarındaydı. Yani MQTP yapılmış bir sistem değil, yapılacaklar listesiydi.", "small")]
    return out


def n_section(nreg):
    out = H("A bölümü — N-planı görev dökümü",
            "Kaynak: registers/N_TASK_REGISTER.json. Sonuç/not sütunu kısaltılmıştır; tam metin kayıttadır.")
    for ph, v in nreg["phases"].items():
        ts = v["tasks"] if isinstance(v, dict) and "tasks" in v else v
        rows = [["Kod", "İş", "Durum", "Sonuç / not"]]
        for t in ts:
            st = str(t.get("status", "?"))
            code = ("TAMAM" if st.startswith(("TAMAM", "DOĞRULANDI", "GEÇERLİ")) else
                    "BEKLİYOR" if st.startswith("BEKLİYOR") else
                    "GÖLGE" if "gölge" in st else "YAZILDI")
            note = str(t.get("not_26_12") or t.get("result") or t.get("note") or "")
            rows.append([t.get("id", ""), str(t.get("task", "")), badge(code), note[:300]])
        out += [H2(f"{ph} — {PHASE_TITLES.get(ph, '')}"), T(rows, [0.1, 0.3, 0.12, 0.48]), Spacer(1, 8)]
    return out


def m_section(mtasks):
    out = H("B bölümü — MQTP-2026 görev dökümü ve karşılıkları",
            "Kaynak: docs/ref/mqtp_tasks_4513deb.json (eski repo, mqtp @ 4513deb). Her görevin N-Memobot'taki "
            "karşılığı ve bugünkü durumu yazılıdır; hiçbir madde atlanmamıştır.")
    by = {}
    for t in mtasks:
        by.setdefault(t["phase"], []).append(t)
    names = json.loads((ROOT / "docs" / "ref" / "mqtp_tasks_4513deb.json").read_text(encoding="utf-8"))["phases"]
    for ph, ts in by.items():
        rows = [["Kod", "MQTP görevi", "Durum", "N-Memobot karşılığı / eksik olan"]]
        for t in ts:
            st, note = MAP.get(t["code"], ("YOK", "eşleme yazılmadı"))
            rows.append([t["code"], str(t["title"]), badge(st), note])
        out += [H2(f"{ph} — {names.get(ph, '')}"), T(rows, [0.11, 0.33, 0.12, 0.44]), Spacer(1, 8)]
    return out


def order_section():
    rows = [["#", "Adım", "Ne gerektiriyor", "Neyi açar"],
            ["1", "WSL2 taşıması (Ubuntu 24.04)", "Kullanıcı: RAM bilgisi + wsl --install + anahtarları girme",
             "Quantity sınırı kalkar: evren 100 → ~119 coin; eksiksiz katalog mümkün olur"],
            ["2", "Geçmiş veri katalogu", "WSL2; data.binance.vision + SHA-256",
             "Backtest, Optuna, doğrulama (VAL) ve olgunluk kapıları"],
            ["3", "Tam sistem açık (Demo)", "Katalog + kullanıcı kararları (26.12 alındı)",
             "Haber kapısı karar verir; 19 strateji + S17/S19; otomatik backtest"],
            ["4", "Testler ve ölçümler", "Tam sistem çalışırken: N1 24 saat (Linux), N7 kesinti, N8 Demo koşusu",
             "N1 kapanışı, dayanıklılık kanıtı, Demo istatistiği"],
            ["5", "Doğrulama (VAL) ve olgunluk", "Backtest sonuçları + Demo işlemleri",
             "Strateji başına DSR ≥ 0,95, PBO ≤ 0,2, maliyetli PF ≥ 1,2, düşüş limit içinde"],
            ["6", "Canary (LIVE-004)", "Yalnız kullanıcının yazılı onayı",
             "Gerçek parayla en küçük miktarda kontrollü başlangıç"]]
    out = H("C bölümü — sıra ve bağımlılıklar",
            "Faz kapısı 25.12.2026'da kaldırıldı: uzun ölçüm sürerken sonraki fazda çalışılır. Aşağıdaki sıra "
            "zorunluluk sırasıdır, takvim değildir.")
    out += [T(rows, [0.05, 0.22, 0.33, 0.4]), Spacer(1, 10),
            H2("Bağımlılığa takılı olmayan açık işler"),
            T([["İş", "Not"],
               ["RISK-005 Fractional Kelly / risk bütçesi", "MQTP'de var, bizde hiç yok; gölgede yazılabilir"],
               ["EXEC-003 limit / post-only emirler", "Maliyeti düşürür; ölçümü Demo'da yapılır"],
               ["INFRA-002 Numba/Polars kıyaslaması", "Şu an gerek yok: ölçülen gecikme 2 ms"]], [0.42, 0.58]),
            Spacer(1, 8),
            P("Bunların dışındaki her şey yukarıdaki zincire bağlıdır: ALPHA, PORT, ML, ORCH ve PROB maddelerini "
              "katalog olmadan yazmanın anlamı yok, çünkü doğrulanamaz ve kapılardan geçirilemez.", "small")]
    return out


def rules_section():
    out = H("D bölümü — değişmez kurallar ve kullanıcı kararları",
            "Bu kurallar plan değişse de değişmez; her görev bunlara uymak zorundadır.")
    out += B([
        "API anahtarı sohbete, repoya, loga, rapora ve arayüze hiç girmez; kullanıcı yerelde girer. Mainnet kilitli, "
        "yalnız Binance Demo.",
        "wolcady/Memobot-Hisse deposuna asla dokunulmaz. Eski kripto deposu yalnız okunur kaynaktır; kopyalanan her "
        "dosyanın kaynak commit'i docs/ref/KAYNAK_KOPYALAR.md'ye yazılır.",
        "main = botun çalıştırdığı dal. İşler görev dallarında yapılır; main'e birleştirme tam test yeşil + kullanıcı "
        "onayı ile olur. Botu yeniden başlatma kararı kullanıcınındır.",
        "Risk onayı olmadan emir yok. Kill switch yeni girişi durdurur, kapanışı engellemez, kendiliğinden sıfırlanmaz. "
        "Strateji Risk'i aşamaz. İkinci risk/emir/stop/backtest motoru kurulmaz.",
        "Risk limitlerini ve kayıtlı ayarları yalnız kullanıcı değiştirir (arayüzden, yukarı ya da aşağı); bot ve "
        "strateji değiştiremez. Stop genişlerse miktar azalır.",
        "Eksik veri sıfır sayılmaz (UNRATED). Fiyat, sonuç ve test sonucu uydurulmaz. Arayüzde sahte veri yok.",
        "Piyasa verisi eksiksiz kalır: yük azaltmak için mesaj atlama ya da birleştirme yapılmaz.",
        "Yeni özellik kapalı ve gölge başlar; karara etki etmesi kullanıcı kararıdır.",
        "Demo'ya test emri yalnız kullanıcının onayıyla gönderilir.",
    ])
    out += [Spacer(1, 10), H2("26.12.2026 kullanıcı kararları"),
            T([["Konu", "Karar"],
               ["Sıra", "Önce WSL2 taşıması, sonra her şey tek seferde açılır"],
               ["S17 / S19", "Demo'da açılacak (çok bacaklı canlı servis)"],
               ["Genişletilmiş risk", "Gölgede çalışıp veri üretecek; karara etki etmesini yalnız kullanıcı, "
                                      "arayüzden açar — Claude dokunmaz"],
               ["Haber kaynağı kesintisi", "Takvim önbelleğiyle devam; takvim de eskirse yeni giriş durur"],
               ["Birleştirme temposu", "Değişiklikler biriktirilip tek seferde gönderilir (her gönderim botu "
                                       "yeniden başlatır)"]], [0.26, 0.74])]
    return out


def limits_section():
    out = H("E bölümü — bilinen kısıtlar ve riskler", "Bunlar plan dahilinde bilinir; gizlenmez.")
    out += [T([["Kısıt", "Etki", "Çözüm"],
               ["Windows'ta Quantity üst sınırı ~1,84e10", "19 yüksek hacimli coin evrene girip çıkıyor; "
                "BLESSUSDT'nin 4 saatlik geçmişi gelmiyor", "WSL2 (adım 1); Linux sınırı ~3,4e13"],
               ["Demo borsa fiyatı mainnet'ten sapabiliyor", "26.12'de INITUSDT'de %11 sapma; koruma emri reddedildi "
                "ve pozisyon kapatıldı", "Giriş öncesi borsa fiyatı kontrolü (26.12 eklendi); sapma kaydı N2-10"],
               ["Hiçbir strateji doğrulanmadı", "Demo kâr/zararı istatistiksel kanıt değil",
                "Katalog + VAL + olgunluk kapıları (adım 2–5)"],
               ["Kesintisiz çalışma süresi ölçülmedi", "Dayanıklılık kanıtı yok (26.12'de 12 yeniden başlatma)",
                "N7 kesinti testleri + N8 Demo koşusu (adım 4)"],
               ["Tek makine", "Windows güncellemesi, elektrik ve internet tek nokta",
                "systemd servisi + bekçi; ayrı sunucu ileride değerlendirilir"]], [0.26, 0.38, 0.36])]
    return out


def footer3(c, doc):
    c.saveState()
    c.setFont("DV", 7.8)
    c.setFillColor(MUTED)
    c.drawString(18 * mm, 10 * mm, "N-Memobot Ana Plan v3.0 · 26.12.2026 · tam görev dökümü (N-planı 92 + MQTP 119)")
    c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"{doc.page}")
    c.restoreState()


def build(out: Path) -> Path:
    nreg = json.loads((ROOT / "registers" / "N_TASK_REGISTER.json").read_text(encoding="utf-8"))
    mtasks = json.loads((ROOT / "docs" / "ref" / "mqtp_tasks_4513deb.json").read_text(encoding="utf-8"))["tasks"]
    missing = [t["code"] for t in mtasks if t["code"] not in MAP]
    if missing:
        raise SystemExit(f"eşlemesi yazılmamış MQTP görevi var (atlanamaz): {missing}")
    n_count = sum(len(v["tasks"] if isinstance(v, dict) and "tasks" in v else v) for v in nreg["phases"].values())
    story = cover(n_count, len(mtasks)) + legend() + summary(nreg, mtasks) + n_section(nreg) + m_section(mtasks)
    story += order_section() + rules_section() + limits_section()
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=18 * mm, title="N-Memobot Ana Plan v3.0 — Tam görev dökümü",
                            author="wolcady + Claude", subject="N-planı 92 görev + MQTP-2026 119 görev")
    doc.build(story, onFirstPage=footer3, onLaterPages=footer3)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "plan" / "N-Memobot_Ana_Plan_v3.0.pdf"))
    print(build(Path(ap.parse_args().out)))
