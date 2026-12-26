"""N6 UI-08: arayüzden başlatılan backtest (ayrı süreç, düşük öncelik).  Aynı N5 kodu (nmemobot.research.backtest.run).

Kullanım: python -m nmemobot.api.bt_job <iş.json>.  Durum: <out_dir>/_ui_status.json (QUEUED -> LOADING_DATA ->
RUNNING -> DONE | ERROR).  İlerleme yüzdesi Nautilus'tan alınamaz: aşama bazlı yazılır, uydurulmaz.
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path


def _status(out: Path, **kw) -> None:
    tmp = out / "_ui_status.tmp"
    tmp.write_text(json.dumps(kw, ensure_ascii=False), encoding="utf-8")
    tmp.replace(out / "_ui_status.json")


def main(job_path: str) -> int:
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    out = Path(job["out_dir"])
    rid = job["id"]
    try:
        try:
            import psutil
            psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 10)
        except Exception:  # noqa: BLE001
            pass
        from nmemobot.research import backtest as B
        funding = None
        if job.get("funding"):
            _status(out, id=rid, state="LOADING_DATA", progress=None, message="funding geçmişi alınıyor (Binance)")
            funding = B.fetch_funding(job["symbols"], job["start"], job["end"])
        _status(out, id=rid, state="RUNNING", progress=None, message="Nautilus BacktestEngine çalışıyor")
        fee = str(job.get("fee", 0.0005))
        rep = B.run(B.BacktestSpec(catalog_dir=job["catalog_dir"], start=job["start"], end=job["end"],
                                   settings_dir=job["settings_dir"], strategies=job["strategies"],
                                   symbols=job["symbols"], balance_usdt=float(job["balance_usdt"]),
                                   taker_fee=fee, maker_fee=fee, out_dir=str(out), funding=funding))
        if rep.get("error"):
            _status(out, id=rid, state="ERROR", progress=None, error=f"{rep['error']} (atlanan: {rep.get('skipped')})")
            return 2
        _status(out, id=Path(rep["files"]).stem, state="DONE", progress=1.0, message=f"{rep['trades']} işlem")
        return 0
    except Exception as e:  # noqa: BLE001
        _status(out, id=rid, state="ERROR", progress=None, error=f"{type(e).__name__}: {e}"[:400],
                trace=traceback.format_exc()[-1500:])
        return 1
    finally:
        try:
            Path(job_path).unlink()
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
