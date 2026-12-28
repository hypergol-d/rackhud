#!/bin/sh
# Adds the RackHUD software to a Raspberry Pi OS card you set up yourself.
#   curl -fsSL https://hyprmini.com/rackhud/install | sudo sh
# What it does: adds the signed HyprMini package source and installs the package "rackhud".
# To undo it: sudo apt purge rackhud rackhud-pulse
set -eu

stop() { echo "RackHUD: $*" >&2; exit 1; }

main() {
  [ "$(id -u)" = 0 ] || stop "run it with sudo: curl -fsSL https://hyprmini.com/rackhud/install | sudo sh"
  command -v apt-get >/dev/null || stop "this only works on Raspberry Pi OS."
  [ "$(dpkg --print-architecture)" = arm64 ] || stop "this needs the 64-bit Raspberry Pi OS. Nothing was changed."
  codename=$(. /etc/os-release && echo "${VERSION_CODENAME:-unknown}")
  [ "$codename" = trixie ] || stop "this needs Raspberry Pi OS based on Debian 13 (trixie), and this is '$codename'. Nothing was changed."
  command -v labwc >/dev/null || stop "this needs the version of Raspberry Pi OS with a desktop, not Lite. Nothing was changed."

  echo "Adding the HyprMini package source"
  cat > /usr/share/keyrings/rackhud-archive-keyring.asc <<'KEY'
@KEY@
KEY
  cat > /etc/apt/sources.list.d/rackhud.sources <<'SRC'
Types: deb
URIs: https://hyprmini.com/rackhud/apt
Suites: stable
Components: main
Architectures: arm64
Signed-By: /usr/share/keyrings/rackhud-archive-keyring.asc
SRC
  echo "Installing (a few hundred MB, this can take several minutes)"
  apt-get update -qq
  # the package brings its own copy of the source file and key: let it replace ours
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq -o Dpkg::Options::=--force-confnew rackhud
  rm -f /usr/share/keyrings/rackhud-archive-keyring.asc
  echo
  echo "Done. Open RackHUD from the menu on the 7 inch screen, or restart the Pi."
}

main "$@" # last line: a download cut short does nothing
