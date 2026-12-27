# Yeni strateji ekleme — bağlanacak her yer

Bir strateji eklerken sırayla buraya bakılır. Kurallar: [KURALLAR.md](KURALLAR.md) · genel resim:
[MIMARI.md](MIMARI.md). Kısa hâli için en alttaki [kontrol listesi](#kontrol-listesi).

**Temel kural:** strateji **niyet** üretir, emir göndermez, boyut hesaplamaz, Risk'i aşamaz, ağa çıkmaz, dosya yazmaz.
Yalnız kapanmış mumları görür. Bu sınırları aşan bir ihtiyaç varsa önce kullanıcıya sorulur.

---

## 1. Strateji sınıfı — `nmemobot/strategies/<ad>.py`

`Base` sözleşmesi (`strategies/base.py` → `suite_strategies.py`). En az şunlar:

```python
from nmemobot.strategies.base import Base, P, cond
from nmemobot.strategies.ind import ATR          # göstergeler burada; yenisini de buraya ekle

class S22Ornek(Base):
    sid, name = "S22_ORNEK", "Örnek"
    category, signal_type = "Trend Following", "SINGLE_SYMBOL"
    desc = "Tek cümleyle ne yapar."
    rules = ["Kural 1 (Türkçe, ölçülebilir)", "..."]          # arayüzde ve raporda bu liste görünür
    PARAMS = {"period": P(14, "Periyot", 2, 100, 1, "int"),   # min/max/step: optimizasyon bunları kullanır
              "mult": P(2.0, "Çarpan", 0.1, 10, 0.1)}
    default_tf, tfs = "15m", ("15m", "1h")                     # htf = "4h" gibi üst dilim gerekiyorsa ayrıca yaz
    data_needs = ["ohlc"]                                      # funding / open_interest / taker_buy_volume
    research = True                                            # araştırma adayı: varsayılan KAPALI
    version = "0.1.0"

    def reset(self):
        super().reset()
        self.atr = ATR(int(self.p["period"]))                  # durum yalnız burada kurulur

    def need_bars(self):
        return int(self.p["period"]) + 10                      # ısınma: bu kadar mum gelmeden sinyal yok

    def on_bar(self, b, ctx):
        atr = self.atr.update(b.h, b.l, b.c)
        if atr is None:
            return self.res(b, result="HOLD", reason_codes=["WARMUP"])
        cs = [cond("cizgi", True, seviye, "ne anlama geliyor")]  # sayısal değerler grafikte çizgi olur
        out = self.res(b, conditions=cs)
        pos = ctx.get("pos")
        ...
        out.plan = self.plan("LONG", b, stop, stop_rule="…")     # giriş niyeti: yön + stop zorunlu
        return out
```

Bilinmesi gerekenler:
- `on_bar(b, ctx)` **saf** olmalı: aynı girdi → aynı çıktı. Rastgelelik, saat okuma, ağ, dosya yok.
- `ctx` içinde `pos` (sahip olunan pozisyon), `t` (bar kapanış ms), `market` (yalnız `data_needs` isteyenler için)
  bulunur; olmayan anahtara `ctx["x"]` ile değil `ctx.get("x")` ile bakılır (grafik katmanı boş bağlamla da koşturur).
- `self.plan(...)` stop'suz olmaz. Hedef yoksa `target_price=None` bırakılır (çıkış: stop ya da ters sinyal).
- `out.stop_update` yalnız pozisyon lehine ilerler; geri gitmez.
- `cond(ad, geçti_mi, değer, kural)` çağrılarındaki **sayısal değerler grafikte otomatik çizilir** (bkz. §5),
  bu yüzden fiyat seviyeleri (bant, çizgi, hedef) değer olarak verilir; fark/oran değil.
- Üst zaman dilimi gerekiyorsa `htf = "4h"` ve `def on_htf(self, hb)` yazılır; mumları runner besler.

## 2. Kayıt — `nmemobot/strategies/host.py`

`PORTED` sözlüğüne bir satır:

```python
"S22_ORNEK": "nmemobot.strategies.ornek:S22Ornek",
```

Çok bacaklı (pair/basket) bir stratejiyse `PORTED` değil `GROUP_SIDS` + `group_host.py` yolu kullanılır
(örnek: S17/S19). `PORTED`'a girmeyen strateji arayüzde "henüz taşınmadı" olarak görünür ve çalışmaz.

## 3. Ayar — `data/settings/strategy_settings.json`

```json
{"strategies": {"S22_ORNEK": {"active": false, "symbols": ["BTCUSDT"], "timeframe": "15m", "params": {"period": 14}}}}
```

- Dosya **kullanıcınındır**: bot yazmaz, Claude elle değiştirmez; arayüzden düzenlenir (`_history.jsonl` tutulur).
- `active: false` ile gelir. Demo'da ayrıca izin listesi vardır: `config/config.yaml →
  orders.execution.strategies_allowed`. Listede yoksa açılsa bile çalışmaz.
- `timeframe` yazılmazsa stratejinin `default_tf` değeri kullanılır.

## 4. Risk, emir, haber — **yapılacak bir şey yok**

Niyet `nm.strategy` konusuna gider; `execution/core.py` Risk'ten onay alıp emri gönderir, korumayı kurar, takip
stopunu taşır. Haber kapısı (`news/gate.py`) ve koordinatör (`coordinator/`) zinciri kendiliğinden işler.
Stratejiye özel bir risk kuralı gerekiyorsa `risk/` içine yazılır, stratejinin içine değil.

## 5. Grafik motoru — `nmemobot/api/overlay.py`

Strateji grafiği **yeniden hesaplanmaz**: stratejinin tek kullanımlık bir kopyası mumlar üzerinde koşturulur ve
çizilecek her şey kendi içinden okunur. Yeni strateji çoğu zaman **hiçbir şey yazmadan** çizilir:

| Kaynak | Otomatik çizilen |
|---|---|
| `cond(...)` sayısal değerleri | fiyat ölçeğindeyse çizgi (Supertrend, Donchian bandı, VWAP…) |
| gösterge nesneleri (`EMA/SMA/RMA/ATR/RSI/MFI/ADX`) | `update()` sarmalanır; fiyat ölçeğindekiler çizgi, salınımlar (RSI/ADX/MFI/ATR) alt panel |
| `Pivots` nesnesi | teyitli tepe/dipler → pivot zikzağı |
| alan listeleri (`fvgs`, `obs`, `zones`, `levels`, `setup`) | dikdörtgen alan (FVG, order block, arz/talep, S/R, Fibonacci) |
| `on_bar` sonucu `LONG/SHORT` | strateji AL / SAT işareti |

Gerekirse üç küçük yer düzenlenir:
- `LINE_NAMES` / `ATTR_NAMES` — çizgiye okunur Türkçe ad vermek için (`"supertrend": "Supertrend"`).
- `SCALARS` — gösterge nesnesi olmayan birikimli sayaç (örn. S10'un `cvd` alanı) panele alınır.
- `ZONE_ATTRS` / `ZONE_LABEL` — alan listesi başka bir alan adında tutuluyorsa.
- `EVENT_HINTS` — adında `flip/cross/break…` geçen koşullar çizgi sayılmaz (ham bant değerleri grafiği doldurur);
  bu adlardan biri gerçekten çizilmeliyse `LINE_NAMES`'e eklenir, o zaman çizilir.

Çizim yapılamıyorsa **sebep yazılır** (ısınma mumu yetmiyor, strateji taşınmadı, funding/OI gibi veri grafikte yok);
sessiz boş grafik hatadır — `tests/api/test_overlay_strategies.py` bunu her strateji için kontrol eder ve yeni
strateji `PORTED`'a eklendiği an bu teste kendiliğinden dahil olur.

## 6. Quant motoru — backtest, optimizasyon, doğrulama

- **Backtest**: `research/backtest.py` canlıyla aynı kodu koşturur. Komut: `python -m nmemobot backtest …`
  (arayüzden: Backtest ekranı → `api/bt_job.py`). Stratejinin sembolleri ayar dosyasından okunur (`symbols_of`),
  mumlar yerel katalogdan gelir (`gecmis indir` + `gecmis katalog`).
- **Optimizasyon**: `research/optimize/` — arama uzayı stratejinin **kendi `PARAMS` min/max/step** değerlerinden
  kurulur (`space.py`), yeni aralık icat edilmez. Kabul kapıları `gates.py`, doğrulama (DSR/PBO) `validate.py`.
  Bu yüzden `PARAMS` sınırlarını gerçekten güvenli saydığın aralık olarak yaz.
- **Puanlama / koordinatör**: `coordinator/scoring.py` + `scorebook.py`. Yeni strateji yeterli kapanmış işlem olana
  kadar `UNRATED` kalır; bu normaldir, sıfır sayılmaz.
- **İstatistik kütüphanesi**: `research/statlib/` (SM01–SM35). Strateji bunları doğrudan çağırmaz; gözlem ve
  doğrulama tarafında kullanılır.

## 7. Arayüz

- Strateji listesi ve detay ekranı `api/api.py → strategies()/strategy_detail()` üzerinden kendiliğinden dolar
  (ad, kurallar, parametreler, son sinyal, güven durumu).
- Kısa açıklama için `api/api.py → STRAT_DESC` sözlüğüne `"S22": "tek satır açıklama"` eklenir.
- Çok bacaklı / ayrı serviste koşan stratejiler `RESEARCH` kümesine girer (toplu "hepsini aç" işlemine katılmaz).

## 8. Testler

| Test | Nerede | Ne doğrular |
|---|---|---|
| Birim | `tests/strategies/test_strategies.py` | ısınma, sinyal üretimi, stop yönü, ters sinyal |
| Eşlik (yalnız TAŞI işlerinde) | aynı dosya + `tests/fixtures/*_golden.json` | eski botla birebir aynı çıktı (%100) |
| Grafik katmanı | `tests/api/test_overlay_strategies.py` | `PORTED`'daki her strateji ya çizer ya sebebini yazar |
| Backtest | `tests/research/test_backtest.py` | strateji backtest motorunda koşuyor |

Yeni strateji **YENİ** ise eşlik testi aranmaz; birim testi + gerçek mumlarla bir backtest koşusu beklenir.

## Kontrol listesi

- [ ] Sınıf yazıldı: `sid`, `name`, `desc`, `rules`, `PARAMS` (min/max/step), `default_tf`/`tfs`/`htf`, `data_needs`,
      `research`, `version`, `reset`, `need_bars`, `on_bar` (saf; ağ/dosya/saat yok).
- [ ] `PORTED`'a (ya da `GROUP_SIDS`) eklendi.
- [ ] `STRAT_DESC`'e kısa açıklama eklendi.
- [ ] Ayar dosyasına `active: false` ile girdi (kullanıcı arayüzden açar) ve gerekiyorsa `strategies_allowed`
      konuşuldu — **açma kararı kullanıcının**.
- [ ] Grafikte görünüyor: çizgi/alan/pivot çıkıyor ya da sebebi yazıyor (`test_overlay_strategies.py` yeşil).
- [ ] Birim testi yazıldı; tam süit yeşil; `python tools/tarama.py .` temiz.
- [ ] `registers/N_TASK_REGISTER.json`'a karar/durum/commit işlendi, `CHANGELOG.md`'ye satır eklendi.
- [ ] Gölge → ölçüm → kullanıcı onayı sırası korundu: yeni strateji doğrudan canlı karara girmez.
