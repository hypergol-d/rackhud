# RackHUD small-screen examples

- **[Starter](starter/)**: Start here if you want to write your own code. Turn the knob to change a number, press to reset it, and press K0 to change its color. The LED blinks. When the Pi sends live stats over USB, the screen also shows how many systems are up. No Wi-Fi.
- **[Home Assistant knob](home-assistant-knob/)**: Turn to select an entity. A short press toggles a light or switch, or plays/pauses a media player. Hold to enter or leave adjustment mode, then turn to change brightness or volume on devices that support it. Home Assistant also gets a knob position sensor, knob events, a K0 binary sensor, and a panel LED light.

Both examples target the 2.4-inch screen, use 8 MB of flash, and leave PSRAM off. They replace only the small screen's firmware, not the Pi's software.

## Prepare an image

Run these commands from the `examples` folder unless noted.

- **Starter**: Use [the merged starter image](dist/rackhud-starter-0.1.0.bin), or build the sketch with `pio run -d starter`. To upload your changes from a laptop, run `pio run -d starter -t upload`. To see its messages, use `pio device monitor -b 115200` with the panel USB port selected.
- **Arduino IDE**: Open `starter/starter.ino`. Install the Espressif `esp32` board package and the Adafruit ST7735 and ST7789 Library, Adafruit GFX Library, and ArduinoJson 7 (accept library dependencies). Pick **ESP32S3 Dev Module**, 8 MB flash, **8M with spiffs**, **DIO 80MHz**, PSRAM disabled, and USB CDC On Boot disabled. Select the panel's serial port.
- **Home Assistant knob**: In `home-assistant-knob/`, set your names and entity IDs at the top of `rackhud-knob.yaml`. Copy `secrets.example.yaml` to `secrets.yaml` and replace all four values. Generate the API key with `openssl rand -base64 32`. Keep `secrets.yaml` and all built images private; the images contain your credentials. With ESPHome installed in a Python virtual environment, run `esphome compile rackhud-knob.yaml`. Use the reported `firmware.factory.bin` for USB flashing at offset `0x0`, or use `esphome run rackhud-knob.yaml --device YOUR_SERIAL_PORT` from a laptop. Do not use the OTA image at offset `0x0`.

After the ESPHome first boot, add the device under **Settings → Devices & services → ESPHome** in Home Assistant. In the device's integration options, enable **Allow the device to perform Home Assistant actions** so it can control your entities. State display and knob events do not require that permission.

## Flash from the RackHUD

On the 7-inch screen, open the RackHUD menu and select **Small screen**. Choose **Starter sketch** if listed. The menu only lists packaged images. If Starter is not listed, or to install your own ESPHome build, use the Pi command line instead.

The Pi must have a USB data link to the small screen. On units wired without PoE, the panel’s USB-C port carries power, so run a separate USB cable from the Pi to the small screen behind the panel, or use a laptop.

On the Pi, copy the merged image to the Pi and run `ls -l /dev/serial/by-id/` to identify the panel's serial port. Set `PORT` to the full path you found and `IMAGE` to the merged file:

```sh
PORT=/dev/serial/by-id/YOUR_PANEL_PORT
IMAGE=./rackhud-starter-0.1.0.bin
sudo systemctl stop rackhud.service
sudo esptool --chip esp32s3 --no-stub --port "$PORT" --baud 115200 write_flash 0x0 "$IMAGE"
sudo systemctl start rackhud.service
```

Start the service again even if flashing fails. `--no-stub` is for Debian's esptool. If your installed command uses `write-flash` rather than `write_flash`, use that spelling.

## Flash from a laptop or restore the original

Disconnect the small screen's USB link to the Pi, if present, then connect the small screen to your laptop with a USB-C **data** cable. Close any serial monitor. Select the USB serial port that appeared, then use the Arduino IDE or ESPHome upload above, or flash a merged image with esptool:

```sh
esptool --chip esp32s3 --port YOUR_SERIAL_PORT --baud 115200 write-flash 0x0 rackhud-starter-0.1.0.bin
```

To get the original firmware back, reconnect the panel to the Pi and choose **Live stats** under **Small screen**. If you cannot use the menu, use the same command-line steps with the original merged file: find the `status` entry in `/usr/share/rackhud/firmware/index.json` on the Pi and use that entry's `file` from the same directory. Copy it to the laptop if there is no Pi-to-panel USB link. ESPHome does not identify itself to the Pi as a RackHUD panel; the menu may show a connected screen that is not answering.

## Verification

Both examples compiled for ESP32-S3 without hardware. The ESPHome display configuration generates 320×240 landscape, RGB, MADCTL `0x60` and inversion off to match the known Arduino setup. Check the actual orientation, colors, LED, and one count per click on the board. USB flashing, RackHUD app restore, live Pi data, Wi-Fi, and Home Assistant behavior still need a real unit. See [build and test notes](BUILD.md) for the exact commands and [third-party notices](THIRD-PARTY-NOTICES.txt) for the starter image.
