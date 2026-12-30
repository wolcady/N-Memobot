"""StrategyHost: taşınan stratejileri ana süreçte (parça 0) çalıştıran Nautilus Actor'ü.

  * Ayar: data/settings/strategy_settings.json (eski botun dosyası ilk açılışta aynen aktarılır; kullanıcı UI'dan
    değiştirir).  Yalnız active=true ve TAŞINMIŞ stratejiler çalışır; taşınmamış aktif strateji günlüğe yazılır.
  * Her strateji kendi sembol listesi için KAPANMIŞ 15m Binance mumlarını alır (ısınma: need_15m mum), eksik mumda
    strateji sıfırlanır (eski tf.py kuralı: mum sentezlenmez).
  * Çıktılar emir değil NİYETTİR: msgbus "nm.strategy" -> ExecutionCore (Risk, limitler, kill switch).  Strateji
    Risk'i aşamaz, boyutlandırmaz.
  * Aynı sembolde aynı anda tek pozisyon (eski max_per_symbol=1): sahip strateji pozisyonun kaynağıdır.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from collections import Counter
from datetime import timedelta
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

from nautilus_trader.common.actor import Actor
from nautilus_trader.config import ActorConfig
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.identifiers import InstrumentId

from nmemobot.strategies.isinma import IsinmaKuyrugu
from nmemobot.strategies.tf import IV, XBar

PORTED = {"S20_SUPERTREND": "nmemobot.strategies.s20_supertrend:S20Supertrend",
          **{sid: f"nmemobot.strategies.suite_strategies:{cls}" for sid, cls in (
              ("S01_ALPHATREND", "S01AlphaTrend"), ("S02_EMA_TREND", "S02EmaTrend"), ("S03_FVG", "S03Fvg"),
              ("S04_DONCHIAN", "S04Donchian"), ("S05_RANGE_MEANREV", "S05MeanRev"), ("S06_VWAP_RECLAIM", "S06Vwap"),
              ("S07_SQUEEZE", "S07Squeeze"), ("S08_FUNDING_OI", "S08FundingOi"), ("S09_PREV_DAY_FAIL", "S09PrevDay"),
              ("S10_CVD_DIVERGENCE", "S10Cvd"))},
          "S12_FIBONACCI_TREND_PULLBACK": "nmemobot.strategies.structural:S12FibPullback",
          "S13_ORDER_BLOCK_BOS_RETEST": "nmemobot.strategies.structural:S13OrderBlock",
          "S14_SUPPLY_DEMAND_RETEST": "nmemobot.strategies.structural:S14SupplyDemand",
          "S15_PIVOT_SR_BREAKOUT_RETEST": "nmemobot.strategies.structural:S15PivotSR",
          "S16_SMC_SWEEP_MSS_RETEST": "nmemobot.strategies.smc:S16SmartMoney",
          "S18_INTRADAY_MOMENTUM": "nmemobot.strategies.s17_19:S18IntradayMomentum",
          "S21_ELLIOTT_WAVE": "nmemobot.strategies.s21_elliott_wave:S21ElliottWave"}
GROUP_SIDS = ("S17_COINTEGRATION_PAIRS", "S19_CROSS_SECTIONAL_MOMENTUM")   # GroupHost
NODE_SIDS = ("S11_CROSS_CRYPTO_LEAD_LAG",)
# Funding/OI bağlamının en çok kaç sembol için toplanacağı. Sembol başına yenileme 5 herkese açık REST isteği
# tutar ve 15 dakikada bir tekrarlanır; sınır olmadan izin listesi genişleyince bot asılıyor (28.12.2026).
MARKET_CTX_MAX = 60                        # varsayılan tavan; arayüzden değiştirilebilir
# Funding/OI verisi olmadan ÇALIŞAMAYAN stratejiler: bağlam listesinden çıkarılırlarsa sinyal üretmezler (eksik veri
# sıfır sayılmaz). Kullanıcı yine de çıkarabilir — karar onundur — ama uyarı yazılır.
MARKET_CTX_BAGIMLI = ("S08_FUNDING_OI",)
ALL_SIDS = tuple(sorted(set(PORTED) | set(GROUP_SIDS) | set(NODE_SIDS)))   # izin listesine girebilecek her strateji
TIMEFRAMES = ("15m", "30m", "1h", "2h", "4h")      # hepsi doğrulanmış 15m mumlardan (eski tf.Agg; mum sentezlenmez)


def load_class(path: str):
    import importlib
    mod, cls = path.split(":")
    return getattr(importlib.import_module(mod), cls)


def bar_to_xbar(bar: Bar) -> XBar:
    """Binance kline ts_event = kapanış (açılış + 15 dk - 1 ms ya da + 15 dk): açılış = (ts - 1 ms) kovası."""
    ts_ms = bar.ts_event // 1_000_000
    open_ms = (ts_ms - 1) // IV * IV
    q = getattr(bar, "quote_volume", None)                 # BinanceBar: USDT hacmi ve taker alış (S06 VWAP, S10 CVD)
    tbb = getattr(bar, "taker_buy_base_volume", None)
    return XBar(open_ms, IV, float(bar.open), float(bar.high), float(bar.low), float(bar.close), float(bar.volume),
                None if q is None else float(q), None if tbb is None else float(tbb))


def read_market_ctx(data_dir, allowed: tuple | None) -> dict:
    """Funding/OI bağlamı ayarı: data/settings/market_context.json (arayüzden değiştirilir, bot yeniden başlamadan).

    Dönüş: {"enabled", "strategies" (None = izin listesi + bağımlılar), "max_symbols", "kaynak", "uyarilar"}.
    Dosya yoksa/bozuksa VARSAYILANA düşülür: bağlam eksikliği emir açtırmaz, yalnız bağımlı stratejileri susturur,
    bu yüzden burada fail-closed gerekmez (izin listesi kararı ayrıdır ve o fail-closed'dır).
    """
    out = {"enabled": True, "strategies": None, "max_symbols": MARKET_CTX_MAX, "kaynak": "varsayılan",
           "uyarilar": []}
    f = Path(data_dir) / "settings" / "market_context.json"
    if f.exists():
        try:
            d = oku_nesne(f)
            if not isinstance(d, dict):
                raise ValueError("nesne değil")
            out["enabled"] = bool(d.get("enabled", True))
            st = d.get("strategies")
            if st is not None:
                if not isinstance(st, list) or any(not isinstance(x, str) for x in st):
                    raise ValueError("strategies listesi geçersiz")
                bilinmeyen = [x for x in st if x not in ALL_SIDS]
                if bilinmeyen:
                    out["uyarilar"].append(f"tanınmayan strateji yok sayıldı: {', '.join(sorted(bilinmeyen))}")
                out["strategies"] = tuple(x for x in st if x in ALL_SIDS)
            m = d.get("max_symbols", MARKET_CTX_MAX)
            if not isinstance(m, int) or not 1 <= m <= 300:
                raise ValueError("max_symbols 1-300 arası olmalı")
            out["max_symbols"] = m
            out["kaynak"] = "dosya (arayüz)"
        except (OSError, ValueError) as e:
            return {**out, "enabled": True, "strategies": None, "max_symbols": MARKET_CTX_MAX,
                    "kaynak": "varsayılan", "uyarilar": [f"ayar okunamadı ({type(e).__name__}: {e}), "
                                                         f"varsayılan kullanılıyor"]}
    # Bağımlı strateji kapsam dışında kaldıysa UYARI: o strateji funding/OI eksik koduyla hiç sinyal üretmez.
    if not out["enabled"]:
        out["uyarilar"] += [f"funding/OI bağlamı KAPALI: {sid} sinyal üretmez" for sid in MARKET_CTX_BAGIMLI]
        return out
    # Varsayılanda kapsam = izin listesi + BAĞIMLILAR (host da böyle hesaplıyor); uyarı yalnız kullanıcı açıkça
    # bir liste verip bağımlıyı dışarıda bıraktığında ya da bağlamı kapattığında çıkar.
    kapsam = set(out["strategies"]) if out["strategies"] is not None else (
        (set(allowed) | set(MARKET_CTX_BAGIMLI)) if allowed is not None else set(ALL_SIDS))
    out["uyarilar"] += [f"{sid} funding/OI verisine bağımlı ama bağlam kapsamında değil: bu strateji sinyal "
                        f"ÜRETMEZ (eksik veri sıfır sayılmaz)" for sid in MARKET_CTX_BAGIMLI if sid not in kapsam]
    return out


def read_allowed(data_dir, fallback: tuple | None) -> tuple[tuple[str, ...] | None, str]:
    """Demo izin listesi: data/settings/strategies_allowed.json varsa O geçerlidir, yoksa config'teki değer.
    Tek kaynak (risk_limits.json deseni): kullanıcı arayüzden değiştirince bot yeniden başlamadan uygular.
    Dosya bozuksa config'e DÜŞÜLMEZ — en dar liste (boş küme) geçerli olur, çünkü sessizce genişlemek riski artırır."""
    f = Path(data_dir) / "settings" / "strategies_allowed.json"
    if not f.exists():
        return (tuple(fallback) if fallback is not None else None), "config"
    try:
        d = oku_nesne(f)
        a = d.get("allowed")
        if a is None:
            return None, "dosya (hepsi)"
        if not isinstance(a, list) or any(not isinstance(x, str) for x in a):
            raise ValueError("allowed listesi geçersiz")
        return tuple(a), "dosya"
    except (OSError, ValueError) as e:
        return (), f"dosya okunamadı ({type(e).__name__}): hiçbir strateji emir göndermez"


def import_settings(path: Path, legacy: str | None) -> str | None:
    if path.exists() or not legacy or not Path(legacy).exists():
        return None
    oku_nesne(Path(legacy), ad="strategy_settings.json (eski bot)")   # biçim kontrolü: nesne değilse aktarılmaz
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(legacy, path)
    return legacy


class StrategyHostConfig(ActorConfig, frozen=True):
    data_dir: str = "data"
    settings_import_from: str | None = None
    warmup_extra_bars: int = 5
    allowed: tuple[str, ...] | None = None       # Demo'da çalışmasına izin verilen stratejiler (None = taşınmış hepsi)
    market_context: bool = True                  # S08 funding/OI bağlamı REST'ten (testlerde kapalı)
    reload_s: int = 10                           # ayar/durum yoklaması (backtest: seyrek; dosya yazımı yavaşlatır)
    # Saniyede kaç ısınma isteği (499'luk parça = ağırlık 2). 5 x 2 x 60 = dakikada 600; market_data
    # ~960 kullanıyor (warmup_requests_per_s: 8), sınır 2400. Bkz. strategies/isinma.py.
    warmup_requests_per_s: int = 5
    # VAL-01 LATE varyantı: giriş sinyalini bu kadar bar GECİKTİR (0 = üretim davranışı, değişmez).
    # Amaç: "kâr tam zamanlamaya mı bağlı?" sorusunu ölçmek. Bir bar geç girince kâr buharlaşıyorsa sonuç
    # gerçek değildir. Yalnız YENİ GİRİŞ (entry/reverse) gecikir; çıkış, stop ve kapanış ASLA geciktirilmez.
    signal_delay_bars: int = 0


class StrategyHost(Actor):
    def __init__(self, config: StrategyHostConfig) -> None:
        super().__init__(config)
        self.settings_path = Path(config.data_dir) / "settings" / "strategy_settings.json"
        self.runners: dict[tuple[str, str], object] = {}      # (strateji, sembol) -> örnek
        self._gecikmeli: dict[str, dict] = {}                 # VAL-01 LATE: sembol -> bekleyen giriş
        from nmemobot.strategies.market_ctx import MarketContext
        self.market = MarketContext(data_dir=config.data_dir)            # funding/OI bağlamı (arka planda)
        self.last_open: dict[tuple[str, str], int] = {}
        self._funnel: dict[str, Counter] = {}       # strateji -> aşama sayaçları (huni)
        self._funnel_ms = 0                          # son yazım anı
        self._funnel_since = 0                       # sayacın başladığı an
        self._mtime = None
        self.not_running: dict[str, str] = {}                  # N6 UI: aktif ama çalışmayan strateji -> gerekçe
        self._warm = IsinmaKuyrugu(config.warmup_requests_per_s)   # ağırlık bilinçli ısınma (bkz. isinma.py)

    # ---- ayar
    def on_start(self) -> None:
        try:
            src = import_settings(self.settings_path, self.config.settings_import_from)
            if src:
                self.log.warning(f"[STRATEJİ] ayarların eski bottan aynen aktarıldı: {src}")
        except Exception as e:  # noqa: BLE001
            self.log.error(f"[STRATEJİ] ayar aktarılamadı: {e}")
        self._reload()
        self.clock.set_timer("strategy_settings", timedelta(seconds=self.config.reload_s), callback=lambda e: self._tick())
        # Isınma kuyruğu ayrı ve SIK tempoda boşaltılır: reload_s (10 sn) ısınma için fazla seyrek olurdu.
        self.clock.set_timer("strategy_warmup", timedelta(seconds=1), callback=lambda e: self._warm_tick())

    def _warm_tick(self) -> None:
        if not self._warm:
            return
        self._warm.bosalt(lambda bt, bas, son, lim: self.request_bars(bt, start=bas, end=son, limit=lim))
        if not self._warm:
            self.log.info(f"[STRATEJİ] ısınma tamam: {self._warm.gonderilen} istek, "
                          f"{self._warm.harcanan_agirlik} ağırlık")

    def _tick(self) -> None:
        self._reload()
        self._write_status()

    def _write_status(self) -> None:
        """N6 UI-07: data/status/strategies.json (çalışan strateji|sembol, son mum, çalışmayan aktiflerin gerekçesi)."""
        try:
            p = Path(self.config.data_dir) / "status" / "strategies.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            run = [{"strategy_id": sid, "symbol": sym, "timeframe": (getattr(r, "_params_src", None) or (None, None))[1],
                    "last_bar_open_ms": self.last_open.get((sid, sym))} for (sid, sym), r in self.runners.items()]
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps({"at_ms": self.clock.timestamp_ns() // 1_000_000,
                                       "allowed": list(self.config.allowed) if self.config.allowed is not None else None,
                                       "ported": sorted(PORTED), "runners": run, "not_running": self.not_running},
                                      ensure_ascii=False), encoding="utf-8")
            import os
            os.replace(tmp, p)
        except Exception as e:  # noqa: BLE001
            self.log.warning(f"[UI] strateji durumu yazılamadı: {e}")

    def on_stop(self) -> None:
        self._funnel_yaz(0, zorla=True)                 # son sayaçlar diske (backtest raporu bunu okur)
        self.market.stop()
        if "strategy_settings" in self.clock.timer_names:
            self.clock.cancel_timer("strategy_settings")

    def _reload(self) -> None:
        m = self.settings_path.stat().st_mtime if self.settings_path.exists() else None
        if m == self._mtime:
            return
        self._mtime = m
        if m is None:
            self.log.info("[STRATEJİ] ayar dosyası yok: strateji çalışmıyor")
            return
        try:
            d = oku_nesne(self.settings_path, ad="strategy_settings.json")
        except (OSError, ValueError) as e:
            self.log.error(f"[STRATEJİ] ayar okunamadı, mevcut stratejiler aynen sürüyor: {e}")
            return
        want, cfgs = {}, {}
        self.not_running = {}
        allowed, allow_src = read_allowed(self.config.data_dir, self.config.allowed)
        if (allowed, allow_src) != getattr(self, "_allow_last", None):
            self.log.info(f"[STRATEJİ] Demo izin listesi: {allow_src} · "
                          f"{'taşınmış hepsi' if allowed is None else f'{len(allowed)} strateji'}")
            self._allow_last = (allowed, allow_src)
        for sid, cfg in (d.get("strategies") or {}).items():
            if not cfg.get("active"):
                continue
            if sid in GROUP_SIDS:                        # çok bacaklı: GroupHost (group_host.py) çalıştırır
                continue
            if sid not in PORTED:
                self.log.warning(f"[STRATEJİ] {sid} aktif ama henüz taşınmadı (N4): çalışmıyor")
                self.not_running[sid] = "henüz taşınmadı (N4)"
                continue
            if allowed is not None and sid not in allowed:
                self.log.info(f"[STRATEJİ] {sid} aktif ama Demo izin listesinde değil ({allow_src})")
                self.not_running[sid] = "Demo izin listesinde değil"
                continue
            tf = cfg.get("timeframe", "15m")
            if tf not in TIMEFRAMES:
                self.log.warning(f"[STRATEJİ] {sid}: zaman dilimi {tf} desteklenmiyor (15m tabanlı: {TIMEFRAMES})")
                self.not_running[sid] = f"zaman dilimi {tf} desteklenmiyor"
                continue
            for sym in cfg.get("symbols") or []:
                want[(sid, sym)] = (cfg.get("params") or {}, tf)
                cfgs[(sid, sym)] = cfg
        # Funding/OI bağlamı: İZİN LİSTESİNDEKİ stratejiler + S08 (funding/OI'ye bağımlı, gölgede ölçülsün diye).
        # 28.12.2026 sabahı tüm etkin sembollere genişletilmişti; akşam izin listesi açılınca runner sayısı 33'ten
        # 320'ye çıktı ve hedef ~150 sembole ulaştı. Sembol başına yenileme 5 REST isteği tutuyor (1 funding +
        # 4 sayfa OI), 15 dakikada bir hepsi baştan çekiliyor: bot 10 dakikada bir HUNG/CRASHED oldu.
        # İzin verilmeyen strateji zaten emir açamaz; bağlamı olmaması kararı değiştirmez.
        mc = read_market_ctx(self.config.data_dir, allowed)
        if mc != getattr(self, "_mc_last", None):
            for u in mc["uyarilar"]:
                self.log.warning(f"[STRATEJİ] funding/OI bağlamı: {u}")
            self.log.info(f"[STRATEJİ] funding/OI bağlamı: {'AÇIK' if mc['enabled'] else 'KAPALI'} "
                          f"({mc['kaynak']}), en çok {mc['max_symbols']} sembol, stratejiler: "
                          f"{'izin listesi + bağımlılar' if mc['strategies'] is None else len(mc['strategies'])}")
            self._mc_last = mc
        if self.config.market_context and mc["enabled"] and want:
            # DİKKAT: allowed is None demek "HEPSİ İZİNLİ" (read_allowed sözleşmesi), boş liste demek değil.
            # 28.12.2026: burada `sid in allowed` yazılmıştı ve kullanıcı arayüzden tüm stratejileri açınca
            # (dosyaya allowed: null yazılır) StrategyHost START'ta TypeError ile çöktü, bot hiç açılamadı.
            if mc["strategies"] is not None:                 # arayüzden seçilmiş liste
                kapsam = set(mc["strategies"])
                hedef = {sym for (sid, sym) in want if sid in kapsam}
            else:                                            # varsayılan: izin listesi + bağımlı stratejiler
                hedef = {sym for (sid, sym) in want
                         if allowed is None or sid in allowed or sid in MARKET_CTX_BAGIMLI}
            tavan = mc["max_symbols"]
            if len(hedef) > tavan:
                atlanan = sorted(hedef)[tavan:]
                hedef = set(sorted(hedef)[:tavan])
                self.log.warning(f"[STRATEJİ] funding/OI bağlamı {tavan} sembolle sınırlandı; "
                                 f"{len(atlanan)} sembol dışarıda (ilk atlanan: {atlanan[:3]}). "
                                 f"Bu semboller için bağımlı stratejiler sinyal üretmez (sıfır sayılmaz).")
            self.market.start(hedef)
        for key in [k for k in self.runners if k not in want]:
            self.runners.pop(key)
            self.log.info(f"[STRATEJİ] durdu: {key[0]} {key[1]}")
        isinma: dict[str, int] = {}                      # sembol -> gereken en uzun ısınma (tek istek için)
        for key, (params, tf) in want.items():
            fsig = json.dumps(cfgs[key].get("opt_filters") or {}, sort_keys=True)
            if key in self.runners and getattr(self.runners[key], "_params_src", None) == (params, tf, fsig):
                continue
            sid, sym = key
            iid = InstrumentId.from_str(f"{sym}-PERP.BINANCE")
            if self.cache.instrument(iid) is None:
                self.log.warning(f"[STRATEJİ] {sid} {sym}: instrument yok (listelenmemiş?) — atlandı")
                continue
            from nmemobot.strategies.runner import Runner
            r = Runner(load_class(PORTED[sid]), sid, sym, {**cfgs[key], "timeframe": tf, "params": params})
            r._params_src = (params, tf, json.dumps(cfgs[key].get("opt_filters") or {}, sort_keys=True))
            self.runners[key] = r
            self.last_open.pop(key, None)
            n = r.need_15m() + self.config.warmup_extra_bars
            isinma[sym] = max(isinma.get(sym, 0), n)      # SEMBOL BAŞINA tek istek: en uzun ısınma kazanır
            self.log.info(f"[STRATEJİ] başladı: {sid} {sym} (ısınma {n} mum, parametreler {params})")
        # Isınma istekleri sembol başına BİR kez yapılır. Bir mum, o sembolin bütün runner'larına dağıtılıyor
        # (bkz. _feed), bu yüzden aynı barları her strateji için ayrı ayrı istemek boşunaydı: 28.12.2026 akşamı
        # izin listesi açılınca 320 runner oldu ve açılışta 320 istek çıktı; bot 600 sn'de bile hazır olamadı ve
        # bekçi her seferinde öldürdü (HUNG), güncellemeler de sağlık kontrolünü geçemediği için geri alındı.
        # VERİ KAYBI YOK: istek en uzun ısınmayı isteyen stratejiye göre yapılır, kısa olanlar fazlasını alır.
        now = self.clock.utc_now()
        # 30.12.2026: burada sembol başına TEK istek atılıyordu, kuyruksuz ve `limit=min(1500, n)` ile.
        # İki sorun birden: (1) Binance'de klines ağırlığı limite göre kademeli (>1000 -> 10) ve çok mum
        # isteyen 4 saatlik stratejiler tavana vuruyordu; (2) 35 sembol tek döngüde fırlatılınca saniyeler
        # içinde yüzlerce ağırlık çıkıyordu. Binance IP'yi bu yüzden yasaklıyordu ("Way too many requests").
        # Artık 499'luk parçalara bölünüp (ağırlık 2) sabit tempoyla gönderiliyor -- market_data'nın
        # zaten uyguladığı bütçe disiplininin aynısı.
        for sym, n in isinma.items():
            bt = BarType.from_str(f"{sym}-PERP.BINANCE-15-MINUTE-LAST-EXTERNAL")
            self.subscribe_bars(bt)
            self._warm.ekle(bt, now, n, 15)
        if isinma:
            self.log.info(f"[STRATEJİ] ısınma kuyruğu: {len(isinma)} sembol, {len(self._warm)} istek, "
                          f"{self._warm.bekleyen_agirlik()} ağırlık (runner sayısı {len(self.runners)}; "
                          f"aynı sembolün mumları tüm stratejilere dağıtılır)")

    # ---- mumlar
    def on_historical_data(self, data) -> None:
        if isinstance(data, Bar):
            self._feed(data, live=False)

    def on_bar(self, bar: Bar) -> None:
        self._feed(bar, live=True)
        if not self._funnel_since:
            self._funnel_since = bar.ts_event // 1_000_000
        self._funnel_yaz(bar.ts_event // 1_000_000)      # periyodik özet (en çok dakikada bir)

    def _feed(self, bar: Bar, live: bool) -> None:
        sym = bar.bar_type.instrument_id.symbol.value.removesuffix("-PERP")
        xb = bar_to_xbar(bar)
        if live and self.config.signal_delay_bars > 0:
            self._gecikmeli_yayimla(sym, xb)         # önceki barın bekleyen girişi bu barda çıkar
        batch = []
        for (sid, s), r in self.runners.items():
            if s != sym:
                continue
            key = (sid, s)
            last = self.last_open.get(key)
            if last is not None and xb.open_ms <= last:
                continue                                    # tekrar / eski mum
            if last is not None and xb.open_ms != last + IV:
                self.log.warning(f"[STRATEJİ] {sid} {sym}: mum boşluğu ({last} -> {xb.open_ms}), strateji sıfırlandı")
                r.reset()
            self.last_open[key] = xb.open_ms
            tick = float(self.cache.instrument(bar.bar_type.instrument_id).price_increment)
            out = r.feed(XBar(xb.open_ms, IV, xb.o, xb.h, xb.l, xb.c, xb.v, xb.q, xb.tbb),
                         {"pos": self._pos_ctx(sym, sid), "t": xb.close_ms, "market": self.market.get(sym),
                          "warm": not live,
                          "tick": tick})
            self._funnel_say(sid, out, live)            # huni sayacı: her DEĞERLENDİRME (sinyal kaydı yalnız sinyalleri tutar)
            if out is None:
                continue
            if live:
                batch.append((sid, out, out._tb))
        if live and batch:
            self._act_batch(sym, batch)

    def _owner_of(self, sym: str, p) -> str | None:
        """Sahip = giriş emri etiketi src:<SID>; yeniden başlatmada etiket kaybolur -> işlem defterimizdeki giriş kaydı."""
        o = self.cache.order(p.opening_order_id)
        owner = next((t[4:] for t in (o.tags or []) if t.startswith("src:")), None) if o is not None else None
        if owner is None and str(p.strategy_id) != "EXTERNAL":
            from nmemobot.execution.owned import owned_positions
            owner = (owned_positions(self.config.data_dir).get(sym) or {}).get("src")
        return owner

    def _pos_ctx(self, sym: str, sid: str) -> dict | None:
        """Eski suite agent.position(): strateji YALNIZ kendi açtığı pozisyonu görür (sahip = giriş emri etiketi
        src:<SID>); başka stratejinin / dış pozisyon None (o coinde yeni girişi Risk zaten reddeder)."""
        iid = InstrumentId.from_str(f"{sym}-PERP.BINANCE")
        pos = self.cache.positions_open(instrument_id=iid)
        if not pos:
            return None
        p = pos[0]
        owner = self._owner_of(sym, p)
        if owner != sid:
            return None
        long_ = p.side.name == "LONG"
        stops = [x for x in self.cache.orders_open(instrument_id=iid)
                 if x.is_reduce_only and x.order_type.name == "STOP_MARKET"]
        tps = [x for x in self.cache.orders_open(instrument_id=iid)
               if x.is_reduce_only and x.order_type.name == "MARKET_IF_TOUCHED"]
        stop = float(stops[0].trigger_price) if stops else (-1e18 if long_ else 1e18)   # stop yoksa her lehe öneri geçer
        return {"position_id": str(p.id), "strategy_id": owner, "direction": p.side.name,
                "avg_entry": float(p.avg_px_open), "stop": stop,
                "target": float(tps[0].trigger_price) if tps else None, "state": "OPEN",
                "opened_ms": p.ts_opened // 1_000_000}

    @staticmethod
    def _intent(sid: str, sym: str, plan: dict) -> dict:
        tp = plan.get("target_price")
        if tp is None and plan.get("target_r") is not None:            # R hedefi -> fiyat (giriş ± R x mesafe)
            e, st = float(plan["entry_ref"]), float(plan["stop"])
            tp = e + (e - st) * float(plan["target_r"])
        return {"symbol": sym, "side": plan["direction"], "ref_price": str(plan["entry_ref"]),
                "stop_price": str(plan["stop"]), "take_profit": None if tp is None else str(tp), "source": sid,
                "reason": f"{plan.get('stop_rule', '')} @ {plan.get('tf_bar_open_ms')}",
                "timeframe": plan.get("timeframe") or "15m"}

    def _publish(self, msg: dict, sid: str, sym: str, out, xb: XBar) -> None:
        self.log.info(f"[STRATEJİ] {sid} {sym}: {msg['kind']} ({out.result}, {out.reason_codes})")
        self.msgbus.publish(topic="nm.strategy", msg=msg)
        self._record(sid, sym, out, xb)

    def _act_batch(self, sym: str, batch: list) -> None:
        """Aynı sembolün aynı kapanışındaki çıktılar: sahibin çıkış / stop güncellemesi doğrudan; yeni giriş ve ters
        çevirme Koordinatör'den (eski decide_pure: puan sırası, karşıt sinyal, HOLD_EXISTING) geçer."""
        from nmemobot.coordinator.coordinator import UNRATED, decide_pure, load_policy
        iid = InstrumentId.from_str(f"{sym}-PERP.BINANCE")
        open_pos = self.cache.positions_open(instrument_id=iid)
        pos = None
        if open_pos:
            p = open_pos[0]
            owner = self._owner_of(sym, p)
            pos = {"strategy_id": owner, "direction": p.side.name, "state": "OPEN", "position_id": str(p.id),
                   "opened_ms": p.ts_opened // 1_000_000}
        sigs, plans = [], {}
        for sid, out, xb in batch:
            owner = pos is not None and pos["strategy_id"] == sid
            if owner and out.exit and not out.reverse:
                self._publish({"kind": "exit", "symbol": sym, "reason": out.exit.get("reason")}, sid, sym, out, xb)
                continue
            if owner and out.stop_update is not None:
                self._publish({"kind": "stop", "symbol": sym, "stop": out.stop_update, "src": sid}, sid, sym, out, xb)
            if out.result in ("LONG", "SHORT") and out.plan:
                from nmemobot.coordinator.scorebook import load, score_for
                book = load(Path(self.config.data_dir) / "strategy" / "scores.json")
                entry = (self.runners.get((sid, sym)).entry if self.runners.get((sid, sym)) else {})
                sigs.append({"strategy_id": sid, "direction": out.result, "reason_codes": [],
                             "score": score_for(book, sid, sym, entry) if book else dict(UNRATED),
                             "reverse": bool(out.reverse)})
                plans[sid] = (out, xb)
        if not sigs:
            return
        policy, probs = load_policy(Path(self.config.data_dir) / "settings" / "coordinator_policy.json")
        dec = decide_pure({"symbol": sym, "t": batch[0][2].close_ms, "position": pos, "signals": sigs,
                           "config_problems": probs, "pending": None, "replace_mode_allowed": False}, policy)
        self._record_coord(sym, dec)
        if dec["decision_status"] != "SELECTED":
            self.log.info(f"[KOORDİNATÖR] {sym}: {dec['decision_status']} {dec['reason_codes']}")
            return
        sid = dec["strategy_id"]
        out, xb = plans[sid]
        if dec["intent"] == "REVERSE":
            msg = {"kind": "reverse", "symbol": sym, "intent": self._intent(sid, sym, out.plan),
                   "reason": (out.exit or {}).get("reason")}
        elif dec["intent"] == "OPEN":
            msg = {"kind": "entry", "symbol": sym, "intent": self._intent(sid, sym, out.plan)}
        else:
            return
        if self.config.signal_delay_bars > 0:        # VAL-01 LATE: girişi geciktir (yalnız araştırma koşusu)
            self._gecikmeli[sym] = {"kalan": self.config.signal_delay_bars, "msg": msg, "sid": sid,
                                    "out": out, "xb": xb}
            return
        self._publish(msg, sid, sym, out, xb)

    def _gecikmeli_yayimla(self, sym: str, xb) -> None:
        """VAL-01 LATE: bekleyen girişi, gecikme dolduğunda GÜNCEL barla yayımlar.

        Plan (yön, stop, hedef) sinyal anındaki haliyle kalır; değişen yalnız emrin verildiği an — ölçmek
        istediğimiz tam olarak bu. Bekleyen sinyal, gecikme süresince yeni bir sinyal gelirse ÜZERİNE yazılır
        (en güncel niyet geçerlidir); bu da gerçek davranışa uyar.
        """
        g = self._gecikmeli.get(sym)
        if not g:
            return
        g["kalan"] -= 1
        if g["kalan"] > 0:
            return
        self._gecikmeli.pop(sym, None)
        self._publish(g["msg"], g["sid"], sym, g["out"], xb)

    def _record_coord(self, sym: str, dec: dict) -> None:
        d = Path(self.config.data_dir) / "strategy"
        try:
            d.mkdir(parents=True, exist_ok=True)
            with open(d / "coordinator.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"s": sym, **{k: dec.get(k) for k in ("decision_status", "intent", "strategy_id",
                                                                         "target_direction", "reason_codes",
                                                                         "rejected", "conflicting_strategy_ids")}},
                                    ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass

    # ---------------------------------------------------------------- huni sayacı (28.12.2026)
    # signals.jsonl yalnız SİNYAL ÜRETİLEN barları tutar (_record yalnız _publish içinde çağrılır). "Strateji neden
    # işlem açmadı" sorusu için her değerlendirme gerekir; her barı satır satır yazmak günde yüz binlerce satır eder,
    # bu yüzden bellekte sayaç tutulur ve periyodik olarak küçük bir özete yazılır.
    FUNNEL_YAZ_S = 60

    def _funnel_say(self, sid: str, out, live: bool) -> None:
        c = self._funnel.setdefault(sid, Counter())
        c["degerlendirme"] += 1
        if not live:
            c["isinma_beslemesi"] += 1                 # geçmiş mumlarla ısınma: karar üretmez
            return
        if out is None:
            c["cikti_yok"] += 1
            return
        st = getattr(out, "status", None) or "EVALUATED"
        if st != "EVALUATED":
            c[f"durum:{st}"] += 1
            return
        kodlar = [str(x) for x in (getattr(out, "reason_codes", None) or [])]
        if {"WARMUP", "HTF_WARMUP"} & set(kodlar):
            c["isinma"] += 1
            return
        if getattr(out, "result", None) in ("LONG", "SHORT"):
            c["sinyal"] += 1
            return
        if any(k.startswith("OPT_FILTER_BLOCKED") for k in kodlar):
            c["filtre_kesti"] += 1                     # ham sinyal vardı, isteğe bağlı filtre kesti (huni: ham sayılır)
            return
        c["sinyalsiz"] += 1
        for k in kodlar[:2] or ["SINYAL_YOK"]:         # en fazla iki gerekçe: sayaç şişmesin
            c[f"neden:{k}"] += 1

    def _funnel_yaz(self, t_ms: int, zorla: bool = False) -> None:
        # Eşik DUVAR SAATİNDE: backtest simüle zamanı hızla aktığı için bar saatine bakmak koşuyu yavaşlatırdı.
        if not self._funnel or (not zorla and time.monotonic() - self._funnel_ms < self.FUNNEL_YAZ_S):
            return
        d = Path(self.config.data_dir) / "strategy"
        try:
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / "funnel_counters.tmp"
            tmp.write_text(json.dumps({"_meta": {"since_ms": self._funnel_since, "updated_ms": t_ms,
                                                 "not": "her strateji DEĞERLENDİRMESİ sayılır; signals.jsonl yalnız "
                                                        "sinyal üretilen barları tutar"},
                                       **{sid: dict(c) for sid, c in self._funnel.items()}},
                                      ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, d / "funnel_counters.json")
            self._funnel_ms = time.monotonic()
        except OSError as e:
            self.log.error(f"[STRATEJİ] huni sayacı yazılamadı: {e}")

    def _record(self, sid: str, sym: str, out, xb: XBar) -> None:
        d = Path(self.config.data_dir) / "strategy"
        try:
            d.mkdir(parents=True, exist_ok=True)
            with open(d / "signals.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"sid": sid, "s": sym, "bar_open_ms": xb.open_ms, **out.to_dict()},
                                    ensure_ascii=False, default=str) + "\n")
        except OSError as e:
            self.log.error(f"[STRATEJİ] sinyal kaydı yazılamadı: {e}")

