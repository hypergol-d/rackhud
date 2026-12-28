#!/bin/sh
# Build the pinned offline Pulse distribution into a package staging root.
set -eu
usage() { echo 'Usage: build-tree.sh STAGING_ROOT [arm64|amd64]' >&2; exit 2; }
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || usage
root=$1
out=$root/opt/rackhud-pulse
arch=${2:-arm64}
case $arch in arm64) sha=1bbfd607ae0767d2b9c9dda12933a9a343a2e4c25c4b97cc63c73fba65ca0086;;
    amd64) sha=50333019933e6bb5e9b0e0689ec1e60f1d1a73d1e9dc873d9b1ea763b1937e2e;; *) usage;; esac
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
archive=${PULSE_CACHE_DIR:-$here/cache}/pulse-v6.11.1-linux-$arch.tar.gz
[ -f "$archive.ok" ] || { echo 'Wait for the verified Pulse release archive.' >&2; exit 1; }
printf '%s  %s\n' "$sha" "$archive" | sha256sum -c -
if [ -e "$out" ]; then
    [ -d "$out" ] && [ -z "$(ls -A -- "$out")" ] || { echo 'Output must be a new or empty directory.' >&2; exit 1; }
else
    mkdir -p -- "$out"
fi
# UI assets are embedded in bin/pulse. NAS models supported by Pulse use these
# same Linux binaries. The runner/helper binaries are not needed for monitoring.
set -- ./VERSION ./VERSION.sig ./VERSION.sshsig ./bin/pulse ./bin/pulse.sig ./bin/pulse.sshsig
for name in linux-amd64 linux-arm64 linux-armv7; do
    for suffix in '' .sig .sshsig; do set -- "$@" "./bin/pulse-agent-$name$suffix"; done
done
for name in install.sh install-container-agent.sh install-docker.sh; do
    for suffix in '' .sig .sshsig; do set -- "$@" "./scripts/$name$suffix"; done
done
tar --extract --gzip --file "$archive" --directory "$out" --no-same-owner -- "$@"
install -m 0644 "$here/LICENSE" "$out/LICENSE"
install -m 0755 "$here/../../src/systemd/rackhud-pulse-init" "$out/rackhud-pulse-init"
install -m 0644 "$here/../../src/rackhud/lab/pulse.py" "$out/pulse.py"
install -D -m 0644 "$here/../../src/systemd/rackhud-pulse.service" "$root/usr/lib/systemd/system/rackhud-pulse.service"
install -D -m 0644 "$here/LICENSE" "$root/usr/share/doc/rackhud-pulse/copyright"
printf 'Pulse %s tree: ' "$arch"
du -sh -- "$out"
