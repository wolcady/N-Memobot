"""Windows standart hassasiyette Quantity üst sınırını aşan hacim: mum yazılmaz (kırpılmaz/uydurulmaz), sayılır."""
from decimal import Decimal

from nmemobot.data import catalog as C


def test_to_bars_skips_volume_above_quantity_max():
    ok = (0, 899_999, Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"), Decimal("10"), Decimal("10"), 1,
          Decimal("5"), Decimal("5"))
    big = (900_000, 1_799_999, Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1e40"), Decimal("1"), 1,
           Decimal("1"), Decimal("1"))
    skipped = []
    bars = C.to_bars([ok, big], "1000BONKUSDT", "15m", 6, 0, skipped)
    assert len(bars) == 1 and skipped == [900_000]
