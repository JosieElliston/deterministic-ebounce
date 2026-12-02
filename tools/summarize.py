#!/usr/bin/env python3
"""Summarize the plugin's event log.

usage: summarize.py EVENTS.jsonl [--player NAME] [--last N] [--since EPOCH_MS]

For holds: how many were seen by their target tick, early, or late. For everything: how many ticks
after the landing the client first saw the glide-off, by decision.
"""
import argparse
import collections
import json


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("events")
    ap.add_argument("--player")
    ap.add_argument("--last", type=int)
    ap.add_argument("--since", type=int, help="epoch milliseconds")
    a = ap.parse_args()

    rows = []
    with open(a.events) as f:
        for line in f:
            r = json.loads(line)
            if a.player and r["player"] != a.player:
                continue
            if a.since and r["t"] < a.since:
                continue
            rows.append(r)
    if a.last:
        rows = rows[-a.last:]
    if not rows:
        print("no events")
        return

    results = collections.Counter(r["result"] for r in rows)
    reasons = collections.Counter(r["reason"] for r in rows if r["decision"] == "pass")
    seen = collections.defaultdict(collections.Counter)
    for r in rows:
        if "seen_after_landing" in r:
            seen[r["decision"]][r["seen_after_landing"]] += 1
    held = sum(results[k] for k in ("hit", "early", "late"))
    print(f"{len(rows)} glide-offs")
    if held:
        print(f"held {held}: hit {results['hit']} ({100 * results['hit'] / held:.1f}%), "
              f"early {results['early']}, late {results['late']}")
    print(f"passed {results['passed']}: {dict(reasons)}")
    if results["dropped"]:
        print(f"dropped {results['dropped']}")
    for decision, c in sorted(seen.items()):
        print(f"ticks from landing to first tick that saw it, {decision}: {dict(sorted(c.items()))}")


if __name__ == "__main__":
    main()
