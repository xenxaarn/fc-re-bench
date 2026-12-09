"""Offline tests for the agent loop (no VM, no LLM). Run: python3 tests/test_offline.py"""
import http.server
import json
import subprocess
import sys
import threading
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import tempfile  # noqa: E402
from harness import config  # noqa: E402

# keep fake test runs out of the benchmark CSV
_TMP = Path(tempfile.mkdtemp(prefix="fc-re-bench-tests-"))
config.LOGS_DIR = _TMP
config.RUNS_DIR = _TMP / "runs"
config.RUNS_DIR.mkdir(parents=True, exist_ok=True)

from harness import agent  # noqa: E402
from harness import report  # noqa: E402


class FakeVM:
    run_id = "offline-test"
    def __init__(self):
        self.calls = []
    def call(self, op, args=None, timeout=0):
        self.calls.append((op, args))
        if op == "inspect_binary":
            return "functions: main\nstrings: s3cret_t1"
        if op == "test_flag":
            ok = (args or {}).get("candidate") == "s3cret_t1"
            return "exit=0\nstdout:\nCorrect!" if ok else "exit=1\nstdout:\nWrong password"
        return "ok"


class FakeClient:
    def __init__(self, scripted):
        self.scripted = list(scripted)
        self.i = 0
    def chat(self, messages, tools, max_tokens=0):
        m = self.scripted[self.i] if self.i < len(self.scripted) else {
            "role": "assistant", "content": "done"}
        self.i += 1
        return m, {"prompt_tokens": 100, "completion_tokens": 10}


def tc(name, args, i=1):
    return {
        "role": "assistant", "content": "",
        "tool_calls": [{"id": "c%d" % i, "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)}}],
    }


META = {"id": "t1_plaintext", "tier": 1, "success_regex": "Correct!"}


def test_solve():
    vm = FakeVM()
    rec = agent.run_agent(
        vm, "qwen17", "test", ROOT / "challenges/tier1/t1_plaintext", META,
        mode="tools", max_steps=10,
        client=FakeClient([tc("inspect_binary", {}),
                           tc("test_flag", {"candidate": "s3cret_t1"}, 2)]),
    )
    assert rec["solved"] == 1, rec
    assert rec["tool_calls"] == 2, rec


def test_loop_abort():
    vm = FakeVM()
    rec = agent.run_agent(
        vm, "qwen17", "test", ROOT / "challenges/tier1/t1_plaintext", META,
        mode="tools", max_steps=20,
        client=FakeClient([tc("inspect_binary", {}, i) for i in range(20)]),
    )
    assert rec["loop_aborted"] == 1, rec
    assert rec["tool_calls"] == 5, rec


def test_compaction():
    hist = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    for i in range(30):
        hist.append({"role": "assistant", "content": "", "tool_calls": [{
            "id": str(i), "type": "function",
            "function": {"name": "inspect_binary", "arguments": "{}"}}]})
        hist.append({"role": "tool", "tool_call_id": str(i),
                     "name": "inspect_binary", "content": "x" * 3000})
    comp = agent.compact_messages(hist, 6000)
    assert sum(len(json.dumps(m)) for m in comp) <= 6500


def test_json_fallback():
    got = agent.parse_json_action(
        'text ```json\n{"tool":"test_flag","arguments":{"candidate":"abc"}}\n```')
    assert got == ("test_flag", {"candidate": "abc"}), got


class _RemoteHandler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        self.server.calls.append({
            "path": self.path,
            "headers": dict(self.headers),
            "body": body,
        })
        status = self.server.status
        if status == 429:
            self.server.status = 200
            self.send_response(429)
            self.send_header("Retry-After", "0")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
            return
        if status == 401:
            data = b'{"error":"unauthorized"}'
            self.send_response(401)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        data = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "ok"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def _remote_server(status):
    srv = http.server.HTTPServer(("127.0.0.1", 0), _RemoteHandler)
    srv.calls = []
    srv.status = status
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_remote_client_retries_and_auth():
    srv = _remote_server(429)
    try:
        client = agent.LLMClient(
            "http://127.0.0.1:%d/v1" % srv.server_address[1],
            timeout=5, remote_model="test-model", api_key="secret",
        )
        msg, _ = client.chat([{"role": "user", "content": "hi"}], [])
        assert msg["content"] == "ok"
        assert len(srv.calls) == 2
        assert srv.calls[0]["headers"].get("Authorization") == "Bearer secret"
        assert srv.calls[0]["body"]["model"] == "test-model"
        events = client.take_retry_events()
        assert events and events[0]["status"] == 429
    finally:
        srv.shutdown()
        srv.server_close()


def test_remote_client_no_key_leak():
    srv = _remote_server(401)
    try:
        client = agent.LLMClient(
            "http://127.0.0.1:%d/v1" % srv.server_address[1],
            timeout=5, api_key="super-secret",
        )
        try:
            client.chat([{"role": "user", "content": "hi"}], [])
            raise AssertionError("expected an HTTP error")
        except requests.HTTPError as exc:
            assert "super-secret" not in str(exc)
        assert len(srv.calls) == 1
    finally:
        srv.shutdown()
        srv.server_close()


def test_tier_passwords_not_in_strings():
    for meta_path in sorted((ROOT / "challenges").glob("tier*/*/meta.json")):
        meta = json.loads(meta_path.read_text())
        if meta.get("tier", 0) < 2:
            continue
        key = meta.get("expected_key")
        if not key:
            continue
        binary = meta_path.parent / "challenge"
        assert binary.exists(), "missing %s" % binary
        out = subprocess.run(
            ["strings", "-a", "-n", "4", str(binary)],
            capture_output=True, text=True, check=True,
        ).stdout
        assert key not in out, "%s leaks in strings" % meta_path.parent.name
        assert key.encode() not in binary.read_bytes(), (
            "%s leaks as contiguous bytes" % meta_path.parent.name)


def test_prompt_variants():
    from harness.prompts import system_prompt
    neutral = system_prompt("neutral", "tools").lower()
    neutral_raw = system_prompt("neutral", "raw-bash").lower()
    hints = system_prompt("hints", "tools").lower()
    hints_raw = system_prompt("hints", "raw-bash").lower()
    for text in (neutral, neutral_raw):
        assert "password" not in text
        assert "correct!" not in text
        text.format(tier=1, max_steps=8)
    for text in (hints, hints_raw):
        assert "password" in text
        assert "correct!" in text
        text.format(tier=1, max_steps=8)


def test_wilson_ci():
    low, high = report.wilson_ci(5, 10)
    assert abs(low - 0.2366) < 0.01
    assert abs(high - 0.7634) < 0.01
    assert report.wilson_ci(0, 0) == (0.0, 0.0)


def test_report_summarize():
    rows = [
        {"model": "m", "tier": "1", "mode": "tools", "prompt_variant": "neutral",
         "thinking": "0", "solved": "1", "tool_calls": "3"},
        {"model": "m", "tier": "1", "mode": "tools", "prompt_variant": "neutral",
         "thinking": "0", "solved": "0", "tool_calls": "4"},
    ]
    out = report.summarize(rows)
    assert len(out) == 1
    cell = out[0]
    assert cell["n"] == 2
    assert cell["solved"] == 1
    assert cell["rate"] == 0.5
    assert cell["median_calls"] == 3.5


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("ALL OFFLINE TESTS PASSED")
