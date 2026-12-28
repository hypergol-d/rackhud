# SPDX-License-Identifier: MIT
import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import unittest

loader = importlib.machinery.SourceFileLoader('rackhud_kiosk', str(
    Path(__file__).resolve().parents[2] / 'src/session/rackhud-kiosk'))
spec = importlib.util.spec_from_loader(loader.name, loader)
kiosk = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = kiosk
loader.exec_module(kiosk)


class SessionTests(unittest.TestCase):
    def test_touches_stop_being_mouse_clicks_once(self):
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.object(kiosk.subprocess, 'run') as run:
            config, marker = Path(tmp) / 'rc.xml', Path(tmp) / 'data/touch-set'
            self.assertFalse(kiosk.native_touch(config, marker))  # autotouch has not run yet
            config.write_text('<?xml version="1.0"?>\n<openbox_config xmlns="http://openbox.org/3.4/rc">\n'
                              '\t<touch deviceName="QDtech MPI7003 (USB 1-1)" mapToOutput="HDMI-A-1" mouseEmulation="yes"/>\n'
                              '\t<touch deviceName="other" mapToOutput="DSI-1" mouseEmulation="yes"/>\n</openbox_config>\n')
            self.assertTrue(kiosk.native_touch(config, marker))
            text = config.read_text()
            self.assertIn('mapToOutput="HDMI-A-1" mouseEmulation="no"/>', text)
            self.assertIn('mapToOutput="DSI-1" mouseEmulation="yes"/>', text)
            self.assertTrue(marker.exists())
            run.assert_called_once()
            self.assertFalse(kiosk.native_touch(config, marker))

    def test_idle_returns_from_other_page_but_not_same_origin_login(self):
        home = 'https://dashboard.example:443/status'
        self.assertTrue(kiosk.away('https://dashboard.example/settings', home))
        self.assertFalse(kiosk.away('https://dashboard.example/auth/sign-in?next=%2Fstatus', home))
        self.assertTrue(kiosk.away('https://other.example/login', home))
        self.assertFalse(kiosk.away('https://dashboard.example/status', home))

    def test_cdp_websocket_client_masks_calls_and_handles_ping(self):
        from unittest.mock import patch
        import base64
        import hashlib
        import json
        import socket
        import struct
        import threading

        client, server = socket.socketpair()
        def serve():
            with server, server.makefile('rb') as wire:
                wire.readline()
                headers = {}
                while (line := wire.readline()) != b'\r\n':
                    key, value = line.decode().split(':', 1)
                    headers[key.lower()] = value.strip()
                accept = base64.b64encode(hashlib.sha1((headers['sec-websocket-key'] +
                    '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
                server.sendall(b'HTTP/1.1 101 Switching Protocols\r\n'
                               b'Connection: Upgrade\r\nUpgrade: websocket\r\n'
                               b'Sec-WebSocket-Accept: ' + accept + b'\r\n\r\n')
                def read_masked():
                    opcode, length = struct.unpack('!BB', wire.read(2))
                    assert length & 128
                    mask = wire.read(4)
                    return opcode, bytes(b ^ mask[i % 4]
                                         for i, b in enumerate(wire.read(length & 127)))
                op, data = read_masked()
                assert op == 0x81 and json.loads(data)['method'] == 'Page.reload'
                server.sendall(b'\x89\x01x')
                assert read_masked() == (0x8a, b'x')
                answer = b'{"id":1,"result":{}}'
                server.sendall(bytes((0x01, 7)) + answer[:7] +
                               bytes((0x80, len(answer) - 7)) + answer[7:])
        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        client.settimeout(2)
        with patch.object(kiosk.socket, 'create_connection', return_value=client):
            self.assertEqual(kiosk.cdp(12345, '/devtools/page/test', 'Page.reload'), {})
        thread.join(2)

    def test_stale_profile_lock_leaves_live_browser_and_cookies_alone(self):
        import os
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            cookies = profile / 'Cookies'
            cookies.touch()
            with subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)',
                                   f'--user-data-dir={profile}']) as process:
                try:
                    (profile / 'SingletonLock').symlink_to(f'{kiosk.socket.gethostname()}-{process.pid}')
                    with self.assertRaises(kiosk.ProfileBusy):
                        kiosk.prepare_profile(profile, 1)
                finally:
                    process.terminate()
            (profile / 'SingletonSocket').symlink_to('/missing/old/socket')
            kiosk.prepare_profile(profile, 1.25)
            self.assertFalse(os.path.lexists(profile / 'SingletonLock'))
            self.assertFalse(os.path.lexists(profile / 'SingletonSocket'))
            self.assertTrue(cookies.exists())


class TargetTests(unittest.TestCase):
    def test_desktop_target_uses_explicit_launch_fallback(self):
        target = kiosk.Target.parse({'mode': 'desktop', 'url': None}, 'http://127.0.0.1:7800/')
        self.assertEqual((target.mode, target.url), ('desktop', 'http://127.0.0.1:7800/'))

    def test_pins_are_exact_spki_digests(self):
        pin = 'A' * 43 + '='
        target = kiosk.Target.parse({'mode': 'url', 'url': 'https://example.org',
                                    'pins': [pin, pin, pin + ',*', 'a' * 64]}, '')
        self.assertEqual(target.pins, (pin,))

    def test_url_cannot_be_a_switch_or_use_credentials(self):
        for url in ('--no-sandbox', 'file:///etc/passwd', 'https://user:pswd@example.org'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                kiosk.Target.parse({'mode': 'url', 'url': url}, '')
