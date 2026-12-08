#!/usr/bin/env bash
# Fetch + assemble the cyber-sandbox rootfs and create the btrfs reflink base.
#
#   ./scripts/fetch_rootfs.sh                  # latest release
#   FC_ROOTFS_TAG=rootfs-YYYYMMDD-HHMM ./scripts/fetch_rootfs.sh
#
# Reuses rootfs.ext4 if it is valid and was built from the same release tag.
set -euo pipefail
cd "$(dirname "$0")/../rootfs"

REPO="${FC_ROOTFS_REPO:-xenxaarn/cyber-sandbox-image}"
TAG="${FC_ROOTFS_TAG:-}"
API="https://api.github.com/repos/$REPO/releases"

for bin in curl jq tar zstd cat; do
  command -v "$bin" >/dev/null || { echo "missing dependency: $bin" >&2; exit 1; }
done

if [ -z "$TAG" ]; then
  REL_JSON=$(curl -fsSL "$API/latest")
  TAG=$(printf '%s' "$REL_JSON" | jq -r '.tag_name // empty')
  [ -n "$TAG" ] || { echo "could not resolve latest release" >&2; exit 1; }
else
  REL_JSON=$(curl -fsSL "$API/tags/$TAG")
fi
echo "release: $TAG"

STAMP=".release-tag"
if [ -f rootfs.ext4 ] && [ -f "$STAMP" ] && [ "$(cat "$STAMP")" = "$TAG" ] \
   && dumpe2fs -h rootfs.ext4 >/dev/null 2>&1; then
  echo "rootfs.ext4 already present for $TAG"
else
  mkdir -p parts
  while IFS=$'\t' read -r name size url; do
    [ -n "$name" ] || continue
    have=0
    [ -f "parts/$name" ] && have=$(stat -c%s "parts/$name")
    if [ "$have" -ne "$size" ]; then
      echo "GET $name ($have/$size)"
      curl -fL --http1.1 --retry 8 --retry-delay 5 --retry-all-errors \
           --connect-timeout 30 -C - -o "parts/$name" "$url"
    fi
    have=$(stat -c%s "parts/$name")
    [ "$have" -eq "$size" ] || { echo "size mismatch: $name" >&2; exit 1; }
  done < <(printf '%s' "$REL_JSON" | jq -r \
      '.assets[] | select(.name | test("^rootfs\\.ext4\\.tar\\.zst\\.part-")) | "\(.name)\t\(.size)\t\(.browser_download_url)"')

  echo "Extracting sparse image..."
  cat parts/rootfs.ext4.tar.zst.part-* | tar --sparse -I zstd -xf -
  printf '%s\n' "$TAG" > "$STAMP"
fi

echo "rootfs.ext4 apparent=$(stat -c%s rootfs.ext4) disk=$(du -h rootfs.ext4 | cut -f1)"
if [ ! -f rootfs.base.ext4 ]; then
  cp --reflink=auto rootfs.ext4 rootfs.base.ext4 && echo "base created"
fi
echo "ROOTFS DONE ($TAG)"
