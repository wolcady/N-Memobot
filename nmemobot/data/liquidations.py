"""DATA-010: Binance USD-M likidasyon akışı (!forceOrder@arr) -> data/market/liquidations_YYYYMMDD.jsonl (YENİ).

Nautilus 1.231 Python Binance adaptörü forceOrder akışını desteklemiyor; bu modül tek bir ayrı WebSocket bağlantısıyla
(tüm piyasa, tek akış, düşük hacim) kendi iş parçacığında çalışır.  Adres Nautilus'un kendi URL eşlemesinden alınır.
Binance sınırı: akış sembol başına 1000 ms içindeki SON likidasyonu yayınlar (anlık görüntü) -> toplam likidasyon
hacminin alt sınırıdır, tam liste değildir.  Bu, kayıtta 'snapshot_1s' olarak işaretlenir.
Kopmada üstel geri çekilme (1 sn -> 60 sn).  Mesaj ayrıştırılamazsa sayılır, uydurulmaz.
"""
from __future__ import annotations

import asyncio
import json
import threading
from datetime import datetime, timezone
from pathlib import Path


def ws_url(environment: str) -> str:
    from nautilus_trader.adapters.binance.common.enums import BinanceAccountType, BinanceEnvironment
    from nautilus_trader.adapters.binance.common.urls import get_ws_base_url

    env = {"MAINNET": BinanceEnvironment.LIVE, "DEMO": BinanceEnvironment.DEMO}[environment]
    return get_ws_base_url(BinanceAccountType.USDT_FUTURES, env, False) + "/stream?streams=!forceOrder@arr"


def parse_force_order(raw: str | bytes) -> dict | None:
    try:
        msg = json.loads(raw)
        o = (msg.get("data") or msg)["o"]
        qty = float(o["z"] or o["q"])
        px = float(o["ap"] or o["p"])
        return {"symbol": o["s"], "side": o["S"], "qty": o["z"] or o["q"], "avg_price": o["ap"] or o["p"],
                "notional_usdt": round(qty * px, 2), "status": o.get("X"), "trade_time_ms": int(o["T"]),
                "kind": "snapshot_1s"}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


class LiquidationFeed:
    def __init__(self, environment: str, out_dir: Path, report=None):
        self.url = ws_url(environment)
        self.out_dir = Path(out_dir)
        self.report = report or (lambda level, msg: None)
        self.stop_event = threading.Event()
        self.counts = {"events": 0, "bad": 0, "reconnects": 0, "notional_usdt": 0.0}
        self._th: threading.Thread | None = None

    def start(self) -> None:
        self._th = threading.Thread(target=lambda: asyncio.run(self._run()), name="nmemobot-liq", daemon=True)
        self._th.start()

    def stop(self) -> None:
        self.stop_event.set()

    def write(self, rec: dict) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        with open(self.out_dir / f"liquidations_{datetime.now(timezone.utc):%Y%m%d}.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def handle(self, raw) -> None:
        rec = parse_force_order(raw)
        if rec is None:
            self.counts["bad"] += 1
            return
        self.counts["events"] += 1
        self.counts["notional_usdt"] += rec["notional_usdt"]
        try:
            self.write(rec)
        except OSError as e:
            self.report("W", f"likidasyon kaydı yazılamadı: {e}")

    async def _run(self) -> None:
        import websockets

        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                async with websockets.connect(self.url, ping_interval=None, open_timeout=15, close_timeout=5) as ws:
                    self.report("I", "likidasyon akışı bağlandı (!forceOrder@arr)")
                    backoff = 1.0
                    while not self.stop_event.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        except asyncio.TimeoutError:
                            continue
                        self.handle(raw)
            except Exception as e:  # kopma / ağ hatası: geri çekilip yeniden bağlan
                if self.stop_event.is_set():
                    break
                self.counts["reconnects"] += 1
                self.report("W", f"likidasyon akışı koptu ({type(e).__name__}); {backoff:.0f} sn sonra yeniden")
                for _ in range(int(backoff * 10)):
                    if self.stop_event.is_set():
                        return
                    await asyncio.sleep(0.1)
                backoff = min(60.0, backoff * 2)
