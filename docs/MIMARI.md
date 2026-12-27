# Mimari — hangi iş nerede

Tek motor NautilusTrader 1.231.0'dır ([adr/0001](adr/0001-nautilus-tek-motor.md)). Aşağıdaki paketler o motorun
üstünde çalışır. Kurallar: [KURALLAR.md](KURALLAR.md). Yeni strateji eklerken: [STRATEJI_EKLEME.md](STRATEJI_EKLEME.md).

## Akış (bir mumun hayatı)

```
Binance mainnet WS (herkese açık)
   └─ data/market_data.py        evren · abonelik · ısınma · kalite · ölçüm      [4 süreç, parça 0 = ana]
        └─ strategies/host.py    kapanmış 15d mum -> runner -> strateji          [yalnız parça 0]
             └─ runner.py        tf.Agg ile stratejinin dilimi + üst dilim (htf)
                  └─ <strateji>.on_bar()  -> Res(result, plan, stop_update, exit)   niyet, emir DEĞİL
                       └─ news/gate.py        haber kapısı (şu an gölge)
                       └─ coordinator/        aynı sembolde çakışan niyetlerde seçim
                            └─ risk/engine.py  limitler, boyut, tasfiye tamponu    ONAY YOKSA EMİR YOK
                                 └─ execution/core.py  TEK emir kapısı -> Binance Demo
                                      └─ data/ledger/*.jsonl  işlem defteri (tek gerçek kayıt)
```

Durum dosyaları (`data/status/*.json`) botun yazdığı, arayüzün okuduğu anlık görüntülerdir; arayüz yalnız
kontrol dosyalarına yazar (kill.flag, close/*.req, settings/*.json). Ayrıntı: `api/api.py` başlığı.

## Paketler

| Paket | İş |
|---|---|
| `nmemobot/core/` | ayarlar (`settings.py`), Nautilus node (`node.py`), bekçi (`supervisor.py`, `bekci.py`), anahtar deposu, yedek, durum aynası |
| `nmemobot/data/` | piyasa verisi Actor'ü, evren, REST istemcisi, geçmiş indirme + katalog, likidasyon, WS toplu abonelik |
| `nmemobot/strategies/` | strateji sözleşmesi (`base.py`), göstergeler (`ind.py`), zaman dilimi (`tf.py`), runner, host, 17 taşınmış strateji, çok bacaklı servisler |
| `nmemobot/coordinator/` | çakışan niyetlerde seçim (`decide_pure`), puan defteri, puanlama |
| `nmemobot/risk/` | risk motoru, limitler, boyutlandırma, giriş korumaları, takip stopu, gölge ölçümler (RISK fazı) |
| `nmemobot/execution/` | emir kapısı, koruma emirleri, marjin hizalama, grup (çok bacaklı) yürütme, sahiplenme |
| `nmemobot/news/` | haber ajanı (kaynaklar, ayrıştırma, kurallar, politika) + karar kapısı |
| `nmemobot/research/` | backtest (canlıyla **aynı** kod), optimizasyon (Optuna + kabul kapıları), istatistik kütüphanesi, bulut backtest |
| `nmemobot/reports/` | günlük rapor, N1/N8 ölçüm raporları, sapma uyarıları, e-posta, maskeleme |
| `nmemobot/notify/` | Telegram bildirimleri, "bot yanıt vermiyor" uyarısı |
| `nmemobot/api/` | arayüz sunucusu ve `/api/*` uçları, grafik figürleri (`figures.py`), strateji grafik katmanı (`overlay.py`), backtest/optimizasyon iş süreçleri |
| `ui/` | tek dosya ön yüz (`index.html`) + köprü (`nm_bridge.js`) + yerel plotly (`vendor/`) |

## Motorlar (tek tek)

- **Emir motoru** — `execution/core.py`. Botun tek emir kapısı: giriş, bağsız koruma emirleri
  ([adr/0002](adr/0002-koruma-emirleri-bagsiz.md)), takip stopu taşıma, kısmi dolumda yeniden boyutlandırma,
  kill switch, elle kapatma, sahiplenme. Başka hiçbir modül borsaya emir göndermez.
- **Risk motoru** — `risk/engine.py` + `limits.py` + `sizing.py`. Her girişin önündeki kapı.
- **Strateji motoru** — `strategies/host.py` + `runner.py`. Mumu stratejinin zaman dilimine çevirir, stratejiyi çağırır,
  niyeti msgbus'a koyar.
- **Backtest motoru** — `research/backtest.py`. Canlıyla aynı strateji/risk/yürütme kodunu Nautilus backtest düğümünde
  koşturur; **ikinci bir simülatör yoktur**. Optimizasyon (`research/optimize/`) bu motoru çağırır.
- **Grafik motoru** — `api/figures.py` (Plotly figürü) + `api/overlay.py` (strateji katmanı). Gösterge hesaplamaz:
  stratejinin kendi kopyasını mumlar üzerinde koşturup değerlerini okur. Ayrıntı:
  [STRATEJI_EKLEME.md § grafik](STRATEJI_EKLEME.md#5-grafik-motoru--apioverlaypy).
- **Quant motoru** — `research/statlib/` (SM01–SM35 modelleri) + `research/optimize/` (Optuna, fANOVA, DSR/PBO kapıları)
  + `coordinator/scoring.py` (puanlama). Karara etkisi yalnız kullanıcı açtığında olur.

## Süreçler
`core/supervisor.py` (bekçi) hepsini açar, düşerse yeniden başlatır, `main` değiştiğinde günceller:
bot (4 veri parçası; parça 0 emir+strateji) · arayüz (`api/server.py`, port 8787) · haber (`news/actor.py`) ·
bildirim (`notify/service.py`) · durum aynası (`core/mirror.py`).
