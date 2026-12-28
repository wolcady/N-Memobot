"""S08 için piyasa bağlamı: funding geçmişi + 15m open interest (eski botun backtest/canlı 'market' sözlüğü).

  {"funding": {fundingTime_ms: {"rate": float, "recv_ms": int}}, "oi": {ts_ms: {"sum_oi": float, "recv_ms": int}}}
Kaynak: mainnet herkese açık REST (/fapi/v1/fundingRate, /futures/data/openInterestHist, 15m).  Geçmiş kayıtların
recv_ms'i kendi zaman damgasıdır (o anda biliniyordu); canlı çekilenlerde çekim anı.  Arka plan iş parçacığı:
olay döngüsü beklemez; hata -> bağlam eksik kalır (S08 FUNDING/OI eksik kodlarıyla işlem açmaz, sıfır sayılmaz).
"""
from __future__ import annotations

import threading
import time

OI_DAYS = 9                 # S08 oi_min_days (7) + değişim penceresi payı


class MarketContext:
    def __init__(self, rest=None, clock=time.time, refresh_s: int = 900, data_dir=None):
        self.rest, self.clock, self.refresh_s = rest, clock, refresh_s
        self.data_dir = data_dir                  # 418/429 yasağını parçalarla paylaşmak için (bkz. BinanceRest)
        self.data: dict[str, dict] = {}
        self.symbols: set[str] = set()
        self.errors: dict[str, str] = {}
        self._stop = threading.Event()
        self._th = None

    def get(self, sym: str):
        return self.data.get(sym)

    def start(self, symbols) -> None:
        self.symbols = set(symbols)
        if self._th is None and self.symbols:
            self._th = threading.Thread(target=self._run, daemon=True, name="nm-market-ctx")
            self._th.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        if self.rest is None:
            from nmemobot.data.binance_rest import BinanceRest
            self.rest = BinanceRest("MAINNET", data_dir=self.data_dir)
        while not self._stop.is_set():
            for s in sorted(self.symbols):
                if self._stop.is_set():
                    return
                try:
                    self.refresh(s)
                    self.errors.pop(s, None)
                except Exception as e:  # noqa: BLE001
                    self.errors[s] = f"{type(e).__name__}: {str(e)[:120]}"
                self._stop.wait(0.5)
            self._stop.wait(self.refresh_s)

    def refresh(self, s: str) -> None:
        now = int(self.clock() * 1000)
        d = self.data.get(s) or {"funding": {}, "oi": {}}
        fund = {}
        # ARTIMLI: elimizde kayıt varsa yalnız sonrasını iste. Eskiden her yenilemede limit=1000 ile tüm geçmiş
        # baştan çekiliyordu; 15 dakikada bir, her sembol için. 28.12.2026'da hedef ~150 sembole çıkınca bu yük
        # botu asılma noktasına getirdi.
        son = max(d["funding"]) if d["funding"] else None
        for r in self.rest.funding_history(s, limit=1000, start_ms=(son + 1) if son else None) or []:
            ft = int(r["fundingTime"])
            fund[ft] = {"rate": float(r["fundingRate"]), "recv_ms": ft if ft < now - 60_000 else now}
        oi, end = dict(d["oi"]), None
        need_from = now - OI_DAYS * 86_400_000
        for _ in range(4):                                  # 500 x 15m = 5,2 gün; en çok 4 sayfa
            rows = self.rest.open_interest_hist(s, "15m", 500, end) or []
            if not rows:
                break
            for r in rows:
                ts = int(r["timestamp"])
                oi[ts] = {"sum_oi": float(r["sumOpenInterest"]), "recv_ms": ts if ts < now - 60_000 else now}
            first = min(int(r["timestamp"]) for r in rows)
            if first <= need_from or (d["oi"] and first <= max(d["oi"])):
                break
            end = first - 1
        self.data[s] = {"funding": {**d["funding"], **fund}, "oi": oi}
