# Kaynak: wolcady/Memobot reports/diagnostic.py @ 4513deb (SADELEŞTİRİLDİ; "arındırılmış tanı paketi, otomatik
# gönderilmez, ölçülmüş bulgu ile hipotez ayrı, eksik değer tahmin edilmez" kuralları aynı. Eski sürüm kendi
# telemetri anlık görüntüsünü ve 10/25/50/75/100 yük senaryolarını taşıyordu; N-Memobot'ta ölçümler N1/N8
# raporlarında olduğu için burada yeniden ölçüm yapılmaz, var olan raporlar toplanır.)
"""Tanı paketi: bir sorunu incelemeye götürmek için gereken her şeyi tek, arındırılmış metinde toplar.

Kullanıcı kopyalar ya da indirir; HİÇBİR YERE otomatik gönderilmez. Paket, bot çalışırken elle komut çalıştırma
ihtiyacını kaldırmak içindir (dün gece "şu komutu çalıştır, çıktıyı at" döngüsü).

SALT OKUMA ve YENİDEN ÖLÇÜM YOK: N1 veri kabulü, N8 kabul ölçütleri, bekçi olayları, son hatalar, koruma gecikmesi,
sürüm bilgisi ve ayar özetleri zaten üretilmiş kayıtlardan okunur. Eksik olan tahmin EDİLMEZ: "ölçülmedi" yazar ve
`eksikler` listesine girer; sıfır varsayılmaz.

Gizli bilgi paketin içine GİRMEZ: her alan `redact` süzgecinden geçer (api anahtarı, token, parola, imza, çerez).
Anahtar dosyalarının kendisi hiç okunmaz; yalnız "var/yok" bilgisi yazılır.
"""
from __future__ import annotations

import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

from nmemobot.reports.redact import redact

from nmemobot.core.jsonio import oku_nesne

OLCULMEDI = "ölçülmedi"
SON_HATA = 25
HATA_OLAYLARI = ("order_rejected", "order_denied", "unprotected_close", "unprotected_close_gaveup",
                 "external_position", "stop_update_failed",
                 "manual_error", "news_gate_error", "strategy_msg_error", "limits_error", "venue_price_block")


def _json(f: Path):
    try:
        return oku_nesne(f)
    except (OSError, ValueError):
        return None


def _son_rapor(d: Path, onek: str) -> dict | None:
    """reports/ altındaki en yeni <onek>*.json."""
    try:
        fs = sorted((d / "reports").glob(f"{onek}*.json"))
    except OSError:
        return None
    return _json(fs[-1]) if fs else None


def topla(data_dir, saat: int = 24) -> dict:
    """Tanı paketi. `saat`: son hataların ve olayların penceresi."""
    d = Path(data_dir)
    simdi = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
    t0 = simdi - saat * 3_600_000
    eksikler: list[str] = []

    def _al(ad: str, v):
        if v is None:
            eksikler.append(ad)
            return OLCULMEDI
        return v

    hatalar: list[dict] = []
    ld = d / "ledger"
    for f in sorted(ld.glob("trades_*.jsonl"))[-3:] if ld.exists() else []:
        try:
            for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if not any(f'"{t}"' in ln for t in HATA_OLAYLARI):
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if r.get("t") in HATA_OLAYLARI:
                    hatalar.append(r)
        except OSError:
            continue
    hatalar = hatalar[-SON_HATA:]

    bekci = _json(d / "bekci_state.json") or {}
    try:
        from nmemobot.reports.protection_latency import olc
        gec = olc(d, gun=max(1, saat // 24))
    except Exception:                                   # noqa: BLE001
        gec = None

    anahtar_var = {}
    for ad, yol in (("env", Path.home() / ".config" / "nmemobot" / "env"),
                    ("config.local.yaml", d.parent / "config.local.yaml")):
        try:
            anahtar_var[ad] = yol.exists()              # DOSYA OKUNMAZ: yalnız var/yok
        except OSError:
            anahtar_var[ad] = None

    paket = {
        "sema": "tani_paketi-1",
        "uretim_utc": datetime.now(tz=timezone.utc).isoformat(timespec="seconds"),
        "pencere_saat": saat,
        "not": "SALT OKUMA · hiçbir yere otomatik gönderilmez · gizli bilgiler arındırıldı · yeniden ölçüm yapılmadı",
        "surum": {"python": sys.version.split()[0], "platform": platform.platform(),
                  "nautilus": _nautilus_surum()},
        "n1_veri_kabulu": _al("N1 raporu", _son_rapor(d, "N1_rapor")),
        "n8_kabul": _al("N8 raporu", _son_rapor(d, "n8_rapor")),
        "bekci": {"olaylar": [{k: e.get(k) for k in ("kind", "at_ms", "code", "reason")}
                              for e in (bekci.get("events") or [])][-10:],
                  "son_guncelleme": bekci.get("updated_at_ms")} if bekci else _al("bekçi durumu", None),
        "koruma_gecikmesi": _al("koruma gecikmesi", gec),
        "son_hatalar": {"pencere_ici": sum(1 for h in hatalar if (h.get("at_ms") or 0) >= t0),
                        "toplam_okunan": len(hatalar),
                        "kayitlar": [{k: h.get(k) for k in ("t", "at", "at_ms", "s", "why", "reason", "code")}
                                     for h in hatalar]},
        "anahtar_dosyasi_var": anahtar_var,
        "eksikler": eksikler,
        "eksik_notu": "yukarıda 'ölçülmedi' yazan alanlar hesaplanmadı; sıfır ya da başarı sayılmamalıdır",
        "hipotez_notu": "bu paket ÖLÇÜLMÜŞ bulguları taşır; sebep yorumu paketin içinde değildir",
    }
    return redact(paket)


def _nautilus_surum() -> str:
    try:
        import nautilus_trader
        return str(getattr(nautilus_trader, "__version__", "bilinmiyor"))
    except ImportError:
        return "yüklü değil"


def metin(paket: dict) -> str:
    """İncelemeye yapıştırılabilir düz metin (JSON gömülü): kullanıcı kopyalar."""
    bas = [f"# N-Memobot tanı paketi · {paket.get('uretim_utc')} · son {paket.get('pencere_saat')} saat",
           f"# {paket.get('not')}"]
    if paket.get("eksikler"):
        bas.append(f"# ÖLÇÜLMEDİ: {', '.join(paket['eksikler'])}")
    return "\n".join(bas) + "\n\n" + json.dumps(paket, ensure_ascii=False, indent=1, default=str)
