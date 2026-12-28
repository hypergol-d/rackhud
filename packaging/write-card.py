#!/usr/bin/python3
"""Write a RackHUD image to a microSD card, then read it back and compare.

    packaging/write-card.py IMAGE.img /dev/sdX            # new, blank card
    packaging/write-card.py IMAGE.img /dev/sdX --wipe     # card that was used before

No sudo: the desktop asks for the password through udisks. Refuses anything that
isn't a removable USB or SD device of a plausible size.

--wipe also overwrites everything after the image. Always use it on a card that has
been booted: the image only covers the first part of the card, so passwords and
tokens from a test would otherwise stay readable in the rest.
"""
import argparse
import hashlib
import mmap
import os
import stat
import sys
import time

CHUNK = 4 * 1024 * 1024
MIN_CARD, MAX_CARD = 7_500_000_000, 140_000_000_000


def human(n):
    return f"{n / 1e9:.1f} GB"


def progress(label, done, total, t0):
    rate = done / max(time.monotonic() - t0, 0.001)
    left = (total - done) / rate if rate else 0
    end = "\n" if done >= total else ""
    text = f"{label}: {100 * done / total:5.1f}%  {rate / 1e6:5.0f} MB/s  {left / 60:4.1f} min left"
    if sys.stdout.isatty():
        print("\r" + text + "   ", end=end, flush=True)
    elif end or int(100 * done / total) // 10 != int(100 * (done - CHUNK) / total) // 10:
        print(text, flush=True)


class Udisks:
    """The few udisks calls needed, with checks that make picking the wrong disk hard."""

    def __init__(self, dev):
        import dbus
        self.dbus = dbus
        self.bus = dbus.SystemBus()
        self.dev = os.path.realpath(dev)
        objects = dbus.Interface(self.bus.get_object("org.freedesktop.UDisks2", "/org/freedesktop/UDisks2"),
                                 "org.freedesktop.DBus.ObjectManager").GetManagedObjects()
        self.objects = {str(p): i for p, i in objects.items()}
        self.path = next((p for p, i in self.objects.items()
                          if self._dev(i) == self.dev), None)
        if not self.path:
            sys.exit(f"{dev}: udisks doesn't know this device")
        self.block = self.objects[self.path]["org.freedesktop.UDisks2.Block"]
        self.drive_path = str(self.block["Drive"])
        self.drive = self.objects.get(self.drive_path, {}).get("org.freedesktop.UDisks2.Drive")

    @staticmethod
    def _dev(ifaces):
        b = ifaces.get("org.freedesktop.UDisks2.Block")
        return bytes(b["Device"]).rstrip(b"\0").decode() if b else None

    def check(self):
        size = int(self.block["Size"])
        if "org.freedesktop.UDisks2.Partition" in self.objects[self.path]:
            sys.exit(f"{self.dev} is a partition. Give the whole card, for example /dev/sda.")
        if not self.drive:
            sys.exit(f"{self.dev} has no drive behind it")
        if bool(self.block["HintSystem"]) or not bool(self.drive["Removable"]):
            sys.exit(f"{self.dev} is a system or fixed disk. Refusing.")
        if str(self.drive["ConnectionBus"]) not in ("usb", "sdio"):
            sys.exit(f"{self.dev} is not a USB or SD device. Refusing.")
        if not MIN_CARD <= size <= MAX_CARD:
            sys.exit(f"{self.dev} is {human(size)}, not a plausible microSD card. Refusing.")
        return size, f"{self.drive['Vendor']} {self.drive['Model']}".strip()

    def unmount(self):
        for p, i in self.objects.items():
            fs = i.get("org.freedesktop.UDisks2.Filesystem")
            blk = i.get("org.freedesktop.UDisks2.Block")
            if fs and blk and str(blk["Drive"]) == self.drive_path and len(fs["MountPoints"]):
                self.dbus.Interface(self.bus.get_object("org.freedesktop.UDisks2", p),
                                    "org.freedesktop.UDisks2.Filesystem").Unmount({})
                print("unmounted", self._dev(i))

    def open(self, mode):
        flags = os.O_EXCL | os.O_CLOEXEC if mode == "rw" else os.O_CLOEXEC
        iface = self.dbus.Interface(self.bus.get_object("org.freedesktop.UDisks2", self.path),
                                    "org.freedesktop.UDisks2.Block")
        try:
            fd = iface.OpenDevice(mode, {"flags": self.dbus.Int32(flags)}, timeout=600)
        except self.dbus.DBusException as e:
            sys.exit(f"Couldn't open {self.dev}: {e.get_dbus_message()}")
        return fd.take()

    def eject(self):
        obj = self.bus.get_object("org.freedesktop.UDisks2", self.drive_path)
        for method in ("Eject", "PowerOff"):
            try:
                getattr(self.dbus.Interface(obj, "org.freedesktop.UDisks2.Drive"), method)({})
                return True
            except self.dbus.DBusException:
                continue
        return False


def write_image(src, fd, size):
    """Copy the image to fd; returns the sha256 of what was read from the image."""
    h, done, t0 = hashlib.sha256(), 0, time.monotonic()
    os.lseek(fd, 0, os.SEEK_SET)
    while True:
        buf = src.read(CHUNK)
        if not buf:
            break
        h.update(buf)
        view = memoryview(buf)
        while view:
            view = view[os.write(fd, view):]
        done += len(buf)
        if done % (16 * CHUNK) == 0:
            os.fdatasync(fd)  # keeps the progress bar honest: the page cache would swallow it all
        progress("Writing", done, size, t0)
    os.fsync(fd)
    return h.hexdigest()


def wipe_rest(fd, start, end):
    zero, done, total, t0 = memoryview(bytes(CHUNK)), 0, end - start, time.monotonic()
    os.lseek(fd, start, os.SEEK_SET)
    while done < total:
        done += os.write(fd, zero[:min(CHUNK, total - done)])
        if done % (16 * CHUNK) == 0:
            os.fdatasync(fd)
        progress("Wiping the rest", done, total, t0)
    os.fsync(fd)


def read_hash(fd, size, label="Checking"):
    """sha256 of the first `size` bytes, read from the card and not from memory."""
    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    os.lseek(fd, 0, os.SEEK_SET)
    h, done, t0 = hashlib.sha256(), 0, time.monotonic()
    buf = mmap.mmap(-1, CHUNK)  # page aligned, as O_DIRECT needs
    while done < size:
        n = os.readv(fd, [buf])
        if n <= 0:
            raise OSError(f"card ended at {done} bytes")
        n = min(n, size - done)
        h.update(memoryview(buf)[:n])
        done += n
        progress(label, done, size, t0)
    return h.hexdigest()


def rest_is_zero(fd, start, end):
    os.lseek(fd, start, os.SEEK_SET)
    done, total, t0, zero = 0, end - start, time.monotonic(), bytes(CHUNK)
    while done < total:
        buf = os.read(fd, min(CHUNK, total - done))
        if not buf or buf != zero[:len(buf)]:
            return False
        done += len(buf)
        progress("Checking the wiped part", done, total, t0)
    return True


def main():
    ap = argparse.ArgumentParser(description="Write a RackHUD image to a microSD card and verify it.")
    ap.add_argument("image")
    ap.add_argument("device", help="the whole card, e.g. /dev/sda (a plain file works too, for tests)")
    ap.add_argument("--wipe", action="store_true", help="zero the rest of the card (always do this for a used card)")
    ap.add_argument("--yes", action="store_true", help="don't ask before erasing")
    ap.add_argument("--no-eject", action="store_true")
    a = ap.parse_args()

    size = os.path.getsize(a.image)
    want = None
    if os.path.exists(a.image + ".sha256"):
        want = open(a.image + ".sha256").read().split()[0]
    is_file = os.path.exists(a.device) and stat.S_ISREG(os.stat(a.device).st_mode)
    u = None
    if is_file:
        card, name = os.path.getsize(a.device), "test file"
    else:
        u = Udisks(a.device)
        card, name = u.check()
    if size > card:
        sys.exit(f"The image ({human(size)}) doesn't fit on this card ({human(card)}).")
    print(f"Image: {a.image} ({human(size)})\nCard:  {a.device}, {name}, {human(card)}")
    if not a.yes and input("Everything on this card will be erased. Type 'erase' to go on: ").strip() != "erase":
        sys.exit("Nothing was changed.")

    if u:
        u.unmount()
        fd = u.open("rw")
    else:
        fd = os.open(a.device, os.O_RDWR)
    try:
        with open(a.image, "rb") as src:
            got = write_image(src, fd, size)
        if want and got != want:
            sys.exit("The image file doesn't match its .sha256 file. The card is not usable.")
        if a.wipe and card > size:
            wipe_rest(fd, size, card)
        if read_hash(fd, size) != got:
            sys.exit("FAILED: the card doesn't read back what was written. Don't use this card.")
        if a.wipe and card > size and not rest_is_zero(fd, size, card):
            sys.exit("FAILED: the rest of the card isn't blank. Don't use this card.")
    finally:
        os.close(fd)
    print(f"OK: written and verified, sha256 {got}")
    if u and not a.no_eject:
        print("You can take the card out." if u.eject() else "Eject the card before you take it out.")


if __name__ == "__main__":
    main()
