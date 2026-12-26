"""N9-06: gizli bilgi taraması — gerçek anahtarı yakalar, meşru dizgeleri (sha256, commit kimliği) yakalamaz."""
from tools.tarama import scan_text


def test_catches_real_looking_key_and_assignment():
    key = "aB3" + "x9Y2z" * 12 + "q"          # 64 karakter, karışık harf-rakam
    assert len(key) == 64
    hits = scan_text("nmemobot/x.py", f'K = "{key}"\n')
    assert hits and "64 karakterlik" in hits[0]
    hits = scan_text("config/config.yaml", "  api_secret: Uq7vKpLm2Ns9Rt4Wx8Zy\n")   # tarama: ornek
    assert hits and "api_secret" in hits[0]
    assert scan_text("a.pem", "-----BEGIN RSA PRIVATE" + " KEY-----\n")


def test_ignores_hashes_placeholders_and_env_reads():
    assert not scan_text("x.txt", "sha256:" + "a1b2c3d4" * 8 + "\n")        # saf onaltılık: özet
    assert not scan_text("x.py", "COMMIT = '4513deb'\n")
    assert not scan_text("config/config.yaml", "  api_key: <buraya_yazma>\n")
    assert not scan_text("x.py", 'secret_key = os.environ.get("BINANCE_DEMO_API_SECRET")\n')
    assert not scan_text("tests/test_x.py", 'K = "aB3' + "x9Y2z" * 12 + 'q"\n')   # test verisi hariç


def test_allow_marker_skips_sample_lines():
    assert not scan_text("x.yaml", "api_secret: Uq7vKpLm2Ns9Rt4Wx8Zy   # tarama: ornek\n")


def test_repo_itself_is_clean():
    from pathlib import Path

    from tools.tarama import scan
    assert scan(Path(".")) == []
