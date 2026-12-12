"""Notify IndexNow of changed public landing pages after an opted-in deployment."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import secrets
import sys
import time
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from .discovery_admin import STATE, read_public_value

ORIGIN = "https://sina.bio"
ENDPOINT = "https://api.indexnow.org/indexnow"


def read(url):
    with urlopen(Request(url, headers={"User-Agent": "sina.bio-check"}), timeout=8) as response:
        if response.geturl() != url:
            raise ValueError("Unexpected redirect")
        return response.read()


def snapshot(base):
    tree = ElementTree.fromstring(read(base + "/sitemap-curated.xml"))
    pages = {}
    for entry in tree.findall("{*}url/{*}loc"):
        url = entry.text
        if not re.fullmatch(r"https://sina\.bio/[a-z0-9./_-]*", url):
            raise ValueError("Not a public catalog URL")
        page = read(base + url[len(ORIGIN):])
        pages[url] = hashlib.sha256(page).hexdigest()
    if ORIGIN + "/" not in pages:
        raise ValueError("Incomplete sitemap")
    return pages


def save(path, value):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(value, sort_keys=True))
    pending.replace(path)


def notify(state, *, enable=False):
    key = read_public_value(state, "indexnow")
    ledger = state / "notified.json"
    if enable:
        if key or ledger.exists():
            raise ValueError("Already enabled; run without --enable")
        baseline = json.load(sys.stdin)
        if not isinstance(baseline, dict) or ORIGIN + "/" not in baseline:
            raise ValueError("Expected a pre-deployment snapshot on stdin")
        save(ledger, baseline)
        key = secrets.token_hex(16)
        (state / "indexnow").write_text(key)
    if not key:
        print("IndexNow not enabled for this installation.")
        return
    previous = json.loads(ledger.read_text())
    current = snapshot("http://127.0.0.1:8080")
    changed = sorted(u for u in previous.keys() | current.keys() if previous.get(u) != current.get(u))
    if not changed:
        print("IndexNow: no changed URLs.")
        return
    if not all(re.fullmatch(r"https://sina\.bio/[a-z0-9./_-]*", u) for u in changed):
        raise ValueError("Invalid notification URL")
    # The service may have started before the public proxy is ready.
    if json.loads(read(ORIGIN + "/healthz")).get("status") != "ok" or read(f"{ORIGIN}/{key}.txt") != key.encode():
        raise ValueError("Public verification failed")
    payload = json.dumps({"host": "sina.bio", "key": key, "urlList": changed}).encode()
    req = Request(ENDPOINT, data=payload, headers={"Content-Type": "application/json; charset=utf-8"})
    with urlopen(req, timeout=10) as response:
        status = response.status
        if response.geturl() != ENDPOINT or status not in {200, 202}:
            raise ValueError("Unexpected IndexNow response")
    save(ledger, current)
    print(f"IndexNow: {len(changed)} changed URLs, HTTP {status}.")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--snapshot", type=Path, help="Save the current host's live page hashes before first deployment.")
    mode.add_argument("--enable", action="store_true", help="Read pre-deploy hashes on stdin and enable notifications.")
    mode.add_argument("--on-deploy", action="store_true", help="Optional Compose hook; do not block serving on errors.")
    args = cli.parse_args()
    if args.snapshot:
        save(args.snapshot, snapshot("http://127.0.0.1:8780"))
        return
    if not STATE:
        cli.error("Run in the website container.")
    try:
        if args.on_deploy and read_public_value(STATE, "indexnow"):
            # Compose may invoke post_start before Gunicorn has bound its port.
            for attempt in range(12):
                try:
                    read("http://127.0.0.1:8080/healthz")
                    break
                except OSError:
                    if attempt == 11:
                        raise
                    time.sleep(0.5)
        notify(STATE, enable=args.enable)
    except (OSError, ValueError, ElementTree.ParseError) as exc:
        # Do not log verification URLs or keys. Keep the old checkpoint for retry.
        reason = getattr(exc, "code", type(exc).__name__)
        print(f"IndexNow deferred ({reason}); retry with python -m backend.indexnow", file=sys.stderr)
        if not args.on_deploy:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
