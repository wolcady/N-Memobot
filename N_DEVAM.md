# N-Memobot — devir notu (güncel durum)

Son güncelleme: **27.12.2026 ~18:00 TSİ**

Bu dosya **yalnız bugünkü durumu** tutar. Kalıcı bilgi başka yerdedir:

| Ne | Nerede |
|---|---|
| Değişmez kurallar | `docs/KURALLAR.md` |
| Çalışma biçimi (dil, onay, test, commit) | `docs/CALISMA_BICIMI.md` |
| Mimari, hangi iş hangi pakette | `docs/MIMARI.md` |
| **Yeni strateji eklerken** | `docs/STRATEJI_EKLEME.md` |
| Görev kaydı, kararlar, kurallar günlüğü | `registers/N_TASK_REGISTER.json` |
| Geçmiş günler ve faz notları | `docs/gunluk/2026-12.md` |
| Plan | `docs/plan/` (bkz. oradaki README) |

---

## Canlı durum
- Bot **WSL2 / Ubuntu 24.04**'te çalışıyor (`~/n-memobot`, systemd `nmemobot-bekci`), Binance **Demo**.
  Windows kurulumu (`C:\Bots\N-Memobot`) yedek yol; durum aynası oraya yazılıyor.
- `main` = botun çalıştırdığı dal. Çalışan sürümde: 4 parçalı veri + S20_SUPERTREND açık + arayüz (8787) +
  haber (gölge) + bildirim süreci.
- Evren 100 coin (WSL2 sonrası `qty_excluded: 0`; Windows'ta elenen 19 yüksek hacimli coin geri geldi).
- Geçmiş veri indirmesi `/mnt/g/BotArchive/N-Memobot` altına sürüyor; bitince `gecmis katalog`.

## Açık dallar
| Dal | İçerik | Durum |
|---|---|---|
| `ui-plotly` | Plotly grafikleri, açık pozisyon detay sayfası, kendi kendini güncelleyen ekranlar, 17 stratejinin grafik katmanı | test yeşil, main'e **gitmedi** |
| `duzen` | repo düzeni: `docs/KURALLAR.md`, `CALISMA_BICIMI.md`, `MIMARI.md`, `STRATEJI_EKLEME.md`, günlük arşivi, şim dosyalarının kaldırılması | `ui-plotly` üstünde |

## Bekleyenler
- **22:00 (27.12)**: `duzen` → `main` (ui-plotly içeriğiyle birlikte), ardından N1 raporu (26.12 21:47Z'den beri),
  katalog → backtest/VAL, haber kaynaklarının açılması, S17/S19 dahil stratejilerin açılması,
  genişletilmiş risk anahtarlarının arayüze eklenmesi (ölçüm gölgede; karara etkisini kullanıcı açar).
- ~~RISK-005 Fractional Kelly~~ → 28.12 gölgede karşılandı (Kelly + risk bütçesi red özeti, UI'da).
- Genişletilmiş risk anahtarlarının arayüze eklenmesi (ölçüm gölgede çalışıyor, anahtarlar eksik).
- Master plan PDF'inin register'lardan yeniden üretimi (v3.0 üreticisi kayboldu; `docs/plan/README.md`).
- Uzun pencereli yapısal stratejilerde (S14/S15/S21, 4 saatlik) grafik aralığı varsayılanı gözden geçirilecek.

## Son düzeltmeler (27.12)
- Takip stopu, kısmi dolum, marjin hizalama, Demo-mainnet fiyat sapması kontrolü: `docs/gunluk/2026-12.md`.
- N8 kesinti testi sabit tarihe bağlıydı, düzeltildi; Playwright ile asyncio testlerinin çakışması giderildi.
- Grafik: stratejinin kendi kodu mumlar üzerinde koşturulup çizgisi/alanı/pivotu çıkarılıyor
  (`nmemobot/api/overlay.py`), ikinci gösterge motoru yok.
