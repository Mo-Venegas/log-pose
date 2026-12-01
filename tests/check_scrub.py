#!/usr/bin/env python3
"""Scrub test: fails if anything personal or secret is in the files git would publish.

Checks every tracked file (or, before the first commit, every file not ignored) for:
  * secrets: private keys, common API-token shapes, .env files;
  * private network addresses and personal paths (/home/<name>, /srv/…);
  * email addresses other than example.com / noreply ones;
  * your own words: one regular expression per line in tests/private-words.txt (case-sensitive; start a
    line with (?i) to ignore case). That file is git-ignored, so the list of what to hide is never published.

Run: python3 tests/check_scrub.py      exit code 1 on any hit
"""
import os, re, subprocess, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TEXT = (".py", ".js", ".css", ".html", ".md", ".json", ".webmanifest", ".txt", ".svg", ".toml", ".cfg", ".yml", ".yaml", "")

GENERIC = [
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("API token", r"\b(sk-[A-Za-z0-9_-]{20,}|sk-ant-[A-Za-z0-9_-]{10,}|ghp_[A-Za-z0-9]{30,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|xox[abposr]-[A-Za-z0-9-]{10,})"),
    ("webhook", r"https://(discord(app)?\.com/api/webhooks|hooks\.slack\.com)/\S+"),
    ("private address", r"\b(192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})\b"),
    ("personal path", r"(/home/(?!user\b)[a-z][\w-]+|/srv/[\w-]+|[A-Z]:\\\\Users\\\\)"),
    ("dynamic DNS name", r"\b[\w-]+\.(duckdns\.org|ddns\.net|no-ip\.\w+)\b"),
    ("email address", r"\b[\w.+-]+@(?!example\.(com|org)\b)(?!users\.noreply\.github\.com\b)[\w-]+\.[\w.-]+\b"),
]
ALLOW = {  # (file, kind) pairs that are fine on purpose
    ("tests/check_scrub.py", "private address"), ("tests/check_scrub.py", "personal path"),
    ("tests/check_scrub.py", "API token"), ("tests/check_scrub.py", "private key"), ("tests/check_scrub.py", "dynamic DNS name"),
    ("tests/check_scrub.py", "webhook"), ("tests/check_scrub.py", "private word"),
}

# Exact values that are examples on purpose (a sample home network in the README, a fake outsider range in the smoke test)
EXAMPLE_VALUES = {"192.168.1.0", "10.255.255.0"}


def files():
    try:
        out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.split("\n")
        return [f for f in out if f]
    except (OSError, subprocess.CalledProcessError):
        return [os.path.relpath(os.path.join(d, f), ROOT) for d, _, fs in os.walk(ROOT) for f in fs
                if "/." not in d and "data" not in d.split(os.sep)]


def main():
    words = []
    pw = os.path.join(ROOT, "tests", "private-words.txt")
    if os.path.exists(pw):
        words = [("private word", l.strip()) for l in open(pw, encoding="utf-8") if l.strip() and not l.startswith("#")]
    else:
        print("note: tests/private-words.txt not found, so only generic checks ran")
    hits = 0
    for rel in files():
        name = os.path.basename(rel)
        if name == ".env" or name.endswith(".env"):
            print(f"FAIL {rel}: an .env file"); hits += 1; continue
        if not rel.endswith(TEXT) or rel.endswith("private-words.txt"):
            continue
        try:
            text = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        for kind, pat in GENERIC + words:
            if (rel, kind) in ALLOW:
                continue
            if kind == "email address" and rel.startswith("slop/pages/"):
                continue    # the sample pages use made-up addresses on made-up domains
            for m in re.finditer(pat, text):
                if m.group(0) in EXAMPLE_VALUES:
                    continue
                line = text.count("\n", 0, m.start()) + 1
                print(f"FAIL {rel}:{line}: {kind} ({m.group(0)[:40]!r})"); hits += 1
    print(f"scrub: {'clean' if not hits else f'{hits} hit(s)'}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
