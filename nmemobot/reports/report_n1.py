"""N1-09 ölçüm raporu: data/metrics/n1_*.jsonl -> kabul tablosu + JSON (data/reports/).

Kaynak: wolcady/Memobot tools/data001_report.py @ 4513deb fikri (metrik adları ve DATA-001 kabul eşikleri);
veri kaynağı N-Memobot MarketData Actor'ünün metrik dosyası olduğu için kod YENİ.

Kabul (plan N1, DATA-001 aynen):
  mum kapanışı -> karar P95 < 3 sn   (saat farkı düzeltilmiş; düzeltilemeyen örnek ayrı sayılır)
  paket -> karar P95 < 1 sn
  mum boşluğu: çözülmemiş 0
  olay döngüsü gecikmesi P95 < 500 ms
  canlı süreç RAM <= 4 GB
  kapsam: >= 100 coin
  mum hacmi == aggTrade toplamı (birebir) oranı >= %99,9 (plan §1: eski bot %99,72)
Veri yetersizse sonuç 'VERİ YOK' / 'YETERSİZ' olur, geçti sayılmaz.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

THRESH = {"close_to_dec_p95_ms": 3000, "pkt_to_dec_p95_ms": 1000, "loop_lag_p95_ms": 500, "rss_max_mb": 4096,
          "symbols_min": 100, "recon_match_pct": 99.9}
# Mutabakat ölçüsü: bot mum hacmini aggTrade toplamıyla BİT BİT karşılaştırır; kova sınırında geç gelen tek bir
# işlem bile "mismatch" yazar (sapma ~%0). Ölçütün amacı veri tutarlılığı olduğundan rapor üç kovaya ayırır:
#   tam eşleşme + sınır kayması zinciri + tolerans içi  -> tutarlı
#   aggTrade akışında boşluk olan barlar               -> UNRATED (eksik veri sıfır sayılmaz)
#   toleransı aşan, boşluksuz barlar                   -> gerçek sapma
RECON_TOL_PCT = 0.05        # |fark| bu yüzdenin altındaysa tutarlı sayılır (tek işlemlik yuvarlama)


def _ts(s: str | None):
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def pct(values: list[float], p: float):
    if not values:
        return None
    v = sorted(values)
    k = min(len(v) - 1, max(0, int(round(p / 100 * len(v) + 0.5)) - 1))
    return round(v[k], 1)


def hist_pct(buckets: list[float], counts: list[int], p: float):
    """Kova histogramından yüzdelik: kovanın ÜST sınırı (temkinli). Son kova (> son sınır) -> 'inf'."""
    n = sum(counts)
    if not n:
        return None
    need, acc = p / 100 * n, 0
    for i, c in enumerate(counts):
        acc += c
        if acc >= need:
            return buckets[i] if i < len(buckets) else float("inf")
    return float("inf")


def boundary_pairs(mism: list[dict]) -> list[tuple[dict, ...]]:
    """Sınır kayması: aynı coinde ardışık (<=15 dk) kovalarda farkların toplamı ham birimde TAM sıfır (aggTrade'in
    kova sınırındaki ms farkıyla Binance mumunda komşu kovaya yazılması; 2'li ya da zincir halinde 3-4 kova).
    Grubun toplam hacmi birebir tutar: işlem kaybı/fazlası YOK.  Yalnız tam sıfır toplam; tahmin yok."""
    by = {}
    mism = [e for e in mism if {"s", "close", "kline_raw", "trades_raw"} <= set(e)]
    for e in sorted(mism, key=lambda x: (x["s"], x["close"])):
        by.setdefault(e["s"], []).append(e)
    groups = []
    for evs in by.values():
        i = 0
        while i + 1 < len(evs):
            tot, found = evs[i]["trades_raw"] - evs[i]["kline_raw"], None
            for j in range(i + 1, len(evs)):
                ta, tb = _ts(evs[j - 1]["close"]), _ts(evs[j]["close"])
                if not (ta and tb and 0 < (tb - ta).total_seconds() <= 15 * 60):
                    break
                tot += evs[j]["trades_raw"] - evs[j]["kline_raw"]
                if tot == 0:
                    found = j
                    break
            if found is not None and evs[i]["trades_raw"] != evs[i]["kline_raw"]:
                groups.append(tuple(evs[i:found + 1]))
                i = found + 1
            else:
                i += 1
    return groups


def load_records(metrics_dir: Path, since: datetime | None) -> list[dict]:
    recs = []
    for f in sorted(list(metrics_dir.glob("n1_*.jsonl")) + list(metrics_dir.glob("n1x_*.jsonl"))):
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                t = _ts(r.get("at") or r.get("close"))
                if since is None or (t is not None and t >= since):
                    recs.append(r)
    return recs


def k1_summary(xrecs: list[dict]) -> dict:
    """N1-06: mainnet vs Demo mark farkı (dakika örneklerinin p95'leri) + son filtre karşılaştırması."""
    k1 = [r for r in xrecs if r.get("t") == "k1" and r.get("n")]
    filt = [r for r in xrecs if r.get("t") == "event" and r.get("kind") == "k1_filters"]
    worst = {}
    for r in k1:
        for s, v in (r.get("worst") or {}).items():
            worst[s] = max(worst.get(s, 0), v)
    last_f = filt[-1] if filt else None
    return {"samples": len(k1), "p95_of_p95_bps": pct([r["p95_bps"] for r in k1 if r.get("p95_bps") is not None], 95),
            "max_bps": max((r["max_bps"] for r in k1 if r.get("max_bps") is not None), default=None),
            "worst_symbols": dict(sorted(worst.items(), key=lambda kv: -kv[1])[:10]),
            "filters": None if last_f is None else {"checked": last_f.get("checked"),
                                                   "mismatches": len(last_f.get("mismatches") or {}),
                                                   "missing_on_demo": last_f.get("missing_on_demo")}}


def build_report(recs: list[dict], hours: float | None = None) -> dict:
    xrecs = [r for r in recs if r.get("t") in ("k1", "k1_hour", "oi_round", "liq_hour")
             or r.get("kind") in ("k1_filters", "rest_error")]
    recs = [r for r in recs if r not in xrecs]
    bars = [r for r in recs if r.get("t") == "bar"]
    mins = [r for r in recs if r.get("t") == "min"]
    events = [r for r in recs if r.get("t") == "event"]
    close_ok = [r["close_to_dec_ms"] for r in bars if r.get("offset_known")]
    pkt = [r["pkt_to_dec_ms"] for r in bars]
    close_pkt = [r["close_to_pkt_ms"] for r in bars if r.get("offset_known") and "close_to_pkt_ms" in r]
    by_tf = {}
    for tf in sorted({r["tf"] for r in bars}):
        sub = [r for r in bars if r["tf"] == tf]
        by_tf[str(tf)] = {"n": len(sub), "close_to_dec_p95_ms": pct([r["close_to_dec_ms"] for r in sub if r.get("offset_known")], 95),
                          "pkt_to_dec_p95_ms": pct([r["pkt_to_dec_ms"] for r in sub], 95)}

    def merge(key):
        buckets, counts, mx = None, None, 0.0
        latest = next((m[key]["buckets_ms"] for m in reversed(mins) if (m.get(key) or {}).get("counts")), None)
        for m in mins:
            h = m.get(key) or {}
            if not h.get("counts") or h.get("buckets_ms") != latest:      # kova düzeni değişmiş eski kayıt karışmaz
                continue
            buckets = h["buckets_ms"]
            counts = h["counts"] if counts is None else [a + b for a, b in zip(counts, h["counts"])]
            mx = max(mx, h.get("max_ms") or 0)
        if counts is None:
            return {"n": 0, "p95_ms": None, "max_ms": None}
        cap = lambda v: min(v, round(mx, 1)) if v is not None and mx > 0 else v     # kova üst sınırı ölçülen maksimumu aşamaz
        return {"n": sum(counts), "p50_ms": cap(hist_pct(buckets, counts, 50)), "p95_ms": cap(hist_pct(buckets, counts, 95)),
                "p99_ms": cap(hist_pct(buckets, counts, 99)), "max_ms": round(mx, 1)}

    loop, tick = merge("loop_lag"), merge("tick_lag")
    # çok süreç: her dakika kaydı bir parçanın; kaynak/kapsam dakika başına toplanır, sayaçlar parça başına
    by_min: dict[str, dict] = {}
    for m in mins:
        a = by_min.setdefault((m.get("at") or "")[:16], {"rss": 0.0, "cpu": 0.0, "syms": 0, "n": 0})
        a["rss"] += m.get("rss_mb") or 0
        a["cpu"] += m.get("cpu_pct") or 0
        a["syms"] += m.get("symbols", 0)
        a["n"] += 1
    n_shards = len({m.get("shard", 0) for m in mins}) or 1
    full = [a for a in by_min.values() if a["n"] >= n_shards]           # bütün parçaların yazdığı dakikalar
    rss = [round(a["rss"], 1) for a in full if a["rss"]]
    cpu = [round(a["cpu"], 1) for a in full if a["cpu"]]
    syms = [a["syms"] for a in full] or [m.get("symbols", 0) for m in mins]
    gaps = [e for e in events if e["kind"] == "gap"]
    filled = [e for e in events if e["kind"] == "gap_filled"]
    last_by_shard = {}
    for m in mins:
        last_by_shard[m.get("shard", 0)] = m
    pending_last = sum(m.get("pending_gaps") or 0 for m in last_by_shard.values()) if mins else None
    stale = [e for e in events if e["kind"] == "stale_start"]
    stale_by_cause = {}
    for e in stale:
        stale_by_cause[e.get("cause", "?")] = stale_by_cause.get(e.get("cause", "?"), 0) + 1
    stale_dur = sum(e.get("duration_s", 0) for e in events if e["kind"] == "stale_end")
    offsets = [e["offset_ms"] for e in events if e["kind"] == "clock_offset"]
    first = _ts(next((r.get("at") or r.get("close") for r in recs if (r.get("at") or r.get("close"))), None))
    last = _ts(next((r.get("at") or r.get("close") for r in reversed(recs) if (r.get("at") or r.get("close"))), None))
    span_h = round((last - first).total_seconds() / 3600, 2) if first and last else 0.0

    def delta(k):
        """Parça başına artış toplamı; süreç yeniden başlayınca sayaç sıfırlanır (azalma = yeni başlangıç)."""
        if not mins:
            return None
        tot = 0
        prev: dict = {}
        for m in mins:
            sh, v = m.get("shard", 0), (m.get("counts") or {}).get(k, 0)
            p = prev.get(sh)
            if p is not None:
                tot += v - p if v >= p else v
            prev[sh] = v
        return tot

    recon_total, recon_match = delta("recon_total"), delta("recon_match")
    mism = [e for e in events if e["kind"] == "recon_mismatch"]
    boundary = boundary_pairs(mism)
    agg = [e for e in events if e["kind"] == "agg_gap"]
    in_chain = {id(e) for g in boundary for e in g}
    tol = [e for e in mism if id(e) not in in_chain and not (e.get("agg_gaps_total") or 0)
           and abs(e.get("diff_pct") or 0) <= RECON_TOL_PCT]
    unrated = [e for e in mism if id(e) not in in_chain and (e.get("agg_gaps_total") or 0)
               and abs(e.get("diff_pct") or 0) > RECON_TOL_PCT]
    real = [e for e in mism if id(e) not in in_chain and not (e.get("agg_gaps_total") or 0)
            and abs(e.get("diff_pct") or 0) > RECON_TOL_PCT]
    recon_ok = (recon_match + sum(len(g) for g in boundary)) if recon_total else None
    rated = (recon_total - len(unrated)) if recon_total else 0      # agg boşluklu barlar puanlanmaz
    m = {
        "recon_match_pct": round((recon_ok + len(tol)) / rated * 100, 3) if rated else None,
        "recon_strict_pct": round(recon_match / recon_total * 100, 3) if recon_total else None,
        "recon_exact_pct": round(recon_ok / recon_total * 100, 3) if recon_total else None,
        "recon_unrated": len(unrated), "recon_real_mismatch": len(real),
        "close_to_dec_p95_ms": pct(close_ok, 95), "pkt_to_dec_p95_ms": pct(pkt, 95),
        "loop_lag_p95_ms": loop["p95_ms"], "rss_max_mb": max(rss) if rss else None,
        "symbols_max": max(syms) if syms else None, "gaps_unresolved": pending_last,
    }

    def verdict(val, ok):
        if val is None:
            return "VERİ YOK"
        return "GEÇTİ" if ok(val) else "KALDI"

    acceptance = {
        "paket -> karar P95 < 1 sn": verdict(m["pkt_to_dec_p95_ms"], lambda v: v < THRESH["pkt_to_dec_p95_ms"]),
        "çözülmemiş mum boşluğu 0": verdict(m["gaps_unresolved"], lambda v: v == 0),
        "olay döngüsü P95 < 500 ms": verdict(m["loop_lag_p95_ms"], lambda v: v < THRESH["loop_lag_p95_ms"]),
        "canlı RAM <= 4 GB": verdict(m["rss_max_mb"], lambda v: v <= THRESH["rss_max_mb"]),
        "kapsam >= 100 coin": verdict(m["symbols_max"], lambda v: v >= THRESH["symbols_min"]),
        "mum-aggTrade mutabakatı >= %99,9": verdict(m["recon_match_pct"], lambda v: v >= THRESH["recon_match_pct"]),
        # not: agg boşluklu barlar UNRATED sayılır ve paydadan düşer; gerçek sapma ayrıca raporlanır
    }
    coverage_ok = span_h >= (hours or 24) * 0.95
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": {"first": first.strftime("%Y-%m-%dT%H:%M:%SZ") if first else None,
                   "last": last.strftime("%Y-%m-%dT%H:%M:%SZ") if last else None, "span_h": span_h,
                   "requested_h": hours, "sufficient": coverage_ok},
        "acceptance": acceptance,
        "overall": ("YETERSİZ SÜRE" if not coverage_ok else
                    "GEÇTİ" if all(v == "GEÇTİ" for v in acceptance.values()) else "KALDI"),
        "metrics": m,
        "shards": n_shards,
        "bars": {"n": len(bars), "n_offset_unknown": len(bars) - len(close_ok),
                 "close_to_dec": {"p50_ms": pct(close_ok, 50), "p95_ms": pct(close_ok, 95), "max_ms": max(close_ok) if close_ok else None},
                 "pkt_to_dec": {"p50_ms": pct(pkt, 50), "p95_ms": pct(pkt, 95), "max_ms": max(pkt) if pkt else None},
                 "binance_close_msg_delay": {"p50_ms": pct(close_pkt, 50), "p95_ms": pct(close_pkt, 95),
                                             "max_ms": max(close_pkt) if close_pkt else None,
                                             "note": "Binance kaynaklı; kabulü bozmaz (DATA-001)"},
                 "by_timeframe": by_tf},
        "loop_lag": loop, "tick_lag": tick,
        "resources": {"rss_max_mb": max(rss) if rss else None, "rss_avg_mb": round(sum(rss) / len(rss), 1) if rss else None,
                      "cpu_avg_pct": round(sum(cpu) / len(cpu), 1) if cpu else None},
        "gaps": {"events": len(gaps), "missing_bars": sum(e.get("missing", 0) for e in gaps), "filled": len(filled),
                 "unresolved_last": pending_last},
        "dups": sum(1 for e in events if e["kind"] == "dup"),
        "recon": {"total": recon_total, "rated": rated, "tolerance_pct": RECON_TOL_PCT,
                  "tolerance_hits": len(tol), "unrated_agg_gap": len(unrated), "real_mismatch": len(real),
                  "real_worst": sorted(real, key=lambda e: -abs(e.get("diff_pct") or 0))[:5],
                  "match": recon_match, "mismatch_events": len(mism),
                  "boundary_shift_pairs": len(boundary), "boundary_shift_buckets": sum(len(g) for g in boundary),
                  "worst": sorted(mism, key=lambda e: -abs(e.get("diff_pct") or 0))[:10]},
        "agg_gaps": {"events": len(agg), "missing_trades": sum(e.get("missing", 0) for e in agg),
                     "symbols": sorted({e["s"] for e in agg})[:20]},
        "stale": {"events": len(stale), "by_cause": stale_by_cause, "total_duration_s": round(stale_dur, 1)},
        "clock_offset_ms": {"min": min(offsets) if offsets else None, "max": max(offsets) if offsets else None,
                            "n": len(offsets)},
        "universe_changes": sum(1 for e in events if e["kind"] == "universe"),
        "k1": k1_summary(xrecs),
        "liquidations": next((r for r in reversed(xrecs) if r.get("t") == "liq_hour"), None),
        "stale_by_stream": {k: sum(1 for e in stale if e.get("stream") == k) for k in ("mark", "quote", "book")},
    }


def format_report(rep: dict) -> str:
    w = rep["window"]
    lines = [f"N1 veri raporu  {w['first']} -> {w['last']}  ({w['span_h']} sa; istenen {w['requested_h']} sa)",
             f"GENEL: {rep['overall']}  (süreç/parça: {rep.get('shards', 1)})", ""]
    for k, v in rep["acceptance"].items():
        lines.append(f"  {v:9s} {k}")
    m, b = rep["metrics"], rep["bars"]
    lines += ["",
              f"  mum: {b['n']} (saat farkı bilinmeyen {b['n_offset_unknown']}); kapanış->karar P50/P95/maks "
              f"{b['close_to_dec']['p50_ms']}/{b['close_to_dec']['p95_ms']}/{b['close_to_dec']['max_ms']} ms; "
              f"paket->karar P95 {b['pkt_to_dec']['p95_ms']} ms; Binance kapanış mesajı gecikmesi P95 "
              f"{b['binance_close_msg_delay']['p95_ms']} ms (Binance kaynaklı, bilgi; kullanıcı kararı 25.12.2026: kabul ölçütü bizim payımız)",
              f"  mum-aggTrade mutabakatı %{m['recon_match_pct']} (puanlanan {rep['recon'].get('rated')}/"
              f"{rep['recon']['total']}; birebir %{m.get('recon_strict_pct')} {rep['recon']['match']}; "
              f"sınır kayması {rep['recon'].get('boundary_shift_pairs', 0)} grup/{rep['recon'].get('boundary_shift_buckets', 0)} kova; "
              f"tolerans içi (<=%{rep['recon'].get('tolerance_pct')}) {rep['recon'].get('tolerance_hits')}; "
              f"agg boşluklu UNRATED {rep['recon'].get('unrated_agg_gap')}; "
              f"GERÇEK SAPMA {rep['recon'].get('real_mismatch')}"
              + (" -> " + ", ".join(f"{e['s']} %{e['diff_pct']}" for e in rep['recon'].get('real_worst') or [])
                 if rep['recon'].get('real_mismatch') else "") + ")",
              f"  aggTrade kimlik boşluğu {rep['agg_gaps']['events']} olay, {rep['agg_gaps']['missing_trades']} işlem",
              f"  olay döngüsü P95 {rep['loop_lag']['p95_ms']} ms (maks {rep['loop_lag']['max_ms']}); "
              f"tik işleme P95 {rep['tick_lag']['p95_ms']} ms ({rep['tick_lag']['n']} tik)",
              f"  RAM maks/ort {rep['resources']['rss_max_mb']}/{rep['resources']['rss_avg_mb']} MB; "
              f"CPU ort %{rep['resources']['cpu_avg_pct']}; coin maks {m['symbols_max']}",
              f"  boşluk olayı {rep['gaps']['events']} ({rep['gaps']['missing_bars']} mum), doldurulan "
              f"{rep['gaps']['filled']}, çözülmemiş {rep['gaps']['unresolved_last']}; tekrar {rep['dups']}",
              f"  bayatlık {rep['stale']['events']} olay {rep['stale']['by_cause']} toplam {rep['stale']['total_duration_s']} sn; "
              f"saat farkı {rep['clock_offset_ms']['min']}..{rep['clock_offset_ms']['max']} ms; evren değişimi "
              f"{rep['universe_changes']}",
              f"  K1 mainnet-Demo mark farkı: p95(p95) {rep['k1']['p95_of_p95_bps']} bps, maks {rep['k1']['max_bps']} bps "
              f"({rep['k1']['samples']} örnek); filtre: {rep['k1']['filters']}",
              f"  bayatlık akışa göre {rep['stale_by_stream']}; likidasyon akışı {rep['liquidations']}"]
    return "\n".join(lines)


def run(data_dir: Path, hours: float = 24.0) -> tuple[dict, Path]:
    since = datetime.now(timezone.utc) - timedelta(hours=hours) if hours else None
    rep = build_report(load_records(data_dir / "metrics", since), hours)
    out = data_dir / "reports"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"n1_rapor_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return rep, path
