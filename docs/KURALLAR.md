# Değişmez kurallar — tek kaynak

Bu dosya projenin **tek kural kaynağıdır**. Başka bir belgede kural tekrarlanmaz; oradan buraya bağlantı verilir.
Kaynak: kullanıcının kararları + plan §2 (eski `CLAUDE_NOTLAR.md` ve `MQTP_DEVAM.md`'den aktarıldı).
Bir kuralı yalnız kullanıcı değiştirir; değişiklik bu dosyaya ve `registers/N_TASK_REGISTER.json` → `rules_changes`
alanına tarihiyle yazılır.

Nasıl çalıştığımız (dil, onay, test, commit biçimi) ayrı dosyada: [CALISMA_BICIMI.md](CALISMA_BICIMI.md).

---

## 1. Para ve ortam
- **Mainnet kilitli; yalnız Binance Demo.** Kodda iki kilit: ayar doğrulaması (`core/settings.py`) ve
  `core/node.py → exec_environment()` (yalnız DEMO). Veri mainnet'in herkese açık akışından gelir (anahtarsız).
- **Demo'ya test emri yalnız kullanıcı onayıyla.**
- Botu yeniden başlatma kararı kullanıcınındır.
- API anahtarı/token **loglara, arayüze, rapora, repoya girmez**. Anahtarı kullanıcı yerelde girer
  (Linux: `~/.config/nmemobot/env`, chmod 600 · Windows: DPAPI). Anahtar sohbete de yazılmaz.

## 2. Risk ve emir
- **Risk onayı olmadan emir yok.** Her giriş niyeti `risk/engine.py`'den geçer.
- **Strateji Risk'i aşamaz**, boyutlandırma yapamaz, doğrudan emir gönderemez. Niyet üretir (`nm.strategy`),
  emri tek kapı gönderir: `execution/core.py`.
- **İkinci motor kurulmaz**: tek emir/risk/stop/backtest motoru vardır (Nautilus + bu paketler). Grafik, rapor ve
  araştırma kodu var olan motoru çağırır, kendi hesabını kurmaz.
- Kill switch yeni girişi durdurur, **kapanışı engellemez**, kendiliğinden sıfırlanmaz.
- **Düşüş kilidi canlıda yalnız elle açılır** (`risk-sifirla`). Backtest'te **uygulanmaz, yalnız sayılır**
  (28.12.2026 kullanıcı kararı): açacak kimse olmadığı için ilk kilit pencerenin geri kalanını ölçülemez hale
  getiriyordu. Rapor eşiğin kaç kez aşıldığını ve en kötü düşüşü yazar; diğer tüm risk kuralları backtest'te de
  aynen çalışır. Bayrak (`RiskState.dd_lock_enabled`) diske yazılmaz, arayüzden değişmez — canlı yol etkilenemez.
- Risk limitleri ve kullanıcının kayıtlı ayarları onaysız değişmez; değişikliği **yalnız kullanıcı** yapar (arayüzden,
  yukarı ya da aşağı). Bot ya da strateji değiştiremez.
- Stop genişlerse **miktar azalır** (risk sabit kalır).
- **Demo izin listesi iki kapının ikincisidir**: strateji AÇIK olsa bile listede değilse emir göndermez (sinyal
  üretir, gölgede kalır). Tek kaynak `data/settings/strategies_allowed.json`; dosya yoksa config'teki değer, dosya
  bozuksa **hiçbir strateji** (config'e düşülmez). Yalnız kullanıcı, yalnız bu bilgisayardan (127.0.0.1) ve onayla
  değiştirir; her değişiklik `strategies_allowed_history.jsonl`'a yazılır. Taşınmamış strateji listeye giremez.
- Araştırma/optimizasyon kodu emir gönderemez.

## 3. Yeni özellik
- Yeni özellik ayarla **KAPALI** gelir ve önce **gölgede** çalışır; ekonomik faydası kanıtlanmadan karara etki etmez.
- Aynı anda birden fazla doğrulanmamış değişiklik canlıya girmez.
- Genişletilmiş risk ölçümleri (RISK fazı) gölgede koşar ve veri üretir; karara etkisini **yalnız kullanıcı**,
  arayüzden açar (kullanıcı kararı, 26.12.2026).

## 4. Veri ve dürüstlük
- **Eksik veri sıfır sayılmaz**: UNRATED/UNKNOWN + gerekçe yazılır.
- **Fiyat, sonuç, test sonucu uydurulmaz.** Çalıştırılmayan teste "geçti" denmez.
- Arayüzde örnek veri `ÖRNEK` etiketlidir; veri yoksa `—` / `VERİ YOK` / `UNKNOWN` görünür.
- Piyasa verisi eksiksiz kalır: yük azaltmak için mesaj atlama/birleştirme yok.
- Mum sentezlenmez; strateji yalnız **kapanmış** mumları görür, eksik mumda strateji sıfırlanır (`strategies/tf.py`).

## 5. Dal ve dağıtım
- `main` = **botun çalıştırdığı dal**; bekçi yalnız onu izler. İşler görev dallarında yapılır.
- `main`'e birleştirme: **tam test yeşil + kullanıcının onayı**. (26.12.2026 kullanıcı kararı: testler yeşilse
  birleştirme için ayrıca sorulmaz; "şu saate kadar dokunma" gibi bir kısıt varsa ona uyulur.)
- Her `main` gönderimi bekçi üzerinden **botu yeniden başlatır**; uzun ölçüm sürerken bu bilinerek yapılır.
- Eski repo `wolcady/Memobot` **yalnız okunur** kaynaktır (mqtp @ 4513deb, UI ui-v2 @ fde4a57). Kopyalanan her dosya
  kaynak commit'iyle [ref/KAYNAK_KOPYALAR.md](ref/KAYNAK_KOPYALAR.md)'ye yazılır.
- **`wolcady/Memobot-Hisse`'ye asla dokunulmaz.**
- Repo public'tir (kullanıcı kararı 24.12.2026): gizli bilgi zaten Git dışıdır, `tools/tarama.py` her CI koşusunda
  anahtar/büyük dosya taraması yapar.

## 6. Kaynak bütçesi
- Ayrıntı: [ref/MQTP_DONANIM.md](ref/MQTP_DONANIM.md). Canlı süreç ≤ 4 GB RAM; ağır iş (backtest, optimizasyon)
  ayrı süreçte ve düşük öncelikle koşar.
- Aynı makinede hisse botu (MemoBot-Hisse) da çalışır: port ve zamanlanmış iş çakışması olmaz (arayüz portu 8787).

## 7. Ortam (27.12.2026 itibarıyla)
- Bot **WSL2 / Ubuntu 24.04** üzerinde çalışır (`~/n-memobot`), systemd kullanıcı servisi `nmemobot-bekci`.
  Gerekçe: Nautilus'un Windows sürümünde mum hacmi sınırı (~1,84e10) 19 coini evren dışı bırakıyordu — bkz.
  [adr/0003-wsl2-linux-calisma.md](adr/0003-wsl2-linux-calisma.md), [runbooks/WSL2_TASIMA.md](runbooks/WSL2_TASIMA.md).
  Windows kurulumu (`C:\Bots\N-Memobot`, `scripts\*.bat`) yedek yoldur.
- Durum dosyalarının Windows aynası: `core/mirror.py` (`NMEMOBOT_MIRROR_DIR`).
- Motor sürümü **nautilus_trader 1.231.0** sabittir; yükseltme ayrı görev + tam test + 24 saat kabul ister.
- Claude'un çalışma alanından Binance'e erişim yoktur: canlı bağlantı testleri yalnız kullanıcının makinesinde yapılır.
