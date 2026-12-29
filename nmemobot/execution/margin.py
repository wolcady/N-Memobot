"""Marjin türü + kaldıraç hizalama (eski botun auto_align davranışı, TAŞI: binance_link/testnet_exec.py
_align/symbol_blockers @ Memobot-Kripto yerel kopya).  Girişten hemen önce, yalnız o coinde pozisyon yokken:
GET /fapi/v1/symbolConfig -> farklıysa POST /fapi/v1/marginType (-4046 = zaten öyle) + POST /fapi/v1/leverage.
Hizalanamazsa giriş yapılmaz (yanlış marjin türüyle işlem açılmaz).  Yalnız DEMO."""
from __future__ import annotations

from nmemobot.data.binance_rest import OLAY_DONGUSU_MAX_BEKLE_S as MARGIN_MAX_BEKLE_S

ALIAS = {"CROSS": "CROSSED"}


def norm_mt(mt) -> str | None:
    return ALIAS.get(str(mt).upper(), str(mt).upper()) if mt else None


def align_symbol(rest, key: str, sec: str, symbol: str, want_mt: str, want_lev: int) -> tuple[bool, list[str]]:
    from nmemobot.data.binance_rest import RestError
    want_mt = norm_mt(want_mt)
    notes: list[str] = []
    cur_mt = cur_lev = None
    try:
        rows = rest.get_signed("/fapi/v1/symbolConfig", key, sec, {"symbol": symbol},
                               max_bekle=MARGIN_MAX_BEKLE_S)
        row = next((r for r in (rows or []) if r.get("symbol") == symbol), None)
        if row:
            cur_mt, cur_lev = norm_mt(row.get("marginType")), int(float(row.get("leverage") or 0)) or None
    except RestError as e:
        notes.append(f"symbolConfig okunamadı: {e}")
    ok = True
    if cur_mt != want_mt:
        try:
            rest.get_signed("/fapi/v1/marginType", key, sec, {"symbol": symbol, "marginType": want_mt},
                            method="POST", max_bekle=MARGIN_MAX_BEKLE_S)
            notes.append(f"marjin türü {cur_mt or '?'} -> {want_mt}")
        except RestError as e:
            if e.code == -4046:
                notes.append(f"marjin türü zaten {want_mt}")
            else:
                ok = False
                notes.append(f"marjin türü değiştirilemedi: {e}")
    if cur_lev != int(want_lev):
        try:
            rest.get_signed("/fapi/v1/leverage", key, sec, {"symbol": symbol, "leverage": int(want_lev)},
                            method="POST", max_bekle=MARGIN_MAX_BEKLE_S)
            notes.append(f"kaldıraç {cur_lev or '?'} -> {int(want_lev)}x")
        except RestError as e:
            ok = False
            notes.append(f"kaldıraç değiştirilemedi: {e}")
    if ok and not notes:
        notes.append(f"zaten {want_mt} {int(want_lev)}x")
    return ok, notes
