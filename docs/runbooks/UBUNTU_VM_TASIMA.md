# Ubuntu sanal makine taşıması (WSL2 kurulamazsa yedek yol)

**Neden:** Windows'ta "Virtual Machine Platform" bileşeni etkinleştirilemiyor (0xc1900401 — Windows Update bileşen
paketini indiremiyor), yani WSL2 kurulamıyor. Hedef değişmedi: botu Linux'ta çalıştırıp Nautilus'un Windows'taki
`Quantity` üst sınırını (~1,84e10) aşmak. VirtualBox hiçbir Windows bileşeni gerektirmez.

WSL2 çözülürse `WSL2_TASIMA.md` tercih edilir (daha hafif, daha hızlı disk). Bu belge yedek yoldur; kurulum betiği
(`tools/wsl/kur.sh`) ikisinde de aynıdır.

## Fark tablosu (WSL2'ye göre)

| Konu | WSL2 | VirtualBox |
|---|---|---|
| Windows bileşeni | VirtualMachinePlatform gerekir | gerekmez |
| Bellek | `.wslconfig` ile esnek | VM'ye sabit ayrılır (8 GB önerilir) |
| Disk | ext4 sanal disk, hızlı | sanal disk (VDI), hızlı |
| Windows klasörü | `/mnt/c` hazır | Paylaşılan klasör (Guest Additions) `/media/sf_nmemo_data` |
| Arayüz erişimi | `localhost:8787` doğrudan | NAT + port yönlendirme ile `localhost:8787` |
| Açılışta başlama | Görev Zamanlayıcı + systemd | `VBoxManage startvm --type headless` görevi + systemd |

## Kullanıcının yapacakları
1. VirtualBox 7.x ve Extension Pack kur: https://www.virtualbox.org/wiki/Downloads
2. Ubuntu Server 24.04 LTS ISO indir: https://ubuntu.com/download/server
3. Yeni VM: Linux / Ubuntu (64-bit), 8 GB RAM, 8 CPU, 60 GB disk, ISO'yu tak, kur (kullanıcı adı/parola sende kalır).
4. Kurulumda "OpenSSH server" kutusunu işaretle (uzaktan komut için pratik).
5. Kurulum bitince Demo anahtarlarını VM içinde `nano ~/.config/nmemobot/env` ile kendin gir.

## Claude'un hazırlayacağı ayarlar (komutları kullanıcı yapıştırır)
```bash
# VM içinde, tek seferlik:
sudo apt-get update && sudo apt-get install -y git curl
git clone https://github.com/wolcady/N-Memobot.git ~/n-memobot
bash ~/n-memobot/tools/wsl/kur.sh          # paketler, venv, klasörler, systemd servisi, testler
```

```powershell
# Windows tarafında (VM kapalıyken): paylaşılan klasör + arayüz portu + açılışta başlatma
$vb = "C:\Program Files\Oracle\VirtualBox\VBoxManage.exe"
& $vb sharedfolder add "N-Memobot" --name nmemo_data --hostpath "C:\Bots\N-Memobot\data" --automount
& $vb modifyvm "N-Memobot" --natpf1 "ui,tcp,127.0.0.1,8787,,8787"
& $vb modifyvm "N-Memobot" --natpf1 "ssh,tcp,127.0.0.1,2222,,22"
schtasks /create /tn "N-Memobot VM" /tr "`"$vb`" startvm N-Memobot --type headless" /sc onlogon /rl highest
```

Ayna hedefi VM içinde paylaşılan klasördür:
`NMEMOBOT_MIRROR_DIR=/media/sf_nmemo_data` (`~/.config/nmemobot/env` içinde).
Kullanıcının `vboxsf` grubunda olması gerekir: `sudo usermod -aG vboxsf $USER` (sonra yeniden giriş).

## Geçiş sırası (bot bu adımda durur)
1. Windows bekçisini durdur (`data/control/durdur.flag`).
2. Kullanıcı ayarlarını kopyala: `data/settings/*.json`, `data/risk/state.json`, `data/ledger/*` → VM'ye (paylaşılan
   klasör üzerinden; içerik değiştirilmez).
3. `systemctl --user start nmemobot-bekci` ve ilk saat doğrulaması: evren ~119 coin, boşluk 0, mark/funding akıyor,
   imzalı istek hatası yok, ayna yazıyor.
4. Açık pozisyonlar geçiş boyunca borsadaki stop emirleriyle korunur; bot açılınca sahiplenir.

## Bilinen pürüzler
- **Saat kayması:** VM duraklatılıp sürdürülürse saat geri kalır; imzalı istek kapısı (>1 sn sapma) bunu yakalar.
  Düzeltme: `sudo systemctl restart systemd-timesyncd` ya da `sudo hwclock -s`.
- **Hyper-V ile birlikte çalışma:** Windows'ta bir hiper yönetici (VBS/Bellek Bütünlüğü) açıksa VirtualBox onun
  arayüzünü kullanır ve bir miktar yavaşlar. Gecikme ölçümü taşıma sonrası tekrar alınır; 50 ms üstü çıkarsa
  Bellek Bütünlüğü kapatılarak ölçüm tekrarlanır (kullanıcı kararı).
- **Paylaşılan klasör yavaşlığı:** yalnız küçük durum dosyaları için kullanılır; katalog ve günlükler VM diskinde kalır.
- **Yedekleme:** VM diski tek dosyadır; haftalık kopyası H: diskine alınır (N0-07 yedeği gibi).

## Geri dönüş
VM'yi kapat, Windows'ta bekçiyi başlat. Evren yine 100 coine düşer.
