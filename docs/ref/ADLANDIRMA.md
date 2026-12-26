# Adlandırma kuralları (N9-08)

## Dosya ve modül
- Modül/paket adları İngilizce ve küçük harf (`execution/core.py`, `research/backtest.py`); kod içi yorum ve
  kullanıcıya görünen metin Türkçe.
- Test dosyası: `tests/<alan>/test_<konu>.py`; alan klasörleri kaynak ağacını izler.
- Runbook: `docs/runbooks/<BÜYÜK_HARF_KONU>.md`. Karar kaydı: `docs/adr/NNNN-<kisa-slug>.md`.

## Dal
- `n<faz>-<kisa-konu>` (örn. `n2-kismi-dolum`, `n6-ui`). Düzen/bakım işleri `n9-...`.
- `main` = botun çalıştırdığı dal. Birleştirme yalnız testler yeşil + kullanıcı onayı.

## Commit
- Tek satır, Türkçe, ne yapıldığını söyler: `N2-08: kısmi dolumda koruma yeniden kurulur`.
- Faz/görev kimliği varsa başa yazılır. Gereksiz "fix/update" yok.

## Görev kimliği
- Plan fazları: `N0`–`N9`, ek fazlar `NEWS`, `RISK`, arayüz `UI-NN`.
- Görev: `N<faz>-<iki hane>` (örn. `N2-03`). Demo testleri: `RT-NNN`, kesinti testleri `KT-N`.

## Veri ve ayar
- Durum dosyaları `data/status/<ad>.json`, çok süreçte `<ad>_s<i>.json`; parça 0 ayrıca eski adı yazar.
- Ölçüm: `data/metrics/n1_<YYYYAAGG>_s<i>.jsonl`. İşlem defteri: `data/ledger/trades_<YYYYAA>.jsonl`.
- Kullanıcıya ait ayarlar: `data/settings/*.json` (bot bunları onaysız değiştirmez).

## Strateji
- `S<NN>_<AD>` (örn. `S20_SUPERTREND`). Sahiplik etiketi emirde `src:<SID>`.
