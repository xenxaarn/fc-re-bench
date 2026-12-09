"""Firecracker microVM controller with a serial-console RPC channel."""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import config


class VMError(RuntimeError):
    pass


class SerialConsole:
    """Line-oriented guest serial console attached to Firecracker stdin/stdout."""

    def __init__(self, proc: subprocess.Popen, log_path: Path):
        self.proc = proc
        self.buf = bytearray()
        self.cursor = 0
        self.eof = False
        self.cond = threading.Condition()
        self.log = open(log_path, "wb")
        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()

    def _reader(self):
        while True:
            chunk = self.proc.stdout.read(4096)
            if not chunk:
                break
            with self.cond:
                self.buf.extend(chunk)
                self.log.write(chunk)
                self.log.flush()
                # keep the window bounded
                if len(self.buf) > 4 * 1024 * 1024:
                    drop = len(self.buf) - 2 * 1024 * 1024
                    del self.buf[:drop]
                    self.cursor = max(0, self.cursor - drop)
                self.cond.notify_all()
        with self.cond:
            self.eof = True
            self.cond.notify_all()

    def send(self, data: bytes):
        if self.proc.stdin is None or self.proc.stdin.closed:
            raise VMError("serial stdin closed")
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def _search_locked(self, pattern: bytes):
        return self.buf.find(pattern, self.cursor)

    def expect(self, pattern: bytes, timeout: float) -> bytes:
        deadline = time.time() + timeout
        with self.cond:
            while True:
                idx = self._search_locked(pattern)
                if idx >= 0:
                    end = idx + len(pattern)
                    out = bytes(self.buf[self.cursor:end])
                    self.cursor = end
                    return out
                if self.eof:
                    raise VMError("serial EOF while waiting for %r" % pattern)
                left = deadline - time.time()
                if left <= 0:
                    raise VMError("timeout waiting for %r" % pattern)
                self.cond.wait(min(left, 0.5))

    def expect_re(self, pattern, timeout: float):
        rx = re.compile(pattern)
        deadline = time.time() + timeout
        with self.cond:
            while True:
                m = rx.search(self.buf, self.cursor)
                if m:
                    self.cursor = m.end()
                    return m
                if self.eof:
                    raise VMError("serial EOF while waiting for %r" % pattern)
                left = deadline - time.time()
                if left <= 0:
                    raise VMError("timeout waiting for %r" % pattern)
                self.cond.wait(min(left, 0.5))

    def rpc(self, command: str, timeout: float = 120.0, nonce: str = "") -> tuple[int, str]:
        if not nonce:
            nonce = os.urandom(6).hex()
        b64 = base64.b64encode(command.encode()).decode()
        begin = ("@@B%s@@" % nonce).encode()
        end_re = rb"@@E" + nonce.encode() + rb":(\d+)@@"

        # The tty line discipline drops lines over ~4 KiB, so upload long
        # commands (e.g. an angr script) in chunks before running them.
        if len(b64) <= 2500:
            wire = (
                "echo %s | base64 -d > /tmp/rpc.sh; "
                "printf '\\n@@B%s@@\\n' %s; bash /tmp/rpc.sh 2>&1; "
                "printf '\\n@@E%s:%%s@@\\n' \"$?\"\n"
                % (b64, "%s", nonce, nonce)
            )
            self.send(wire.encode())
        else:
            lines = [": > /tmp/rpc.b64"]
            for i in range(0, len(b64), 3000):
                lines.append("printf '%%s\\n' '%s' >> /tmp/rpc.b64" % b64[i:i + 3000])
            lines += [
                "base64 -d /tmp/rpc.b64 > /tmp/rpc.sh",
                "printf '\\n@@B%s@@\\n' %s" % ("%s", nonce),
                "bash /tmp/rpc.sh 2>&1",
                "printf '\\n@@E%s:%%s@@\\n' \"$?\"" % nonce,
            ]
            for line in lines:
                self.send((line + "\n").encode())
                time.sleep(0.03)  # let the guest drain its 16550 FIFO

        self.expect(begin, timeout)
        start = self.cursor
        m = self.expect_re(end_re, timeout)
        text = bytes(self.buf[start:m.start()]).decode("utf-8", "replace")
        text = text.replace("\r\n", "\n").replace("\r", "")
        return int(m.group(1)), text

    def close(self):
        try:
            self.log.close()
        except Exception:  # noqa: BLE001
            pass


class MicroVM:
    def __init__(self, challenge_dir: Path, mem_mib: int = config.VM_MEM_MIB,
                 vcpus: int = config.VM_VCPUS):
        self.challenge_dir = Path(challenge_dir)
        self.mem_mib = mem_mib
        self.vcpus = vcpus
        self.run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=config.RUNS_DIR))
        self.run_id = self.run_dir.name
        self.proc: subprocess.Popen | None = None
        self.console: SerialConsole | None = None
        self.rootfs = self.run_dir / "rootfs.ext4"
        self.workspace_img = self.run_dir / "workspace.img"
        self.config_path = self.run_dir / "vm_config.json"
        self.serial_log = self.run_dir / "serial.log"
        self.fc_log = self.run_dir / "firecracker.log"

    # ---------- image + config ----------
    def _build_workspace_image(self):
        staging = self.run_dir / "staging"
        staging.mkdir()
        src = self.challenge_dir / "challenge"
        if not src.exists():
            raise VMError("missing challenge binary: %s" % src)
        dst = staging / "challenge"
        shutil.copy2(src, dst)
        os.chmod(dst, 0o755)
        cfg = json.loads((self.challenge_dir / "meta.json").read_text())
        (staging / ".input_mode").write_text(cfg.get("input", "argv_or_stdin"))
        shutil.copy2(Path(__file__).parent / "guest_tools.py", staging / "guest_tools.py")
        os.chmod(staging / "guest_tools.py", 0o644)

        # radare2 is broken in the rootfs image (installed under /tmp and then
        # deleted), so carry a relocatable copy in the workspace drive.
        bundle = Path(__file__).parent / "guest_bundle" / "radare2"
        if bundle.exists():
            shutil.copytree(bundle, staging / "radare2", symlinks=True)
        size_mb = 160 if bundle.exists() else 64

        self.workspace_img.touch()
        subprocess.run(["truncate", "-s", "%dM" % size_mb, str(self.workspace_img)], check=True)
        subprocess.run(
            ["mke2fs", "-q", "-F", "-t", "ext4", "-E", "root_owner=0:0",
             "-d", str(staging), str(self.workspace_img)],
            check=True, capture_output=True,
        )

    def _write_config(self):
        cfg = {
            "boot-source": {
                "kernel_image_path": str(config.VMLINUX.resolve()),
                "boot_args": config.VM_BOOT_ARGS.replace(
                    "console=ttyS0", "console=ttyS0,115200"),
            },
            "drives": [
                {"drive_id": "rootfs", "path_on_host": str(self.rootfs.resolve()),
                 "is_root_device": True, "is_read_only": False},
                {"drive_id": "workspace", "path_on_host": str(self.workspace_img.resolve()),
                 "is_root_device": False, "is_read_only": False},
            ],
            "machine-config": {
                "vcpu_count": self.vcpus,
                "mem_size_mib": self.mem_mib,
                "smt": False,
            },
            "logger": {
                "log_path": str(self.fc_log.resolve()),
                "level": "Warning",
                "show_level": False,
                "show_log_origin": False,
            },
        }
        self.config_path.write_text(json.dumps(cfg, indent=2))

    # ---------- lifecycle ----------
    def start(self, boot_timeout: float = 180.0):
        if not config.FIRECRACKER.exists():
            raise VMError("firecracker binary missing: %s" % config.FIRECRACKER)
        if not config.ROOTFS_BASE.exists():
            raise VMError("rootfs.base.ext4 missing: %s" % config.ROOTFS_BASE)

        subprocess.run(
            ["cp", "--reflink=auto", str(config.ROOTFS_BASE), str(self.rootfs)],
            check=True,
        )
        self._build_workspace_image()
        self._write_config()

        with open(self.fc_log, "ab") as fclog:
            self.proc = subprocess.Popen(
                [str(config.FIRECRACKER), "--no-api", "--config-file", str(self.config_path)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=fclog, bufsize=0,
            )
        self.console = SerialConsole(self.proc, self.serial_log)

        # wait for either the login prompt or an autologin shell
        try:
            m = self.console.expect_re(rb"(login:)|(root@[\w.-]+:[^#]*#)", boot_timeout)
            if m.group(1):
                self.console.send(b"root\n")
        except VMError:
            # not fatal: maybe autologin printed a different prompt; try handshake anyway
            pass

        nonce = os.urandom(4).hex()
        setup = (
            "export PS1=; export TERM=dumb; stty -echo -onlcr 2>/dev/null\n"
            "mkdir -p /workspace\n"
            "mountpoint -q /workspace || mount -t ext4 /dev/vdb /workspace\n"
            "chmod +x /workspace/challenge 2>/dev/null\n"
            "echo __RDY_%s__\n" % nonce
        )
        last_err = None
        for _ in range(4):
            try:
                self.console.send((setup + "\n").encode())
                self.console.expect(("__RDY_%s__" % nonce).encode(), 25)
                break
            except VMError as exc:
                last_err = exc
                self.console.send(b"\nroot\n")
                time.sleep(2)
        else:
            raise VMError("guest setup failed: %s" % last_err)

        rc, out = self.console.rpc("ls -la /workspace; cat /workspace/.input_mode", 30)
        if "challenge" not in out:
            raise VMError("workspace mount failed: %s" % out)
        ping = self.call("ping", timeout=45)
        if "guest ok" not in ping:
            raise VMError("guest_tools did not run: %s" % ping[:500])

    def stop(self):
        if self.console:
            try:
                self.console.send(b"poweroff -f\n")
            except Exception:  # noqa: BLE001
                pass
        if self.proc:
            try:
                self.proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if self.console:
            self.console.close()

    # ---------- guest calls ----------
    def call(self, op: str, args: dict | None = None, timeout: float = 120.0) -> str:
        if not self.console:
            raise VMError("VM not started")
        req = base64.b64encode(
            json.dumps({"op": op, "args": args or {}}).encode()
        ).decode()
        rc, out = self.console.rpc(
            "python3 /workspace/guest_tools.py %s" % req, timeout
        )
        out = out.strip()
        try:
            payload = json.loads(out)
        except json.JSONDecodeError:
            return "guest error (rc=%d):\n%s" % (rc, out[-2000:])
        if not payload.get("ok"):
            return "tool error: %s" % payload.get("error")
        return str(payload.get("result", ""))

    def cleanup(self, keep: bool = False):
        if keep:
            # keep the serial log and config, drop the multi-GB copies
            for path in (self.rootfs, self.workspace_img):
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
            shutil.rmtree(self.run_dir / "staging", ignore_errors=True)
            for name in ("firecracker.log",):
                try:
                    (self.run_dir / name).unlink()
                except FileNotFoundError:
                    pass
            return
        shutil.rmtree(self.run_dir, ignore_errors=True)
