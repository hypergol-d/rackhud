#!/bin/bash
# SPDX-License-Identifier: MIT
# The kiosk launcher in a real labwc desktop, inside a container. Nothing opens on this computer's screen.
#   tests/session/run.sh      screenshots land in tests/session/shots
set -euo pipefail
cd "$(dirname "$0")/../.."
image=localhost/rackhud-session-test
work=$(mktemp -d "${TMPDIR:-/tmp}/rackhud-session-run.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/config" "$work/shots"
if ! podman image exists "$image"; then
  podman build --platform linux/amd64 -t "$image" - <<'EOF'
FROM docker.io/library/debian:trixie-slim
RUN apt-get update -qq && apt-get install -y --no-install-recommends chromium labwc grim wlr-randr dbus-x11 \
    python3 ca-certificates desktop-file-utils libgtk-3-bin libglib2.0-bin swayidle wtype xdg-user-dirs
EOF
fi
# Raspberry Pi OS's own window manager settings, read from the base image.
base=image/cache/2026-12-24-raspios-trixie-arm64.img
read -r _ _ offset _ < <(python3 image/partitions.py "$base")
debugfs -R 'cat /etc/xdg/labwc/rc.xml' "$base?offset=$offset" > "$work/config/rc.xml" 2>/dev/null
grep -q '<openbox_config' "$work/config/rc.xml"
podman run --rm --platform linux/amd64 --network none --shm-size=256m \
  -e HOME=/scratch/home -e XDG_RUNTIME_DIR=/scratch/run -e RACKHUD_HEADLESS_TEST=1 \
  -v "$PWD:/repo:ro" -v "$work/config:/pi-config:ro" -v "$work/shots:/shots" \
  "$image" dbus-run-session -- sh /repo/tests/session/headless.sh
mkdir -p tests/session/shots
cp "$work"/shots/*.png tests/session/shots/
