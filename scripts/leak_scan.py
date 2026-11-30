#!/usr/bin/env python3
"""Fail if tracked files contain personal paths, hostnames, tokens or private IPs.

Usage: scripts/leak_scan.py [--all]   (default: git-tracked + untracked-not-ignored files)
Prints file:line and the rule name only, never the matched text.
"""
import re
import subprocess
import sys
from pathlib import Path

RULES = {
    "unix-home-path": r"/home/(?!runner\b|user\b|you\b|<)[a-z][\w.-]*",
    "mac-home-path": r"/Users/(?!Shared\b)[A-Za-z][\w.-]*",
    "windows-user-path": r"[A-Za-z]:\\Users\\(?!Public\b|Default\b|<|%|\{|\$)[\w.-]+",
    "github-token": r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})",
    "generic-secret": r"\b(sk-[A-Za-z0-9]{20,}|xox[abprs]-[\w-]{10,}|xapp-[\w-]{10,}|AKIA[0-9A-Z]{16})",
    "private-key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "private-ip": r"\b(192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+)\b",
    "email": r"\b[\w.+-]+@(?!example\.(com|org)\b)[\w-]+\.[a-z]{2,}\b",
    "personal-host": r"\b(happy-lappy|sierra-pc|legacy-vps|fedora-1)\b",
}
SKIP_SUFFIX = {".png", ".jpg", ".gif", ".ico", ".pdf", ".zip", ".exe"}


def files(all_files: bool):
    if all_files:
        return [p for p in Path(".").rglob("*") if p.is_file() and ".git" not in p.parts]
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True, text=True, check=True,
    ).stdout.split("\n")
    return [Path(p) for p in out if p]


def main() -> int:
    compiled = {k: re.compile(v) for k, v in RULES.items()}
    hits = 0
    for path in files("--all" in sys.argv):
        if path.suffix.lower() in SKIP_SUFFIX or path.name == "leak_scan.py" or not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        for n, line in enumerate(lines, 1):
            for rule, rx in compiled.items():
                if rx.search(line):
                    print(f"{path}:{n}: {rule}")
                    hits += 1
    print(f"leak-scan: {hits} finding(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    raise SystemExit(main())
