# Akşam pilot koşusu — adım listesi

29.12.2026 akşamı için. Gün boyunca yazılan her şey **sahte koşucularla** sınandı; gerçek veriyle hiç koşulmadı.
Bu listenin amacı o boşluğu kapatmak.

Sıra önemli: bot sağlıklı değilse VAL koşusunun çıktısı da güvenilmez.

---

## A. Bot ayağa kalksın (5 dk)

```bash
cd ~/n-memobot && git pull && ./tools/wsl/kur.sh
systemctl --user start nmemobot-ui
systemctl --user start nmemobot-bekci
```

Bir dakika bekle, sonra:

```bash
./tools/wsl/is.sh durum
```

**Beklenen:** `bekci active`. Bekçi artık bot başlatmadan önce Binance erişimini tek hafif istekle yokluyor;
erişim yoksa botu hiç başlatmaz ve günlüğe `BINANCE_ERISIM_YOK` yazar (28-29 gecesindeki 15 boş çökmenin sebebi
buydu).

## B. Üç şeyi panelden doğrula (5 dk) — http://127.0.0.1:8787

| Ne | Beklenen | Bugün ne değişti |
|---|---|---|
| **Ortak Veri Havuzu** | Yeşil, akış sayısı > 0, istek ağırlığı görünüyor (`N / 2400`) | `null` artık sıfır sayılmıyor; yasak varsa sebep "IP YASAĞI" + kalan süre yazıyor |
| **Haber Ajanı** | ONLINE (13/14 sağlıklı kabul) | Kapsam durumuna bakıyor; Actor ölüyken artık "ONLINE" demiyor |
| **Kapı** | Mod ON, "engel olacak" sayısı **düşük** | Sabah 98/100 engelliyordu; sebep Actor'ün ölü olmasıydı, düzeltildi |

**İstek ağırlığı %70'e dayanıyorsa** duvara gidiyoruz demektir — bugün bu görünmediği için iki kez IP yasağı aldık.

## C. Bildirimi bağla (2 dk)

Panelden Telegram token ve sohbet seç. **Bağlanmadıkça hiçbir uyarı gitmez** — 28.12'de "gönderilen: 0" görülmesinin
sebebi buydu, arıza değil: `_enqueue` kapalıyken kuyruğa bile almıyor.

Bağlandıktan sonra haber ajanı 20 dakikadan uzun susarsa telefona bildirim gelir (bugün eklendi).

## D. Pilot VAL koşusu (süre bütçeye bağlı)

Önce maliyet — hiçbir şey koşmaz:

```bash
python -m nmemobot val --strateji S20_SUPERTREND \
    --baslangic 2025-06-01 --bitis 2025-12-01 --yalniz-maliyet
```

`S20_SUPERTREND` seçildi çünkü en hafifi: 2 sayısal parametre, aç/kapa parametresi yok, 15m, ısınma 21 bar.
Beklenen plan: varyant 4, ablasyon 0, parametre 5, trailing 7 = **16 koşu**.

Sonra gerçek koşu:

```bash
python -m nmemobot val --strateji S20_SUPERTREND \
    --baslangic 2025-06-01 --bitis 2025-12-01 --butce 20 --tf 15m
```

Rapor: `data/reports/val/S20_SUPERTREND_2025-06-01_2025-12-01.json`. Ayar dosyaları değişmez.

## E. Çıktıda neye bakacağız

Sırayla (`docs/VAL_KOSULARI.md` §3 uzun hali):

1. `karne.islem` ve `ornek_yeterli` — eşik altındaysa geri kalan yorumlanamaz
2. `karne.olculemeyen` — **boş olmalı.** Bugün bulundu: rapor `closed_trades` yazmıyordu ve ledger maliyet alanının
   adı tutmuyordu, bu yüzden Kanıt Masası hiçbir şey ölçemiyordu. Düzeltildi ama **gerçek veriyle hiç denenmedi**
3. `dsr_deneme_sayisi` — koşulan araçların toplamı olmalı
4. VAL-01 `en_kotu_net_degisim_yuzde`, `isaret_donen`
5. VAL-03 `en_kotu` — parametre uçurumu
6. VAL-06 `off_u_gecen` — boşsa takip stopu katkı sağlamamış

**En olası sürpriz:** biçim uyumsuzluğu. Bugün iki kez yaşandı ve ikisi de ancak gerçek biçim denenince görüldü.
`olculemeyen` boş değilse ya da `profil.durum == UNRATED` ise sebep orada yazar.

## E2. Açılışta bir şey daha bak (29.12 öğleden sonra eklendi)

Öğleden sonra dört modül baştan okundu ve **14 kusur** düzeltildi (risk motoru, yürütme çekirdeği,
koordinatör, sonra tüm kod tabanında "bozuk dosya" taraması). Bunların çoğu *bot hiç açılmıyor* ya da
*koruma sessizce devre dışı* sınıfındaydı, yani ilk açılışta görülürler:

```bash
./tools/wsl/is.sh durum                 # bekci active olmalı
grep -c "limits_error\|startup_step_failed\|control_step_failed" ~/n-memobot/data/ledger/*.jsonl
```

**Beklenen: 0.** Çıkarsa sebebi defterde yazar — artık çökme yerine sebep yazılıyor, asıl kazanç bu.
Panelde **risk limitleri** ve **takip stopu** ekranları açılıyorsa `risk_limits.json` ve `trailing_stop.json`
sağlıklı okunuyor demektir (ikisi de bugün botu açtırmayabiliyordu).

## F. Bu akşam yapılmayacaklar

- **N8-01 (7 gün kesintisiz koşu)**: bot sağlıklı çalışmaya başladığı andan itibaren sayılır, bu akşam başlayamaz
- **NEWS-10 canlı doğrulama**: CryptoPanic / Whale Alert anahtarı gerekiyor (ücretli)
- **UI-16 (LIVE ekranları)**: Demo için gerekmiyor, erken
