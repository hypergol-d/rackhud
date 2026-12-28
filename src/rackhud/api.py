# Copyright (c) 2026 HyprMini
"""HTTP routing, per-endpoint access rules and setup orchestration."""
import hmac
import re
import time

from . import __version__, certs, system
from .panel import PanelError
from .priv import PrivError, validate_account, validate_system
from .vendor.qrcodegen import QrCode


class APIError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


LAN_GET = {'state', 'countries', 'qr.svg', 'lab', 'lab/join', 'lab/scan', 'panel'}
LAN_POST = {'display', 'display/test', 'lab/join', 'lab/scan', 'lab/remove'}
LOCAL_GET = {'wifi', 'lab/admin', 'kiosk/next', 'update', 'factory'}
LOCAL_POST = {'setup/account', 'setup/finish', 'system', 'wifi', 'display/trust', 'lan',
              'panel/flash', 'panel/side', 'kiosk', 'power', 'update', 'update/check', 'factory'}
OK = {'ok': True}


def qr_svg(text):
    if not text or len(text) > 2048 or len(text.encode()) > 2048:
        raise APIError(400, 'Enter between 1 and 2048 bytes of QR code text.')
    try:
        code = QrCode.encode_text(text, QrCode.Ecc.MEDIUM)
    except ValueError:
        raise APIError(400, 'That text is too long for a QR code.') from None
    size = code.get_size()
    commands = []
    for y in range(size):
        x = 0
        while x < size:
            if not code.get_module(x, y):
                x += 1
                continue
            end = x + 1
            while end < size and code.get_module(end, y):
                end += 1
            commands.append(f'M{x},{y}h{end-x}v1h-{end-x}z')
            x = end
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-4 -4 {size+8} {size+8}" '
            f'shape-rendering="crispEdges"><path fill="#fff" d="M-4,-4h{size+8}v{size+8}h-{size+8}z"/>'
            f'<path fill="#16161a" d="{"".join(commands)}"/></svg>').encode('ascii')


def query_param(query, name, default=None):
    items = query.get(name, [])
    if len(items) > 1:
        raise APIError(400, 'Send only one value for each query parameter.')
    return items[0] if items else default


def fields(body, allowed, required=()):
    if not body.keys() <= set(allowed) or not set(required) <= body.keys():
        raise APIError(400, 'This request has missing or unknown fields.')


def bool_field(body, key):
    if type(body.get(key)) is not bool:
        raise APIError(400, f'Send true or false for {key}.')
    return body[key]


def optional_integer(query, key, default, maximum):
    raw = query_param(query, key)
    if raw is None:
        return default
    if not re.fullmatch(r'[0-9]{1,18}', raw):
        raise APIError(400, 'Send a non-negative whole number.')
    return min(maximum, int(raw))


def route(handler, method, path, query):
    app = handler.app
    try:
        if path.startswith('/add/'):
            return join_route(handler, method, path)
        endpoint = path.removeprefix('/api/')
        lan = LAN_GET if method == 'GET' else LAN_POST
        local = LOCAL_GET if method == 'GET' else LOCAL_POST
        if endpoint not in lan and endpoint not in local:
            raise APIError(404, 'This API endpoint was not found.')
        if not handler.local:
            if endpoint not in lan:
                raise APIError(403, 'Use the RackHUD screen for this action.')
            handler.authorize()
        if method == 'GET':
            if endpoint == 'qr.svg':
                return 200, qr_svg(query_param(query, 'text', '')), 'image/svg+xml', None
            return 200, get(handler, endpoint, query), None, None
        return 200, post(handler, endpoint, handler.read_body()), None, None
    except (PrivError, PanelError, certs.DisplayError) as exc:
        raise APIError(400, str(exc)) from None
    except app.lab_errors as exc:
        raise APIError(400, str(exc)) from None


def join_route(handler, method, path):
    match = re.fullmatch(r'/add/([^/]{1,64})(/report)?', path)
    if not match or (method == 'GET' and match[2]) or (method == 'POST' and not match[2]):
        raise APIError(404, 'This setup link was not found.')
    app = handler.app
    ip = handler.client_address[0]
    base = app.lan_url()
    if base is None or not app.gate.active():
        raise APIError(403, 'Open Add a system on the RackHUD screen first.')
    app.gate.test_attempt(ip, 'join')
    if method == 'GET':
        # A HEAD request must not mint enrollment credentials in Lab.
        if handler.command == 'HEAD':
            raise APIError(405, 'Use GET to download the setup script.')
        script = app.lab.join_script(match[1], base, ip)
        if script is None:
            app.gate.reject(ip, 'join')
        app.gate.touch()
        return 200, script.encode('utf-8'), 'text/plain; charset=utf-8', None
    body = handler.read_body()
    fields(body, ('id', 'name', 'kind', 'state', 'detail'), ('id', 'kind', 'state'))
    if not all(isinstance(value, str) and len(value) <= 240 for value in body.values()):
        raise APIError(400, 'Send a valid setup report.')
    if not app.lab.join_report(match[1], body, ip):
        app.gate.reject(ip, 'join')
    app.gate.touch()
    return 200, OK, None, None


def get(handler, endpoint, query):
    app = handler.app
    if endpoint == 'state':
        return app.state(handler.local)
    if endpoint == 'countries':
        return system.countries()
    if endpoint == 'wifi':
        return {key: value for key, value in app.priv.call('wifi_scan').items() if key != 'ok'}
    if endpoint == 'lab':
        return app.lab.snapshot()
    if endpoint == 'lab/join':
        data = app.lab.join_status()
        if app.gate.active() and data.get('code'):
            app.gate.touch()
            if query_param(query, 'refresh') == '1' and app.lan_url():
                # Optional explicit polling hint; normal status reads do not reset Lab attempts.
                data = {**data, **app.lab.join(app.lan_url())}
        return data if app.gate.active() else dict(code=None, command=None, expires=None, attempts=[])
    if endpoint == 'lab/scan':
        return app.lab.scan_status()
    if endpoint == 'lab/admin':
        result = app.lab.admin()
        port = result.get('url_path_port')
        if type(port) is not int or not 1 <= port <= 65535:
            raise APIError(503, 'The monitoring administration page is not available.')
        return dict(url=f'http://127.0.0.1:{port}/', user=result['user'], password=result['password'])
    if endpoint == 'panel':
        return dict(panel=app.panel.status(), firmwares=app.panel.firmwares())
    if endpoint == 'kiosk/next':
        after = optional_integer(query, 'after', 0, 10**18)
        timeout = optional_integer(query, 'timeout', 25, 25)
        if not handler.server.kiosk_slots.acquire(blocking=False):
            raise APIError(429, 'Too many kiosk requests are waiting.')
        try:
            return app.kiosk.next(after, timeout)
        finally:
            handler.server.kiosk_slots.release()
    if endpoint == 'update':
        update = system.update_status(__version__, app.dev)
        if app.dev and app.dev_update_started is not None:
            update.update(busy=time.monotonic() - app.dev_update_started < 2)
        return update
    if endpoint == 'factory':
        if not app.factory:
            raise APIError(404, 'Factory mode is not enabled.')
        return app.factory_api().status()
    raise APIError(404, 'This API endpoint was not found.')


def post(handler, endpoint, body):
    app = handler.app
    if endpoint == 'setup/account':
        fields(body, ('name', 'password'), ('name', 'password'))
        with app.changes:
            if app.store.config['phase'] != 'setup' or not app.account()['needed']:
                raise APIError(409, 'A login already exists.')
            validate_account(body['name'], body['password'])
            app.account_pending = (body['name'], body['password'])
    elif endpoint == 'setup/finish':
        fields(body, ())
        with app.changes:
            if app.store.config['phase'] == 'ready':
                return dict(ok=True, reboot=False)
            if app.account()['needed']:
                if app.account_pending is None:
                    raise APIError(400, 'Create a login before finishing setup.')
                name, password = app.account_pending
                app.priv.call('create_account', name=name, password=password)
                app.account_pending = None
                app.account_cached = None
                app.account_retry = 0
                app.account_created = True
            app.priv.call('finish')
            changes = {'phase': 'ready'}
            if app.dev:
                changes['dev_account'] = app.account()['name']
            app.store.save(**changes)
            app.kiosk.notify()
            reboot = app.account_created
            if reboot:
                app.account_created = False
                try:
                    app.priv.call('reboot')
                except PrivError:
                    raise APIError(503, 'Setup is saved, but RackHUD could not restart. Restart it from the power menu.') from None
            return dict(ok=True, reboot=reboot)
    elif endpoint == 'system':
        mapping = {'country': ('set_country', 'country', 'country'), 'timezone': ('set_timezone', 'tz', 'tz'),
                   'ssh': ('set_ssh', 'enabled', 'ssh'), 'hostname': ('set_hostname', 'hostname', 'hostname')}
        fields(body, mapping)
        for key, value in body.items():
            validate_system(mapping[key][0], value)
        with app.changes:
            for key, value in body.items():
                op, arg, setting = mapping[key]
                app.priv.call(op, **{arg: value})
                app.store.save(**{setting: value})
            app.facts_refresh.set()
    elif endpoint == 'wifi':
        fields(body, ('ssid', 'password'), ('ssid', 'password'))
        app.priv.call('wifi_connect', **body)
        app.facts_refresh.set()
    elif endpoint == 'display':
        fields(body, ('mode', 'url', 'idle_return', 'zoom'), ('mode',))
        with app.changes:
            display = {**app.store.config['display'], **body}
            if display['mode'] not in ('monitor', 'url', 'desktop'):
                raise APIError(400, 'Choose what the screen should show.')
            if display['mode'] == 'url' or display['url'] is not None:
                certs.url_parts(display['url'])
            if type(display['idle_return']) is not int or not 0 <= display['idle_return'] <= 86400:
                raise APIError(400, 'Enter an idle delay from 0 to 86400 seconds.')
            if type(display['zoom']) not in (int, float) or not 0.25 <= display['zoom'] <= 5:
                raise APIError(400, 'Choose a zoom from 25% to 500%.')
            app.store.save(display=display)
            app.kiosk.notify()
    elif endpoint == 'display/test':
        fields(body, ('url',), ('url',))
        answer, pin = certs.inspect(body['url'], local=handler.local, owned=app.hosts(False))
        if pin is not None and answer['cert'] and not answer['cert']['trusted'] and handler.local:
            record = app.store.secrets['pins'].get(certs.origin(body['url']))
            if isinstance(record, dict) and record.get('sha256') == answer['cert']['sha256'] and record.get('pin') == pin:
                # Keep reporting actual system trust, but acknowledge an explicit kiosk pin.
                if answer['status'] and 200 <= answer['status'] < 400:
                    answer.update(ok=True, error=None)
        return answer
    elif endpoint == 'display/trust':
        fields(body, ('url', 'sha256'), ('url', 'sha256'))
        fingerprint = certs.fingerprint(body['sha256'])
        answer, pin = certs.inspect(body['url'], local=True, owned=app.hosts(False))
        if not pin or not answer['cert'] or not hmac.compare_digest(fingerprint, answer['cert']['sha256']):
            raise APIError(400, 'The site did not present that certificate. Test the address again.')
        with app.changes:
            pins = app.store.secrets['pins']
            app.store.save_secrets(pins={**pins, certs.origin(body['url']): {'sha256': fingerprint, 'pin': pin}})
            app.kiosk.notify()
    elif endpoint == 'lan':
        fields(body, ('open',), ('open',))
        return app.set_lan(bool_field(body, 'open'))
    elif endpoint == 'lab/join':
        fields(body, ())
        app.set_lan(True)
        base = app.lan_url()
        if not base:
            raise APIError(503, 'Connect RackHUD to the network before adding a system.')
        return app.lab.join(base)
    elif endpoint == 'lab/scan':
        fields(body, ())
        app.lab.scan_start()
    elif endpoint == 'lab/remove':
        fields(body, ('id',), ('id',))
        if not isinstance(body['id'], str) or not body['id'] or len(body['id']) > 256:
            raise APIError(400, 'Choose a system to remove.')
        app.lab.remove(body['id'])
    elif endpoint == 'panel/flash':
        fields(body, ('firmware',), ('firmware',))
        if not isinstance(body['firmware'], str):
            raise APIError(400, 'Choose a bundled panel firmware.')
        app.panel.flash(body['firmware'])
    elif endpoint == 'panel/side':
        fields(body, ('side',), ('side',))
        if body['side'] not in ('left', 'right'):
            raise APIError(400, 'Choose left or right.')
        app.store.save(panel_side=body['side'])
    elif endpoint == 'kiosk':
        fields(body, ('action',), ('action',))
        if body['action'] not in ('exit', 'menu', 'reload', 'home'):
            raise APIError(400, 'Choose a valid display action.')
        app.kiosk.notify(body['action'])
    elif endpoint == 'power':
        fields(body, ('action',), ('action',))
        if body['action'] not in ('reboot', 'poweroff'):
            raise APIError(400, 'Choose restart or shut down.')
        app.priv.call(body['action'])
    elif endpoint == 'update/check':
        fields(body, ())
        app.priv.call('update_check')
    elif endpoint == 'update':
        fields(body, ())
        with app.changes:
            if app.dev and app.dev_update_started is not None and time.monotonic() - app.dev_update_started < 2:
                raise APIError(409, 'An update is already running.')
            app.priv.call('update')
            if app.dev:
                app.dev_update_started = time.monotonic()
    elif endpoint == 'factory':
        if not app.factory:
            raise APIError(404, 'Factory mode is not enabled.')
        try:
            return app.factory_api().action(body)
        except ValueError as exc:
            raise APIError(400, str(exc)) from None
    else:
        raise APIError(404, 'This API endpoint was not found.')
    return OK
