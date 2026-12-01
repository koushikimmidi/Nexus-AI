"""Secrets scan (spec §35, CLAUDE.md "secrets only in git-ignored .env"). Standard library only.

    python scripts/secrets_scan.py            scan the repo (incl. the built frontend) for secrets
    python scripts/secrets_scan.py --logs     also scan `docker compose logs` of every service

Two kinds of finding:
  1. a value from your .env (any *KEY/*SECRET/*TOKEN/*PASSWORD variable) appearing anywhere outside .env;
  2. well-known credential shapes (Anthropic/Kite/Telegram/AWS/GitHub tokens, private keys) in any file.
Findings print as file:line plus the variable or pattern name; the secret itself is never printed. Exit 1 if any.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", "data",
             "backups", ".claude"}
SKIP_FILES = {".env"}
SECRET_NAME = re.compile(r"(KEY|SECRET|TOKEN|PASSWORD)$")
PLACEHOLDERS = {"", "change-me", "change-me-to-a-long-random-string", "unknown"}
PATTERNS = {
    "anthropic_api_key": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "telegram_bot_token": re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_\-]{33}\b"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "private_key_block": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP |)PRIVATE KEY-----"),
    "age_secret_key": re.compile(r"AGE-SECRET-KEY-1[0-9A-Z]{58}"),
}


def env_secrets(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        name, _, value = line.partition("=")
        name, value = name.strip(), value.strip().strip('"').strip("'")
        if SECRET_NAME.search(name) and value not in PLACEHOLDERS and len(value) >= 8:
            out[name] = value
    return out


def files(root: Path) -> list[Path]:
    out = []
    for p in root.rglob("*"):
        if p.is_file() and not (set(p.relative_to(root).parts[:-1]) & SKIP_DIRS) and p.name not in SKIP_FILES:
            out.append(p)
    return out


def scan_text(label: str, text: str, secrets: dict[str, str]) -> list[str]:
    found = []
    for i, line in enumerate(text.splitlines(), 1):
        for name, value in secrets.items():
            if value in line:
                found.append(f"{label}:{i}: value of {name} from .env")
        for name, rx in PATTERNS.items():
            if rx.search(line):
                found.append(f"{label}:{i}: looks like a {name}")
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--logs", action="store_true", help="also scan docker compose logs")
    args = ap.parse_args()
    secrets = env_secrets(ROOT / ".env")
    findings: list[str] = []
    n = 0
    for p in files(ROOT):
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary
        n += 1
        findings += scan_text(p.relative_to(ROOT).as_posix(), text, secrets)
    if args.logs:
        logs = subprocess.run(["docker", "compose", "logs", "--no-color", "--no-log-prefix"], cwd=ROOT,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        if logs.returncode != 0:
            print(f"could not read docker compose logs: {logs.stderr.strip()[:200]}")
            return 2
        findings += scan_text("docker-logs", logs.stdout, secrets)
        n += 1
    print(f"secrets scan: {n} files{' + container logs' if args.logs else ''}, "
          f"{len(secrets)} .env secret values checked, {len(findings)} findings")
    for f in findings:
        print("  " + f)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
