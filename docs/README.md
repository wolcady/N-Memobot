# Belgeler — nereye bakılır

| Soru | Dosya |
|---|---|
| Neye dokunmam yasak, hangi kural değişmez? | [KURALLAR.md](KURALLAR.md) |
| Nasıl çalışıyoruz (dil, onay, test, commit)? | [CALISMA_BICIMI.md](CALISMA_BICIMI.md) |
| Hangi iş hangi pakette, veri nereden nereye akıyor? | [MIMARI.md](MIMARI.md) |
| **Yeni strateji ekleyeceğim, nereye bağlanacak?** | [STRATEJI_EKLEME.md](STRATEJI_EKLEME.md) |
| Bugün ne durumdayız, hangi dal açık? | [../N_DEVAM.md](../N_DEVAM.md) |
| Hangi görev yapıldı, hangi karar ne zaman alındı? | [../registers/N_TASK_REGISTER.json](../registers/N_TASK_REGISTER.json) |

## Klasörler
- **`adr/`** — mimari kararlar (neden böyle yaptık, geri almanın bedeli ne).
  0001 tek motor · 0002 bağsız koruma emirleri · 0003 WSL2.
- **`runbooks/`** — elle yürütülen işler: Demo koşusu, kesinti testleri, WSL2 taşıması.
- **`ref/`** — referans: adlandırma kuralları, eski repodan kopyalanan dosyalar (kaynak commit'leriyle),
  hedef donanım ve kaynak bütçesi, MQTP görev listesi.
- **`plan/`** — plan belgeleri; hangisinin güncel olduğu [plan/README.md](plan/README.md)'de.
- **`gunluk/`** — tarihli devir kayıtları (arşiv). Güncel durum `N_DEVAM.md`'de.

## Yazma kuralı
Bir bilgi **tek yerde** durur: kural → `KURALLAR.md`, mimari → `MIMARI.md`, tarihli olay → `gunluk/`,
görev durumu → `registers/`. Başka belgede tekrarlanmaz, bağlantı verilir. Bir karar geri alınamaz nitelikteyse
`adr/` altına kendi dosyasıyla yazılır.
