# N9 — GitHub dosya düzeni planı (TAŞINDI: dal `n9-duzen`, 26.12.2026)

Kaynak: plan v2.0 §15. Bu belge taşıma öncesi listedir; taşıma ayrı görev dalında, kullanıcı onayından sonra, tek commit
serisi olarak yapılır (N9-01). Durum: 26.12.2026, dal `n6-gunluk-risk` (172 izlenen dosya; 80'i yerinde kalır).

## 1. Taşınacaklar
| Şimdiki | Hedef | Dosya | Not |
|---|---|---|---|
| `N_TASK_REGISTER.json` | `registers/N_TASK_REGISTER.json` | 1 | N9-02; reports/chatgpt + optimize/gates + build_plan_pdf yolları |
| `docs/KAYNAK_KOPYALAR.md` | `docs/ref/KAYNAK_KOPYALAR.md` | 1 |  |
| `docs/N-Memobot_Plan_v1.0.pdf` | `docs/plan/N-Memobot_Plan_v1.0.pdf` | 1 |  |
| `docs/plan/mqtp_experiments_4513deb.json` | `registers/N_EXPERIMENT_REGISTER.json` | 1 | KARAR: aynı |
| `docs/plan/mqtp_repos_4513deb.json` | `registers/N_REPO_REGISTER.json` | 1 | KARAR: yeniden adlandırma + N durum alanı |
| `docs/plan/mqtp_tasks_4513deb.json` | `docs/ref/mqtp_tasks_4513deb.json` | 1 |  |
| `nmemobot/actors/__init__.py` | `(silinir)` | 1 |  |
| `nmemobot/actors/market_data.py` | `nmemobot/data/market_data.py` | 1 |  |
| `nmemobot/actors/market_extras.py` | `nmemobot/data/market_extras.py` | 1 |  |
| `nmemobot/backtest.py` | `nmemobot/research/backtest.py` | 1 | KARAR (öneri) |
| `nmemobot/backup.py` | `nmemobot/core/backup.py` | 1 |  |
| `nmemobot/bekci.py` | `nmemobot/core/bekci.py` | 1 | ŞİM: scripts\N_MEMOBOT_BEKCI.bat `-m nmemobot.bekci` + .bat güncellenir |
| `nmemobot/binance_rest.py` | `nmemobot/data/binance_rest.py` | 1 |  |
| `nmemobot/catalog.py` | `nmemobot/data/catalog.py` | 1 |  |
| `nmemobot/cloud/` | `nmemobot/research/cloud/` | 4 | ŞİM: bulut-backtest.yml `-m nmemobot.cloud.job` aynı commit'te güncellenir |
| `nmemobot/history.py` | `nmemobot/data/history.py` | 1 |  |
| `nmemobot/liquidations.py` | `nmemobot/data/liquidations.py` | 1 |  |
| `nmemobot/node.py` | `nmemobot/core/node.py` | 1 |  |
| `nmemobot/optimize/` | `nmemobot/research/optimize/` | 8 | KARAR: plan research/ yalnız statlib+RES/VAL der; optimize öneri |
| `nmemobot/report_n1.py` | `nmemobot/reports/report_n1.py` | 1 |  |
| `nmemobot/report_n8.py` | `nmemobot/reports/report_n8.py` | 1 |  |
| `nmemobot/secret_store.py` | `nmemobot/core/secret_store.py` | 1 |  |
| `nmemobot/settings.py` | `nmemobot/core/settings.py` | 1 |  |
| `nmemobot/statlib/` | `nmemobot/research/statlib/` | 6 |  |
| `nmemobot/strategies/coordinator.py` | `nmemobot/coordinator/coordinator.py` | 1 |  |
| `nmemobot/strategies/scorebook.py` | `nmemobot/coordinator/scorebook.py` | 1 |  |
| `nmemobot/strategies/scoring.py` | `nmemobot/coordinator/scoring.py` | 1 |  |
| `nmemobot/supervisor.py` | `nmemobot/core/supervisor.py` | 1 | ŞİM: eski yol bir sürüm kalır (çalışan bekçi `-m nmemobot.supervisor`) |
| `nmemobot/ui/__init__.py` | `(silinir)` | 1 |  |
| `nmemobot/ui/api.py` | `nmemobot/api/api.py` | 1 |  |
| `nmemobot/ui/bt_job.py` | `nmemobot/api/bt_job.py` | 1 | ŞİM yok: UI süreci yeni yolla başlatır (aynı commit) |
| `nmemobot/ui/opt_job.py` | `nmemobot/api/opt_job.py` | 1 |  |
| `nmemobot/ui/server.py` | `nmemobot/api/server.py` | 1 | STATIC yolu ui/ köküne |
| `nmemobot/ui/static/` | `ui/` | 2 | KARAR: plan kök ui/ der; pip paketine girmez (bot repodan çalışır, sorun yok) |
| `nmemobot/ui/ui_inventory.json` | `registers/ui_inventory.json` | 1 | tools/ui_inventory.py + test_ui_e2e yolu |
| `nmemobot/universe.py` | `nmemobot/data/universe.py` | 1 |  |
| `nmemobot/universe_hist.py` | `nmemobot/data/universe_hist.py` | 1 |  |
| `nmemobot/ws_batch.py` | `nmemobot/data/ws_batch.py` | 1 |  |


Yerinde kalır: `nmemobot/{execution,risk,strategies (koordinatör hariç),news,notify,reports}/`, `nmemobot/__main__.py`,
`config/`, `scripts/`, `tools/`, `.github/`, `.claude/agents/`, `docs/plan/N-Memobot_Ana_Plan_v2.0.pdf`, `docs/ref/`,
`docs/runbooks/`, `README.md`, `N_DEVAM.md` (kökte kalır, N9-02), `pyproject.toml`, kilit dosyaları.

## 2. Testler (paket yapısını yansıtır)
| Hedef | Dosyalar |
|---|---|
| `tests/core/` | test_settings, test_secret_store, test_node, test_supervisor, test_backup |
| `tests/data/` | test_market_data, test_history_catalog, test_catalog_qtymax, test_ws_batch, test_tuner_universe (evren kısmı) |
| `tests/execution/` | test_execution, test_execution_groups |
| `tests/risk/` | test_risk, test_risk_policy |
| `tests/strategies/` | test_strategies, test_multileg, test_group_host, `ref/`, `parity_sim.py`, `fixtures/` |
| `tests/research/` | test_backtest, test_optimize, test_cloud, test_statlib_observe |
| `tests/api/` | test_ui_api, test_ui_e2e, `ui_fixture.py`, `ui_e2e_lib.py` |
| `tests/reports/` · `tests/notify/` · `tests/news/` | test_reports, test_drift, test_report_n1, test_report_n8 · test_notify · test_news_actor, test_news_gate, `news_fixtures.py` |
Yardımcı modüller (`ui_fixture`, `news_fixtures`, `parity_sim`) için `tests/conftest.py` sys.path eklemesi gerekir.

## 3. Yeni dosyalar
- Kök: `CHANGELOG.md` (N9-05, v0.N0 … v1.0 = MS-N1), `LICENSE` (**kullanıcı kararı**: lisans türü ya da yok).
- `docs/adr/`: 0001 NautilusTrader'a geçiş, 0002 K1 (mainnet veri + Demo emir), 0003 ws_batch, 0004 ham tik diske yazılmaz,
  0005 çok süreç (shards), 0006 genişletilmiş risk politikası (onay sonrası ek kural, ikinci motor değil).
- `docs/runbooks/`: kurulum, kesinti (N8-02), canlıya geçiş, geri dönüş (+ mevcut N8_DEMO_KOSUSU.md).
- `docs/reports/`: faz kapanış raporları.
- `registers/feature_registry.json` (§8.4 sözleşmesi; ALPHA ile dolar).
- `.github/`: `ISSUE_TEMPLATE/` (görev, hata, deney), `PULL_REQUEST_TEMPLATE.md`, `CODEOWNERS`; CI'a gizli bilgi + büyük dosya
  taraması (gitleaks, N9-06); etiketler faz/görev kodu/deney, milestone = faz (N9-04).

## 4. Riskler ve önlemler
1. **Çalışan bekçi eski modül yolunu çağırır** (`-m nmemobot.supervisor`, `.bat` → `-m nmemobot.bekci`, yan süreçler
   `-m nmemobot <alt komut>`). Önlem: eski yollarda bir sürüm boyunca ince şim (`from nmemobot.core.supervisor import *` +
   `__main__`); `-m nmemobot` alt komutları değişmez. Şimler sonraki sürümde silinir.
2. **Bekçi güncellemesi**: taşıma commit'i main'e girince bekçi kendini de yeniden başlatmalı (`restart_supervisor`).
   Hedef PC'de bekçi olayları (UPDATED, ROLLED_BACK) kontrol edilir; kabul: "bekçi yeni yapıyla botu güncelleyip yeniden başlatıyor".
3. **Veri dosyaları taşınmaz** (`data/` Git dışı); yalnız kod yolları değişir. `nmemobot/data/` paket adı kökteki çalışma
   `data/` klasörüyle karışabilir → belgede not (ad değişikliği istenirse `nmemobot/marketdata/`).
4. **Yol sabitleri**: `ui/server.py` STATIC, `tools/ui_inventory.py` + `tests/test_ui_e2e.py` (ui_inventory.json),
   `reports/chatgpt.py` + `optimize/gates.py` + `tools/build_plan_pdf.py` (N_TASK_REGISTER.json), `bulut-backtest.yml`
   (`nmemobot.cloud.job`), `scripts/*.bat|ps1`. Hepsi aynı commit'te; ardından `grep` ile eski yol kalmadığı doğrulanır.
5. **Toplu import değişimi**: mekanik (grunt alt ajanı), tek commit serisi; her commit'te tam test (CI iki OS) yeşil.
6. Eski repo `wolcady/Memobot`: README'ye yönlendirme + GitHub "archived" (silinmez) — **kullanıcı eylemi/onayı** (N9-07).
   `wolcady/Memobot-Hisse`'ye dokunulmaz.

## 5. Kullanıcı kararları (26.12.2026: öneriler aynen kabul; LICENSE yok)

Uygulamadan farklar: test yardımcıları, `fixtures/` ve `ref/` `tests/` kökünde kaldı (conftest ile); `tests/strategies/` altına taşınmadı.

- `optimize/`, `backtest.py`, `cloud/` → `research/` altına mı (öneri) yoksa kendi paketleri olarak mı kalsın?
- UI ön yüzü kök `ui/` (plan) mı, paket içinde mi kalsın?
- `mqtp_repos/experiments` → `registers/N_*_REGISTER.json` olarak yeniden adlandırılsın mı?
- LICENSE türü.
- N9 ne zaman: plan "LIVE'dan önce kapanır"; Demo koşusu sırasında taşıma bekçi yeniden başlatması gerektirir.

## 6. Sıra (onaydan sonra, dal `n9-duzen`)
1. Şimli taşıma (core → data → coordinator → research → api/ui) + import düzeltme + testler → CI yeşil.
2. registers/ + docs/ düzeni + yol sabitleri.
3. .github şablonları + gitleaks + CHANGELOG/etiketler.
4. "pushla" → hedef PC'de bekçi güncellemesi doğrulanır → şimler bir sonraki sürümde silinir.
