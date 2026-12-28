# Copyright (c) 2026 HyprMini
"""Compose RackHUD components and expose two separately trusted listeners."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import CookieError, SimpleCookie
import json
import logging
import os
from pathlib import Path
import pwd
import re
import socket
import threading
import time
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__, system
from .api import APIError, route
from .kiosk import Kiosk
from .lan import COOKIE, Gate, LANError
from .panel import PanelBridge
from .priv import FACTORY_FLAG, SOCKET, PrivClient, PrivError
from .store import DISPLAY, Store

LOG = logging.getLogger(__name__)
MAX_BODY = 8192
CONTENT_TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
                 '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
                 '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon',
                 '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp',
                 '.woff': 'font/woff', '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.webmanifest': 'application/manifest+json'}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
       "frame-ancestors 'none'; form-action 'self'")


class NoLab:
    def __init__(self, app):
        self.app = app

    def start(self):
        pass

    def stop(self):
        pass

    def status(self):
        return {'ready': False, 'detail': 'Monitoring is unavailable on this installation.'}

    def snapshot(self):
        device = self.app.facts['device']
        raw_uptime = system.read('/proc/uptime')
        try:
            uptime = int(float(raw_uptime.split()[0]))
        except (ValueError, AttributeError, IndexError):
            uptime = None
        return dict(v=1, at=system.now(), ok=False, error=self.status()['detail'],
                    hosts=[dict(id='self', name=device['hostname'], kind='rackhud', self=True, status='up',
                                cpu=None, mem=dict(used=None, total=device['ram']), uptime=uptime, temp=None,
                                guests=None, note=None, cpu_hist=[])], guests=[], storage=[], alerts=[])

    def join_status(self):
        return dict(code=None, command=None, expires=None, attempts=[])

    def join_script(self, code, base_url, client_ip):
        return None

    def join_report(self, code, body, client_ip):
        return False

    def scan_status(self):
        return dict(running=False, found=[])

    def _unavailable(self, *args):
        raise APIError(503, self.status()['detail'])

    join = scan_start = remove = admin = _unavailable


class App:
    """Application passed to Factory.

    store: Store (directory, config, secrets, save(**changes), save_secrets(**changes)).
    panel: PanelBridge (status(), firmwares(), flash(firmware_id)).
    priv: PrivClient (call(op, **arguments), raises PrivError on failed operations).
    lab: Lab, or a fallback implementing the same section 6 interface.
    dev and factory are booleans; facts and device/account methods never require Pulse.
    """

    def __init__(self, *, dev=False, state_dir=None, web_dir=None, firmware_dir=None, local_port=None,
                 lan_port=None, lan_bind=None, lab=None, gate=None):
        self.dev = dev or os.environ.get('RACKHUD_DEV') == '1'
        here = Path(__file__).resolve().parents[2]
        dev_state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'rackhud-dev'
        self.store = Store(state_dir or os.environ.get('RACKHUD_STATE_DIR') or (dev_state if self.dev else '/var/lib/rackhud'))
        self.web_dir = Path(web_dir or os.environ.get('RACKHUD_WEB_DIR') or (here / 'src/web' if self.dev else '/usr/share/rackhud/web')).resolve()
        self.firmware_dir = Path(firmware_dir or os.environ.get('RACKHUD_FIRMWARE_DIR') or (here / 'firmware/dist' if self.dev else '/usr/share/rackhud/firmware'))
        self.local_port = local_port if local_port is not None else int(os.environ.get('RACKHUD_LOCAL_PORT', '7800'))
        self.lan_requested_port = lan_port if lan_port is not None else int(os.environ.get('RACKHUD_LAN_PORT', '8080' if self.dev else '80'))
        self.lan_bind = lan_bind or ('127.0.0.1' if self.dev else '0.0.0.0')
        self.lan_port = None
        self.factory = os.environ.get('RACKHUD_FACTORY') == '1' if self.dev else FACTORY_FLAG.is_file()
        self.factory_instance = None
        self.priv = PrivClient(os.environ.get('RACKHUD_PRIV_SOCKET', SOCKET), dev=self.dev, factory=self.factory)
        self.gate = gate or Gate()
        self.listeners = threading.RLock()
        self.changes = threading.RLock()
        self.account_lock = threading.RLock()
        self.lab_errors = ()
        self.account_pending = None
        self.account_created = False
        self.account_cached = None
        self.account_retry = 0
        # A dev restart should behave like the Pi after a successful first boot.
        if self.dev and self.store.config['phase'] == 'ready':
            self.priv.fake.fake_account = {'needed': False, 'name': self.store.config.get('dev_account')}
        self.stop_event = threading.Event()
        self.facts_refresh = threading.Event()
        self.local_server = self.lan_server = None
        self.addresses = {}
        self.facts = dict(device=dict(hostname=socket.gethostname(), model=None, ram=None, os=None),
                          net=dict(online=None, internet=None, ip=None, iface=None, kind='none', speed=None,
                                   ssid=None, mdns=f'{socket.gethostname()}.local'),
                          time=dict(tz=None, country=None, synced=None), ssh={'enabled': None},
                          power=dict(low_now=None, low_seen=None, throttled=None),
                          storage=dict(root=dict(used=None, total=None), nvme=None))
        if self.dev:
            self.refresh_facts()
        self.kiosk = Kiosk(self.kiosk_target)
        self.lab = lab if lab is not None else NoLab(self)
        self.lab_override = lab
        self.lab_started = threading.Event()
        self.panel = PanelBridge(self.firmware_dir, os.environ.get('RACKHUD_PANEL_PORT'),
                                 lambda: self.store.config['phase'], lambda: self.lab.snapshot(), self.kiosk.notify,
                                 dev=self.dev, side=lambda: self.store.config['panel_side'] or 'left',
                                 set_side=lambda side: self.store.save(panel_side=side))
        self.dev_update_started = None
        self.workers = []

    def start(self):
        self.local_server = HTTPServer(('127.0.0.1', self.local_port), self, True)
        self.local_port = self.local_server.server_port
        self.launch(self.local_server.serve_forever, 'rackhud-local')
        self.launch(self.start_lab, 'rackhud-lab-init')
        # Lab.start is required to return at once. Keep it out of the listener startup path anyway.
        if self.lab_override is not None:
            self.lab_started.wait(1)
        self.launch(self.maintain_lan, 'rackhud-lan-expiry')
        self.launch(self.collect_facts, 'rackhud-facts')
        self.panel.start()
        LOG.info('Local UI listening at %s', self.local_url)

    def launch(self, fn, name):
        thread = threading.Thread(target=fn, daemon=True, name=name)
        self.workers.append(thread)
        thread.start()
        return thread

    def start_lab(self):
        try:
            if self.lab_override is not None:
                lab = self.lab_override
            else:
                from .lab import Lab, LabError
                self.lab_errors = (LabError,)
                lab = Lab(str(self.store.directory), os.environ.get('RACKHUD_PULSE_URL', 'http://127.0.0.1:7655'), self.dev, LOG)
            lab.start()
            self.lab = lab
            if self.stop_event.is_set():
                lab.stop()
        except Exception as exc:
            self.lab = NoLab(self)
            LOG.warning('Monitoring unavailable: %s', type(exc).__name__)
        finally:
            self.lab_started.set()

    def stop(self):
        self.stop_event.set()
        self.facts_refresh.set()
        self.kiosk.stop()
        self.set_lan(False)
        if self.local_server:
            self.local_server.shutdown()
            self.local_server.server_close()
        self.panel.stop()
        if self.lab_started.is_set():
            self.lab.stop()
        for thread in list(self.workers):
            thread.join(.35)

    @property
    def local_url(self):
        return f'http://127.0.0.1:{self.local_port}/'

    def refresh_facts(self):
        self.addresses, self.facts = system.facts(self.store.config, self.dev)
        if self.dev:
            if self.lan_bind == '127.0.0.1':
                self.facts['net']['ip'] = '127.0.0.1'
            ssid = self.priv.fake.fake_wifi
            if ssid:
                self.facts['net'].update(ssid=ssid, iface='wlan0', speed=433, kind='wifi')

    def collect_facts(self):
        while not self.stop_event.is_set():
            try:
                self.refresh_facts()
            except Exception as exc:
                LOG.warning('Device facts unavailable: %s', type(exc).__name__)
            self.facts_refresh.wait(5)
            self.facts_refresh.clear()

    def account(self):
        with self.account_lock:
            if self.account_cached is not None:
                return self.account_cached.copy()
            try:
                if time.monotonic() < self.account_retry:
                    raise PrivError('The helper was slow a moment ago.')
                data = self.priv.call('account_status')
                self.account_cached = {'needed': data['needed'], 'name': data['name']}
                return self.account_cached.copy()
            except (PrivError, KeyError):
                if time.monotonic() >= self.account_retry:
                    self.account_retry = time.monotonic() + 15  # every state request asks: do not pile up helpers
                # Do not fail open on a factory card if the helper socket is not ready yet.
                try:
                    pwd.getpwnam('rpi-first-boot-wizard')
                    return {'needed': True, 'name': None}
                except KeyError:
                    try:
                        return {'needed': False, 'name': pwd.getpwuid(1000).pw_name}
                    except KeyError:
                        return {'needed': False, 'name': None}

    def lan_url(self):
        if self.lan_port is None:
            return None
        ip = self.facts['net']['ip'] or ('127.0.0.1' if self.lan_bind == '127.0.0.1' else None)
        if not ip:
            return None
        return 'http://' + ip + ('' if self.lan_port == 80 else f':{self.lan_port}')

    def set_lan(self, state):
        with self.listeners:
            if state:
                if self.stop_event.is_set():
                    raise APIError(503, 'RackHUD is shutting down.')
                if self.lan_server is None:
                    ports = (80, 8080) if self.lan_requested_port == 80 else (self.lan_requested_port,)
                    for port in ports:
                        try:
                            listener = HTTPServer((self.lan_bind, port), self, False)
                        except OSError:
                            continue
                        self.lan_server = listener
                        self.lan_port = listener.server_port
                        self.gate.open()
                        # LAN threads are managed by the listener; do not retain one per open/close cycle.
                        threading.Thread(target=listener.serve_forever, daemon=True, name='rackhud-lan').start()
                        break
                    else:
                        raise APIError(503, 'Could not open the LAN listener. Check if another service is using its port.')
                else:
                    self.gate.open()
            else:
                self.gate.close()
                listener = self.lan_server
                self.lan_server, self.lan_port = None, None
                if listener:
                    listener.shutdown()
                    listener.server_close()
            return self.gate.status(self.lan_url(), True)

    def maintain_lan(self):
        while not self.stop_event.wait(.5):
            with self.listeners:
                if self.lan_server is not None and not self.gate.active():
                    self.set_lan(False)

    def hosts(self, local):
        if local:
            return {'localhost', '127.0.0.1'}
        name = self.facts['device']['hostname'].lower().rstrip('.')
        actual = socket.gethostname().lower().rstrip('.')
        names = {name, f'{name}.local', actual, f'{actual}.local'}
        ip = self.facts['net']['ip']
        if ip:
            names.add(ip)
        names.update(ip for group in self.addresses.values() for ip in group)
        if self.dev and self.lan_bind == '127.0.0.1':
            names.add('127.0.0.1')
        return names

    def state(self, local):
        config = self.store.config
        facts = self.facts
        now = system.now()
        return dict(version=__version__, phase=config['phase'], local=local, account=self.account(),
                    device={**facts['device'], 'hostname': config.get('hostname') or facts['device']['hostname']},
                    net=facts['net'], time={**facts['time'], 'tz': config.get('tz') or facts['time']['tz'],
                                           'country': config.get('country') or facts['time']['country'], 'now': now},
                    ssh={'enabled': facts['ssh']['enabled'] if config.get('ssh') is None else config['ssh']},
                    display=config['display'], panel=self.panel.status(), lan=self.gate.status(self.lan_url(), local),
                    lab=self.lab.status(), power=facts['power'], storage=facts['storage'], factory=self.factory)

    def kiosk_target(self):
        from .certs import DisplayError, origin
        config = self.store.config
        display = config.get('display', DISPLAY)
        mode = 'setup' if config['phase'] == 'setup' else display['mode'] or 'desktop'
        url = self.local_url if mode in ('setup', 'monitor') else display['url'] if mode == 'url' else None
        if self.factory and mode == 'setup':
            url += 'factory.html'  # bench card: check the unit first, then go on to the customer setup
        pins = []
        if mode == 'url' and url:
            try:
                record = self.store.secrets['pins'].get(origin(url))
                if isinstance(record, dict) and isinstance(record.get('pin'), str):
                    pins = [record['pin']]
            except DisplayError:
                pass
        return dict(mode=mode, url=url, idle_return=display['idle_return'], zoom=display['zoom'], pins=pins)

    def factory_api(self):
        with self.changes:
            if self.factory_instance is None:
                try:
                    from .factory import Factory
                    self.factory_instance = Factory(self)
                except Exception as exc:
                    LOG.warning('Factory interface unavailable: %s', type(exc).__name__)
                    raise APIError(503, 'The factory interface is not available.') from None
            return self.factory_instance


class HTTPServer(ThreadingHTTPServer):
    request_queue_size = 32

    def __init__(self, address, app, local):
        self.app, self.local = app, local
        self.pool = threading.BoundedSemaphore(32 if local else 16)
        self.kiosk_slots = threading.BoundedSemaphore(4)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.pool.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.pool.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.pool.release()


class Handler(BaseHTTPRequestHandler):
    server_version = 'RackHUD'
    sys_version = ''

    @property
    def app(self):
        return self.server.app

    @property
    def local(self):
        return self.server.local

    def setup(self):
        self.request.settimeout(4)
        super().setup()

    def hard_deadline(self):
        def abort():
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        timer = threading.Timer(5, abort)
        timer.daemon = True
        timer.start()
        return timer

    def handle_one_request(self):
        self.header_timer = self.hard_deadline()
        try:
            super().handle_one_request()
        finally:
            self.header_timer.cancel()
            self.close_connection = True

    def log_message(self, fmt, *args):
        # Request paths can carry codes and passwords typed into another site's URL.
        return

    def send_error(self, code, message=None, explain=None):
        self.reply(code, {'error': 'The HTTP request is not supported.'})

    def reply(self, status, data=None, content_type=None, headers=None):
        raw = (data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=True, allow_nan=False).encode())
        self.send_response(status)
        self.send_header('Content-Type', content_type or 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', CSP)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Connection', 'close')
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(raw)

    def check_host(self):
        hosts = self.headers.get_all('Host', [])
        match = re.fullmatch(r'([A-Za-z0-9.-]+)(?::([0-9]{1,5}))?', hosts[0]) if len(hosts) == 1 else None
        if (not match or (match[2] is not None and int(match[2]) != self.server.server_port)
                or match[1].lower().rstrip('.') not in self.app.hosts(self.local)):
            raise APIError(403, 'This address is not a known RackHUD host.')

    def read_body(self):
        if self.headers.get_all('Transfer-Encoding'):
            raise APIError(400, 'Send a JSON body with a content length.')
        lengths = self.headers.get_all('Content-Length', [])
        if not lengths:
            return {}
        if len(lengths) != 1 or not re.fullmatch(r'[0-9]{1,10}', lengths[0]):
            raise APIError(400, 'The content length is not valid.')
        size = int(lengths[0])
        if size > MAX_BODY:
            raise APIError(413, 'This request is too large.')
        if not size:
            return {}
        timer = self.hard_deadline()
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise APIError(400, 'The request body was incomplete.')
        finally:
            timer.cancel()
        try:
            body = json.loads(raw.decode('utf-8'), parse_constant=lambda _: None)
        except (ValueError, RecursionError):
            raise APIError(400, 'Send a valid JSON object.') from None
        if not isinstance(body, dict):
            raise APIError(400, 'Send a valid JSON object.')
        return body

    def require_header(self):
        if self.headers.get_all('X-RackHUD', []) != ['1']:
            raise APIError(403, 'This request needs the RackHUD header.')

    def authorize(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get('Cookie', ''))
        except CookieError:
            raise APIError(403, 'Enter the code shown on the RackHUD screen.') from None
        item = cookie.get(COOKIE)
        if item is None or not self.app.gate.authorize(item.value, extend=True):
            raise APIError(403, 'Enter the code shown on the RackHUD screen.')

    def static(self, path):
        relative = 'index.html' if path == '/' else path[1:]
        parts = relative.split('/')
        if any(not part or part.startswith('.') for part in parts):
            raise APIError(404, 'This page was not found.')
        target = self.app.web_dir / relative
        try:
            real = target.resolve(strict=True)
            kind = CONTENT_TYPES.get(target.suffix.lower())
            if not kind or not real.is_relative_to(self.app.web_dir) or not real.is_file():
                raise FileNotFoundError
            with real.open('rb') as file:
                content = file.read(16 * 1024 * 1024 + 1)
                if len(content) > 16 * 1024 * 1024:
                    raise FileNotFoundError
        except (OSError, RuntimeError, ValueError):
            raise APIError(404, 'This page was not found.') from None
        return 200, content, kind, None

    def dispatch(self):
        self.header_timer.cancel()
        try:
            self.check_host()
            parsed = urlsplit(self.path)
            path = unquote(parsed.path, errors='strict')
            if parsed.scheme or parsed.netloc or not path.startswith('/') or '\\' in path or any(ord(c) < 32 for c in path):
                raise APIError(404, 'This page was not found.')
            query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=16)
            method = 'GET' if self.command == 'HEAD' else self.command
            if method == 'POST':
                self.require_header()
            if not self.local and not self.app.gate.active():
                raise APIError(403, 'LAN access is closed.')
            if path == '/healthz' and method == 'GET':
                result = (200, {'ok': True}, None, None)
            elif not self.local and method == 'GET' and path == '/' and 'c' in query:
                token = self.app.gate.exchange(query['c'][0] if len(query['c']) == 1 else '', self.client_address[0])
                result = (303, b'', 'text/plain', {'Location': '/', 'Set-Cookie': f'{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict'})
            elif path.startswith(('/api/', '/add/')):
                result = route(self, method, path, query)
            elif method == 'GET':
                result = self.static(path)
            else:
                raise APIError(404, 'This page was not found.')
            self.reply(*result)
        except (APIError, LANError) as exc:
            self.reply(exc.status, {'error': str(exc)}, headers={'Retry-After': '60'} if exc.status == 429 else None)
        except (UnicodeError, ValueError):
            self.reply(400, {'error': 'The request is not valid.'})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception as exc:
            LOG.error('HTTP operation failed: %s', type(exc).__name__)
            self.reply(500, {'error': 'RackHUD could not complete that request.'})

    do_GET = do_POST = do_HEAD = dispatch
