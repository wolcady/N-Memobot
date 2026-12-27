import json

from nmemobot.reports.report_n1 import build_report, format_report, hist_pct, pct

B = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000]


def mk_min(at, loop_counts, mx=3.0, rss=800, syms=100, pending=0, recon=(0, 0)):
    return {"t": "min", "at": at, "symbols": syms, "rss_mb": rss, "cpu_pct": 5.0, "pending_gaps": pending,
            "counts": {"recon_total": recon[0], "recon_match": recon[1]},
            "loop_lag": {"n": sum(loop_counts), "max_ms": mx, "buckets_ms": B, "counts": loop_counts},
            "tick_lag": {"n": 10, "max_ms": 1.0, "buckets_ms": B, "counts": [10] + [0] * 12}}


def test_pct_and_hist():
    assert pct([], 95) is None and pct([1, 2, 3, 4], 50) == 2
    assert hist_pct(B, [0, 10] + [0] * 11, 95) == 2
    assert hist_pct(B, [0] * 12 + [5], 95) == float("inf")


def test_report_pass_and_insufficient_window():
    recs = [mk_min("2026-12-25T00:00:00Z", [60] + [0] * 12)]
    recs += [{"t": "bar", "s": "BTCUSDT", "tf": 15, "close": "2026-12-25T00:14:59Z", "close_to_dec_ms": 400.0,
              "pkt_to_dec_ms": 0.3, "close_to_pkt_ms": 399.0, "offset_known": True} for _ in range(20)]
    recs += [mk_min("2026-12-26T00:00:00Z", [60] + [0] * 12, recon=(10000, 9995))]
    rep = build_report(recs, hours=24)
    assert rep["overall"] == "GEÇTİ" and all(v == "GEÇTİ" for v in rep["acceptance"].values())
    rep2 = build_report(recs[:5], hours=24)
    assert rep2["overall"] == "YETERSİZ SÜRE"
    assert "GENEL" in format_report(rep)


def test_report_fails_and_no_data():
    recs = [mk_min("2026-12-25T00:00:00Z", [0] * 9 + [60, 0, 0, 0], mx=900.0, rss=5000, syms=40, pending=3),
            mk_min("2026-12-26T00:00:00Z", [0] * 9 + [60, 0, 0, 0], mx=900.0, rss=5000, syms=40, pending=3)]
    rep = build_report(recs, hours=24)
    a = rep["acceptance"]
    assert a["olay döngüsü P95 < 500 ms"] == "KALDI" and a["canlı RAM <= 4 GB"] == "KALDI"
    assert a["çözülmemiş mum boşluğu 0"] == "KALDI" and a["kapsam >= 100 coin"] == "KALDI"
    assert a["paket -> karar P95 < 1 sn"] == "VERİ YOK" and "mum kapanışı -> karar P95 < 3 sn" not in a   # mum yok: geçti sayılmaz
    assert rep["overall"] == "KALDI"


def test_offset_unknown_bars_excluded_from_close_metric():
    recs = [{"t": "bar", "s": "X", "tf": 15, "close": "2026-12-25T00:14:59Z", "close_to_dec_ms": 99999.0,
             "pkt_to_dec_ms": 0.1, "offset_known": False}]
    rep = build_report(recs, hours=None)
    assert rep["bars"]["n_offset_unknown"] == 1 and rep["metrics"]["close_to_dec_p95_ms"] is None
    json.dumps(rep)


def test_k1_summary_in_report():
    recs = [{"t": "k1", "at": "2026-12-25T00:00:00Z", "n": 100, "of": 100, "p50_bps": 1.0, "p95_bps": 4.0,
             "max_bps": 9.0, "worst": {"INITUSDT": 9.0}},
            {"t": "event", "kind": "k1_filters", "at": "2026-12-25T00:00:00Z", "checked": 100,
             "missing_on_demo": ["NEWUSDT"], "mismatches": {"BTCUSDT": {}}}]
    rep = build_report(recs, hours=None)
    assert rep["k1"]["p95_of_p95_bps"] == 4.0 and rep["k1"]["worst_symbols"] == {"INITUSDT": 9.0}
    assert rep["k1"]["filters"] == {"checked": 100, "mismatches": 1, "missing_on_demo": ["NEWUSDT"]}
    assert rep["bars"]["n"] == 0                                    # K1 kayıtları N1 metriklerine karışmaz


def test_recon_below_target_fails_and_binance_delay_reported():
    recs = [mk_min("2026-12-25T00:00:00Z", [60] + [0] * 12),
            {"t": "bar", "s": "X", "tf": 15, "close": "2026-12-25T00:14:59Z", "close_to_dec_ms": 900.0,
             "pkt_to_dec_ms": 0.2, "close_to_pkt_ms": 899.0, "offset_known": True},
            {"t": "event", "kind": "recon_mismatch", "at": "2026-12-25T00:15:03Z", "s": "X", "diff_pct": -0.5},
            {"t": "event", "kind": "agg_gap", "at": "2026-12-25T00:15:03Z", "s": "X", "missing": 3},
            mk_min("2026-12-26T00:00:00Z", [60] + [0] * 12, recon=(10000, 9972))]
    rep = build_report(recs, hours=24)
    assert rep["metrics"]["recon_match_pct"] == 99.72
    assert rep["acceptance"]["mum-aggTrade mutabakatı >= %99,9"] == "KALDI"
    assert rep["bars"]["binance_close_msg_delay"]["p95_ms"] == 899.0
    assert rep["agg_gaps"]["missing_trades"] == 3 and rep["recon"]["mismatch_events"] == 1


def test_report_multi_shard_sums():
    def m(at, sh, syms, rt, rm):
        r = mk_min(at, [60] + [0] * 11, syms=syms, recon=(rt, rm))
        r["shard"] = sh
        return r
    recs = [m("2026-12-25T00:00:00Z", 0, 50, 0, 0), m("2026-12-25T00:00:01Z", 1, 50, 0, 0),
            m("2026-12-26T00:00:00Z", 0, 50, 500, 500), m("2026-12-26T00:00:01Z", 1, 50, 30, 30),
            m("2026-12-26T00:01:00Z", 1, 50, 520, 520)]          # parça 1 yeniden başladı (sayaç azaldı)
    rep = build_report(recs, hours=24)
    assert rep["metrics"]["symbols_max"] == 100 and rep["shards"] == 2
    assert rep["recon"]["total"] == 500 + 30 + 490


def test_boundary_shift_pairs_only_exact_opposite():
    from nmemobot.reports.report_n1 import boundary_pairs
    ev = lambda s, close, k, t: {"s": s, "close": close, "kline_raw": k, "trades_raw": t}
    m = [ev("LINK", "2026-12-25T05:59:59Z", 100, 133), ev("LINK", "2026-12-25T06:14:59Z", 200, 167),   # +33 / -33
         ev("HYPE", "2026-12-25T05:29:59Z", 100, 90), ev("HYPE", "2026-12-25T05:44:59Z", 100, 109)]      # +-10/9: değil
    p = boundary_pairs(m)
    assert len(p) == 1 and p[0][0]["s"] == "LINK"


def test_boundary_shift_chain_exact_zero_sum():
    from nmemobot.reports.report_n1 import boundary_pairs
    ev = lambda close, k, t: {"s": "ZEC", "close": close, "kline_raw": k, "trades_raw": t}
    m = [ev("2026-12-25T08:14:59Z", 1000, 1779), ev("2026-12-25T08:29:59Z", 1000, 235), ev("2026-12-25T08:44:59Z", 100, 86)]
    g = boundary_pairs(m)
    assert len(g) == 1 and len(g[0]) == 3
    m[2]["trades_raw"] = 87                          # toplam sıfır değil -> sınır kayması sayılmaz
    assert boundary_pairs(m) == []


def test_recon_buckets_tolerance_unrated_and_real_mismatch():
    """Mutabakat üç kovaya ayrılır: tolerans içi tutarlı, agg boşluklu UNRATED (paydadan düşer), gerçek sapma kalır.

    Gerekçe: bot mum hacmini aggTrade toplamıyla bit bit karşılaştırıyor; kova sınırında geç gelen tek bir işlem
    bile sapma ~%0 iken "mismatch" yazıyordu. Eşik (%99,9) değişmedi, ölçü düzeltildi.
    """
    recs = [mk_min("2026-12-25T00:00:00Z", [60] + [0] * 12),
            # tolerans içi (tek işlemlik yuvarlama): tutarlı sayılır
            {"t": "event", "kind": "recon_mismatch", "at": "2026-12-25T00:15:03Z", "s": "A", "diff_pct": -0.004,
             "agg_gaps_total": 0},
            # aggTrade akışında boşluk var: UNRATED, sıfır sayılmaz
            {"t": "event", "kind": "recon_mismatch", "at": "2026-12-25T01:15:03Z", "s": "B", "diff_pct": -9.1,
             "agg_gaps_total": 2},
            # gerçek sapma: boşluk yok, tolerans aşıldı
            {"t": "event", "kind": "recon_mismatch", "at": "2026-12-25T02:15:03Z", "s": "C", "diff_pct": -1.4,
             "agg_gaps_total": 0},
            mk_min("2026-12-26T00:00:00Z", [60] + [0] * 12, recon=(1000, 997))]
    rep = build_report(recs, hours=24)
    r = rep["recon"]
    assert (r["tolerance_hits"], r["unrated_agg_gap"], r["real_mismatch"]) == (1, 1, 1)
    assert r["rated"] == 999                                   # agg boşluklu bar paydadan düştü
    assert rep["metrics"]["recon_exact_pct"] == 99.7           # eski ölçü (bit bit) raporda kalır
    assert rep["metrics"]["recon_match_pct"] == round((997 + 1) / 999 * 100, 3)
    assert r["real_worst"][0]["s"] == "C"                      # gerçek sapma adıyla raporlanır


def test_recon_real_mismatch_still_fails_acceptance():
    """Gerçek sapma çoksa ölçüt yine kalır: tolerans bir kaçamak değil."""
    mism = [{"t": "event", "kind": "recon_mismatch", "at": f"2026-12-25T0{i}:15:03Z", "s": f"S{i}",
             "diff_pct": -3.0, "agg_gaps_total": 0} for i in range(1, 6)]
    recs = [mk_min("2026-12-25T00:00:00Z", [60] + [0] * 12), *mism,
            mk_min("2026-12-26T00:00:00Z", [60] + [0] * 12, recon=(1000, 995))]
    rep = build_report(recs, hours=24)
    assert rep["recon"]["real_mismatch"] == 5
    assert rep["metrics"]["recon_match_pct"] == 99.5
    assert rep["acceptance"]["mum-aggTrade mutabakatı >= %99,9"] == "KALDI"
