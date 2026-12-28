# Copyright (c) 2026 HyprMini
"""Strict root RPC. No client input is interpreted as a command or path."""
import fcntl
import json
import logging
import os
from pathlib import Path
import pwd
import re
import socket
import subprocess
import sys
import tempfile
import time

from .store import atomic_json

MAX_LINE = 16384
SOCKET = '/run/rackhud/priv.sock'
FACTORY_FLAG = Path('/boot/firmware/rackhud-factory.txt')
UPDATE_FILE = Path('/run/rackhud/update.json')
SOURCES = (Path('/etc/apt/sources.list.d/rackhud.sources'), Path('/etc/apt/sources.list.d/rackhud.list'))
ZONE = Path('/usr/share/zoneinfo')
LOG = logging.getLogger(__name__)


class PrivError(Exception):
    pass


def check(test, error):
    if not test:
        raise PrivError(error)


def account_status():
    try:
        user = pwd.getpwuid(1000).pw_name
    except KeyError:
        return {'needed': False, 'name': None}
    try:
        pwd.getpwnam('rpi-first-boot-wizard')
    except KeyError:
        return {'needed': False, 'name': user}
    # Read shadow only in the root helper. Python 3.13 removed spwd.
    with open('/etc/shadow', encoding='utf-8') as shadow:
        locked = any((parts := row.split(':', 2))[0] == user and parts[1].startswith(('!', '*'))
                     for row in shadow)
    return {'needed': locked, 'name': None if locked else user}


def text(value, lo, hi):
    return (isinstance(value, str) and lo <= len(value) <= hi and
            not any(ord(c) < 32 or 127 <= ord(c) <= 159 or 0xD800 <= ord(c) <= 0xDFFF for c in value))


def validate_account(name, password):
    check(isinstance(name, str) and re.fullmatch(r'[a-z][a-z0-9-]{0,31}', name), 'Enter a valid login name.')
    try:
        existing = pwd.getpwnam(name).pw_uid
    except KeyError:
        pass
    else:
        # UID 1000 under this name is our own rename, cut short (power loss): let the owner finish it.
        # Both callers have already made sure that no usable login exists.
        check(existing == 1000 and name != 'pi', 'That login name already exists.')
    check(text(password, 8, 256), 'Use a password of at least 8 characters without control characters.')


def country_codes():
    try:
        return {line.split('\t', 1)[0] for line in (ZONE / 'iso3166.tab').read_text().splitlines()
                if line and not line.startswith('#')}
    except OSError:
        return set()


def validate_system(op, value):
    if op == 'set_timezone':
        check(isinstance(value, str) and len(value) <= 128 and
              re.fullmatch(r'[A-Za-z0-9_+.-]+(?:/[A-Za-z0-9_+.-]+)*', value) and
              not {'..', '.'}.intersection(value.split('/')), 'Choose a valid time zone.')
        try:
            resolved = (ZONE / value).resolve()
            check(resolved.is_relative_to(ZONE), 'Choose a valid time zone.')
            with resolved.open('rb') as zone:
                check(zone.read(4) == b'TZif', 'Choose a valid time zone.')
        except (OSError, RuntimeError, ValueError):
            raise PrivError('Choose a valid time zone.') from None
    elif op == 'set_country':
        check(isinstance(value, str) and value in country_codes(), 'Choose a valid country.')
    elif op == 'set_hostname':
        check(isinstance(value, str) and re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?', value),
              'Enter a valid host name.')
    elif op == 'set_ssh':
        check(type(value) is bool, 'Choose whether to enable SSH.')


def run(args, *, stdin=None, timeout=40, error='The system command failed.', **kwargs):
    try:
        return subprocess.run(args, input=stdin, capture_output=True, text=True, check=True,
                              timeout=timeout, **kwargs).stdout
    except (OSError, subprocess.SubprocessError):
        raise PrivError(error) from None


def nm_fields(line):
    fields, field, escaped = [], [], False
    for c in line:
        if escaped:
            field.append(c)
            escaped = False
        elif c == '\\':
            escaped = True
        elif c == ':':
            fields.append(''.join(field))
            field = []
        else:
            field.append(c)
    return [*fields, ''.join(field)]


def wifi_scan():
    try:
        output = run(['nmcli', '-w', '12', '-t', '-f', 'SSID,SIGNAL,SECURITY,ACTIVE', 'dev', 'wifi', 'list'])
        status = run(['nmcli', '-t', '-f', 'TYPE', 'dev', 'status'])
    except PrivError:
        return {'available': False, 'networks': []}
    networks = {}
    for line in output.splitlines():
        fields = nm_fields(line)
        if len(fields) != 4:
            continue
        ssid, signal, security, active = fields
        if not ssid or not signal.isdecimal():
            continue
        row = dict(ssid=ssid, signal=min(100, int(signal)), secure=security not in ('', '--'), active=active == 'yes')
        old = networks.get(ssid)
        if old is None or (row['active'], row['signal']) > (old['active'], old['signal']):
            networks[ssid] = row
    return {'available': 'wifi' in status.splitlines(),
            'networks': sorted(networks.values(), key=lambda row: -row['signal'])[:60]}


def wifi_connect(ssid, password):
    try:
        proc = subprocess.run(['nmcli', '--ask', '-w', '30', 'dev', 'wifi', 'connect', ssid],
                              input=password + '\n', text=True, capture_output=True, timeout=35)
    except (OSError, subprocess.SubprocessError):
        raise PrivError('Could not connect to Wi-Fi.') from None
    if proc.returncode:
        msg = (proc.stdout + proc.stderr).lower()
        if any(word in msg for word in ('secret', 'password', 'authentication')):
            raise PrivError('Wi-Fi rejected the password. Check it and try again.')
        raise PrivError('Could not connect to Wi-Fi. Check that the network is in range.')


def install_shortcut():
    source = '/usr/lib/rackhud/session/rackhud-desktop-link.desktop'
    if not Path(source).is_file():
        return
    try:
        user = pwd.getpwuid(1000)
    except KeyError:
        raise PrivError('Could not find the desktop user.') from None
    # Change uid before resolving any user-owned directory or symlink.
    destination = Path(user.pw_dir) / 'Desktop'
    identity = dict(user=user.pw_uid, group=user.pw_gid, extra_groups=[])
    run(['/usr/bin/install', '-d', '--', str(destination)], **identity, error='Could not create the Desktop folder.')
    run(['/usr/bin/install', '-m', '0644', '--', source, str(destination / 'rackhud.desktop')],
        **identity, error='Could not copy the RackHUD desktop shortcut.')


def check_updates():
    """Refresh the package list for our source alone. Nothing else on the Pi does it."""
    status = dict(busy=False, checking=False, error=None)
    try:
        source = next((p for p in SOURCES if p.is_file()), None)
        check(source, 'The RackHUD update source is not installed.')
        run(['apt-get', '-o', f'Dir::Etc::sourcelist={source}', '-o', 'Dir::Etc::sourceparts=-',
             '-o', 'APT::Get::List-Cleanup=0', '-o', 'APT::Update::Error-Mode=any',
             '-o', 'DPkg::Lock::Timeout=60', 'update'], timeout=120,
            error='Could not check for updates. Check the network and try again.')
        # Slow on a big package list, so the page reads the saved answer instead of asking apt again.
        policy = run(['apt-cache', 'policy', 'rackhud'], timeout=60, env={**os.environ, 'LC_ALL': 'C'},
                     error='Could not check for updates. Try again.')
        found = dict(re.findall(r'^\s*(Installed|Candidate):\s*(\S+)', policy, re.M))
        candidate = found.get('Candidate', '(none)')
        status['available'] = candidate if candidate not in ('(none)', found.get('Installed')) else None
        status['checked'] = int(time.time())
    except PrivError as exc:
        status['error'] = str(exc)
    finally:
        atomic_json(UPDATE_FILE, status, 0o644)


def perform_update():
    # Only invoked by the fixed systemd-run command, never by a request argument.
    status = dict(busy=False, error=None)
    try:
        check(any(p.is_file() for p in SOURCES), 'The RackHUD update source is not installed.')
        env = {**os.environ, 'DEBIAN_FRONTEND': 'noninteractive'}
        # All sources, not only ours: a new version may need a package from Raspberry Pi OS.
        run(['apt-get', '-o', 'APT::Update::Error-Mode=any', 'update'], timeout=300, env=env,
            error='Could not check for updates. Check the network and try again.')
        run(['apt-get', '-y', '-o', 'Dpkg::Options::=--force-confold', '--only-upgrade', 'install',
             'rackhud', 'rackhud-pulse'], timeout=1200, env=env, error='The update could not be installed.')
        status['checked'] = int(time.time())
    except PrivError as exc:
        status['error'] = str(exc)
    finally:
        atomic_json(UPDATE_FILE, status, 0o644)


class Helper:
    fields = {'account_status': (), 'create_account': ('name', 'password'), 'set_timezone': ('tz',),
              'set_country': ('country',), 'set_hostname': ('hostname',), 'set_ssh': ('enabled',),
              'wifi_scan': (), 'wifi_connect': ('ssid', 'password'), 'finish': (), 'reboot': (),
              'poweroff': (), 'update': (), 'update_check': (), 'eeprom_get': (), 'eeprom_apply': ('values',),
              'factory_report': ('text',)}
    eeprom = {'PSU_MAX_CURRENT': r'(?:0|3000|5000)', 'PCIE_PROBE': r'[01]',
              'BOOT_ORDER': r'0[xX][1234567efEF][01234567efEF]{0,7}'}

    def __init__(self, dev=False, factory=False):
        self.dev = dev
        self.factory = factory
        self.fake_account = {'needed': True, 'name': None}
        self.fake_wifi = None

    def dispatch(self, body):
        check(isinstance(body, dict) and isinstance(body.get('op'), str) and body['op'] in self.fields,
              'That operation is not supported.')
        op = body['op']
        fields = self.fields[op]
        check(body.keys() == {'op', *fields}, 'The operation has invalid arguments.')
        values = [body[key] for key in fields]
        if op == 'create_account':
            validate_account(*values)
        if op.startswith('set_'):
            validate_system(op, values[0])
        if op == 'wifi_connect':
            ssid, password = values
            check(text(ssid, 1, 32) and not ssid.startswith('-') and len(ssid.encode()) <= 32,
                  'Enter a valid Wi-Fi network name.')
            check(text(password, 0, 128), 'Enter a valid Wi-Fi password.')
        if op.startswith(('eeprom_', 'factory_')):
            check(self.factory if self.dev else FACTORY_FLAG.is_file(), 'Factory mode is not enabled.')
            if op == 'factory_report':
                check(isinstance(values[0], str) and 0 < len(values[0]) <= 8000 and
                      all(c == '\n' or ' ' <= c <= '~' for c in values[0]), 'The report is not plain text.')
            if op == 'eeprom_apply':
                obj = values[0]
                check(isinstance(obj, dict) and bool(obj) and all(
                    key in self.eeprom and type(value) in (str, int) and re.fullmatch(self.eeprom[key], str(value))
                    for key, value in obj.items()), 'The EEPROM settings are not supported.')
        if self.dev:
            LOG.info('Dev helper: %s', op)
            return self.simulate(op, values)
        if op in ('create_account', 'update', 'update_check', 'eeprom_apply'):
            # Separate systemd instances must not perform these operations concurrently.
            with open(f'/run/rackhud/{op.removesuffix("_check")}.lock', 'a', encoding='utf-8') as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise PrivError('That operation is already running.') from None
                return self.execute(op, values)
        return self.execute(op, values)

    def simulate(self, op, values):
        if op == 'create_account':
            check(self.fake_account['needed'], 'A login already exists.')
            self.fake_account = {'needed': False, 'name': values[0]}
        elif op == 'account_status':
            return {'ok': True, **self.fake_account}
        elif op == 'wifi_scan':
            return {'ok': True, 'available': True, 'networks': [
                dict(ssid='Home', signal=78, secure=True, active=self.fake_wifi == 'Home'),
                dict(ssid='Guest', signal=54, secure=False, active=self.fake_wifi == 'Guest')]}
        elif op == 'wifi_connect':
            check(values[0] != 'Home' or len(values[1]) >= 8, 'Wi-Fi rejected the password. Check it and try again.')
            self.fake_wifi = values[0]
        elif op == 'eeprom_get':
            return {'ok': True, 'values': {'PSU_MAX_CURRENT': '5000', 'PCIE_PROBE': '1', 'BOOT_ORDER': '0xf461'}}
        return {'ok': True}

    def execute(self, op, values):
        if op == 'account_status':
            return {'ok': True, **account_status()}
        if op == 'create_account':
            check(account_status()['needed'], 'A login already exists.')
            name, password = values
            flag = Path('/var/lib/userconf-pi/autologin')
            flag.parent.mkdir(mode=0o755, exist_ok=True)
            flag.touch(mode=0o644, exist_ok=True)
            try:
                # Seconds on a Pi. It must never be cut off halfway, so the limit is only for a real hang.
                run(['/usr/lib/userconf-pi/userconf', name, ''], timeout=360, error='Could not rename the desktop login.')
            finally:
                flag.unlink(missing_ok=True)
            check(pwd.getpwuid(1000).pw_name == name, 'Could not rename the desktop login.')
            run(['chpasswd'], stdin=f'{name}:{password}\n', error='Could not set the login password.')
        elif op == 'set_timezone':
            # Not raspi-config: it deletes /etc/localtime, then spends seconds in dpkg-reconfigure.
            run(['timedatectl', 'set-timezone', values[0]], error='Could not set the time zone.')
            Path('/etc/timezone').write_text(values[0] + '\n')  # some programs still read the old file
        elif op == 'set_country':
            run(['raspi-config', 'nonint', 'do_wifi_country', values[0]])
        elif op == 'set_hostname':
            run(['raspi-config', 'nonint', 'do_hostname', values[0]])
        elif op == 'set_ssh':
            # Usually "leave it off", and it is off already: don't make the owner wait for systemd.
            state = subprocess.run(['systemctl', 'is-enabled', 'ssh.service'], capture_output=True, text=True, timeout=10)
            active = subprocess.run(['systemctl', 'is-active', 'ssh.service'], capture_output=True, text=True, timeout=10)
            if values[0] or state.stdout.strip() != 'disabled' or active.stdout.strip() != 'inactive':
                run(['raspi-config', 'nonint', 'do_ssh', '0' if values[0] else '1'])
        elif op == 'wifi_scan':
            return {'ok': True, **wifi_scan()}
        elif op == 'wifi_connect':
            wifi_connect(*values)
        elif op == 'finish':
            check(not account_status()['needed'], 'Create a login before finishing setup.')
            install_shortcut()
        elif op in ('reboot', 'poweroff'):
            run(['systemd-run', '--quiet', '--collect', '--on-active=2s', '/usr/bin/systemctl', op])
        elif op in ('update', 'update_check'):
            active = subprocess.run(['systemctl', 'is-active', '--quiet', 'rackhud-update.service'], timeout=5)
            check(active.returncode != 0, 'An update or a check is already running.')
            install = op == 'update'
            atomic_json(UPDATE_FILE, {'busy': install, 'checking': not install, 'error': None}, 0o644)
            try:
                run(['systemd-run', '--quiet', '--collect', '--unit=rackhud-update',
                     '--setenv=PYTHONPATH=/usr/lib/rackhud', '--setenv=PYTHONDONTWRITEBYTECODE=1',
                     '/usr/bin/python3', '-m', 'rackhud.priv', '--update' if install else '--check-updates'])
            except PrivError as exc:
                atomic_json(UPDATE_FILE, {'busy': False, 'checking': False, 'error': str(exc)}, 0o644)
                raise
        elif op == 'factory_report':
            report = FACTORY_FLAG.with_name('rackhud-report.txt')
            try:
                with open(report, 'w', encoding='ascii') as out:
                    out.write(values[0])
                    out.flush()
                    os.fsync(out.fileno())
            except OSError:
                raise PrivError('Could not write the report to the card.') from None
        elif op.startswith('eeprom_'):
            current = run(['rpi-eeprom-config'], error='Could not read the EEPROM configuration.')
            if op == 'eeprom_get':
                pairs = (line.split('=', 1) for line in current.splitlines() if '=' in line)
                return {'ok': True, 'values': {key: val for key, val in pairs if key in self.eeprom}}
            # Preserve other settings and update the global [all] section, not a board-specific one.
            changes = values[0]
            lines = current.splitlines()
            section_start = max((i for i, line in enumerate(lines) if line.strip() == '[all]'), default=-1)
            if section_start == -1 and any(line.lstrip().startswith('[') for line in lines):
                lines.append('[all]')
                section_start = len(lines) - 1
            end = next((i for i in range(section_start + 1, len(lines)) if lines[i].lstrip().startswith('[')), len(lines))
            lines[section_start + 1:end] = [line for line in lines[section_start + 1:end]
                                           if line.split('=', 1)[0].strip() not in changes] + [
                                               f'{key}={value}' for key, value in changes.items()]
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8') as config:
                config.write('\n'.join(lines) + '\n')
                config.flush()
                run(['rpi-eeprom-config', '--apply', config.name], timeout=60,
                    error='Could not apply the EEPROM configuration.')
        return {'ok': True}


class PrivClient:
    """call(op, **arguments) returns the helper's successful dictionary or raises PrivError."""

    def __init__(self, path=SOCKET, *, dev=False, factory=False):
        self.path = path
        self.fake = Helper(dev=True, factory=factory) if dev else None

    def call(self, op, **args):
        body = dict(op=op, **args)
        if self.fake is not None:
            return self.fake.dispatch(body)
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout({'account_status': 5, 'eeprom_apply': 85, 'create_account': 420}.get(op, 44))
                conn.connect(self.path)
                conn.sendall(json.dumps(body).encode() + b'\n')
                with conn.makefile('rb') as response:
                    raw = response.readline(MAX_LINE + 1)
                if len(raw) > MAX_LINE or not raw.endswith(b'\n'):
                    raise ValueError('bad reply')
                reply = json.loads(raw)
        except (OSError, ValueError, RecursionError):
            raise PrivError('The system helper is not responding.') from None
        if not isinstance(reply, dict) or reply.get('ok') is not True:
            raise PrivError(reply.get('error', 'The system helper failed.') if isinstance(reply, dict)
                            else 'The system helper failed.')
        return reply


def main():
    if sys.argv[1:] == ['--check-updates']:
        check_updates()
        return
    if sys.argv[1:] == ['--update']:
        perform_update()
        return
    try:
        with socket.socket(fileno=os.dup(0)) as conn:
            conn.settimeout(2.0)
            deadline = time.monotonic() + 4
            data = bytearray()
            while b'\n' not in data and len(data) <= MAX_LINE:
                conn.settimeout(max(0.01, deadline - time.monotonic()))
                chunk = conn.recv(2048)
                if not chunk:
                    break
                data.extend(chunk)
                if time.monotonic() > deadline:
                    break
            try:
                check(len(data) <= MAX_LINE and data.endswith(b'\n') and data.count(b'\n') == 1,
                      'Send one short JSON line.')
                reply = Helper().dispatch(json.loads(data))
            except PrivError as exc:
                reply = {'ok': False, 'error': str(exc)}
            except (ValueError, RecursionError):
                reply = {'ok': False, 'error': 'Send one valid JSON object.'}
            except Exception as exc:
                # Never log request content (including tracebacks that could carry secrets).
                print('RackHUD helper failed:', type(exc).__name__, file=sys.stderr)
                reply = {'ok': False, 'error': 'The system helper could not complete the operation.'}
            conn.settimeout(2)
            conn.sendall(json.dumps(reply).encode() + b'\n')
    except OSError:
        pass


if __name__ == '__main__':
    main()
