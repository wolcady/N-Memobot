# VAL koşuları — Kanıt Masası varyantları

Bu belge VAL-01..06 araçlarının **ne ölçtüğünü, nasıl koşulduğunu ve çıktının nasıl okunacağını** anlatır.
Her sayı ve alan adı koddan okunmuştur; kod değişirse buradaki ilgili satır da değişmelidir.

**Temel kural: bu araçların hiçbiri karar vermez.** Eşik önermezler, "geçti/kaldı" demezler, hiçbir ayarı
değiştirmezler. Ölçer ve bildirirler. Karar olgunluk kapıları (`registers/N_TASK_REGISTER.json` → `live_gates`) ve
kullanıcıya aittir.

**İkinci kural: UNRATED "sorun yok" demek değildir.** Örneklem yetersizse, veri eksikse ya da bütçe yetmediyse
sonuç UNRATED olur ve bu **ölçülemedi** demektir. Rapor ölçülmeyeni gizlemez.

---

## 1. Ne sorulur

| Görev | Soru | Nasıl |
|---|---|---|
| **VAL-01** | Kâr tam zamanlamaya mı, tam döneme mi bağlı? | `LATE` (giriş 1 bar geç), `SHIFT_S`/`SHIFT_E` (pencere başı/sonu kırpılır) |
| **VAL-02** | Hangi kural gerçekten katkı sağlıyor? | Her aç/kapa parametresi çevrilir, her açık filtre kapatılır |
| **VAL-03** | Parametrede "uçurum" var mı? | Her sayısal parametrenin ±%20 komşusu koşulur |
| **VAL-04** | Hepsi birlikte koşulduğunda DSR dürüst mü? | Tek bütçe, tek karne, **toplam** deneme sayısı DSR'ye geçer |
| **VAL-05** | Kenar gerçek mi, piyasanın hareketi mi? | Rastgele giriş dağılımı (200 evren) + al-tut |
| **VAL-06** | Takip stopu katkı sağlıyor mu? | Ölçüt OFF; aktivasyon × ATR çarpanı ızgarası |

### VAL-01 — LATE / SHIFT
`LATE`: giriş `variant_bars` (varsayılan 1) bar geciktirilir. Gerçek bir kenar bir mum gecikmeye dayanır; mumun
tepesini yakalamaya dayanan "kenar" dayanmaz. **Yalnız yeni giriş gecikir** — çıkış, stop ve kapanış asla.
Uygulama `StrategyHostConfig.signal_delay_bars`; üretimde **0**, yani canlı davranış değişmez.

`SHIFT_S` / `SHIFT_E`: pencerenin başından/sonundan `variant_days` (varsayılan 7) gün kırpılır. Tek bir rallinin
taşıdığı sonuç kırpınca çöker.

### VAL-02 — Ablasyon
İki bulgu da değerlidir:
- **Etkisiz kural**: kapatınca net *ve* işlem sayısı **birebir** aynıysa kural hiç tetiklenmemiştir. Eşik yoktur;
  küçük farklar yoruma açıktır ve kullanıcıya bırakılır.
- **Kapatınca iyileşen kural**: o kural o dönemde zarar vermiştir. Rapor bunu söyler ama kaldırmayı **önermez** —
  başka bir dönemde koruyucu olabilir.

**Kapsam sınırı:** yalnız iki stratejide aç/kapa parametresi var (`S01_ALPHATREND`: 1, `S18_INTRADAY_MOMENTUM`: 5).
Diğer 16'sında ablasyon yalnız açık filtreler üzerinden işler; filtre de açık değilse `durum: YOK` döner — bu
"sorun yok" değil, "ölçülecek kural bulunamadı" demektir.

### VAL-03 — Parametre komşuluğu
`kind` verilmemişse tip **varsayılandan** çıkarılır: `P()` kind varsayılanı "float" ama `default=10` tam sayıdır ve
8.0/12.0 taranırsa stratejiye float periyot verilir. Küçük tam sayılarda ±%20 bir birimden azsa en az 1 birim
oynatılır. `lo`/`hi` nedeniyle değer varsayılana eşit kalırsa o yön `taranamayan` olarak bildirilir — sessizce
atlanmaz. Seçimlik ve boolean parametreler taranmaz (onlar VAL-02 işi).

### VAL-04 — Bütçe ve birleştirme
Araçlar ayrı ayrı koşulursa her biri DSR'ye yalnız **kendi** deneme sayısını bildirir; dördü birlikte koşulduğunda
onlarca ayar denenmiş olur ve DSR bunu bilmezse Sharpe aşırı iyimser çıkar. `tam_kosu` gerçekten koşulan her şeyi
sayar. Ölçüldü: S18'de 17 denemede DSR 0,9999997, 88 denemede 0,9999961.

Bütçe yetmeyen araç **yarım koşulmaz, hiç koşulmaz** ve sebebiyle raporda kalır. İki sebep karıştırılmaz:
"bütçe yetmedi (71 koşu gerekiyor, kalan 30)" ≠ "bu strateji için koşulacak bir şey yok".

### VAL-05 — Rastgele giriş / al-tut
Stratejinin profili çıkarılır (işlem sayısı, ortalama tutma barı, yön dağılımı, ortalama `notional_usdt`, işlem
başına maliyet) ve aynı profille ama **zamanlaması rastgele** 200 evren kurulur. Stratejinin neti bu dağılımın
kaçıncı yüzdeliğinde?

**Adalet noktası:** maliyet rastgele girişe de yüklenir. Yüklenmezse karşılaştırma rastgele girişin lehine yanlı
olur; işlem kaydında maliyet yoksa rapor bunu açık uyarı olarak yazar. Süre ya da büyüklük alanı yoksa profil
UNRATED döner — tahmin edilmez.

Al-tut varsayımları raporda açıktır: ortalama pozisyon büyüklüğü, tek pozisyon, kaldıraç ve bileşik getiri yok.

Sabit tohum (`20261229`) → aynı veriyle aynı sonuç.

### VAL-06 — Takip stopu ızgarası
Ölçüt **OFF**'tur, çünkü sorulan şey "takip stopu katkı sağlıyor mu". Hiçbir hücre OFF'u geçmiyorsa takip stopu o
dönemde işe yaramamıştır (`off_u_gecen: []`). En iyi hücre bildirilir ama **önerilmez**: ızgaranın en iyisini
seçmek aşırı uyumun kendisidir; hücre sayısı DSR'ye geçer.

Bir incelik: strateji bazlı takip stopu ayarı genel ayarı gölgeler. Temizlenmezse ızgaranın bütün koşuları
birbirinin aynısı çıkardı. Temizleniyor ve hangi stratejilerin temizlendiği raporda yazılıyor.

---

## 2. Nasıl koşulur

```bash
# Önce maliyet: kaç backtest koşusu tutacak? (hiçbir şey koşmaz)
python -m nmemobot val --strateji S20_SUPERTREND \
    --baslangic 2025-06-01 --bitis 2025-12-01 --yalniz-maliyet

# Tam koşu (bütçe sınırıyla)
python -m nmemobot val --strateji S20_SUPERTREND \
    --baslangic 2025-06-01 --bitis 2025-12-01 --butce 40 --tf 15m

# Tek araç
python -m nmemobot val --strateji S20_SUPERTREND \
    --baslangic 2025-06-01 --bitis 2025-12-01 --araclar varyant --tf 15m
```

| Argüman | Anlamı |
|---|---|
| `--butce` | Toplam backtest koşusu sınırı (varsayılan 40). Aşan araç hiç koşulmaz |
| `--araclar` | `varyant,ablasyon,parametre,trailing` — boş bırakılırsa hepsi |
| `--tf` | Örneklem eşiği için zaman dilimi (15m → 100 işlem; yavaş TF → 50) |
| `--yalniz-maliyet` | Koşmadan yalnız planlanan koşu sayısını yazar |

Rapor: `data/reports/val/<strateji>_<başlangıç>_<bitiş>.json`. **Ayar dosyaları değişmez.**

Koşu süresi bütçeyle doğru orantılıdır: her koşu tam bir backtest'tir. `S18_INTRADAY_MOMENTUM`'un parametre
taraması tek başına **71 koşu** tutar (35 sayısal parametre) — bu yüzden önce `--yalniz-maliyet` ile bakın.

---

## 3. Çıktı nasıl okunur

Sırayla şunlara bakılır:

1. **`karne.islem` ve `karne.ornek_yeterli`** — örneklem eşiğin altındaysa geri kalan her şey UNRATED'dir ve
   yorumlanamaz. Önce bu.
2. **`atlanan_araclar`** — bütçe yetmediyse hangi yön hiç ölçülmedi?
3. **`karne.olculemeyen`** — Kanıt Masası'nın hangi testleri ölçülemedi?
4. **`dsr_deneme_sayisi`** ve **`karne.testler.dsr`** — kaç ayar denendi, DSR buna göre mi hesaplandı?
5. **VAL-01 `en_kotu_net_degisim_yuzde` ve `isaret_donen`** — bir bar gecikme ya da dönem kırpması kârı
   buharlaştırıyor mu? İşaret dönmesi (kâr → zarar) yüzdeden daha sert bir bulgudur.
6. **VAL-03 `en_kotu`** — bir parametrenin komşusunda uçurum var mı?
7. **VAL-02 `etkisiz_kurallar` / `kapatinca_iyilesen`**
8. **VAL-06 `off_u_gecen`** — boşsa takip stopu bu dönemde katkı sağlamamış
9. **VAL-05 `yuzdelik`** — 50 civarı: strateji rastgele girişten ayırt edilemiyor. Yüksek yüzdelik tek başına
   yetmez; dağılımın genişliğine ve örneklem sayısına da bakılır

---

## 4. Olgunluk kapılarıyla ilişkisi

VAL raporu olgunluk kararının **girdisidir, kendisi değildir.** Kapılar (§9.3): ≥100 OOS işlem **veya** ≥90 gün,
DSR ≥ 0,95, PBO ≤ 0,2, maliyetli PF ≥ 1,2, düşüş limitleri — **artı** iki elle ölçüt: Demo-backtest tutarlılığı ve
kullanıcı onayı. Otomatik verilebilecek en iyi not `AUTO_PASSED`'dir; "geçti" kararı insana aittir.

**29.12.2026 uyarısı:** bu eşikler bugüne kadar hiç ölçülememişti. `karne` `closed_trades` bekliyordu ama backtest
raporu bu anahtarı hiç yazmıyordu ve ledger'ın maliyet alanı adı tutmuyordu (`fees_usdt` ≠ `fee_usdt`); gerçek
raporlarda beş testin beşi de UNRATED dönüyordu. İkisi de düzeltildi. Ders: "araç var" ile "ölçüldü" aynı şey
değildir — rapor biçimi gerçek veriyle denenmeden hiçbir şey doğrulanmış sayılmaz.

---

## 5. Yeni varyant eklerken

- [ ] `BacktestSpec`'e alan ekle (gerekiyorsa) ve **koşunun en başında** doğrula: ucuz kontrol, ayar/katalog
      okunmadan önce. Yanlış varyantla dakikalarca koşup sonunda hata vermek kabul edilemez.
- [ ] Üretim davranışını değiştirme: yeni alanın varsayılanı canlıdaki davranış olmalı (`signal_delay_bars = 0`
      gibi).
- [ ] Kullanıcının ayar dosyalarına **yazma**: koşu geçici kopya üzerinde yapılır.
- [ ] `val.kosu_maliyeti` içine koşu sayısını ekle, yoksa VAL-04 bütçesi yanlış hesaplar.
- [ ] `karsilastir()` kullan: yüzde değişim + işaret dönmesi + UNRATED ayrımı tek yerde.
- [ ] Eşik önerme, karar verme, ayar değiştirme.
- [ ] Testte **gerçek** rapor biçimini kullan (`closed_trades`, `fees_usdt`, `notional_usdt`, `duration_ns`) —
      uydurma anahtarla yazılan test hiçbir şey doğrulamaz.
