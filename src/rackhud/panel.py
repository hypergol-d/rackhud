# Copyright (c) 2026 HyprMini
"""Non-resetting serial probe, compact panel protocol and firmware updater."""
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import termios
import threading
import time

LOG = logging.getLogger(__name__)
HELLO = re.compile(rb'HELLO rackhud-panel 1 ([a-zA-Z0-9_.+-]{1,40}) ([a-zA-Z0-9_-]{1,40})')
SETUP = {'t': 'setup', 'url': 'HTTPS://HYPRMINI.COM/RACKHUD/START', 'l1': 'Setting up', 'l2': 'Follow the 7-inch screen'}
NO_DATA = {'t': 'err', 'msg': 'No data yet'}
PANEL_USB = {'1a86:7523', '1a86:55d3'}  # CH340C on the RackHUD board, CH343 on its sibling
SIDES = ('left', 'right')  # where the Pi is, seen from the front: the panel mounts either way up
INPUTS = {b'EV knob 1': 'right', b'EV knob -1': 'left', b'EV push': 'push', b'EV hold': 'hold',
          b'EV k0': 'k0', b'EV k0hold': 'k0hold'}
STATUS = {'down': 0, 'up': 1, 'warn': 2, 'unknown': 3}


class PanelError(Exception):
    pass


def ascii_text(text, maximum):
    return ''.join(char if ' ' <= char <= '~' else '?' for char in str(text or '')[:maximum])


def number(value, scale=1, limit=2**31-1):
    if type(value) not in (int, float) or value < 0 or (isinstance(value, float) and not math.isfinite(value)):
        return -1
    return round(min(limit, value * scale))


def lab_frame(snapshot):
    hosts = snapshot.get('hosts', [])
    if not hosts:
        return NO_DATA
    guests = snapshot.get('guests', [])
    stores = snapshot.get('storage', [])
    alerts = snapshot.get('alerts', [])
    frame = {'t': 'lab', 'sum': [sum(h.get('status') in ('up', 'warn') for h in hosts), len(hosts),  # warn = running, with a problem
                                 sum(g.get('status') in ('up', 'warn') for g in guests), len(guests), len(alerts)],
             'h': [], 'g': [], 's': [], 'a': []}
    selected = hosts[:12]
    # Preserve the local Pi even when the list is full (the snapshot orders it last).
    if len(hosts) > 12 and hosts[-1].get('self'):
        selected = [*hosts[:11], hosts[-1]]
    indices = {h.get('id'): index for index, h in enumerate(selected)}
    for host in selected:
        hid = host.get('id')
        matched = [g for g in guests if g.get('host') == hid]
        mem = host.get('mem') or {}
        kind = host.get('kind') or 'other'
        total = host.get('guests')
        if isinstance(total, dict):
            up, total = total.get('up'), total.get('total')
        else:
            up = sum(g.get('status') in ('up', 'warn') for g in matched) if matched or total == 0 else None
            if matched and total is None:
                total = len(matched)
        temp = host.get('temp')
        if type(temp) not in (int, float) or not -100 <= temp <= 200:
            temp = -1
        frame['h'].append([ascii_text(host.get('name'), 20), 'x' if kind == 'proxmox' else ascii_text(kind, 1),
                           STATUS.get(host.get('status'), 3), number(host.get('cpu'), 1000, 1000),
                           number(mem.get('used'), 1 / 1_000_000), number(mem.get('total'), 1 / 1_000_000),
                           number(host.get('uptime')), round(temp, 1), number(up), number(total)])
    for guest in guests:
        if guest.get('host') in indices and len(frame['g']) < 40:
            frame['g'].append([ascii_text(guest.get('name'), 20), indices[guest['host']],
                               STATUS.get(guest.get('status'), 3), {'vm': 'v', 'lxc': 'l', 'container': 'c'}.get(guest.get('kind'), 'c')])
    for store in stores:
        if store.get('host') in indices and len(frame['s']) < 16:
            frame['s'].append([ascii_text(store.get('name'), 20), indices[store['host']], STATUS.get(store.get('status'), 3),
                               number(store.get('used'), 1 / 1_000_000), number(store.get('total'), 1 / 1_000_000)])
    for alert in alerts[:8]:
        frame['a'].append([2 if alert.get('level') in ('critical', 'crit') else 1, ascii_text(alert.get('title'), 48)])
    return frame


def encode_frame(frame):
    data = json.dumps(frame, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')
    if len(data) >= 6143:
        data = b'{"t":"err","msg":"Too much panel data"}'
    return data + b'\n'


def open_port(path):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        attrs = termios.tcgetattr(fd)
        attrs[:6] = [0, 0, termios.CS8 | termios.CREAD | termios.CLOCAL, 0, termios.B115200, termios.B115200]
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        # No HUPCL and no modem-control ioctl: do not pulse DTR or RTS.
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        return fd
    except BaseException:
        os.close(fd)
        raise


def ports(override):
    if override:
        return [Path(override)]
    candidates = set()
    for link in Path('/dev/serial/by-id').glob('*'):
        try:
            path = link.resolve(strict=True)
            if path.parent == Path('/dev') and re.fullmatch(r'tty(?:USB|ACM)\d+', path.name):
                candidates.add(path)
        except (OSError, RuntimeError):
            pass
    for entry in Path('/sys/class/tty').glob('tty*'):
        if not re.fullmatch(r'tty(?:USB|ACM)\d+', entry.name):
            continue
        for parent in (entry / 'device').resolve().parents:
            try:
                vendor = (parent / 'idVendor').read_text().strip()
                product = (parent / 'idProduct').read_text().strip()
            except OSError:
                continue
            if vendor == '1a86' and product in ('7523', '55d3'):
                candidates.add(Path('/dev') / entry.name)
            break
    return sorted(candidates)


def usb_id(path):
    """'1a86:7523' for the device behind a tty, or None."""
    for parent in (Path('/sys/class/tty') / Path(path).name / 'device').resolve().parents:
        try:
            return f"{(parent / 'idVendor').read_text().strip()}:{(parent / 'idProduct').read_text().strip()}"
        except OSError:
            continue
    return None


def identity(path):
    try:
        stat = path.stat()
        return (stat.st_dev, stat.st_ino, stat.st_rdev, path.resolve(),
                (Path('/sys/class/tty') / path.resolve().name).stat().st_ino if str(path.resolve()).startswith('/dev/tty') else 0)
    except (OSError, RuntimeError):
        return None


class PanelBridge:
    def __init__(self, firmware_dir, port, phase, snapshot, event, *, dev=False, probe_interval=.6, flash_wait=15,
                 side=lambda: None, set_side=lambda side: None):
        self.directory = Path(firmware_dir)
        self.port = port
        self.phase, self.snapshot, self.event = phase, snapshot, event
        self.dev, self.probe_interval, self.flash_wait = dev, probe_interval, flash_wait
        self.side, self.set_side = side, set_side
        self.lock = threading.RLock()
        self.stopped = threading.Event()
        self.paused = threading.Event()
        self.serial_idle = threading.Event()
        self.serial_idle.set()
        self.hello = threading.Event()
        self.thread = self.flashing = self.path = self.busy = self.error = None
        self.version = '0.1.6' if dev else None
        self.firmware = 'status' if dev else None
        self.connected = dev
        self.probed = set()
        self.inputs = dict.fromkeys(INPUTS.values(), 0)  # counted for the bench page

    def manifest(self):
        try:
            data = json.loads((self.directory / 'index.json').read_text())
            if isinstance(data, list):
                return [row for row in data if isinstance(row, dict) and isinstance(row.get('id'), str)]
        except (OSError, ValueError, RecursionError):
            pass
        return [dict(id='status', name='Live stats', about='Show live system stats.', version='0.1.6')] if self.dev else []

    def firmwares(self):
        return [{key: row.get(key) for key in ('id', 'name', 'about', 'version')} for row in self.manifest()]

    def status(self):
        bundled = next((r.get('version') for r in self.manifest() if r.get('id') == 'status'), None)
        with self.lock:
            return dict(connected=self.connected, firmware=self.firmware, version=self.version,
                        bundled=bundled, busy=self.busy, error=self.error, side=self.side())

    def start(self):
        if not self.dev and self.thread is None:
            self.thread = threading.Thread(target=self.run, daemon=True, name='rackhud-panel')
            self.thread.start()

    def stop(self):
        self.stopped.set()
        if self.thread:
            self.thread.join(timeout=3)
        if self.flashing:
            self.flashing.join(timeout=3)

    def run(self):
        while not self.stopped.is_set():
            if self.paused.is_set():
                self.stopped.wait(.05)
                continue
            found = [(path, token) for path in ports(self.port) if (token := identity(path)) is not None]
            self.probed.intersection_update(token for _, token in found)
            with self.lock:
                self.connected = bool(found)
                if not found:
                    self.path = None
                elif self.path not in [path for path, _ in found]:
                    # Until one answers, the likely panel is the one with the RackHUD board's USB chip.
                    self.path = next((path for path, _ in found if usb_id(path) in PANEL_USB), found[0][0])
            for path, token in found:
                if self.paused.is_set() or self.stopped.is_set():
                    break
                if token in self.probed:
                    continue
                self.serial_idle.clear()
                fd = None
                try:
                    if self.paused.is_set():
                        break
                    fd = open_port(path)
                    self.serve(fd, path, token)
                except (OSError, termios.error):
                    pass
                except Exception:
                    LOG.exception('Panel bridge could not send data')
                finally:
                    if fd is not None:
                        os.close(fd)
                    with self.lock:
                        self.version = self.firmware = None
                    self.serial_idle.set()
            self.stopped.wait(.12)

    def serve(self, fd, path, token):
        attempts, due, next_frame = 0, 0, 0
        incoming = bytearray()
        dropping = False
        ready, sent_side = False, None
        while not self.stopped.is_set() and not self.paused.is_set() and identity(path) == token:
            now = time.monotonic()
            if not ready and now >= due:
                if attempts == 3:
                    self.probed.add(token)
                    return
                self.write(fd, {'t': 'hello'})
                attempts += 1
                due = now + self.probe_interval
            if ready and (side := self.side()) in SIDES and side != sent_side:
                self.write(fd, {'t': 'side', 'pi': side})
                sent_side = side
            if ready and now >= next_frame:
                frame = SETUP if self.phase() == 'setup' else lab_frame(self.snapshot())
                self.write(fd, frame)
                next_frame = now + 5
            if not select.select([fd], [], [], min(.10, max(0, (next_frame if ready else due) - now)))[0]:
                continue
            data = os.read(fd, 2048)
            if not data:
                break
            for char in data:
                if char != 10:
                    if len(incoming) < 160 and not dropping:
                        incoming.append(char)
                    else:
                        dropping = True
                    continue
                line = b'' if dropping else bytes(incoming).rstrip(b'\r')
                incoming.clear()
                dropping = False
                if ready and line in INPUTS:
                    self.inputs[INPUTS[line]] += 1
                if match := HELLO.fullmatch(line):
                    with self.lock:
                        self.version, self.firmware = (item.decode('ascii') for item in match.groups())
                        self.path = path
                        self.hello.set()
                    ready, next_frame, sent_side = True, 0, None
                elif ready and line == b'R':
                    next_frame = 0
                elif ready and line == b'EV hold':
                    self.event('menu')
                elif ready and line in (b'EV side left', b'EV side right'):
                    sent_side = line.rsplit(b' ', 1)[1].decode('ascii')  # turned over with its own buttons
                    self.set_side(sent_side)

    @staticmethod
    def write(fd, frame):
        pending = memoryview(encode_frame(frame))
        end = time.monotonic() + 1
        while pending:
            deadline = end - time.monotonic()
            if deadline <= 0 or not select.select([], [fd], [], deadline)[1]:
                raise OSError('Panel write timed out')
            try:
                pending = pending[os.write(fd, pending):]
            except BlockingIOError:
                continue

    def flash(self, firmware):
        with self.lock:
            if self.busy is not None:
                raise PanelError('The panel is already being flashed.')
            item = next((row for row in self.manifest() if row['id'] == firmware), None)
            if item is None:
                raise PanelError('Choose a bundled panel firmware.')
            # A new board, or one running somebody's own sketch, does not answer HELLO. Its USB chip is
            # enough to try: esptool checks for an ESP32-S3 before it writes anything.
            if not self.dev and not self.firmware and not (self.path and (self.port or usb_id(self.path) in PANEL_USB)):
                raise PanelError('No small screen was found. Check its USB cable.')
            self.busy, self.error = {'action': 'flash', 'percent': 0}, None
            self.flashing = threading.Thread(target=self._flash, args=(item, self.path), daemon=True, name='rackhud-flash')
            self.flashing.start()

    def progress(self, percent):
        with self.lock:
            self.busy = {'action': 'flash', 'percent': min(100, max(0, percent))}

    def _flash(self, item, port):
        error = None
        try:
            if self.dev:
                for percent in range(0, 101, 10):
                    if self.stopped.wait(.07):
                        return
                    self.progress(percent)
                with self.lock:
                    self.version, self.firmware = item.get('version'), item['id']
                return
            name, digest = item.get('file'), item.get('sha256')
            if (not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+\.bin', name)
                    or type(item.get('offset')) is not int or item['offset'] != 0
                    or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', digest)):
                raise PanelError('The bundled firmware manifest is invalid.')
            path = self.directory / name
            if path.is_symlink() or not path.is_file():
                raise PanelError('The bundled firmware file is missing.')
            with path.open('rb') as blob:
                if hashlib.file_digest(blob, 'sha256').hexdigest() != digest.lower():
                    raise PanelError('The firmware checksum does not match. Nothing was flashed.')
            esptool = shutil.which('esptool') or shutil.which('esptool.py')
            if not esptool:
                raise PanelError('Install esptool before flashing the panel.')
            self.paused.set()
            self.hello.clear()
            if not self.serial_idle.wait(3):
                raise PanelError('Could not release the panel serial port.')
            for baud in ('460800', '115200'):
                self.progress(0)
                if self.run_flash([esptool, '--chip', 'esp32s3', '--no-stub', '--baud', baud,
                                   '--port', str(port), 'write_flash', '0x0', str(path)]):
                    break
                if self.stopped.is_set():
                    return
            else:
                raise PanelError('Could not flash the panel. Check the USB cable and try again.')
            self.progress(100)
            self.probed.clear()
            self.paused.clear()
            deadline = time.monotonic() + self.flash_wait
            while not self.hello.wait(.1):
                if self.stopped.is_set():
                    return
                if time.monotonic() > deadline:
                    raise PanelError('The panel did not answer after flashing. Reconnect its USB cable.')
            with self.lock:
                if self.path != port or self.firmware != item['id'] or self.version != item.get('version'):
                    raise PanelError('The panel answered with a different firmware after flashing.')
        except PanelError as exc:
            error = str(exc)
        except (OSError, subprocess.SubprocessError):
            error = 'Could not flash the panel. Check the USB cable and bundled firmware.'
        finally:
            self.paused.clear()
            with self.lock:
                self.busy, self.error = None, error

    def run_flash(self, argv):
        with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
            fd = proc.stdout.fileno()
            end = time.monotonic() + 180
            buf = b''
            try:
                while not self.stopped.is_set() and time.monotonic() < end:
                    if select.select([fd], [], [], .1)[0]:
                        data = os.read(fd, 4096)
                        if not data:
                            return proc.wait(timeout=2) == 0
                        buf += data
                        matches = list(re.finditer(rb'(?<![0-9])([0-9]{1,3})\s*%', buf))
                        if matches:
                            self.progress(int(matches[-1][1]))
                            buf = buf[matches[-1].end():]
                        buf = buf[-128:]
                return False
            finally:
                if proc.poll() is None:
                    proc.kill()
