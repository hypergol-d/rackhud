"""Bench checks for assembling a RackHUD (only active on the bench card).

The bench card is the normal image plus an empty file rackhud-factory.txt on its boot
partition. It opens /factory.html before the customer wizard, so a freshly built unit can
be configured, checked and soak-tested, and then walked through the real setup.

What it settles that a customer card can't: the Pi 5 bootloader settings for the PoE+/NVMe
HAT. They live on the Pi itself, so they survive any later reflash of the card.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time

# Bootloader settings per power option. The HAT can't tell the Pi it is a 5 A supply, so the
# Pi would limit all USB ports together to 600 mA, less than the 7 inch screen can draw.
WANTED = {
    "poe": {"PSU_MAX_CURRENT": "5000", "PCIE_PROBE": "1", "BOOT_ORDER": "0xf416"},
    "usbc": {},
}
SOAK_SECONDS = 3600
SAMPLE_SECONDS = 5
HOT, TOO_HOT = 80.0, 85.0  # the Pi 5 starts to slow down at 80 C and throttles hard at 85 C

# One worker per core: big-number maths and hashing keep integer and vector units busy
BURN = "import hashlib,os\nos.nice(10)\nd=os.urandom(1<<20)\nwhile 1:\n hashlib.sha256(d).digest();hashlib.blake2b(d).digest();pow(3,1<<14,(1<<4096)-1)\n"

MANUAL = {
    "screen": ("Picture", "Look for dead pixels"),
    "touch": ("Touch", "Tap the four corners"),
    "sound": ("Speakers", "Play the test tone"),
    "keyboard": ("Keyboard", "Type and move the pointer"),
    "knob": ("Knob and K0", "Turn, press, and press K0"),
}


def _read(path, default=None):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return default


def _text(path, default=None):
    b = _read(path)
    return b.decode(errors="replace").strip("\0 \n") if b is not None else default


def _u32(path):
    b = _read(path)
    return int.from_bytes(b[:4], "big") if b and len(b) >= 4 else None


def _run(*args):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def throttled():
    """vcgencmd get_throttled as an int, or None."""
    m = re.search(r"0x([0-9a-fA-F]+)", _run("vcgencmd", "get_throttled") or "")
    return int(m.group(1), 16) if m else None


def supply_volts():
    m = re.search(r"=([\d.]+)V", _run("vcgencmd", "pmic_read_adc", "EXT5V_V") or "")
    return float(m.group(1)) if m else None


def temperature():
    t = _text("/sys/class/thermal/thermal_zone0/temp")
    return round(int(t) / 1000, 1) if t and t.lstrip("-").isdigit() else None


def boot_id():
    return _text("/proc/sys/kernel/random/boot_id", "")


REMOTE = ("ssh.service", "ssh.socket", "wayvnc.service", "vncserver-x11-serviced.service", "vncserver-virtuald.service")


def remote_access():
    """The remote-access services that are running, or None if systemd can't be asked."""
    try:
        r = subprocess.run(["systemctl", "is-active", *REMOTE], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    states = r.stdout.split()
    if len(states) != len(REMOTE):
        return None
    return [unit.split(".")[0] for unit, state in zip(REMOTE, states) if state in ("active", "activating")]


def nvme():
    base = "/sys/class/nvme"
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    for n in names:
        size = 0
        for b in os.listdir("/sys/block"):
            if b.startswith(n + "n"):
                size = int(_text(f"/sys/block/{b}/size", "0") or 0) * 512
        return {"model": _text(f"{base}/{n}/model", "?"), "size": size,
                "link": _text(f"{base}/{n}/device/current_link_speed", ""),
                "width": _text(f"{base}/{n}/device/current_link_width", "")}
    return None


class Soak:
    """Runs every core flat out and records heat, supply voltage, throttling and restarts.

    Progress is saved, because the fault we look for (a HAT that reboots the Pi under load)
    would otherwise erase its own evidence.
    """

    def __init__(self, path, seconds=SOAK_SECONDS, sample=SAMPLE_SECONDS):
        self.path, self.seconds, self.sample = path, seconds, sample
        self.lock = threading.Lock()
        self.procs, self.stop_flag = [], threading.Event()
        self.data = {}
        try:
            with open(path) as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            pass
        if self.data.get("state") == "running":
            mins = (self.data.get("last", 0) - self.data.get("started", 0)) / 60
            restarted = self.data.get("boot_id") != boot_id()
            self.data["state"] = "failed"
            self.data["reason"] = (f"The Pi restarted by itself after about {mins:.0f} minutes" if restarted
                                   else f"The test stopped after {mins:.0f} minutes")
            self._save()

    def _save(self):
        tmp = self.path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp, "w") as f:
                json.dump(self.data, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except OSError as e:
            print(f"factory: can't save soak state: {e}", file=sys.stderr)

    def start(self):
        with self.lock:
            if self.data.get("state") == "running":
                return
            bits = throttled()
            now = time.time()
            self.data = {"state": "running", "started": now, "last": now, "seconds": self.seconds,
                         "boot_id": boot_id(), "before": bits, "max_temp": temperature(),
                         "min_volts": supply_volts(), "low_power": False, "throttled": False}
            self._save()
            self.stop_flag.clear()
            self.procs = [subprocess.Popen([sys.executable, "-c", BURN], stdin=subprocess.DEVNULL)
                          for _ in range(os.cpu_count() or 1)]
            threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        mono0, saved = time.monotonic(), 0.0
        while not self.stop_flag.wait(self.sample):
            t, v, bits = temperature(), supply_volts(), throttled()
            with self.lock:
                d = self.data
                d["last"] = time.time()
                if t is not None:
                    d["temp"], d["max_temp"] = t, max(t, d.get("max_temp") or t)
                if v is not None:
                    d["volts"], d["min_volts"] = v, min(v, d.get("min_volts") or v)
                if bits is not None:
                    # "has happened" bits are sticky since power-on: count them only if new
                    new = bits & ~(d.get("before") or 0)
                    d["low_power"] |= bool(bits & 0x1 or new & 0x10000)
                    d["throttled"] |= bool(bits & 0x4 or new & 0x40000)
                if any(p.poll() is not None for p in self.procs):
                    self._finish("failed", "A load process died")
                    return
                if time.monotonic() - mono0 >= self.seconds:
                    self._finish(*self.verdict(d))
                    return
                if time.monotonic() - saved > 30:
                    saved = time.monotonic()
                    self._save()

    @staticmethod
    def verdict(d):
        if d.get("low_power"):
            return "failed", "The supply voltage dropped too low under load"
        if d.get("throttled") or (d.get("max_temp") or 0) >= TOO_HOT:
            return "failed", "It got too hot and slowed itself down"
        return "passed", None

    def _finish(self, state, reason):
        self.stop_flag.set()
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
        self.procs = []
        self.data.update(state=state, reason=reason, last=time.time())
        self._save()

    def stop(self):
        with self.lock:
            if self.data.get("state") == "running":
                self._finish("stopped", "Stopped by hand")

    def status(self):
        with self.lock:
            d = dict(self.data) or {"state": "idle"}
        if d.get("state") == "running":
            d["elapsed"] = int(time.time() - d["started"])
        d.pop("boot_id", None)
        return d


class Factory:
    """`app` is the running RackHUD app; only the few calls in the _app_* methods touch it."""

    def __init__(self, app):
        self.app = app
        self.dir = os.path.join(str(app.store.directory), "factory")
        self.path = os.path.join(self.dir, "bench.json")
        self.lock = threading.Lock()
        self.data = {"power": "poe", "marks": {}}
        try:
            with open(self.path) as f:
                self.data.update(json.load(f))
        except (OSError, ValueError):
            pass
        self.soak = Soak(os.path.join(self.dir, "soak.json"),
                         seconds=int(os.environ.get("RACKHUD_SOAK_SECONDS", SOAK_SECONDS)))
        self.eeprom, self.eeprom_error, self.eeprom_pending = None, None, False
        self.eeprom_at = 0.0

    # --- the running app ---------------------------------------------------------------
    def _app_priv(self, op, **kw):
        return self.app.priv.call(op, **kw)

    def _app_panel(self):
        return self.app.panel.status()

    # --- facts -------------------------------------------------------------------------
    def _read_eeprom(self, force=False):
        if self.eeprom is not None and not force and time.monotonic() - self.eeprom_at < 60:
            return
        self.eeprom_at = time.monotonic()
        try:
            self.eeprom = {k: str(v).lower() for k, v in self._app_priv("eeprom_get")["values"].items()}
            self.eeprom_error = None
        except Exception as e:  # not a Pi 5, or the helper is missing
            self.eeprom, self.eeprom_error = {}, str(e)

    def _checks(self):
        out = []

        def add(id_, title, state, value, help_=None, action=None):
            out.append({"id": id_, "title": title, "state": state, "value": value, "help": help_, "action": action})

        poe = self.data["power"] == "poe"
        model = _text("/proc/device-tree/model", "Not a Raspberry Pi")
        ram = 0
        m = re.search(r"MemTotal:\s+(\d+)", _text("/proc/meminfo", "") or "")
        if m:
            ram = round(int(m.group(1)) / 1024 / 1024 + 0.4)
        add("pi", "Computer", "ok" if "Raspberry Pi" in model else "warn", f"{model}, {ram} GB")

        self._read_eeprom()
        want = WANTED[self.data["power"]]
        wrong = {k: v for k, v in want.items() if (self.eeprom or {}).get(k) != v.lower()}
        if self.eeprom_error:
            add("eeprom", "Bootloader settings", "warn", "Couldn't read them", self.eeprom_error)
        elif self.eeprom_pending:
            add("eeprom", "Bootloader settings", "todo", "Saved. Restart to use them", None, "reboot")
        elif wrong:
            add("eeprom", "Bootloader settings", "bad", "Not set for the PoE HAT",
                "Will set " + ", ".join(f"{k}={v}" for k, v in wrong.items()), "eeprom")
        else:
            add("eeprom", "Bootloader settings", "ok", "Set for the PoE HAT" if poe else "Standard")

        # What the firmware decided at boot, not what the setting says it should do
        amps = _u32("/proc/device-tree/chosen/power/max_current")
        usb = _u32("/proc/device-tree/chosen/power/usb_max_current_enable")
        if usb is None:
            add("usb", "USB power", "warn", "Unknown on this model")
        else:
            add("usb", "USB power", "ok" if usb else "bad",
                f"{'1.6 A' if usb else '0.6 A'} for all ports" + (f", supply {amps / 1000:g} A" if amps else ""),
                None if usb else "Too little for the 7 inch screen. Fix the bootloader settings, then restart.")

        bits, volts = throttled(), supply_volts()
        v = f"{volts:.2f} V" if volts else "OK"
        if bits is None:
            add("power", "Supply", "warn", "Can't read it")
        elif bits & 0x10001:
            add("power", "Supply", "bad", v, "The voltage has dropped too low since power-on")
        else:
            add("power", "Supply", "ok", v)

        speed = _text("/sys/class/net/eth0/speed", "")
        up = _text("/sys/class/net/eth0/carrier", "0") == "1"
        add("ethernet", "Ethernet", "ok" if up and speed == "1000" else "warn" if up else "bad",
            f"{speed} Mb/s" if up else "No link", None if up and speed == "1000" else "Expected 1000 Mb/s")

        p = self._app_panel() or {}
        if p.get("busy"):
            add("panel", "Small screen", "busy", f"Installing, {p['busy'].get('percent', 0)}%")
        elif not p.get("connected"):
            add("panel", "Small screen", "bad", "Not found on USB", "Check the cable between the Pi and the small screen")
        elif p.get("version") == p.get("bundled") and p.get("firmware") == "status":
            add("panel", "Small screen", "ok", f"Firmware {p['version']}")
        else:
            add("panel", "Small screen", "bad", "Needs the RackHUD firmware", None, "flash")

        d = nvme()
        if d:
            gen = {"5.0": "Gen 2", "8.0": "Gen 3", "2.5": "Gen 1"}.get((d["link"] or "").split(" ")[0], d["link"])
            add("nvme", "NVMe slot", "ok", f"{d['model']}, {d['size'] / 1e9:.0f} GB, {gen}")
        elif poe:
            add("nvme", "NVMe slot", "todo", "No drive in the slot", "Put a test drive in with the power off to check it")

        on = remote_access()
        if on is None:
            add("remote", "Remote access", "warn", "Couldn't check it")
        else:
            add("remote", "Remote access", "bad" if on else "ok", "On: " + ", ".join(on) if on else "SSH and VNC are off",
                "A customer's card must start with these off" if on else None)

        for id_, (title, hint) in MANUAL.items():
            ok = self.data["marks"].get(id_)
            add(id_, title, "ok" if ok else "bad" if ok is False else "todo",
                "Works" if ok else "Marked as faulty" if ok is False else hint, None, id_)
        return out

    def status(self):
        with self.lock:
            checks = self._checks()
            return {"power": self.data["power"], "checks": checks, "soak": self.soak.status(),
                    "inputs": dict(self.app.panel.inputs),
                    "serial": (_text("/proc/device-tree/serial-number", "") or "")[-8:],
                    "saved": self.data.get("saved")}

    # --- actions -----------------------------------------------------------------------
    def action(self, body):
        what = body.get("action")
        with self.lock:
            if what == "power":
                if body.get("power") not in WANTED:
                    raise ValueError("Unknown power option")
                self.data["power"] = body["power"]
                self._save()
            elif what == "eeprom":
                self._app_priv("eeprom_apply", values=WANTED[self.data["power"]])
                self.eeprom_pending = True
            elif what == "mark":
                if body.get("id") not in MANUAL:
                    raise ValueError("Unknown check")
                self.data["marks"][body["id"]] = body.get("ok")
                self._save()
            elif what == "soak_start":
                self.soak.start()
            elif what == "soak_stop":
                self.soak.stop()
            elif what == "refresh":
                self._read_eeprom(force=True)
            elif what == "report":
                text = self._report()
                self._app_priv("factory_report", text=text)
                self.data["saved"] = time.strftime("%Y-%m-%d %H:%M")
                self._save()
                return {"ok": True, "text": text}
            else:
                raise ValueError("Unknown action")
        return {"ok": True}

    def _report(self):
        lines = ["RackHUD bench report", time.strftime("%Y-%m-%d %H:%M %Z"),
                 "Serial " + (_text("/proc/device-tree/serial-number", "?") or "?"), ""]
        mark = {"ok": "PASS", "bad": "FAIL", "warn": "CHECK", "todo": "NOT DONE", "busy": "BUSY"}
        lines += [f"{mark[c['state']]:<9}{c['title']}: {c['value']}" for c in self._checks()]
        s = self.soak.status()
        state = {"passed": "PASS", "failed": "FAIL"}.get(s.get("state"), "NOT DONE")
        mins = (s.get("last", 0) - s.get("started", 0)) / 60
        lines.append(f"{state:<9}Soak: {mins:.0f} min, max {s.get('max_temp')} C, min {s.get('min_volts')} V"
                     + (f", {s['reason']}" if s.get("reason") else ""))
        return "\n".join(lines) + "\n"

    def _save(self):
        try:
            os.makedirs(self.dir, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.data, f)
            os.replace(tmp, self.path)
        except OSError as e:
            print(f"factory: can't save: {e}", file=sys.stderr)
