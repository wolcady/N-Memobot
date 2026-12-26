"""N5-03: arayüzden başlatılan Otomatik Backtest (ayrı süreç, düşük öncelik).  Aynı kod: nmemobot.research.optimize.runner.

Kullanım: python -m nmemobot.api.opt_job <iş.json>.  Durum: data/tuning/_ui_status.json (QUEUED -> LOADING_DATA ->
RUNNING (deneme i/n) -> DONE | ERROR).  Sonuç tuner'a işlenir (kapıdan geçen aday ONAY BEKLER; ayar yazılmaz).
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path


def _status(d: Path, **kw) -> None:
    tmp = d / "_ui_status.tmp"
    tmp.write_text(json.dumps(kw, ensure_ascii=False), encoding="utf-8")
    tmp.replace(d / "_ui_status.json")


def main(job_path: str) -> int:
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    d = Path(job["data_dir"]) / "tuning"
    sid = job["strategy"]
    try:
        try:
            import psutil
            psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 10)
        except Exception:  # noqa: BLE001
            pass
        from nmemobot.research import backtest as B
        from nmemobot.research.optimize.runner import optimize
        from nmemobot.research.optimize.tuner import Tuner
        from nmemobot.risk.limits import effective
        syms = B.symbols_of(Path(job["settings_dir"]), sid)
        funding = None
        if job.get("funding"):
            _status(d, state="LOADING_DATA", strategy=sid, message="funding geçmişi alınıyor (Binance)")
            funding = B.fetch_funding(syms, job["start"], job["end"])
        try:
            lim = effective(Path(job["settings_dir"]) / "risk_limits.json")[0]
        except Exception:  # noqa: BLE001
            lim = None
        spec = B.BacktestSpec(catalog_dir=job["catalog_dir"], start=job["start"], end=job["end"],
                              settings_dir=job["settings_dir"], strategies=[sid], balance_usdt=float(job["balance_usdt"]),
                              funding=funding, universe_data_dir=job["data_dir"],
                              universe_archive_dir=job.get("archive_dir"))
        n = int(job["trials"])
        _status(d, state="RUNNING", strategy=sid, done=0, total=n, message="Optuna + Nautilus BacktestEngine")
        res = optimize(spec, sid, job["oos"], n_trials=n, risk_limits=lim, out_dir=str(d),
                       on_trial=lambda i, t: _status(d, state="RUNNING", strategy=sid, done=i, total=t,
                                                     message=f"deneme {i}/{t}"))
        rec = Tuner(job["data_dir"]).process(res)
        _status(d, state="DONE", strategy=sid, gates=res["gates"]["status"], version=rec.get("version"),
                maturity=res["maturity"]["candidate"]["status"], file=res.get("file"))
        return 0
    except Exception as e:  # noqa: BLE001
        _status(d, state="ERROR", strategy=sid, error=f"{type(e).__name__}: {e}", trace=traceback.format_exc()[-2000:])
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
