"""Botun kendi açtığı pozisyonlar (yeniden başlatmada sahiplenme için).

Kaynak yalnız kendi işlem defterimiz (data/ledger/trades_YYYYMM.jsonl): giriş emri (entry_submitted.orders[0]) dolduysa
pozisyon bizimdir; aynı coinde position_closed gelince düşer.  Bellek/cache yok sayılır (Nautilus yeniden başlatmada
uzlaştırılan pozisyonu EXTERNAL'a yazar; bkz. node.py external_order_claims).  Tahmin yok: defterde olmayan bizim değil.
"""
from __future__ import annotations

import json
from pathlib import Path


def owned_positions(data_dir: str | Path, months: int = 2) -> dict[str, dict]:
    files = sorted((Path(data_dir) / "ledger").glob("trades_*.jsonl"))[-months:]
    entry_of: dict[str, dict] = {}                 # giriş emri kimliği -> {sym, src, side}
    own: dict[str, dict] = {}
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict):
                continue
            t = r.get("t")
            if t == "entry_submitted" and r.get("orders"):
                entry_of[str(r["orders"][0])] = {"sym": r.get("s"), "src": r.get("src"), "side": r.get("side")}
            elif t == "fill" and str(r.get("order")) in entry_of:
                e = entry_of[str(r["order"])]
                if e["sym"]:
                    own[e["sym"]] = {"src": e["src"], "side": e["side"], "opening": str(r["order"]), "at": r.get("at")}
            elif t == "position_closed":
                sym = r.get("sym") or str(r.get("s", "")).removesuffix("-PERP")
                own.pop(sym, None)
    return own
