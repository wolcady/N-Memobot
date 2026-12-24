"""İlk 100 USD-M perpetual evreni (N1-03).

Kaynak: wolcady/Memobot memobot/market.py @ 4513deb (build_universe + archive_universe, TAŞI).
N-Memobot uyarlaması: abonelik yönetimi Nautilus'ta; burada yalnız seçim (saf fonksiyon), histerezis ve arşiv.
  exchangeInfo: contractType == PERPETUAL, status == TRADING, quoteAsset == USDT
  ticker/24hr : quoteVolume (24 saat, USDT) azalan, ilk N.  Ayrıştırılamayan hacim sıfır sayılmaz, dışarıda kalır.
Çekirdek semboller (BTCUSDT/ETHUSDT) her zaman evrendedir.
Miktar sınırı (25.12.2026, hedef PC): Nautilus'un Windows sürümü standart hassasiyette (Quantity en çok ~18,4 milyar adet).
  24 saatlik adet hacmi bu sınırın yarısını aşan coinin 1s/4s mumu temsil edilemez (ZILUSDT: 1s hacim 23,5 milyar) ->
  coin gerekçesiyle dışarıda kalır (QTY_LIMIT), yerine sıradaki girer; veri sessizce atlanmaz. Hacmi ayrıştırılamayan
  coin sınır uygulanırken doğrulanamaz -> dışarıda (QTY_UNVERIFIED).
Histerezis: evrendeki bir coin, sırası N + hysteresis'ten kötüleşmedikçe çıkarılmaz (sürekli abone ol/çık olmasın).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

ARCHIVE_DIR = "universe_archive"


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


QTY_SAFETY = 0.5     # 24 saatlik adet hacmi sınırın yarısını aşarsa tek bir 4s mum da aşabilir


def quantity_max() -> float | None:
    """Kurulu Nautilus'un Quantity üst sınırı (Windows standart hassasiyet ~1,8e10; Linux yüksek ~3,4e13)."""
    try:
        from nautilus_trader.model.objects import QUANTITY_MAX
        return float(QUANTITY_MAX)
    except Exception:   # noqa: BLE001
        return None


def build_universe(exchange_info: dict, tickers: list, size: int = 100, qty_max: float | None = None):
    """Saf fonksiyon. Döner: (satırlar, sorunlar). Satır: symbol, rank, quote_volume_24h_usdt, last_price.
    qty_max verilirse 24 saatlik adet hacmi qty_max*QTY_SAFETY'yi aşan coin dışarıda kalır (sorunlarda listelenir)."""
    problems = []
    if not isinstance(exchange_info, dict) or not isinstance(exchange_info.get("symbols"), list):
        return [], ["EXCHANGE_INFO_SCHEMA"]
    if not isinstance(tickers, list):
        return [], ["TICKER_24HR_SCHEMA"]
    eligible = {}
    for s in exchange_info["symbols"]:
        if isinstance(s, dict) and s.get("contractType") == "PERPETUAL" and s.get("status") == "TRADING" \
                and s.get("quoteAsset") == "USDT":
            eligible[s.get("symbol")] = s
    rows, bad, over, unverified = [], 0, [], []
    for t in tickers:
        if not isinstance(t, dict) or t.get("symbol") not in eligible:
            continue
        qv = _f(t.get("quoteVolume"))
        if qv is None:
            bad += 1
            continue
        if qty_max:
            bv = _f(t.get("volume"))
            if bv is None:
                unverified.append(t["symbol"])
                continue
            if bv >= qty_max * QTY_SAFETY:
                over.append(t["symbol"])
                continue
        rows.append({"symbol": t["symbol"], "quote_volume_24h_usdt": qv, "last_price": _f(t.get("lastPrice"))})
    if bad:
        problems.append(f"QUOTE_VOLUME_UNPARSEABLE:{bad}")
    if over:
        problems.append("QTY_LIMIT:" + ",".join(sorted(over)))
    if unverified:
        problems.append("QTY_UNVERIFIED:" + ",".join(sorted(unverified)))
    if not eligible:
        problems.append("NO_ELIGIBLE_SYMBOLS")
    rows.sort(key=lambda r: (-r["quote_volume_24h_usdt"], r["symbol"]))
    for i, r in enumerate(rows):
        r["rank"] = i + 1
    return rows, problems   # TÜM uygun semboller sıralı (histerezis için); seçim select_members'ta


def select_members(ranked_rows: list, current: set[str], core: tuple[str, ...], size: int = 100,
                   hysteresis: int = 10) -> tuple[set[str], set[str], set[str]]:
    """Döner: (yeni_üyeler, eklenen, çıkarılan).  Çekirdek her zaman içeride.  Mevcut üye, sırası
    size + hysteresis içinde kaldıkça tutulur; boş yer ilk sıralardan doldurulur; toplam en çok size."""
    rank = {r["symbol"]: r["rank"] for r in ranked_rows}
    members = set(core)
    keep = sorted((s for s in current if s not in members and rank.get(s, 10**9) <= size + hysteresis),
                  key=lambda s: rank[s])
    for s in keep:
        if len(members) >= size:
            break
        members.add(s)
    for r in ranked_rows:
        if len(members) >= size:
            break
        members.add(r["symbol"])
    return members, members - current, current - members


def archive_universe(data_dir: str, fetched_ms: int, members: set[str], ranked_rows: list) -> str | None:
    """Üyelik DEĞİŞTİĞİNDE data/universe_archive/YYYY-MM-DD.jsonl'e ekler (backtest'te hayatta kalma yanlılığı için)."""
    if not data_dir or not members or not fetched_ms:
        return None
    d = os.path.join(data_dir, ARCHIVE_DIR)
    os.makedirs(d, exist_ok=True)
    ms = sorted(members)
    last = os.path.join(d, "last_members.json")
    prev = None
    if os.path.exists(last):
        try:
            with open(last, encoding="utf-8") as fh:
                prev = json.load(fh).get("members")
        except (OSError, ValueError):
            prev = None
    if prev == ms:
        return None
    rank = {r["symbol"]: r for r in ranked_rows}
    day = datetime.fromtimestamp(fetched_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    path = os.path.join(d, f"{day}.jsonl")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "fetched_at_ms": fetched_ms, "members": ms,
            "added": sorted(set(ms) - set(prev or [])), "removed": sorted(set(prev or []) - set(ms)),
            "ranks": {s: rank[s]["rank"] for s in ms if s in rank},
            "quote_volume_24h_usdt": {s: rank[s]["quote_volume_24h_usdt"] for s in ms if s in rank},
        }) + "\n")
    tmp = last + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"fetched_at_ms": fetched_ms, "members": ms}, fh)
    os.replace(tmp, last)
    return path
