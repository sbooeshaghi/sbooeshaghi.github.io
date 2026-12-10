#!/usr/bin/env python3
"""Record when each impact was first documented or substantively edited (not its event date)."""
import argparse
import importlib.util
import json
import subprocess
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("site_builder", ROOT / "scripts/build-site-db.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def signatures(html):
    parser = builder.ImpactCardParser()
    parser.feed(html)
    parser.close()
    result = {}
    for card in parser.cards:
        nodes = [card.find("header/h2"), card.find("p[@class='impact-description']"),
                 *card.findall(".//section[@class='impact-sources']/ul/li"),
                 *card.findall(".//figure"), *card.findall(".//a[@class='impact-paper-pill']")]
        # Changes to navigation, wrapping, dates of record entry, or CSS are
        # not changes to the science. Keep event dates and source URLs.
        event = card.find("header/time")
        signature = [(builder.element_text(node), [(el.get("href"), el.get("src"))
                      for el in node.iter() if el.get("href") or el.get("src")])
                     for node in nodes if node is not None]
        result[card.get("id")] = (event.get("datetime") if event is not None else None, signature)
    return result


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--as-of", type=date.fromisoformat,
                     help="Explicit documentation date for substantive uncommitted card changes")
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    previous, dates = {}, {}
    def record(html, stamp):
        nonlocal previous
        current = signatures(html)
        for key, value in current.items():
            if key not in previous:
                dates[key] = {"documented": stamp, "updated": stamp}
            elif previous[key] != value:
                dates[key]["updated"] = stamp
        previous = current
    # Use the day of the first committed public card; the deployment time is not inferred.
    for line in git("log", "--first-parent", "--reverse", "--format=%H %cs", "--", "impact.html").splitlines():
        sha, stamp = line.split()
        record(git("show", sha + ":impact.html"), stamp)
    working = (ROOT / "impact.html").read_text()
    if signatures(working) != previous:
        if not args.as_of:
            cli.error("Substantive unpublished card changes: supply --as-of YYYY-MM-DD")
        record(working, args.as_of.isoformat())
    destination = ROOT / "db/impact-history.json"
    output = json.dumps({k: dates[k] for k in previous}, indent=2, sort_keys=True) + "\n"
    if args.check:
        if not destination.exists() or destination.read_text() != output:
            raise SystemExit("Impact history is out of date.")
    else:
        destination.write_text(output)
    print(f"Verified documentation dates for {len(previous)} impact cards.")


if __name__ == "__main__":
    main()
