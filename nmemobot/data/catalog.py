"""N1-05: doğrulanmış Binance Public Data kline zip'leri -> Nautilus ParquetDataCatalog (YENİ).

Yalnız history.verify_local ile SHA-256'sı tutan dosyalar okunur.  Mum doğrulaması: 12 sütun, ms/µs zaman damgası,
UTC aralık hizası (close = open + aralık - 1), artan sıra, OHLC tutarlılığı, aynı mum için iki farklı satır yok.
Bozuk dosya kataloğa YAZILMAZ ve nedeniyle raporlanır.  Bar zaman damgası canlı Binance mumu ile aynı:
ts_event = kapanış zamanı (…:59.999).  BarType: <SYM>-PERP.BINANCE-<n>-<MINUTE|HOUR>-LAST-EXTERNAL.
Fiyat/miktar hassasiyeti exchangeInfo tickSize/stepSize'dan (kataloğa yazılan değer = Binance'in yazdığı değer).
Aynı dosya iki kez yazılmaz: <katalog>/_imported.jsonl (sha256 ile).
Instrument tanımları kataloğa N5'te (BacktestNode) yazılır.
"""
from __future__ import annotations

import csv
import io
import json
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

from nmemobot.data import history as H

HEADER = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume",
          "count", "taker_buy_volume", "taker_buy_quote_volume", "ignore"]
INTERVAL_MS = {"1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000, "1h": 3_600_000,
               "2h": 7_200_000, "4h": 14_400_000}


def decimals(step: str) -> int:
    d = Decimal(step).normalize()
    return max(0, -d.as_tuple().exponent)


def precisions(exchange_info: dict) -> dict[str, tuple[int, int]]:
    out = {}
    for s in (exchange_info or {}).get("symbols", []):
        f = {x.get("filterType"): x for x in s.get("filters", []) if isinstance(x, dict)}
        try:
            out[s["symbol"]] = (decimals(f["PRICE_FILTER"]["tickSize"]), decimals(f["LOT_SIZE"]["stepSize"]))
        except (KeyError, InvalidOperation, TypeError):
            continue
    return out


def bar_type_str(symbol: str, interval: str) -> str:
    n, unit = int(interval[:-1]), interval[-1]
    return f"{symbol}-PERP.BINANCE-{n}-{'HOUR' if unit == 'h' else 'MINUTE'}-LAST-EXTERNAL"


def parse_kline_csv(raw: bytes, interval_ms: int) -> list[tuple]:
    """[(open_ms, close_ms, o, h, l, c, v, quote_v, count, taker_buy_base, taker_buy_quote)] (Decimal/int).
    Hata: history.ArchiveError(BAD_CSV)."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise H.ArchiveError(H.BAD_CSV, "UTF-8 değil") from e
    rows = [r for r in csv.reader(io.StringIO(text)) if r]
    if not rows:
        raise H.ArchiveError(H.BAD_CSV, "boş CSV")
    if not rows[0][0].strip().lstrip("-").isdigit():
        if [h.strip().lower() for h in rows[0]] != HEADER:
            raise H.ArchiveError(H.BAD_CSV, f"beklenmeyen başlık {rows[0][:6]}")
        rows = rows[1:]
    out, seen, prev, div = [], {}, None, None
    for i, r in enumerate(rows):
        if len(r) != 12:
            raise H.ArchiveError(H.BAD_CSV, f"satır {i}: {len(r)} sütun (12 olmalı)")
        try:
            ot, ct = int(r[0]), int(r[6])
            _u, d = H._ts_unit(ot)
            div = div or d
            if d != div:
                raise H.ArchiveError(H.BAD_CSV, f"satır {i}: karışık zaman birimi")
            ot, ct = ot // div, ct // div
            o, h, low, c, v = (Decimal(r[k]) for k in (1, 2, 3, 4, 5))
            qv, tbb, tbq = Decimal(r[7]), Decimal(r[9]), Decimal(r[10])
            cnt = int(r[8])
        except H.ArchiveError:
            raise
        except (ValueError, InvalidOperation) as e:
            raise H.ArchiveError(H.BAD_CSV, f"satır {i}: {e}") from e
        if ot % interval_ms or ct != ot + interval_ms - 1:
            raise H.ArchiveError(H.BAD_CSV, f"satır {i}: UTC {interval_ms // 60000}m mum hizasında değil ({ot}, {ct})")
        if prev is not None and ot < prev:
            raise H.ArchiveError(H.BAD_CSV, f"satır {i}: artan sırada değil")
        if not (low <= min(o, c) <= max(o, c) <= h) or low <= 0 or v < 0:
            raise H.ArchiveError(H.BAD_CSV, f"satır {i}: OHLC/hacim tutarsız")
        prev = ot
        key = (o, h, low, c, v)
        if ot in seen:
            if seen[ot] != key:
                raise H.ArchiveError(H.BAD_CSV, f"satır {i}: aynı mum için iki farklı satır")
            continue
        seen[ot] = key
        out.append((ot, ct, o, h, low, c, v, qv, cnt, tbb, tbq))
    return out


def read_zip(path: Path) -> bytes:
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.endswith(".csv")]
            if len(names) != 1:
                raise H.ArchiveError(H.BAD_ZIP, f"zip içinde {len(names)} csv")
            return z.read(names[0])
    except zipfile.BadZipFile as e:
        raise H.ArchiveError(H.BAD_ZIP, "bozuk zip") from e


def to_bars(rows: list[tuple], symbol: str, interval: str, price_prec: int, size_prec: int,
            out_skipped: list | None = None) -> list:
    """BinanceBar (canlı Binance kline'ı ile aynı tür): USDT hacmi ve taker alış hacmi dahil (S06 VWAP, S10 CVD)."""
    from nautilus_trader.adapters.binance.common.types import BinanceBar
    from nautilus_trader.model.data import BarType
    from nautilus_trader.model.objects import Price, Quantity

    bt = BarType.from_str(bar_type_str(symbol, interval))
    bars = []
    too_big = []
    for ot, ct, o, h, low, c, v, qv, cnt, tbb, tbq in rows:
        ts = ct * 1_000_000
        try:
            q = Quantity(v, size_prec)
        except ValueError:
            # Nautilus standart hassasiyet (Windows) Quantity üst sınırı ~1,84e10: memecoin 1h/4h hacmi aşabilir.
            # Değer kırpılmaz/uydurulmaz: mum YAZILMAZ (eksik kalır, özette sayılır; strateji o mumu eksik görür).
            too_big.append(ot)
            continue
        bars.append(BinanceBar(bt, Price(o, price_prec), Price(h, price_prec), Price(low, price_prec),
                               Price(c, price_prec), q, qv, cnt, tbb, tbq, ts, ts))
    if out_skipped is not None:
        out_skipped.extend(too_big)
    return bars


def import_klines(dest: Path, catalog_dir: Path, symbols, intervals, precision: dict[str, tuple[int, int]],
                  log=print) -> dict:
    """dest'teki doğrulanmış kline zip'lerini kataloğa yazar.  Döner: özet (yazılan, atlanan, hatalar)."""
    from nautilus_trader.persistence.catalog import ParquetDataCatalog

    catalog_dir.mkdir(parents=True, exist_ok=True)
    cat = ParquetDataCatalog(str(catalog_dir))
    done_path = catalog_dir / "_imported.jsonl"
    done = set()
    if done_path.exists():
        for line in done_path.read_text(encoding="utf-8").splitlines():
            try:
                done.add(json.loads(line)["sha256"])
            except (ValueError, KeyError):
                pass
    summary = {"files": 0, "bars": 0, "skipped": 0, "unverified": 0, "errors": [], "no_precision": [],
               "qty_max_skipped": {}}
    for sym in symbols:
        if sym not in precision:
            summary["no_precision"].append(sym)
            continue
        pp, sp = precision[sym]
        for iv in intervals:
            if iv not in INTERVAL_MS:
                summary["errors"].append({"symbol": sym, "interval": iv, "error": "desteklenmeyen aralık"})
                continue
            files = []
            for kind in ("monthly", "daily"):
                d = dest / "data" / "futures" / "um" / kind / "klines" / sym / iv
                files += sorted(d.glob("*.zip")) if d.is_dir() else []
            rows_all: dict[int, tuple] = {}
            new_shas = []
            for z in files:
                rel = z.relative_to(dest).as_posix()
                ok, sha = H.verify_local(str(dest), rel)
                if not ok:
                    summary["unverified"] += 1
                    continue
                if sha in done:
                    summary["skipped"] += 1
                    continue
                try:
                    for row in parse_kline_csv(read_zip(z), INTERVAL_MS[iv]):
                        rows_all.setdefault(row[0], row)      # aylık + günlük çakışırsa ilk (aynı veri)
                except H.ArchiveError as e:
                    summary["errors"].append({"file": rel, "code": e.code, "detail": e.detail})
                    continue
                new_shas.append((rel, sha))
            if not rows_all:
                continue
            big: list = []
            try:
                bars = to_bars([rows_all[k] for k in sorted(rows_all)], sym, iv, pp, sp, big)
                cat.write_data(bars, skip_disjoint_check=True)
            except Exception as e:  # noqa: BLE001 - tek sembol hatası diğerlerini durdurmaz; dosyalar işlenmiş sayılmaz
                summary["errors"].append({"symbol": sym, "interval": iv, "error": f"{type(e).__name__}: {e}"})
                log(f"{sym} {iv}: YAZILAMADI ({type(e).__name__}: {e})")
                continue
            if big:
                summary["qty_max_skipped"][f"{sym} {iv}"] = len(big)
                log(f"{sym} {iv}: {len(big)} mum hacmi Nautilus üst sınırını aştı -> yazılmadı (eksik; uydurma yok)")
            with open(done_path, "a", encoding="utf-8") as fh:
                for rel, sha in new_shas:
                    fh.write(json.dumps({"file": rel, "sha256": sha, "bars_in_batch": len(bars)}) + "\n")
            summary["files"] += len(new_shas)
            summary["bars"] += len(bars)
            log(f"{sym} {iv}: {len(bars)} mum kataloğa yazıldı ({len(new_shas)} dosya)")
    summary["errors"] = summary["errors"][:50]
    return summary
