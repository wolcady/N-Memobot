"""N6 UI-19: UI-V2 öğe taraması (Playwright).  Envanter üretimi (tools/ui_inventory.py) ve testler aynı kodu kullanır.

Öğe = ekran (nav) · panel başlığı · kart etiketi · buton · girdi.  Durum: '.nm-pending' içinde -> BEKLİYOR(faz),
değilse GERÇEK.  Etiketlerdeki sayılar atılır (aynı öğe veriye göre farklı yazı gösterebilir).
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

SCAN_JS = r"""(root) => {
  const sec = document.querySelector(root || 'section.scr.on'); if (!sec) return [];
  const norm = t => (t||'').replace(/\s+/g,' ').replace(/[+\-−]?\$?[0-9][0-9.,:%\/×x]*\s*/g,'#').replace(/#+/g,'#').trim().slice(0,70);
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
  const out = [];
  const pend = e => { const p = e.closest('.nm-pending'); if (p) return p.dataset.phase || '?';
    const m = ((e.querySelector && e.querySelector('.ktop') || e).textContent||'').match(/BEKLİYOR(?: · ([^\n]+))?/); return m ? ((m[1]||'ayrıntıda').trim().slice(0,40)) : null; };
  sec.querySelectorAll('.agentchip').forEach(e => { if (vis(e)) out.push({kind:'indicator', label:norm(e.textContent.split(' · ')[0]), phase:pend(e)}); });
  sec.querySelectorAll('h2, h3, h4, .sechead').forEach(e => { if (vis(e)) out.push({kind:'panel', label:norm(e.firstChild && e.firstChild.nodeType===3 ? e.firstChild.textContent : e.textContent), phase:pend(e)}); });
  sec.querySelectorAll('.card .lbl').forEach(e => { if (vis(e)) out.push({kind:'card', label:norm(e.firstChild ? e.firstChild.textContent : e.textContent), phase:pend(e)}); });
  sec.querySelectorAll('button, [role=button]').forEach(e => { if (!vis(e)) return;
    const lbl = e.classList.contains('knode') ? norm((e.querySelector('.ktitle')||e).textContent) : (norm(e.textContent) || norm(e.title) || '(simge)');
    out.push({kind:'button', label:lbl, phase:pend(e), disabled: !!e.disabled}); });
  sec.querySelectorAll('input, select, textarea').forEach(e => { if (vis(e)) out.push({kind:'input', label:norm(e.id || e.placeholder || e.name || (e.closest('label')||{}).textContent || e.type), phase:pend(e), disabled: !!e.disabled}); });
  return out;
}"""
TOPBAR = [("topbar", "button", "Set 1R"), ("topbar", "button", "Senkronize"), ("topbar", "button", "$"), ("topbar", "button", "R"),
          ("topbar", "button", "Ara"), ("topbar", "indicator", "Bot bağlantısı"), ("topbar", "indicator", "Bilgisayar kullanımı"),
          ("topbar", "button", "Tema")]


def start_server(data_dir: Path, port: int = 0):
    from nmemobot.api.api import Api
    from nmemobot.api.server import ThreadingHTTPServer, make_handler
    api = Api(data_dir, {"orders_enabled": True, "strategies_enabled": True, "strategies_allowed": ["S20_SUPERTREND"],
                         "klines_fetch": False})
    api.ensure_token()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(api, ("100.64.0.0/10",), True))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}/"


def keep_fresh(data_dir: Path, stop: threading.Event):
    import os
    def run():
        while not stop.wait(2):
            for f in (data_dir / "status").glob("*.json"):
                os.utime(f)
    threading.Thread(target=run, daemon=True).start()


def screens(page) -> list[str]:
    keys = page.eval_on_selector_all("#side nav a[data-go]", "els => els.map(e => e.dataset.go)")
    return list(dict.fromkeys(keys))


def goto(page, key: str, wait_ms: int = 700):
    page.evaluate(f"goNav('{key}')")
    page.wait_for_timeout(wait_ms)


# alt görünümler: (ekran, açan JS, taranacak kök, alt görünüm adı)
SUBVIEWS = [("ayarlar", f"ayarSection('{x}')", None, x) for x in ("protection", "connections", "backup", "appearance",
                                                                    "sistem", "killswitch")] + [
    ("strat-teknik", "openStratDetailReal('teknik','S20_SUPERTREND')", None, "detay"),
    ("islemler", "openTradeReal('P-0')", "#modal-trade", "işlem detayı"),
    ("backtest-dash", "openBtDetailReal('backtest_20261220T100000Z')", None, "sonuç detayı"),
    ("kontrol", "kontrolOpenNodeReal('bin-feed')", "#modal-knode", "düğüm detayı")]


def _add(items, k, sub, elems, phases):
    for e in elems:
        lab = f"{sub} › {e['label']}" if sub else e["label"]
        iid = f"{k}/{e['kind']}/{lab}"
        st = "BEKLİYOR" if e["phase"] else "GERÇEK"
        if e["phase"]:
            phases.add(e["phase"])
        items.setdefault(iid, {"screen": k, "kind": e["kind"], "label": lab, "status": st, "phase": e["phase"]})


def scan(page) -> dict:
    """{id: {screen, kind, label, status, phase}} — tüm ekranlar + alt görünümler."""
    items = {}
    for k in screens(page):
        goto(page, k)
        items[f"{k}/screen"] = {"screen": k, "kind": "screen", "label": k, "status": None, "phase": None}
        phases = set()
        _add(items, k, None, page.evaluate(SCAN_JS, None), phases)
        for sk, js, root, sub in SUBVIEWS:
            if sk != k:
                continue
            page.evaluate(js)
            page.wait_for_timeout(700)
            _add(items, k, sub, page.evaluate(SCAN_JS, root), phases)
            page.evaluate("document.querySelectorAll('.modal.show').forEach(m=>m.classList.remove('show'))")
            goto(page, k, 300)
        real = any(v["status"] == "GERÇEK" and v["screen"] == k for v in items.values() if v["kind"] != "screen")
        items[f"{k}/screen"].update(status="GERÇEK" if real else "BEKLİYOR", phase=None if real else ",".join(sorted(phases)) or None)
    for s, kind, lbl in TOPBAR:
        items[f"{s}/{kind}/{lbl}"] = {"screen": s, "kind": kind, "label": lbl, "status": "GERÇEK", "phase": None}
    return items


def norm_phase(p):
    return re.sub(r"\s+", " ", p or "").strip() or None
