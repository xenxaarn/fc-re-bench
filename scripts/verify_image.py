#!/usr/bin/env python3
"""Boot the configured rootfs and verify the guest toolchain without an LLM."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness import config  # noqa: E402
from harness.vm import MicroVM  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--challenge", default="t1_plaintext")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    chal = next(p.parent for p in config.CHALLENGES_DIR.glob("tier*/*/meta.json")
                if p.parent.name == args.challenge)
    print("image:  %s" % config.ROOTFS_TAG)
    print("challenge: %s" % chal)

    ok = True
    vm = MicroVM(chal, mem_mib=config.VM_MEM_MIB)
    try:
        t0 = time.time()
        vm.start()
        print("boot:   ok (%.1fs)" % (time.time() - t0))
        print(vm.call("ping", timeout=40).splitlines()[0])

        r2 = vm.call("run_bash", {
            "cmd": "command -v r2; r2 -v | head -2; ls -l \"$(command -v r2)\""
        }, timeout=60)
        print("\n--- radare2 ---\n" + r2)
        if "radare2" not in r2:
            ok = False

        pwndbg = vm.call("run_bash", {
            "cmd": "env -u PWNDBG_NO_AUTOUPDATE gdb-pwndbg -nx -q -batch "
                   "-ex version 2>&1 | head -8"
        }, timeout=90)
        print("\n--- pwndbg ---\n" + pwndbg)
        if "pwndbg: loaded" not in pwndbg and "Pwndbg" not in pwndbg:
            ok = False

        dis = vm.call("decompile_function", {"name": "main", "limit": 10},
                      timeout=150)
        print("\n--- decompile main (first lines) ---\n" +
              "\n".join(dis.splitlines()[:10]))

        flag = vm.call("test_flag", {"candidate": "s3cret_t1"}, timeout=20)
        print("\n--- test_flag ---\n" + flag)
        if "Correct!" not in flag:
            ok = False
    finally:
        vm.stop()
        vm.cleanup(keep=args.keep)
        if args.keep:
            print("run dir:", vm.run_dir)

    print("\n%s" % ("IMAGE OK" if ok else "IMAGE CHECKS FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
