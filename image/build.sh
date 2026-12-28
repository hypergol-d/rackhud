#!/usr/bin/env bash
# Copyright (c) 2026 HyprMini; MIT
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
usage() { echo 'Usage: build.sh --debs DIR --out FILE.img [--factory] [--extra PKG...]'; }
debs= out= factory=0
extra=()
while (($#)); do
    case $1 in
        --help|-h) usage; exit 0;;
        --debs) debs=${2:?missing deb directory}; shift;;
        --out) out=${2:?missing output filename}; shift;;
        --factory) factory=1;;
        --extra)
            shift
            [[ $# -gt 0 && $1 != --* ]] || { usage >&2; exit 2; }
            while (($#)) && [[ $1 != --* ]]; do
                [[ $1 =~ ^[a-z0-9][a-z0-9+.-]+$ ]] || { echo "Invalid apt package: $1" >&2; exit 2; }
                extra+=("$1"); shift
            done
            continue;;
        *) usage >&2; exit 2;;
    esac
    shift
done
[[ -d $debs && $out == *.img ]] || { usage >&2; exit 2; }
debs=$(realpath -- "$debs")
out=$(realpath -ms -- "$out")
[[ -d $(dirname -- "$out") ]] || { echo 'Output directory does not exist' >&2; exit 2; }
base_name=2026-12-24-raspios-trixie-arm64.img
base="$here/cache/$base_name"
hash=fd98e948713b5484e6a2d42bdffd994af2ddffabff0c0af6178d0792328f9278
case "$out" in "$here/cache/"*) echo 'Cannot write outputs into the base cache' >&2; exit 2;; esac
# Avoid aliases through symlinked parent directories too.
[[ $(realpath -- "$(dirname -- "$out")") != "$(realpath -- "$here/cache")"* ]] || exit 2
[[ $out != *$'\n'* && $out != *\\* ]] || { echo 'Output filename cannot contain newline or backslash' >&2; exit 2; }
check_output() {
    local name
    for name in "$out" "$out.sha256" "$out.manifest" "$out.fidelity.tsv"; do
        [[ ! -e $name && ! -L $name ]] || { echo "Output already exists: $name" >&2; exit 2; }
    done
}
check_output
shopt -s nullglob
packages=("$debs"/*.deb)
((${#packages[@]})) || { echo 'No .deb files in --debs directory' >&2; exit 2; }
for package in "${packages[@]}"; do
    [[ -f $package && ! -L $package ]] || { echo "Not a regular .deb: $package" >&2; exit 2; }
done
while [[ ! -f $base.ok ]]; do
    echo "Waiting for ${base##*/}.ok" >&2
    sleep 15
done
[[ -f $base && $(stat -c %s -- "$base") == 5821693952 ]] || { echo 'Missing/truncated base' >&2; exit 1; }
printf '%s  %s\n' "$hash" "$base" | sha256sum -c -
local_tools=localhost/rackhud-image-tools
podman image exists "$local_tools" || podman build --arch amd64 --target tools -t "$local_tools" -f "$here/Containerfile" "$here"
mkdir -p "$here/cache/apt-arm64"
exec 9>"$here/cache/build.lock"
flock 9
scratch=$(mktemp -d "${TMPDIR:-/tmp}/rackhud-image.XXXXXXXX")
publish=$(mktemp -d "$(dirname -- "$out")/.rackhud-output.XXXXXXXX")
cid="$scratch/container.cid"
cleanup() {
    if [[ -s $cid ]]; then podman rm -f --cidfile "$cid" >/dev/null 2>&1 || true; fi
    rm -rf -- "$scratch" "$publish"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cp --reflink=auto --sparse=always -- "$base" "$publish/image.img"
podman run --rm --cidfile "$cid" --privileged --device /dev/fuse \
    --volume "$here:/pipeline:ro" --volume "$debs:/debs:ro" \
    --volume "$scratch:/work" --volume "$publish:/output" \
    --volume "$here/cache/apt-arm64:/apt-cache" --volume "$base:/base.img:ro" \
    "$local_tools" /bin/bash /pipeline/build-root.sh "$base_name" "$hash" "$factory" "${extra[@]}"
# Link without overwriting any file/device. The image is the final commit marker.
name=${out##*/}
(cd "$publish"; ln image.img "$name.tmp-for-hash"; sha256sum -- "$name.tmp-for-hash" | python3 -c 'import sys; print(sys.stdin.readline().split()[0]+"  "+sys.argv[1])' "$name" > image.sha256)
for suffix in manifest fidelity.tsv sha256; do ln -T -- "$publish/image.$suffix" "$out.$suffix"; done
ln -T -- "$publish/image.img" "$out"
printf 'Built %s\n' "$out"
