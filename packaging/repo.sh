#!/bin/bash
# Turn packaging/out/*.deb into a signed apt repository.
#
#   packaging/repo.sh [TAG]            default TAG: v$(cat VERSION)
#
# Output: packaging/out/repo
#   dists/...           small, signed; served from hyprmini.com/rackhud/apt/dists/
#   pool/TAG/*.deb      big; hyprmini.com/rackhud/apt/pool/TAG/x.deb redirects to the GitHub release TAG
# Also writes packaging/out/install, the script behind hyprmini.com/rackhud/install.
set -euo pipefail
cd "$(dirname "$0")"
TAG=${1:-v$(cat ../VERSION)}
KEYHOME=${RACKHUD_KEYHOME:-$HOME/.config/secrets/rackhud-apt}
REPO=$PWD/out/repo
rm -rf "$REPO"
mkdir -p "$REPO/pool/$TAG" "$REPO/dists/stable/main/binary-arm64"
cp out/*.deb "$REPO/pool/$TAG/"

podman run --rm --platform linux/amd64 -v "$REPO:/r" docker.io/library/debian:trixie-slim sh -ceu '
  apt-get update -qq >/dev/null && apt-get install -y -qq apt-utils >/dev/null
  cd /r
  apt-ftparchive packages pool > dists/stable/main/binary-arm64/Packages
  gzip -9nk dists/stable/main/binary-arm64/Packages
  apt-ftparchive -o APT::FTPArchive::Release::Origin=HyprMini -o APT::FTPArchive::Release::Label=RackHUD \
    -o APT::FTPArchive::Release::Suite=stable -o APT::FTPArchive::Release::Codename=stable \
    -o APT::FTPArchive::Release::Architectures="arm64 all" -o APT::FTPArchive::Release::Components=main \
    release dists/stable > /tmp/Release && cp /tmp/Release dists/stable/Release'

gpg --homedir "$KEYHOME" --batch --yes --quiet --clearsign -o "$REPO/dists/stable/InRelease" "$REPO/dists/stable/Release"
gpg --homedir "$KEYHOME" --batch --yes --quiet --armor --detach-sign -o "$REPO/dists/stable/Release.gpg" "$REPO/dists/stable/Release"
gpgconf --homedir "$KEYHOME" --kill all

python3 - <<'PY'
s = open("install.sh").read()
key = open("keys/rackhud-archive-keyring.asc").read().strip()
assert s.count("@KEY@") == 1
open("out/install", "w").write(s.replace("@KEY@", key))
PY
find "$REPO" -type f -printf '%P  %s\n' | sort
