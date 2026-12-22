"""Fail closed on common personal artifacts in a public checkout. Never print matches."""

import json
import re
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = re.compile(
    r'(^|/)(?:\.env(?!\.example$)|\.ssh/|\.gnupg/|auth\.json|secrets\.json|cv_master\.json|'
    r'profile\.json|photo\.(?:jpg|png)|backups/|cv_imports/|targets/|cvs/)|'
    r'\.(?:db\b|sqlite|pdf$|docx?$|pfx$|pem$|key$|jsonl$|csv$|xlsx?$|log$)', re.IGNORECASE,
)
IDENTIFIERS = re.compile(
    rb'(?:/home/|/Users/|[A-Z]:\\Users\\)[a-z0-9_.-]+[/\\]|'
    rb'[\w.+-]+@(?:gmail|hotmail|outlook|yahoo|icloud)\.[a-z.]+|'
    rb'\b(?:gh[pousr]_[a-zA-Z0-9]{25,}|github_pat_\w{35,}|sk-[a-zA-Z0-9_-]{24,})', re.IGNORECASE,
)


def check() -> int:
    files = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=ROOT)
    failures = 0
    for raw in files.split(b'\0'):
        if not raw:
            continue
        name = raw.decode('utf-8')
        path = ROOT / name
        if PRIVATE.search(name) or path.is_symlink():
            print('Unexpected private artifact or symlink in release sources.')
        elif path.suffix in {'.py', '.ts', '.tsx', '.json', '.md', '.sh', '.css', '.yml', '.toml', '.sql', '.spec', '.iss'} and IDENTIFIERS.search(path.read_bytes()):
            print(f'Potential personal identifier in {name}; review before releasing.')
        else:
            continue
        failures += 1
    version = tomllib.loads((ROOT / 'pyproject.toml').read_text('utf-8'))['project']['version']
    for manifest in ('package.json', 'package-lock.json'):
        if json.loads((ROOT / 'frontend' / manifest).read_text('utf-8'))['version'] != version:
            print(f'Version mismatch: {manifest}')
            failures += 1
    if f'__version__ = "{version}"' not in (ROOT / 'src/radar/__init__.py').read_text('utf-8'):
        print('Version mismatch: radar.__version__')
        failures += 1
    print(f'Radar {version}: {failures} release check failure(s).')
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(check())
