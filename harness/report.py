"""Aggregate runs.csv into per-cell solve rates, Wilson intervals and median calls."""
from __future__ import annotations

import argparse
import csv
import math
import statistics
from collections import defaultdict

from . import config

GROUP_KEYS = ("model", "tier", "mode", "prompt_variant", "thinking")


def wilson_ci(successes: int, n: int, z: float = 1.959963984540054):
    """Wilson score interval for a binomial proportion."""
    if n <= 0:
        return 0.0, 0.0
    p = successes / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / denom
    margin = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return max(0.0, centre - margin), min(1.0, centre + margin)


def summarize(rows, keys=GROUP_KEYS):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row.get(k, "") for k in keys)].append(row)

    out = []
    for key, group in sorted(groups.items()):
        n = len(group)
        solved = sum(int(row.get("solved") or 0) for row in group)
        calls = [
            int(row["tool_calls"]) for row in group
            if str(row.get("tool_calls", "")).isdigit()
        ]
        low, high = wilson_ci(solved, n)
        record = dict(zip(keys, key))
        record.update({
            "n": n,
            "solved": solved,
            "rate": solved / n if n else 0.0,
            "ci_low": low,
            "ci_high": high,
            "median_calls": statistics.median(calls) if calls else float("nan"),
        })
        out.append(record)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(config.LOGS_DIR / "runs.csv"))
    ap.add_argument("--model")
    ap.add_argument("--tier")
    ap.add_argument("--mode")
    args = ap.parse_args(argv)

    with open(args.csv, newline="") as f:
        rows = list(csv.DictReader(f))
    if args.model:
        rows = [r for r in rows if r.get("model") == args.model]
    if args.tier:
        rows = [r for r in rows if str(r.get("tier")) == args.tier]
    if args.mode:
        rows = [r for r in rows if r.get("mode") == args.mode]

    header = list(GROUP_KEYS) + [
        "n", "solved", "rate", "ci_low", "ci_high", "median_calls",
    ]
    print("\t".join(header))
    for row in summarize(rows):
        print("%s\t%s\t%s\t%s\t%s\t%d\t%d\t%.3f\t%.3f\t%.3f\t%.1f" % (
            row.get("model", ""), row.get("tier", ""), row.get("mode", ""),
            row.get("prompt_variant", ""), row.get("thinking", ""),
            row["n"], row["solved"], row["rate"],
            row["ci_low"], row["ci_high"], row["median_calls"],
        ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
