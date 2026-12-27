# Değişiklik günlüğü

Biçim: en yeni üstte. Sürüm etiketleri `v0.<faz>.<sıra>`; her etiket main'de testleri geçmiş bir commit'e konur.
Ayrıntılı görev durumu `registers/N_TASK_REGISTER.json`, günlük devir notu `N_DEVAM.md`.

## 27.12.2026 — dal `duzen` (ui-plotly üstünde)
- Belgeler yerine oturdu: `docs/KURALLAR.md` (tek kural kaynağı), `docs/CALISMA_BICIMI.md`, `docs/MIMARI.md`,
  `docs/STRATEJI_EKLEME.md` (yeni strateji nereye bağlanır), `docs/README.md` (harita), `docs/plan/README.md`.
- `N_DEVAM.md` yalnız güncel durumu tutuyor; tarihli kayıtlar `docs/gunluk/2026-12.md`'ye alındı.
- N9 şimleri kaldırıldı (`nmemobot/supervisor.py`, `nmemobot/bekci.py`): canlı yol `nmemobot.core.bekci`.
- Tamamlanan plan belgeleri `docs/plan/arsiv/` altına taşındı.

## v0.2.1 — 26.12.2026 (Demo)
- Kısmi dolumda koruma pozisyonun tamamına göre yeniden kurulur (N2-08).
- WSL2 taşıma hazırlığı: kurulum betiği, systemd servisi, `.wslconfig` şablonu, durum aynası, saat sapması kapısı,
  Linux öncelik ayarı, taşıma runbook'u.
- Depo bakımı: CI'da gizli bilgi + büyük dosya taraması, CHANGELOG, karar kayıtları (ADR), adlandırma kuralları,
  GitHub konu şablonları (N9-03/04/05/06/08).

## v0.2.0 — 26.12.2026 (ilk Demo işlemleri)
- ROUND_TRIP Demo testi geçti (RT-002): giriş, koruma emirleri, kapanış, hesap düz.
- S20_SUPERTREND Demo'da açıldı (33 coin); ilk 4 işlem takip stopuyla kârda kapandı.
- Koruma emirleri bağsız gönderilir (Binance istemcisi OTO/OUO listesini reddediyor); kapanışta kalan iptal edilir.
- Bekleyen giriş Risk'te pozisyon sayılır; takip stopu iptal-yeniden gönder + tek stop; kopya stop temizliği.
- Yeniden başlatmada kendi pozisyonlarını sahiplenme (işlem defteri -> `external_order_claims`).
- Marjin türü + kaldıraç girişten önce coin başına hizalanır; bağlantıda yazılmaz.
- Arayüz (UI-V2) ve araştırma/haber/genişletilmiş risk dalları main'e alındı.

## v0.1.0 — 25.12.2026 (N1 veri katmanı)
- 4 süreçli piyasa verisi (100 coin), ölçüm ve rapor altyapısı, evren Quantity sınırı elemesi.
- Risk, strateji paketi (18 strateji + S11), emir yolu, backtest ve ölçüm altyapısı taşındı.
