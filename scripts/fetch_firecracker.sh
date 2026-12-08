#!/usr/bin/env bash
# Fetch a Firecracker release binary and a compatible CI kernel into rootfs/.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/rootfs"

FC_VERSION="${FC_VERSION:-1.18.0}"
KERNEL_URL="${FC_KERNEL_URL:-https://s3.amazonaws.com/spec.ccfc.min/firecracker-ci/20260501-42066df1eb5d-0/x86_64/vmlinux-6.1.168}"
KERNEL_NAME="$(basename "$KERNEL_URL")"
FC_DIR="release-v${FC_VERSION}-x86_64"
FC_BIN="$FC_DIR/firecracker-v${FC_VERSION}-x86_64"

fetch() {
  local url="$1" out="$2"
  if [ -s "$out" ]; then
    echo "have $out"
    return
  fi
  echo "GET $url"
  curl -fL --retry 8 --retry-delay 5 --retry-all-errors \
       --connect-timeout 30 -C - -o "$out" "$url"
}

if [ ! -x "$FC_BIN" ]; then
  fetch "https://github.com/firecracker-microvm/firecracker/releases/download/v${FC_VERSION}/firecracker-v${FC_VERSION}-x86_64.tgz" \
        "firecracker-v${FC_VERSION}-x86_64.tgz"
  tar -xzf "firecracker-v${FC_VERSION}-x86_64.tgz"
fi
chmod +x "$FC_BIN"
ln -sf "$FC_BIN" firecracker

fetch "$KERNEL_URL" "$KERNEL_NAME"
ln -sf "$KERNEL_NAME" vmlinux

echo -n "firecracker: "; ./firecracker --version | head -1
echo -n "kernel:      "; file -b vmlinux
echo "DONE"
