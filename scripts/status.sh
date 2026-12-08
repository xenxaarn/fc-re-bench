#!/usr/bin/env bash
# Download / readiness status.
cd "$(dirname "$0")/.." || exit 1

TAG=$(cat rootfs/.release-tag 2>/dev/null || echo "none")
printf '%-40s %s\n' "rootfs release" "$TAG"
printf '%-40s %12s\n' "rootfs chunks" \
  "$(find rootfs/parts -type f -name 'rootfs.ext4.tar.zst.part-*' -printf '%s\n' 2>/dev/null | awk '{s+=$1} END {print s+0}')"

for f in mlabonne_Qwen3-1.7B-abliterated-Q4_K_M.gguf:1107408832 \
         Phi-4-mini-instruct-abliterated.Q4_K_M.gguf:2491875424 \
         Huihui-Qwen3.5-4B-abliterated.Q4_K_M.gguf:2707514688; do
  n="${f%%:*}"; s="${f##*:}"
  printf '%-40s %12s / %12s\n' "$n" \
    "$(stat -c%s "models/$n" 2>/dev/null || echo 0)" "$s"
done

echo
if command -v systemctl >/dev/null 2>&1; then
  systemctl --user is-active fc-fetch-models fc-fetch-rootfs 2>/dev/null | paste -sd' '
fi
echo "extracted: $(ls -lh rootfs/rootfs.ext4 2>/dev/null | awk '{print $5}')  base: $(ls -lh rootfs/rootfs.base.ext4 2>/dev/null | awk '{print $5}')"
free -h | sed -n '2p'
