"""S11Host bar süzgeci: `aggregation` ham int gelse de çökmez.

30.12.2026 — ÖLÇÜLEN ÇÖKME. 29/30 Aralık'ta bot 18 kez düştü, hepsi bekçide "parça 0/4 kapandı (kod 1)"
diye görünüyordu ve sebebi bir kez bile okunamadı. Asıl satır parça 0'ın kendi günlüğündeydi::

    [ERROR] NMEMOBOT-001.S11Host: Error on handling BinanceBar(bar_type=MAGMAUSDT-PERP...)
    AttributeError('int' object has no attribute 'name')

`on_bar` içinde `bar.bar_type.spec.aggregation.name == "MINUTE"` yazıyordu. `BinanceBar` Binance
uyarlayıcısının veri yolundan geliyor ve orada `aggregation` enum olarak sarılmayıp **ham int** kalabiliyor;
Nautilus'un kendi emir/olay nesnelerinde bu olmadığı için aynı desen `execution/core.py`'de yıllardır
sorunsuz çalışıyor. `BarAggregation` bir `IntEnum`, dolayısıyla doğrudan karşılaştırma iki durumu da kapsar.
"""

from __future__ import annotations

from nautilus_trader.model.enums import BarAggregation

from nmemobot.strategies.s11_host import S11Host


class _Spec:
    def __init__(self, step, aggregation):
        self.step, self.aggregation = step, aggregation


class _Sym:
    value = "MAGMAUSDT-PERP"


class _Iid:
    symbol = _Sym()


class _BarType:
    def __init__(self, spec):
        self.spec, self.instrument_id = spec, _Iid()


class _Bar:
    """BinanceBar taklidi: `aggregation` ham int ya da enum olabilir."""
    def __init__(self, step, aggregation):
        self.bar_type = _BarType(_Spec(step, aggregation))
        self.close, self.volume, self.quote_volume = 4.46, 452232, 2014977.4
        self.ts_event = 1798615979999000064


class _Store:
    def __init__(self):
        self.eklenen = []

    def add(self, sym, ms, close, vol):
        self.eklenen.append((sym, close))


def _host(store):
    h = S11Host.__new__(S11Host)                 # Actor.__init__ nautilus çekirdeği ister
    h.store = store
    return h


def test_ham_int_aggregation_cokmez():
    """ÇÖKEN VAKA: enum yerine ham int. Eskiden burada AttributeError ile parça 0 düşüyordu."""
    store = _Store()
    _host(store).on_bar(_Bar(1, int(BarAggregation.MINUTE)))
    assert store.eklenen == [("MAGMAUSDT", 4.46)]


def test_enum_aggregation_calisir():
    store = _Store()
    _host(store).on_bar(_Bar(1, BarAggregation.MINUTE))
    assert store.eklenen == [("MAGMAUSDT", 4.46)]


def test_dakika_disi_bar_alinmaz():
    """Süzgecin işini yapmaya devam ettiği: yalnız 1 dakikalık barlar depoya girer."""
    for agg in (BarAggregation.HOUR, int(BarAggregation.HOUR), BarAggregation.DAY):
        store = _Store()
        _host(store).on_bar(_Bar(1, agg))
        assert store.eklenen == [], f"{agg} alınmamalıydı"


def test_adim_1_disi_bar_alinmaz():
    for agg in (BarAggregation.MINUTE, int(BarAggregation.MINUTE)):
        store = _Store()
        _host(store).on_bar(_Bar(5, agg))
        assert store.eklenen == [], "5 dakikalık bar alınmamalıydı"


def test_store_yokken_cokmez():
    _host(None).on_bar(_Bar(1, int(BarAggregation.MINUTE)))     # S11 kapalıyken


def test_baragregation_intenum_varsayimi():
    """Düzeltme `BarAggregation`ın IntEnum olmasına dayanıyor; nautilus sürümü değişirse burada görülür."""
    assert issubclass(BarAggregation, int)
    assert BarAggregation.MINUTE == int(BarAggregation.MINUTE)
    assert BarAggregation.MINUTE != int(BarAggregation.HOUR)
