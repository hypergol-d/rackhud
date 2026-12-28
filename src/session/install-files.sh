#!/bin/sh
# Copy the desktop session files into a package tree: install-files.sh DEST
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
dest=${1:?usage: install-files.sh DEST}
s=$dest/usr/lib/rackhud/session
install -d "$s"
install -m 755 "$here/rackhud-kiosk" "$here/piwiz-shadow" "$s/"
install -m 644 "$here/holding.html" "$here/piwiz-shadow.desktop" "$here/rackhud-desktop-link.desktop" "$s/"
install -D -m 644 "$here/rackhud.desktop" "$dest/usr/share/applications/rackhud.desktop"
install -D -m 644 "$here/rackhud-autostart.desktop" "$dest/etc/xdg/autostart/rackhud.desktop"
install -D -m 644 "$here/rackhud.svg" "$dest/usr/share/icons/hicolor/scalable/apps/rackhud.svg"
