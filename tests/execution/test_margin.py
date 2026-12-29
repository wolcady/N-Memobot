"""26.12: eski bot auto_align — girişten önce marjin türü + kaldıraç hizalama (yalnız DEMO)."""
from nmemobot.data.binance_rest import RestError
from nmemobot.execution.margin import align_symbol


class FakeRest:
    def __init__(self, mt="CROSSED", lev=20, fail=None):
        self.mt, self.lev, self.fail, self.calls = mt, lev, fail or {}, []

    def get_signed(self, path, key, sec, params=None, method="GET", **kw):
        self.calls.append((method, path, dict(params or {})))
        if path in self.fail:
            e = RestError(path)
            e.code = self.fail[path]
            raise e
        if path == "/fapi/v1/symbolConfig":
            return [{"symbol": params["symbol"], "marginType": self.mt, "leverage": self.lev}]
        return {}


def test_align_sets_isolated_and_leverage():
    r = FakeRest()
    ok, notes = align_symbol(r, "k", "s", "XRPUSDT", "ISOLATED", 3)
    assert ok and [c[1] for c in r.calls if c[0] == "POST"] == ["/fapi/v1/marginType", "/fapi/v1/leverage"]
    assert r.calls[1][2] == {"symbol": "XRPUSDT", "marginType": "ISOLATED"} and r.calls[2][2]["leverage"] == 3


def test_align_noop_when_already_set():
    r = FakeRest(mt="ISOLATED", lev=3)
    ok, notes = align_symbol(r, "k", "s", "BTCUSDT", "ISOLATED", 3)
    assert ok and not [c for c in r.calls if c[0] == "POST"] and notes == ["zaten ISOLATED 3x"]


def test_align_4046_is_ok_other_errors_block():
    ok, _ = align_symbol(FakeRest(fail={"/fapi/v1/marginType": -4046}), "k", "s", "X", "ISOLATED", 3)
    assert ok
    ok, notes = align_symbol(FakeRest(fail={"/fapi/v1/marginType": -4048}), "k", "s", "X", "ISOLATED", 3)
    assert not ok and "değiştirilemedi" in notes[0]
