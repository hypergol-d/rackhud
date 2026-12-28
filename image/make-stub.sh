#!/usr/bin/env bash
# Copyright (c) 2026 HyprMini; MIT
set -euo pipefail
[[ $# == 1 && -d $1 ]] || { echo 'Usage: make-stub.sh SCRATCH_DIR' >&2; exit 2; }
[[ $(realpath "$1") == "$(realpath "${TMPDIR:?}")"/* ]] || { echo 'Use a directory in TMPDIR' >&2; exit 2; }
target=$(realpath "$1")
fixture=$(mktemp -d "$target/fixture.XXXXXXXX")
trap 'rm -rf -- "$fixture"' EXIT
pkg=$fixture/pkg
mkdir -p "$pkg/DEBIAN" "$pkg/usr/lib/systemd/system" "$pkg/usr/share/rackhud-stub"
printf '%s\n' 'Package: rackhud-image-stub' 'Version: 0.0.1' 'Architecture: all' \
    'Maintainer: HyprMini <support@hyprmini.com>' 'Depends: python3' \
    'Description: RackHUD image pipeline test fixture (do not ship)' > "$pkg/DEBIAN/control"
printf '%s\n' '#!/bin/sh' 'set -e' 'if [ "$1" = configure ]; then' \
    '    deb-systemd-helper enable rackhud-image-stub.service >/dev/null' 'fi' > "$pkg/DEBIAN/postinst"
chmod 755 "$pkg/DEBIAN/postinst"
printf '%s\n' '[Unit]' 'Description=RackHUD image test fixture' '[Service]' 'DynamicUser=yes' \
    'ExecStart=/usr/bin/python3 -m http.server --bind 127.0.0.1 --directory /usr/share/rackhud-stub 7800' \
    '[Install]' 'WantedBy=multi-user.target' > "$pkg/usr/lib/systemd/system/rackhud-image-stub.service"
printf '%s\n' '<!doctype html><title>RackHUD build fixture</title><h1>RackHUD build fixture</h1>' > "$pkg/usr/share/rackhud-stub/index.html"
mkdir -p "$target/debs"
podman run --rm --platform linux/amd64 -v "$fixture:/fixture:ro" -v "$target/debs:/debs" \
    docker.io/library/debian:trixie-slim dpkg-deb --root-owner-group --build /fixture/pkg /debs/rackhud-image-stub_0.0.1_all.deb
