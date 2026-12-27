"""Arayüz uçları aynı anda çağrıldığında boş yanıt dönmemeli (nautilus/Cython çift içe aktarma çakışması).

Hata: arayüz sunucusu her isteği ayrı iş parçacığında işliyor; ilk sayfa yüklemesinde /api/strategies ve
/api/modes nautilus'u AYNI ANDA ilk kez içe aktarınca "KeyError: '__reduce_cython__'" ya da içe aktarma
ölü kilidi oluşuyor, istek boş yanıtla düşüyordu (tarayıcıda ERR_EMPTY_RESPONSE, kart boş).
Düzeltme: api._lazy — nautilus'a dokunan tembel içe aktarmalar tek kapıdan geçer.

Nautilus bu süreçte zaten yüklü olabileceği için test TAZE bir süreçte koşar.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

KOD = r'''
import json, sys, threading, urllib.request
sys.path[:0] = [%(root)r, %(tests)r]
from pathlib import Path
from ui_fixture import build
from nmemobot.api.api import Api
from nmemobot.api.server import ThreadingHTTPServer, make_handler

d = build(Path(%(tmp)r))
api = Api(d, {"orders_enabled": True}); api.ensure_token()
srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(api, ("100.64.0.0/10",), True))
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

# nautilus'a dokunan uçlar + sayfanın ilk yüklemede çağırdıklarından birkaçı, hepsi aynı anda
yollar = ["/api/strategies", "/api/modes", "/api/strategies", "/api/modes", "/api/trailing",
          "/api/risk/policy", "/api/strategies", "/api/modes"]
sonuc = {}
def cek(i, yol):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{yol}", timeout=60) as r:
            sonuc[i] = (yol, r.status, len(r.read()))
    except Exception as e:                      # noqa: BLE001
        sonuc[i] = (yol, type(e).__name__, str(e)[:80])
ts = [threading.Thread(target=cek, args=(i, y)) for i, y in enumerate(yollar)]
for t in ts: t.start()
for t in ts: t.join(90)
srv.shutdown()
print(json.dumps(sonuc))
'''


def test_parallel_endpoints_do_not_break_on_first_import(tmp_path):
    kod = KOD % {"root": str(ROOT), "tests": str(ROOT / "tests"), "tmp": str(tmp_path)}
    p = subprocess.run([sys.executable, "-c", kod], capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr[-2000:]
    out = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
    assert len(out) == 8, out
    for yol, durum, boyut in out.values():
        assert durum == 200, f"{yol} -> {durum} {boyut}"
        assert boyut > 2, f"{yol} boş yanıt döndü"
    assert "__reduce_cython__" not in p.stderr and "DeadlockError" not in p.stderr


import json  # noqa: E402  (KOD içindeki json.dumps çıktısını okumak için)
