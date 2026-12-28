"""Version-pinned integration. Every spawned server is reaped by unittest."""

import sys
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))

from rackhud.lab import Lab, pulse


ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / 'packaging/pulse/cache'


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def eventually(check, seconds=30):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        try:
            if result := check():
                return result
        except (OSError, ValueError):
            pass
        time.sleep(.2)
    raise AssertionError('Condition did not become true')


PVE_STUB = r'''#!/bin/sh
printf '%s %s\n' "${0##*/}" "$*" >> /var/tmp/calls
case "${0##*/} $*" in
    'pveversion --verbose') echo 'pve-manager/8.3.0/test' ;;
    pveversion*) echo 'pve-manager/8.3.0/test (running kernel: 6.8.12-1-pve)' ;;
    'pveum user token add '*) echo '{"value":"00000000-1111-2222-3333-444444444444"}' ;;
esac
exit 0
'''


def fake_pve(node, requests):
    """Answer the few Proxmox API reads Pulse makes for one idle node."""
    answers = {
        '/api2/json/nodes': [{'node': node, 'status': 'online', 'cpu': 0.01, 'maxcpu': 4, 'mem': 1 << 30,
                              'maxmem': 8 << 30, 'disk': 1 << 30, 'maxdisk': 1 << 36, 'uptime': 1000}],
        '/api2/json/version': {'version': '8.3.0', 'release': '8.3'},
        f'/api2/json/nodes/{node}/status': {'cpu': 0.01, 'uptime': 1000, 'memory': {'total': 8 << 30, 'used': 1 << 30},
                                            'rootfs': {'total': 1 << 36, 'used': 1 << 30}},
        '/api2/json/cluster/status': [{'type': 'node', 'name': node, 'online': 1, 'local': 1}],
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            path = self.path.split('?')[0]
            requests.append(path)
            body = json.dumps({'data': answers.get(path, [])}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


class RealPulse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        archive = CACHE / 'pulse-v6.11.1-linux-amd64.tar.gz'
        if os.uname().machine != 'x86_64' or not Path(str(archive) + '.ok').is_file() or not archive.is_file():
            raise unittest.SkipTest('Checksum-verified amd64 Pulse archive is not available')
        temp = tempfile.TemporaryDirectory(prefix='rackhud-lab-')
        cls.addClassCleanup(temp.cleanup)
        cls.tree = Path(temp.name)
        subprocess.run(['tar', '-xzf', str(archive), '-C', temp.name, './VERSION', './scripts',
                        './bin/pulse', './bin/pulse-agent-linux-amd64', './bin/pulse-agent-linux-amd64.sig',
                        './bin/pulse-agent-linux-amd64.sshsig'], check=True)
        cls.bin = cls.tree / 'bin/pulse'
        cls.assert_version = subprocess.check_output([cls.bin, '--version'], text=True)
        if cls.assert_version.strip() != 'Pulse v6.11.1':
            raise AssertionError(cls.assert_version)

    @contextmanager
    def engine(self, mock=False, ram=False):
        with tempfile.TemporaryDirectory(prefix='rackhud-data-') as state:
            listen = port()
            url = f'http://127.0.0.1:{listen}'
            env = dict(os.environ, PULSE_DATA_DIR=state, PULSE_BIN_DIR=str(self.tree / 'bin'),
                       BIND_ADDRESS='127.0.0.1', FRONTEND_PORT=str(listen), PULSE_TELEMETRY='false',
                       PULSE_DISABLE_AUTO_UPDATE='true', PULSE_MOCK_MODE=str(mock).lower())
            if ram:
                tmp = tempfile.TemporaryDirectory(prefix='rackhud-metrics-', dir='/dev/shm')
                self.addCleanup(tmp.cleanup)
                env['PULSE_METRICS_DB_PATH'] = str(Path(tmp.name) / 'metrics.db')
            with tempfile.TemporaryFile() as logs:
                proc = subprocess.Popen([self.bin], cwd=self.tree, env=env, stdout=logs, stderr=logs)
                try:
                    eventually(lambda: pulse.request(url, '/api/health'))
                    yield url, state, proc
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()

    def test_bootstrap_snapshot_and_scopes(self):
        # The release build ignores PULSE_MOCK_MODE; real hosts are exercised below.
        with self.engine(mock=True) as (url, state, _):
            creds = pulse.configure(url, state, self.bin)
            self.assertEqual((Path(state) / pulse.CREDENTIALS).stat().st_mode & 0o777, 0o640)
            self.assertEqual(pulse.configure(url, state, self.bin), creds)
            with self.assertRaises(HTTPError) as failure:
                pulse.request(url, '/api/security/tokens', token=creds['read'])
            self.assertEqual(failure.exception.code, 403)
            failure.exception.close()
            with patch.dict(os.environ, RACKHUD_PULSE_DATA_DIR=state, RACKHUD_PULSE_BIN=str(self.bin)):
                lab = Lab(state, url, True, lambda *_: None)
                lab.start()
                try:
                    snap = eventually(lambda: lab.snapshot() if lab.status()['ready'] else None)
                    self.assertEqual(snap['hosts'][-1]['id'], 'self')
                    self.assertEqual(snap['alerts'], [])
                    self.assertEqual(lab.admin()['password'], creds['password'])
                    base = 'http://127.0.0.1'
                    script = lab.join_script(lab.join(base)['code'], base, '127.0.0.1')
                    self.assertIn(f"pulse_url={url}", script)
                    self.assertIn('SSH_SENSORS_PUBLIC_KEY=""', script)
                    self.assertNotIn("pve_token=''", script)
                    self.assertNotIn("agent_token=''", script)
                    eventually(lambda: pulse.request(url, '/api/alerts/config', token=creds['read']).get('activationState') == 'active')
                finally:
                    lab.stop()

    @contextmanager
    def join_server(self, lab):
        class Setup(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                script = lab.join_script(self.path.split('/')[-1], base, self.client_address[0])
                self.send_response(200 if script else 404)
                self.end_headers()
                if script:
                    self.wfile.write(script.encode())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                ok = lab.join_report(self.path.split('/')[-2], body, self.client_address[0])
                self.send_response(200 if ok else 404)
                self.end_headers()

        with ThreadingHTTPServer(('127.0.0.1', 0), Setup) as httpd:
            base = f'http://127.0.0.1:{httpd.server_port}'
            thread = threading.Thread(target=httpd.serve_forever)
            thread.start()
            try:
                yield base, lab.join(base)['command']
            finally:
                httpd.shutdown()
                thread.join()

    def test_systemd_join_root_sudo_and_unsupported(self):
        image = os.environ.get('RACKHUD_LAB_TEST_IMAGE', 'localhost/rackhud-lab-systemd:test')
        if not shutil.which('podman') or subprocess.call(['podman', 'image', 'exists', image]) != 0:
            self.skipTest('Requires podman and a local amd64 image with systemd, sudo, and curl')
        with self.engine(ram=True) as (url, state, pid):
            pulse.configure(url, state, self.bin)
            with patch.dict(os.environ, RACKHUD_PULSE_DATA_DIR=state), patch('rackhud.lab.identities', return_value=set()):
                lab = Lab(state, url, True, lambda *_: None)
                lab.start()
                try:
                    with self.join_server(lab) as (_, command):
                        for root in (True, False):
                            label = 'rackhud-' + ('root-' if root else 'sudo-') + secrets.token_hex(3)
                            subprocess.run(['podman', 'run', '-d', '--rm', '--network=host', '--systemd=always',
                                            '--cap-add=SYS_ADMIN',  # rootless only: unit sandboxing needs it
                                            '--name', label, '--hostname', label, image, '/lib/systemd/systemd'],
                                           check=True, capture_output=True, timeout=20)
                            try:
                                def run(args, user='root', check=True):
                                    return subprocess.run(['podman', 'exec', '--user', user, label, *args],
                                                          check=check, capture_output=True, text=True, timeout=65)

                                eventually(lambda: run(['test', '-d', '/run/systemd/system'], check=False).returncode == 0)
                                if not root:
                                    run(['sh', '-c', 'useradd -m joiner; printf "%s\\n" "joiner ALL=(root) NOPASSWD: ALL" > /etc/sudoers.d/joiner; chmod 440 /etc/sudoers.d/joiner'])
                                result = run(['sh', '-c', command], 'root' if root else 'joiner', check=False)
                                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                                self.assertIn('Monitoring is set up', result.stdout)
                                run(['systemctl', 'is-active', 'pulse-agent'])
                                unit = run(['systemctl', 'cat', 'pulse-agent']).stdout
                                self.assertIn('--command-authority monitoring-only', unit)
                                self.assertNotIn('--enable-commands', unit)
                                host = eventually(lambda: next((h for h in lab.snapshot()['hosts'] if h['name'] == label), None))
                                self.assertIn(host['status'], ('up', 'warn'))
                                self.assertEqual(next(a['state'] for a in lab.join_status()['attempts'] if a['name'] == label), 'connected')
                                # Both printed undo commands, typed exactly as shown: Pulse's own
                                # uninstall while the system is listed, the plain one after removal.
                                if root:
                                    undo = result.stdout.split('run this here: ')[1].splitlines()[0]
                                else:
                                    lab.remove(host['id'])
                                    undo = result.stdout.split('run this instead: ')[1].splitlines()[0]
                                removed = run(['sh', '-c', undo], 'root' if root else 'joiner', check=False)
                                self.assertEqual(removed.returncode, 0, removed.stdout + removed.stderr)
                                run(['sh', '-c', 'test ! -e /usr/local/bin/pulse-agent && '
                                     'test ! -e /etc/systemd/system/pulse-agent.service && '
                                     'test ! -e /var/lib/pulse-agent/token && ! pgrep -x pulse-agent'])
                                eventually(lambda: all(h['name'] != label for h in lab.snapshot()['hosts']))
                            finally:
                                subprocess.run(['podman', 'stop', '--time', '2', label], check=False, capture_output=True, timeout=15)
                        unsupported = subprocess.run(['podman', 'run', '--rm', '--network=host', image, 'sh', '-c',
                                                      command + '; rc=$?; test ! -e /usr/local/bin/pulse-agent || exit 90; exit "$rc"'],
                                                     text=True, capture_output=True, timeout=30)
                        self.assertEqual(unsupported.returncode, 1, unsupported.stdout + unsupported.stderr)
                        self.assertIn("doesn't use systemd", unsupported.stderr)
                finally:
                    lab.stop()


    def test_proxmox_join_with_stub_node(self):
        image = os.environ.get('RACKHUD_LAB_TEST_IMAGE', 'localhost/rackhud-lab-systemd:test')
        if not shutil.which('podman') or not shutil.which('openssl') or \
                subprocess.call(['podman', 'image', 'exists', image]) != 0:
            self.skipTest('Requires podman, openssl and the local test image')
        label = 'rackhud-pve-' + secrets.token_hex(3)
        requests = []
        with tempfile.TemporaryDirectory(prefix='rackhud-pve-') as work:
            work = Path(work)
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                            '-subj', '/CN=' + label, '-addext', 'subjectAltName=IP:127.0.0.1',
                            '-keyout', work / 'key.pem', '-out', work / 'cert.pem'], check=True, capture_output=True)
            stubs = work / 'bin'
            stubs.mkdir()
            for name in ('pveversion', 'pveum', 'pvesh', 'pvesm', 'apt-get'):
                (stubs / name).write_text(PVE_STUB)
                (stubs / name).chmod(0o755)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(work / 'cert.pem', work / 'key.pem')
            try:
                server = ThreadingHTTPServer(('127.0.0.1', 8006), fake_pve(label, requests))
            except OSError:
                self.skipTest('Port 8006 is in use')
            server.socket = context.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                with self.engine(ram=True) as (url, state, _):
                    pulse.configure(url, state, self.bin)
                    with patch.dict(os.environ, RACKHUD_PULSE_DATA_DIR=state), \
                            patch('rackhud.lab.identities', return_value=set()):
                        lab = Lab(state, url, True, lambda *_: None)
                        lab.start()
                        try:
                            with self.join_server(lab) as (_, command):
                                subprocess.run(['podman', 'run', '-d', '--rm', '--network=host', '--name', label,
                                                '--hostname', label, '-v', f'{stubs}:/stubs:ro', '--systemd=always',
                                                '--cap-add=SYS_ADMIN', image, '/lib/systemd/systemd'],
                                               check=True, capture_output=True, timeout=20)
                                try:
                                    def run(shell, *flags):
                                        return subprocess.run(
                                            ['podman', 'exec', *flags, label, 'sh', '-c',
                                             'export PATH=/stubs:$PATH; ' + shell],
                                            capture_output=True, text=True, timeout=60)

                                    eventually(lambda: run('test -d /run/systemd/system').returncode == 0)
                                    # Somebody's own Pulse agent must be left exactly as it was.
                                    run('echo theirs > /etc/systemd/system/pulse-agent.service')
                                    result = run(command, '-t')
                                    self.assertEqual(result.returncode, 0, result.stdout)
                                    self.assertIn('already runs a Pulse agent', result.stdout)
                                    self.assertIn('already runs a Pulse agent', lab.join_status()['attempts'][0]['detail'])
                                    self.assertEqual(run('cat /etc/systemd/system/pulse-agent.service; test ! -e /usr/local/bin/pulse-agent').stdout, 'theirs\n')
                                    run('rm /etc/systemd/system/pulse-agent.service /var/tmp/calls')
                                    # -t gives a real terminal and no input: any prompt would time out.
                                    result = run(command, '-t')
                                    self.assertEqual(result.returncode, 0, result.stdout)
                                    self.assertIn('Monitoring is set up.', result.stdout)
                                    undo = result.stdout.split('run this here: ')[1].splitlines()[0].strip()
                                    calls = run('cat /var/tmp/calls').stdout.splitlines()
                                    changes = [c for c in calls if not c.startswith(('pveversion', 'pveum user list',
                                                                                    'pveum user token list'))]
                                    token = 'pulse-127-0-0-1'
                                    self.assertEqual(changes, [
                                        'pveum user add pulse-monitor@pve --comment Pulse monitoring service',
                                        f'pveum user token add pulse-monitor@pve {token} --privsep 1 --output-format json',
                                        'pveum aclmod / -user pulse-monitor@pve -role PVEAuditor',
                                        f'pveum aclmod / -token pulse-monitor@pve!{token} -role PVEAuditor'])
                                    clean = run('test -z "$(ls -A /root/.ssh 2>/dev/null)" && '
                                                'test ! -e /usr/local/sbin/pulse-sensors && test ! -e /etc/sudoers.d/pulse-agent')
                                    self.assertEqual(clean.returncode, 0)
                                    self.assertEqual(run('systemctl is-active pulse-agent; systemctl show -P User pulse-agent').stdout.split(), ['active', 'pulse-agent'])
                                    unit = run('systemctl cat pulse-agent').stdout
                                    for flag in ('--command-authority monitoring-only', '--enable-proxmox=false', '--enable-docker=false'):
                                        self.assertIn(flag, unit)
                                    host = eventually(lambda: next(
                                        (h for h in lab.snapshot()['hosts'] if h['name'] == label), None))
                                    self.assertEqual(host['kind'], 'proxmox')
                                    if any(p.read_text().strip() == 'coretemp' for p in Path('/sys/class/hwmon').glob('*/name')):
                                        rows = eventually(lambda: [h for h in lab.snapshot()['hosts'] if h['name'] == label
                                                                   and h['temp']], 90)
                                        self.assertTrue(20 < rows[0]['temp'] < 110, rows)
                                    # The agent and the API describe one system, not two.
                                    self.assertEqual([h['kind'] for h in lab.snapshot()['hosts'] if h['name'] == label], ['proxmox'])
                                    self.assertEqual(lab.join_status()['attempts'][0]['state'], 'connected')
                                    self.assertIn('/api2/json/nodes', requests)
                                    lab.remove(host['id'])
                                    eventually(lambda: all(h['name'] != label for h in lab.snapshot()['hosts']))
                                    self.assertEqual(run(undo).returncode, 0)
                                    gone = run('test ! -e /usr/local/bin/pulse-agent && test ! -e /etc/pulse-agent && '
                                               'test ! -e /var/lib/pulse-agent && ! id pulse-agent && ! pgrep -x pulse-agent')
                                    self.assertEqual(gone.returncode, 0, gone.stdout + gone.stderr)
                                finally:
                                    subprocess.run(['podman', 'stop', '--time', '1', label],
                                                   capture_output=True, timeout=15)
                        finally:
                            lab.stop()
            finally:
                server.shutdown()
                server.server_close()
                thread.join()

    def test_service_init_keeps_credentials_group_readable(self):
        with tempfile.TemporaryDirectory(prefix='rackhud-init-') as work:
            work = Path(work)
            shutil.copy(ROOT / 'src/systemd/rackhud-pulse-init', work / 'rackhud-pulse-init')
            shutil.copy(ROOT / 'src/rackhud/lab/pulse.py', work / 'pulse.py')
            state = work / 'state'
            state.mkdir()
            state.chmod(0o750)
            env = dict(os.environ, RACKHUD_PULSE_DATA_DIR=str(state), PULSE_DATA_DIR=str(state / 'data'),
                       RACKHUD_PULSE_BIN=str(self.bin), PULSE_BIN_DIR=str(self.tree / 'bin'),
                       PYTHONDONTWRITEBYTECODE='1')
            subprocess.run([sys.executable, work / 'rackhud-pulse-init'], env=env, cwd=self.tree,
                           check=True, umask=0o027, timeout=50)
            creds = state / pulse.CREDENTIALS
            self.assertEqual(creds.stat().st_mode & 0o777, 0o640)
            self.assertEqual(state.stat().st_mode & 0o777, 0o750)
            self.assertEqual((state / 'data').stat().st_mode & 0o077, 0)
            self.assertIn('read', pulse.read_credentials(state))
            creds.chmod(0o644)
            with self.assertRaises(PermissionError):
                pulse.read_credentials(state)
        unit = (ROOT / 'src/systemd/rackhud-pulse.service').read_text()
        for line in ('User=rackhud-pulse', 'Group=rackhud-pulse', 'UMask=0027', 'StateDirectoryMode=0750'):
            self.assertIn(line + '\n', unit)

    def test_join_addresses_on_the_lan(self):
        lab = Lab('/nonexistent', 'http://127.0.0.1:7655', True, lambda *_: None)
        minted = lab.join('http://192.168.1.50')
        self.assertEqual(minted['command'], f"curl -fsSL http://192.168.1.50/add/{minted['code']} | sh")
        with patch.object(lab, '_api', side_effect=OSError):
            script = lab.join_script(minted['code'], 'http://192.168.1.50', '192.168.1.20')
        self.assertIn('pulse_url=http://192.168.1.50:7655\n', script)
        self.assertIn('report_url=http://192.168.1.50/add/', script)
        self.assertEqual(subprocess.run(['sh', '-n'], input=script, text=True).returncode, 0)
