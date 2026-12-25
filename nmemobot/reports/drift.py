"""REP-005: onay adayı + strateji sapma (drift) uyarıları.  YENİ (eski botta UI-12 tasarımı vardı, hesap yoktu).

Referans = son Otomatik Backtest koşusunun dokunulmamış OOS döneminde CANLI ayarla (baseline) elde ettiği sonuç;
yoksa onaylı sürümün OOS sonucu.  Canlı = son 30 gün BINANCE DEMO kapanmış işlemleri.
Kurallar (eşikler sabit, belgeli; uydurma yok):
  * canlı < MIN_LIVE işlem -> UNRATED (az örnek), istatistiksel kural uygulanmaz
  * WIN_RATE_DRIFT : canlı isabet < referans - 15 puan
  * PF_DRIFT       : canlı PF < 1.0 iken referans PF >= 1.2
  * FREQ_DRIFT     : günlük işlem sıklığı referansın 1/3'ünden az ya da 3 katından fazla (referans >= 20 işlem)
  * LOSS_STREAK    : art arda >= 6 kayıp (örnek sayısından bağımsız)
Yalnız bildirir: strateji/ayar/risk DEĞİŞTİRMEZ.  Onay adayı = kapıdan geçip "canlıya al" onayı bekleyen sürüm.
"""
from __future__ import annotations

import time

MIN_LIVE = 20
WIN_GAP_PP = 15.0
STREAK = 6
WINDOW_D = 30


def _ref(tuning: dict, sid: str) -> tuple[dict | None, str | None]:
    r = (tuning.get("latest") or {}).get(sid) or {}
    m = ((r.get("baseline") or {}).get("metrics")) or None
    if m and m.get("trades"):
        return m, f"son koşu OOS (canlı ayar) {r.get('created_utc') or ''}".strip()
    for v in reversed((tuning.get("versions") or {}).get(sid) or []):
        if v.get("live") == "APPROVED":
            m = (v.get("holdout") or {}).get("metrics")
            if m and m.get("trades"):
                return m, f"onaylı v{v.get('version')} OOS"
    return None, None


def compute(api, now_ms: int | None = None) -> dict:
    from nmemobot.reports.daily import perf
    now_ms = now_ms or int(time.time() * 1000)
    tu = api.tuning_status({})
    cut = now_ms - WINDOW_D * 86_400_000
    by = {}
    for t in sorted(api.closed_trades(), key=lambda t: t.get("exit_ms") or 0):
        if (t.get("exit_ms") or 0) >= cut and t.get("realized_usdt") is not None:
            by.setdefault(t.get("strategy_id") or "?", []).append(t)
    ss, _, _ = api._sset()
    active = sorted(sid for sid, c in (ss.get("strategies") or {}).items() if (c or {}).get("active"))
    alerts, rows = [], []
    for sid in sorted(set(active) | set(by)):
        tr = by.get(sid, [])
        p = perf(tr)
        ref, ref_src = _ref(tu, sid)
        row = {"strategy_id": sid, "live": {k: p.get(k) for k in ("n", "hit_pct", "pf", "net_usdt", "avg_r")},
               "ref": None if ref is None else {"trades": ref.get("trades"), "days": ref.get("days"),
                                                "win_rate_pct": round(ref["win_rate"] * 100, 1) if ref.get("win_rate") is not None else None,
                                                "pf": ref.get("profit_factor_cost")}, "ref_source": ref_src, "status": "OK", "codes": []}
        streak = 0
        for t in reversed(tr):
            if t["realized_usdt"] > 0:
                break
            streak += 1
        if streak >= STREAK:
            row["codes"].append(("LOSS_STREAK", f"art arda {streak} kayıp"))
        if p.get("n", 0) < MIN_LIVE:
            row["status"] = "UNRATED"
            row["reason"] = f"canlı {p.get('n', 0)} işlem < {MIN_LIVE} (az örnek)"
        elif ref is None:
            row["status"] = "UNRATED"
            row["reason"] = "referans yok (Otomatik Backtest koşusu gerekir)"
        else:
            rw = row["ref"]["win_rate_pct"]
            if rw is not None and p["hit_pct"] is not None and p["hit_pct"] < rw - WIN_GAP_PP:
                row["codes"].append(("WIN_RATE_DRIFT", f"isabet %{p['hit_pct']} < referans %{rw} − {WIN_GAP_PP:.0f}"))
            rpf = row["ref"]["pf"]
            if rpf is not None and rpf >= 1.2 and p["pf"] is not None and p["pf"] < 1.0:
                row["codes"].append(("PF_DRIFT", f"PF {p['pf']} < 1 (referans {rpf})"))
            if (ref.get("trades") or 0) >= 20 and ref.get("days"):
                rf = ref["trades"] / ref["days"]
                lf = p["n"] / WINDOW_D
                if lf < rf / 3 or lf > rf * 3:
                    row["codes"].append(("FREQ_DRIFT", f"günlük {lf:.2f} işlem, referans {rf:.2f}"))
        if row["codes"]:
            row["status"] = "DRIFT"
        for code, det in row["codes"]:
            alerts.append({"strategy_id": sid, "code": code, "detail": det, "ref_source": ref_src})
        row["codes"] = [c for c, _ in row["codes"]]
        rows.append(row)
    cands = [{"strategy_id": v.get("strategy_id"), "version": v.get("version"), "at_ms": v.get("at_ms"),
              "diff": v.get("diff"), "oos_net_pct": ((v.get("holdout") or {}).get("metrics") or {}).get("net_return_pct"),
              "maturity": (v.get("maturity") or {}).get("status")} for v in tu.get("pending") or []]
    return {"at_ms": now_ms, "window_days": WINDOW_D, "alerts": alerts, "strategies": rows, "candidates": cands,
            "rules": {"min_live": MIN_LIVE, "win_gap_pp": WIN_GAP_PP, "loss_streak": STREAK},
            "note": "Yalnız bildirim: strateji/ayar/risk değişmez. Az örnekte (< %d işlem) istatistiksel kural uygulanmaz." % MIN_LIVE}
