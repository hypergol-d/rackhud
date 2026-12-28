# Copyright (c) 2026 HyprMini
import hashlib
import json
import os
from pathlib import Path
import pty
import select
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))


def read_line(fd, timeout=3):
    result = b''
    deadline = time.monotonic() + timeout
    while not result.endswith(b'\n'):
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            raise TimeoutError(f'No complete line: {result!r}')
        try:
            result += os.read(fd, 1)
        except OSError:
            time.sleep(.01)
    return result


def wait_for(predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError('Timed out waiting for state')
        time.sleep(.02)


class PanelTests(unittest.TestCase):
    def setUp(self):
        from rackhud.panel import PanelBridge
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.port = self.path / 'serial'
        self.master = self.connect()
        self.events = []
        self.side = None
        self.bridge = PanelBridge(self.path, str(self.port), lambda: 'setup', lambda: {}, self.events.append,
                                  probe_interval=.12, flash_wait=2, side=lambda: self.side, set_side=self.save_side)
        self.addCleanup(self.bridge.stop)
        self.bridge.start()

    def save_side(self, side):
        self.side = side

    def connect(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        self.port.unlink(missing_ok=True)
        self.port.symlink_to(os.ttyname(slave))
        return master

    def handshake(self, master):
        self.assertEqual(json.loads(read_line(master)), {'t': 'hello'})
        os.write(master, b'HELLO rackhud-panel 1 0.1.0 status\n')
        while (frame := json.loads(read_line(master))) == {'t': 'hello'}:
            pass
        self.assertEqual(frame['t'], 'setup')

    def test_handshake_refresh_hold_and_reconnect(self):
        self.handshake(self.master)
        os.write(self.master, b'R\nEV hold\n')
        self.assertEqual(json.loads(read_line(self.master))['t'], 'setup')
        wait_for(lambda: self.events == ['menu'])
        os.write(self.master, b'EV knob 1\nEV knob 1\nEV knob -1\nEV k0\n')
        wait_for(lambda: self.bridge.inputs['k0'] == 1)
        self.assertEqual([self.bridge.inputs[x] for x in ('right', 'left', 'push', 'hold')], [2, 1, 0, 1])
        replacement = self.connect()
        self.handshake(replacement)
        self.assertEqual(self.bridge.status()['firmware'], 'status')

    def next_side(self):
        while (frame := json.loads(read_line(self.master)))['t'] != 'side':
            pass
        return frame['pi']

    def test_mounting_side_is_sent_on_connect_and_change_and_saved_from_the_panel(self):
        self.handshake(self.master)
        self.side = 'left'
        self.assertEqual(self.next_side(), 'left')
        self.assertEqual(self.bridge.status()['side'], 'left')
        self.side = 'right'
        self.assertEqual(self.next_side(), 'right')
        os.write(self.master, b'EV side left\n')
        wait_for(lambda: self.side == 'left')
        with self.assertRaises(TimeoutError):  # it already knows
            read_line(self.master, .5)
        os.write(self.master, b'HELLO rackhud-panel 1 0.1.1 status\n')  # the panel restarted
        self.assertEqual(self.next_side(), 'left')

    def test_silent_device_only_receives_three_hellos(self):
        for _ in range(3):
            self.assertEqual(json.loads(read_line(self.master)), {'t': 'hello'})
        with self.assertRaises(TimeoutError):
            read_line(self.master, .65)
        self.assertTrue(self.bridge.status()['connected'])
        self.assertIsNone(self.bridge.status()['firmware'])

    def test_flash_retries_and_checks_new_hello(self):
        self.handshake(self.master)
        blob = b'fake firmware'
        (self.path / 'firmware.bin').write_bytes(blob)
        (self.path / 'index.json').write_text(json.dumps([dict(id='status', version='0.1.0', offset=0,
            file='firmware.bin', sha256=hashlib.sha256(blob).hexdigest())]))
        tool = self.path / 'esptool'
        tool.write_text('#!/bin/sh\n[ "$1 $2 $3 $4" = "--chip esp32s3 --no-stub --baud" ] || exit 9\n'
                        '[ "$6 $8 $9" = "--port write_flash 0x0" ] || exit 8\n'
                        'echo "$5" >> "$(dirname "$0")/calls"\nprintf "Writing (40 %%)\\r"\n'
                        '[ "$5" = 115200 ] && [ ! -f "$(dirname "$0")/fail" ]\n')
        tool.chmod(0o755)
        with patch.dict(os.environ, PATH=f'{self.path}:' + os.environ['PATH']):
            self.bridge.flash('status')
            self.handshake(self.master)
            wait_for(lambda: self.bridge.status()['busy'] is None)
            self.assertIsNone(self.bridge.status()['error'])
            self.assertEqual((self.path / 'calls').read_text().split(), ['460800', '115200'])
            (self.path / 'fail').touch()
            self.bridge.flash('status')
            wait_for(lambda: self.bridge.status()['busy'] is None)
            self.assertIn('flash', self.bridge.status()['error'].lower())


    def test_unanswering_board_can_be_flashed_only_with_the_right_usb_chip(self):
        # A brand new board, or an owner's own sketch, never says HELLO.
        from rackhud import panel
        wait_for(lambda: len(self.bridge.probed) == 1)
        self.bridge.port = None
        with patch.object(panel, 'ports', lambda override: [self.port]), \
             patch.object(panel, 'usb_id', lambda path: '10c4:ea60'):  # a Zigbee stick, say
            with self.assertRaises(panel.PanelError):
                self.bridge.flash('status')
        blob = b'first firmware'
        (self.path / 'firmware.bin').write_bytes(blob)
        (self.path / 'index.json').write_text(json.dumps([dict(id='status', version='0.1.0', offset=0,
            file='firmware.bin', sha256=hashlib.sha256(blob).hexdigest())]))
        tool = self.path / 'esptool'
        tool.write_text('#!/bin/sh\necho "$7" > "$(dirname "$0")/port"\n')
        tool.chmod(0o755)
        with patch.object(panel, 'ports', lambda override: [self.port]), \
             patch.object(panel, 'usb_id', lambda path: '1a86:7523'), \
             patch.dict(os.environ, PATH=f'{self.path}:' + os.environ['PATH']):
            self.bridge.flash('status')
            while json.loads(read_line(self.master)) == {'t': 'hello'} and not (self.path / 'port').exists():
                pass
            os.write(self.master, b'HELLO rackhud-panel 1 0.1.0 status\n')
            wait_for(lambda: self.bridge.status()['busy'] is None)
            self.assertIsNone(self.bridge.status()['error'])
            self.assertEqual(self.bridge.status()['firmware'], 'status')
            self.assertEqual((self.path / 'port').read_text().strip(), str(self.port))


class FrameTests(unittest.TestCase):
    def test_warning_counts_as_running(self):
        from rackhud.panel import lab_frame
        hosts = [dict(id='a', name='a', kind='proxmox', status='warn'), dict(id='b', name='b', kind='linux', status='down')]
        frame = lab_frame(dict(hosts=hosts, guests=[], storage=[], alerts=[]))
        self.assertEqual(frame['sum'][:2], [1, 2])
        self.assertEqual([h[2] for h in frame['h']], [2, 0])

    def test_full_frame_is_bounded_printable_ascii(self):
        from rackhud.panel import lab_frame, encode_frame
        name = '\\"é\n' * 20
        hosts = [dict(id=f'h{i}', name=name, kind='proxmox', status='up', cpu=.5) for i in range(12)]
        guests = [dict(name=name, host='h0', kind='vm', status='up') for _ in range(40)]
        storage = [dict(name=name, host='h0', status='up') for _ in range(16)]
        alerts = [dict(title=name * 3, level='warn') for _ in range(8)]
        encoded = encode_frame(lab_frame(dict(hosts=hosts, guests=guests, storage=storage, alerts=alerts)))
        self.assertLess(len(encoded), 6144)
        self.assertTrue(all(32 <= c <= 126 for c in encoded[:-1]))
        frame = json.loads(encoded)
        self.assertEqual(frame['sum'], [12, 12, 40, 40, 8])
        self.assertEqual([len(frame[key]) for key in ('h', 'g', 's', 'a')], [12, 40, 16, 8])
        self.assertEqual(frame['h'][0][1:5], ['x', 1, 500, -1])
