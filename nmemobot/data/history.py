"""N1-05: Binance Public Data (data.binance.vision) toplu geçmiş veri indirme + SHA-256 doğrulama.

Kaynak: wolcady/Memobot data_agent/bulk.py + data_agent/archive.py (planlama, checksum, http) @ 4513deb (TAŞI).
N-Memobot uyarlaması: tek modül, eski data_agent bağımlılıkları (common, features, netdiag) çıkarıldı; ağ hatası
aşaması basit sınıflandırma (_net_stage).  Katalog çevirisi nmemobot/catalog.py'de.

Yalnız Binance'in yayımladığı, .CHECKSUM ile doğrulanan dosyalar diske yazılır; doğrulanamayan dosya YAZILMAZ ve
kayda (manifest) nedeniyle geçer.  Hiçbir şey sentezlenmez.  Ağ: yalnız GET, anahtar yok, emir yok.
Yerel yerleşim URL ile aynıdır:  <dest>/data/futures/um/{monthly|daily}/<tür>/<SYM>/[<aralık>/]<dosya>.zip
(+ .CHECKSUM) ve kayıt satırı <dest>/_manifest/bulk.jsonl.  Hedef PC'de <dest> = G:\\BotArchive\\N-Memobot\\binance_public.
Yayın: günlük dosya ertesi gün, aylık dosya sonraki ayın ilk pazartesisi.
"""
from __future__ import annotations

import calendar
import hashlib
import json
import os
import re
import shutil
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone

DAY_MS = 86_400_000

# issue codes (recorded in the manifest, never silently dropped)
MISSING = "ARCHIVE_MISSING"                 # 404 / file not published
CHECKSUM_MISSING = "ARCHIVE_CHECKSUM_MISSING"
CHECKSUM_MISMATCH = "ARCHIVE_CHECKSUM_MISMATCH"
CHECKSUM_FORMAT = "ARCHIVE_CHECKSUM_FORMAT"
HTML_PAGE = "ARCHIVE_HTML_ERROR_PAGE"
BAD_ZIP = "ARCHIVE_CORRUPT_ZIP"
BAD_CSV = "ARCHIVE_CSV_INVALID"
FETCH_FAILED = "ARCHIVE_FETCH_FAILED"
NETWORK_STAGES = {"proxy_connect", "dns", "tcp_connect", "tls", "timeout"}


class ArchiveError(Exception):
    def __init__(self, code: str, detail: str, **info):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.info = code, detail, info




def _net_stage(e: Exception) -> str:
    r = getattr(e, "reason", e)
    if isinstance(r, socket.gaierror):
        return "dns"
    if isinstance(r, (socket.timeout, TimeoutError)):
        return "timeout"
    if isinstance(r, ssl.SSLError):
        return "tls"
    if isinstance(r, (ConnectionRefusedError, ConnectionResetError, OSError)):
        return "tcp_connect"
    return "other"


# ---------------------------------------------------------------- transport / plan
def http_fetch(url: str, timeout: float = 30.0):
    """(status, headers, body bytes).  Network failures raise ArchiveError with a stage."""
    req = urllib.request.Request(url, headers={"User-Agent": "N-Memobot/0 (+public data)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        body = e.read() if hasattr(e, "read") else b""
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, body
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        raise ArchiveError(FETCH_FAILED, f"{type(e).__name__}: {e}", stage=_net_stage(e)) from e


# ---------------------------------------------------------------- planning
def _first_monday(y: int, m: int) -> date:
    d = date(y, m, 1)
    return d + timedelta(days=(7 - d.weekday()) % 7)


def plan(start_ms: int, end_ms: int, now_ms: int):
    """Split [start_ms, end_ms) into archive periods.

    Returns (periods, rest_ranges): periods = [(kind, 'YYYY-MM' | 'YYYY-MM-DD', lo_ms, hi_ms)];
    rest_ranges = [(lo_ms, hi_ms)] not expected in the archive yet (REST fills them).
    A month is requested monthly only when the whole month lies inside the range and its
    file is expected (the first Monday of the following month has passed); otherwise days.
    A day is requested only if it has fully ended and the next UTC day has begun.
    """
    today = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).date()
    periods, rest = [], []
    d = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc).date()
    end_day = datetime.fromtimestamp((end_ms - 1) / 1000, tz=timezone.utc).date()

    def ms(day: date) -> int:
        return calendar.timegm(day.timetuple()) * 1000

    while d <= end_day:
        last_of_month = date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])
        nm = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
        whole = d.day == 1 and ms(d) >= start_ms and ms(last_of_month) + DAY_MS <= end_ms
        if whole and today >= _first_monday(nm.year, nm.month):
            periods.append(("monthly", f"{d.year:04d}-{d.month:02d}", ms(d), ms(nm)))
            d = nm
            continue
        if d < today:                                  # finished day, next day has begun
            periods.append(("daily", d.isoformat(), max(ms(d), start_ms), min(ms(d) + DAY_MS, end_ms)))
        else:
            rest.append((max(ms(d), start_ms), min(ms(d) + DAY_MS, end_ms)))
        d += timedelta(days=1)
    return periods, _merge(rest)


def _merge(ranges):
    out = []
    for lo, hi in sorted(ranges):
        if out and lo <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


# ---------------------------------------------------------------- parsing
_SHA_LINE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(\S+)\s*$")


def looks_like_html(b: bytes) -> bool:
    head = b[:512].lstrip().lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html") or b"<html" in head or \
        head.startswith(b"<?xml") and b"<error>" in b[:2048].lower()


def parse_checksum(text: bytes, expected_name: str) -> str:
    if looks_like_html(text):
        raise ArchiveError(HTML_PAGE, "checksum URL returned an HTML/XML page")
    try:
        line = text.decode("ascii").strip().splitlines()[0]
    except (UnicodeDecodeError, IndexError) as e:
        raise ArchiveError(CHECKSUM_FORMAT, "unreadable checksum file") from e
    m = _SHA_LINE.match(line)
    if not m:
        raise ArchiveError(CHECKSUM_FORMAT, f"unexpected checksum line: {line[:120]!r}")
    if m.group(2) != expected_name:
        raise ArchiveError(CHECKSUM_FORMAT, f"checksum is for {m.group(2)}, expected {expected_name}")
    return m.group(1).lower()


def _ts_unit(v: int) -> tuple[str, int]:
    """Detect ms vs µs by magnitude (ms ~ 1e12, µs ~ 1e15 for 2001..2286)."""
    if 10 ** 11 <= v < 10 ** 13:
        return "ms", 1
    if 10 ** 14 <= v < 10 ** 16:
        return "us", 1000
    raise ArchiveError(BAD_CSV, f"timestamp {v} is neither milliseconds nor microseconds")



INTERVAL_TYPES = ("klines", "markPriceKlines", "indexPriceKlines", "premiumIndexKlines")
PLAIN_TYPES = ("aggTrades", "trades", "bookTicker", "fundingRate", "metrics", "bookDepth")
MONTHLY_ONLY = {"fundingRate"}
DAILY_ONLY = {"metrics", "bookDepth"}
INTERVALS = ("1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w", "1mo")

OK, SKIPPED, MISSING = "OK", "ALREADY_VERIFIED", "NOT_PUBLISHED"     # durumlar (+ archive.* hata kodları)


def parse_type(spec: str) -> tuple[str, str | None]:
    """'klines:1m' -> ('klines', '1m');  'aggTrades' -> ('aggTrades', None).  Bilinmeyen tür / aralık: ValueError."""
    t, _, iv = spec.partition(":")
    if t in INTERVAL_TYPES:
        if iv not in INTERVALS:
            raise ValueError(f"{t} için aralık gerekli/geçersiz: {spec!r} (ör. {t}:1m)")
        return t, iv
    if t in PLAIN_TYPES:
        if iv:
            raise ValueError(f"{t} aralık almaz: {spec!r}")
        return t, None
    raise ValueError(f"bilinmeyen tür: {spec!r}")


def rel_path(kind: str, dtype: str, interval: str | None, symbol: str, period: str) -> str:
    if interval:
        return f"data/futures/um/{kind}/{dtype}/{symbol}/{interval}/{symbol}-{interval}-{period}.zip"
    return f"data/futures/um/{kind}/{dtype}/{symbol}/{symbol}-{dtype}-{period}.zip"


def _ms(d: date) -> int:
    return calendar.timegm(d.timetuple()) * 1000


def periods_for(dtype: str, start_ms: int, end_ms: int, now_ms: int) -> list[tuple[str, str]]:
    """[(kind, period)] for one data type.  Aylık + günlük türler archive.plan kuralını kullanır; yalnız-günlük türler
    biten her gün; yalnız-aylık türler yayımlanmış her ay (aralıkla kesişen)."""
    if dtype in DAILY_ONLY:
        today = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).date()
        d = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc).date()
        end = datetime.fromtimestamp((end_ms - 1) / 1000, tz=timezone.utc).date()
        out = []
        while d <= end and d < today:
            out.append(("daily", d.isoformat()))
            d += timedelta(days=1)
        return out
    if dtype in MONTHLY_ONLY:
        today = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).date()
        d = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc).date().replace(day=1)
        out = []
        while _ms(d) < end_ms:
            nm = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
            if today >= _first_monday(nm.year, nm.month):
                out.append(("monthly", f"{d.year:04d}-{d.month:02d}"))
            d = nm
        return out
    periods, _rest = plan(start_ms, end_ms, now_ms)
    return [(k, p) for k, p, _lo, _hi in periods]


# ----------------------------------------------------------------------------------------------- local store
def local_paths(dest: str, rel: str) -> tuple[str, str]:
    p = os.path.join(dest, *rel.split("/"))
    return p, p + ".CHECKSUM"


def verify_local(dest: str, rel: str) -> tuple[bool, str | None]:
    """(doğrulandı mı, sha256).  Dosya + Binance CHECKSUM satırı yerelde ve özet tutuyorsa True."""
    z, c = local_paths(dest, rel)
    if not (os.path.isfile(z) and os.path.isfile(c)):
        return False, None
    try:
        want = parse_checksum(open(c, "rb").read(), rel.rsplit("/", 1)[1])
    except ArchiveError:
        return False, None
    h = hashlib.sha256()
    with open(z, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    got = h.hexdigest()
    return got == want, got


def _atomic_write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.part{os.getpid()}.{threading.get_ident()}"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)                       # Windows'ta da atomik değiştirme


def download_one(base_url: str, dest: str, rel: str, fetch=None, retries: int = 1) -> dict:
    """Tek dosya: yerelde doğrulanmışsa atla; yoksa indir, .CHECKSUM ile doğrula, ancak o zaman yaz."""
    fetch = fetch or http_fetch
    ok, sha = verify_local(dest, rel)
    if ok:
        return {"rel": rel, "status": SKIPPED, "sha256": sha}
    url = base_url.rstrip("/") + "/" + rel
    name = rel.rsplit("/", 1)[1]
    last = None
    for attempt in range(retries + 1):
        try:
            st, _h, body = fetch(url)
            if st == 404:
                return {"rel": rel, "status": MISSING, "detail": "HTTP 404 (yayımlanmamış: sembol o tarihte yok olabilir)"}
            if st != 200:
                raise ArchiveError(FETCH_FAILED, f"HTTP {st}", http_status=st, stage="source_http")
            if looks_like_html(body):
                raise ArchiveError(HTML_PAGE, "zip yerine HTML/XML sayfa döndü")
            cst, _h2, cbody = fetch(url + ".CHECKSUM")
            if cst != 200:
                raise ArchiveError(CHECKSUM_MISSING if cst == 404 else FETCH_FAILED, f"CHECKSUM HTTP {cst}",
                                     http_status=cst)
            want = parse_checksum(cbody, name)
            got = hashlib.sha256(body).hexdigest()
            if got != want:
                raise ArchiveError(CHECKSUM_MISMATCH, f"sha256 {got} != {want}")
            z, c = local_paths(dest, rel)
            _atomic_write(z, body)
            _atomic_write(c, cbody)
            return {"rel": rel, "status": OK, "sha256": got, "bytes": len(body)}
        except ArchiveError as e:
            last = {"rel": rel, "status": e.code, "detail": e.detail, "stage": e.info.get("stage")}
            if e.info.get("stage") in NETWORK_STAGES or e.code == CHECKSUM_FORMAT:
                break                           # ağ yok / biçim bozuk: tekrar denemek boşuna
    return last


def cached_fetch(dest: str, inner=None):
    """archive.load_file için: doğrulanmış yerel kopya varsa onu döndürür (ağ yok), yoksa ağa gider.  Yerel dosyalar
    yalnız download_one tarafından ve yalnız doğrulamadan sonra yazıldığı için burada yeniden yazma yok."""
    inner = inner or http_fetch

    def fetch(url: str):
        i = url.find("/data/futures/")
        if i >= 0:
            rel = url[i + 1:]
            is_sum = rel.endswith(".CHECKSUM")
            z, c = local_paths(dest, rel[:-len(".CHECKSUM")] if is_sum else rel)
            if os.path.isfile(z) and os.path.isfile(c):          # ikisi birlikte = doğrulanıp yazılmış
                with open(c if is_sum else z, "rb") as f:
                    return 200, {"x-local": "1"}, f.read()
        return inner(url)
    return fetch


# ----------------------------------------------------------------------------------------------- run
def build_jobs(symbols, types, start_ms, end_ms, now_ms) -> list[str]:
    jobs = []
    for sym in symbols:
        for spec in types:
            t, iv = parse_type(spec)
            for kind, period in periods_for(t, start_ms, end_ms, now_ms):
                if kind == "monthly" and t in DAILY_ONLY or kind == "daily" and t in MONTHLY_ONLY:
                    continue
                jobs.append(rel_path(kind, t, iv, sym, period))
    return jobs


def run(dest: str, symbols, types, start_ms: int, end_ms: int, *, base_url="https://data.binance.vision",
        workers: int = 3, now_ms: int | None = None, fetch=None, min_free_gb: float = 20.0,
        dry_run=False, verify_only=False, log=print) -> dict:
    fetch = fetch or http_fetch
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    jobs = build_jobs(symbols, types, start_ms, end_ms, now_ms)
    summary = {"dest": dest, "jobs": len(jobs), "counts": {}, "bytes": 0, "errors": [], "stopped": None}
    if dry_run:
        summary["plan"] = jobs[:50]
        return summary
    os.makedirs(os.path.join(dest, "_manifest"), exist_ok=True)
    man = open(os.path.join(dest, "_manifest", "bulk.jsonl"), "a", encoding="utf-8")
    lock = threading.Lock()
    stop = threading.Event()

    def one(rel):
        if stop.is_set():
            return None
        if verify_only:
            ok, sha = verify_local(dest, rel)
            return {"rel": rel, "status": "VERIFIED" if ok else ("LOCAL_MISSING" if sha is None else
                                                              CHECKSUM_MISMATCH), "sha256": sha}
        if shutil.disk_usage(dest).free < min_free_gb * 1024 ** 3:
            stop.set()
            summary["stopped"] = f"diskte {min_free_gb} GB'tan az boş yer: durduruldu"
            return None
        r = download_one(base_url, dest, rel, fetch)
        if r and r.get("stage") in NETWORK_STAGES:
            stop.set()                          # kaynak erişilemiyor: sunucuyu boşuna yorma (işçide, hemen)
            summary["stopped"] = f"kaynağa erişilemiyor ({r.get('stage')})"
        return r

    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as ex:
        futs = [ex.submit(one, rel) for rel in jobs]
        for i, f in enumerate(as_completed(futs), 1):
            r = f.result()
            if r is None:
                continue
            with lock:
                summary["counts"][r["status"]] = summary["counts"].get(r["status"], 0) + 1
                summary["bytes"] += r.get("bytes", 0)
                man.write(json.dumps({"at_ms": int(time.time() * 1000), **r}, ensure_ascii=False) + "\n")
                if r["status"] not in (OK, SKIPPED, MISSING, "VERIFIED"):
                    summary["errors"].append(r)
            if i % 200 == 0:
                log(f"{i}/{len(jobs)} {summary['counts']}")
    man.close()
    summary["errors"] = summary["errors"][:50]
    return summary


def day_ms(s: str) -> int:
    return _ms(date.fromisoformat(s))
