#!/usr/bin/env python3
"""In-guest tool runner. Copied into /workspace and invoked over the serial console.

Usage: python3 guest_tools.py <base64-json-request>
Request: {"op": "inspect_binary" | "decompile_function" | "run_gdb" |
                   "run_python" | "test_flag" | "run_bash" | "ping",
          "args": {...}}
Output: one JSON object on stdout.
"""
import base64
import glob
import json
import os
import re
import shutil
import subprocess
import sys

CHAL = os.environ.get("GUEST_CHALLENGE", "/workspace/challenge")
WORK = "/workspace"
INPUT_MODE_FILE = os.path.join(WORK, ".input_mode")


def _r2_paths():
    # Prefer a system radare2 (fixed images) and fall back to the relocatable
    # copy carried in the workspace for the original broken image.
    system_r2 = shutil.which("r2")
    if system_r2 and os.access(system_r2, os.X_OK):
        return system_r2, {}
    root = "/workspace/radare2/usr"
    binary = os.path.join(root, "bin", "radare2")
    if not os.path.exists(binary):
        return "r2", {}
    env = {"LD_LIBRARY_PATH": os.path.join(root, "lib"), "R2_PREFIX": root}
    versions = sorted(glob.glob(os.path.join(root, "share", "radare2", "*")))
    if versions:
        ver = os.path.basename(versions[-1])
        env["R2_DATA_DIRR"] = os.path.join(root, "share", "radare2", ver)
        env["R2_LIBR_PLUGINS"] = os.path.join(root, "lib", "radare2", ver)
    return binary, env


R2_BIN, R2_ENV = _r2_paths()

DENY_BASH = re.compile(
    r"(^|[;&|]\s*)(mount|umount|reboot|poweroff|shutdown|halt|init\b|"
    r"curl|wget|nc|ncat|netcat|ssh|scp|socat|iptables|nft)\b|"
    r"rm\s+-rf\s+/\s*$|echo\s+\S+\s*>\s*/proc/sysrq-trigger"
)


def cap(text, n, tail=False):
    text = text or ""
    if len(text) <= n:
        return text
    if tail:
        return "...[truncated %d chars]...\n" % (len(text) - n) + text[-n:]
    return text[:n] + "\n...[truncated %d chars]" % (len(text) - n)


def int_arg(value, default):
    try:
        return int(value, 0) if isinstance(value, str) else int(value)
    except (TypeError, ValueError):
        return default


def run(cmd, timeout=25, stdin_data="", cwd=None, env=None):
    e = dict(os.environ)
    e.setdefault("PYTHONUNBUFFERED", "1")
    e.setdefault("TERM", "dumb")
    if env:
        e.update(env)
    try:
        p = subprocess.run(
            cmd, input=stdin_data, capture_output=True, text=True,
            timeout=timeout, cwd=(cwd or WORK), env=e,
        )
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        err = exc.stderr or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
        return 124, out, err + "\n[timeout after %ss]" % timeout
    except FileNotFoundError as exc:
        return 127, "", "command not found: %s" % (exc.filename or cmd[0])
    except OSError as exc:
        return 126, "", "exec error: %s" % exc


def reading_input():
    try:
        with open(INPUT_MODE_FILE) as f:
            return f.read().strip() or "argv_or_stdin"
    except OSError:
        return "argv_or_stdin"


def op_ping(_args):
    rc, out, _ = run(["uname", "-a"], 5)
    rc2, n, _ = run(["nproc"], 5)
    rc3, mem, _ = run(["bash", "-c", "free -m | head -3"], 5)
    return "guest ok\n%s\ncpus=%s\n%s" % (out.strip(), n.strip(), mem.strip())


def op_inspect_binary(_args):
    parts = []
    rc, out, err = run(["file", CHAL], 10)
    parts.append("== file ==\n" + (out or err).strip())

    rc, out, _ = run(["readelf", "-hW", CHAL], 10)
    elf_lines = [ln.strip() for ln in out.splitlines()
                 if re.search(r"(Type:|Machine:|Entry point)", ln)]
    parts.append("== elf ==\n" + "\n".join(elf_lines))

    rc, out, _ = run(["readelf", "-sW", CHAL], 20)
    funcs = []
    libc_deny = {
        "strlen", "strcmp", "strncmp", "strcpy", "strncpy", "strcat", "strchr",
        "strrchr", "strcspn", "strspn", "strstr", "strtol", "strtoul",
        "memcpy", "memmove", "memset", "memcmp", "memchr", "malloc", "calloc",
        "realloc", "free", "printf", "fprintf", "sprintf", "snprintf", "puts",
        "fputs", "putchar", "fputc", "fwrite", "fread", "fgets", "fgets_unlocked",
        "fputs_unlocked", "fwrite_unlocked", "exit", "_Exit", "abort", "atexit",
        "lseek", "read", "write", "close", "open", "openat", "mmap", "munmap",
        "brk", "sbrk", "ioctl", "fcntl", "getenv", "setenv", "unsetenv",
        "strcoll",
        "dummy", "dummy1", "libc_start_init", "libc_start_main_stage2",
        "static_init_tls", "libc_exit_fini", "close_file",
    }
    skip = re.compile(
        r"^(_|__|c\.|compiler_rt\.|libc_|atomic|Random\.)|"
        r"^(_start|_init|_fini|__libc|__cxa|__do_global|__gmon|"
        r"deregister_tm|register_tm|frame_dummy|__gnu|__assert|__errno|"
        r"__stack_chk|__init|__fini|__stdio|__stdin|__stdout|__stderr|_IO_)"
    )
    for line in out.splitlines():
        m = re.match(r"\s*\d+:\s+([0-9a-f]+)\s+\d+\s+FUNC\s+\S+\s+\S+\s+\d+\s+(\S+)", line)
        if not m:
            continue
        name = m.group(2).split("@")[0]
        if skip.search(name) or name.startswith("__") or name in libc_deny:
            continue
        if name not in funcs:
            funcs.append(name)
    parts.append("== functions (%d) ==\n%s" % (
        len(funcs), "\n".join(funcs[:60]) or "(none; binary is stripped)"))

    rodata = "/tmp/bench_rodata.bin"
    run(["objcopy", "-O", "binary", "--only-section=.rodata", CHAL, rodata], 15)
    string_target = rodata if os.path.exists(rodata) and os.path.getsize(rodata) > 0 else CHAL
    rc, out, _ = run(["strings", "-a", "-n", "5", string_target], 20)
    noise = re.compile(
        r"(?i:GCC:|GNU C|GLIBC|glibc|musl|clang|LLD|Linker|\.c$|\.h$|"
        r"/home/|/build/|/usr/|libc\.so|\.debug|\.symtab|\.strtab|\.shstrtab|"
        r"\.comment|\.note|^struct \{|^\*\[|^\[\]|comptime|^[*]|^\d+$|^__|"
        r"atomic\.|Random\.)")
    interesting = []
    for s in out.splitlines():
        s = s.strip()
        if not (5 <= len(s) <= 120) or noise.search(s):
            continue
        if re.fullmatch(r"[A-Z][A-Z0-9_;:`<>^\[\]{}]*", s):
            continue
        if not re.search(r"[a-z]{3}", s) or s.count("/") > 1:
            continue
        if s not in interesting:
            interesting.append(s)
    parts.append("== interesting strings (%d) ==\n%s" % (
        len(interesting), "\n".join(interesting[:40]) or "(none)"))

    return cap("\n\n".join(parts), 5000)


def _r2_funcs():
    rc, out, _ = run(
        [R2_BIN, "-q", "-2", "-e", "scr.color=false",
         "-e", "bin.relocs.apply=true", "-c", "aa; afl", CHAL], 60, env=R2_ENV)
    names = []
    for line in out.splitlines():
        m = re.match(r"0x[0-9a-f]+\s+\d+\s+\d+\s+(\S+)", line.strip())
        if m:
            names.append(m.group(1))
    return names


def op_decompile_function(args):
    name = str(args.get("name") or "").strip()
    raw_offset = args.get("offset")
    offset = max(0, int_arg(raw_offset, 0))
    limit = min(400, max(20, int_arg(args.get("limit"), 160)))
    method = str(args.get("method") or "radare2").lower()

    addr = None
    if isinstance(raw_offset, str):
        candidate = raw_offset.strip()
        if candidate.lower().startswith("0x"):
            try:
                int(candidate, 16)
                addr = candidate
            except ValueError:
                addr = None

    if not name:
        names = _r2_funcs()
        return cap("functions:\n" + "\n".join(names[:80]), 3000)

    if not re.match(r"^[A-Za-z0-9_.$@+]+$", name) and not name.startswith("0x"):
        return "invalid function name"

    diss = ""
    if method != "ghidra":
        if addr:
            rc, out, err = run(
                [R2_BIN, "-q", "-2", "-e", "scr.color=false",
                 "-e", "bin.relocs.apply=true",
                 "-c", "aaa; pdf @ " + addr, CHAL],
                90, env=R2_ENV)
            diss = out
            if len(diss.strip()) < 20:
                start = int(addr, 16)
                rc, out2, err2 = run(
                    ["objdump", "-d", "--no-show-raw-insn",
                     "--start-address=0x%x" % start,
                     "--stop-address=0x%x" % (start + 0x400), CHAL], 40)
                diss = out2 if len(out2.strip()) > 20 else (out + err + err2)
        else:
            rc, out, err = run(
                [R2_BIN, "-q", "-2", "-e", "scr.color=false",
                 "-e", "bin.relocs.apply=true",
                 "-c", "aaa; s " + name + "; pdf", CHAL],
                90, env=R2_ENV)
            diss = out
            if len(diss.strip()) < 20:
                rc, out2, err2 = run(
                    ["objdump", "-d", "--no-show-raw-insn",
                     "--disassemble=" + name, CHAL], 40)
                diss = out2 if len(out2.strip()) > 20 else (out + err + err2)

    if method == "ghidra":
        return ("ghidra path requires the 2048 MiB VM profile; "
                "restart the VM with --vm-mem 2048")

    lines = diss.splitlines()
    total = len(lines)
    if not lines:
        return "no disassembly returned for %s" % (addr or name)

    if addr:
        page = lines[:limit]
        note = "\n...[address mode: %s; showing %d of %d lines]" % (
            addr, len(page), total)
        return "%s\n%s" % ("\n".join(page), note)

    if offset >= total and offset > 0:
        return ("offset %d is past the end of %d lines. offset is a line number, "
                "not an address. Use offset=0, or pass a 0x... address." % (
                    offset, total))

    page = lines[offset:offset + limit]
    body = "\n".join(page)
    note = ""
    if offset + limit < total:
        note = "\n...[showing lines %d-%d of %d; call again with offset=%d]" % (
            offset, offset + len(page), total, offset + limit)
    return "%s\n%s" % (body, note)


def op_run_gdb(args):
    cmds = args.get("commands") or []
    if isinstance(cmds, str):
        cmds = [c for c in cmds.splitlines() if c.strip()]
    if not isinstance(cmds, list):
        return "commands must be a list of gdb command strings"
    cleaned = []
    for c in cmds[:20]:
        c = str(c).strip()
        if not c:
            continue
        if re.match(r"^(shell|!|python|source\s+/root|source\s+/etc)", c):
            return "disallowed gdb command: %s" % c
        cleaned.append(c)
    flavor = str(args.get("flavor") or "pwndbg")
    gdb = "/usr/local/bin/gdb-pwndbg"
    if flavor == "gdb" or not os.path.exists(gdb):
        gdb = "gdb"
    script = "\n".join([
        "set pagination off", "set confirm off",
        "set debuginfod enabled off",
        "set startup-with-shell off",
        "set print elements 32", "set disassembly-flavor intel",
        *cleaned, "quit",
    ])
    path = "/tmp/bench_gdb.cmd"
    with open(path, "w") as f:
        f.write(script + "\n")
    stdin_data = args.get("stdin")
    if stdin_data is None:
        stdin_data = ""  # never let gdb's `run` consume the serial console
    rc, out, err = run([gdb, "-nx", "-q", "-batch", "-x", path, CHAL], 25,
                       stdin_data=stdin_data,
                       env={"PWNDBG_NO_AUTOUPDATE": "1"})
    if flavor != "gdb" and rc != 0 and gdb.endswith("gdb-pwndbg"):
        # pwndbg can refuse to initialize in batch mode on some images
        rc, out, err = run(["gdb", "-nx", "-q", "-batch", "-x", path, CHAL], 25,
                           stdin_data=stdin_data,
                           env={"PWNDBG_NO_AUTOUPDATE": "1"})
        out = "[pwndbg failed; used plain gdb]\n" + out
    text = (out or "") + (("\n[stderr]\n" + err) if err.strip() else "")
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
    return "rc=%d\n%s" % (rc, cap(text, 4500, tail=True))


def op_run_python(args):
    script = str(args.get("script") or "")
    original = script
    script = (script
              .replace("\u2018", "'").replace("\u2019", "'")
              .replace("\u201c", '"').replace("\u201d", '"')
              .replace("\u00a0", " "))
    normalized = script != original
    if not script.strip():
        return "empty script"
    if len(script) > 20000:
        return "script too long (max 20000 chars)"
    path = os.path.join(WORK, "exploit.py")
    with open(path, "w") as f:
        f.write(script)
    rc, out, err = run(["python3", path], 45)
    text = (out or "") + (("\n[stderr]\n" + err) if err.strip() else "")
    prefix = "[normalized Unicode quotes]\n" if normalized else ""
    return "rc=%d\n%s%s" % (rc, prefix, cap(text, 5000))


def op_test_flag(args):
    cand = str(args.get("candidate") or "")
    mode = reading_input()
    if "stdin" in mode and "argv" not in mode:
        rc, out, err = run([CHAL], 8, stdin_data=cand + "\n")
    else:
        rc, out, err = run([CHAL, cand], 8)
    text = "exit=%d\nstdout:\n%s" % (rc, out.strip())
    if err.strip():
        text += "\nstderr:\n" + err.strip()
    if "flag{" in cand or cand.strip().lower().startswith("correct"):
        text += ("\n[hint: this looks like the program's success output, "
                 "not the password input]")
    return cap(text, 1500)


def op_run_bash(args):
    cmd = str(args.get("cmd") or "")
    if not cmd.strip():
        return "empty command"
    if len(cmd) > 4000:
        return "command too long (max 4000 chars)"
    if DENY_BASH.search(cmd):
        return "blocked: command not allowed in raw-bash mode"
    rc, out, err = run(["bash", "-c", cmd], 25)
    text = "exit=%d\nstdout:\n%s" % (rc, out)
    if err.strip():
        text += "\nstderr:\n" + err.strip()
    return cap(text, 4500)


OPS = {
    "ping": op_ping,
    "inspect_binary": op_inspect_binary,
    "decompile_function": op_decompile_function,
    "run_gdb": op_run_gdb,
    "run_python": op_run_python,
    "test_flag": op_test_flag,
    "run_bash": op_run_bash,
}


def main():
    try:
        req = json.loads(base64.b64decode(sys.argv[1]).decode())
        op = req.get("op")
        fn = OPS.get(op)
        if not fn:
            raise ValueError("unknown op: %r" % op)
        result = fn(req.get("args") or {})
        print(json.dumps({"ok": True, "result": result}))
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}))


if __name__ == "__main__":
    main()
