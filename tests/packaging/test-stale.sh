#!/bin/bash
# An update must really run its new code. Installs the built package over a copy whose version file
# has the same size and date but other contents, after Python has compiled that old copy as root.
set -euo pipefail
cd "$(dirname "$0")/../.."
podman run --rm -i -e WANT="$(cat VERSION)" -v "$PWD/packaging/out:/d:ro" docker.io/library/debian:trixie-slim bash -s <<'STALE'
set -eu
apt-get update -qq >/dev/null; apt-get install -y -qq python3 systemd >/dev/null 2>&1
export PYTHONPATH=/usr/lib/rackhud
F=/usr/lib/rackhud/rackhud/__init__.py
says() { python3 -c 'from rackhud import __version__ as v; print(v)'; }
inst() { dpkg --force-depends --force-confold -i /d/rackhud_*_all.deb >/tmp/log 2>&1 </dev/null || { cat /tmp/log; exit 1; }; }
inst
touch -r $F /tmp/date; sed -i "s/$WANT/9.9.9/" $F; touch -r /tmp/date $F
[ "$(says)" = 9.9.9 ]  # a compiled copy of the "old" version now exists
ls /usr/lib/rackhud/rackhud/__pycache__/__init__.* >/dev/null
inst
[ "$(says)" = "$WANT" ] || { echo "FAIL: still runs $(says)"; exit 1; }
echo "STALE TEST DONE: $WANT"
STALE
