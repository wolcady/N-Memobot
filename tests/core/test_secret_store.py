import os

import pytest

from nmemobot.core.secret_store import SecretStore, SecretStoreError, mask_key, pick_backend


class FakeBackend:
    """Test için tersine çevrilebilir sahte şifreleme (ÖRNEK; gerçek saklama DPAPI)."""
    name = "FAKE"

    def encrypt(self, data: bytes, env: str) -> bytes:
        return b"F" + env.encode() + b"|" + bytes(x ^ 0x5A for x in data)

    def decrypt(self, data: bytes, env: str) -> bytes:
        head, body = data[1:].split(b"|", 1)
        if head.decode() != env:
            raise SecretStoreError("env uyuşmuyor")
        return bytes(x ^ 0x5A for x in body)


def store(tmp_path):
    return SecretStore(str(tmp_path / "secrets"), backend=FakeBackend(), reason=None)


def test_roundtrip_and_meta_has_no_secret(tmp_path):
    s = store(tmp_path)
    info = s.save("DEMO", "AKEY1234567890XYZ", "SUPERSECRET_VALUE_123")
    assert info["stored"] and info["masked_key"] == "AKEY…0XYZ"
    assert s.load("DEMO") == ("AKEY1234567890XYZ", "SUPERSECRET_VALUE_123")
    for name in os.listdir(tmp_path / "secrets"):
        content = (tmp_path / "secrets" / name).read_bytes()
        assert b"SUPERSECRET_VALUE_123" not in content


@pytest.mark.parametrize("env", ["LIVE", "TESTNET", "MAINNET"])
def test_only_demo_can_be_stored(tmp_path, env):
    with pytest.raises(SecretStoreError, match="yalnız DEMO"):
        store(tmp_path).save(env, "k" * 20, "s" * 20)


def test_delete(tmp_path):
    s = store(tmp_path)
    s.save("DEMO", "k" * 20, "s" * 20)
    assert s.delete("DEMO") is True
    assert s.load("DEMO") is None
    assert s.info("DEMO")["stored"] is False


def test_no_backend_means_no_disk_write(tmp_path):
    s = SecretStore(str(tmp_path / "secrets"), backend=None, reason="yok")
    assert not s.persistent
    with pytest.raises(SecretStoreError):
        s.save("DEMO", "k" * 20, "s" * 20)
    assert not (tmp_path / "secrets").exists()


def test_pick_backend_never_plaintext():
    b, reason = pick_backend(environ={}, platform="linux")
    assert b is None and "DPAPI" in reason


def test_mask_key():
    assert mask_key("short") == "…"
    assert mask_key("ABCDEFGHIJKL") == "ABCD…IJKL"


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="DPAPI yalnız Windows")
def test_real_dpapi_roundtrip(tmp_path):
    s = SecretStore(str(tmp_path / "secrets"))
    assert s.persistent and s.backend.name == "DPAPI"
    s.save("DEMO", "DPAPITESTKEY_ORNEK_01", "DPAPITESTSECRET_ORNEK_01")
    assert s.load("DEMO") == ("DPAPITESTKEY_ORNEK_01", "DPAPITESTSECRET_ORNEK_01")
    blob = (tmp_path / "secrets" / "demo.cred").read_bytes()
    assert b"DPAPITESTSECRET_ORNEK_01" not in blob
