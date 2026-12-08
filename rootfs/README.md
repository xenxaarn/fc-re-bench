# rootfs artifacts

This directory is populated by scripts; the large files are **not** committed.

```bash
./scripts/fetch_firecracker.sh   # firecracker + vmlinux
./scripts/fetch_rootfs.sh        # rootfs.ext4 + rootfs.base.ext4
```

Expected contents after setup:

| file | purpose |
|---|---|
| `firecracker` | symlink to the Firecracker vX.Y.Z binary |
| `vmlinux` | symlink to the CI kernel |
| `rootfs.ext4` | assembled Ubuntu 24.04 sandbox image |
| `rootfs.base.ext4` | pristine reflink copy, copied per run |
| `parts/` | downloaded release chunks, grouped by release tag |
| `.release-tag` | release tag the image came from |

`rootfs.ext4` is 24 GiB sparse (about 5 GiB on disk). The base copy is made with
`cp --reflink=auto`; btrfs or XFS makes that instant.
