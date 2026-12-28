#!/usr/bin/env bash
# Copyright (c) 2026 HyprMini; MIT
set -euo pipefail
usage() { echo 'Usage: boot-test.sh FILE.img'; }
if [[ ${1:-} == --help || ${1:-} == -h ]]; then usage; exit 0; fi
[[ $# == 1 && -f $1 && ! -L $1 ]] || { usage >&2; exit 2; }
source_img=$(realpath -- "$1")
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
vm=localhost/rackhud-image-vm
kernel=localhost/rackhud-image-kernel
podman image exists "$vm" || podman build --arch amd64 --target vm -t "$vm" -f "$here/Containerfile" "$here"
podman image exists "$kernel" || podman build --arch arm64 -t "$kernel" -f "$here/Kernel.Containerfile" "$here"
proof=$(mktemp -d "${TMPDIR:-/tmp}/rackhud-boot.XXXXXXXX")
work=$(mktemp -d "${TMPDIR:-/tmp}/rackhud-vm.XXXXXXXX")
cleanup() {
    if [[ -s $work/container.cid ]]; then podman rm -f --cidfile "$work/container.cid" >/dev/null 2>&1 || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
printf 'Proof directory: %s\n' "$proof"
# The arm64 package container provides the kernel artifacts, not guest config.
podman run --rm --platform linux/arm64 "$kernel" \
    tar -c -C / boot usr/lib/modules > "$work/kernel.tar"
podman run --rm --cidfile "$work/container.cid" --privileged --device /dev/fuse --network host \
    --volume "$source_img:/input.img:ro" --volume "$here:/pipeline:ro" \
    --volume "$proof:/proof" --volume "$work:/work" \
    --env RACKHUD_VM_TIMEOUT --env RACKHUD_VM_HOLD_SECONDS --env RACKHUD_VM_PORTS --env RACKHUD_VM_REBOOT \
    "$vm" bash /pipeline/vm-prepare.sh
