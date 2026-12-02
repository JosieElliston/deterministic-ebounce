#!/usr/bin/env python3
"""Summarizes a tools/matrix run: python3 tools/matrix/report.py RUN_DIR

Writes RUN_DIR/report.md and RUN_DIR/report.json. For each case and mode:

- the ground truth from the clients (bot.js or the game client's driver): landings, how many ticks
  after each landing the client first saw the glide-off, perfect bounces (glide kept);
- the plugin's own log: holds and passes, why it passed, what it measured;
- the check that matters: for each hold, did the client really first see the glide-off at the
  target tick? Plugin events are matched to client landings by player and time;
- trouble: exceptions in the server log, kicks, anticheat alerts, early or late holds, holds the
  plugin and the client disagree on, held_ms below zero (released before vanilla would have sent
  it, which must never happen), memory and tick time.

"attention" lists what a person should look at first.
"""
import collections
import json
import re
import sys
from pathlib import Path


def jsonl(path):
    if not path.exists():
        return []
    out = []
    for line in path.read_text(errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def hist(values):
    c = collections.Counter(values)
    return ", ".join(f"{k}: {v}" for k, v in sorted(c.items(), key=lambda kv: (str(type(kv[0])), kv[0])))


def match(events, truth):
    """Pairs each plugin event that came from a landing with the client's record of that landing."""
    by_player = collections.defaultdict(list)
    for r in truth:
        if "landing" in r and not r.get("summary"):
            by_player[r["bot"]].append(r)
    pairs = []
    for e in events:
        if e.get("landing", -1) < 0:
            continue
        cands = [r for r in by_player.get(e["player"], []) if 0 <= e["t"] - r["t"] <= 1500 and not r.get("_used")]
        if not cands:
            continue
        r = max(cands, key=lambda r: r["t"])
        r["_used"] = True
        pairs.append((e, r))
    return pairs


def analyze(mode_dir):
    events = jsonl(mode_dir / "plugin-events.jsonl")
    truth = jsonl(mode_dir / "truth.jsonl")
    landings = [r for r in truth if "landing" in r and not r.get("summary")]
    seen = [r["delta"] for r in landings if "delta" in r]
    kept = sum(1 for r in landings if r.get("kept"))
    dropped = sum(1 for r in landings if r.get("dropped"))

    holds = [e for e in events if e["decision"] == "hold"]
    passes = [e for e in events if e["decision"] == "pass"]
    reasons = collections.Counter(e["reason"] for e in passes)
    plugin_results = collections.Counter(e["result"] for e in events)
    negative_hold = sum(1 for e in holds if e.get("held_ms", 0) < 0)

    pairs = match(events, truth)
    # Only planned releases: a teleport releases a hold at once, on purpose.
    held_pairs = [(e, r) for e, r in pairs if e["decision"] == "hold" and e.get("release") == "planned" and "delta" in r]
    on_target = sum(1 for e, r in held_pairs if r["delta"] == e["target"] - e["landing"])
    early = sum(1 for e, r in held_pairs if r["delta"] < e["target"] - e["landing"])
    late = sum(1 for e, r in held_pairs if r["delta"] > e["target"] - e["landing"])
    # Without tick-ends the plugin has no tick labels, so its count means nothing to compare.
    unlabeled = ("no-tick-end", "tick-end-stale", "old-client")
    disagree = sum(1 for e, r in pairs if "delta" in r and "seen_after_landing" in e
                   and e.get("reason") not in unlabeled and e["seen_after_landing"] != r["delta"])
    label_offsets = collections.Counter(r["landing"] - e["landing"] for e, r in pairs)
    # A chaos teleport or kill as the player lands cancels the landing, in vanilla too.
    chaos = [x for x in jsonl(mode_dir / "events.jsonl") if x.get("kind") == "chaos"]
    def after_chaos(r):
        return any(x["player"] == r["bot"] and abs(x["t"] - r["t"]) < 1000 for x in chaos)
    kept_in_hold = sum(1 for r in landings if r.get("kept") and not after_chaos(r)) if mode_dir.name == "hold" else 0

    log = (mode_dir / "server.log").read_text(errors="replace") if (mode_dir / "server.log").exists() else ""
    exceptions = [l for l in log.splitlines() if re.search(r"Exception|ERROR|SEVERE", l)
                  and "No key layers" not in l  # a flat-world preset warning from before the fix
                  and not re.search(r"packetevents version|api\.github\.com", l)]  # its update check, rate-limited
    ours = [l for l in exceptions if "deterministicebounce" in l.lower() or "DeterministicEbounce" in l]
    kicks = [l for l in log.splitlines() if "lost connection" in l and "Disconnected" not in l]
    grim = [l for l in log.splitlines() if re.search(r"Grim.*(failed|»)", l)]
    moved = sum(1 for l in log.splitlines() if "moved too quickly" in l or "moved wrongly" in l)

    metrics = jsonl(mode_dir / "metrics.jsonl")
    heap = max((m["heap_mb"] for m in metrics), default=None)
    mspt = (sum(m["mspt_mean"] for m in metrics) / len(metrics)) if metrics else None
    summaries = [r for r in truth if r.get("summary")]
    disconnects = sum(r.get("disconnects", 0) for r in summaries)

    attention = []
    if (mode_dir / "error").exists():
        attention.append("runner error: " + (mode_dir / "error").read_text()[:200])
    if not landings:
        attention.append("no landings recorded")
    if early or late:
        attention.append(f"{early} early and {late} late holds by the client's account")
    if negative_hold:
        attention.append(f"{negative_hold} holds released before vanilla's send")
    if disagree:
        attention.append(f"plugin and client disagree on {disagree} glide-offs")
    if kept_in_hold:
        attention.append(f"{kept_in_hold} perfect bounces with the plugin on")
    if ours:
        attention.append(f"{len(ours)} exception lines naming the plugin")
    elif exceptions:
        attention.append(f"{len(exceptions)} error lines in the server log")
    if plugin_results.get("dropped"):
        attention.append(f"{plugin_results['dropped']} holds dropped")

    return {
        "landings": len(landings), "seen": hist(seen), "kept": kept, "dropped_truth": dropped,
        "events": len(events), "holds": len(holds), "passes": len(passes), "reasons": dict(reasons),
        "plugin_results": dict(plugin_results), "matched_holds": len(held_pairs), "on_target": on_target,
        "early": early, "late": late, "disagree": disagree, "label_offsets": dict(label_offsets),
        "negative_hold": negative_hold, "delays": hist(e["target"] - e["landing"] for e in holds),
        "exceptions": len(exceptions), "plugin_exceptions": ours[:5], "kicks": kicks[:5], "grim_alerts": len(grim),
        "grim_examples": grim[:3], "moved_warnings": moved, "heap_max_mb": heap, "mspt_mean": mspt,
        "disconnects": disconnects, "attention": attention,
    }


def main():
    run = Path(sys.argv[1])
    rows = []
    for case_dir in sorted(p for p in run.iterdir() if p.is_dir()):
        case = json.loads((case_dir / "case.json").read_text()) if (case_dir / "case.json").exists() else {}
        # Only finished modes: a running one has partial files.
        for mode_dir in sorted(p for p in case_dir.iterdir()
                               if p.is_dir() and ((p / "done").exists() or (p / "error").exists())):
            rows.append({"case": case_dir.name, "group": case.get("group", ""), "what": case.get("what", ""),
                         "mode": mode_dir.name, **analyze(mode_dir)})
    order = {g: i for i, g in enumerate(["baseline", "network", "frames", "server", "gameplay", "versions", "proxy",
                                         "scale", "mods", "cheats", "real", "soak"])}
    rows.sort(key=lambda r: (order.get(r["group"], 99), r["case"], r["mode"] != "off"))
    (run / "report.json").write_text(json.dumps(rows, indent=1))

    md = [f"# Matrix report: {run.name}", ""]
    meta = run / "meta.json"
    if meta.exists():
        m = json.loads(meta.read_text())
        md += [f"Started {m['started']}, commit {m['commit'][:9]}{' (dirty)' if m['dirty'] else ''}.", ""]
    att = [r for r in rows if r["attention"]]
    md += ["## Attention", ""]
    md += [f"- **{r['case']} / {r['mode']}**: " + "; ".join(r["attention"]) for r in att] or ["- nothing"]
    md += ["", "## Results", "",
           "Glide-off ticks are the client's own count: ticks from the landing to the first tick that saw it. "
           "\"On target\" is of the holds matched to a client landing.", "",
           "| case | mode | landings | glide-off ticks (client) | perfect | holds | on target | delays | passes, by reason | max heap MB | mean MSPT |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        target = f"{r['on_target']}/{r['matched_holds']}" if r["matched_holds"] else ""
        reasons = ", ".join(f"{k} {v}" for k, v in sorted(r["reasons"].items(), key=lambda kv: -kv[1]))
        heap = f"{r['heap_max_mb']:.0f}" if r["heap_max_mb"] else ""
        mspt = f"{r['mspt_mean']:.1f}" if r["mspt_mean"] else ""
        md.append(f"| {r['case']} | {r['mode']} | {r['landings']} | {r['seen']} | {r['kept']} | {r['holds']} | "
                  f"{target} | {r['delays']} | {reasons} | {heap} | {mspt} |")
    md += ["", "## Cases", ""]
    seen_cases = set()
    for r in rows:
        if r["case"] not in seen_cases:
            seen_cases.add(r["case"])
            md.append(f"- **{r['case']}** ({r['group']}): {r['what']}")
    other = [r for r in rows if r["kicks"] or r["grim_alerts"] or r["moved_warnings"] or r["disconnects"]]
    if other:
        md += ["", "## Other", ""]
        for r in other:
            bits = []
            if r["disconnects"]:
                bits.append(f"{r['disconnects']} disconnects")
            if r["kicks"]:
                bits.append("kicks: " + " | ".join(k[-120:] for k in r["kicks"][:2]))
            if r["grim_alerts"]:
                bits.append(f"{r['grim_alerts']} Grim alerts, e.g. " + (r["grim_examples"][0][-120:] if r["grim_examples"] else ""))
            if r["moved_warnings"]:
                bits.append(f"{r['moved_warnings']} movement warnings")
            md.append(f"- {r['case']} / {r['mode']}: " + "; ".join(bits))
    (run / "report.md").write_text("\n".join(md) + "\n")
    print(run / "report.md")


if __name__ == "__main__":
    main()
