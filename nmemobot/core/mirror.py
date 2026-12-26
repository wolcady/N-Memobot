"""Durum aynası (WSL2 taşıması): Linux dosya sistemindeki küçük durum/kayıt dosyalarını Windows klasörüne kopyalar.

Neden: bot WSL2'ye taşındığında veri ext4'te durur (hız); Windows tarafındaki C:\\Bots\\N-Memobot\\data klasörü
yalnızca okuma aynası olur, böylece kullanıcı ve uzak oturum durumu görmeye devam eder.
Yalnız küçük dosyalar kopyalanır: günlükler, parquet katalog ve arşiv kopyalanmaz (yavaşlık ve boyut).
Değişmeyen dosya (boyut + mtime aynı) atlanır.  Hata hiçbir zaman botu durdurmaz; sayaçta raporlanır.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

SUBDIRS = ("status", "ledger", "metrics", "risk", "strategy", "reports", "news", "settings", "universe_archive")
FILES = ("bekci.log", "bekci_state.json")
MAX_BYTES = 4 * 1024 * 1024          # tek dosya üst sınırı (büyük günlük/katalog aynaya girmez)


def _copy(src: Path, dst: Path, stats: dict, state: dict | None, key: str) -> None:
    try:
        a = src.stat()
        if a.st_size > MAX_BYTES:
            stats["too_big"] += 1
            return
        # Atlama ölçütü nanosaniye hassasiyetinde: durum dosyaları aynı boyutta ve aynı saniye içinde değişebiliyor
        # (ör. feed.json).  Kuşkuda kopyalanır; asla atlanmaz.
        sig = (a.st_size, a.st_mtime_ns)
        if state is not None:
            if state.get(key) == sig and dst.exists():
                stats["same"] += 1
                return
        elif dst.exists():
            b = dst.stat()
            if (b.st_size, b.st_mtime_ns) == sig:
                stats["same"] += 1
                return
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_suffix(dst.suffix + ".tmp")
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
        if state is not None:
            state[key] = sig
        stats["copied"] += 1
        stats["bytes"] += a.st_size
    except OSError as e:
        stats["errors"].append(f"{src.name}: {type(e).__name__}")


def mirror_once(data_dir: str | Path, mirror_dir: str | Path, state: dict | None = None) -> dict:
    """Bir tur ayna.  state verilirse değişmeyen dosyalar onun üzerinden atlanır (hedef dosya sisteminin
    zaman damgası hassasiyetine güvenilmez).  Döner: {copied, same, too_big, bytes, errors}."""
    src_root, dst_root = Path(data_dir), Path(mirror_dir)
    stats = {"copied": 0, "same": 0, "too_big": 0, "bytes": 0, "errors": []}
    if not src_root.is_dir():
        stats["errors"].append("kaynak klasör yok")
        return stats
    for name in FILES:
        f = src_root / name
        if f.is_file():
            _copy(f, dst_root / name, stats, state, name)
    for sub in SUBDIRS:
        d = src_root / sub
        if not d.is_dir():
            continue
        for f in d.rglob("*"):
            if f.is_file():
                rel = f.relative_to(d)
                _copy(f, dst_root / sub / rel, stats, state, f"{sub}/{rel.as_posix()}")
    return stats
