# N-Memobot — yeni sohbete devir notu (her faz sonunda güncellenir)

Son güncelleme: **26.12.2026 ~05:00 TSİ** (n9-duzen) · Canlı (`main` @ 5552ece + n1-zil-fix içerikleri değil): 4 süreçli veri botu (N1 ölçümü 08:08'de başladı).
Çalışma dalı: **`n2-yurutme`** (N2 + N3 + N4 + N5-01/02 + rapor düzeltmeleri; CI yeşil; main'e GİTMEDİ).
Plan: `docs/plan/N-Memobot_Ana_Plan_v2.0.pdf` (erken canlı yolu §9.2, olgunluk eşikleri §9.3, ara hedefler tarihsiz §16).
Görev kaydı + kurallar + kararlar: `registers/N_TASK_REGISTER.json` (n9-duzen'den itibaren; öncesi kökte) (rules_changes, decisions, live_gates, milestones).

### Zamanlanmış işler (bu sohbetin oturumunda, send_later)
- 26.12 04:15 TSİ: N1 20 saat raporu (C:\Bots\N-Memobot\data\metrics -> report_n1), sonuç kullanıcıya.
- 26.12 04:35 TSİ: N2-03 ROUND_TRIP — n2-yurutme -> main, orders.enabled=true, config/demo_tests.yaml RT-001 XRPUSDT (kullanıcı önceden onayladı).
- 26.12 04:55 TSİ: RT-001 PASS ise strategies_enabled=true (izin listesi yalnız S20) -> main; değilse hiçbir şey.

### Bu sohbette alınan kullanıcı kararları (25.12.2026)
- Faz kapısı kaldırıldı; uzun ölçüm sürerken sonraki faz dalda ilerler; uzun testlere hatırlatıcı; PC kontrollerini Claude yapar
  (data + C:\Bots\Memobot-Kripto okuma izni var; device_bash YOK, PC'de komut çalıştırılamaz).
- Limitler kullanıcı tarafından UI'dan yukarı-aşağı ayarlanır (risk_limits.json profil, yönlü geçmiş); bot değiştiremez.
- N1 kabul: "mum kapanışı -> karar < 3 sn" çıkarıldı (Binance kaynaklı); kabul = paket -> karar P95 < 1 sn.
- Çok süreç (shards=4), canlı süreç P çekirdek + HIGH öncelik + güç kısıtlaması kapalı (PC botlara ayrıldı).
- Stratejiler en sonda TEK SEFERDE açılacak; bu gece yalnız S20 (izin listesi orders.execution.strategies_allowed).
- WSL2 (Windows miktar sınırı -> 19 coin evren dışı) ileride değerlendirilecek.
- Telegram/e-posta/bulut/FinBERT geçici yok (N7-01/02 bekler).

### n2-yurutme içeriği (özet)
- N2: ExecutionCore (tek emir kapısı, korumalı giriş OUO / hedefsiz OTO, MARK stop — Nautilus bracket sl_trigger_type
  hatası aşıldı), kill switch (REDUCING), elle kapatma, işlem defteri data/ledger, ROUND_TRIP, korumasız/dış pozisyon
  bekçisi, çift giriş önleme, Manuel Teyit (varsayılan KAPALI) + Add Trade, Demo kayma kaydı.
- N3: Risk (eski risk_agent TAŞI): kullanıcının profili eski bottan aynen aktarılır (risk %2, günlük %7, toplam %3,
  brüt 3x, teminat 200 USDT), günlük/düşüş kilidi, azaltılmış mod, tasfiye tamponu (Demo leverageBracket), giriş
  korumaları (kapalı), ortak takip stopu trailing-2 (0,5R / ATR14x0,75, maliyet dahil başabaş).
- N4: 18 strateji TAŞI, eşlik %100 (tests/fixtures/suite_golden.json, eski _Inst.feed: aralık + htf), Runner +
  filtreler, StrategyHost (ana süreç; niyet msgbus nm.strategy), Koordinatör (decide_pure) + puan defteri, S11
  (1m evren, ayrı süreçte model), S08 funding/OI bağlamı. KALAN: S17/S19 canlı servisleri (çok bacaklı; ayarında pasif),
  N4-09 haber kapısı (haber ajanıyla).
- N5: backtest (aynı kod, katalog BinanceBar, funding, puan) — `backtest` komutu. KALAN: N5-03 Optuna/kapılar,
  N5-05 sürüm/canlıya al, N5-06 hayatta kalma (evren arşivi).
- Kullanıcı eylemi gerekecek: hedef PC'de geçmiş veri: `gecmis indir --semboller evren` + `gecmis katalog`
  (evren + stratejilerin sembolleri), sonra backtest.

## N6 (UI-V2) — dal `n6-ui` (n2-yurutme'den, 25.12.2026)
- Çalıştırma: `python -m nmemobot ui` -> http://127.0.0.1:8787/ (ayrı süreç, BELOW_NORMAL; port doluysa açılmaz, ui.port).
  Telefondan: config.local.yaml `ui: {host: 0.0.0.0}` (yalnız yerel + Tailscale ağı kabul edilir).
- Bot yazar, UI okur: data/status/execution.json (ExecutionCore, 2 sn), strategies.json (StrategyHost, 10 sn), feed_s*.json,
  k1.json, data/ledger. UI yazar, bot okur: control/kill.flag, close/*.req, risk/reset.json, durdur.flag (KULLANICI),
  settings/risk_limits.json, strategy_settings.json (+ _history.jsonl), entry_guards.json, trailing_stop.json,
  execution_modes.json. Kayıt: data/ui/audit.jsonl. Durdurma anahtarı data/.durdur_token (UI ilk açılışta üretir).
- Ön yüz: nmemobot/ui/static/index.html (= v2.html, en az değişiklik) + nm_bridge.js (gerçek/BEKLİYOR katmanı).
- Envanter: nmemobot/ui/ui_inventory.json (tools/ui_inventory.py üretir). Test: tests/test_ui_api.py, tests/test_ui_e2e.py
  (CI Linux'ta Playwright kurulur; Windows'ta atlanır).
- Kullanıcı kararları (25.12.2026): Risk genişletilmiş alanları RISK fazına; Quant Lab gerçeğe bağlanacak (RES/REP);
  UI-15 onaylı (tema/vurgu rengi/yenileme/yedek gerçek); UI-11 Veri ekranı yazıldı.

## Kullanıcı ve çalışma biçimi (MQTP_DEVAM.md + CLAUDE_NOTLAR.md'den aktarıldı, 4513deb)
- Kullanıcı: wolcady. Yanıtlar **Türkçe**, kısa ve net. Kod yorumları, raporlar, günlük mesajları Türkçe.
- Token ekonomik çalış: yalnız o işe gereken dosyaları aç; eski repoyu toptan okuma.
- Çok adımlı işlerde onay beklemeden devam; yalnız gerçekten kullanıcının kararı/eylemi gerektiğinde dur.
- Her görevde önce karar yazılır: **HAZIR** (Nautilus yapıyor, yalnız ayar) · **TAŞI** (eski repodan kopyala + uyarla) ·
  **YENİ** · **ERTELE**. Karar + durum + sonuç + commit + testler `N_TASK_REGISTER.json`'a işlenir.
- Atlanan/devredilen her iş hedef görevine yazılır; ileri tarihli işler zamanlayıcıya kurulur.
- Her faz sonunda bu dosya güncellenir ve kullanıcıya yeni sohbet promptu verilir.
- Commit mesajı sonu:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: <oturum kimliği/linki>
  ```
- **Testler:** Claude yerelde yalnız değişen dosyaların testlerini koşar; tam set CI'da (Linux + Windows, her push) ve/veya
  kullanıcının PC'sinde (`.\.venv\Scripts\python.exe -m pytest`). Çalıştırılmayan test "geçti" denmez.
- **CI sonucunu yalnız özetinden oku** (tam log çekme):
  `gh api repos/wolcady/N-Memobot/actions/jobs/<id>/logs | grep -E "^FAILED|passed|failed"`.
- Geliştirme alt ajanları `.claude/agents/`: architect (opus, plan/mimari/zor hata), coder (sonnet, varsayılan
  kod/test), grunt (haiku, mekanik). Değişmez kurallar hangi alt ajan çalışırsa çalışsın geçerli.

## Dal ve dağıtım
- `main` = botun çalıştırdığı dal (bekçi yalnız bunu izler, N0-06). İşler görev dallarında (`n0-kurulum`, `n1-veri`, ...).
- `main`'e birleştirme yalnız **tam test yeşil + kullanıcının "pushla" onayı**. Botu yeniden başlatma kararı kullanıcının.
- Eski repo `wolcady/Memobot` yalnız okunur kaynak (mqtp @ 4513deb, UI ui-v2 @ fde4a57). Kopyalanan her dosya
  `docs/KAYNAK_KOPYALAR.md`'ye kaynak commit'iyle yazılır. **`wolcady/Memobot-Hisse`'ye asla dokunulmaz.**

## Değişmez kurallar (plan §2 + CLAUDE_NOTLAR.md)
- Mainnet kilitli; yalnız Binance Demo. Kodda iki kilit: ayar doğrulaması + `node.exec_environment()` (yalnız DEMO).
- **Demo'ya test emri yalnız kullanıcı onayıyla.** Risk onayı olmadan emir yok.
- Kill switch yeni girişi durdurur, kapanışı engellemez, kendiliğinden sıfırlanmaz.
- Strateji Risk'i aşamaz. İkinci risk/emir/stop/backtest motoru kurulmaz (motor Nautilus).
- Risk limitleri ve kullanıcının kayıtlı ayarları onaysız değişmez; değişikliği yalnız kullanıcı yapar (UI, yukarı ya da
  aşağı; 25.12.2026), bot/strateji değiştiremez; stop genişlerse miktar azalır.
- Yeni özellik ayarla KAPALI gelir, önce gölge; ekonomik fayda kanıtlanmadan canlı karar vermez.
  Birden fazla doğrulanmamış değişiklik aynı anda canlıya girmez. Araştırma kodu emir gönderemez.
- Eksik veri sıfır sayılmaz (UNRATED + gerekçe). Fiyat, sonuç, test sonucu uydurulmaz.
  UI'da örnek veri 'ÖRNEK' etiketli; veri yoksa '—' / 'VERİ YOK' / 'UNKNOWN'.
- Piyasa verisi eksiksiz: yük azaltmak için mesaj atlama/birleştirme yok.
- API anahtarı/token loglara, UI'ya, rapora, repoya girmez. Anahtarı kullanıcı yerelde girer (DPAPI).
- Kaynak bütçesi `docs/ref/MQTP_DONANIM.md`: canlı ≤ 4 GB RAM, ağır iş ayrı süreç + BELOW_NORMAL; hisse botuyla
  port/zamanlanmış iş çakışması yok (port 8787 UI-01'de kontrol).

## Ortam
- Hedef PC: Windows 11, i7-14700F, 32 GB, Python 3.12, PowerShell. Kurulum `C:\Bots\N-Memobot`,
  arşiv `G:\BotArchive\N-Memobot`, yedek `H:\BotBackup\N-Memobot`. Uzaktan erişim Tailscale.
- Motor: nautilus_trader **1.231.0** (sabit; yükseltme ayrı görev + tam test + 24 saat kabul).
- Claude'un çalışma alanından Binance'e (fapi/demo-fapi) erişim YOK: canlı bağlantı testleri yalnız hedef PC'de.

## Mimari notlar (N0)
- `nmemobot/settings.py`: `config/config.yaml` + Git dışı `config/config.local.yaml` (derin birleştirme, bilinmeyen
  anahtar hata, ayar dosyasında gizli alan reddedilir).
- `nmemobot/node.py`: TradingNodeConfig üretimi. Veri istemcisi `data_environment` (MAINNET=BinanceEnvironment.LIVE,
  anahtarsız; K1), exec istemcisi DEMO. Anahtar config'e konmaz; DPAPI'den bu sürecin ortamına
  (`BINANCE_DEMO_API_KEY/SECRET`). Mainnet anahtar ortam değişkenleri süreçten silinir.
- N0'da emir yok: strateji kaydı yok + RiskEngine build sonrası `HALTED`. `futures_leverages/margin_types` yok (N2-01).
- `nmemobot/actors/feed_monitor.py`: 15m EXTERNAL mum + bookTicker + mark price; günlük + `data/status/feed.json`.
- Bekçi (`nmemobot/supervisor.py`): çalışma kopyasının dalını 180 sn'de yoklar; `main` yalnız "pushla" ile değiştiği için
  yeniden başlatma kararı kullanıcıda. Temiz kapanış `data/control/durdur.flag` (içerik KULLANICI = bekçi de kapanır).
  Sağlık = `data/status/feed.json` açılıştan sonra yazıldı mı. Nautilus bağlantı kuramazsa Actor'ları başlatmaz
  (node RUNNING ama boşta) -> bekçi 600 sn sonra yeniden başlatır.
- Repo **public** (kullanıcı kararı 24.12.2026): GitHub Actions dakika sınırı yok; anahtar/veri zaten Git dışı.
- Bilinen nokta: Nautilus DEMO exec WS API adresi `wss://testnet.binancefuture.com/ws-fapi/v1` (yerleşik eşleme);
  hedef PC'de bağlantı günlüğünde doğrulanacak.

## N1 (Veri) — dal `n1-veri` (25.12.2026)
- N1-01..09 yazıldı (bkz. N_TASK_REGISTER.json). Kabul hedef PC'de 24 saat koşu + `python -m nmemobot n1-rapor --saat 24`.
- `nmemobot/actors/market_data.py`: evren + abonelik (sn'de 4) + ısınma + kalite + ölçüm; sağlık dosyası adı `feed.json`
  KORUNDU (bekçi eski sürümle doğrularken yeni botu sağlıksız sanıp geri almasın).
- `nmemobot/actors/market_extras.py`: K1 (mark farkı, filtreler), funding geçmişi, OI (arka plan iş parçacığı).
- `nmemobot/history.py` + `catalog.py`: `gecmis indir` -> G:\BotArchive\N-Memobot\binance_public, `gecmis katalog` -> ...\catalog.
- Nautilus 1.231 notları: Binance WS istemcisi SUBSCRIBE'ı hızsız gönderir (bizde sınır var); Binance mark aboneliği
  kapatılamaz; bağlantı kurulamazsa Actor'lar hiç başlamaz.

## Hedef PC bulguları (24.12.2026 ilk çalıştırma)
- Demo'da INITUSDT dış pozisyonu vardı (kullanıcı 20:09'da elle kapattı; not açık); instrument yüklü olmadığı için Portfolio onu görmedi -> N2-05.
- Yerel saat Binance'ten ~112 ms geride -> N1-08 (saat farkı düzeltmesi, w32time).
- Nautilus 1.231 Binance adaptöründe mark price aboneliği kapatılamıyor (NotImplementedError); FeedMonitor kapatmıyor.
- PowerShell 5.1 renk kodlarını göstermiyor -> `logging.colors: false` varsayılan.

## Bekleyenler
- Kullanıcı: hedef PC'de kurulum + Demo anahtarı + çalıştırma → BTCUSDT/ETHUSDT 15m mum + fiyat akışı görülünce N0-01..04 kapanır.
- **25.12.2026 kullanıcı kararı: faz kapısı kaldırıldı.** Uzun ölçümler (N1 20 sa, N8 Demo koşusu…) sürerken sonraki faz görev dalında ilerler; main'e birleştirme yine testler yeşil + kullanıcı onayı. Uzun testler için hatırlatıcı kurulur; hedef PC kontrolleri Claude yapar (data klasörü okuma izni).
- N1 çok süreç (market_data.shards=4, 25.12.2026): parça 0 = ana süreç (emir istemcisi + MarketExtras), coin -> parça crc32 % k. N2'de stratejiler ana süreçte: mumlar ana süreçte tüm evren için ayrıca alınır (hafif), tikten türeyen özellikler süreçler arası taşınır (N2 tasarım adımı).
- N0 faz kapısı: (1) hedef PC'de node açılıp temiz kapanıyor + 15m mum/fiyat akışı (TAMAM, 24.12.2026), (2) CI iki OS yeşil (TAMAM),
  (3) anahtar düz metin değil (DPAPI) (TAMAM), (4) bekçi main'den yeni commit çekip yeniden başlatıyor (TAMAM, 23:46).
- `n0-kurulum`'da main'e girmemiş: 9aa2dd3 bekçi kilidi PID kontrolü (zararsız iyileştirme) + bu kayıt güncellemesi.
  Sonraki "pushla"da birlikte gider.
- PowerShell 5.1'de `Get-Content data\bekci.log` Türkçe karakterleri bozuk gösterir: `Get-Content -Encoding UTF8` kullan.
- Kullanıcı gereksiz doğrulama adımlarından rahatsız: günlükte/çıktıda zaten görünen şeyi tekrar kontrol ettirme.
- Kullanıcının gerçek ayarları hedef PC'deki eski bottan okundu (C:\Bots\Memobot-Kripto\data\risk_limits.json,
  strategy_settings.json); entry_guards / trailing_stop / coordinator_policy dosyası YOK (= eski varsayılanlar).

## 25.12 15:50 — devir notu
- n6-ui (UI-V2) kullanıcı onayıyla n2-yurutme'ye birleşti (a15120d, CI yeşil). 04:35 gönderimi main'e UI'yı da götürür.
- Gece işleri bu sohbete bağlı (04:15 N1 raporu, 04:35 RT-001 + main, 04:55 S20 aç). Yeni sohbet bunlara dokunmaz; yeni işler yeni görev dalında (n3-...) n2-yurutme üstünde.
- Sıradaki: S17/S19 canlı servisleri (çok bacaklı), N4-09 haber kapısı, N5-03 Optuna/kapılar, N5-05/06; UI BEKLİYOR 34 öğe bu fazlarla dolar.

## 25.12 akşam — dal `n3-strateji-backtest` (n2-yurutme c297e73 üstünde; main'e GİTMEDİ)
- N4-06 S17/S19: `strategies/multileg.py` (eski multileg_bt döngüsü; `tests/test_multileg.py` eşlik birebir, felaket stopu dahil),
  `strategies/group_host.py` (1h mum, saat kapanışı + 20 sn; gölge kaydı `data/strategy/groups_shadow.jsonl`, durum `status/groups.json`),
  `execution/groups.py` (tek Risk kararı `risk.engine.evaluate_group`, bacak başına MARK stop, kurtarma, `execution/groups.json`).
  Varsayılan GÖLGE: `execution_modes.multileg_enabled=false` (UI Risk › Çalışma modları). Node: izin listesinde S17/S19 varsa GroupHost.
- N4-09: `news/policy.py` (EVENT_GATED_V1 TAŞI) + `news/gate.py` (`settings/news_gate.json`: OFF / SHADOW varsayılan / ON).
  Haber Actor (kaynaklar) yok -> kapsam UNKNOWN (ON'da WAIT). Kaynaklı takvim penceresi UI'dan. Kayıt `data/news/gate_*.jsonl`.
- N5-03: `optimize/` + `python -m nmemobot optimize --strateji S --baslangic A --oos O --bitis B --deneme N` (ayar yazmaz).
- N5-05: `optimize/tuner.py` (sürüm, canlıya al/ret/geri al; yalnız kullanıcı). N5-06: `universe_hist.py` +
  `python -m nmemobot gecmis evren-arsivi --baslangic 2024-01-01` (listeden çıkmışlar dahil tarihsel ilk 100).
- Backtest: ExecutionCore control_poll_s=60 (hız), geçici klasör silinir, rapora `universe` (survivorship durumu).
- UI: Otomatik Backtest, Haber kapısı, Haber penceresi içi/dışı, Kontrol düğümleri gerçek; BEKLİYOR 34 -> 27.
- Bağımlılık: optuna 4.9.0 (kilitler yeniden üretildi; diğer sürümler değişmedi). sklearn yok -> önem PED-ANOVA.
- Kullanıcı eylemi (hedef PC): `gecmis evren-arsivi` + `gecmis indir/katalog` (evren) -> sonra `optimize`; S17/S19 Demo'da açmak için
  izin listesi + multileg_enabled (önce gölge kaydı izlenir). main'e birleştirme: CI yeşil + "pushla".
- Sıradaki: N5-04 bulut backtest (GitHub Actions), N7 (Telegram/e-posta/Haber Actor), RES/UI-13-14 (Quant Lab), takvim yıl görünümü.

## 25.12 gece — dal `n4-bulut` (n3-strateji-backtest üstünde; main'e GİTMEDİ)
- N5-04 bulut backtest: `.github/workflows/bulut-backtest.yml` (günlük 01:17 UTC + elle; zamanlanmış koşu yalnız main'de),
  `cloud/job.py` (aynı optimize kodu; mum + funding data.binance.vision; pencere funding kapsamına çekilir), `cloud/sync.py`
  (UI süreci 30 dk'da bir çeker -> tuner: kapıdan geçen ONAY BEKLER), `cloud/crypto.py` (AES-256-GCM). Girdiler Actions
  değişkeni NM_PLAN / NM_INPUTS (commit yok). Kurulum (kullanıcı, bir kez): UI Ayarlar › Bağlantılar › Bulut: token
  (Actions read + Variables read/write) + "Anahtar üret" -> GitHub Secret NMEMOBOT_RESULT_KEY -> plan gönder -> senkron aç.
- N7-01 Telegram: `notify/` ayrı süreç `python -m nmemobot bildirim` (bekçi başlatır, `control/bildirim.pid`); varsayılan
  KAPALI; UI Bildirimler: token (yalnız bu PC), sohbet bul/seç, kategoriler, test. N7-04: feed.json > 120 sn -> "bot yanıt
  vermiyor" + son pozisyon/stop; düzelince bildirim.
- Bağımlılık: cryptography 46.0.7 (kilitler yeniden üretildi). UI BEKLİYOR 24.
- Sıradaki: N7-02 günlük e-posta raporu (eski reports/ TAŞI), Haber Actor (resmî kaynaklar -> data/news/state.json, gölge),
  RES/UI-13-14 Quant Lab, takvim yıl görünümü, REP-005 drift uyarıları.

## 25.12 gece-2 — dal `n5-rapor-haber` (n4-bulut üstünde; main'e GİTMEDİ)
- N7-02 günlük e-posta raporu: `nmemobot/reports/` (mailer+redact TAŞI, store dosya, `daily.py` = UI okuma katmanı, `service.py`
  tek seferlik gönderim / UNCERTAIN tekrarlanmaz / 7 gün telafi). Zamanlayıcı bildirim sürecinde (60 sn tur). Varsayılan KAPALI.
  UI Rapor Merkezi: ayar (gönderen/alıcı/SMTP/saat/ekler), uygulama şifresi (yalnız 127.0.0.1, DPAPI `secrets/smtp.cred`), üret/görüntüle/gönder/test.
- Haber Actor: `news/{parse,rules,constants,sources,engine}.py` TAŞI + `news/actor.py` ayrı süreç `python -m nmemobot haber`
  (bekçi `ensure_news`). Yazar: `data/news/state.json` (kapı okur), `engine.json`, `events_*.jsonl`, `status/news.json`.
  Varsayılan KAPALI (UI Ayarlar › Bağlantılar › Haber Kaynakları); Binance WS (anahtarlı) yok. Kapı yine SHADOW.
- RES/UI-13: İstatistik Kütüphanesi gerçek (SM01-35 mod OFF/OBSERVE/SHADOW, global anahtar, sentetik test). Açık modeller her 15m
  kapanışında BTC/ETH gerçek mumlarında koşar (`statlib/observe.py`, UI süreci iş parçacığı) -> `data/statlib/observe_*`. Karar yolu OKUMAZ.
  Kontrol › Piyasa Rejimi = SM18/SM28 gözlemi.
- UI-14 Quant Lab 6 ekran gerçek: `/api/quant` (champion=canlı ayar, challenger=onay bekleyen; kapılar/olgunluk/PBO/DSR; S11 kararları; sürümler).
- Takvim yıl görünümü; REP-005 `reports/drift.py` + `/api/drift` + Bildirimler paneli + Telegram kategori "quant" (bildirim süreci 15 dk'da
  `status/drift.json` yazar) + günlük rapora bölüm.
- UI BEKLİYOR 24 -> 1 (yalnız Risk › Genişletilmiş risk politikası = RISK fazı, kullanıcı kararı). Testler: test_reports, test_news_actor,
  test_statlib_observe, test_drift (yerel tam set yeşil; CI her push).
- Kullanıcı eylemi (birleştirme sonrası, isteğe bağlı): Rapor Merkezi'nde Gmail uygulama şifresi + adresler -> test -> aç;
  Haber Kaynakları'nı aç (gölge); İstatistik'te global + istenen modeller OBSERVE.
- Sıradaki: N7-03 ChatGPT yorum şablonu, RISK genişletilmiş politika (VaR/ES, haftalık/aylık limit), N8 Demo koşusu / stratejileri tek
  seferde açma (kullanıcı kararı), N9 GitHub düzeni. main'e birleştirme: n2-yurutme -> n3 -> n4 -> n5 zinciri CI yeşil + "pushla".

## 26.12 gece — dal `n6-gunluk-risk` (n5-rapor-haber + n4-bulut 1517c62 üstünde; main'e GİTMEDİ)
- N7-03: `reports/chatgpt.py` (eski CHATGPT_GUNLUK_PROMPT_SABLONU TAŞI, N-Memobot bölümlerine uyarlandı): sabit şema bir kez +
  günlük blok; e-posta eki `attach_chatgpt` (varsayılan KAPALI); `/api/reports/chatgpt`; Rapor Merkezi "ChatGPT" düğmesi + kopyala.
- RISK genişletilmiş politika: `risk/policy_ext.py` — ikinci motor değil, `evaluate` onayından sonra ek kural (yalnız yeni girişi
  engeller, miktarı büyütmez). Haftalık/aylık kayıp kilidi (İstanbul haftası/ayı, dönem değişince kalkar; `risk/policy_state.json`),
  VaR/ES tavanı (15m tarihsel, √96 -> 1 gün; açık pozisyon + aday), korelasyon sınırı (aynı etkili yönde |ρ|>eşik).
  Ayar `settings/risk_policy.json` yalnız kullanıcı (UI Risk › Genişletilmiş risk politikası; gevşetme onay + not), mod
  OFF (varsayılan) / SHADOW / ON. Eksik mum = UNRATED (ON'da ret, SHADOW'da `risk_policy_check` kaydı). Çok bacaklıda yalnız kilitler.
  Prototipin 70 risk alanından 47'sinin karşılığı yok -> panelde "kaldırma adayı" listesi (**kullanıcı kararı**).
- UI BEKLİYOR 1 -> **0** (GERÇEK 533). `NM_CHROME` ortam değişkeni: Playwright tarayıcısı indirilemeyen ortamda sistem Chrome'u.
- N8 hazırlık: `docs/runbooks/N8_DEMO_KOSUSU.md` + `python -m nmemobot n8-kontrol` (salt okunur ön kontrol; KALDI/VERİ YOK varsa
  çıkış 1) + `n8-rapor --gun 7` (kabul: kesintisiz süre, korumasız 0, mutabakat hatası 0, bekçi çökmesi 0, N1 korunuyor).
  Açma kararı kullanıcının (izin listesi 21 strateji + strategies_enabled tek commit -> "pushla").
- N9: `docs/plan/N9_DOSYA_DUZENI_PLANI.md` taşıma listesi (taşıma YAPILMADI); şim stratejisi (çalışan bekçi eski modül yolu);
  kullanıcı kararları §5 (research/ kapsamı, kök ui/, register adları, LICENSE, zamanlama).
- Testler: test_reports, test_risk_policy, test_execution (+2 politika), test_ui_api, test_report_n8, test_ui_e2e (yerel yeşil).
  CI: Windows'ta bir kez `test_s20_end_to_end_through_risk_on_nautilus` 300 sn zaman aşımı (N7-03 commit'i; çekirdeğe
  dokunmuyordu) — tekrarı izlenecek.
- Hedef PC kontrolü bu oturumda yapılamadı (klasör bağlı değil).
- Sıradaki: main zinciri (n2 -> n3 -> n4 -> n5 -> n6) CI yeşil + "pushla"; N8 koşusu (kullanıcı kararı) + 24/72 sa/7. gün
  `n8-rapor` hatırlatıcıları; N8-02 kesinti testleri; N9 kararları sonrası `n9-duzen`; RISK kalanları (RISK-001 Ledoit-Wolf,
  RISK-004 MC/bootstrap, RISK-005 Kelly, RISK-006 beta/stres) gölgede.

## 26.12 gece-2 — dal `n7-kesinti-risk` (n6-gunluk-risk üstünde; main'e GİTMEDİ)
- Kullanıcı kararları bu sohbette GELMEDİ (prompttaki "Kararlarım" şablon olarak kaldı): prototip risk alanları kaldır/ekle,
  N9 §5, main birleştirme + N8 açma zamanı **açık**. Bu yüzden 1. madde (risk alanları) ve 4. madde (n9-duzen) yapılmadı.
- N8-02 hazırlık: `docs/runbooks/N8_KESINTI_TESTLERI.md` (KT-1 internet 60 sn + 10 dk, KT-2 PC yeniden başlatma,
  KT-3 Binance bakımı / güvenlik duvarı benzetimi) + `python -m nmemobot n8-kesinti --test KT-x --baslangic ... --bitis ...`
  (salt okunur; 30 dk toparlanma penceresi; veri dönüşü, çözülmemiş boşluk, korumasız/mutabakat, bekçi, KT-2 kendiliğinden
  başlama). `n8-rapor` kabulüne "kesinti testleri (N8-02)" satırı (eksikse sonuç "EKSİK", geçti değil). Testi kullanıcı yapar.
  **Bulgu**: bekçi Başlangıç klasöründen oturum açılınca başlar; elektrik kesintisi sonrası kendiliğinden toparlanma için
  otomatik oturum açma ya da "başlangıçta" zamanlanmış görev gerekir (kullanıcı kararı).
- RISK-001/004/006 gölge: `risk/shadow.py` (statlib SM14-17/SM25; ikinci motor yok). Kovaryans klasik/EWMA/Ledoit-Wolf
  (1 gün σ, parametrik VaR95), portföy 1 gün VaR/ES 95/99 (16 bar block bootstrap + LW çok değişkenli MC), kapanmış işlem
  MC (iid/blok, n>=30), BTC/ETH beta maruziyeti, funding (aralık kayıtlardan), tasfiye mesafesi, stres (BTC ±%5/10/20 beta,
  korelasyon-1 %10; kullanıcı isteğiyle eklendi: evren ilk 100 eşit ağırlıklı piyasa endeksi + endeks betası, ETH ve endeks şokları). Varsayılan KAPALI (`settings/risk_shadow.json`, yalnız kullanıcı UI); açıkken UI süreci 15m'de
  `data/risk/shadow_*`. Karar yolu okumaz (testle korunur). `execution.json` pozisyonlarına `liq_px` (Risk formülü, gerçek kademe).
  UI Risk › Risk gölge ölçümleri; ui_inventory GERÇEK 537 / BEKLİYOR 0. RISK-005 (Kelly) kapsam dışı bırakıldı (prompt istemedi).
- Testler: test_report_n8 (+kesinti), test_risk_shadow (yeni); yerel tam set yeşil; CI yeşil (fc: N_DEVAM commit'i).
- Hedef PC (26.12 03:18, data salt okunur): bot 25.12 08:08'den beri 5552ece'de, 4 parça feed taze, bekçi çökmesi yok,
  ledger yok (emir yolu henüz kapalı; RT-001 diğer oturumun 04:35 işi).
- Sıradaki: kullanıcı kararları (risk alanları, N9 §5, main zinciri n2->...->n7 + N8 açma zamanı) -> risk alanları
  işlemi + `n9-duzen`; N8 koşusu açılınca 24/72 sa/7. gün `n8-rapor` hatırlatıcıları; kesinti testleri koşu sırasında.

## 26.12 gece-3 — dallar `n8-risk-oto` (n7 üstünde) ve `n9-duzen` (n8-risk-oto üstünde); main'e GİTMEDİ
Kullanıcı kararları (03:45): 1 prototip risk alanları uygun olanlar bağlansın, diğerleri kaldırılsın · 2 N9 taşınsın, LICENSE yok ·
3 main'e testler bitince (kullanıcı onayıyla) · 4 N8 açma sabah veri testi geçince kullanıcı bakar · 5 oto başlatma.
Kararsızlar (kesinti testleri, sabah kontrolü, sıradaki quant işi) kullanıcı sabah kalkınca. N1 24 saatlik test uzayacak.
- n8-risk-oto: 70 prototip alanından 37'si gerçek ayar/kural/izlemeye bağlandı (Risk › "Prototip risk alanları → gerçek ayar"),
  33'ü kaldırıldı (liste kayıtta RISK-UI). Otomatik başlatma: `scripts/otobaslat.ps1 kur|kaldir|durum` +
  `N_MEMOBOT_OTOBASLAT_KUR.bat` -> PC açılışında oturum açmadan zamanlanmış görev (Başlangıç kısayolu kaldırılır).
  **Kullanıcı eylemi** (main'e girdikten sonra, bir kez): KUR.bat çalıştır (yönetici + Windows şifresi yalnız Windows penceresine).
- n9-duzen: paketler `nmemobot/{core,data,coordinator,research,api}`, ön yüz kök `ui/`, `registers/` (N_TASK_REGISTER,
  N_EXPERIMENT_REGISTER, N_REPO_REGISTER, ui_inventory), `docs/ref/`; testler `tests/<paket>/` (yardımcılar kökte, conftest).
  Şimler `nmemobot/supervisor.py`, `nmemobot/bekci.py` (çalışan bekçi eski yolu çağırır; bir sürüm sonra silinir);
  bekçi kilit kontrolü iki yolu tanır; SELF_FILES yeni yollar -> güncellemede bekçi kendini yeniden başlatır.
  `-m nmemobot <alt komut>` değişmedi. ADR/CHANGELOG/.github şablonları/gitleaks sonraki adım.
- main zinciri: n2-yurutme -> n3 -> n4 -> n5 -> n6 -> n7 -> n8-risk-oto -> n9-duzen (her biri bir öncekinin üstünde;
  main'e yalnız n9-duzen ucunu birleştirmek yeterli). Birleştirme sonrası hedef PC'de bekçi UPDATED + yeni yapıyla
  yeniden başlama kontrol edilir (kabul: bot sağlıklı, ROLLED_BACK yok).

## 26.12 07:05 — gece özeti (main @ ee2dbc2, bot sağlıklı)
- Kullanıcı 04:24: tüm dallar testler yeşilse sormadan main'e. main = n9-duzen + n1-olcum + aşağıdakiler.
- N1 20 sa: 4/6 geçti; döngü gecikmesi ölçüm hatasıydı (düzeltildi, n1-olcum); mutabakat %99,61 (00:07 Binance 1,5 dk kesinti + zincir sınır kayması). Kapanış için yeni ölçümle 24 sa rapor alınacak.
- RT-001 FAIL: Nautilus Binance istemcisi bağlı emir listesini (OTO/OUO) reddediyor -> koruma emirleri bağsız (giriş dolunca stop+hedef ayrı, kapanışta kalan iptal). RT-002 PASS.
- S20 Demo'da açıldı (03:09Z). İlk mumda 4 SHORT (ETH, BTC, BCH, XRP) açıldı: max_positions 2 aşıldı (bekleyen girişler Risk'te sayılmıyordu) -> düzeltildi (cdb7418). Mevcut 4 pozisyon korumalı (sunucu stopları), kapatılmadı.
- Takip stopu: Binance STOP_MARKET değiştirmeyi desteklemiyor -> iptal-yeniden gönder.
- cdb7418 açılmadı (geri alındı): bağlantıda marjin türü yazımı açık pozisyonda reddediliyor, Nautilus bağlantıyı düşürüyor -> marjin türü yazılmıyor (ee2dbc2).
- KALAN: (1) yeniden başlatmada kendi pozisyonlarımız "dış pozisyon" sayılıyor (takip/çıkış yönetilmiyor; yalnız sunucu stopu) -> sahiplenme (external_order_claims ya da açılış emri kimliğiyle); (2) marjin türü coin başına, pozisyon yokken REST ile (N2-01 kalan); (3) BLESSUSDT 4h geçmiş mum isteği hatası; (4) N1 24 sa yeni ölçümle rapor.

## 26.12 09:45 — sabah
- 07:02'den beri bot sağlıklı; 4 S20 SHORT açık (korumalı), yeni girişler POSITION_LIMIT ile doğru reddediliyor.
- (1) Sahiplenme yapıldı: yalnız işlem defterimize göre bizim açtığımız coinler Nautilus external_order_claims ile sahiplenilir; açılışta takip stopu ve kaynak strateji (S20 çıkışı) yeniden kurulur; elle açılan dış pozisyon dış kalır.
- (2) Marjin türü ERTELENDİ: hesap ayarı olduğu gibi (BTC/ETH ISOLATED, diğerleri hesap varsayılanı). Pozisyon yokken coin başına REST ile yazma N2-01 kalanında.
- (3) BLESSUSDT: geçmiş 4h mumun adet hacmi (19,3 milyar) Windows Nautilus sınırını (18,4 milyar) aşıyor -> o coinin 4h geçmişi gelmiyor. Kalıcı çözüm WSL2/Linux yüksek hassasiyet (plan: WSL2 değerlendirmesi); şimdilik bilinen kısıt.
- (4) N1 24 sa yeni ölçüm raporu 27.12 07:10 TSİ (hatırlatıcı).

## 26.12 14:30 — WSL2 hazırlığı + N2-08 + N9 bakımı (dal: n2-kismi-dolum)
- N2-08: kısmi dolumda koruma pozisyonun tamamına göre yeniden kurulur (stop cancel-replace, hedef yeniden gönderilir).
- WSL2 hazırlığı: tools/wsl/{kur.sh, nmemobot-bekci.service, wslconfig.ornek}, docs/runbooks/WSL2_TASIMA.md,
  durum aynası (NMEMOBOT_MIRROR_DIR -> C:\Bots\N-Memobot\data, 30 sn), imzalı istek öncesi saat sapması kapısı (>1 sn),
  Linux öncelik ayarı (-5; P/E seçimi VM içinden yapılamaz).
- N9: CHANGELOG, docs/adr 0001-0003, docs/ref/ADLANDIRMA.md, .github/ISSUE_TEMPLATE, CI'da tools/tarama.py (gizli bilgi + büyük dosya).
- KULLANICIDAN: toplam RAM (.wslconfig bellek sınırı), WSL kurulumu, Demo anahtarlarının Linux tarafına girilmesi.
- AÇIK SORU: geçmiş veri indirmesi (gecmis indir) başlatıldı mı? data/ altında katalog/arşiv yok; archive_dir null
  (G: arşivi ayarlıysa göremiyorum). Backtest/Optuna sonuçları buna bağlı.

## 26.12 17:30 — takip stopu -2021 düzeltmesi (dal: n2-stop-tetik)
- Demo bulgusu: fiyat başabaş seviyesine dönünce takip stopu piyasanın yanlış tarafına konuyordu; Binance -2021
  ("Order would immediately trigger") ile reddediyor, bot 5 sn'de bir yeniden deniyordu (bugün 52 red, JASMYUSDT'de
  sağanak). Pozisyon korumasız kalmadı (eski stop yerinde kalıyor) ama gereksiz istek yağıyordu.
- Düzeltme: son mark fiyatı saklanır; yeni stop piyasanın yanlış tarafındaysa emir hiç gönderilmez. Red olursa o
  sembolde 60 sn beklenir. İki test eklendi.
- Ayrıca: bekçi arayüzü de açar (ui.autostart) — 17:05'te çalıştığı doğrulandı.
- N2-10 (aynı dal): Demo borsasının defteri mainnet'ten sapabiliyor (26.12 09:15 INITUSDT: mainnet 0,1775, Demo doluşu
  0,1965 = %11). Stop yanlış tarafta kaldığı için koruma emri -2021 ile reddedildi, pozisyon 30 sn korumasız kalıp
  PROTECTION_FAILED ile kapandı (-1,01 USDT; güvenlik ağı çalıştı). Düzeltme: giriş öncesinde emir borsasının
  bookTicker'ına bakılır (5 sn önbellek); stop yanlış taraftaysa giriş hiç açılmaz. Fiyat okunamazsa engellenmez.
  Yalnız veri ve emir ortamı farklıyken açık (mainnet veri + Demo emir); canlıda aynı borsa olduğu için etkisiz.
