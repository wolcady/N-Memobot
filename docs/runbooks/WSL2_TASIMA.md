# WSL2 taşıması (Windows -> Ubuntu/WSL2)

**Neden:** NautilusTrader'ın Windows sürümünde bir mumun adet hacmi en çok ~18,4 milyar olabiliyor; BLESSUSDT'nin
geçmiş bir 4 saatlik mumu (19,3 milyar) bu sınırı aştığı için o coinin 4 saatlik geçmişi gelmiyor ve yüksek hacimli
19 coin (1000PEPE, BOME, NEIRO, MEME, NOT, PUMP, GALA, ZIL…) evrene hiç alınamıyor. Linux sürümünde sınır ~34
trilyon; hepsi geri geliyor (evren 100 -> ~119).

**Kural:** Windows kurulumu silinmez. Linux'ta sorun çıkarsa bot tek komutla Windows'tan yeniden başlatılır.

## Kullanıcının yapacakları (3 adım)
1. Yönetici PowerShell: `wsl --install -d Ubuntu-24.04` → bilgisayarı yeniden başlat → Ubuntu'da kullanıcı adı/parola.
2. Toplam RAM'i söyle: `(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB`
   (`.wslconfig` bellek sınırı buna göre yazılır; şablon: `tools/wsl/wslconfig.ornek`).
3. Kurulum bitince Demo anahtarlarını kendin gir: `nano ~/.config/nmemobot/env` (sohbete/repoya girmez).

## Taşıma adımları (Claude)
1. `bash tools/wsl/kur.sh` — paketler, depo, sanal ortam, klasörler, systemd kullanıcı servisleri
   (`nmemobot-bekci`, `nmemobot-ui`, `nmemobot-gecmis`, `nmemobot-katalog`), testler.
2. `.wslconfig` yazılır (bellek sınırı + `autoMemoryReclaim=gradual` + tüm işlemciler), `wsl --shutdown` ile uygulanır.
3. `/etc/wsl.conf`: `[boot] systemd=true`, `[network] generateResolvConf=true`.
4. Windows'ta **PC açılışında** (oturum açmadan) WSL'i uyandırıp servisi başlatan görev: kullanıcı bir kez
   `scripts\N_MEMOBOT_OTOBASLAT_KUR.bat` çalıştırır (yönetici + Windows parolası; parola yalnız Görev
   Zamanlayıcı'da saklanır). Görev `scripts\N_MEMOBOT_WSL_BASLAT.bat` → `wsl.exe -u memo -e systemctl --user
   start nmemobot-bekci` çağırır. Durum: `powershell -File scripts\otobaslat.ps1 durum`.
5. Ayarlar taşınır: `data/settings/*.json`, `data/risk/state.json`, `data/ledger/*` Windows'tan kopyalanır
   (risk limitleri ve strateji ayarları kullanıcıya ait; içerikleri değiştirilmez).
6. Windows bekçisi durdurulur (`data/control/durdur.flag`), Linux servisi başlatılır.
7. İlk saat kontrolü: evren üye sayısı (~119), boşluk 0, mark/funding tam, imzalı istek hatası yok, ayna çalışıyor.
8. Kısa N1 doğrulaması (yeni ölçümle) ve ardından N1 kapanışı.

## Bilinen pürüzler ve bu kurulumdaki karşılıkları
| Pürüz | Karşılık |
|---|---|
| `vmmem` belleğinin şişmesi | `.wslconfig`: `memory=<RAM_GB>GB`, `autoMemoryReclaim=gradual`, `swap=0` |
| `/mnt/c` üzerinde yavaşlık | Depo, sanal ortam, katalog, günlükler ext4'te (`~/n-memobot`); `/mnt/c`'de sıcak dosya yok |
| Durumun Windows'tan görünmemesi | `NMEMOBOT_MIRROR_DIR` aynası: küçük durum/kayıt dosyaları 30 sn'de bir `C:\Bots\N-Memobot\data`'ya kopyalanır (günlük ve katalog kopyalanmaz) |
| Bot durdurulunca panelin de kapanması | Arayüz kendi servisinde (`nmemobot-ui`): bot kapalıyken ekran açık kalır, Kontrol sayfasından "Botu Başlat" çalışır. Bekçi portu dinleyen varsa arayüzü kendi açmaz; güncellemeden sonra `try-restart` ile arayüz servisi de yenilenir |
| Windows yeniden başlayınca botun dönmemesi | PC açılış görevi WSL'i uyandırır (linger tek başına yetmez: WSL kapalıyken çalışacak systemd yoktur). 28.12.2026'da bot bu yüzden 6,5 saat kapalı kaldı |
| Saat kayması (uyku/VPN) | İmzalı istek öncesi sapma ölçülür; 1 sn'yi aşarsa istek gönderilmez (Binance recvWindow 10 sn). Eşitleme: `sudo hwclock -s` |
| DNS/ağ | Önce varsayılan NAT + `localhostForwarding`; sorun çıkarsa `networkingMode=mirrored` |
| Arayüzün yeniden başlatmada kapalı kalması | Bekçi arayüz sürecini de açar (`ui.autostart`); port doluysa ikincisini açmaz |
| Windows güncellemesi / yeniden başlatma | `systemd` servisi (`Restart=always`) + açılışta WSL'i uyandıran görev + `loginctl enable-linger` |
| P/E çekirdek seçimi | VM içinden yapılamaz (Windows planlar). Linux'ta `Nice=-5`; yük zaten 4 sürece bölünmüş. İstenirse Windows tarafında `vmmemWSL` önceliği yükseltilir |

## Geri dönüş
1. `systemctl --user stop nmemobot-bekci`
2. Windows: `C:\Bots\N-Memobot` içinde bekçiyi başlat (eski yol değişmedi; `data/` aynadan güncel).
3. Evren yine 100 coine düşer (19 coin + BLESS 4h geçmişi yeniden dışarıda kalır).

## Geçmiş veri indirme (uzun iş)

İndirme saatler sürer ve WSL kapanırsa `nohup` ile başlatılmış süreç ölür. Servis olarak koştur:

```bash
systemctl --user start nmemobot-gecmis        # kaldığı yerden devam eder (manifest biteni atlar)
journalctl --user -u nmemobot-gecmis -f       # ilerleme
du -sh /mnt/g/BotArchive/N-Memobot            # boyut
find /mnt/g/BotArchive/N-Memobot -name '*.zip' | wc -l
```

Servis düşük öncelikli koşar (`Nice=15`, `IOSchedulingClass=idle`), canlı botu yormaz; ağ/disk hatasında
120 sn sonra yeniden dener, iş başarıyla bitince kendiliğinden durur.

Birimler depodan gelir; yeni birim eklendiğinde bir kez kurulur:

```bash
install -m 644 tools/wsl/nmemobot-*.service ~/.config/systemd/user/ && systemctl --user daemon-reload
```

İndirme bitince katalog (zip -> Parquet; aynı şekilde kaldığı yerden devam eder, `_imported.jsonl`):

```bash
systemctl --user start nmemobot-katalog
journalctl --user -u nmemobot-katalog -f
```

## Uzun işler: `tools/wsl/is.sh`

Katalog ve backtest'i elle `systemd-run` yazmadan yürütmek için (tarih yazım hatası ve katalog
bitmeden backtest koşturma tuzağına karşı kontrollü):

```bash
./tools/wsl/is.sh durum                            # hangi iş koşuyor + katalog son satırı
./tools/wsl/is.sh katalog                          # zip -> Parquet
./tools/wsl/is.sh backtest 2026-10-01 2026-12-27   # katalog koşuyorsa uyarır, başlatmaz
./tools/wsl/is.sh izle backtest                    # canlı günlük
./tools/wsl/is.sh dur katalog
```

## Backtest (katalog hazır olunca)

Backtest **ayar dosyasındaki aktif stratejileri** ölçer (şu an 19 strateji; S17/S19 ayrı servis) ve her
stratejinin kendi sembollerini kullanır. Ayar dosyalarını değiştirmez; `--puanlari-kaydet` verilmedikçe
canlı puan defterine de yazmaz.

Önce pilot (süreyi ölçmek için ~3 ay), arka planda ve düşük öncelikli:

```bash
systemd-run --user --unit=nmemobot-backtest --working-directory=$HOME/n-memobot \
  --property=Nice=15 --property=IOSchedulingClass=idle \
  .venv/bin/python -m nmemobot backtest --baslangic 2026-10-01 --bitis 2026-12-27
journalctl --user -u nmemobot-backtest -f
```

Sonuç `data/reports/backtest/` altına yazılır ve arayüzün Backtest ekranında görünür. Pilot makulse tam
aralık (`--baslangic 2024-01-01`) aynı komutla koşturulur. Aynı birim adı yeniden kullanılacaksa önce
`systemctl --user reset-failed nmemobot-backtest`.
