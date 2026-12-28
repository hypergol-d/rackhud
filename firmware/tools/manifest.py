# SPDX-License-Identifier: MIT
"""Validate the merged image offline and emit the panel bridge manifest."""
import hashlib
import json
from pathlib import Path
import sys

path, version, part, ota, app = sys.argv[1:]
path = Path(path)
image = path.read_bytes()
app_data = Path(app).read_bytes()
if len(image) != 0x10000 + len(app_data):
    raise SystemExit("Merged firmware length is incorrect or padded")
# ESP image header: e9 magic; mode 2 = DIO; size code 3 = 8 MB;
# flash speed code f = 80 MHz. 16-bit chip code 9 = ESP32-S3.
if image[0] != 0xe9 or image[2:4] != b'\x02\x3f' or image[12:14] != b'\x09\x00':
    raise SystemExit("Merged boot header is not ESP32-S3 / DIO / 8 MB / 80 MHz")
for offset, expected in ((0x8000, Path(part).read_bytes()),
                         (0xe000, Path(ota).read_bytes()), (0x10000, app_data)):
    if image[offset:offset+len(expected)] != expected:
        raise SystemExit(f"Merged firmware does not match at {offset:#x}")
if app_data[0] != 0xe9 or app_data[2:4] != b'\x02\x3f':
    raise SystemExit("Application image does not match boot flash parameters")
manifest = [{"id": "status", "name": "Live stats",
             "about": "Shows a setup QR code or live homelab stats from the Raspberry Pi.",
             "version": version, "file": path.name, "offset": 0,
             "sha256": hashlib.sha256(image).hexdigest()}]
path.with_name("index.json").write_text(json.dumps(manifest, indent=2)+"\n")
print(f"{path.name}: {len(image):,} bytes; raw 460800 baud 8N1 wire-time floor: {len(image)*10/460800:.2f} s")
