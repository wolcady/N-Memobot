# ADR 0004 — Grafik strateji katmanı: gösterge yeniden yazılmaz

**Durum:** kabul (27.12.2026)

## Bağlam
Arayüzdeki işlem grafiklerinde stratejinin kendi çizgisi (Supertrend, AlphaTrend, Donchian bandı, VWAP, pivotlar,
FVG/order block alanları) görünmeli. İki yol vardı: (a) göstergeleri grafik tarafında yeniden yazmak, (b) stratejinin
kendi kodunu mumlar üzerinde yeniden koşturup değerlerini okumak.

## Karar
(b). `nmemobot/api/overlay.py` stratejinin **tek kullanımlık bir kopyasını** pozisyonsuz bağlamda mumlarla besler ve
çizilecek her şeyi onun içinden okur: `cond(...)` sayısal değerleri, gösterge nesnelerinin (`EMA/SMA/ATR/RSI/MFI/ADX`)
`update()` dönüşleri, `Pivots` çıktıları, alan listeleri (`fvgs/obs/zones/levels/setup`) ve `LONG/SHORT` sonuçları.
Stratejinin zaman dilimi ve üst zaman dilimi canlıdaki yolun aynısıyla (`tf.Agg` + `on_htf`) kurulur.

## Gerekçe
- "İkinci motor kurulmaz" kuralı (bkz. `docs/KURALLAR.md` §2) gösterge hesabı için de geçerlidir: ikinci bir formül
  kopyası zamanla canlıdan ayrışır ve grafik yanlış şeyi gösterir.
- Strateji dosyalarına dokunulmaz: sarmalama yalnız o geçici kopyada yapılır, karar üretilmez, hiçbir şey yazılmaz.
- Yeni strateji çoğu zaman tek satır kod yazmadan çizilir; çizilemeyen durumda sebep grafikte yazılır.

## Bedeli
- Grafik isteği stratejiyi yeniden koşturur (ısınma dahil birkaç bin mum): istek başına birkaç on milisaniye.
- Çizim, borsa mumlarından yeniden hesaplandığı için botun o an gördüğü doğrulanmış barlarla ufak farklar olabilir
  (veri mainnet'ten, emirler Demo'dan).

## Alternatif
Botun her barda gösterge değerlerini dosyaya yazması: canlı yola yazma yükü ve yeni bir durum dosyası getirirdi,
geçmişe dönük grafikler yine boş kalırdı. Reddedildi.
