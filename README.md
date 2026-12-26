# N-Memobot

Memobot (Binance USD-M futures kripto botu) — NautilusTrader 1.231.0 üzerinde sıfırdan kuruluş.
Plan: N-Memobot_Plan v1.0 (N0–N8 + quant fazları). Devir notu: `N_DEVAM.md`. Görev kaydı: `registers/N_TASK_REGISTER.json`. Paketler (N9): `nmemobot/{core,data,execution,risk,strategies,coordinator,research,news,notify,reports,api}`, ön yüz `ui/`.

**Mainnet kilitli — yalnız Binance Demo.** API anahtarı repoya/ayar dosyasına girmez (Windows DPAPI).

## Kurulum (Windows 11, Python 3.12)
```powershell
cd C:\Bots
git clone https://github.com/wolcady/N-Memobot.git
cd N-Memobot
powershell -ExecutionPolicy Bypass -File scripts\kurulum.ps1
.\.venv\Scripts\python.exe -m nmemobot anahtar        # Demo API anahtarı (gizli giriş)
powershell -ExecutionPolicy Bypass -File scripts\calistir.ps1
```

## Komutlar
| Komut | İş |
|---|---|
| `python -m nmemobot kontrol` | Ayarları doğrula, node yapılandırmasını göster (ağ yok) |
| `python -m nmemobot anahtar` / `anahtar-durum` / `anahtar-sil` | Demo anahtarı (DPAPI) |
| `python -m nmemobot calistir [--sure SN]` | TradingNode (N0: emir yok) |
| `python -m nmemobot yedekle` | Günlükleri `paths.backup_dir`'e kopyala |
| `scripts\N_MEMOBOT_BEKCI.bat` | Bekçi: başlatır, çökünce yeniden başlatır, `main` güncellemesini uygular |
| `scripts\N_MEMOBOT_DURDUR.bat` | Botu ve bekçiyi temiz durdurur (pozisyon/stop'a dokunmaz) |
| `scripts\N_MEMOBOT_OTOBASLAT_KUR.bat` / `_KALDIR.bat` | PC açılışında (oturum açmadan) otomatik başlatma — zamanlanmış görev; durum: `scripts\otobaslat.ps1 durum` |

## Ayarlar
`config/config.yaml` (repoda) + `config/config.local.yaml` (makineye özel, Git dışı; örnek: `config.local.example.yaml`).

## Durum (N0)
Veri: mainnet herkese açık akış (K1) · Hesap/emir istemcisi: Binance Demo · Emir: KAPALI (RiskEngine HALTED, strateji yok).
Akış durumu: `data/status/feed.json`, günlükler: `data/logs/`.
