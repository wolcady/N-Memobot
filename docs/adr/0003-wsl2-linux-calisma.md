# ADR 0003 — Bot WSL2 (Linux) üzerinde çalışır

**Durum:** kabul · uygulandı (27.12.2026 00:47; `Quantity` üst sınırı 3,4e13, evrenden elenen coin kalmadı)

**Bağlam.** Nautilus'un Windows sürümünde `Quantity` üst sınırı ~1,8e10. Yüksek hacimli 19 coin evrene alınamıyor,
BLESSUSDT'nin geçmiş bir 4 saatlik mumu (19,3 milyar adet) sınırı aştığı için o coinin 4 saatlik geçmişi gelmiyor.
Linux sürümünde sınır ~3,4e13.

**Karar.** Bot aynı makinede WSL2/Ubuntu altında çalışır. Windows kurulumu geri dönüş yolu olarak durur.
Sıcak veri ext4'te tutulur; küçük durum dosyaları Windows klasörüne aynalanır. İmzalı isteklerden önce saat
sapması denetlenir.

**Reddedilen seçenekler.** Ölçekli sanal coin tanımı (emir miktarı dönüşümü riskli), yalnız geçmişi kısaltmak
(19 coin yine dışarıda), Windows için 128 bit derleme (derleyici desteklemiyor).

**Sonuç.** Evren ~119 coine çıkar; platform değiştiği için N1 ölçümü Linux'ta kısa bir koşuyla tekrarlanır.
