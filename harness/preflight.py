#!/usr/bin/env python3
"""Environment sanity checks."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from harness import config  # noqa: E402


def line(ok, name, detail=""):
    print("%s %-28s %s" % ("OK  " if ok else "FAIL", name, detail))


def main():
    ok = True
    line(True, "project", str(config.ROOT))
    line(config.FIRECRACKER.exists(), "firecracker", str(config.FIRECRACKER))
    line(config.VMLINUX.exists(), "vmlinux", str(config.VMLINUX))
    line(config.ROOTFS_BASE.exists(), "rootfs.base.ext4",
         "%d bytes" % config.ROOTFS_BASE.stat().st_size if config.ROOTFS_BASE.exists() else "")
    line(os.access("/dev/kvm", os.R_OK | os.W_OK), "/dev/kvm", "accessible")

    for alias, meta in config.MODELS.items():
        p = config.model_path(alias)
        done = p.exists() and p.stat().st_size == meta["size"]
        line(done, "model " + alias, "%d/%d" % (
            p.stat().st_size if p.exists() else 0, meta["size"]))
        ok = ok and done

    with open("/proc/meminfo") as f:
        mem = {ln.split(":")[0]: int(ln.split()[1]) for ln in f if ":" in ln}
    avail = mem["MemAvailable"] // 1024
    line(avail > 4500, "free RAM", "%d MiB available (need >4500 for Phi/4B)" % avail)
    line(shutil.which("mke2fs") is not None, "mke2fs", shutil.which("mke2fs") or "")
    line(shutil.which("zstd") is not None, "zstd", shutil.which("zstd") or "")

    server = config.ROOT / "vendor/llama.cpp/build/bin/llama-server"
    line(server.exists(), "llama-server", str(server))

    for meta in sorted(config.CHALLENGES_DIR.glob("tier*/*/meta.json")):
        b = meta.parent / "challenge"
        line(b.exists(), "challenge " + meta.parent.name, str(b))
        ok = ok and b.exists()

    print("\n" + ("ALL OK" if ok else "SOME CHECKS FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
