"""Bounded, unprivileged discovery; never follows redirects or uses a proxy."""

from concurrent.futures import ThreadPoolExecutor
from html import unescape
from ipaddress import ip_address, ip_network
import re
import socket
import ssl
import time

from .translate import clean
from .local import interfaces


PRIVATE = tuple(map(ip_network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))
PORTS = {8006: ('proxmox', True, ('proxmox virtual environment', 'pve-api-daemon')),
         8007: ('pbs', True, ('proxmox backup server', 'proxmox-backup-api')),
         8123: ('homeassistant', False, ('home assistant', 'home-assistant')),
         443: ('truenas', True, ('truenas', 'freenas')),
         80: ('truenas', False, ('truenas', 'freenas')),
         9090: ('cockpit', True, ('cockpit', '/cockpit/')),
         3000: ('grafana', False, ('grafana',)),
         3001: ('uptime-kuma', False, ('uptime kuma', 'uptime-kuma')),
         32400: ('plex', False, ('x-plex-', 'plex media server', 'plex web'))}
TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
TLS.check_hostname = False
TLS.verify_mode = ssl.CERT_NONE  # discovery only, no tokens or other secrets


def probe(address, port, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    kind, https, signatures = PORTS[port]
    path = '/identity' if kind == 'plex' else '/'
    try:
        with socket.create_connection((address, port), min(.23, remaining)) as raw:
            context = TLS.wrap_socket(raw, server_hostname=address) if https else raw
            with context as conn:
                conn.sendall(f'GET {path} HTTP/1.0\r\nHost: {address}:{port}\r\nConnection: close\r\n\r\n'.encode())
                chunks = []
                while len(chunks) < 3 and time.monotonic() < deadline:
                    try:
                        chunk = conn.recv(4096)
                    except TimeoutError:
                        break
                    if not chunk:
                        break
                    chunks.append(chunk)
    except OSError:
        return None
    response = b''.join(chunks).decode('utf-8', 'replace')
    if not any(word in response.lower() for word in signatures):
        # Plex's unauthenticated identity XML is distinct even without branding.
        if kind != 'plex' or not re.search(r'<MediaContainer\b[^>]*\bmachineIdentifier=', response):
            return None
    title = re.search(r'<title[^>]*>([^<]{1,160})</title>', response, re.I)
    return {'ip': address, 'name': clean(unescape(title[1]), address) if title else address,
            'kind': kind, 'url': f'{"https" if https else "http"}://{address}:{port}'}


def discover(dev, stop):
    targets = ['127.0.0.1'] if dev else []
    if not dev:
        for ip in interfaces():
            if any(ip_address(ip) in net for net in PRIVATE):
                targets = [str(host) for host in ip_network(ip + '/24', strict=False).hosts() if str(host) != ip]
                break
    deadline = time.monotonic() + 12

    def check(pair):
        return None if stop.is_set() else probe(*pair, deadline)

    with ThreadPoolExecutor(max_workers=64, thread_name_prefix='rackhud-discovery') as pool:
        results = pool.map(check, ((ip, port) for ip in targets for port in PORTS))
        unique = {}
        for result in results:
            if result:
                key = (result['ip'], result['kind'])
                if key not in unique or result['url'].startswith('https:'):
                    unique[key] = result
        return sorted(unique.values(), key=lambda r: (ip_address(r['ip']), r['kind']))
