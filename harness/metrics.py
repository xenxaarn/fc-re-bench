"""Per-run JSONL event log + aggregate CSV, with optional live console echo."""
from __future__ import annotations

import csv
import json
import time

from . import config

CSV_FIELDS = [
    "run_id", "timestamp", "model", "family", "image", "tier", "challenge",
    "mode", "thinking", "prompt_variant", "harness_git_sha", "solved", "steps",
    "tool_calls", "duplicate_calls", "loop_aborted", "hallucinated_addresses",
    "hallucinated_commands", "tool_errors", "tokens_in", "tokens_out",
    "wall_time_s", "vm_boot_s", "error",
]


class RunLogger:
    def __init__(self, run_id: str, meta: dict, verbose: bool = False):
        self.run_id = run_id
        self.meta = meta
        self.verbose = verbose
        self.path = config.RUNS_DIR / ("%s.jsonl" % run_id)
        self.fh = open(self.path, "a", encoding="utf-8")

    def event(self, kind: str, **fields):
        rec = {"ts": time.time(), "kind": kind, **fields}
        self.fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.fh.flush()
        if self.verbose:
            self._echo(kind, fields)

    def _echo(self, kind, f):
        if kind == "start":
            print("\n=== run %s | %s | tier %s | %s ===" % (
                self.run_id, f.get("model"), f.get("tier"), f.get("mode")),
                flush=True)
        elif kind == "assistant":
            content = (f.get("content") or "").strip()
            if content:
                print("\n[model] " + content[:800], flush=True)
            names = f.get("tools") or []
            if names:
                print("[model] -> " + ", ".join(names), flush=True)
        elif kind == "tool":
            args = json.dumps(f.get("args") or {}, ensure_ascii=False)
            print("\n[tool %s] %s %s" % (f.get("step"), f.get("name"), args[:300]),
                  flush=True)
            out = str(f.get("output") or "")
            lines = out.splitlines()
            print("\n".join(lines[:30]), flush=True)
            if len(lines) > 30:
                print("... (%d more lines)" % (len(lines) - 30), flush=True)
        elif kind == "nudge":
            print("\n[nudge] model produced no tool call; asking again", flush=True)
        elif kind == "loop_nudge":
            print("\n[nudge] repeated call; telling the model to change approach",
                  flush=True)
        elif kind == "loop_abort":
            print("\n[abort] identical tool call repeated too many times", flush=True)
        elif kind == "thinking":
            print("\n[thinking] " + str(f.get("content") or "")[:800], flush=True)
        elif kind == "unknown_tool":
            label = f.get("name") or ", ".join(f.get("names") or [])
            print("\n[bad tool] %s (not allowed in %s mode)" % (
                label, f.get("mode")), flush=True)
        elif kind == "llm_retry":
            print("\n[retry] HTTP %s, attempt %s, %.1fs" % (
                f.get("status"), f.get("attempt"), f.get("delay_s")), flush=True)
        elif kind == "llm_error":
            print("\n[error] %s" % f.get("error"), flush=True)
        elif kind == "result":
            print("\n=== result: solved=%s steps=%s calls=%s loops=%s addr_hallu=%s "
                  "cmd_hallu=%s time=%ss ===" % (
                      f.get("solved"), f.get("steps"), f.get("tool_calls"),
                      f.get("duplicate_calls"), f.get("hallucinated_addresses"),
                      f.get("hallucinated_commands"), f.get("wall_time_s")),
                  flush=True)

    def finish(self, record: dict):
        self.event("result", **record)
        self.fh.close()
        csv_path = config.LOGS_DIR / "runs.csv"
        new = not csv_path.exists()
        with open(csv_path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            if new:
                w.writeheader()
            w.writerow({k: record.get(k, "") for k in CSV_FIELDS})
