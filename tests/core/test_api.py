# Copyright (c) 2026 HyprMini
import http.client
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))


class FakeLab:
    def __init__(self):
        self.command = None
        self.reports = []

    def start(self): pass
    def stop(self): pass
    def status(self): return {'ready': True, 'detail': ''}
    def snapshot(self): return {'v': 1, 'hosts': [{'id': 'self'}]}
    def join(self, base):
        self.command = 'curl -fsSL ' + base + '/add/Q7KM | sh'
        return dict(code='Q7KM', command=self.command, expires=123)
    def join_status(self): return dict(code='Q7KM', command=self.command, expires=123, attempts=[])
    def join_script(self, code, base_url, client_ip): return '#!/bin/sh\n' if code == 'Q7KM' else None
    def join_report(self, code, body, client_ip):
        if code != 'Q7KM':
            return False
        self.reports.append(body)
        return True
    def scan_start(self): pass
    def scan_status(self): return {'running': False, 'found': []}
    def remove(self, host_id): pass
    def admin(self): return {'url_path_port': 7655, 'user': 'user', 'password': 'private'}


class APITests(unittest.TestCase):
    def setUp(self):
        from rackhud.server import App
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / 'index.html').write_text('<title>RackHUD</title>')
        self.lab = FakeLab()
        self.app = App(dev=True, state_dir=root, web_dir=root, firmware_dir=root,
                       local_port=0, lan_port=0, lan_bind='127.0.0.1', lab=self.lab)
        self.app.start()
        self.addCleanup(self.app.stop)
        self.local_port = self.app.local_port

    def request(self, method, path, *, port=None, body=None, cookie=None, header=True, host=None):
        conn = http.client.HTTPConnection('127.0.0.1', port if port is not None else self.local_port, timeout=4)
        try:
            headers = {'X-RackHUD': '1'} if header else {}
            if cookie:
                headers['Cookie'] = cookie
            if host:
                headers['Host'] = host
            conn.request(method, path, body=None if body is None else json.dumps(body), headers=headers)
            response = conn.getresponse()
            result = response.read()
            if response.getheader('Content-Type', '').startswith('application/json'):
                result = json.loads(result)
            return response.status, response.headers, result
        finally:
            conn.close()

    def open_lan(self):
        status, _, result = self.request('POST', '/api/lan', body={'open': True})
        self.assertEqual(status, 200, result)
        return self.app.lan_port, result['code']

    def test_authorization_matrix(self):
        self.assertEqual(self.request('GET', '/healthz', header=False)[2], {'ok': True})
        self.assertEqual(self.request('GET', '/api/state', host='untrusted.example')[0], 403)
        self.assertEqual(self.request('POST', '/api/lan', body={'open': True}, header=False)[0], 403)
        state = self.request('GET', '/api/state', header=False)[2]
        self.assertTrue(state['local'])
        self.assertFalse(state['lan']['open'])
        port, code = self.open_lan()
        self.assertEqual(self.request('GET', '/api/state', port=port)[0], 403)
        self.assertEqual(self.request('GET', '/?c=!bad', port=port)[0], 403)
        self.assertEqual(self.request('GET', '/?c=' + code, port=port, host='bad.example')[0], 403)
        status, headers, _ = self.request('GET', '/?c=' + code, port=port)
        self.assertEqual(status, 303)
        self.assertIn('HttpOnly', headers['Set-Cookie'])
        self.assertIn('SameSite=Strict', headers['Set-Cookie'])
        cookie = headers['Set-Cookie'].split(';', 1)[0]
        status, headers, state = self.request('GET', '/api/state', port=port, cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertFalse(state['local'])
        self.assertNotIn('code', state['lan'])
        self.assertNotIn(code, str(state['lan']))
        for path in ('/api/wifi', '/api/lab/admin', '/api/kiosk/next', '/api/update', '/api/factory'):
            self.assertEqual(self.request('GET', path, port=port, cookie=cookie)[0], 403)
        self.assertEqual(self.request('POST', '/api/display', port=port, cookie=cookie, body={'mode': 'monitor'}, header=False)[0], 403)
        self.assertEqual(self.request('POST', '/api/display', port=port, cookie=cookie, body={'mode': 'monitor'})[0], 200)
        self.assertEqual(self.request('POST', '/api/power', port=port, cookie=cookie, body={'action': 'reboot'})[0], 403)
        self.assertEqual(self.request('POST', '/api/update/check', port=port, cookie=cookie, body={})[0], 403)
        self.assertEqual(self.request('POST', '/api/update/check', body={})[0], 200)

    def test_join_is_code_only_not_cookie(self):
        reply = self.request('POST', '/api/lab/join', body={})
        self.assertEqual(reply[2]['code'], 'Q7KM')
        port = self.app.lan_port
        self.assertEqual(self.request('GET', '/add/Q7KM', port=port, header=False)[2], b'#!/bin/sh\n')
        self.assertEqual(self.request('GET', '/add/nope', port=port)[0], 403)
        self.assertEqual(self.request('POST', '/add/Q7KM/report', port=port, header=False, body={})[0], 403)
        self.assertEqual(self.request('POST', '/add/Q7KM/report', port=port,
                                      body=dict(id='a1', name='host', kind='linux', state='working', detail='Setting up'))[0], 200)
        self.assertEqual(self.lab.reports[0]['id'], 'a1')

    def test_account_and_kiosk_flow(self):
        self.assertEqual(self.request('POST', '/api/setup/account', body=dict(name='root', password='aaaaaaaa'))[0], 400)
        self.assertEqual(self.request('POST', '/api/setup/finish', body={})[0], 400)
        self.assertEqual(self.request('POST', '/api/setup/account', body=dict(name='rackhud-qa-user', password='aaaaaaaa'))[0], 200)
        self.assertFalse((Path(self.tmp.name) / 'config.json').exists())
        self.assertEqual(self.request('POST', '/api/display', body=dict(mode='monitor'))[0], 200)
        self.assertEqual(self.request('POST', '/api/setup/finish', body={})[2], {'ok': True, 'reboot': True})
        self.assertEqual(self.request('GET', '/api/state')[2]['phase'], 'ready')
        status, _, answer = self.request('GET', '/api/kiosk/next?after=0&timeout=0')
        self.assertEqual(status, 200)
        self.assertEqual(answer['target']['mode'], 'monitor')
        self.assertEqual(self.request('POST', '/api/kiosk', body=dict(action='menu'))[0], 200)
        event = self.request('GET', '/api/kiosk/next?after=' + str(answer['seq']))[2]['events'][-1]
        self.assertEqual(event['action'], 'menu')

    def test_static_and_qr(self):
        status, headers, _ = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn("object-src 'none'", headers['Content-Security-Policy'])
        self.assertEqual(self.request('GET', '/%2e%2e/index.html')[0], 404)
        self.assertEqual(self.request('GET', '/config.json')[0], 404)
        status, headers, data = self.request('GET', '/api/qr.svg?text=hello')
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Type'], 'image/svg+xml')
        self.assertIn(b'viewBox="-4 -4 ', data)


class LANTests(unittest.TestCase):
    def test_cookie_expiry_and_extension(self):
        from rackhud.lan import Gate
        clock = [100.0]
        gate = Gate(clock=lambda: clock[0])
        gate.open()
        cookie = gate.exchange(gate.code, 'one')
        clock[0] += 1799
        self.assertTrue(gate.authorize(cookie, extend=True))
        clock[0] += 1799
        self.assertTrue(gate.authorize(cookie))
        clock[0] += 2
        self.assertFalse(gate.authorize(cookie))
        self.assertFalse(gate.active())

    def test_wrong_codes_limit_addresses_and_rotate_globally(self):
        from rackhud.lan import Gate, LANError
        clock = [100.0]
        gate = Gate(clock=lambda: clock[0])
        gate.open()
        original = gate.code
        for address in range(4):
            for _ in range(5):
                with self.assertRaises(LANError) as err:
                    gate.exchange('!', str(address))
                self.assertEqual(err.exception.status, 403)
            with self.assertRaises(LANError) as err:
                gate.exchange('!', str(address))
            self.assertEqual(err.exception.status, 429)
        self.assertNotEqual(original, gate.code)
        clock[0] += 61
        self.assertIsNotNone(gate.exchange(gate.code, '0'))
