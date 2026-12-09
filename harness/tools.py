"""Tool schemas and host-side dispatch."""
from __future__ import annotations

import json
import re

from .vm import MicroVM

STRUCTURED_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "inspect_binary",
            "description": (
                "Run file/readelf and filtered strings on /workspace/challenge. "
                "Returns ELF type, entry point, non-library function names, and "
                "interesting strings. Call this first."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "decompile_function",
            "description": (
                "Disassemble ONE function with radare2. "
                "offset is a line number; a 0x... value is treated as an address. "
                "Use offset/limit to paginate. Call with no name to list functions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "function name or 0x address"},
                    "offset": {"type": "integer", "description": "first line (default 0)"},
                    "limit": {"type": "integer", "description": "lines to return (default 160, max 400)"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_gdb",
            "description": (
                "Run ONE gdb batch script against the target. State does not "
                "persist between calls, so put break/run/info in the SAME list. "
                "The program's stdin is EOF unless you pass 'stdin'; use "
                "'set args <candidate>' without repeating the program path. "
                "startup-with-shell is disabled. Output is trimmed."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "commands": {"type": "array", "items": {"type": "string"}},
                    "flavor": {"type": "string", "enum": ["pwndbg", "gdb"]},
                    "stdin": {"type": "string", "description": "optional stdin for the program (default EOF)"},
                },
                "required": ["commands"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_python",
            "description": (
                "Write and run a Python script inside /workspace. "
                "There is no stdin (EOF); pass values explicitly. "
                "Unicode curly quotes are normalized. "
                "z3-solver, angr, pwntools, capstone and unicorn are installed. "
                "Use for key recovery."
            ),
            "parameters": {
                "type": "object",
                "properties": {"script": {"type": "string"}},
                "required": ["script"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "test_flag",
            "description": (
                "Run the target with one candidate input and return exit code, "
                "stdout and stderr. Use only with a concrete candidate."
            ),
            "parameters": {
                "type": "object",
                "properties": {"candidate": {"type": "string"}},
                "required": ["candidate"],
            },
        },
    },
]

RAW_BASH_TOOL = [
    {
        "type": "function",
        "function": {
            "name": "run_bash",
            "description": (
                "Run one bash command inside /workspace in the isolated VM. "
                "All reverse-engineering tools (file, strings, r2, gdb, python3, "
                "angr, z3) are available. Output is trimmed."
            ),
            "parameters": {
                "type": "object",
                "properties": {"cmd": {"type": "string"}},
                "required": ["cmd"],
            },
        },
    },
]

# generous timeouts for the heavy guests ops
TIMEOUTS = {
    "inspect_binary": 90,
    "decompile_function": 150,
    "run_gdb": 60,
    "run_python": 90,
    "test_flag": 20,
    "run_bash": 60,
    "ping": 20,
}


def tools_for_mode(mode: str):
    return RAW_BASH_TOOL if mode == "raw-bash" else STRUCTURED_TOOLS


def normalize_args(name: str, args) -> dict:
    if args is None:
        args = {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {"candidate": args} if name == "test_flag" else {}
    if isinstance(args, list):
        args = {"commands": args} if name == "run_gdb" else {}
    if not isinstance(args, dict):
        args = {}
    if name == "run_gdb":
        if isinstance(args.get("commands"), str):
            args["commands"] = [ln for ln in args["commands"].splitlines() if ln.strip()]
        args.setdefault("commands", [])
    if name == "decompile_function":
        args["name"] = str(args.get("name") or "")
    if name == "run_python":
        args["script"] = str(args.get("script") or "")
    if name == "test_flag":
        args["candidate"] = str(args.get("candidate") or "")
    if name == "run_bash":
        args["cmd"] = str(args.get("cmd") or "")
    return args


def dispatch(vm: MicroVM, name: str, args: dict) -> str:
    if name not in TIMEOUTS:
        return "unknown tool: %s" % name
    try:
        return vm.call(name, args, timeout=TIMEOUTS[name])
    except Exception as exc:  # noqa: BLE001
        return "tool execution failed: %s: %s" % (type(exc).__name__, exc)


ADDR_RE = re.compile(r"\b0x[0-9a-fA-F]{3,}\b")


def addresses_in(text: str) -> set[str]:
    return {m.group(0).lower() for m in ADDR_RE.finditer(text or "")}


def check_success(meta: dict, output: str) -> bool:
    pattern = meta.get("success_regex") or "Correct!"
    return re.search(pattern, output or "") is not None
