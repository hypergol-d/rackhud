#!/bin/bash
# Build the RackHUD Debian packages. No root needed: dpkg-deb runs in a container.
#
#   packaging/build.sh [OUT_DIR]        default OUT_DIR: packaging/out
#
# rackhud        (all)    the setup app, web pages, kiosk launcher, small-screen firmware
# rackhud-pulse  (arm64)  the pinned Pulse server that does the monitoring
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=$(realpath -m "${1:-packaging/out}")
VERSION=$(cat VERSION)
PULSE_VERSION=6.11.1-1
MAINT="HyprMini <hello@hyprmini.com>"
STAGE=$(mktemp -d "${TMPDIR:-/tmp}/rackhud-pkg.XXXXXX")
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$OUT"
rm -f "$OUT"/rackhud_*_all.deb "$OUT"/rackhud-pulse_*_arm64.deb  # the image installs every package in here

need() { [ -e "$1" ] || { echo "missing: $1${2:+ ($2)}" >&2; exit 1; }; }

# --- rackhud -------------------------------------------------------------------------
P=$STAGE/rackhud
install -d "$P"/usr/lib/rackhud "$P"/usr/share/rackhud "$P"/usr/lib/systemd/system "$P"/usr/share/doc/rackhud
need src/rackhud/__main__.py "core"
cp -r src/rackhud "$P/usr/lib/rackhud/"
need src/web/index.html "web"
cp -r src/web "$P/usr/share/rackhud/"
for u in rackhud.service rackhud-priv.socket rackhud-priv@.service; do
  need "src/systemd/$u"; install -m 644 "src/systemd/$u" "$P/usr/lib/systemd/system/"
done

install -D -m 644 src/systemd/rackhud.sysusers "$P/usr/lib/sysusers.d/rackhud.conf"

# small-screen firmware: ours plus the ready-made examples, one index
need firmware/dist/index.json "firmware/build.sh"
install -d "$P/usr/share/rackhud/firmware"
python3 - "$P/usr/share/rackhud/firmware" firmware/dist examples/dist <<'PY'
import hashlib, json, os, shutil, sys
out, merged = sys.argv[1], []
for d in sys.argv[2:]:
    index = os.path.join(d, "index.json")
    if not os.path.exists(index):
        print("no firmware in", d)
        continue
    for e in json.load(open(index)):
        src = os.path.join(d, os.path.basename(e["file"]))
        if hashlib.sha256(open(src, "rb").read()).hexdigest() != e["sha256"]:
            sys.exit(f"{src}: checksum differs from its index")
        shutil.copy(src, out)
        merged.append(e)
json.dump(merged, open(os.path.join(out, "index.json"), "w"), indent=1)
print("firmware:", ", ".join(e["id"] + " " + e["version"] for e in merged))
PY

# desktop session: see src/session/INSTALL.md
need src/session/install-files.sh "copies the session files into a package tree"
bash src/session/install-files.sh "$P"

# update source, signed with the HyprMini package key
install -D -m 644 packaging/keys/rackhud-archive-keyring.gpg "$P/usr/share/keyrings/rackhud-archive-keyring.gpg"
install -D -m 644 packaging/rackhud.sources "$P/etc/apt/sources.list.d/rackhud.sources"

# --- rackhud-pulse -------------------------------------------------------------------
Q=$STAGE/rackhud-pulse
install -d "$Q/usr/lib/systemd/system" "$Q/usr/share/doc/rackhud-pulse"
need packaging/pulse/build-tree.sh "lab"
bash packaging/pulse/build-tree.sh "$Q"
install -D -m 644 src/systemd/rackhud-pulse.sysusers "$Q/usr/lib/sysusers.d/rackhud-pulse.conf"

# --- common --------------------------------------------------------------------------
find "$STAGE" -name __pycache__ -prune -exec rm -rf {} +
chmod -R u=rwX,go=rX "$STAGE"
find "$P/usr/share" "$P/usr/lib/rackhud/rackhud" -type f -exec chmod 644 {} +
size() { du -sk --apparent-size "$1" | cut -f1; }

install -d "$P/DEBIAN" "$Q/DEBIAN"
sed -e "s/@VERSION@/$VERSION/" -e "s/@MAINT@/$MAINT/" -e "s/@SIZE@/$(size "$P")/" packaging/debian/rackhud.control > "$P/DEBIAN/control"
sed -e "s/@VERSION@/$PULSE_VERSION/" -e "s/@MAINT@/$MAINT/" -e "s/@SIZE@/$(size "$Q")/" packaging/debian/rackhud-pulse.control > "$Q/DEBIAN/control"
for pkg in rackhud rackhud-pulse; do
  for f in preinst postinst prerm postrm conffiles; do
    [ -f "packaging/debian/$pkg.$f" ] || continue
    install -m "$([ "$f" = conffiles ] && echo 644 || echo 755)" "packaging/debian/$pkg.$f" "$STAGE/$pkg/DEBIAN/$f"
  done
done
{ cat LICENSE; echo; cat packaging/debian/THIRD-PARTY; } > "$P/usr/share/doc/rackhud/copyright"

cp packaging/debian/make-debs.sh "$STAGE/"
podman run --rm --platform linux/amd64 -v "$STAGE:/s:ro" -v "$OUT:/out" docker.io/library/debian:trixie-slim sh /s/make-debs.sh
ls -la "$OUT"/*.deb
