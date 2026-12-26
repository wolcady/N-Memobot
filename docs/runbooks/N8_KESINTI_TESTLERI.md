# N8-02 — Kesinti testleri (adımlar + ölçüm)

Kesintiyi **kullanıcı** yapar (bot yeniden başlatma / Demo emri kararı kullanıcının). Ölçüm salt okunurdur:
`python -m nmemobot n8-kesinti` defteri, N1 metriklerini ve bekçi olaylarını okur, hiçbir ayarı değiştirmez.
Sonuçlar `data\reports\n8_kesinti_KT-*.json`; `n8-rapor` kabul tablosundaki "kesinti testleri (N8-02)" satırı bunlardan dolar.

## Ön koşul (her test için)
- Bot çalışıyor, `n8-kontrol` KALDI vermiyor. **En az bir açık, korumalı pozisyon** olması testi anlamlı kılar
  (stopun borsada kaldığını görmek için). Yoksa test yine yapılır; "stop yerinde" satırı elle bakılmaz.
- Başlangıç ve bitiş saatini dakika hassasiyetiyle not et (İstanbul saati).
- Kesinti sırasında UI'dan ayar değiştirme; kill switch kapalı.

## KT-1 İnternet kopması
1. Not al: başlangıç saati. Ağ bağdaştırıcısını kapat (Denetim Masası › Ağ bağlantıları › Ethernet › Devre dışı bırak)
   ya da kabloyu çek. İki süre: **kısa 60 sn** (sağlık eşiği 120 sn altı) ve **uzun 10 dk** (WS + listenKey yeniden bağlanma).
2. Süre dolunca bağdaştırıcıyı aç. Not al: bitiş saati.
3. Binance Demo web'de açık pozisyonun reduce-only STOP emrine bak (kesinti boyunca borsada kalmalı).
4. 30 dk sonra ölç:
   ```
   .\.venv\Scripts\python.exe -m nmemobot n8-kesinti --test KT-1 --baslangic "2026-12-27 10:00" --bitis "2026-12-27 10:10"
   ```

## KT-2 PC yeniden başlatma
1. Not al: başlangıç saati. Başlat › Yeniden başlat (botu elle durdurmadan; ani kapanma benzetimi).
2. Not al: bitiş = Windows masaüstünün açıldığı an.
3. Otomatik başlatma: `scripts\N_MEMOBOT_OTOBASLAT_KUR.bat` (bir kez; yönetici izni + Windows şifresi yalnız Windows
   penceresine). Zamanlanmış görev PC açılışından 60 sn sonra bekçiyi **oturum açmadan** başlatır. Durum:
   `powershell -File scripts\otobaslat.ps1 durum`. Test: yeniden başlattıktan sonra **oturum açmadan** 3 dk bekle,
   sonra aç (bot açılıştan itibaren çalışıyor olmalı; "bot kendiliğinden başladı").
4. 30 dk sonra `n8-kesinti --test KT-2 ...`. Ek bak: saat farkı düzeltmesi (`clock_offset` olayı), açık pozisyonların
   yeniden bağlanınca "korumalı" görünmesi, dış pozisyon uyarısı olmaması.

## KT-3 Binance bakımı / borsa erişilemez
- **Gerçek bakım**: Binance duyurusundaki bakım penceresinde bot çalışırken ölç (başlangıç/bitiş = duyuru saatleri ya da
  bağlantının koptuğu/geri geldiği an, günlükten).
- **Benzetim** (bakım beklemeden; internet açık, yalnız botun Python'u engellenir — Telegram da engellenir):
  ```
  New-NetFirewallRule -DisplayName "NM-KT3" -Direction Outbound -Action Block -Program "C:\Bots\N-Memobot\.venv\Scripts\python.exe"
  # 5 dk bekle
  Remove-NetFirewallRule -DisplayName "NM-KT3"
  ```
  (Yönetici PowerShell. Kural kaldırılmadan bot bağlanamaz; bitişte mutlaka kaldır.)
- 30 dk sonra `n8-kesinti --test KT-3 ...`.

## Kabul (her test)
| Ölçüt | Eşik | Kaynak |
|---|---|---|
| Veri akışı döndü | bitişten sonra her süreçte dakika metriği: KT-1/KT-3 ≤ 300 sn, KT-2 ≤ 600 sn | `data\metrics\n1_*.jsonl` |
| Çözülmemiş mum boşluğu | 0 (her `gap` için `gap_filled`, `pending_gaps` 0) | N1 olayları |
| Korumasız / mutabakat hatası | 0 (`unprotected_close`, `external_position`, `order_rejected`, `order_denied`, PROTECTION kapanışı) | defter |
| Açık pozisyonlar korumalı | ölçüm anında hepsi "protected" | `status\execution.json` |
| Bekçi çökmesi | 0 (UPDATED hariç) | `bekci_state.json` |
| (KT-2) Bot kendiliğinden başladı | `started_ms` ≥ kesinti başlangıcı | `status\execution.json` |
| Elle | Binance'te STOP yerinde; Telegram "yanıt vermiyor" + "düzeldi" (açıksa) | kullanıcı |

Sonuç `BEKLİYOR` = 30 dk gözlem penceresi dolmadı, sonra yeniden çalıştır. `VERİ YOK` geçti sayılmaz.
Üç test GEÇTİ olunca N8-02 kapanır.
