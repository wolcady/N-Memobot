"""WSL2 durum aynası: küçük durum dosyaları Windows klasörüne kopyalanır, büyükler ve günlükler kopyalanmaz."""
from nmemobot.core.mirror import MAX_BYTES, mirror_once


def _mk(root):
    (root / "status").mkdir(parents=True)
    (root / "logs").mkdir()
    (root / "ledger").mkdir()
    (root / "status" / "feed.json").write_text('{"a": 1}', encoding="utf-8")
    (root / "ledger" / "trades_202612.jsonl").write_text("{}\n", encoding="utf-8")
    (root / "bekci.log").write_text("satır\n", encoding="utf-8")
    (root / "logs" / "nmemobot.log").write_text("x" * 100, encoding="utf-8")
    (root / "status" / "buyuk.bin").write_bytes(b"0" * (MAX_BYTES + 1))


def test_mirror_copies_small_state_only(tmp_path):
    src, dst = tmp_path / "data", tmp_path / "ayna"
    _mk(src)
    st = mirror_once(src, dst)
    assert st["copied"] == 3 and st["too_big"] == 1 and not st["errors"]
    assert (dst / "status" / "feed.json").read_text(encoding="utf-8") == '{"a": 1}'
    assert (dst / "ledger" / "trades_202612.jsonl").is_file() and (dst / "bekci.log").is_file()
    assert not (dst / "logs").exists() and not (dst / "status" / "buyuk.bin").exists()


def test_mirror_skips_unchanged_and_updates_changed(tmp_path):
    src, dst = tmp_path / "data", tmp_path / "ayna"
    _mk(src)
    seen: dict = {}
    mirror_once(src, dst, seen)
    st = mirror_once(src, dst, seen)
    assert st["copied"] == 0 and st["same"] == 3
    (src / "status" / "feed.json").write_text('{"a": 2}', encoding="utf-8")      # aynı boyut, aynı saniye
    st = mirror_once(src, dst, seen)
    assert st["copied"] == 1 and (dst / "status" / "feed.json").read_text(encoding="utf-8") == '{"a": 2}'


def test_mirror_missing_source_is_reported_not_raised(tmp_path):
    st = mirror_once(tmp_path / "yok", tmp_path / "ayna")
    assert st["errors"] and st["copied"] == 0
