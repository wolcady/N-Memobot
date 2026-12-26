"""Günlük yedeği (N0-07): data/logs + bekçi kayıtları -> paths.backup_dir/logs (H:\\BotBackup\\N-Memobot).

Yalnız kopyalar (silmez, taşımaz).  Hedefte aynı boyut + değiştirilme zamanı varsa atlar.
Açık (yazılmakta olan) dosya kopyalanamazsa atlanır ve raporlanır; bir sonraki turda tekrar denenir.
Anahtar deposu (data/secrets) YEDEKLENMEZ (DPAPI kullanıcıya/makineye bağlı; yedek işe yaramaz, risk taşır).
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from nmemobot.core.settings import Settings


def _files(settings: Settings):
    logs = settings.paths.log_dir
    if logs.exists():
        for p in sorted(logs.glob("*")):
            if p.is_file():
                yield p, Path("logs") / p.name
    for name in ("bekci.log", "bekci_state.json"):
        p = settings.paths.data_dir / name
        if p.is_file():
            yield p, Path(name)


def backup_logs(settings: Settings) -> dict:
    dest_root = settings.paths.backup_dir
    if dest_root is None:
        return {"status": "KAPALI", "reason": "paths.backup_dir ayarlı değil (config.local.yaml)"}
    if dest_root.anchor and not os.path.exists(dest_root.anchor):
        return {"status": "HEDEF_YOK", "reason": f"{dest_root.anchor} sürücüsü bağlı değil"}
    copied, skipped, failed = [], 0, []
    for src, rel in _files(settings):
        dst = dest_root / "logs" / rel
        try:
            st = src.stat()
            if dst.exists():
                dt = dst.stat()
                if dt.st_size == st.st_size and int(dt.st_mtime) == int(st.st_mtime):
                    skipped += 1
                    continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".tmp")
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
            copied.append(str(rel))
        except OSError as e:
            failed.append(f"{rel}: {type(e).__name__}")
    return {"status": "TAMAM" if not failed else "KISMEN", "dest": str(dest_root / "logs"),
            "copied": len(copied), "skipped": skipped, "failed": failed}
