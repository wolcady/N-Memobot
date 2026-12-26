"""N1-05: indirme + SHA-256 doğrulama + katalog (ağsız; sahte fetch)."""
import hashlib
import io
import zipfile

import pytest

from nmemobot.data import catalog as C
from nmemobot.data import history as H

T0 = 1_735_689_600_000          # 2025-01-01 00:00 UTC
STEP = 900_000                  # 15m


def kline_csv(n=4, header=True, start=T0, broken=False):
    lines = [",".join(C.HEADER)] if header else []
    for i in range(n):
        ot = start + i * STEP
        hi = "101.5" if not broken else "99"
        lines.append(f"{ot},100.0,{hi},99.5,101.0,12.345,{ot + STEP - 1},1234,10,6,600,0")
    return ("\n".join(lines) + "\n").encode()


def mkzip(name, data):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(name.replace(".zip", ".csv"), data)
    return b.getvalue()


def fake_server(files: dict):
    def fetch(url):
        rel = url.split("data.binance.vision/")[1]
        if rel.endswith(".CHECKSUM"):
            z = files.get(rel[:-9])
            if z is None:
                return 404, {}, b""
            return 200, {}, f"{hashlib.sha256(z).hexdigest()}  {rel[:-9].rsplit('/', 1)[1]}\n".encode()
        z = files.get(rel)
        return (200, {}, z) if z is not None else (404, {}, b"<html>")
    return fetch


def test_parse_checksum_and_plan():
    with pytest.raises(H.ArchiveError):
        H.parse_checksum(b"<html>nope</html>", "x.zip")
    assert H.parse_checksum(b"a" * 64 + b"  x.zip\n", "x.zip") == "a" * 64
    jobs = H.build_jobs(["BTCUSDT"], ["klines:15m"], H.day_ms("2025-01-01"), H.day_ms("2025-02-01"),
                        H.day_ms("2025-03-15"))
    assert jobs == ["data/futures/um/monthly/klines/BTCUSDT/15m/BTCUSDT-15m-2025-01.zip"]


def test_download_verify_and_mismatch(tmp_path):
    rel = "data/futures/um/monthly/klines/BTCUSDT/15m/BTCUSDT-15m-2025-01.zip"
    z = mkzip(rel.rsplit("/", 1)[1], kline_csv())
    r = H.download_one("https://data.binance.vision", str(tmp_path), rel, fetch=fake_server({rel: z}))
    assert r["status"] == H.OK and H.verify_local(str(tmp_path), rel)[0]
    assert H.download_one("https://data.binance.vision", str(tmp_path), rel, fetch=fake_server({}))["status"] == H.SKIPPED
    rel2 = rel.replace("2025-01", "2025-02")

    def bad(url):
        st, h, b = fake_server({rel2: z})(url)
        return (st, h, b"0" * 64 + b"  " + rel2.rsplit("/", 1)[1].encode()) if url.endswith(".CHECKSUM") else (st, h, b)
    r2 = H.download_one("https://data.binance.vision", str(tmp_path), rel2, fetch=bad)
    assert r2["status"] == H.CHECKSUM_MISMATCH and not (tmp_path / rel2).exists()      # doğrulanmayan YAZILMAZ
    r3 = H.download_one("https://data.binance.vision", str(tmp_path), rel.replace("BTCUSDT", "NEWUSDT"),
                        fetch=fake_server({}))
    assert r3["status"] == H.MISSING


def test_parse_kline_csv_rules():
    rows = C.parse_kline_csv(kline_csv(header=False), STEP)
    assert len(rows) == 4 and rows[0][1] == T0 + STEP - 1
    with pytest.raises(H.ArchiveError):
        C.parse_kline_csv(kline_csv(broken=True), STEP)                 # high < close
    with pytest.raises(H.ArchiveError):
        C.parse_kline_csv(kline_csv(start=T0 + 1), STEP)                # hizasız
    us = kline_csv().replace(str(T0).encode(), str(T0 * 1000).encode(), 1)
    with pytest.raises(H.ArchiveError):
        C.parse_kline_csv(us, STEP)                                     # karışık birim


def test_import_to_catalog_and_idempotent(tmp_path):
    from nautilus_trader.persistence.catalog import ParquetDataCatalog

    dest, cat = tmp_path / "pub", tmp_path / "cat"
    rel = "data/futures/um/monthly/klines/BTCUSDT/15m/BTCUSDT-15m-2025-01.zip"
    H.download_one("https://data.binance.vision", str(dest), rel,
                   fetch=fake_server({rel: mkzip(rel.rsplit("/", 1)[1], kline_csv())}))
    prec = {"BTCUSDT": (1, 3)}
    r = C.import_klines(dest, cat, ["BTCUSDT", "ETHUSDT"], ["15m"], prec, log=lambda m: None)
    assert r["bars"] == 4 and r["files"] == 1 and r["no_precision"] == ["ETHUSDT"]
    from nautilus_trader.adapters.binance.common.types import BinanceBar
    bars = ParquetDataCatalog(str(cat)).query(BinanceBar, identifiers=[C.bar_type_str("BTCUSDT", "15m")])
    assert len(bars) == 4 and str(bars[0].close) == "101.0" and bars[0].ts_event == (T0 + STEP - 1) * 1_000_000
    r2 = C.import_klines(dest, cat, ["BTCUSDT"], ["15m"], prec, log=lambda m: None)
    assert r2["bars"] == 0 and r2["skipped"] == 1                       # aynı dosya iki kez yazılmaz


def test_precisions_and_bar_type():
    info = {"symbols": [{"symbol": "BTCUSDT", "filters": [{"filterType": "PRICE_FILTER", "tickSize": "0.10"},
                                                          {"filterType": "LOT_SIZE", "stepSize": "0.001"}]}]}
    assert C.precisions(info) == {"BTCUSDT": (1, 3)}
    assert C.bar_type_str("ETHUSDT", "4h") == "ETHUSDT-PERP.BINANCE-4-HOUR-LAST-EXTERNAL"
