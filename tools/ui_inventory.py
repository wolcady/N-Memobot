"""N6 UI-19: ui_inventory.json üretici.  Örnek data klasörüyle UI'ı açar, her ekrandaki öğeleri tarar, durumlarını yazar.

python tools/ui_inventory.py  -> nmemobot/ui/ui_inventory.json (elle eklenen 'source'/'note' alanları korunur).
Durumlar: GERÇEK (gerçek uca bağlı, testli) · BEKLİYOR (faz yazılı) · KALDIRILDI (yalnız kullanıcı onayıyla, elle).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

SOURCES = {   # ekran -> gerçek veri kaynağı (uçlar)
    "pano": "/api/trades, /api/risk/panel, /api/metrics, /api/health, /api/app, /api/strategies, /api/coordinator",
    "eq-edge": "/api/trades (CLOSED) + /api/risk/panel", "season": "/api/trades (CLOSED)", "fees": "/api/trades (fees_usdt)",
    "dash-timing": "/api/trades (CLOSED)", "takvim": "/api/trades (ay + yıl görünümü)", "islemler": "/api/trades, /candles, /decision",
    "haberler": "/api/trades (oturum performansı), /api/news/summary (+ Haber Actor olayları), POST /api/news/gate", "perf-overview": "/api/trades + /api/risk/panel",
    "perf-core": "/api/trades", "perf-risk": "/api/trades + /api/risk/panel", "perf-dynamics": "/api/trades",
    "perf-timing": "/api/trades, /api/news/window-perf", "perf-ai": "/api/trades", "perf-summaries": "/api/trades + /api/risk/panel",
    "strat-temel": "/api/strategies, POST /api/strategies/*", "strat-teknik": "/api/strategies, POST /api/strategies/*",
    "istatistik": "/api/stats/models (+ gözlem), POST /api/stats/models|test|observe", "backtest-dash": "/api/backtest/config|list|status|result",
    "backtest-manuel": "/api/backtest/config, POST /api/backtest/run",
    "backtest-auto": "/api/tuning/status, POST /api/tuning/run|approve|reject|rollback", "risk": "/api/risk/panel|limits|entry-guards|policy, /api/trailing, /api/modes (multileg_enabled dahil)",
    "kontrol": "/api/health, /api/data/pipeline, /api/scan, /api/coordinator, /api/logs, /api/news/summary, /api/tuning/status, /api/cloud/status, /api/reports, /api/stats/models (rejim SM18/SM28), kill-switch/close/reset-lock/shutdown",
    "bildirimler": "/api/health, /api/notify, /api/drift, POST /api/notify/*", "ayarlar": "/api/risk/limits(+preview), /api/binance/status|save, /api/control/kill-switch, /api/cloud/*, /api/reports (Rapor E-postası), /api/news/sources (Haber Kaynakları)",
    "rapor": "/api/reports, /api/reports/item, /api/reports/chatgpt, POST /api/reports/send|email/test|settings|password|generate",
    "ql-overview": "/api/quant", "ql-factors": "/api/quant (statlib gözlem)", "ql-opt": "/api/quant (tuning)",
    "ql-validate": "/api/quant (kapılar, olgunluk, backtest)", "ql-learn": "/api/quant (S11 kararları, kapı kararları)",
    "ql-registry": "/api/quant (sürümler, model kaydı)",
    "topbar": "/api/app, /api/health, /api/system, /api/risk/limits",
}


def main() -> int:
    from playwright.sync_api import sync_playwright
    from ui_e2e_lib import keep_fresh, scan, start_server
    from ui_fixture import build
    out = ROOT / "nmemobot" / "ui" / "ui_inventory.json"
    old = {}
    if out.exists():
        old = {i["id"]: i for i in json.loads(out.read_text(encoding="utf-8"))["items"]}
    with tempfile.TemporaryDirectory() as td:
        d = build(Path(td))
        stop = threading.Event()
        keep_fresh(d, stop)
        httpd, url = start_server(d)
        with sync_playwright() as p:
            b = p.chromium.launch(**({"executable_path": os.environ["NM_CHROME"]} if os.environ.get("NM_CHROME") else {}))
            pg = b.new_page(viewport={"width": 1360, "height": 900})
            pg.on("dialog", lambda dl: dl.dismiss())
            pg.goto(url)
            pg.wait_for_timeout(1500)
            items = scan(pg)
            b.close()
        httpd.shutdown()
        stop.set()
    rows = []
    for iid, v in sorted(items.items()):
        prev = old.get(iid, {})
        if prev.get("status") == "KALDIRILDI":
            continue
        rows.append({"id": iid, **v, "source": SOURCES.get(v["screen"]) if v["status"] == "GERÇEK" else None,
                     **({"note": prev["note"]} if prev.get("note") else {})})
    for iid, prev in old.items():                      # kullanıcı onaylı kaldırılanlar korunur
        if prev.get("status") == "KALDIRILDI":
            rows.append(prev)
    cnt = {}
    for r in rows:
        cnt[r["status"]] = cnt.get(r["status"], 0) + 1
    doc = {"meta": {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "rule": "UI-KURAL (25.12.2026): her öğe GERÇEK / BEKLİYOR(faz) / KALDIRILDI(onaylı); LIVE öncesi BEKLİYOR/ÖRNEK sıfır",
                    "counts": cnt, "prototype": "wolcady/Memobot ui-v2 @ fde4a57 ui/v2.html"},
           "items": rows}
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{out}: {cnt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
