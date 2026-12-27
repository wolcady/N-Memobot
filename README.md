# N-Memobot

Memobot (Binance USD-M futures kripto botu) — NautilusTrader 1.231.0 üzerinde sıfırdan kuruluş.

**Mainnet kilitli — yalnız Binance Demo.** API anahtarı repoya/ayar dosyasına girmez.

## Nereye bakılır

| Soru | Dosya |
|---|---|
| Bugün ne durumdayız? | [`N_DEVAM.md`](N_DEVAM.md) |
| Değişmez kurallar | [`docs/KURALLAR.md`](docs/KURALLAR.md) |
| Hangi iş hangi pakette | [`docs/MIMARI.md`](docs/MIMARI.md) |
| **Yeni strateji ekleme** | [`docs/STRATEJI_EKLEME.md`](docs/STRATEJI_EKLEME.md) |
| Çalışma biçimi (dil, onay, test, commit) | [`docs/CALISMA_BICIMI.md`](docs/CALISMA_BICIMI.md) |
| Belge haritası | [`docs/README.md`](docs/README.md) |
| Görev kaydı / kararlar | [`registers/N_TASK_REGISTER.json`](registers/N_TASK_REGISTER.json) |

Paketler: `nmemobot/{core,data,strategies,coordinator,risk,execution,news,research,reports,notify,api}`, ön yüz `ui/`.

## Kurulum

**Linux / WSL2 (botun çalıştığı yer).** Adım adım: [`docs/runbooks/WSL2_TASIMA.md`](docs/runbooks/WSL2_TASIMA.md)

```bash
git clone https://github.com/wolcady/N-Memobot.git ~/n-memobot
cd ~/n-memobot && bash tools/wsl/kur.sh          # venv + bağımlılıklar + testler + systemd servisi
#   anahtarlar: ~/.config/nmemobot/env  (chmod 600; BINANCE_DEMO_API_KEY/SECRET, NMEMOBOT_MIRROR_DIR)
systemctl --user enable --now nmemobot-bekci
```

**Windows 11 (yedek yol).**

```powershell
cd C:\Bots; git clone https://github.com/wolcady/N-Memobot.git; cd N-Memobot
powershell -ExecutionPolicy Bypass -File scripts\kurulum.ps1
.\.venv\Scripts\python.exe -m nmemobot anahtar     # Demo anahtarı (DPAPI, gizli giriş)
scripts\N_MEMOBOT_BEKCI.bat
```

## Komutlar

| Komut | İş |
|---|---|
| `python -m nmemobot kontrol` | Ayarları doğrula, node yapılandırmasını göster (ağ yok) |
| `python -m nmemobot calistir [--sure SN]` | TradingNode (bot) |
| `python -m nmemobot ui` | Arayüz, http://127.0.0.1:8787/ |
| `python -m nmemobot gecmis indir \| katalog` | Binance Public Data → yerel katalog (backtest girdisi) |
| `python -m nmemobot backtest` / `optimize` | Backtest (canlıyla aynı kod) / Optuna + kabul kapıları |
| `python -m nmemobot n1-rapor` / `n8-kontrol` / `n8-rapor` / `n8-kesinti` | Ölçüm ve kabul raporları (salt okunur) |
| `python -m nmemobot kill-switch` / `kapat` / `limit` / `risk-sifirla` | Kullanıcı kontrolleri (CLI karşılığı) |
| `python -m nmemobot anahtar` / `anahtar-durum` / `anahtar-sil` | Demo anahtarı (yalnız Windows/DPAPI) |
| `python -m nmemobot yedekle` | Günlükleri `paths.backup_dir`'e kopyala |
| `scripts\N_MEMOBOT_*.bat` | Windows: bekçi, durdurma, otomatik başlatma |

## Ayarlar
`config/config.yaml` (repoda) + `config/config.local.yaml` (makineye özel, Git dışı; örnek:
`config.local.example.yaml`). Risk limitleri, strateji ayarları ve kullanıcı tercihleri `data/settings/` altında,
**yalnız kullanıcı** değiştirir (arayüzden).

## Testler
```bash
python -m pytest -q                 # tam süit (CI: Linux + Windows, her push)
python tools/tarama.py .            # gizli bilgi + büyük dosya taraması
```
