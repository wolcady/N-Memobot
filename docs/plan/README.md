# Plan belgeleri

| Dosya | Durum |
|---|---|
| `N-Memobot_Ana_Plan_v2.0.pdf` (40 sayfa, 25.12.2026) | **güncel plan**; MQTP-2026'nın NautilusTrader karşılığı, erken canlı yolu §9.2, olgunluk eşikleri §9.3 |
| `arsiv/N-Memobot_Plan_v1.0.pdf` | ilk plan, v2.0 ile değişti |
| `arsiv/N9_DOSYA_DUZENI_PLANI.md` | dosya düzeni taşıması; **tamamlandı** (dal `n9-duzen`, 26.12.2026) |

Üretici: `tools/build_plan_pdf.py` (içerik dosyanın kendisinde; MQTP eki `docs/ref/mqtp_tasks_4513deb.json` +
`registers/N_*_REGISTER.json`'dan okunur).

```
python tools/build_plan_pdf.py --out docs/plan/N-Memobot_Ana_Plan_v2.0.pdf
```

## Açık iş
26.12.2026'da register'lardan üretilen **v3.0 ana plan** (N fazlarının 92 görevi + MQTP'nin 119 görevi tek tek,
her MQTP koduna durum + karşılık) yalnız kullanıcıya PDF olarak gönderildi, repoya girmedi ve üreticisi kayboldu.
Yeniden üretilecek: kaynak `registers/N_TASK_REGISTER.json` + `docs/ref/mqtp_tasks_4513deb.json`, çıktı
`docs/plan/N-Memobot_Ana_Plan_v3.0.pdf` ve üretici `tools/build_plan_pdf.py` içinde (ikinci üretici yazılmaz).
Ders: kullanıcıya gönderilen her üretilmiş belge aynı commit'te repoya da girer.
