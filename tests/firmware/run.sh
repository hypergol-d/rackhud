#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
build=$(mktemp -d "${TMPDIR:-/tmp}/rackhud-sim.XXXXXX")
trap 'rm -rf "$build"' EXIT
CXX=${CXX:-clang++}
CC=${CC:-clang}
base=(-O1 -g -Wall -Wextra -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
flags=(-std=c++17 "${base[@]}" -Ifirmware/src -Ifirmware/lib/qrcodegen)
fw=firmware/src
t=tests/firmware
"$CXX" "${flags[@]}" "$t/protocol.cpp" "$fw/protocol.cpp" -o "$build/protocol"
"$build/protocol"
"$CXX" "${flags[@]}" "$t/input.cpp" "$fw/app.cpp" "$fw/input.cpp" -o "$build/input"
"$build/input"
"$CC" -std=c99 "${base[@]}" -c firmware/lib/qrcodegen/qrcodegen.c -o "$build/qr.o"
"$CXX" "${flags[@]}" $(pkg-config --cflags libpng) "$t/sim.cpp" "$fw/"{app,input,protocol,ui,canvas}.cpp "$build/qr.o" $(pkg-config --libs libpng) -o "$build/sim"
mkdir -p "$t/shots"
"$build/sim" "$t/shots"
if [[ -f src/rackhud/panel.py ]]; then
  python3 -B "$t/pi_fixture.py" | "$build/sim" --check-pi-frame
  printf 'Pi bridge encoder interoperability passed.\n'
fi
for check in 'setup|HTTPS://HYPRMINI.COM/RACKHUD/START' 'setup-fallback|HTTPS://HYPRMINI.COM/RACKHUD/START' 'setup-pi|https://example.org/rackhud?pin=42&mode=panel' 'qr-recall|HTTPS://HYPRMINI.COM/RACKHUD/START'; do
  actual=$(zbarimg --quiet --raw "$t/shots/${check%%|*}.png" 2>/dev/null)
  [[ "$actual" == "${check#*|}" ]] || { printf 'QR mismatch: %s\n' "$check"; exit 1; }
done
printf 'Protocol fuzz, input/timing, renderer, dirty tiles and 4 QR decodes passed.\n'
