# Çalışma biçimi (Claude ↔ kullanıcı)

Ürün kuralları ayrı dosyada: [KURALLAR.md](KURALLAR.md). Burası **nasıl çalıştığımız**.

## Dil ve üslup
- Kullanıcı: wolcady ("Memo"). Yanıtlar **Türkçe**, kısa ve net. Kod yorumları, rapor ve günlük metinleri de Türkçe.
- Token ekonomik çalış: yalnız o işe gereken dosyayı aç, eski repoyu toptan okuma.
- Sicil/yönetişim kayıtlarında kısa yaz: karşılanan maddeyi kısaca yazıp kapat; kapanmayan bir kalem sıradaki işi bloke etmez.

## Taşıma: olduğu gibi değil, sadeleştirerek
Kullanıcı kuralı (28.12.2026): eski bottan (`wolcady/Memobot`) kod taşınırken **daha sade, daha işlevsel ve daha
stabil** hale getirilir — satır satır kopyalamak amaç değil. Taşımada: ölü dal ve kullanılmayan parametreler atılır,
tekrar eden mantık tek yere toplanır, gizli varsayımlar açık hale getirilir, hata yolları (eksik veri, bozuk dosya,
erişilemeyen kaynak) belirgin yazılır. Davranış değişmez: matematik, eşikler ve risk kuralları aynı kalır; değişirse
kullanıcı kararı gerekir. Kaynak başlığı (`Kaynak: <repo> <yol> @ <commit>`) korunur ve türü **SADELEŞTİRİLDİ** ya da
**UYARLANDI** yazılır; `registers/N_PORT_REGISTER.json` `tools/kaynak_dokumu.py` ile tazelenir.

## Arayüz önce bakılır
Kullanıcı kuralı (28.12.2026): **her şey arayüzden kontrol edilebilmeli, terminal gerekmesin.** Arayüz geniş
olduğu için yeni panel yazmadan önce mevcut olana bakılır — 28.12'de backtest ve optimizasyon koşusu zaten
arayüzdeydi, neredeyse ikinci kez yazılıyordu. Önce `registers/ui_inventory.json` ve `ui/` taranır, sonra eksik olan
eklenir; var olanın kusuru varsa düzeltilir, yenisi kurulmaz.

## Akış
- Çok adımlı işlerde onay beklemeden sıradaki işe devam; yalnız gerçekten kullanıcının kararını ya da eylemini
  gerektiren bir şey çıkınca dur.
- Her görevde önce karar yazılır: **HAZIR** (Nautilus yapıyor, yalnız ayar) · **TAŞI** (eski repodan kopyala + uyarla) ·
  **YENİ** · **ERTELE**. Karar + durum + sonuç + commit + testler `registers/N_TASK_REGISTER.json`'a işlenir.
- Atlanan ya da devredilen iş hedef görevine yazılır; ileri tarihli iş zamanlanmış göreve kurulur.
- Her faz sonunda `N_DEVAM.md` güncellenir ve kullanıcıya yeni sohbet promptu verilir.
- Gereksiz doğrulama yapılmaz: günlükte ya da çıktıda zaten görünen şey tekrar kontrol ettirilmez.

## Testler
- Claude yerelde değişen dosyaların testlerini koşar; tam set CI'da (Linux + Windows, her push) ve/veya kullanıcının
  makinesinde. **Çalıştırılmayan teste "geçti" denmez.**
- CI sonucu özetten okunur (tam log çekilmez):
  `gh api repos/wolcady/N-Memobot/actions/jobs/<id>/logs | grep -E "^FAILED|passed|failed"`.
- Yeni davranışın testi aynı commit'te gelir. Test adları ve gövdeleri Türkçe açıklanır.

## Commit
- Mesaj Türkçe, ilk satır kısa ve "ne değişti"; gövdede neden + etkilenen yerler.
- Mesaj sonu:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: <oturum kimliği/linki>
  ```

## Alt ajanlar
`.claude/agents/`: **architect** (plan, mimari, zor hata) · **coder** (varsayılan kod/test) · **grunt** (mekanik iş).
Değişmez kurallar hangi alt ajan çalışırsa çalışsın geçerlidir.

## Kullanıcının makinesi
- Bot WSL2'de çalışır; Claude oraya doğrudan komut gönderemez. Okuyabildiği yer: durum aynası klasörü
  (`NMEMOBOT_MIRROR_DIR`, Windows tarafında `C:\Bots\N-Memobot\data`) ve kullanıcının paylaştığı klasörler.
- Uzun ölçümler için zamanlanmış görev kurulur; sonuç kullanıcıya özetlenir.
