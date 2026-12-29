"""Risk limitleri: kullanıcının arayüzden ayarladığı profil + yapılandırma varsayılanları.

Kaynak: wolcady/Memobot risk_agent/manager.py (LIMIT_FIELDS, profil dosyası, geçmiş) + data_agent/config.py risk
varsayılanları @ 4513deb (TAŞI).  Dosya: data/settings/risk_limits.json, şema 2:
  {"schema": 2, "profiles": {"BINANCE_DEMO": {"limits": {...}, "version", "by", "updated_at_ms", "history": [...]}}}
Eski botun dosyasıyla aynı biçim: ilk açılışta config risk.import_from yolundaki dosya (eski bot) aynen aktarılır.

Kurallar (kullanıcı 25.12.2026): limitleri yalnız kullanıcı değiştirir (UI / 'limit' komutu), yukarı ya da aşağı;
her değişiklik yön (INCREASE/DECREASE) ile geçmişe yazılır.  Bot / strateji değiştiremez.  Bozuk dosya: yeni giriş yok.
Bir limiti değiştirmek bugünkü sayacı ya da tetiklenmiş kilidi SIFIRLAMAZ.
"""
from __future__ import annotations

import copy
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

PROFILE = "BINANCE_DEMO"

# alan: (etiket, tür, en az, en çok) — eski arayüzün aralıkları
FIELDS = {
    "risk_per_trade_pct": ("İşlem başı azami risk (% özsermaye)", float, 0.01, 2.0),
    "max_margin_per_trade_usdt": ("İşlem başı azami teminat (USDT, 0 = kapalı)", float, 0.0, 1_000_000.0),
    "leverage": ("Kaldıraç (x, izole)", int, 1, 20),
    "daily_loss_limit_pct": ("Günlük zarar limiti (% gün başı özsermaye)", float, 0.1, 10.0),
    "total_reserved_risk_pct": ("Toplam ayrılmış risk limiti (% özsermaye)", float, 0.05, 5.0),
    "max_gross_notional_x_equity": ("Brüt nominal maruziyet limiti (× özsermaye)", float, 0.1, 5.0),
    "max_positions": ("Maksimum eşzamanlı açık pozisyon", int, 1, 50),
    "drawdown_lock_pct": ("Düşüş kilidi eşiği (% zirveden)", float, 0.5, 50.0),
}

# eski bot data_agent/config.py risk varsayılanları (kullanıcı profili bunların üstüne yazılır)
DEFAULTS = {
    "risk_per_trade_pct": 0.25, "total_reserved_risk_pct": 0.50, "max_positions": 2,
    "max_gross_notional_x_equity": 1.0, "leverage": 3, "max_margin_per_trade_usdt": 0.0,
    "daily_loss_limit_pct": 1.50, "drawdown_lock_pct": 6.0,
}
REDUCED = {"enter_drawdown_pct": 3.0, "exit_drawdown_pct": 2.0, "risk_per_trade_pct": 0.125,
           "total_reserved_risk_pct": 0.25}


class LimitsError(ValueError):
    pass


def validate(lim: dict) -> list[str]:
    p = []
    for k, (label, typ, lo, hi) in FIELDS.items():
        v = lim.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            p.append(f"{k} sayı olmalı ({label})")
            continue
        if typ is int and int(v) != v:
            p.append(f"{k} tam sayı olmalı")
        if not lo <= v <= hi:
            p.append(f"{k} {lo}..{hi} aralığında olmalı (gelen {v})")
    if not p and lim["risk_per_trade_pct"] > lim["total_reserved_risk_pct"]:
        p.append("işlem başı risk toplam ayrılmış riski aşamaz")
    if not p and REDUCED["enter_drawdown_pct"] >= lim["drawdown_lock_pct"]:
        p.append("azaltılmış risk modu düşüş kilidinden önce başlamalı (drawdown_lock_pct > 3)")
    return p


def read_profiles(path: Path) -> dict:
    """29.12.2026: ``json.loads`` doğrudan çağrılıyordu.  Dosya nesne değilse (``[1,2]``) ``d.get`` satırı
    ``AttributeError`` atıyordu ve ÇAĞIRANLARIN HİÇBİRİ onu yakalamıyordu — ``effective`` ``(ValueError,
    OSError)``, ``_user_leverage`` yalnız ``LimitsError``.  Sonuç: bozuk bir risk_limits.json ile bot
    açılışta düşüyor (bekçi yeniden başlatıyor, aynı dosyayı okuyor: kurtulamayacağı döngü) ve kontrol
    döngüsünde ``limits_error`` yazılmadığı için "bozuk ayar = yeni giriş durur" kuralı devre dışı
    kalıyordu.  ``oku_nesne`` biçim hatasını ``ValueError`` olarak verir; aşağıdaki akış değişmez."""
    d = oku_nesne(path, ad="risk_limits.json")
    if d.get("schema") != 2 or not isinstance(d.get("profiles"), dict):
        raise LimitsError("risk_limits.json şema 2 değil")
    return d


def effective(path: Path) -> tuple[dict, dict]:
    """Döner: (etkin limitler, bilgi).  Dosya yoksa varsayılanlar; bozuksa LimitsError (sessiz varsayılana dönüş yok)."""
    lim = dict(DEFAULTS)
    info = {"source": "varsayılan", "version": 0}
    if path.exists():
        try:
            d = read_profiles(path)
        except (ValueError, OSError) as e:
            raise LimitsError(f"risk_limits.json okunamadı: {e}") from e
        prof = d["profiles"].get(PROFILE) or {}
        unknown = set(prof.get("limits", {})) - set(FIELDS)
        if unknown:
            raise LimitsError(f"bilinmeyen limit: {sorted(unknown)}")
        lim.update(prof.get("limits", {}))
        info = {"source": str(path), "version": prof.get("version", 0), "by": prof.get("by"),
                "updated_at_ms": prof.get("updated_at_ms")}
    probs = validate(lim)
    if probs:
        raise LimitsError("; ".join(probs))
    lim["leverage"] = int(lim["leverage"])
    lim["max_positions"] = int(lim["max_positions"])
    return lim, info


def set_limits(path: Path, changes: dict, by: str, note: str = "") -> dict:
    """Kullanıcı değişikliği: doğrula, geçmişe yön ile yaz, atomik kaydet.  Döner: yeni etkin limitler."""
    unknown = set(changes) - set(FIELDS)
    if unknown:
        raise LimitsError(f"bilinmeyen limit: {sorted(unknown)}")
    cur, _ = effective(path)
    new = dict(cur)
    for k, v in changes.items():
        typ = FIELDS[k][1]
        new[k] = typ(float(v)) if typ is int else float(v)
    probs = validate(new)
    if probs:
        raise LimitsError("; ".join(probs))
    d = read_profiles(path) if path.exists() else {"schema": 2, "profiles": {}}
    prof = d["profiles"].setdefault(PROFILE, {"limits": {}, "version": 0, "history": []})
    now = int(time.time() * 1000)
    ch = [{"field": k, "label": FIELDS[k][0], "old": cur[k], "new": new[k],
           "direction": "INCREASE" if new[k] > cur[k] else "DECREASE"} for k in changes if new[k] != cur[k]]
    if not ch:
        return cur
    prof["limits"].update({c["field"]: c["new"] for c in ch})
    prof["version"] = int(prof.get("version", 0)) + 1
    prof["by"], prof["updated_at_ms"] = by, now
    prof.setdefault("history", []).append({"at_ms": now, "at_utc": datetime.now(timezone.utc).isoformat(),
                                           "by": by, "env": PROFILE, "changes": ch, "note": note})
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return effective(path)[0]


def import_legacy(path: Path, legacy: str | None) -> str | None:
    """İlk açılış: eski botun risk_limits.json'u (kullanıcının kayıtlı ayarları) aynen aktarılır.  Var olan dosyanın
    üstüne yazılmaz.  Döner: aktarılan yol ya da None."""
    if path.exists() or not legacy:
        return None
    src = Path(legacy)
    if not src.exists():
        return None
    read_profiles(src)                      # biçim doğrulaması: bozuksa aktarılmaz
    path.parent.mkdir(parents=True, exist_ok=True)
    d = oku_nesne(src, ad="risk_limits.json (eski bot)")
    prof = d["profiles"].get(PROFILE)
    if prof is not None:
        prof = copy.deepcopy(prof)
        prof.setdefault("history", []).append({"at_ms": int(time.time() * 1000),
                                               "at_utc": datetime.now(timezone.utc).isoformat(),
                                               "by": "N-Memobot aktarımı", "env": PROFILE, "changes": [],
                                               "note": f"eski bottan aynen aktarıldı: {src}"})
        d["profiles"][PROFILE] = prof
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return str(src)
