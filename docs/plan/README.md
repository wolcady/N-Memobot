# Plan belgeleri

| Dosya | Durum |
|---|---|
| `N-Memobot_Ana_Plan_v3.0.pdf` (44 sayfa, 28.12.2026) | **güncel plan**; v2.0 + Ek C (N-Memobot'un kendi 93 görevi faz faz) |
| `arsiv/N-Memobot_Ana_Plan_v2.0.pdf` | MQTP-2026'nın NautilusTrader karşılığı, erken canlı yolu §9.2, olgunluk eşikleri §9.3; v3.0 ile değişti |
| `arsiv/N-Memobot_Plan_v1.0.pdf` | ilk plan, v2.0 ile değişti |
| `arsiv/N9_DOSYA_DUZENI_PLANI.md` | dosya düzeni taşıması; **tamamlandı** (dal `n9-duzen`, 26.12.2026) |

Üretici: `tools/build_plan_pdf.py` (içerik dosyanın kendisinde; MQTP eki `docs/ref/mqtp_tasks_4513deb.json` +
`registers/N_*_REGISTER.json`'dan okunur).

```
python tools/build_plan_pdf.py            # varsayılan çıktı: docs/plan/N-Memobot_Ana_Plan_v3.0.pdf
```

## Kapandı (28.12.2026)
v3.0 ana plan yeniden üretildi ve repoya girdi: `appendix_c` (N_TASK_REGISTER.json 'phases' → 93 görev faz faz,
tür ve durumuyla) aynı üreticiye eklendi; ikinci üretici yazılmadı. MQTP'nin 119 görevi Ek A'da, her koda durum +
N-Memobot karşılığı; 94 deney Ek B'de. Kaynaklar: `registers/N_TASK_REGISTER.json`, `registers/N_EXPERIMENT_REGISTER.json`,
`registers/N_REPO_REGISTER.json`, `docs/ref/mqtp_tasks_4513deb.json`.

**Kural**: kullanıcıya gönderilen her üretilmiş belge aynı commit'te repoya da girer (26.12'deki kaybın dersi).
