"""RES (UI-13): istatistik modellerinin GERÇEK piyasa verisinde gözlem koşusu (OBSERVE / SHADOW; karara etkisi YOK).

Girdi: BTCUSDT + ETHUSDT 15m kapanmış mumları (Binance USD-M mainnet, herkese açık; UI sürecinin mum kaynağı).
Her 15m kapanışından sonra (+ elle "şimdi hesapla") yalnız AÇIK modeller (global + model açık, mod OBSERVE/SHADOW)
koşar; çıktı data/statlib/observe_latest.json + observe_YYYYMM.jsonl.  Emir/strateji/risk yolu bu çıktıyı OKUMAZ
(engine.WIRED_DECISION_MODES boş).  İşlem/backtest sonucuna uygulanan modeller (SM20-23, SM31, SM32, SM35) fiyat
serisinde koşturulmaz: uydurma girdi yok -> 'GİRDİ: işlem/backtest' olarak raporlanır (SM31/SM32 değerleri
Otomatik Backtest koşularında DSR / PBO olarak zaten hesaplanır).
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from nmemobot.research.statlib.engine import _jsonable

BAR_MS = 900_000
N_BARS = 1000
NOT_ON_PRICES = {"SM20": "işlem sayıları (başarı/deneme)", "SM21": "işlem sayıları", "SM22": "puan ↔ sonuç çiftleri",
                 "SM23": "puan ↔ sonuç çiftleri", "SM24": "evren kesiti (çoklu coin)", "SM31": "backtest denemeleri (DSR)",
                 "SM32": "backtest denemeleri (PBO)", "SM35": "portföy ağırlıkları"}


def live_inputs(btc: np.ndarray, eth: np.ndarray) -> dict:
    """Model -> (girdi, açıklama).  Yalnız gerçek seriden türeyen girdiler."""
    n = min(len(btc), len(eth))
    btc, eth = btc[-n:], eth[-n:]
    rb, re = np.diff(np.log(btc)), np.diff(np.log(eth))
    lb, le = np.log(btc), np.log(eth)
    both = np.column_stack([rb, re])
    one = {"SM01": "BTC kapanış", "SM02": "BTC kapanış", "SM03": "BTC kapanış", "SM04": "BTC kapanış", "SM06": "BTC kapanış",
           "SM13": "BTC kapanış", "SM18": "BTC kapanış"}
    out = {k: ((btc,), v) for k, v in one.items()}
    out.update({
        "SM05": ((le, lb), "log ETH ~ log BTC"), "SM07": ((re, rb), "ETH/BTC getirileri"), "SM08": ((eth, btc), "ETH/BTC fiyat"),
        "SM09": ((rb, re), "BTC→ETH öncü-gecikme"), "SM10": ((le, lb), "log ETH / log BTC"), "SM11": ((lb,), "log BTC"),
        "SM12": ((le - lb,), "log(ETH/BTC) yayılımı"), "SM14": ((rb,), "BTC getirileri"), "SM15": ((both,), "BTC+ETH getirileri"),
        "SM16": ((both,), "BTC+ETH getirileri"), "SM17": ((re, rb), "ETH'nin BTC betası"), "SM19": ((rb[1:] > 0, rb[:-1] > 0), "BTC yükseliş | önceki yükseliş"),
        "SM25": ((rb[-500:] * 100,), "BTC getirileri (%)"), "SM26": ((rb[-200:],), "BTC getirileri"), "SM27": ((rb,), "BTC getirileri"),
        "SM28": ((np.abs(rb),), "|BTC getirisi|"), "SM29": ((both,), "BTC+ETH getirileri"), "SM30": ((re, rb), "BTC → ETH Granger"),
        "SM33": ((rb,), "BTC getirileri"), "SM34": ((both[-1], both[-201:-1]), "son getiri vektörü ↔ önceki 200 bar")})
    return out


def summarize(res: dict) -> dict:
    """Büyük dizileri kırp: skaler alanlar + dizilerin son değeri ve uzunluğu."""
    out = {}
    for k, v in _jsonable(res).items():
        if isinstance(v, list):
            flat = v
            while flat and isinstance(flat[-1], list):
                flat = flat[-1]
            out[k] = {"son": flat[-1] if flat else None, "n": len(v)} if len(v) > 6 else v
        else:
            out[k] = v
    return out


class StatObserver:
    def __init__(self, data_dir, engine, candles_fn, clock=lambda: int(time.time() * 1000)):
        self.d = Path(data_dir) / "statlib"
        self.engine, self.candles_fn, self.clock = engine, candles_fn, clock
        self.last_bar = None
        self.last_error = None

    def latest(self) -> dict:
        try:
            return json.loads((self.d / "observe_latest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _closes(self, sym, t) -> tuple[np.ndarray | None, str | None]:
        r = self.candles_fn({"symbol": sym, "interval": "15m", "from_ms": str(t - N_BARS * BAR_MS), "to_ms": str(t)})
        cs = [c for c in (r.get("candles") or []) if c["t"] + BAR_MS <= t]          # yalnız kapanmış mumlar
        if len(cs) < 100:
            return None, r.get("error") or f"{sym}: yeterli kapanmış mum yok ({len(cs)})"
        return np.array([c["c"] for c in cs], float), None

    def run_once(self, force=False) -> dict:
        t = self.clock()
        running = [m["model_id"] for m in self.engine.view()["models"] if self.engine.is_running(m["model_id"])]
        if not running and not force:
            return {"ran": 0, "note": "açık model yok (global anahtar + model OBSERVE/SHADOW)"}
        btc, e1 = self._closes("BTCUSDT", t)
        eth, e2 = self._closes("ETHUSDT", t)
        if btc is None or eth is None:
            self.last_error = e1 or e2
            return {"ran": 0, "error": self.last_error}
        inp = live_inputs(btc, eth)
        bar_close = (t // BAR_MS) * BAR_MS
        res = {}
        for mid in running:
            if mid in NOT_ON_PRICES:
                res[mid] = {"status": "INPUT_NOT_PRICE", "input": NOT_ON_PRICES[mid]}
                continue
            args, label = inp.get(mid, (None, None))
            if args is None:
                res[mid] = {"status": "NO_LIVE_INPUT"}
                continue
            r = self.engine.run(mid, *args, cache_key=("BTC/ETH", "15m", bar_close))
            res[mid] = {"input": label, "n": int(len(btc)), "result": summarize(r)}
        doc = {"at_ms": t, "bar_close_ms": bar_close, "source": "Binance USD-M mainnet 15m (herkese açık)", "models": res,
               "note": "OBSERVE/SHADOW: karar yolu bu çıktıyı okumaz"}
        self.d.mkdir(parents=True, exist_ok=True)
        tmp = self.d / "observe_latest.tmp"
        tmp.write_text(json.dumps(doc, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp, self.d / "observe_latest.json")
        with open(self.d / f"observe_{datetime.now(timezone.utc):%Y%m}.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(doc, ensure_ascii=False, default=str) + "\n")
        self.last_bar, self.last_error = bar_close, None
        return {"ran": len(res), "at_ms": t}

    def due(self) -> bool:
        t = self.clock()
        bar = (t // BAR_MS) * BAR_MS
        return bar != self.last_bar and t - bar >= 30_000             # kapanıştan 30 sn sonra (mum REST'te kesinleşsin)
