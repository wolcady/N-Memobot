"""N9-06: depoda gizli bilgi ve büyük dosya taraması (CI kapısı; dış servis ya da ek bağımlılık yok).

Kural: API anahtarı/parola repoya hiç girmez.  Bu tarayıcı git'in izlediği dosyalara bakar ve şunları arar:
  * Binance anahtar/gizli anahtar biçimi: 64 karakterlik KARIŞIK harf-rakam dizisi (saf onaltılık dizgeler
    -- sha256 özetleri, commit kimlikleri -- elenir; kilit dosyaları ve testler hariç tutulur),
  * doldurulmuş anahtar atamaları: BINANCE_..._KEY=<değer>, api_secret: "<değer>", token=<değer>,
  * özel anahtar blokları (BEGIN ... PRIVATE KEY),
  * boyutu sınırı aşan dosyalar (depo şişmesi; veri ve katalog repoya girmez).
Örnek/şablon satırları `# tarama: ornek` işaretiyle atlanır (gerçek anahtar için asla kullanılmaz).
Çıktı: bulgular satır satır; bulgu varsa çıkış kodu 1.  Yol/satır verir, değerin kendisini YAZMAZ.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

MAX_FILE_BYTES = 5 * 1024 * 1024
SKIP_SUFFIX = (".lock", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".parquet", ".zip", ".whl", ".woff2")
SKIP_PARTS = (".git", "node_modules", "data", "__pycache__")
KEYISH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]{64}(?![A-Za-z0-9])")
ASSIGN = re.compile(
    r"""(?ix)
    (api[_-]?key|api[_-]?secret|secret[_-]?key|access[_-]?token|password|passwd|BINANCE_[A-Z_]*KEY)
    \s*[:=]\s*["']?([A-Za-z0-9/+_\-]{16,})["']?""")
PRIVKEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
ALLOW = "tarama: ornek"          # bu işareti taşıyan satır atlanır (test/şablon örnekleri)
PLACEHOLDER = re.compile(r"(?i)^(x{3,}|y{3,}|<.*>|\$\{.*\}|changeme|ornek|example|test|sahte|placeholder|none|null|)$")


def tracked_files(root: Path) -> list[Path]:
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, text=True, check=True)
    return [root / p for p in out.stdout.split("\0") if p]


def _mixed(tok: str) -> bool:
    """Karışık harf-rakam (Binance anahtar biçimi).  Saf onaltılık ya da tek kasa dizgeler elenir."""
    if re.fullmatch(r"[0-9a-f]+|[0-9A-F]+", tok):
        return False
    return any(c.isdigit() for c in tok) and any(c.islower() for c in tok) and any(c.isupper() for c in tok)


def scan_text(path: str, text: str) -> list[str]:
    hits = []
    is_test = "tests/" in path.replace("\\", "/") or path.endswith("tarama.py")
    for i, line in enumerate(text.splitlines(), 1):
        if ALLOW in line:
            continue
        if PRIVKEY.search(line):
            hits.append(f"{path}:{i}: özel anahtar bloğu")
        for m in ASSIGN.finditer(line):
            val = m.group(2)
            if not PLACEHOLDER.match(val) and not val.startswith(("os.environ", "getenv", "ENV")):
                hits.append(f"{path}:{i}: doldurulmuş {m.group(1).lower()} ataması")
        if not is_test:
            for m in KEYISH.finditer(line):
                if _mixed(m.group(0)):
                    hits.append(f"{path}:{i}: 64 karakterlik anahtar biçimi")
    return hits


def scan(root: Path = Path(".")) -> list[str]:
    findings: list[str] = []
    for f in tracked_files(root):
        rel = f.relative_to(root).as_posix()
        if any(p in SKIP_PARTS for p in f.parts) or f.suffix.lower() in SKIP_SUFFIX:
            continue
        try:
            size = f.stat().st_size
        except OSError:
            continue
        if size > MAX_FILE_BYTES:
            findings.append(f"{rel}: büyük dosya ({size // 1024} KB > {MAX_FILE_BYTES // 1024} KB)")
            continue
        try:
            findings += scan_text(rel, f.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, OSError):
            continue
    return findings


def main() -> int:
    findings = scan(Path(sys.argv[1] if len(sys.argv) > 1 else "."))
    for x in findings:
        print(x)
    print(f"tarama: {len(findings)} bulgu")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
