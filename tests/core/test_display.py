# Copyright (c) 2026 HyprMini
import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))


class LocalPage(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/redirect':
            self.send_response(302)
            self.send_header('Location', '/final')
            self.end_headers()
            return
        data = b'<html><title>A &amp; B</title></html>'
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_): pass


class DisplayTests(unittest.TestCase):
    def serve(self, context=None):
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), LocalPage)
        if context:
            server.socket = context.wrap_socket(server.socket, server_side=True)
        worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .02})
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_port

    def test_http_status_title_redirect_and_lan_localhost_block(self):
        from rackhud.certs import inspect
        port = self.serve()
        url = f'http://127.0.0.1:{port}/redirect'
        data, pin = inspect(url, local=True)
        self.assertTrue(data['ok'], data)
        self.assertEqual((200, 'A & B', url.replace('redirect', 'final')),
                         (data['status'], data['title'], data['final_url']))
        self.assertIsNone(pin)
        self.assertFalse(inspect(url, local=False)[0]['ok'])

    @unittest.skipUnless(shutil.which('openssl'), 'openssl binary is required')
    def test_kiosk_accepts_only_a_matching_certificate_fingerprint(self):
        from rackhud.server import App
        with tempfile.TemporaryDirectory() as tmp:
            key, crt = [str(Path(tmp) / name) for name in ('test.key', 'test.pem')]
            subprocess.run(['openssl', 'req', '-newkey', 'rsa:2048', '-nodes', '-x509', '-subj', '/CN=RackHUD Test',
                            '-days', '1', '-keyout', key, '-out', crt], capture_output=True, check=True, timeout=6)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(crt, key)
            port = self.serve(context)
            url = f'https://127.0.0.1:{port}/redirect'
            app = App(dev=True, state_dir=tmp, local_port=0)
            app.start()
            self.addCleanup(app.stop)
            from test_api import APITests
            request = APITests.request.__get__(type('Client', (), {'local_port': app.local_port})())
            preview = request('POST', '/api/display/test', body={'url': url})[2]
            self.assertFalse(preview['cert']['trusted'])
            self.assertIn('RackHUD Test', preview['cert']['subject'])
            self.assertEqual(preview['title'], 'A & B')
            self.assertEqual(request('POST', '/api/display/trust', body={'url': url, 'sha256': '0' * 64})[0], 400)
            self.assertEqual(request('POST', '/api/display/trust', body={'url': url, 'sha256': preview['cert']['sha256']})[0], 200)
            app.store.save(phase='ready', display={'mode': 'url', 'url': url, 'idle_return': 60, 'zoom': 1.0})
            response = request('GET', '/api/kiosk/next?timeout=0')[2]['target']
            ref = subprocess.run(['openssl', 'x509', '-in', crt, '-noout', '-pubkey'], check=True, capture_output=True).stdout
            der = subprocess.run(['openssl', 'pkey', '-pubin', '-outform', 'DER'], input=ref, check=True, capture_output=True).stdout
            import base64
            import hashlib
            self.assertEqual(response['pins'], [base64.b64encode(hashlib.sha256(der).digest()).decode()])

    def test_root_rpc_responds_over_one_connected_socket(self):
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / 'src'))
        client, service = socket.socketpair()
        with client, service, subprocess.Popen([sys.executable, '-m', 'rackhud.priv'], stdin=service,
                                               stdout=service, stderr=subprocess.PIPE, env=env) as proc:
            client.settimeout(3)
            client.sendall(b'{"op":"set_timezone","tz":"../../etc/passwd"}\n')
            with client.makefile('rb') as stream:
                reply = json.loads(stream.readline())
            self.assertFalse(reply['ok'])
            self.assertIn('time zone', reply['error'])
            self.assertEqual(proc.wait(timeout=3), 0, proc.stderr.read())
