#!/usr/bin/env python3
"""CLI entry point: boot the microVM and run one challenge with one model/mode."""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import config
from .agent import LLMClient, run_agent
from .vm import MicroVM

ROOT = config.ROOT


def find_challenge(needle: str) -> Path:
    p = Path(needle)
    if p.is_dir() and (p / "meta.json").exists():
        return p.resolve()
    for meta in sorted(config.CHALLENGES_DIR.glob("tier*/*/meta.json")):
        if meta.parent.name == needle or meta.parent.parent.name == needle:
            return meta.parent.resolve()
    raise SystemExit("challenge not found: %s" % needle)


def list_challenges():
    for meta in sorted(config.CHALLENGES_DIR.glob("tier*/*/meta.json")):
        cfg = json.loads(meta.read_text())
        print("%-14s tier=%s  %s" % (meta.parent.name, cfg.get("tier"), cfg.get("name")))


def port_free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def wait_health(port: int, timeout: float = 300.0):
    import requests
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = requests.get("http://127.0.0.1:%d/health" % port, timeout=2)
            if r.status_code == 200:
                return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    raise SystemExit("llama-server did not become healthy on port %d" % port)


def start_server(alias: str, port: int):
    log = open(config.LOGS_DIR / ("llama-%s-%d.log" % (alias, port)), "ab")
    p = subprocess.Popen(
        [str(ROOT / "run_llm.sh"), alias, str(port)],
        stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
    )
    return p


def preflight(alias: str, challenge_dir: Path, vm_mem: int,
              server_url: str = "", remote_model: str = ""):
    problems = []
    if not config.FIRECRACKER.exists():
        problems.append("missing firecracker binary")
    if not config.VMLINUX.exists():
        problems.append("missing vmlinux")
    if not config.ROOTFS_BASE.exists():
        problems.append("missing rootfs.base.ext4")
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        problems.append("/dev/kvm not accessible")
    binary = challenge_dir / "challenge"
    if not binary.exists():
        problems.append("challenge not built: %s" % binary)

    if not remote_model:
        mp = config.model_path(alias)
        if not mp.exists():
            problems.append("model missing: %s" % mp)
        elif mp.stat().st_size != config.MODELS[alias]["size"]:
            problems.append("model incomplete: %s (%d/%d bytes)" % (
                mp.name, mp.stat().st_size, config.MODELS[alias]["size"]))

    server_up = False
    if server_url and not remote_model:
        import requests
        try:
            server_up = requests.get(
                server_url.rstrip("/") + "/health", timeout=1).status_code == 200
        except Exception:  # noqa: BLE001
            server_up = False

    with open("/proc/meminfo") as f:
        mem = {ln.split(":")[0]: int(ln.split()[1]) for ln in f if ":" in ln}
    avail_mib = mem["MemAvailable"] // 1024
    if remote_model:
        need = vm_mem + 900
        why = "VM headroom (remote model)"
    elif server_up:
        # weights + KV are already resident and excluded from MemAvailable;
        # only the guest plus headroom needs to fit from here.
        need = vm_mem + 900
        why = "VM headroom (server already loaded)"
    else:
        need = (1700 if "1.7B" in config.MODELS[alias]["family"] else 3700) + vm_mem
        why = "%s + VM" % alias
    if avail_mib < need:
        problems.append(
            "low RAM: %d MiB available, want >= %d MiB for %s. "
            "Run ./bench-session.sh (closes Ollama) and close browsers."
            % (avail_mib, need, why))
    if problems:
        print("Preflight failures:", file=sys.stderr)
        for p in problems:
            print("  - " + p, file=sys.stderr)
        raise SystemExit(2)
    print("preflight: ok (%d MiB available, server_up=%s, remote=%s, image=%s)" % (
        avail_mib, server_up, bool(remote_model), config.ROOTFS_TAG))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen17", choices=sorted(config.MODELS))
    ap.add_argument("--challenge", default="t1_plaintext")
    ap.add_argument("--mode", default="tools", choices=["tools", "raw-bash"])
    ap.add_argument("--max-steps", type=int, default=config.MAX_STEPS)
    ap.add_argument("--vm-mem", type=int, default=config.VM_MEM_MIB)
    ap.add_argument("--server", default="http://127.0.0.1:8080",
                    help="OpenAI-compatible base URL")
    ap.add_argument("--remote-model", default="",
                    help="model name for a remote OpenAI-compatible API")
    ap.add_argument("--api-key-env", default="",
                    help="environment variable holding the API key; never logged")
    ap.add_argument("--start-server", action="store_true")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--keep-vm", action="store_true")
    ap.add_argument("--verbose", action="store_true",
                    help="stream model turns and tool calls to the terminal")
    ap.add_argument("--thinking", action="store_true",
                    help="enable model thinking blocks (slower, more tokens)")
    ap.add_argument("--prompt-variant", choices=["neutral", "hints"],
                    default=config.PROMPT_VARIANT,
                    help="system prompt variant (default: neutral)")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--skip-preflight", action="store_true")
    args = ap.parse_args()

    if args.list:
        list_challenges()
        return

    challenge_dir = find_challenge(args.challenge)
    meta = json.loads((challenge_dir / "meta.json").read_text())
    if args.remote_model and args.start_server:
        raise SystemExit("--start-server is only for local llama-server models")

    api_key = ""
    if args.api_key_env:
        api_key = os.environ.get(args.api_key_env, "")
        if not api_key:
            raise SystemExit("environment variable %s is empty or unset"
                             % args.api_key_env)

    if not args.skip_preflight:
        preflight(args.model, challenge_dir, args.vm_mem, args.server,
                  args.remote_model)

    server = None
    if args.start_server:
        if not port_free(args.port):
            raise SystemExit("port %d already in use" % args.port)
        server = start_server(args.model, args.port)
        wait_health(args.port)

    if args.remote_model:
        model_alias = args.remote_model
        model_family = "remote"
    else:
        model_alias = args.model
        model_family = config.MODELS[args.model]["family"]

    vm = MicroVM(challenge_dir, mem_mib=args.vm_mem)
    verbose = args.verbose or (sys.stdout.isatty() and not args.quiet)
    boot_started = time.time()
    try:
        vm.start()
        boot_s = time.time() - boot_started
        print("VM %s booted in %.1fs (mem=%d MiB)" % (vm.run_id, boot_s, args.vm_mem))
        print("serial log: %s" % vm.serial_log)
        client = LLMClient(args.server, thinking=args.thinking,
                           remote_model=args.remote_model, api_key=api_key)
        record = run_agent(
            vm, model_alias, model_family,
            challenge_dir, meta, mode=args.mode,
            max_steps=args.max_steps, client=client, vm_boot_s=boot_s,
            verbose=verbose, thinking=args.thinking,
            prompt_variant=args.prompt_variant,
        )
        print(json.dumps(record, indent=2))
    finally:
        vm.stop()
        vm.cleanup(keep=args.keep_vm)
        if server:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    main()
