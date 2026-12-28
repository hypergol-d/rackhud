# SPDX-License-Identifier: MIT
"""Sample frames encoded by the actual Pi bridge, with no I/O except stdout."""
from pathlib import Path
import importlib.util
import sys

path = Path(__file__).resolve().parents[2] / "src" / "rackhud" / "panel.py"
spec = importlib.util.spec_from_file_location("rackhud_panel", path)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)
host = {"id": "self", "name": "rackhud", "kind": "rackhud", "status": "up",
        "self": True, "cpu": 0.07, "mem": {"used": 1_000_000_000, "total": 8_000_000_000},
        "uptime": 3240, "temp": 48.5}
for temp in (48.5, None):
    host["temp"] = temp
    frame = bridge.lab_frame({"hosts": [host]})
    sys.stdout.buffer.write(bridge.encode_frame(frame))
