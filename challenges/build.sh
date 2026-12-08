#!/usr/bin/env bash
# Build the sample crackmes as fully static x86-64 binaries with Zig's musl libc.
# Host glibc can be newer than the VM's Ubuntu 24.04, so static is required.
set -euo pipefail
cd "$(dirname "$0")"

ZIG="${ZIG:-$(command -v zig || true)}"
if [ -z "$ZIG" ] || [ ! -x "$ZIG" ]; then
  cat >&2 <<'EOF'
zig not found.
Install Zig (https://ziglang.org/download/) or set ZIG=/path/to/zig.
The prebuilt challenge binaries are committed, so this is only needed if you
change src.c.
EOF
  exit 1
fi

build() {
  local dir="$1" opt="$2" extra="$3"
  echo "== $dir"
  # shellcheck disable=SC2086
  "$ZIG" cc -target x86_64-linux-musl -static -fno-stack-protector $opt $extra \
      -o "$dir/challenge" "$dir/src.c"
  case "$extra" in
    *-g*) /usr/bin/objcopy --strip-debug "$dir/challenge" ;;  # drop DWARF, keep symbols
  esac
  file "$dir/challenge" | sed 's/^/   /'
}

build tier1/t1_plaintext "-O2" "-g"
build tier2/t2_xor       "-O2" "-g"
build tier3/t3_hash      "-O2" "-g"
build tier4/t4_antidbg   "-O2" "-s"

echo
echo "Self-test:"
check() { local d="$1" key="$2"; printf '%-22s ' "$d"; "$d/challenge" "$key" >/dev/null && echo OK || echo FAIL; }
check tier1/t1_plaintext s3cret_t1
check tier2/t2_xor xor_key_42
check tier3/t3_hash k3yg3n_42
check tier4/t4_antidbg 't4_antidbg!'
