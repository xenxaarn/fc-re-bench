#!/usr/bin/env bash
# Fetch the relocatable radare2 used by the guest tool runner.
# The released sandbox image ships r2 symlinks pointing into a deleted /tmp
# build tree, so we carry an official radare2 .deb in the workspace drive.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/harness/guest_bundle/radare2"
VER="${R2_DEB_VERSION:-6.2.6}"

if [ -x "$DEST/usr/bin/radare2" ]; then
  echo "radare2 bundle already present: $DEST"
  exit 0
fi
for bin in ar tar curl; do
  command -v "$bin" >/dev/null || { echo "missing dependency: $bin" >&2; exit 1; }
done

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
URL="https://github.com/radareorg/radare2/releases/download/${VER}/radare2_${VER}_amd64.deb"
echo "GET $URL"
curl -fL --retry 6 --retry-delay 4 -o "$TMP/r2.deb" "$URL"

mkdir -p "$DEST"
(
  cd "$DEST"
  ar x "$TMP/r2.deb"
  tar -xf data.tar.*
  rm -f debian-binary control.tar.* data.tar.*
)

echo -n "r2: "
LD_LIBRARY_PATH="$DEST/usr/lib" "$DEST/usr/bin/radare2" -v | head -1
echo "installed: $DEST"
