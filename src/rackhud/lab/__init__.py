"""RackHUD's monitoring engine integration and cached lab snapshot."""

from collections import deque
from copy import deepcopy
from ipaddress import ip_address
import os
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit

from . import discovery, pulse
from .join import origins, patch_pve, render
from .local import LocalHost, identities
from .translate import clean, obj, seq, translate


class LabError(Exception):
    """An actionable, credential-free message for the RackHUD UI."""


_ALPHABET = '23456789ABCDEFGHJKMNPQRSTVWXYZ'
_STARTING = 'Waiting for the monitoring engine.'
_NETWORK = 'Could not reach the monitoring engine. RackHUD readings are still available.'
_REJECTED = 'The monitoring engine rejected RackHUD credentials. Restart RackHUD and try again.'
_JOIN_TTL = 30 * 60


class Lab:
    def __init__(self, state_dir: str, pulse_url: str, dev: bool, log):
        self.state_dir = Path(state_dir)
        self._directory = Path(os.environ.get('RACKHUD_PULSE_DATA_DIR', '/var/lib/rackhud-pulse'))
        self._binary = os.environ.get('RACKHUD_PULSE_BIN', '/opt/rackhud-pulse/bin/pulse')
        self._url = pulse_url.rstrip('/')
        self._dev = dev
        self._log = log
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._poller = self._scanner = None
        self._local = LocalHost()
        self._history = {}
        self._lookup = {}
        self._creds = None
        self._activated = False
        self._code = self._base = None
        self._expires = 0
        self._attempts = {}
        self._bad = {}
        self._scan = {'running': False, 'found': []}
        host, disks = self._local.sample()
        self._snapshot = {'v': 1, 'at': int(time.time()), 'ok': False, 'error': _STARTING,
                          'hosts': [host], 'storage': disks, 'guests': [], 'alerts': []}

    def start(self) -> None:
        with self._lock:
            if self._poller and self._poller.is_alive():
                return
            self._stop.clear()
            self._poller = threading.Thread(target=self._loop, daemon=True, name='rackhud-pulse')
            self._poller.start()

    def stop(self) -> None:
        self._stop.set()
        for thread in (self._poller, self._scanner):
            if thread and thread != threading.current_thread():
                thread.join(timeout=3)

    def status(self) -> dict:
        snapshot = self._snapshot
        return {'ready': snapshot['ok'], 'detail': snapshot['error'] or ''}

    def snapshot(self) -> dict:
        return deepcopy(self._snapshot)

    def _loop(self):
        while not self._stop.is_set():
            start = time.monotonic()
            self._poll()
            self._stop.wait(max(.2, 5 - (time.monotonic() - start)))

    def _poll(self):
        host, storage = self._local.sample()
        normalized, lookup = None, None
        error = None
        try:
            creds = pulse.read_credentials(self._directory)
            if 'read' not in creds:
                if not self._dev or not os.environ.get('RACKHUD_PULSE_DATA_DIR'):
                    raise FileNotFoundError()
                creds = pulse.configure(self._url, self._directory, self._binary)
            self._creds = creds
            params = 'limit=100&type=agent,docker-host,pbs,pmg,storage,ceph,vm,system-container,app-container'
            records = []
            for page in range(1, 101):
                if self._stop.is_set():
                    return
                inventory = pulse.request(self._url, f'/api/resources?{params}&page={page}', token=creds['read'])
                if not isinstance(inventory.get('data'), list):
                    raise ValueError('Unexpected Pulse inventory')
                records.extend(inventory['data'])
                if page >= inventory.get('meta', {}).get('totalPages', 1):
                    break
            alerts = pulse.request(self._url, '/api/alerts/active', token=creds['read'])
            normalized, lookup = translate(records, _rows(alerts, 'alerts', 'data'), self_identities=identities())
        except FileNotFoundError:
            # Production is provisioned on loopback by ExecStartPre. A local test
            # may opt in to in-process provisioning with its own data directory.
            if self._dev and os.environ.get('RACKHUD_PULSE_DATA_DIR'):
                try:
                    self._creds = pulse.configure(self._url, self._directory, self._binary)
                except Exception:
                    pass
            error = _STARTING
        except HTTPError as exc:
            error = _REJECTED if exc.code in (401, 403) else _NETWORK
            exc.close()
            self._activated = False
        except Exception:
            # Never surface Pulse’s error payload or credentials to clients/logs.
            error = _NETWORK
            self._activated = False
        if normalized is None:
            previous = self._snapshot
            normalized = {'hosts': [dict(h, status='unknown') for h in previous['hosts'] if not h['self']],
                          'guests': [dict(g, status='unknown') for g in previous['guests']],
                          'storage': [dict(s, status='unknown') for s in previous['storage'] if s['host'] != 'self'],
                          'alerts': previous['alerts']}
        normalized['hosts'].append(host)
        normalized['storage'].extend(storage)
        names = {h['id']: h['name'].casefold() for h in normalized['hosts']}
        normalized['storage'].sort(key=lambda s: (names.get(s['host'], ''), s['name'].casefold(), s['id']))
        histories = {}
        for row in normalized['hosts']:
            ring = histories[row['id']] = self._history.get(row['id'], deque(maxlen=60))
            if row['cpu'] is not None and (row['self'] or not error):
                ring.append(round(row['cpu'], 4))
            row['cpu_hist'] = list(ring)
        self._history = histories
        with self._lock:
            if lookup is not None:
                self._lookup = lookup
            self._snapshot = {'v': 1, 'at': int(time.time()), 'ok': error is None, 'error': error, **normalized}
        if not error and not self._activated:
            try:
                pulse.activate(self._url, creds)
                self._activated = True
            except Exception:
                pass  # Current alerts are independent of notification delivery.

    def _rotate(self, now):
        self._code = ''.join(secrets.choice(_ALPHABET) for _ in range(4))
        self._expires = now + _JOIN_TTL
        self._attempts.clear()
        self._bad.clear()

    def join(self, base_url: str) -> dict:
        try:
            base, _ = origins(base_url, self._url)
        except ValueError as exc:
            raise LabError('RackHUD does not have a usable LAN address.') from exc
        with self._lock:
            now = time.time()
            if now >= self._expires or base != self._base:
                self._rotate(now)
            self._base = base
            self._expires = now + _JOIN_TTL
            return self._join_answer()

    def _join_answer(self):
        if time.time() >= self._expires or not self._code or not self._base:
            return {'code': None, 'command': None, 'expires': None}
        return {'code': self._code, 'command': f'curl -fsSL {self._base}/add/{self._code} | sh',
                'expires': int(self._expires)}

    def join_status(self) -> dict:
        with self._lock:
            answer = self._join_answer()
            answer['attempts'] = [dict(value) for value in self._attempts.values()] if answer['code'] else []
            return answer

    def _allow(self, code, ip):
        now = time.time()
        if not self._code or now >= self._expires:
            return False
        timestamps = self._bad.get(ip, ())
        recent = [at for at in timestamps if now - at < 60]
        if len(recent) >= 5:
            return False
        candidate = code.encode('ascii', 'replace') if isinstance(code, str) and len(code) == 4 else b'!!!!'
        if not secrets.compare_digest(self._code.encode(), candidate):
            self._bad[ip] = [*recent, now]
            if sum(map(len, self._bad.values())) >= 20:
                self._rotate(now)
            return False
        self._expires = now + _JOIN_TTL
        return True

    def _api(self, path, method='GET', data=None, text=False):
        creds = self._creds or pulse.read_credentials(self._directory)
        return pulse.request(self._url, path, method, token=creds['admin'], data=data, text=text)

    def join_script(self, code: str, base_url: str, client_ip: str) -> str | None:
        try:
            base, agent_url = origins(base_url, self._url)
            client = ip_address(client_ip)
            if client.version == 6 and client.ipv4_mapped:
                client = client.ipv4_mapped
        except ValueError:
            return None
        with self._lock:
            if base != self._base or not self._allow(code, str(client)) or len(self._attempts) >= 128:
                return None
            attempt = secrets.token_hex(8)
            self._attempts[attempt] = {'id': attempt, 'ip': str(client), 'name': None,
                                        'kind': None, 'state': 'working', 'detail': 'Downloaded setup script.'}
        pve_token = agent_token = pve_script = ''
        try:
            # A separate revocable credential per download; no read, command, or admin scopes.
            minted = self._api('/api/security/tokens', 'POST', {'name': 'RackHUD agent ' + attempt,
                               'scopes': ['agent:report', 'docker:report']})
            agent_token = minted['token']
        except Exception:
            pass
        if client.version == 4 and (client.is_loopback or any(client in n for n in discovery.PRIVATE)):
            try:
                host = f'https://{client}:8006'
                params = urlencode({'type': 'pve', 'host': host, 'pulse_url': agent_url})
                pve_script = patch_pve(self._api('/api/setup-script?' + params, text=True))
                minted = self._api('/api/setup-script-url', 'POST', {'type': 'pve', 'host': host})
                pve_token = minted['setupToken']
            except Exception:
                pass
        return render(attempt, f'{base}/add/{code}/report', agent_url, agent_token, pve_token, pve_script)

    def join_report(self, code: str, body: dict, client_ip: str) -> bool:
        if not isinstance(body, dict):
            return False
        try:
            client = ip_address(client_ip)
            ip = str(getattr(client, 'ipv4_mapped', None) or client)
        except ValueError:
            return False
        attempt = body.get('id')
        state = body.get('state')
        kind = body.get('kind')
        if not isinstance(attempt, str) or state not in ('working', 'connected', 'failed') or kind not in ('linux', 'proxmox', 'synology', 'unraid'):
            return False
        with self._lock:
            row = self._attempts.get(attempt)
            if not self._allow(code, ip) or not row or row['ip'] != ip or row['state'] != 'working':
                return False
            row.update(name=clean(body.get('name'), ip, 80), kind=kind, state=state,
                       detail=clean(body.get('detail'), '', 200))
        return True

    def scan_start(self) -> None:
        with self._lock:
            if self._scan['running']:
                return
            self._scan = {'running': True, 'found': self._scan['found']}
            self._scanner = threading.Thread(target=self._discover, daemon=True, name='rackhud-lab-discovery')
            self._scanner.start()

    def _discover(self):
        found = []
        try:
            found = discovery.discover(self._dev, self._stop)
        finally:
            with self._lock:
                self._scan = {'running': False, 'found': found}

    def scan_status(self) -> dict:
        with self._lock:
            result = deepcopy(self._scan)
            known = set().union(*(meta['ips'] for meta in self._lookup.values()))
        for row in result['found']:
            row['added'] = row['ip'] in known
        return result

    def remove(self, host_id: str) -> None:
        if host_id == 'self':
            raise LabError('RackHUD cannot remove itself.')
        with self._lock:
            meta = self._lookup.get(host_id)
        if not meta:
            raise LabError('That system is no longer in the lab.')
        try:
            pve, pbs, pmg = (meta[k] for k in ('pve', 'pbs', 'pmg'))
            agent = meta['agent']
            if pve or pbs or pmg:
                nodes = _rows(self._api('/api/config/nodes'), 'nodes', 'data')
                platform = pve or pbs or pmg
                kind = 'pve' if pve else 'pbs' if pbs else 'pmg'
                connection_host = platform.get('host', platform.get('hostUrl'))
                names = {platform.get(k) for k in ('instance', 'clusterName', 'instanceId')} - {None, ''}
                matches = [n for n in nodes if n.get('type') == kind and
                           (n.get('id') in names or n.get('name') in names or n.get('clusterName') in names
                            or (connection_host and n.get('host') == connection_host))]
                if len(matches) != 1:
                    raise LabError('RackHUD could not tell which connection this is, so nothing was removed.')
                node_id = matches[0]['id']
                self._api('/api/config/nodes/' + quote(node_id, safe=''), 'DELETE')
                if any(n.get('id') == node_id for n in _rows(self._api('/api/config/nodes'), 'nodes', 'data')):
                    raise LabError('That system is still listed. Try again shortly.')
            elif meta['truenas']:
                raise LabError("TrueNAS can't be removed here yet.")
            if agent.get('agentId'):
                agent_id = agent['agentId']
                self._api('/api/agents/agent/' + quote(agent_id, safe=''), 'DELETE')
                token_name = agent.get('tokenName', '')
                if re.fullmatch(r'RackHUD agent [0-9a-f]{16}', token_name):
                    tokens = _rows(self._api('/api/security/tokens'), 'tokens', 'data')
                    for token in tokens:
                        if token.get('name') == token_name:
                            self._api('/api/security/tokens/' + quote(token['id'], safe=''), 'DELETE')
            elif meta['docker'] and not (pve or pbs or pmg):
                runtime_id = meta['docker'].get('hostSourceId')
                if not runtime_id:
                    raise LabError("This Docker system can't be removed here yet.")
                self._api('/api/agents/docker/runtimes/' + quote(runtime_id, safe=''), 'DELETE')
            elif not (pve or pbs or pmg):
                raise LabError("This system can't be removed here yet.")
        except LabError:
            raise
        except Exception as exc:
            raise LabError('RackHUD could not confirm the removal. Try again shortly.') from exc
        message = ('Removed. Its read-only user and temperature agent are still on that computer. To clean up: hyprmini.com/rackhud/start#proxmox-undo' if pve or pbs or pmg
                   else 'Removed. The agent is still installed on that computer. To stop it there: sudo systemctl disable --now pulse-agent')
        if callable(self._log):
            self._log(message)
        elif hasattr(self._log, 'info'):
            self._log.info(message)

    def admin(self) -> dict:
        try:
            creds = self._creds or pulse.read_credentials(self._directory)
            return {'url_path_port': urlsplit(self._url).port or 7655, 'user': creds['user'], 'password': creds['password']}
        except (OSError, ValueError, KeyError) as exc:
            raise LabError('Monitoring is not ready yet. Try again shortly.') from exc


def _rows(response, *keys):
    if isinstance(response, list):
        return response
    for key in keys:
        if isinstance(obj(response).get(key), list):
            return seq(response[key])
    return []
