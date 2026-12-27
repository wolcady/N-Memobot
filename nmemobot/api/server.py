"""N6 UI-01/10: UI-V2 HTTP sunucusu (stdlib, ayrı süreç).  '/' = UI-V2, '/api/*' = nmemobot.api.api.

Güvenlik: istekler yalnız bu bilgisayardan (127.0.0.1/::1) ya da Tailscale ağından (ui.remote_networks) kabul
edilir; diğerleri 403.  POST yalnız application/json (başka sitenin formu tetikleyemez) ve Origin varsa aynı host.
Anahtar/token hiçbir yanıtta yok.  Bot döngüsüne dokunmaz: yalnız dosya okur/yazar.
"""
from __future__ import annotations

import ipaddress
import json
import socket
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from nmemobot.api.api import Api

STATIC = Path(__file__).resolve().parents[2] / "ui"          # N9: ön yüz repo kökünde ui/
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/v2": ("index.html", "text/html; charset=utf-8"),
         "/index.html": ("index.html", "text/html; charset=utf-8"),
         "/nm_bridge.js": ("nm_bridge.js", "application/javascript; charset=utf-8"),
         "/vendor/plotly.min.js": ("vendor/plotly.min.js", "application/javascript; charset=utf-8"),
         "/favicon.svg": ("favicon.svg", "image/svg+xml")}
MAX_BODY = 256 * 1024


class PortBusy(RuntimeError):
    pass


def port_in_use(host: str, port: int) -> bool:
    """Port dinleniyor mu (hisse botu ya da eski UI açık olabilir)."""
    h = "127.0.0.1" if host in ("0.0.0.0", "") else ("::1" if host == "::" else host)
    try:
        with socket.create_connection((h, port), timeout=0.5):
            return True
    except OSError:
        return False


def make_handler(api: Api, networks: tuple, allow_remote_writes: bool):
    nets = [ipaddress.ip_network(n) for n in networks]

    class H(BaseHTTPRequestHandler):
        server_version = "N-Memobot-UI/1"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *a):          # sessiz: erişim günlüğü yok (kayıt data/ui/audit.jsonl'da)
            pass

        def _who(self):
            ip = ipaddress.ip_address(self.client_address[0].split("%")[0])
            if getattr(ip, "ipv4_mapped", None):
                ip = ip.ipv4_mapped
            local = ip.is_loopback
            remote = (not local) and any(ip in n for n in nets)
            return local, remote

        def _send(self, code: int, obj=None, raw: bytes | None = None, ctype="application/json; charset=utf-8"):
            data = raw if raw is not None else json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)

        def _route(self, method: str):
            local, remote = self._who()
            if not (local or remote):
                return self._send(403, {"error": "yalnız bu bilgisayar ve Tailscale ağı"})
            u = urllib.parse.urlsplit(self.path)
            path = u.path.rstrip("/") or "/"
            if method == "GET" and path in FILES:
                name, ctype = FILES[path]
                try:
                    return self._send(200, raw=(STATIC / name).read_bytes(), ctype=ctype)
                except OSError:
                    return self._send(404, {"error": "dosya yok"})
            if not path.startswith("/api/"):
                return self._send(404, {"error": "yok"})
            q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
            body = None
            if method == "POST":
                if "application/json" not in (self.headers.get("Content-Type") or ""):
                    return self._send(415, {"error": "yalnız application/json"})
                origin = self.headers.get("Origin")
                if origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
                    return self._send(403, {"error": "başka kaynaktan istek reddedildi"})
                n = int(self.headers.get("Content-Length") or 0)
                if n > MAX_BODY:
                    return self._send(413, {"error": "gövde çok büyük"})
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    return self._send(400, {"error": "geçersiz JSON"})
                if not isinstance(body, dict):
                    return self._send(400, {"error": "JSON nesnesi bekleniyor"})
            code, obj = api.handle(method, path, q, body, local, remote and allow_remote_writes)
            return self._send(code, obj)

        def do_GET(self):  # noqa: N802
            self._route("GET")

        def do_POST(self):  # noqa: N802
            self._route("POST")

    return H


def cfg_from_settings(s) -> dict:
    md = s.market_data
    streams = int(md.quote_ticks) + int(md.trade_ticks) + int(md.mark_prices) + int(md.order_book) + len(md.timeframes_min)
    return {"orders_enabled": s.orders_enabled, "strategies_enabled": s.execution.strategies_enabled,
            "strategies_allowed": list(s.execution.strategies_allowed), "core_symbols": list(s.binance.symbols),
            "data_environment": s.binance.data_environment, "exec_environment": s.binance.exec_environment,
            "shards": md.shards, "streams_per_symbol": streams, "secrets_dir": str(s.paths.secrets_dir),
            "archive_dir": str(s.paths.archive_dir) if s.paths.archive_dir else None,
            "backup_dir": str(s.paths.backup_dir) if s.paths.backup_dir else None, "log_dir": str(s.paths.log_dir),
            "repo_root": str(Path(__file__).resolve().parents[2]), "python": sys.executable}


def serve(api: Api, host: str, port: int, networks: tuple, allow_remote_writes: bool = True, ready=None):
    if port_in_use(host, port):
        raise PortBusy(f"port {port} dolu (hisse botu / eski UI açık olabilir): config.local.yaml'da ui.port değiştirin")
    httpd = ThreadingHTTPServer((host, port), make_handler(api, networks, allow_remote_writes))
    httpd.daemon_threads = True
    if ready:
        ready(httpd)
    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        httpd.server_close()


def main_from_settings(s) -> int:
    try:
        import psutil
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 10)
    except Exception:  # noqa: BLE001
        pass
    api = Api(s.paths.data_dir, cfg_from_settings(s))
    tok = api.ensure_token()
    print(f"N-Memobot UI: http://{s.ui.host}:{s.ui.port}/  (durdurma anahtarı dosyası: {tok})")
    print(f"Uzak erişim: {'Tailscale ağı ' + ', '.join(s.ui.remote_networks) if s.ui.host not in ('127.0.0.1', '::1') else 'kapalı (host 127.0.0.1)'}"
          f" · uzaktan yazma {'açık' if s.ui.allow_remote_writes else 'kapalı'}")
    import threading

    def cloud_loop():                                   # N5-04: bulut sonuçlarını 30 dk'da bir çek (açıksa)
        import time as _t
        while True:
            try:
                cs = api.cloud()
                if cs.due() and not cs.busy:
                    cs.sync_once()
            except Exception:  # noqa: BLE001 - durum dosyasında görünür
                pass
            _t.sleep(60)
    threading.Thread(target=cloud_loop, name="bulut-senkron", daemon=True).start()

    def stat_loop():                                    # RES: açık istatistik modelleri her 15m kapanışında (gözlem)
        import time as _t
        while True:
            try:
                ob = api.stat_observer()
                if ob.due():
                    ob.run_once()
                    ob.last_bar = (int(_t.time() * 1000) // 900_000) * 900_000
            except Exception as e:  # noqa: BLE001 - durum ekranda (observe_error)
                try:
                    api.stat_observer().last_error = f"{type(e).__name__}: {e}"[:200]
                except Exception:  # noqa: BLE001
                    pass
            _t.sleep(20)
    threading.Thread(target=stat_loop, name="istatistik-gozlem", daemon=True).start()

    def risk_shadow_loop():                             # RISK gölge ölçümleri: açıksa her 15m kapanışında (karara etkisi yok)
        import time as _t
        while True:
            try:
                rs = api.risk_shadow_runner()
                if rs.due():
                    rs.run_once()
                    rs.last_bar = (int(_t.time() * 1000) // 900_000) * 900_000
            except Exception as e:  # noqa: BLE001 - durum ekranda (error)
                try:
                    api.risk_shadow_runner().last_error = f"{type(e).__name__}: {e}"[:200]
                except Exception:  # noqa: BLE001
                    pass
            _t.sleep(20)
    threading.Thread(target=risk_shadow_loop, name="risk-golge", daemon=True).start()
    try:
        serve(api, s.ui.host, s.ui.port, s.ui.remote_networks, s.ui.allow_remote_writes)
    except PortBusy as e:
        print(f"[HATA] {e}")
        return 2
    except KeyboardInterrupt:
        pass
    return 0

