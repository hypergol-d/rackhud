#!/bin/sh
# SPDX-License-Identifier: MIT
# Entrypoint of a disposable container ONLY (see README.md).
set -eu
[ "${RACKHUD_HEADLESS_TEST:-}" = 1 ]
[ -f /run/.containerenv ]
install -d "$HOME" "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"
# Same installer as the package, so a wrong path or mode shows up here.
sh /repo/src/session/install-files.sh /
desktop-file-validate /usr/share/applications/rackhud.desktop /etc/xdg/autostart/rackhud.desktop
export WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=1 WLR_RENDERER=pixman LIBGL_ALWAYS_SOFTWARE=1
# Never connect to an inherited GUI, seat or session bus.
unset DISPLAY WAYLAND_DISPLAY
labwc --config-dir /pi-config > "$HOME/labwc.log" 2>&1 &
compositor=$!
trap 'kill "$compositor" 2>/dev/null || :; wait "$compositor" 2>/dev/null || :' EXIT
count=0
while :; do
    for sock in "$XDG_RUNTIME_DIR"/wayland-*; do
        if [ -S "$sock" ]; then export WAYLAND_DISPLAY="${sock##*/}"; break; fi
    done
    [ -z "${WAYLAND_DISPLAY:-}" ] || break
    count=$((count + 1)); [ "$count" -lt 100 ] || { cat "$HOME/labwc.log"; exit 1; }
    sleep .1
done
wlr-randr --output HEADLESS-1 --custom-mode 1024x600@60Hz
if ! python3 /repo/tests/session/headless.py /shots; then
    cat "$HOME/labwc.log"
    exit 1
fi
