#!/usr/bin/env python3
"""N8-04/N9-07: eski repodan taşınan dosyaların kaynak dökümü.

Depodaki "Kaynak: <repo> <yol> @ <commit>" satırlarını toplar ve registers/N_PORT_REGISTER.json'a yazar; eski repo
arşivden silinmeden önce neyin nereden geldiği tek yerden görülsün diye. Hiçbir dosyayı değiştirmez.
Kullanım: python tools/kaynak_dokumu.py [--kontrol]   (--kontrol: kayıt güncel mi, yazmaz; CI/test için)
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CIKTI = ROOT / "registers" / "N_PORT_REGISTER.json"
UZANTI = (".py", ".sh", ".bat", ".ps1", ".md", ".service", ".yaml", ".yml")
# Yol birden fazla kaynak dosya olabilir ("agent.py + policy.py (FIELDS)") ve satır sonuna taşabilir, bu yüzden
# @ işaretine kadar her şey alınır (re.S). Tür bazen parantezde "(TAŞI)", bazen düz metinde "kod YENİ" geçer:
# commit'ten sonraki kuyruk da okunur.
DESEN = re.compile(r"Kaynak:\s*(?P<repo>[\w.-]+/[\w.-]+)\s+(?P<yol>.+?)\s*@\s*(?P<commit>[0-9a-f]{7,40})"
                   r"(?P<kuyruk>.{0,220})", re.I | re.S)
TURLER = ("SADELEŞTİRİLDİ", "SADELESTIRILDI", "TAŞI", "TASI", "UYARLANDI", "UYARLAND", "HAZIR",
          "YENİ", "FİKİR", "FIKIR")


def tur_of(kuyruk: str) -> str:
    """Taşıma türü: SADELEŞTİRİLDİ (28.12'den sonrakiler), UYARLANDI, TAŞI (olduğu gibi), YENİ (fikir alındı,
    kod burada yazıldı), HAZIR (Nautilus'un kendi işi)."""
    u = (kuyruk or "").upper()
    if "FİKİR" in u or "FIKIR" in u:
        return "YENİ"                                  # "… fikri; kod YENİ": kod taşınmadı
    for t in TURLER:
        if t in u:
            return {"TASI": "TAŞI", "UYARLAND": "UYARLANDI", "FIKIR": "YENİ", "FİKİR": "YENİ",
                    "SADELESTIRILDI": "SADELEŞTİRİLDİ"}.get(t, t)
    return "BELİRSİZ"


def temiz(yol: str) -> str:
    return " ".join(yol.split())                       # satıra bölünmüş kaynak yolu tek satıra indir


def tara() -> dict:
    kayit: dict[str, dict] = {}
    for f in sorted(ROOT.rglob("*")):
        if not f.is_file() or f.suffix not in UZANTI or ".git/" in str(f.relative_to(ROOT)).replace("\\", "/"):
            continue
        try:
            metin = f.read_text(encoding="utf-8", errors="replace")[:4000]     # kaynak satırı dosyanın başındadır
        except OSError:
            continue
        m = DESEN.search(metin)                                                # ilk kaynak satırı geçerlidir
        if not m:
            continue
        rel = str(f.relative_to(ROOT)).replace("\\", "/")
        kuyruk = m["kuyruk"] or ""
        notu = re.match(r"\s*\(([^)]*)\)", kuyruk)
        kayit[rel] = {"repo": m["repo"], "kaynak_yol": temiz(m["yol"]), "commit": m["commit"],
                      "tur": tur_of(kuyruk), "not": (notu.group(1).strip() if notu else None) or None}
    return kayit


def main(argv: list[str]) -> int:
    kayit = tara()
    repos: dict[str, int] = {}
    commitler: dict[str, int] = {}
    for v in kayit.values():
        repos[v["repo"]] = repos.get(v["repo"], 0) + 1
        commitler[v["commit"]] = commitler.get(v["commit"], 0) + 1
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, timeout=10).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        head = None
    doc = {"amac": "N8-04/N9-07: eski repo arşivlenmeden önce taşınan dosyaların kaynak dökümü",
           "kural": "Eski repo yalnız okunur kaynaktır ve SİLİNMEZ; wolcady/Memobot-Hisse'ye dokunulmaz.",
           "uretim": "python tools/kaynak_dokumu.py (elle düzenlenmez)", "n_memobot_head": head,
           "ozet": {"dosya": len(kayit), "repolar": repos, "kaynak_commitler": commitler,
                    "turler": {t: sum(1 for v in kayit.values() if v["tur"] == t)
                               for t in sorted({v["tur"] for v in kayit.values()})}},
           "dosyalar": kayit}
    yeni = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
    if "--kontrol" in argv:
        eski = CIKTI.read_text(encoding="utf-8") if CIKTI.exists() else ""
        a, b = json.loads(eski or "{}").get("dosyalar"), doc["dosyalar"]
        if a != b:
            print(f"GÜNCEL DEĞİL: kayıtta {len(a or {})}, depoda {len(b)} dosya — python tools/kaynak_dokumu.py")
            return 1
        print(f"güncel: {len(b)} dosya")
        return 0
    CIKTI.write_text(yeni, encoding="utf-8")
    print(json.dumps(doc["ozet"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
