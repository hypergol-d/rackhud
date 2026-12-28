# Build and test notes

Run from the RackHUD project root. The commands below build files only; none open a serial port.

## Starter

```sh
~/.platformio/penv/bin/pio run -d examples/starter

g++ -std=c++11 -Wall -Wextra -Werror -I examples/starter \
  -isystem examples/starter/.pio/libdeps/rackhud_starter/ArduinoJson/src \
  examples/starter/test/logic_test.cpp -o "$TMPDIR/rackhud-starter-test"
"$TMPDIR/rackhud-starter-test"

mkdir -p examples/dist
b=examples/starter/.pio/build/rackhud_starter
~/.platformio/packages/tool-esptool/esptool --chip esp32s3 merge-bin \
  -o examples/dist/rackhud-starter-0.1.0.bin --flash-mode dio --flash-size 8MB \
  0x0 "$b/bootloader.bin" 0x8000 "$b/partitions.bin" \
  0xe000 ~/.platformio/packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin \
  0x10000 "$b/firmware.bin"
sha256sum examples/dist/rackhud-starter-0.1.0.bin
~/.platformio/packages/tool-esptool/esptool --chip esp32s3 image-info \
  examples/dist/rackhud-starter-0.1.0.bin
```

PlatformIO espressif32 8.0.0 / Arduino-ESP32 3.3.12 compiled successfully. The app binary was 328,256 bytes; the merged image was 393,792 bytes. The manifest checksum, flash header, and component offsets matched. If rebuilding the distributed image, update the manifest checksum. The host executable passed tests for knob direction and contact bounce, key debouncing, hello and lab frames, and rejection of malformed or oversized lines.

## Home Assistant knob

```sh
python -m venv "$TMPDIR/rackhud-esphome"
"$TMPDIR/rackhud-esphome/bin/python" -m pip install esphome
"$TMPDIR/rackhud-esphome/bin/esphome" version
mkdir -p "$TMPDIR/rackhud-ha-build"
cp examples/home-assistant-knob/rackhud-knob.yaml "$TMPDIR/rackhud-ha-build/"
cp examples/home-assistant-knob/secrets.example.yaml "$TMPDIR/rackhud-ha-build/secrets.yaml"
"$TMPDIR/rackhud-esphome/bin/esphome" compile "$TMPDIR/rackhud-ha-build/rackhud-knob.yaml"
```

ESPHome 2026.12.2 / ESP-IDF 6.1.1 compiled successfully with dummy credentials. `firmware.factory.bin` was 870,352 bytes and `firmware.ota.bin` was 804,816 bytes; both stayed out of the repo. The final factory header was DIO/8 MB and the build disabled PSRAM. Generated display code used 320×240 and MADCTL `0x60`; the driver's inversion setting was off. ESPHome emitted an advisory recommending OTA encryption over the requested OTA password.

Still to test on a unit: boot and USB flashing on both module variants, screen orientation and color, input and LED behavior, Pi handshake and live stats, app restore, and Home Assistant state, events, and actions. Arduino IDE settings were checked against the installed core's board definitions, but the IDE itself was not run. The installer still needs to include the starter bin and its manifest entry with its default firmware for the menu to list Starter.
