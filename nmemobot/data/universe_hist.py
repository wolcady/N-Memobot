"""N5-06 Hayatta kalma yanlılığı: tarihsel evren üyeliği (YENİ + eski opt004/market TAŞI).

İki kaynak, aynı biçim ({"fetched_at_ms", "members", ...} JSONL satırları):
  1. Canlı arşiv  data/universe_archive/*.jsonl  (botun gerçek seçimi; N1, 24.12.2026'dan beri)
  2. Yeniden kurulan  <archive_dir>/universe_hist/*.jsonl  - Binance herkese açık arşivinden (data.binance.vision)
     LİSTEDEN ÇIKMIŞ coinler DAHİL tüm USD-M sözleşmelerinin günlük (1d) kline'ları: her UTC günü kapanışında o
     günün USDT hacmiyle sıralama + canlıyla aynı seçim kuralı (select_members: çekirdek + histerezis).
     Anlık görüntü zamanı = gün kapanışı (ertesi 00:00 UTC) -> o gün içinde geleceğe bakılmaz.  Canlıdan fark:
     canlı 24 saatlik kayan hacim + 5 dk tazeleme; burada takvim günü (raporda yazılı).
universe_on(t): t anında geçerli üyelik (t'den önceki son anlık görüntü; canlı arşiv varsa o önceliklidir).
Arşiv t'ye ulaşmıyorsa None: bugünkü liste ASLA yerine konmaz (çağıran reddeder ya da açıkça etiketler).
"""
from __future__ import annotations

import io
import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path

DAY = 86_400_000
LIVE_DIR = "universe_archive"
HIST_DIR = "universe_hist"
S3_LIST = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision?delimiter=/&prefix=data/futures/um/monthly/klines/"


# ------------------------------------------------------------------ okuma (eski memobot.market.universe_on + opt004)
def _snapshots(d: Path) -> list[dict]:
    out = []
    if not d.is_dir():
        return out
    for f in sorted(x for x in os.listdir(d) if x.endswith(".jsonl")):
        with open(d / f, encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("fetched_at_ms") and isinstance(r.get("members"), list):
                    out.append(r)
    return sorted(out, key=lambda r: r["fetched_at_ms"])


class Membership:
    """Kaynakları bir kez okur; t -> üyelik (canlı arşiv varsa ve t'yi kapsıyorsa önce o)."""

    def __init__(self, data_dir: str | None, archive_dir: str | None = None):
        self.live = _snapshots(Path(data_dir) / LIVE_DIR) if data_dir else []
        self.hist = _snapshots(Path(archive_dir) / HIST_DIR) if archive_dir else []

    @staticmethod
    def _at(snaps, t):
        best = None
        for r in snaps:
            if r["fetched_at_ms"] <= t:
                best = r
            else:
                break
        return best

    def on(self, t_ms: int) -> dict | None:
        r = self._at(self.live, t_ms)
        if r is not None:
            return {**r, "source": "LIVE_ARCHIVE"}
        r = self._at(self.hist, t_ms)
        if r is not None and t_ms - r["fetched_at_ms"] <= 3 * DAY:      # günlük kurulum: 3 günden eski boşluk = yok
            return {**r, "source": r.get("source") or "BINANCE_PUBLIC_1D"}
        return None

    def members_fn(self):
        cache = {}

        def fn(t):
            day = t - t % DAY
            if day not in cache:
                u = self.on(t)
                cache[day] = None if u is None else frozenset(u.get("members") or [])
            return cache[day]
        return fn

    def coverage(self, start_ms: int, end_ms: int, symbols) -> dict:
        syms = list(symbols or [])
        days = list(range(start_ms, max(end_ms, start_ms + 1), DAY))
        covered, missing, absent, src = 0, [], {}, {}
        for t in days:
            u = self.on(t)
            if u is None:
                missing.append(t)
                continue
            covered += 1
            src[u["source"]] = src.get(u["source"], 0) + 1
            mem = set(u.get("members") or [])
            for s in syms:
                if s not in mem:
                    absent[s] = absent.get(s, 0) + 1
        st, why = ("UNRATED", "UNIVERSE_ARCHIVE_DOES_NOT_REACH_PERIOD") if covered == 0 else \
            ("PARTIAL", "ARCHIVE_DOES_NOT_COVER_WHOLE_PERIOD") if missing else ("OK", None)
        return {"status": st, "reason": why, "days": len(days), "covered_days": covered, "missing_days": len(missing),
                "first_missing_ms": missing[0] if missing else None, "sources": src,
                "symbols_not_members_days": absent,
                "note": "bugünkü liste yerine o günün üyeliği; arşivin yetmediği günler UNRATED"}


# ------------------------------------------------------------------ yeniden kurma (YENİ)
def list_symbols(fetch, url: str = S3_LIST) -> list[str]:
    """data.binance.vision S3 listesi: monthly/klines altındaki TÜM semboller (listeden çıkmışlar dahil).
    Vadeli (BTCUSDT_240628) ve USDT dışı hariç."""
    out, marker = [], None
    for _ in range(50):
        u = url + (f"&marker={marker}" if marker else "")
        st, _h, body = fetch(u)
        if st != 200:
            raise RuntimeError(f"S3 listesi alınamadı (HTTP {st})")
        root = ET.fromstring(body)
        ns = {"s": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {}
        q = (lambda tag: root.findall(f"s:{tag}", ns)) if ns else (lambda tag: root.findall(tag))
        for cp in q("CommonPrefixes"):
            pfx = cp.find("s:Prefix", ns) if ns else cp.find("Prefix")
            sym = pfx.text.rstrip("/").split("/")[-1]
            if re.fullmatch(r"[A-Z0-9]+USDT", sym):
                out.append(sym)
        trunc = (root.find("s:IsTruncated", ns) if ns else root.find("IsTruncated"))
        nm = (root.find("s:NextMarker", ns) if ns else root.find("NextMarker"))
        if trunc is None or trunc.text != "true":
            break
        marker = nm.text if nm is not None else None
        if not marker:
            break
    return sorted(set(out))


def daily_volumes(dest: str, symbols) -> dict[int, dict[str, float]]:
    """İndirilmiş 1d kline zip'lerinden {gün_açılış_ms: {sembol: usdt_hacmi}}."""
    from nmemobot.data import catalog as C
    from nmemobot.data import history as H
    by: dict[int, dict[str, float]] = {}
    for s in symbols:
        zs = []
        for kind in ("monthly", "daily"):                 # geçmiş aylar aylık, içinde bulunulan ay günlük dosya
            d = Path(dest) / "data" / "futures" / "um" / kind / "klines" / s / "1d"
            zs += sorted(d.glob("*.zip")) if d.is_dir() else []
        for z in zs:
            try:
                rows = C.parse_kline_csv(C.read_zip(z), DAY)
            except H.ArchiveError:
                continue
            for r in rows:
                by.setdefault(r[0], {})[s] = float(r[7])
    return by


def rebuild(by_day: dict[int, dict[str, float]], core=("BTCUSDT", "ETHUSDT"), size: int = 100,
            hysteresis: int = 10, qty_ok=None) -> list[dict]:
    """Günlük anlık görüntüler (yalnız üyelik DEĞİŞTİĞİNDE yazılır, canlı arşivle aynı).  fetched_at = gün kapanışı."""
    from nmemobot.data.universe import select_members
    out, cur, prev = [], set(), None
    for day in sorted(by_day):
        vols = by_day[day]
        ranked = [{"symbol": s, "rank": i + 1, "quote_volume_24h_usdt": v}
                  for i, (s, v) in enumerate(sorted(((s, v) for s, v in vols.items() if v > 0 and (qty_ok is None or qty_ok(s))),
                                                    key=lambda x: -x[1]))]
        cur, _a, _r = select_members(ranked, cur, tuple(c for c in core if c in vols), size, hysteresis)
        ms = sorted(cur)
        if ms != prev:
            rank = {r["symbol"]: r for r in ranked}
            out.append({"fetched_at_ms": day + DAY, "members": ms, "source": "BINANCE_PUBLIC_1D",
                        "added": sorted(set(ms) - set(prev or [])), "removed": sorted(set(prev or []) - set(ms)),
                        "ranks": {s: rank[s]["rank"] for s in ms if s in rank}})
            prev = ms
    return out


def write_hist(archive_dir: str, snaps: list[dict]) -> int:
    d = Path(archive_dir) / HIST_DIR
    d.mkdir(parents=True, exist_ok=True)
    by_m = {}
    for r in snaps:
        m = datetime.fromtimestamp(r["fetched_at_ms"] / 1000, tz=timezone.utc).strftime("%Y-%m")
        by_m.setdefault(m, []).append(r)
    for m, rows in by_m.items():
        tmp = d / f"{m}.jsonl.tmp"
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        os.replace(tmp, d / f"{m}.jsonl")
    return len(snaps)


def build(archive_dir: str, start_ms: int, end_ms: int, *, fetch=None, size: int = 100, hysteresis: int = 10,
          log=print) -> dict:
    """Tam akış: sembol listesi -> 1d kline indir (history.run, sağlama toplamı doğrulanır) -> sıralama -> yaz."""
    from nmemobot.data import history as H
    fetch = fetch or H.http_fetch
    syms = list_symbols(fetch)
    log(f"{len(syms)} USD-M sembol (listeden çıkmışlar dahil); 1d kline indiriliyor...")
    dest = str(Path(archive_dir) / "binance_public")
    summ = H.run(dest, syms, ["klines:1d"], start_ms, end_ms, fetch=fetch, log=log)
    by = daily_volumes(dest, syms)
    by = {d: v for d, v in by.items() if start_ms <= d < end_ms}
    snaps = rebuild(by, size=size, hysteresis=hysteresis)
    n = write_hist(archive_dir, snaps)
    return {"symbols": len(syms), "days": len(by), "snapshots": n, "download": {k: summ.get(k) for k in ("jobs", "counts",
                                                                                                    "stopped")}}
