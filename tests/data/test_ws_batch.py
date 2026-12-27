"""Toplu abonelik yaması: sahte istemciyle (ağ yok)."""
import asyncio
import threading

from nmemobot.data import ws_batch as W


def run(coro):
    """Eş yordamı kendi iş parçacığında kendi döngüsüyle koştur: aynı süreçte
    başka bir döngü açıksa (ör. Playwright e2e testleri) asyncio.run patlıyordu."""
    box = {}
    def go():
        try:
            box["v"] = asyncio.run(coro)
        except BaseException as e:            # noqa: BLE001 — hatayı ana iş parçacığına taşı
            box["e"] = e
    t = threading.Thread(target=go)
    t.start()
    t.join()
    if "e" in box:
        raise box["e"]
    return box["v"]


class FakeWS:
    """BinanceWebSocketClient'ın yamanın kullandığı iç alanları."""
    MAX = 200

    def __init__(self):
        self._streams, self._client_streams, self._clients, self._is_connecting = [], {}, {}, {}
        self.sent, self.connected, self._msg_id = [], [], 0

    def _get_client_id_for_new_subscription(self):
        for cid, st in self._client_streams.items():
            if len(st) < self.MAX:
                return cid
        return len(self._client_streams)

    def _get_client_for_stream(self, stream):
        for cid, st in self._client_streams.items():
            if stream in st:
                return cid
        return -1

    async def _connect_client(self, cid, streams):
        self._is_connecting[cid] = True
        self._client_streams[cid] = list(streams)
        await asyncio.sleep(0)
        self._clients[cid] = object()
        self._is_connecting[cid] = False
        self.connected.append((cid, list(streams)))

    async def _disconnect_client(self, cid):
        self._clients[cid] = None

    async def _send(self, cid, msg):
        self.sent.append((cid, msg["method"], list(msg["params"]), asyncio.get_running_loop().time()))

    def _create_subscribe_msg(self, streams):
        return {"method": "SUBSCRIBE", "params": streams}

    def _create_unsubscribe_msg(self, streams):
        return {"method": "UNSUBSCRIBE", "params": streams}


async def _run_subscribe(n):
    ws = FakeWS()
    await asyncio.gather(*(W._subscribe_batched(ws, f"s{i}@kline_15m") for i in range(n)))
    await asyncio.sleep(3)
    return ws


def test_batches_and_rate():
    ws = run(_run_subscribe(700))
    subs = [m for m in ws.sent if m[1] == "SUBSCRIBE"]
    total = sum(len(m[2]) for m in subs) + sum(len(c[1]) for c in ws.connected)
    assert total == 700 and len(set(ws._streams)) == 700
    assert all(len(m[2]) <= W.MAX_STREAMS_PER_MSG for m in subs)
    assert len(subs) <= 12                                        # 700 tek tek mesaj yerine ~8-10 mesaj
    for cid in {m[0] for m in subs}:                              # bağlantı başına sn'de <= 4 mesaj
        ts = [m[3] for m in subs if m[0] == cid]
        assert all(b - a >= W.MIN_MSG_INTERVAL_S - 0.01 for a, b in zip(ts, ts[1:]))
    assert all(len(st) <= FakeWS.MAX for st in ws._client_streams.values())


def test_unsubscribe_batched_and_dedupe():
    async def go():
        ws = FakeWS()
        await W._subscribe_batched(ws, "a@x")
        await W._subscribe_batched(ws, "a@x")                    # tekrar: yok sayılır
        await asyncio.gather(W._subscribe_batched(ws, "b@x"), W._subscribe_batched(ws, "c@x"))
        await asyncio.sleep(0.5)
        await asyncio.gather(W._unsubscribe_batched(ws, "b@x"), W._unsubscribe_batched(ws, "c@x"))
        await asyncio.sleep(0.5)
        return ws
    ws = run(go())
    assert ws._streams == ["a@x"]
    unsub = [m for m in ws.sent if m[1] == "UNSUBSCRIBE"]
    assert len(unsub) == 1 and sorted(unsub[0][2]) == ["b@x", "c@x"]


def test_apply_is_version_guarded():
    r = W.apply()
    import nautilus_trader
    assert r["applied"] == (nautilus_trader.__version__ == W.PATCHED_VERSION)
    from nautilus_trader.adapters.binance.websocket.client import BinanceWebSocketClient as C
    if r["applied"]:
        assert C._subscribe is W._subscribe_batched and W.apply()["applied"]   # ikinci çağrı güvenli
