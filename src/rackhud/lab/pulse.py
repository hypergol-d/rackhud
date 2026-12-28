"""Pulse 6.11.1 HTTP and first-run provisioning; never log response bodies."""

import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = build_opener(ProxyHandler({}), NoRedirect())
CREDENTIALS = 'rackhud-credentials.json'
TIMEOUT = 2.0  # first-run provisioning raises it: a slow card must not fail setup


def request(url, path, method='GET', token=None, data=None, setup=None, text=False):
    headers = {'Accept': 'text/plain' if text else 'application/json'}
    if token:
        headers['X-API-Token'] = token
    if setup:
        headers['X-Setup-Token'] = setup
    if data is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(data, allow_nan=False).encode()
    req = Request(url + path, data=data, headers=headers, method=method)
    with OPENER.open(req, timeout=TIMEOUT) as response:
        body = response.read(8 * 1024 * 1024 + 1)
    if len(body) > 8 * 1024 * 1024:
        raise ValueError('Pulse response too large')
    return body.decode() if text else json.loads(body) if body else None


def read_credentials(directory):
    path = Path(directory) / CREDENTIALS
    if path.stat().st_mode & 0o037:  # group rackhud-pulse may read
        raise PermissionError('Pulse credentials are readable by others')
    return json.loads(path.read_text())


def save_credentials(directory, value):
    fd, filename = tempfile.mkstemp(prefix='.rackhud-', dir=directory)
    try:
        with os.fdopen(fd, 'w') as out:
            os.fchmod(out.fileno(), 0o640)  # the app reads it through group rackhud-pulse
            json.dump(value, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(filename, Path(directory) / CREDENTIALS)
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        Path(filename).unlink(missing_ok=True)


def configure(url, directory, binary, data_dir=None):
    """Persist before consuming the one-use bootstrap token (restart safe).

    directory holds our credentials; data_dir is Pulse's own, which it locks to 0700.
    """
    try:
        creds = read_credentials(directory)
    except FileNotFoundError:
        creds = {'user': 'admin', 'password': secrets.token_urlsafe(32) + 'aA1!',
                 'admin': secrets.token_hex(32)}
        save_credentials(directory, creds)
    if 'read' in creds:
        return creds
    try:
        tokens = request(url, '/api/security/tokens', token=creds['admin'])
    except HTTPError as exc:
        if exc.code not in (401, 403):
            raise
        exc.close()
        env = dict(os.environ, PULSE_DATA_DIR=str(data_dir or directory))
        out = subprocess.run([binary, 'bootstrap-token'], env=env, check=True,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=60, text=True).stdout
        match = re.search(r'\b[a-f0-9]{40,128}\b', out)
        if not match:
            raise ValueError('Pulse bootstrap token is unavailable')
        request(url, '/api/security/quick-setup', 'POST', setup=match.group(),
                data={'username': creds['user'], 'password': creds['password'],
                      'apiToken': creds['admin'], 'enableNotifications': False})
        tokens = request(url, '/api/security/tokens', token=creds['admin'])
    # Recover an orphaned reader if provisioning was interrupted after minting it.
    for token in tokens if isinstance(tokens, list) else tokens.get('tokens', []):
        if token.get('name') == 'RackHUD snapshot':
            from urllib.parse import quote
            request(url, '/api/security/tokens/' + quote(token['id'], safe=''),
                    'DELETE', token=creds['admin'])
    minted = request(url, '/api/security/tokens', 'POST', token=creds['admin'],
                     data={'name': 'RackHUD snapshot', 'scopes': ['monitoring:read']})
    creds['read'] = minted['token']
    save_credentials(directory, creds)
    return creds


def activate(url, creds):
    config = request(url, '/api/alerts/config', token=creds['read'])
    if config.get('activationState') != 'active':
        request(url, '/api/alerts/activate', 'POST', token=creds['admin'])
