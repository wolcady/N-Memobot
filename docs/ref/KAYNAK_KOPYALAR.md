# Eski repodan kopyalanan dosyalar

Kaynak repo: `wolcady/Memobot` (yalnız okunur). Her satır: hedef ← kaynak @ commit · uyarlama. Hedef yolları N9 dosya düzenine göre güncellenmiştir
(eski yollar için `docs/plan/arsiv/N9_DOSYA_DUZENI_PLANI.md`).

| Hedef (N-Memobot) | Kaynak | Commit | Uyarlama |
|---|---|---|---|
| `nmemobot/core/secret_store.py` | `binance_link/secret_store.py` | mqtp @ 4513deb0816474dc1f30ed6af21dc878b85a32be | Yalnız `DEMO` ortamı; entropi/AAD öneki `nmemobot:`; ana anahtar değişkeni `NMEMOBOT_SECRET_KEY` |
| `.claude/agents/architect.md` | `.claude/agents/architect.md` | mqtp @ 4513deb | Spesifikasyon referansı `CLAUDE_NOTLAR.md` → `N_DEVAM.md, N-Memobot_Plan v1.0` |
| `.claude/agents/coder.md` | `.claude/agents/coder.md` | mqtp @ 4513deb | Aynen |
| `.claude/agents/grunt.md` | `.claude/agents/grunt.md` | mqtp @ 4513deb | Aynen |
| `docs/ref/MQTP_DONANIM.md` | `MQTP_DONANIM.md` | mqtp @ 4513deb | Aynen (referans; yollar eski bota göre) |
| `docs/KURALLAR.md` + `docs/CALISMA_BICIMI.md` | `MQTP_DEVAM.md`, `CLAUDE_NOTLAR.md` | mqtp @ 4513deb | Kurallar özetlenerek aktarıldı |
| `nmemobot/core/supervisor.py` | `tools/supervisor.py` | mqtp @ 4513deb | Güncellemeyi bekçi yoklar (bot istemez); sağlık feed.json; durdur.flag ile temiz kapanış; hash'li pip; çift bekçi kilidi |
| `nmemobot/core/bekci.py` | `tools/bekci.py` | mqtp @ 4513deb | Modül yolu |
| `scripts/N_MEMOBOT_*.bat` | `MEMOBOT_BEKCI/DURDUR/OTOBASLAT_KUR/KALDIR.bat` | mqtp @ 4513deb | Yollar ve adlar; DURDUR bayrak bırakır |
| `nmemobot/data/universe.py` (build_universe, archive_universe) | `memobot/market.py` | mqtp @ 4513deb | Seçim saf fonksiyon + histerezis (select_members YENİ); abonelik Nautilus'ta |
| `nmemobot/reports/report_n1.py` (eşikler/metrik adları) | `tools/data001_report.py` | mqtp @ 4513deb | Fikir/eşikler; kod YENİ (kaynak MarketData metrikleri) |
| `nmemobot/data/history.py` | `data_agent/bulk.py` + `data_agent/archive.py` (http, plan, checksum) | mqtp @ 4513deb | Tek modül; eski bağımlılıklar çıkarıldı; ağ aşaması basit sınıflandırma |
| `ui/index.html` | `ui/v2.html` | ui-v2 @ fde4a57 | Aynen; yalnız: başlık, köprü betiği etiketi, 4 örnek cümle/etiket metni, Takvim 'Ay' düğmesi işleyici + 'Yıl' BEKLİYOR (N6) |
| `nmemobot/api/api.py` (uç adları + JSON şekilleri) | `memobot/api.py` + `UIV2_PLAN.md` uç kataloğu | ui-v2 @ fde4a57 | Şemalar aynı; kod YENİ (N-Memobot dosyalarından) |
| `nmemobot/strategies/multileg.py` (S17Service / S19Service) | `backtest/multileg_bt.py` run_s17 / run_s19 döngü gövdeleri, meta_at, _atr | mqtp @ 4513deb | Döngü gövdesi saatlik adıma bölündü; geleceğe bakan yerler çağrı (next_ok / price_fn / hit_fn); eşlik testi birebir |
| `tests/ref/multileg_bt_4513deb.py` | `backtest/multileg_bt.py` | mqtp @ 4513deb | Yalnız import yolları; yalnız eşlik testi referansı (ürün kodu değil) |
| `nmemobot/risk/engine.py` evaluate_group | `risk_agent/manager.py` reserve_group | mqtp @ 4513deb | Defter = Nautilus hesabı (AccountView); haber/koruma engeli parametre |
| `nmemobot/execution/groups.py` | `execution_agent/group_engine.py` (güvenlik kuralları) | mqtp @ 4513deb | Borsa çağrıları Nautilus emirleri; durumlar sadeleşti (SUBMITTED/ACTIVE/CLOSING/RECOVERY/CLOSED/FAILED) |
| `nmemobot/news/policy.py` | `strategy_agent/policy.py` (+ `news_agent/constants.py` affects) | mqtp @ 4513deb | Ayarlar sözlük (eski strategy.policy varsayılanları); mantık aynı |
| `nmemobot/research/optimize/{space,perf,validate,study,gates}.py` | `optimizer/*.py` | mqtp @ 4513deb | Import yolları; gates max_pbo 0,2 (§9.3) + maturity(); study fANOVA yoksa PED-ANOVA (sklearn yok) |
| `nmemobot/research/optimize/runner.py` | `optimizer/runner.py` (akış) | mqtp @ 4513deb | Motor: nmemobot.research.backtest.run (Nautilus, tek motor); IS/OOS bölme; ayar yazılmaz |
| `nmemobot/research/optimize/tuner.py` | `memobot/tuner.py` | mqtp @ 4513deb | Backtest-ayarı katmanı yok (aday kayıtta bekler); approve strategy_settings.json'a yazar; rollback eklendi; Telegram N7'de |
| `nmemobot/data/universe_hist.py` (Membership.on / members_fn / coverage) | `memobot/market.py` universe_on + `backtest/opt004.py` members_fn, universe_coverage | mqtp @ 4513deb | İki kaynak (canlı arşiv + Binance public 1d'den yeniden kurulan, listeden çıkmışlar dahil — YENİ) |
| `nmemobot/research/cloud/crypto.py` | `tools/cloud_crypto.py` | mqtp @ 4513deb | NMEMOBOT_RESULT_KEY, NMC1, AAD nmemobot: |
| `nmemobot/research/cloud/job.py` | `tools/cloud_optimize.py` (akış) | mqtp @ 4513deb | Motor nmemobot.research.optimize; funding arşivden, pencere funding kapsamına çekilir; girdiler Actions değişkeni |
| `nmemobot/research/cloud/sync.py` | `memobot/cloud_sync.py` | mqtp @ 4513deb | Artifact nm-opt-<SID>; sonuç tuner'a; plan+girdiler NM_PLAN/NM_INPUTS değişkenleri |
| `.github/workflows/bulut-backtest.yml` | `.github/workflows/otomatik-backtest.yml` | mqtp @ 4513deb | Birleştirme işi yok; hash'li kilit; strateji başına şifreli artifact |
| `nmemobot/notify/telegram.py` | `notify/telegram.py` | mqtp @ 4513deb | sendPhoto çıkarıldı |
| `nmemobot/notify/service.py` | `notify/service.py` + `notify/messages.py` (kurallar) | mqtp @ 4513deb | Ayrı süreç (bekçi başlatır); kaynak defter/bekçi/sağlık dosyaları; N7-04 bot yanıt vermiyor eklendi |
| `nmemobot/reports/redact.py` | `reports/redact.py` | mqtp @ 4513deb | Değişmeden |
| `nmemobot/reports/mailer.py` | `reports/mailer.py` | mqtp @ 4513deb | Sunucu/port ayarlı; parola N-Memobot güvenli deposu (smtp.cred) |
| `nmemobot/reports/service.py` | `reports/service.py` | mqtp @ 4513deb | Telemetri/EOD/tanılama yok; dosya kilidiyle süreçler arası tek gönderim; bildirim sürecinde çalışır |
| `nmemobot/reports/daily.py` (bölüm yapısı) | `reports/daily.py` | mqtp @ 4513deb | İçerik N-Memobot kaynaklarından (UI okuma katmanı) yeniden yazıldı |
| `nmemobot/news/parse.py`, `rules.py` | `news_agent/parse.py`, `rules.py` | mqtp @ 4513deb | Değişmeden |
| `nmemobot/news/constants.py`, `engine.py` | `news_agent/constants.py`, `engine.py` | mqtp @ 4513deb | data_agent bağımlılığı yerel DC/StorageError ile değişti |
| `nmemobot/news/sources.py` | `news_agent/sources.py` | mqtp @ 4513deb | Anahtarlı Binance WS kaynağı alınmaz |
| `nmemobot/news/actor.py` (yoklama) | `news_agent/runner.py` (poll, http_get) | mqtp @ 4513deb | Ayrı süreç; kalıcılık JSON (engine.json, state.json) |
| `tests/news_fixtures.py` | `tests/news_fixtures.py` | mqtp @ 4513deb | Yalnız gövde üreticileri |
| `nmemobot/reports/chatgpt.py` | `CHATGPT_GUNLUK_PROMPT_SABLONU.md` | mqtp @ 4513deb | N-Memobot bölümlerine uyarlandı (N_DEVAM.md, kapılar, limitler yalnız kullanıcı) |
