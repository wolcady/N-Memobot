import copy
import os

import yaml

from nmemobot.core.backup import backup_logs
from nmemobot.core.settings import DEFAULT_CONFIG, deep_merge, parse_settings

BASE = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))


def settings(tmp_path, backup):
    return parse_settings(deep_merge(copy.deepcopy(BASE), {"paths": {"backup_dir": backup}}), root=tmp_path)


def test_disabled_without_backup_dir(tmp_path):
    assert backup_logs(settings(tmp_path, None))["status"] == "KAPALI"


def test_copies_logs_skips_unchanged_never_secrets(tmp_path):
    s = settings(tmp_path, str(tmp_path / "yedek"))
    s.paths.log_dir.mkdir(parents=True)
    (s.paths.log_dir / "nmemobot_1.log").write_text("satır\n", encoding="utf-8")
    (s.paths.data_dir / "bekci.log").write_text("b\n", encoding="utf-8")
    s.paths.secrets_dir.mkdir(parents=True)
    (s.paths.secrets_dir / "demo.cred").write_bytes(b"x")
    r = backup_logs(s)
    assert r["status"] == "TAMAM" and r["copied"] == 2
    assert (tmp_path / "yedek" / "logs" / "logs" / "nmemobot_1.log").read_text(encoding="utf-8") == "satır\n"
    assert not any("cred" in f for _, _, fs in os.walk(tmp_path / "yedek") for f in fs)
    r2 = backup_logs(s)
    assert r2["copied"] == 0 and r2["skipped"] == 2
