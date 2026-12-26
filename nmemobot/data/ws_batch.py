"""Binance WebSocket toplu abonelik yaması (MQTP DATA-003 kuralının Nautilus'a uygulanması).

Sorun: nautilus_trader 1.231.0 BinanceWebSocketClient, bağlı bir istemciye eklenen HER akış için ayrı bir SUBSCRIBE
mesajı gönderir ve hız sınırı uygulamaz.  Binance bağlantı başına sn'de 10 gelen mesajı aşan bağlantıyı koparır.
100 coin x 7 akış = ~700 mesaj -> ya kopma ya da (bizim önceki çözümümüz) dakikalarca süren yavaş açılış.

Çözüm (eski botta DATA-003: mesaj başına <= 100 akış, sn'de <= 4 mesaj): `_subscribe` / `_unsubscribe` yerine
akışları istemci başına kısa bir pencerede (50 ms) toplayan ve tek mesajda en çok MAX_STREAMS_PER_MSG akışla gönderen,
mesajlar arasında en az MIN_MSG_INTERVAL_S bekleyen sürümler konur.  700 akış ~7 mesaj, ~2 sn.
Bağlantı kurma, yeniden bağlanma (Nautilus tüm akışları tek mesajla yeniden ister) ve istemci başına 200 akış
dağıtımı Nautilus'ta kalır; yalnız 'bağlı istemciye yeni akış ekle/çıkar' yolu değişir.

Güvenlik: yalnız sabitlenmiş sürümde (PATCHED_VERSION) ve beklenen iç alanlar varsa uygulanır; değilse uygulanmaz,
uyarı döner ve MarketData'nın yavaş tempo korumasına düşülür.
"""
from __future__ import annotations

import asyncio

PATCHED_VERSION = "1.231.0"
MAX_STREAMS_PER_MSG = 100
MIN_MSG_INTERVAL_S = 0.25          # bağlantı başına sn'de en çok 4 mesaj (Binance sınırı 10)
GATHER_WINDOW_S = 0.05
_REQUIRED = ("_streams", "_client_streams", "_clients", "_is_connecting", "_get_client_id_for_new_subscription",
             "_get_client_for_stream", "_connect_client", "_disconnect_client", "_send", "_create_subscribe_msg",
             "_create_unsubscribe_msg")
_STATE = {"applied": False, "reason": None}


def _pending(self) -> dict:
    st = self.__dict__.get("_nm_batch")
    if st is None:
        st = {"q": {}, "task": {}, "last": {}}
        self.__dict__["_nm_batch"] = st
    return st


async def _flush(self, client_id: int) -> None:
    st = _pending(self)
    await asyncio.sleep(GATHER_WINDOW_S)
    loop = asyncio.get_running_loop()
    try:
        while st["q"].get(client_id):
            q = st["q"][client_id]
            op = q[0][0]
            batch = []
            while q and q[0][0] == op and len(batch) < MAX_STREAMS_PER_MSG:      # sırayı koru: abone/çık karışmaz
                batch.append(q.pop(0)[1])
            wait = st["last"].get(client_id, 0.0) + MIN_MSG_INTERVAL_S - loop.time()
            if wait > 0:
                await asyncio.sleep(wait)
            if self._clients.get(client_id) is None:
                # istemci düştü: akışlar _streams/_client_streams'te kayıtlı; Nautilus yeniden bağlanınca hepsini ister
                continue
            msg = (self._create_subscribe_msg(streams=batch) if op == "sub"
                   else self._create_unsubscribe_msg(streams=batch))
            await self._send(client_id, msg)
            st["last"][client_id] = loop.time()
            if op == "unsub" and client_id in self._client_streams and not self._client_streams[client_id]:
                await self._disconnect_client(client_id)
    finally:
        st["task"].pop(client_id, None)


def _enqueue(self, client_id: int, op: str, stream: str) -> None:
    st = _pending(self)
    st["q"].setdefault(client_id, []).append((op, stream))
    t = st["task"].get(client_id)
    if t is None or t.done():
        st["task"][client_id] = asyncio.get_running_loop().create_task(_flush(self, client_id))


async def _subscribe_batched(self, stream: str) -> None:
    if stream in self._streams:
        return
    self._streams.append(stream)
    client_id = self._get_client_id_for_new_subscription()
    self._client_streams.setdefault(client_id, []).append(stream)
    while self._is_connecting.get(client_id):
        await asyncio.sleep(0.01)
    if client_id not in self._clients or self._clients[client_id] is None:
        await self._connect_client(client_id, list(self._client_streams[client_id]))   # ilk mesaj URL'de + toplu
        return
    _enqueue(self, client_id, "sub", stream)


async def _unsubscribe_batched(self, stream: str) -> None:
    if stream not in self._streams:
        return
    client_id = self._get_client_for_stream(stream)
    self._streams.remove(stream)
    if client_id == -1:
        return
    if stream in self._client_streams.get(client_id, []):
        self._client_streams[client_id].remove(stream)
    _enqueue(self, client_id, "unsub", stream)


def apply() -> dict:
    """Yamayı uygular (bir kez).  Döner: {'applied': bool, 'reason': str|None}."""
    if _STATE["applied"]:
        return dict(_STATE)
    import nautilus_trader
    from nautilus_trader.adapters.binance.websocket.client import BinanceWebSocketClient as C

    if nautilus_trader.__version__ != PATCHED_VERSION:
        _STATE.update(applied=False, reason=f"nautilus_trader {nautilus_trader.__version__} != {PATCHED_VERSION}")
        return dict(_STATE)
    missing = [a for a in _REQUIRED if not hasattr(C, a) and a not in ("_streams", "_client_streams", "_clients",
                                                                        "_is_connecting")]
    if missing:
        _STATE.update(applied=False, reason=f"beklenen iç yöntemler yok: {missing}")
        return dict(_STATE)
    C._nm_orig_subscribe, C._nm_orig_unsubscribe = C._subscribe, C._unsubscribe
    C._subscribe, C._unsubscribe = _subscribe_batched, _unsubscribe_batched
    _STATE.update(applied=True, reason=None)
    return dict(_STATE)


def is_applied() -> bool:
    return _STATE["applied"]
