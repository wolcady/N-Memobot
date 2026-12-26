"""N5-04: GitHub Actions'ta Otomatik Backtest (aynı kod: nmemobot.research.optimize.runner -> nmemobot.research.backtest, Nautilus).

Kaynak: wolcady/Memobot tools/cloud_optimize.py @ 4513deb (akış TAŞI).  Ev bilgisayarına / canlı bota yük yok.
Girdiler (bot gönderir, Actions değişkenleri; repoya commit YOK):
  NM_PLAN    {"strategies": [...], "window_days": 365, "oos_days": 90, "n_trials": 50}
  NM_INPUTS  zlib+base64 JSON {"strategy_settings", "risk_limits", "exchange_info": {"symbols": [...]}}
Veri: GitHub sunucuları ABD'de, fapi.binance.com oradan 451 döner -> mumlar VE funding Binance Public Data
arşivinden (data.binance.vision, SHA-256 doğrulamalı).  Arşive girmemiş son gün(ler) eksik kalır, sonuçta yazılır.
Sonuç: <out>/<SID>.json.enc (AES-256-GCM, anahtar Secrets -> NMEMOBOT_RESULT_KEY).  Anahtar yoksa iş SONUÇ
YÜKLEMEDEN durur; log'a parametre/sonuç yazılmaz (yalnız durum kodu).

Kullanım:  python -m nmemobot.research.cloud.job plan            -> GITHUB_OUTPUT satırları (matrix)
           python -m nmemobot.research.cloud.job run --strategy S --out cloud_out [--require-key]
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import tempfile
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

DAY = 86_400_000
PLAN_DEFAULTS = {"window_days": 365, "oos_days": 90, "n_trials": 50}


def encode_inputs(d: dict) -> str:
    return base64.b64encode(zlib.compress(json.dumps(d, ensure_ascii=False).encode(), 9)).decode()


def decode_inputs(s: str) -> dict:
    return json.loads(zlib.decompress(base64.b64decode(s)).decode())


def validate_plan(p: dict, known: set[str] | None = None) -> list[str]:
    err = []
    ss = p.get("strategies")
    if not isinstance(ss, list) or not ss or len(ss) > 21 or (known is not None and any(s not in known for s in ss)):
        err.append("strategies: 1-21 taşınmış strateji kimliği")
    for k, lo, hi in (("window_days", 30, 1100), ("oos_days", 7, 365), ("n_trials", 2, 2000)):
        v = p.get(k, PLAN_DEFAULTS[k])
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            err.append(f"{k}: {lo}-{hi} tam sayı")
    if not err and p.get("oos_days", 90) >= p.get("window_days", 365):
        err.append("oos_days < window_days olmalı")
    return err


def window(plan: dict, today: datetime | None = None) -> dict:
    """Kayan pencere: bitiş = dün (UTC, arşivde olması beklenen son gün), OOS = son oos_days."""
    today = (today or datetime.now(timezone.utc)).replace(hour=0, minute=0, second=0, microsecond=0)
    end = today - timedelta(days=1)
    w, o = int(plan.get("window_days", 365)), int(plan.get("oos_days", 90))
    f = "%Y-%m-%d"
    return {"start": (end - timedelta(days=w)).strftime(f), "oos": (end - timedelta(days=o)).strftime(f),
            "end": end.strftime(f)}


def funding_from_archive(dest: str, symbols) -> dict:
    """data.binance.vision monthly fundingRate zip -> {SEMBOL: [(ms, oran)]}.  Dosyası olmayan sembol yok (sıfır değil)."""
    import csv
    import io
    import zipfile
    out = {}
    for s in symbols:
        d = Path(dest) / "data" / "futures" / "um" / "monthly" / "fundingRate" / s
        rows = []
        for z in sorted(d.glob("*.zip")) if d.is_dir() else []:
            try:
                with zipfile.ZipFile(z) as zf:
                    name = next(n for n in zf.namelist() if n.endswith(".csv"))
                    for r in csv.reader(io.StringIO(zf.read(name).decode())):
                        if r and r[0].strip().isdigit():
                            rows.append((int(r[0]), float(r[2])))
            except (zipfile.BadZipFile, StopIteration, ValueError, IndexError):
                continue
        if rows:
            out[s] = sorted(rows)
    return out


def run_strategy(sid: str, plan: dict, inputs: dict, out_dir: str, key: str | None, work: str | None = None,
                 history_run=None, optimize_fn=None, today=None) -> dict:
    from nmemobot.research import backtest as B
    from nmemobot.data import catalog as C
    from nmemobot.data import history as H
    from nmemobot.research.cloud import crypto as K
    win0 = window(plan, today)
    work = Path(work or tempfile.mkdtemp(prefix="nm_cloud_"))
    sd = work / "settings"
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "strategy_settings.json").write_text(json.dumps(inputs["strategy_settings"], ensure_ascii=False), encoding="utf-8")
    if inputs.get("risk_limits"):
        (sd / "risk_limits.json").write_text(json.dumps(inputs["risk_limits"], ensure_ascii=False), encoding="utf-8")
    syms = B.symbols_of(sd, sid)
    xi = inputs["exchange_info"]
    have = {r["symbol"] for r in xi.get("symbols", [])}
    missing = [s for s in syms if s not in have]
    syms = [s for s in syms if s in have]
    if not syms:
        raise SystemExit(f"{sid}: exchange_info'da sembol yok ({missing})")
    dest = work / "binance_public"
    a = H.day_ms(win0["start"]) - 30 * DAY - 120 * DAY             # ısınma + funding kaydırma payı
    b = H.day_ms(win0["end"]) + DAY
    hr = history_run or H.run
    dl = hr(str(dest), syms, ["klines:15m", "fundingRate"], a, b, workers=4, min_free_gb=2.0, log=lambda *x: None)
    funding = funding_from_archive(str(dest), syms)
    # funding arşivi yalnız aylık: pencere, funding'in kapsadığı son güne çekilir (eksik funding sıfır sayılmaz)
    fend = min((v[-1][0] for v in funding.values()), default=None)
    win = win0
    if fend is not None and fend < b - DAY:
        win = window(plan, datetime.fromtimestamp(fend / 1000, tz=timezone.utc))
    cat = work / "catalog"
    C.import_klines(dest, cat, syms, ["15m"], C.precisions(xi), log=lambda *x: None)
    lim = None
    try:
        from nmemobot.risk.limits import effective
        lim = effective(sd / "risk_limits.json")[0]
    except Exception:  # noqa: BLE001
        lim = None
    spec = B.BacktestSpec(catalog_dir=str(cat), start=win["start"], end=win["end"], settings_dir=str(sd),
                          strategies=[sid], exchange_info=xi, funding=funding or None)
    opt = optimize_fn
    if opt is None:
        from nmemobot.research.optimize.runner import optimize as opt
    res = opt(spec, sid, win["oos"], n_trials=int(plan.get("n_trials", 50)), risk_limits=lim, timeout_s=5 * 3600)
    res["cloud"] = {"window": win, "window_requested": win0, "symbols": syms, "symbols_missing_exchange_info": missing,
                    "download": {k: dl.get(k) for k in ("jobs", "counts", "stopped")},
                    "funding_symbols": sorted(funding), "source": "data.binance.vision (SHA-256 doğrulamalı)"}
    blob = json.dumps(res, ensure_ascii=False, default=str).encode()
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    if key is None:
        raise SystemExit("sonuç anahtarı yok: sonuç YÜKLENMEDİ (düz metin dışarı çıkmaz)")
    (Path(out_dir) / f"{sid}.json.enc").write_bytes(K.encrypt(key, blob))
    return {"strategy": sid, "gates": res["gates"]["status"], "maturity": res["maturity"]["candidate"]["status"]}


def main(argv=None) -> int:
    from nmemobot.research.cloud import crypto as K
    ap = argparse.ArgumentParser(prog="nmemobot.research.cloud.job")
    ap.add_argument("cmd", choices=["plan", "run"])
    ap.add_argument("--strategy")
    ap.add_argument("--out", default="cloud_out")
    ap.add_argument("--require-key", action="store_true")
    a = ap.parse_args(argv)
    plan = json.loads(os.environ.get("NM_PLAN") or "{}")
    err = validate_plan(plan)
    if err:
        print(f"plan geçersiz: {err} (bottan 'Bulut planı gönder')", file=sys.stderr)
        return 2
    if a.cmd == "plan":
        print("matrix=" + json.dumps({"strategy": plan["strategies"]}))
        return 0
    key = K.env_key(a.require_key)
    inputs = decode_inputs(os.environ["NM_INPUTS"])
    r = run_strategy(a.strategy, plan, inputs, a.out, key)
    print(f"{r['strategy']}: tamam (sonuç şifreli; ayrıntı yalnız botta)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
