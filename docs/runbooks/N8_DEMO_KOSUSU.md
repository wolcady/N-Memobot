# N8 — Demo koşusu: stratejileri tek seferde açma + kabul ölçümü

Açma kararı **kullanıcının**. Bu belge ve `n8-kontrol` / `n8-rapor` komutları hiçbir ayarı değiştirmez.
Kurallar: yalnız Binance Demo (mainnet kilitli) · manuel teyit kapalı (bot otonom) · risk limitlerini yalnız kullanıcı (UI)
değiştirir · kill switch kendiliğinden sıfırlanmaz · yeni özellik kapalı/gölge · main'e yalnız tam test yeşil + "pushla".

## 1. Ön koşullar (hepsi tamam olmadan açılmaz)
| # | Koşul | Nasıl görülür |
|---|---|---|
| 1 | Dal zinciri main'de (n2 → n3 → n4 → n5 → n6), CI iki OS yeşil | GitHub Actions |
| 2 | N1 veri kabulü GEÇTİ | `python -m nmemobot n1-rapor --saat 24` |
| 3 | Demo ROUND_TRIP PASS (RT-001) | `data\ledger\tests_done.json` |
| 4 | S20 Demo'da tam döngü (giriş → takip stopu → çıkış) | İşlemler ekranı / defter |
| 5 | Geçmiş veri + katalog (Demo ~ backtest karşılaştırması) | `gecmis evren-arsivi`, `gecmis indir --semboller evren`, `gecmis katalog` |
| 6 | Telegram + günlük e-posta raporu açık (koşuyu uzaktan izlemek için) | UI Bildirimler / Rapor Merkezi |

## 2. Açma öncesi kontrol (hedef PC'de, bot çalışırken)
```
.\.venv\Scripts\python.exe -m nmemobot n8-kontrol
```
Çıktı her satır için GEÇTİ / KALDI / UYARI / BİLGİ / KULLANICI / VERİ YOK verir; KALDI ve VERİ YOK varsa "HAZIR DEĞİL".
KULLANICI satırı: risk limitleri — 21 strateji aynı anda açılacağı için **pozisyon sınırı, toplam risk, brüt maruziyet**
değerlerini gözden geçir (değiştirmek istersen UI › Ayarlar › Protection; bot değiştirmez).

Ayrıca bak (UI › Risk):
- Kill switch kapalı, düşüş/günlük kilit yok, korumasız ve bot dışı pozisyon yok, bekleyen teyit yok.
- Giriş korumaları, ortak takip stopu, haber kapısı (SHADOW), çok bacaklı S17/S19 (gölge), genişletilmiş risk politikası
  (OFF/SHADOW/ON) — hangi modda koşacağına sen karar verirsin; koşu sırasında değiştirmemek ölçümü temiz tutar.

## 3. Açma (tek seferde, tek commit)
1. `config/config.yaml` → `orders.execution.strategies_allowed`: 21 stratejinin tamamı, `strategies_enabled: true`.
2. Tek commit, CI yeşil → kullanıcı "pushla" → main. Bekçi 180 sn içinde çeker ve botu yeniden başlatır
   (yeniden başlatma kararı bu "pushla"dır).
3. Açılış anını not et (kabul penceresi buradan başlar).

## 4. İlk saat
- Günlükte `[NİYET REDDİ]` nedenleri (Risk, haber kapısı, korumalar) — ret normaldir, sessiz düşme olmamalı.
- İlk girişlerde Binance'te reduce-only MARK stop var mı (UI › İşlemler: "korumalı").
- Bekçi olayları: `Get-Content -Encoding UTF8 data\bekci.log -Tail 30`.

## 5. Kabul ölçümleri (plan §11 N8)
```
.\.venv\Scripts\python.exe -m nmemobot n8-rapor --gun 7
```
| Ölçüt | Eşik |
|---|---|
| Kesintisiz süre | pencerenin ≥ %98'i defter kaydıyla kaplı |
| Korumasız pozisyon | 0 (`unprotected_close` ve PROTECTION_FAILED kapanışı yok) |
| Mutabakat hatası | 0 (`external_position`, `order_rejected`, `order_denied`, `group_leg_failed`) |
| Bekçi çökme / yeniden başlatma | 0 (UPDATED hariç) |
| N1 veri kabulü | aynı pencerede GEÇTİ |
| Kesinti testleri (N8-02) | KT-1 internet, KT-2 PC yeniden başlatma, KT-3 Binance bakımı: üçü de GEÇTİ (`n8-kesinti`; adımlar `N8_KESINTI_TESTLERI.md`) |

Sonuç GEÇTİ → kullanıcı onayı → MS-N1. Koşu arka planda sürer; diğer işler görev dallarında devam eder, yalnız canary bekler.
Hatırlatıcı: koşu açıldığında 24 sa, 72 sa ve 7. gün `n8-rapor` kontrolü kurulur.

## 6. Geri dönüş
- Acil: UI kill switch (yeni giriş durur, kapanış serbest; kendiliğinden sıfırlanmaz).
- Stratejileri kapatmak: `strategies_enabled: false` tek commit → "pushla". Açık pozisyonlar stop/takip ile yönetilmeye devam eder.
