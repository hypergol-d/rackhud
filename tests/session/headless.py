#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Integration checks inside an isolated Debian/labwc/Chromium container.

Requires the session files installed under /usr/lib/rackhud/session, the menu
entry and autostart file installed, and a writable path for test screenshots.
See README.md. No commands here should run on an interactive desktop.
"""
import http.server
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

ROOT = Path('/usr/lib/rackhud/session')
loader = importlib.machinery.SourceFileLoader('rackhud_kiosk', str(ROOT / 'rackhud-kiosk'))
spec = importlib.util.spec_from_loader(loader.name, loader)
kiosk = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = kiosk
loader.exec_module(kiosk)


class API(http.server.ThreadingHTTPServer):
    def __init__(self):
        super().__init__(('127.0.0.1', 0), Handler)
        self.origin = f'http://127.0.0.1:{self.server_port}'
        self.up = True
        self.target = dict(mode='setup', url=self.origin + '/', zoom=1, pins=[], idle_return=2)
        self.seq = 0
        self.events = []
        self.reloads = 0
        self.long_polls = 0
        self.changed = threading.Condition()

    def update(self, event=None, **target):
        with self.changed:
            self.target.update(target)
            self.seq += 1
            if event:
                self.events.append(dict(seq=self.seq, action=event))
            self.changed.notify_all()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        server = self.server
        path = urlsplit(self.path).path
        if path == '/healthz':
            return self.reply(200 if server.up else 503, {'ok': server.up})
        if path == '/api/kiosk/next':
            if not server.up:
                return self.reply(503, {'ok': False})
            params = parse_qs(urlsplit(self.path).query)
            after, timeout = int(params['after'][0]), int(params['timeout'][0])
            with server.changed:
                if timeout:
                    assert timeout == 25
                    server.long_polls += 1
                    server.changed.wait_for(lambda: server.seq != after, timeout=1)
                packet = dict(seq=server.seq, events=[e for e in server.events if e['seq'] > after],
                              target=dict(server.target))
            return self.reply(200, packet)
        if path == '/favicon.ico':
            return self.reply(404, {})
        server.reloads += 1
        self.reply(200, ('<!doctype html><meta charset="utf-8"><title>RackHUD fixture</title>'
                       '<body style="background:#16161a;color:#f3f1ec;font:24px system-ui;'
                       'padding:60px"><h1 style="color:#e0612a">RackHUD fixture</h1>'
                       f'<p>Path: {path}</p><p id="route"></p>'
                       '<script>onhashchange=()=>route.textContent=location.hash;onhashchange()</script>'))

    def reply(self, code, data):
        payload = (data if isinstance(data, str) else json.dumps(data)).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'text/html; charset=utf-8' if isinstance(data, str) else 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass


def wait_for(fn, label, timeout=12):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            val = fn()
            if val:
                return val
        except (OSError, ValueError, IndexError, KeyError, AttributeError, StopIteration):
            pass
        time.sleep(0.1)
    raise AssertionError(label)


def main():
    assert os.environ.get('RACKHUD_HEADLESS_TEST') == '1'
    work = Path(os.environ['HOME'])
    shots = Path(sys.argv[1])
    profile = work / '.local/share/rackhud/chromium'
    devices = work / 'input'
    devices.mkdir()
    marker = work / 'piwiz-called'
    blank = work / 'would-blank'
    desktop = work / 'Desktop'
    desktop.mkdir()
    fake_wizard = work / 'piwiz'
    fake_wizard.write_text(f'#!/bin/sh\ntouch {marker}\n')
    fake_wizard.chmod(0o755)
    bad_browser = work / 'fails'
    bad_browser.write_text(f'#!/bin/sh\nprintf . >> {work / "launches"}\nexit 1\n')
    bad_browser.chmod(0o755)
    executable = work / 'chromium'
    executable.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {work / "flags"}\n'
                          'exec /usr/bin/chromium --no-sandbox --disable-gpu "$@"\n')
    executable.chmod(0o755)
    api = API()
    threading.Thread(target=api.serve_forever, daemon=True).start()
    os.environ.update(RACKHUD_LOCAL_PORT=str(api.server_port), RACKHUD_CHROMIUM=str(executable),
                      RACKHUD_PIWIZ=str(fake_wizard), RACKHUD_DEV='1', RACKHUD_INPUT_DIR=str(devices))

    def port():
        return int((profile / 'DevToolsActivePort').read_text().splitlines()[0])

    def page():
        return next(p for p in kiosk.json_http(port(), '/json/list', 0.5) if p['type'] == 'page')

    def cdp(method, **params):
        return kiosk.cdp(port(), '/devtools/page/' + page()['id'], method, params)

    def url(address):
        return wait_for(lambda: page()['url'] == address, f'URL not reached: {address}')

    def eval_js(expression):
        return cdp('Runtime.evaluate', expression=expression, returnByValue=True)['result']['value']

    def launch(*args, **env):
        proc = subprocess.Popen([str(ROOT / 'rackhud-kiosk'), *args], env={**os.environ, **env})
        children.append(proc)
        return proc

    def shot(name):
        time.sleep(0.35)
        file = shots / (name + '.png')
        subprocess.run(['grim', str(file)], check=True)
        assert file.read_bytes()[16:24] == b'\x00\x00\x04\x00\x00\x00\x02\x58', 'capture not 1024x600'

    children = []
    try:
        profile.mkdir(parents=True)
        (profile / 'SingletonLock').symlink_to('old-pi-2147483647')
        (profile / 'SingletonSocket').symlink_to('/nonexistent/socket')
        api.up = False
        p = launch('--autostart', RACKHUD_TEST_WIZARD='1')
        url((ROOT / 'holding.html').as_uri())
        with_page = lambda: eval_js('document.querySelector("h1")?.textContent') == 'Starting RackHUD'
        wait_for(with_page, 'holding page did not render')
        shot('holding')
        # Verify inhibition during the holding page by actually arming swayidle.
        idle = subprocess.Popen(['swayidle', '-w', 'timeout', '1', f'touch {blank}'])
        children.append(idle)
        time.sleep(1.5)
        assert not blank.exists(), 'idle blanking was not inhibited'
        api.up = True
        url(api.origin + '/')
        assert wait_for(lambda: eval_js('innerWidth === 1024 && innerHeight === 600'), 'not fullscreen')
        shot('setup')
        assert api.long_polls > 0
        first_port = port()
        assert launch().wait(3) == 0 and port() == first_port
        # Query by non-local Host; Chromium must not recognize an arbitrary host.
        binding = [line.split()[1] for line in Path('/proc/net/tcp').read_text().splitlines()[1:]
                   if line.split()[3] == '0A' and int(line.split()[1].split(':')[1], 16) == first_port]
        assert binding == [f'0100007F:{first_port:04X}'], binding
        api.update('menu')
        url(api.origin + '/#menu')
        shot('menu')
        api.update('home')
        url(api.origin + '/')
        n = api.reloads
        api.update('reload')
        wait_for(lambda: api.reloads > n, 'no reload')
        # Chromium saves cookies in batches, up to 30 s late. Crash it once this one is on disk.
        eval_js("document.cookie='rackhud_probe=present; Max-Age=600'; true")
        wait_for(lambda: any(b'rackhud_probe' in f.read_bytes() for f in profile.rglob('Cookies')),
                 'cookie was never saved to disk', timeout=50)
        old_pid = int(os.readlink(profile / 'SingletonLock').rsplit('-', 1)[1])
        os.kill(old_pid, signal.SIGKILL)
        wait_for(lambda: port() != first_port and page()['url'] == api.origin + '/', 'no crash restart')
        assert 'rackhud_probe=present' in eval_js('document.cookie'), 'sign-in lost after a crash'
        pin = 'A' * 43 + '='
        api.update(mode='url', url=api.origin + '/dashboard', zoom=1.25, pins=[pin])
        url(api.origin + '/dashboard')
        wait_for(lambda: eval_js('devicePixelRatio') == 1.25, 'native zoom missing')
        shot('url-zoom')
        argv = (work / 'flags').read_text().splitlines()
        assert ('--ignore-certificate-errors-spki-list=' + pin) in argv, argv
        assert '--ignore-certificate-errors' not in argv
        fifo = devices / 'event250'
        os.mkfifo(fifo)
        with fifo.open('r+b', buffering=0) as out:
            # Allow the launcher to discover the newly connected input device.
            for _ in range(6):
                out.write(kiosk.Input.EVENT.pack(0, 0, 1, 30, 1))
                time.sleep(0.4)
            cdp('Page.navigate', url=api.origin + '/details')
            for _ in range(6):
                out.write(kiosk.Input.EVENT.pack(0, 0, 1, 30, 1))
                time.sleep(0.45)
                assert page()['url'].endswith('/details'), 'returned during input'
        fifo.unlink()
        url(api.origin + '/dashboard')
        cdp('Page.navigate', url=api.origin + '/auth/sign-in')
        time.sleep(2.5)
        assert page()['url'].endswith('/auth/sign-in')
        api.update('exit')
        assert p.wait(5) == 0
        wait_for(blank.exists, 'idle inhibition not released')
        shot('desktop')
        api.update(mode='desktop', url=None, zoom=1, pins=[])
        assert launch('--autostart').wait(5) == 0
        icon = desktop / 'rackhud.desktop'  # a link: the file manager opens it without asking "Execute or open?"
        assert 'Type=Link' in icon.read_text() and not icon.stat().st_mode & 0o111, oct(icon.stat().st_mode)
        subprocess.run(['gtk-launch', 'rackhud'], check=True)
        url(api.origin + '/')
        # Labwc sends the same xdg_toplevel.close event as Alt+F4 using wtype.
        subprocess.run(['wtype', '-M', 'alt', '-k', 'F4', '-m', 'alt'], check=True)
        wait_for(lambda: not os.path.lexists(profile / 'SingletonLock'), 'Alt+F4 did not close')
        time.sleep(1.5)
        assert not os.path.lexists(profile / 'SingletonLock'), 'user close relaunched'
        api.up = False
        p = launch('--autostart', RACKHUD_TEST_WIZARD='1', RACKHUD_HEALTH_TIMEOUT='4')
        url((ROOT / 'holding.html').as_uri())
        assert p.wait(8) == 0 and marker.exists(), 'offline wizard fallback failed'
        marker.unlink()
        api.up = True
        p = launch('--autostart', RACKHUD_TEST_WIZARD='1', RACKHUD_CHROMIUM=str(bad_browser))
        assert p.wait(8) == 0 and marker.exists(), 'browser-failure wizard fallback failed'
        assert (work / 'launches').read_text() == '...'
        print('PASS: holding, late API, setup, full screen, blanking, singleton, loopback, menu/home/reload, crash/cookies, zoom/pins, idle/hotplug/login, exit, desktop mode, icon, Alt+F4, both wizard fallbacks')
    finally:
        for proc in children:
            if proc.poll() is None:
                proc.terminate()
        for proc in children:
            proc.wait(timeout=10)
        api.shutdown()
        api.server_close()


if __name__ == '__main__':
    main()
