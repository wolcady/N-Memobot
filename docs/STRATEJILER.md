# Stratejiler — teknik ve temel başvuru

Bu belge **yeni strateji eklerken tek kaynaktır**. Amaç: ekleyen kişi (ya da yapay zeka) burada yazanları uygulayınca
hiçbir bağlantı eksik kalmasın — strateji sessizce çalışmayan, huniden görünmeyen, risk tarafından tanınmayan bir hâlde
kalmasın.

Bu belgedeki her sayı ve alan adı koddan okunmuştur. Bir şeyi değiştirirsen **buradaki ilgili satırı da güncelle**;
kod ile belge ayrışırsa belge yanlıştır.

---

## 1. Strateji ne yapar, ne YAPAMAZ

Strateji **yalnız kendi zaman diliminin kapanmış mumunu** değerlendirir ve bir sonuç döndürür. Başka hiçbir şey yapmaz.

| Strateji yapar | Strateji **yapamaz** |
|---|---|
| Ham teknik sonuç: `LONG` / `SHORT` / `NONE` / `HOLD` | Miktar/kaldıraç belirlemek (**Risk** yapar) |
| Her koşulun geçti/kaldı dökümü (`cond`) | Emir göndermek (**ExecutionCore** yapar) |
| Gerekçe kodları (`reason_codes`) | Habere bakmak (**haber kapısı** yapar) |
| Plan: yön, giriş referansı, stop, hedef | Risk limitlerini aşmak veya esnetmek |
| Sahip olduğu pozisyon için: çıkış, stop sıkma, ters dönüş | Kendi stop/kill-switch motorunu kurmak |

Üç kural bütün stratejiler için geçerlidir ve kodda da böyle uygulanır:

1. **Eksik veri sıfır sayılmaz.** Funding, OI, taker hacmi ya da üst zaman dilimi mumu yoksa strateji sinyal
   üretmez (`UNRATED` / `WARMUP` / `DATA_MISSING`), varsayılan bir değer uydurmaz.
2. **Stop yalnız pozisyonun lehine ilerler.** Stop genişlerse miktar azalır, stop asla geri çekilmez.
3. **Strateji Risk'i aşamaz.** Strateji "gir" dese bile Risk reddedebilir; tersi mümkün değildir.

---

## 2. Sözleşme: `nmemobot/strategies/base.py`

`base.py` yalnız dört adı dışa açar, gerçek tanımlar `suite_strategies.py` içindedir (eski bottan **aynen** taşındı):

```python
from nmemobot.strategies.base import Base, P, Res, cond
```

### 2.1 `Base` — zorunlu ve isteğe bağlı sınıf alanları

| Alan | Tip | Varsayılan | Ne işe yarar |
|---|---|---|---|
| `sid` | str | `""` | **Zorunlu.** Strateji kodu, ör. `S20_SUPERTREND`. Her yerde bu kod kullanılır. |
| `name` | str | `""` | **Zorunlu.** Arayüzde görünen ad. |
| `desc` | str | `""` | **Zorunlu.** Bir cümlelik "ne yapar". Arayüzde ve raporda görünür. |
| `rules` | list[str] | `[]` | **Zorunlu.** Kuralların insan diliyle dökümü. Arayüzde strateji detayında listelenir. |
| `default_tf` | str | `"15m"` | Varsayılan zaman dilimi. |
| `tfs` | tuple | `("15m","30m","1h","2h","4h")` | Kullanıcının seçebileceği zaman dilimleri. |
| `htf` | str \| None | `None` | Strateji ayrıca **sabit** bir üst zaman dilimi okuyorsa onun adı (ör. `"4h"`). |
| `PARAMS` | dict | `{}` | Ayarlanabilir parametreler; her biri `P(...)` ile tanımlanır. |
| `data_needs` | list[str] | `["ohlc"]` | Gerekli veri türleri. Aşağıda §5. |
| `research` | bool | `False` | `True`: araştırma/backtest adayı, **varsayılan kapalı**. |
| `available` | bool | `True` | `False`: bu yapıda koşamaz, etkinleştirilemez; `unavailable_reason` şart. |
| `bar_driven` | bool | `True` | `False`: 15m mumlarıyla değerlendirilmez (kendi saatiyle koşar). |
| `unavailable_reason` | str \| None | `None` | `available=False` ise **neden** — arayüzde aynen gösterilir. |
| `methodology` | list \| None | `None` | Sabit metodoloji zaman dilimleri `[{timeframe, role}]`. `None`: `tf` + `htf`. |
| `tick` | float \| None | `None` | Sembolün `tickSize`'ı; **ajan her bardan önce kendisi atar**, sen atamazsın. |
| `version` | str | `"1.0.0"` | **Strateji mantığı değişince burada yükselt.** Karar kayıtlarına `strategy_version` olarak yazılır; Kanıt Masası sürüme göre ayırır. |

### 2.2 Zorunlu metotlar

```python
def on_bar(self, b, ctx) -> Res      # ZORUNLU: kapanmış mumu değerlendirir
def need_bars(self) -> int           # kaç kendi-TF mumu gerekir (varsayılan 50)
def need_htf(self) -> int            # kaç htf mumu gerekir (varsayılan 0)
def on_htf(self, b)                  # htf mumu geldiğinde (varsayılan: hiçbir şey)
def reset(self)                      # durumu sıfırlar
```

`need_15m()` **otomatik hesaplanır**, elle yazma:

```
need_15m = need_bars() × (tf_ms / 15dk) ;  htf varsa max(bununla, need_htf() × (htf_ms / 15dk)) ;  + 1 kendi mumu
```

Bu sayı **ısınma yükünü** belirler: StrategyHost her sembol için bu kadar 15m mumu ister. 4 saatlik bir strateji
kolayca 3000+ mum isteyebilir (tabloya bak) — bu REST isteği demektir, ekleme yaparken dikkat et.

### 2.3 Yardımcılar

```python
cond(name, passed, value=None, rule=None)   # her koşul için bir kayıt; arayüzde geçti/kaldı olarak görünür
P(default, label, lo=None, hi=None, step=None, kind="float", choices=None)   # parametre tanımı
self.res(b, result="LONG", conditions=[...], reason_codes=[...], plan=...)   # Res üretir
self.plan(d, b, stop, target_r=None, target_price=None, setup=None, frozen=None, stop_rule="")
Base.side_ok(d, entry, stop)   # LONG'da stop < giriş, SHORT'ta stop > giriş olmalı
```

### 2.4 `Res` — dönüş nesnesi

| Alan | Ne |
|---|---|
| `result` | `LONG` / `SHORT` / `NONE` / `HOLD` |
| `conditions` | `cond(...)` listesi |
| `reason_codes` | Kod listesi — **huni bunları sayar**, §7'ye bak |
| `plan` | Giriş planı (yalnız `LONG`/`SHORT` için) |
| `exit` | Sahip olunan pozisyon için `{"reason": ...}` |
| `stop_update` | Sahip olunan pozisyon için daha sıkı stop (yalnız lehe) |
| `reverse` | Pozisyonu kapat ve ters yöne gir (yalnız AlphaTrend kullanıyor) |
| `status` | `EVALUATED` (normal) veya başka bir durum — huni ayrı sayar |

---

## 3. Üç koşum türü

Her strateji aynı şekilde koşmaz. `nmemobot/strategies/host.py` üçe ayırır:

| Tür | Nerede koşar | Hangileri | Nasıl tetiklenir |
|---|---|---|---|
| **BAR** (18 adet) | `StrategyHost` (Actor) | `PORTED` haritasındakiler | Her kapanmış 15m mumunda, sembol × strateji |
| **GROUP** (2 adet) | `GroupHost` (`group_host.py`) | `S17_COINTEGRATION_PAIRS`, `S19_CROSS_SECTIONAL_MOMENTUM` | Kendi yeniden dengeleme saatiyle; çok bacaklı/sepet |
| **NODE** (1 adet) | `S11Host` (`s11_host.py`) | `S11_CROSS_CRYPTO_LEAD_LAG` | Kendi 10 dakikalık saatiyle (`bar_driven=False`), 1m mumları |

`ALL_SIDS = PORTED anahtarları + GROUP_SIDS + NODE_SIDS` → toplam **21**.

**Yeni strateji genellikle BAR türüdür.** GROUP/NODE yazmadan önce iki kez düşün: ayrı bir Actor, ayrı ısınma, ayrı
risk bağlantısı ve ayrı test demektir.

---

## 4. Strateji listesi (koddan okunmuştur)

`nb/n15` = `need_bars()` / `need_15m()`. `A`=`available`, `R`=`research`, `B`=`bar_driven`.
Sürümler: S01-S10 ve S17-S19 → `1.0.0`; S12-S16, S20, S21 → `0.1.0`; S11 motoru → `0.2.0`.

| Kod | Ad | TF | HTF | data_needs | nb/n15 | Bayraklar | Sınıf |
|---|---|---|---|---|---|---|---|
| S01_ALPHATREND | AlphaTrend | 15m | — | ohlc | 24/25 | A1 R0 B1 | `suite_strategies:S01AlphaTrend` |
| S02_EMA_TREND | EMA Trend Kırılımı | 15m | — | ohlc | 205/206 | A1 R0 B1 | `suite_strategies:S02EmaTrend` |
| S03_FVG | Swing Imbalance / FVG | 4h | — | ohlc | 208/**3344** | A1 R0 B1 | `suite_strategies:S03Fvg` |
| S04_DONCHIAN | Donchian Kanal Kırılımı | 1h | — | ohlc | 36/148 | A1 R0 B1 | `suite_strategies:S04Donchian` |
| S05_RANGE_MEANREV | Yatay Piyasa Ortalamaya Dönüş | 15m | 1h | ohlc | 43/121 | A1 R0 B1 | `suite_strategies:S05MeanRev` |
| S06_VWAP_RECLAIM | Günlük VWAP Geri Kazanımı | 15m | — | ohlc | 40/41 | A1 R0 B1 | `suite_strategies:S06Vwap` |
| S07_SQUEEZE | Volatilite Sıkışması ve Açılımı | 15m | — | ohlc | 40/41 | A1 R0 B1 | `suite_strategies:S07Squeeze` |
| **S08_FUNDING_OI** | Fonlama ve Açık Pozisyon Aşırılığı Dönüşü | 1h | — | **ohlc, funding, open_interest** | 28/116 | A1 R0 B1 | `suite_strategies:S08FundingOi` |
| S09_PREV_DAY_FAIL | Önceki Gün Seviyesi Kırılım Başarısızlığı | 15m | — | ohlc | 194/195 | A1 R0 B1 | `suite_strategies:S09PrevDay` |
| S10_CVD_DIVERGENCE | CVD Uyumsuzluğu ve Fiyat Teyidi | 15m | — | **ohlc, taker_buy_volume** | 26/27 | A1 R0 B1 | `suite_strategies:S10Cvd` |
| S11_CROSS_CRYPTO_LEAD_LAG | Çapraz Kripto Öncü-Gecikmeli | — | — | 1m mumları | — | **NODE**, `bar_driven=0` | `s11_host:S11Host` + `leadlag.py` (motor sürümü 0.2.0) |
| S12_FIBONACCI_TREND_PULLBACK | Fibonacci Trend Geri Çekilmesi | 4h | — | ohlc | 210/**3376** | A1 **R1** B1 | `structural:S12FibPullback` |
| S13_ORDER_BLOCK_BOS_RETEST | Order Block BOS Retest | 1h | 4h | ohlc | 72/**3284** | A1 **R1** B1 | `structural:S13OrderBlock` |
| S14_SUPPLY_DEMAND_RETEST | Supply & Demand Retest | 15m | 4h | ohlc | 20/**3281** | A1 **R1** B1 | `structural:S14SupplyDemand` |
| S15_PIVOT_SR_BREAKOUT_RETEST | Pivot Destek/Direnç Kırılımı ve Retest | 15m | 4h | ohlc | 30/1345 | A1 **R1** B1 | `structural:S15PivotSR` |
| S16_SMC_SWEEP_MSS_RETEST | SMC Likidite Sweep → MSS → FVG/OB Retest | 15m | 1h | ohlc | 44/65 | A1 **R1** B1 | `smc:S16SmartMoney` |
| S17_COINTEGRATION_PAIRS | Cointegration Pairs Trading | 1h | — | ohlc | — | **A0** R1 B0, **GROUP** | `s17_19:S17CointPairs` |
| S18_INTRADAY_MOMENTUM | Intraday Momentum & Reversal | 15m | 4h | ohlc | 333/334 | A1 **R1** B1 | `s17_19:S18IntradayMomentum` |
| S19_CROSS_SECTIONAL_MOMENTUM | Cross-Sectional Momentum | 1h | — | ohlc | — | **A0** R1 B0, **GROUP** | `s17_19:S19CrossSectionalMomentum` |
| S20_SUPERTREND | Supertrend | 15m | — | ohlc | 20/21 | A1 **R1** B1 | `s20_supertrend:S20Supertrend` |
| S21_ELLIOTT_WAVE | Elliott Dalga Teorisi | 4h | — | ohlc | 60/976 | A1 **R1** B1 | `s21_elliott_wave:S21ElliottWave` |

**S17 ve S19 `available=False`**: algoritma ve çok bacaklı/sepet yürütme motoru hazır (mock borsa ile test edildi),
ama gerçek Binance adaptörüne ve canlı veri akışına bağlantı **kullanıcı onayı bekliyor** (`NOT_CONNECTED`).
Bağlantı tamamlanmadan etkinleştirilemezler.

**Isınma yükü uyarısı:** 4h stratejiler (S03, S12, S13, S14) sembol başına **3300'e yakın** 15m mumu ister.
StrategyHost bunları sembol başına **tek** istekte birleştirir (`isinma[sym] = max(...)`), ama yine de yeni bir
ağır strateji açmadan önce ısınma yükünü hesapla.

---

## 5. `data_needs` — veri bağımlılıkları

| Değer | Kaç strateji | Nereden gelir | Yoksa ne olur |
|---|---|---|---|
| `ohlc` | 18 | 15m mumları (doğrulanmış) | Strateji hiç koşmaz |
| `funding` | 1 (S08) | **MarketContext** (`market_ctx.py`) | `UNRATED`, sinyal yok |
| `open_interest` | 1 (S08) | **MarketContext** | `UNRATED`, sinyal yok |
| `taker_buy_volume` | 1 (S10) | 15m mum verisinin kendisi | `UNRATED`, sinyal yok |

### 5.1 Funding / OI bağlamı — ayarlanabilir

`funding` veya `open_interest` isteyen strateji, **MarketContext**'in o sembol için veri toplamasına bağlıdır.
Sembol başına yenileme **5 herkese açık REST isteği** tutar (1 funding + 4 sayfa OI) ve **15 dakikada bir**
tekrarlanır. Bu yüzden tavan vardır.

Ayar dosyası: **`data/settings/market_context.json`** (arayüzden değiştirilir, bot 10 sn içinde uygular)

```json
{
  "enabled": true,
  "strategies": null,
  "max_symbols": 60
}
```

| Alan | Anlam |
|---|---|
| `enabled` | `false`: bağlam hiç toplanmaz; bağımlı stratejiler sinyal üretmez |
| `strategies` | `null` = **izin listesindekiler + bağımlılar** (varsayılan). Liste = tam olarak o stratejiler. `[]` = hiçbiri |
| `max_symbols` | 1–300 arası tavan (varsayılan 60). Aşılırsa alfabetik ilk N sembol alınır, atlananlar günlüğe yazılır |

**Bağımlı stratejiler** (`MARKET_CTX_BAGIMLI`): şu an yalnız `S08_FUNDING_OI`. Bunlar bağlam kapsamı dışında
kalırsa **sinyal üretmez** — kullanıcı yine de çıkarabilir (karar onundur), ama hem arayüzde hem günlükte uyarı çıkar.

Okuyucu: `read_market_ctx(data_dir, allowed)` → `host.py`. Dosya yoksa/bozuksa **varsayılana düşer** (bağlam
eksikliği emir açtırmaz, yalnız bağımlı stratejiyi susturur — bu yüzden burada fail-closed gerekmez; izin listesi
kararı ayrıdır ve o fail-closed'dır).

API ucu: `GET`/`POST /api/strategies/market-context` (POST yalnız 127.0.0.1'den, `confirm:true` şart, her
değişiklik `settings/market_context_history.jsonl` dosyasına yazılır).

**Yeni strateji funding/OI istiyorsa**: `data_needs` listesine ekle **ve** `MARKET_CTX_BAGIMLI` içine kodunu yaz —
yoksa kullanıcı o stratejiyi bağlam dışında bıraktığında hiçbir uyarı almaz, strateji sessizce susar.

---

## 6. İsteğe bağlı filtreler (`opt_filters`)

`nmemobot/strategies/optfilters.py`. Kullanıcının **herhangi bir stratejiye** ekleyebileceği, stratejinin kendi
mantığına dokunmayan ek şartlar. Ham sinyal üretilir, filtre keserse işlem açılmaz.

**Katalog (16 filtre):**

`adx_min` · `rsi_band` · `ema_trend` · `regression` · `volume_z` · `price_z` · `roc_atr` · `aroon` ·
`cooldown` · `retest` · `vwap_slope` · `vwap_residual_z` · `liquidity` · `htf_trend` · `confirm` · `stop_mult`

Bunlardan ikisi **değiştirici** (`MODIFIERS`), yani kesmez, davranışı değiştirir: `confirm`, `stop_mult`.

| Sabit | Değerler |
|---|---|
| `CONFIRM_TYPES` | `CLOSE_BEYOND_SIGNAL_EXTREME`, `CLOSE_BEYOND_SIGNAL_CLOSE`, `DIRECTIONAL_CANDLE` |
| `HTF_METHODS` | `EMA`, `REGRESSION`, `ALPHATREND` |

Her filtrenin `status` alanı var: 15 tanesi **`IMPLEMENTED_NOT_VALIDATED`** (yazıldı, kanıtlanmadı),
**`liquidity` ise `NOT_IMPLEMENTED`** — katalogda görünür ama henüz çalışmaz, açılırsa iş yapmaz.
`SUGGESTED[sid]` her strateji için önerilen filtreleri tutar (öneri, zorunluluk değil).

Yardımcılar: `defaults()`, `merged()`, `validate()`, `describe()`, `enabled()`, `key()`.

**Yeni strateji eklerken**: `SUGGESTED` içine bir satır eklemek iyi olur (boş liste de olur — `S11` öyle), ama
zorunlu değil: kod `SUGGESTED[sid]` diye erişmiyor, yalnız `describe()` içinde topluca dönüyor. Eksikse çökme olmaz,
arayüzde öneri görünmez. Şu an 11 strateji listede yok.

---

## 7. Huni sayaçları — "neden işlem açmadı" nasıl cevaplanır

`signals.jsonl` **yalnız sinyal üretilen barları** tutar. Bu yüzden ayrı bir sayaç var:
**`data/strategy/funnel_counters.json`**, `_funnel_say()` tarafından **her değerlendirmede** yazılır
(en çok 60 saniyede bir diske, duvar saatiyle; `on_stop`'ta zorla).

Sayaç anahtarları (sırayla kontrol edilir, ilk eşleşen sayılır):

| Anahtar | Ne demek |
|---|---|
| `degerlendirme` | Toplam değerlendirme (her zaman artar) |
| `isinma_beslemesi` | Geçmiş mumlarla besleme — karar üretmez |
| `cikti_yok` | Strateji `None` döndürdü |
| `durum:<STATUS>` | `status != EVALUATED` |
| `isinma` | `WARMUP` veya `HTF_WARMUP` gerekçesi |
| `sinyal` | `LONG` veya `SHORT` |
| `filtre_kesti` | Ham sinyal vardı, `OPT_FILTER_BLOCKED*` kesti (huni: **ham sayılır**) |
| `sinyalsiz` | Koşullar tutmadı |
| `neden:<KOD>` | İlk iki `reason_codes` değeri (sayaç şişmesin diye en fazla iki) |

Huni raporu: `nmemobot/reports/signal_funnel.py`. Sayaç yoksa `UNRATED` / `SAYAC_YOK` döner — **sıfır sayılmaz**.

**Yeni strateji eklerken**: `reason_codes` değerlerini anlamlı ve sabit tut. Kodu değiştirirsen eski sayaçlar
anlamsızlaşır. Yeni bir engelleme türü eklersen `_funnel_say()` içine bir dal eklemen gerekebilir, yoksa
`sinyalsiz` kovasına düşer ve ayırt edilemez.

---

## 8. Zincirin geri kalanı — strateji nereye bağlanır

```
15m mumları → StrategyHost → strateji.on_bar() → Res
                                                  ↓
                                        Koordinatör (çakışma çözümü)
                                                  ↓
                                        Haber kapısı (EVENT_GATED_V1)
                                                  ↓
                                        Risk (miktar, slot, limit)  ← strateji burayı AŞAMAZ
                                                  ↓
                                        ExecutionCore (emir + stop)
                                                  ↓
                                        Defter / karar kayıtları
```

| Katman | Dosya | Stratejiyi nasıl etkiler |
|---|---|---|
| Koordinatör | `coordinator/coordinator.py` | Aynı sembolde birden fazla strateji sinyal verirse önceliği belirler. **Yeni strateji buradaki listeye de eklenmeli.** |
| Haber kapısı | `news/actor.py` | Kapsam yetersizse `NEWS_WAIT`; stratejiden bağımsız, hepsine uygulanır |
| Risk | `risk/engine.py` | Miktar, slot (sembol başına), limitler. Onay olmadan emir yok |
| Yürütme | `execution/core.py` | Emir + koruyucu stop. Stop genişlerse miktar azalır |
| İzin listesi | `data/settings/strategies_allowed.json` | Listede olmayan strateji **emir göndermez** (sinyal üretir, gölgede kalır) |

**İzin listesi sözleşmesi (önemli):** `allowed is None` = **HEPSİ İZİNLİ**, boş liste değil. 28.12.2026'da bu
karıştırıldı ve `TypeError: argument of type 'NoneType' is not iterable` ile bot hiç açılamadı. Yeni kod yazarken
`if allowed is None or sid in allowed` kalıbını kullan.

---

## 9. Yeni strateji ekleme — kontrol listesi

Sırayla. Her madde bir "bağlantısız kalma" noktasıdır.

### 9.1 Kod
- [ ] Sınıfı yaz: `Base`'den türet, `sid` / `name` / `desc` / `rules` / `PARAMS` / `data_needs` doldur.
- [ ] `on_bar(self, b, ctx) -> Res` yaz. Her koşul için `cond(...)` üret — arayüz bunları gösterir.
- [ ] `need_bars()` (ve htf varsa `need_htf()` + `on_htf()`) yaz. `need_15m()`'e **dokunma**, otomatik hesaplanır.
- [ ] Araştırma adayıysa `research = True` (varsayılan kapalı demektir).
- [ ] Bu yapıda koşamıyorsa `available = False` **ve** `unavailable_reason` yaz — arayüzde aynen gösterilir.
- [ ] Eksik veride `UNRATED` döndür, **asla sıfır sayma**.

### 9.2 Kayıtlar (atlanırsa strateji görünmez veya çöker)
- [ ] `host.py` → `PORTED` haritasına `"SID": "modül:Sınıf"` ekle (BAR türü için).
- [ ] Sınıfa `version = "0.1.0"` yaz (Base varsayılanı `1.0.0`). `Res.to_dict()` **önce sınıfın kendi
      sürümünü** okur, yoksa `suite_strategies.VERSION` sözlüğüne düşer. Sürümsüz strateji = karar kayıtlarında
      `strategy_version: null` = Kanıt Masası eski ve yeni işlemleri ayıramaz.
- [ ] `optfilters.py` → `SUGGESTED` içine bir satır eklemek **iyi olur ama zorunlu değil** (`SUGGESTED[sid]`
      erişimi yok, yalnız `describe()` topluca döner; eksikse arayüzde öneri görünmez, çökme olmaz).
- [ ] `coordinator/coordinator.py` → öncelik listesine ekle.
- [ ] funding/OI istiyorsa → `host.py` içindeki `MARKET_CTX_BAGIMLI` listesine ekle.
- [ ] GROUP/NODE ise → `GROUP_SIDS` / `NODE_SIDS` ve kendi Actor'ü.

### 9.3 Taşıma kuralı (eski bottan geliyorsa)
- [ ] **Olduğu gibi kopyalama** — daha sade, daha işlevsel, daha stabil hâle getir.
- [ ] Dosya başına kaynağı yaz: `Kaynak: wolcady/Memobot <yol> @ <commit>`. `tools/kaynak_dokumu.py --kontrol`
      bunu denetler.

### 9.4 Arayüz
- [ ] **Önce mevcut arayüze bak.** Strateji ekranı zaten listeyi, izin listesini, funding/OI panelini ve detay
      sayfasını çiziyor; yeni strateji bunlara kendiliğinden düşer. Yeni panel yazma.
- [ ] Yeni bir ayar türü eklediysen: `/api/strategies/...` ucu + mevcut ekrana bir satır. Sahte veri yok —
      veri yoksa `—` veya `VERİ YOK` yaz.

### 9.5 Testler ve doğrulama
- [ ] `tests/strategies/` altına sözleşme testi: eksik veride sinyal yok, stop yönü doğru (`side_ok`),
      `need_15m` beklenen değerde.
- [ ] Tam süit: `python -m pytest -q`
- [ ] `python tools/tarama.py` → **0 bulgu** olmalı
- [ ] `python tools/kaynak_dokumu.py --kontrol`
- [ ] `NM_CHROME=/usr/bin/google-chrome python tools/ui_inventory.py` → bekleyen öğe olmamalı
- [ ] Pilot backtest + Kanıt Masası (`research/proof.py`): maliyet ×2, en iyi 5 çıkarılınca, Monte Carlo (1000
      permütasyon), DSR, seri bağımlılık. Örneklem eşiği 100 işlem (yavaş TF'de 50).

### 9.6 Olgunluk kapıları (§9.3 kuralı — strateji ne zaman "geçti" sayılır)
≥100 OOS işlem **veya** ≥90 gün, DSR ≥ 0,95, PBO ≤ 0,2, maliyetli PF ≥ 1,2, düşüş limitleri içinde —
**artı** iki elle ölçüt: Demo-backtest tutarlılığı ve kullanıcı onayı. Otomatik verilebilecek en iyi not
`AUTO_PASSED`'dir; "geçti" kararı insana aittir.

---

## 10. Öğrenme döngüsü — bot kendi kendine öğrenmez

```
Defter → Ölçüm → Kanıt Masası → SENİN KARARIN → ayar değişikliği → Defter
```

Optuna dahil hiçbir bileşen ayarı kendiliğinden değiştirmez; **öneri üretir, uygulamaz**. Risk limitleri ve kayıtlı
ayarlar yalnız kullanıcı tarafından, arayüzden değiştirilir. Bu belgeye yeni bir "otomatik ayarlama" özelliği
eklenecekse, önce bu cümlenin hâlâ doğru olup olmadığına karar verilmelidir.
