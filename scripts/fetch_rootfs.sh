#!/usr/bin/env bash
# Fetch + assemble the cyber-sandbox rootfs and create the btrfs reflink base.
#
#   ./scripts/fetch_rootfs.sh                  # pinned release + sha256
#   FC_ROOTFS_TAG=rootfs-YYYYMMDD-HHMM FC_ROOTFS_SHA256=<hex> ./scripts/fetch_rootfs.sh
#
# Reuses rootfs.ext4 if it is valid and was built from the same release tag.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/rootfs"

REPO="${FC_ROOTFS_REPO:-xenxaarn/cyber-sandbox-image}"
DEFAULT_TAG="rootfs-20261208-1738"
DEFAULT_SHA256="c6f98685b3aeb046554d2fe8b78846879138f18d5bb7975e1e44167ce95f42ed"
TAG="${FC_ROOTFS_TAG:-$DEFAULT_TAG}"
SHA256="${FC_ROOTFS_SHA256:-}"
API="https://api.github.com/repos/$REPO/releases"

for bin in curl jq tar zstd python3 sha256sum; do
  command -v "$bin" >/dev/null || { echo "missing dependency: $bin" >&2; exit 1; }
done

if [ "$TAG" = "$DEFAULT_TAG" ] && [ -z "$SHA256" ]; then
  SHA256="$DEFAULT_SHA256"
fi
if [ -z "$SHA256" ]; then
  echo "FC_ROOTFS_SHA256 is required when FC_ROOTFS_TAG is overridden" >&2
  exit 1
fi

REL_JSON=$(curl -fsSL "$API/tags/$TAG")
echo "release: $TAG"
echo "sha256:  $SHA256"

STAMP=".release-tag"
SAME=0
if [ -f rootfs.ext4 ] && [ -f "$STAMP" ] && [ "$(cat "$STAMP")" = "$TAG" ] \
   && dumpe2fs -h rootfs.ext4 >/dev/null 2>&1; then
  SAME=1
fi

if [ "$SAME" = 1 ]; then
  if [ ! -f rootfs.base.ext4 ]; then
    cp --reflink=auto rootfs.ext4 rootfs.base.ext4 && echo "base created"
  fi
  echo "rootfs.ext4 already present for $TAG"
  exit 0
fi

PARTS_DIR="parts/$TAG"
mkdir -p "$PARTS_DIR"
while IFS=$'\t' read -r name size url; do
  [ -n "$name" ] || continue
  have=0
  [ -f "$PARTS_DIR/$name" ] && have=$(stat -c%s "$PARTS_DIR/$name")
  if [ "$have" -ne "$size" ]; then
    echo "GET $name ($have/$size)"
    if ! python3 "$ROOT/scripts/dl_parallel.py" "$url" "$PARTS_DIR/$name" "$size" - 6; then
      echo "parallel download failed; falling back to curl"
      curl -fL --http1.1 --retry 8 --retry-delay 5 --retry-all-errors \
           --connect-timeout 30 -C - -o "$PARTS_DIR/$name" "$url"
    fi
  fi
  have=$(stat -c%s "$PARTS_DIR/$name")
  [ "$have" -eq "$size" ] || { echo "size mismatch: $name" >&2; exit 1; }
done < <(printf '%s' "$REL_JSON" | jq -r \
    '.assets[] | select(.name | test("^rootfs\\.ext4\\.tar\\.zst\\.part-")) | "\(.name)\t\(.size)\t\(.browser_download_url)"')

echo "verifying sha256..."
got=$(cat "$PARTS_DIR"/rootfs.ext4.tar.zst.part-* | sha256sum | awk '{print $1}')
if [ "$got" != "$SHA256" ]; then
  echo "sha256 mismatch: got $got want $SHA256" >&2
  exit 1
fi
echo "sha256 ok"

echo "Extracting sparse image..."
rm -f rootfs.ext4
cat "$PARTS_DIR"/rootfs.ext4.tar.zst.part-* | tar --sparse -I zstd -xf -
printf '%s\n' "$TAG" > "$STAMP"

echo "rootfs.ext4 apparent=$(stat -c%s rootfs.ext4) disk=$(du -h rootfs.ext4 | cut -f1)"
rm -f rootfs.base.ext4
cp --reflink=auto rootfs.ext4 rootfs.base.ext4 && echo "base created"
echo "ROOTFS DONE ($TAG)"
