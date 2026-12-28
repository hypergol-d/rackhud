#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
core=${PLATFORMIO_CORE_DIR:-$HOME/.platformio}
pio=${PIO:-$core/penv/bin/pio}
esptool=${ESPTOOL:-$core/packages/tool-esptool/esptool}
arduino="$core/packages/framework-arduinoespressif32"
version=$(<../VERSION)
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo 'Invalid top-level VERSION' >&2; exit 1; }
"$pio" run -e status
b=.pio/build/status
boot_app0=$arduino/tools/partitions/boot_app0.bin
out=rackhud-status-$version.bin
mkdir -p dist
work=$(mktemp -d "${TMPDIR:-/tmp}/rackhud-merge.XXXXXX")
trap 'rm -rf "$work"' EXIT
if "$esptool" merge-bin --help >/dev/null 2>&1; then
    opts=(merge-bin --flash-mode dio --flash-size 8MB --flash-freq 80m)
else
    opts=(merge_bin --flash_mode dio --flash_size 8MB --flash_freq 80m)
fi
"$esptool" --chip esp32s3 "${opts[@]}" -o "$work/$out" \
    0x0 "$b/bootloader.bin" 0x8000 "$b/partitions.bin" 0xe000 "$boot_app0" 0x10000 "$b/firmware.bin"
python3 tools/manifest.py "$work/$out" "$version" "$b/partitions.bin" "$boot_app0" "$b/firmware.bin"
install -m 0644 "$work/$out" "dist/$out"
install -m 0644 "$work/index.json" dist/index.json
