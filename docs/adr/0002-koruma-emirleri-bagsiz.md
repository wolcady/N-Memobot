# ADR 0002 — Koruma emirleri bağsız gönderilir

**Durum:** kabul (N2, 26.12.2026)

**Bağlam.** Giriş + stop + hedef, Nautilus'un bağlı emir listesiyle (OTO/OUO) gönderiliyordu. Binance USD-M
istemcisi bu listeyi reddediyor (`UNSUPPORTED_OCO_CONDITIONAL_ORDERS`); ilk Demo testi (RT-001) bu yüzden kaldı.
Ayrıca istemci `STOP_MARKET` emrini değiştirmeyi desteklemiyor ("only LIMIT orders").

**Karar.** Giriş tek emir olarak gider. Giriş dolunca stop ve hedef ayrı `reduce-only` emirler olarak gönderilir.
Pozisyon kapanınca kalan koruma emri iptal edilir (OUO yerine). Takip stopu iptal-yeniden gönder yöntemiyle
taşınır: önce yeni stop gönderilir, borsa kabul edince eskisi iptal edilir; her coinde tek stop kalır.
Kısmi dolumda koruma pozisyonun tamamına göre yeniden kurulur.

**Sonuç.** Pozisyon hiçbir anda korumasız kalmaz; buna karşılık koruma emirleri borsada bağımsız durur, bu yüzden
yetim emir denetimi (korumasız ve dış pozisyon bekçisi) zorunludur.
