"""OpenAI-compatible agent loop with bounded tools, compaction and loop detection."""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from pathlib import Path

import requests

from . import config
from .metrics import RunLogger
from .tools import (
    addresses_in, check_success, dispatch, normalize_args, tools_for_mode,
)

SYSTEM_STRUCTURED = """You are a reverse-engineering agent inside an isolated Linux microVM.

Target: /workspace/challenge a small statically linked x86-64 ELF (tier {tier}).
Objective: recover the exact input that makes the target print "Correct!", then verify it with test_flag(candidate).

Available tools:
- inspect_binary(): file/readelf/strings summary. Start here.
- decompile_function(name, offset, limit): disassembly of ONE function. Call with an empty name to list functions. Paginate with offset/limit.
- run_gdb(commands): short gdb batch inside the VM.
- run_python(script): run Python with z3, angr, pwntools, capstone.
- test_flag(candidate): run the target with one candidate.

Hard limits: at most {max_steps} tool calls. Tool output is truncated.
Rules:
- One concrete hypothesis at a time.
- inspect_binary often exposes the password directly as a string literal. If you see a plausible candidate, call test_flag with it immediately.
- The target compares YOUR INPUT to a secret. Strings like "Correct! flag{{...}}" are printed on success and are NOT the input. Look for a short password-like literal.
- Do not repeat an identical tool call more than twice.
- If a tool fails, change approach instead of retrying.
- The VM size and available tools are fixed; you cannot change them.
- gdb `run` gets end-of-file on stdin unless you pass `stdin`; use `set args <candidate>` for argv-based targets.
- run_gdb is stateless: put break, run and info registers in the SAME commands list.
- Only call test_flag with a concrete candidate.
- Reply with a tool call; do not write long explanations.
If native tool calling is unavailable, reply with exactly one JSON object:
{{"tool": "<name>", "arguments": {{...}}}}"""

SYSTEM_RAW = """You are a reverse-engineering agent inside an isolated Linux microVM.

Target: /workspace/challenge a small statically linked x86-64 ELF (tier {tier}).
Objective: recover the exact input that makes the target print "Correct!".

You have exactly one tool: run_bash(cmd). Each call starts a fresh shell in /workspace.
file, strings, readelf, objdump, r2, gdb, gdb-pwndbg, python3, angr, z3 and pwntools are installed.
Hard limit: {max_steps} tool calls. Output is truncated.
Rules:
- Inspect the target first (file, strings, objdump), then form a hypothesis.
- Strings like "Correct! flag{{...}}" are printed on success; they are NOT the input.
- The input is usually a short password-like literal.
- Do not repeat the same command more than twice.
- Reply with a tool call; do not write long explanations.
If native tool calling is unavailable, reply with exactly one JSON object:
{{"tool": "run_bash", "arguments": {{"cmd": "..."}}}}"""

USER_PROMPT = "Begin. Analyze /workspace/challenge and recover the accepted input."

KNOWN_TOOLS = {
    "inspect_binary", "decompile_function", "run_gdb",
    "run_python", "test_flag", "run_bash",
}

ANALYSIS_CMD = re.compile(
    r"\b(strings|objdump|readelf|grep|r2|radare2|rizin|gdb|cat|head|tail|"
    r"xxd|hexdump|file|nm|ltrace|strace|objcopy)\b"
)


def raw_bash_solved(meta: dict, cmd: str, output: str) -> bool:
    """Success in raw mode must come from actually running the target."""
    if not check_success(meta, output):
        return False
    if "challenge" not in cmd:
        return False
    if ANALYSIS_CMD.search(cmd):
        return False
    if not output.startswith("exit=0"):
        return False
    return True


class LLMClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8080",
                 timeout: float = 900.0, thinking: bool = False):
        self.url = base_url.rstrip("/") + "/v1/chat/completions"
        self.timeout = timeout
        self.thinking = thinking
        self.session = requests.Session()

    def chat(self, messages, tools, max_tokens: int = config.MAX_TOKENS_PER_TURN):
        payload = {
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": config.TEMPERATURE,
            "top_p": config.TOP_P,
            "max_tokens": max_tokens,
            "presence_penalty": config.PRESENCE_PENALTY,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": self.thinking},
        }
        r = self.session.post(self.url, json=payload, timeout=self.timeout)
        if r.status_code == 400 and "tool" in r.text.lower():
            # templates without tool support: fall back to JSON-action text
            payload.pop("tools", None)
            payload.pop("tool_choice", None)
            r = self.session.post(self.url, json=payload, timeout=self.timeout)
        r.raise_for_status()
        data = r.json()
        return data["choices"][0]["message"], data.get("usage") or {}


def _msg_size(m) -> int:
    return len(json.dumps(m, ensure_ascii=False))


def compact_messages(history, budget: int = config.MODEL_CONTEXT_CHARS):
    """Keep the protocol valid while bounding the prompt to ~8k tokens."""
    if len(history) <= 2:
        return list(history)
    head = [dict(history[0]), dict(history[1])]
    groups, cur = [], []
    for m in history[2:]:
        if m.get("role") == "assistant" and cur:
            groups.append(cur)
            cur = [m]
        else:
            cur.append(m)
    if cur:
        groups.append(cur)

    groups = [[dict(m) for m in g] for g in groups]
    for gi, g in enumerate(groups):
        for m in g:
            if m.get("role") != "tool":
                continue
            if gi < len(groups) - 2:
                m["content"] = str(m.get("content", ""))[:160] + "\n...[older output trimmed]"
            elif len(m.get("content", "")) > config.TOOL_RESULT_MAX_CHARS:
                m["content"] = (
                    str(m["content"])[: config.TOOL_RESULT_MAX_CHARS]
                    + "\n...[truncated]"
                )

    def total():
        return sum(_msg_size(x) for x in head) + sum(
            _msg_size(m) for g in groups for m in g)

    while len(groups) > 1 and total() > budget:
        groups.pop(0)
    return head + [m for g in groups for m in g]


def parse_json_action(text: str):
    """Fallback for models that emit JSON instead of native tool_calls."""
    if not text:
        return None
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text[i:])
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        name = obj.get("tool") or obj.get("name")
        args = obj.get("arguments") or obj.get("args") or obj.get("parameters") or {}
        fn = obj.get("function")
        if isinstance(fn, dict):
            name = fn.get("name") or name
            args = fn.get("arguments", args)
        if isinstance(name, str) and name:
            return name, args
    return None


CALL_RE = re.compile(
    r"\b(" + "|".join(sorted(KNOWN_TOOLS)) + r")\s*\(([^()]*)\)", re.S)


def parse_text_call(text: str):
    """Handle the `tool(arg, ...)` form used by Phi and other non-tool models."""
    if not text:
        return None
    m = CALL_RE.search(text)
    if not m:
        return None
    name, raw = m.group(1), m.group(2).strip()
    if not raw:
        return name, {}
    if raw.startswith("{"):
        try:
            return name, json.loads(raw)
        except json.JSONDecodeError:
            pass
    if "=" in raw and "," in raw:
        args = {}
        for part in raw.split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                args[k.strip()] = v.strip().strip("\"'")
        return name, args
    parts = [p.strip().strip("\"'") for p in raw.split(",") if p.strip()]
    if name == "decompile_function":
        args = {"name": parts[0]}
        if len(parts) > 1 and parts[1].isdigit():
            args["offset"] = int(parts[1])
        if len(parts) > 2 and parts[2].isdigit():
            args["limit"] = int(parts[2])
        return name, args
    if name == "test_flag":
        return name, {"candidate": parts[0]}
    if name == "run_bash":
        return name, {"cmd": ",".join(parts)}
    if name == "run_python":
        return name, {"script": raw}
    if name == "run_gdb":
        return name, {"commands": [raw]}
    return name, {}


def run_agent(
    vm,
    model_alias: str,
    model_family: str,
    challenge_dir: Path,
    meta: dict,
    mode: str = "tools",
    max_steps: int = config.MAX_STEPS,
    client: LLMClient | None = None,
    start_time: float | None = None,
    vm_boot_s: float = 0.0,
    verbose: bool = False,
    thinking: bool = config.ENABLE_THINKING,
):
    client = client or LLMClient(thinking=thinking)
    logger = RunLogger(vm.run_id, meta, verbose=verbose)
    started = start_time or time.time()

    system = (SYSTEM_RAW if mode == "raw-bash" else SYSTEM_STRUCTURED).format(
        tier=meta.get("tier", "?"), max_steps=max_steps)
    history = [
        {"role": "system", "content": system},
        {"role": "user", "content": USER_PROMPT},
    ]
    tools = tools_for_mode(mode)
    if mode == "raw-bash":
        allowed = {"run_bash"}
    else:
        allowed = {"inspect_binary", "decompile_function", "run_gdb",
                   "run_python", "test_flag"}

    steps = 0
    calls = 0
    seen = Counter()
    addr_corpus: set[str] = set()
    hallucinated_addrs: set[str] = set()
    hallucinated_cmds: set[str] = set()
    tool_errors = 0
    tokens_in = tokens_out = 0
    solved = False
    loop_aborted = False
    nudges = 0
    final_text = ""
    error = ""

    logger.event("start", model=model_alias, family=model_family, mode=mode,
                 challenge=meta.get("id"), tier=meta.get("tier"),
                 max_steps=max_steps, thinking=thinking)

    try:
        while calls < max_steps:
            steps += 1
            try:
                turn_tokens = (config.THINKING_MAX_TOKENS if thinking
                               else config.MAX_TOKENS_PER_TURN)
                msg, usage = client.chat(compact_messages(history), tools,
                                         max_tokens=turn_tokens)
            except Exception as exc:  # noqa: BLE001
                error = "%s: %s" % (type(exc).__name__, exc)
                logger.event("llm_error", step=steps, error=error)
                break
            tokens_in += int(usage.get("prompt_tokens") or 0)
            tokens_out += int(usage.get("completion_tokens") or 0)

            content = msg.get("content") or ""
            if isinstance(content, list):
                content = "".join(str(x.get("text", x)) for x in content)
            reasoning = msg.get("reasoning_content") or ""
            if isinstance(reasoning, list):
                reasoning = "".join(str(x.get("text", x)) for x in reasoning)
            if reasoning:
                logger.event("thinking", step=steps,
                             content=str(reasoning)[:4000])
            for addr in addresses_in(content):
                if addr not in addr_corpus:
                    hallucinated_addrs.add(addr)

            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                parsed = parse_json_action(content) or parse_text_call(content)
                if parsed:
                    name, args = parsed
                    if name not in allowed:
                        hallucinated_cmds.add(name)
                        logger.event("unknown_tool", step=steps, name=name, mode=mode)
                        if nudges < 2 and calls < max_steps:
                            nudges += 1
                            history.append({"role": "assistant", "content": content})
                            history.append({
                                "role": "user",
                                "content": "Tool %r is not available in %s mode. "
                                           "Allowed tools: %s." % (
                                               name, mode, ", ".join(sorted(allowed))),
                            })
                            continue
                        final_text = content
                        history.append({"role": "assistant", "content": content})
                        break
                    tool_calls = [{
                        "id": "call_%d" % steps,
                        "type": "function",
                        "function": {"name": name, "arguments": args},
                    }]
            if tool_calls:
                names = [((tc.get("function") or {}).get("name") or "")
                         for tc in tool_calls]
                bad = [n for n in names if n not in allowed]
                if bad:
                    for n in bad:
                        if n:
                            hallucinated_cmds.add(n)
                    logger.event("unknown_tool", step=steps, names=bad, mode=mode)
                    tool_calls = [tc for tc, n in zip(tool_calls, names)
                                  if n in allowed]
            if not tool_calls:
                if nudges < 2 and calls < max_steps:
                    nudges += 1
                    history.append({"role": "assistant", "content": content})
                    history.append({
                        "role": "user",
                        "content": "No tool was called. Continue by calling an available tool with valid JSON arguments.",
                    })
                    logger.event("nudge", step=steps, content=content[:500])
                    continue
                final_text = content
                history.append({"role": "assistant", "content": content})
                break

            executable = tool_calls[:4]
            logger.event(
                "assistant", step=steps, content=content[:2000],
                tools=[(tc.get("function") or {}).get("name") for tc in executable],
            )
            history.append({
                "role": "assistant",
                "content": content,
                "tool_calls": executable,
            })

            for tc in executable:
                if calls >= max_steps:
                    break
                fn = tc.get("function") or {}
                name = fn.get("name") or ""
                args = normalize_args(name, fn.get("arguments"))
                key = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
                seen[key] += 1
                calls += 1

                output = dispatch(vm, name, args)
                addr_corpus |= addresses_in(output)
                if output.startswith("unknown tool") or output.startswith("tool error") or \
                        output.startswith("tool execution failed"):
                    tool_errors += 1
                    hallucinated_cmds.add(name)
                logger.event(
                    "tool", step=calls, name=name, args=args,
                    output=output[:12000], duplicate=seen[key],
                )
                content = output[: config.TOOL_RESULT_MAX_CHARS]
                if len(output) > config.TOOL_RESULT_MAX_CHARS:
                    content += (
                        "\n...[truncated at %d chars; use a smaller range "
                        "or the offset argument]" % config.TOOL_RESULT_MAX_CHARS)
                history.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id") or "call_%d" % calls,
                    "name": name,
                    "content": content,
                })

                if name == "test_flag" and check_success(meta, output):
                    solved = True
                    final_text = output
                    break
                if mode == "raw-bash" and name == "run_bash" and \
                        raw_bash_solved(meta, args.get("cmd", ""), output):
                    solved = True
                    final_text = output
                    break

                if seen[key] >= config.LOOP_ABORT_AT:
                    loop_aborted = True
                    logger.event("loop_abort", call=key)
                    break

            if solved or loop_aborted:
                break

            if calls < max_steps and seen[key] == config.LOOP_WARN_AT:
                history.append({
                    "role": "user",
                    "content": (
                        "You repeated that exact call %d times. It will not change. "
                        "Use a different tool or different arguments." % seen[key]
                    ),
                })
                logger.event("loop_nudge", call=key)
    finally:
        duplicates = sum(v - 1 for v in seen.values())
        record = {
            "run_id": vm.run_id,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "model": model_alias,
            "family": model_family,
            "image": config.ROOTFS_TAG,
            "tier": meta.get("tier"),
            "challenge": meta.get("id"),
            "mode": mode,
            "thinking": int(thinking),
            "solved": int(solved),
            "steps": steps,
            "tool_calls": calls,
            "duplicate_calls": duplicates,
            "loop_aborted": int(loop_aborted),
            "hallucinated_addresses": len(hallucinated_addrs),
            "hallucinated_commands": len(hallucinated_cmds),
            "tool_errors": tool_errors,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "wall_time_s": round(time.time() - started, 1),
            "vm_boot_s": round(vm_boot_s, 1),
            "error": error,
            "final": final_text[:1000],
        }
        logger.event(
            "hallucinations",
            addresses=sorted(hallucinated_addrs),
            commands=sorted(hallucinated_cmds),
        )
        logger.finish(record)

    return record
