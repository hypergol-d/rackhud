# Copyright (c) 2026 HyprMini
"""Best-effort device and network facts. No network probes on startup."""
import functools
import glob
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import time

from .priv import UPDATE_FILE, ZONE, nm_fields


def read(path, binary=False):
    try:
        raw = Path(path).read_bytes()
        return raw if binary else raw.decode(errors='replace').strip('\0 \n\r\t')
    except OSError:
        return None


def integer(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def output(*args, timeout=2):
    try:
        return subprocess.run(args, timeout=timeout, check=True, capture_output=True, text=True,
                              errors='replace', env={**os.environ, 'LC_ALL': 'C'}).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def ip_json(*args):
    try:
        parsed = json.loads(output('ip', '-j', *args) or '[]')
        return parsed if isinstance(parsed, list) else []
    except ValueError:
        return []


def ipv4():
    result = {}
    for row in ip_json('-4', 'address', 'show', 'up'):
        for addr in row.get('addr_info', []):
            try:
                ip = ipaddress.IPv4Address(addr.get('local', ''))
            except ipaddress.AddressValueError:
                continue
            if not ip.is_loopback and not ip.is_unspecified:
                result.setdefault(row.get('ifname'), []).append(str(ip))
    return result


def read_os():
    raw = read('/etc/os-release')
    for line in (raw or '').splitlines():
        if line.startswith('PRETTY_NAME='):
            return line.split('=', 1)[1].strip('"\'')
    return None


def ram_bytes():
    raw = read('/proc/meminfo')
    match = re.search(r'^MemTotal:\s+(\d+)\s+kB$', raw or '', re.M)
    return int(match[1]) * 1024 if match else None


def storage():
    try:
        total, used, _ = shutil.disk_usage('/')
    except OSError:
        total, used = None, None
    nvme = None
    for name in sorted(glob.glob('/sys/block/nvme*')):
        size = integer(read(Path(name) / 'size'))
        if size is not None:
            nvme = {'model': read(Path(name) / 'device/model'), 'size': size * 512}
            break
    return {'root': {'used': used, 'total': total}, 'nvme': nvme}


def network(addresses, hostname, dev=False):
    if dev:
        ip = next((ip for ips in addresses.values() for ip in ips), '127.0.0.1')
        return dict(online=True, internet=True, ip=ip, iface='eth0', kind='ethernet', speed=1000,
                    ssid=None, mdns=f'{hostname}.local')
    route = ip_json('-4', 'route', 'show', 'default')
    devs = [r.get('dev') for r in route if r.get('dev') in addresses]
    iface = next(iter(devs), next(iter(addresses), None))
    connection = output('nmcli', '-t', '-f', 'DEVICE,TYPE,STATE,CONNECTION', 'device', 'status')
    fields = [nm_fields(line) for line in (connection or '').splitlines()]
    # If iproute2 cannot see a link (e.g. DHCP is pending), show a connected NM interface when possible.
    if iface is None:
        iface = next((row[0] for row in fields if len(row) == 4 and row[1] in ('ethernet', 'wifi')
                      and row[2] == 'connected'), None)
    kind = 'none'
    if iface:
        row = next((r for r in fields if len(r) == 4 and r[0] == iface), None)
        if (row and row[1] == 'wifi') or (Path('/sys/class/net') / iface / 'wireless').exists():
            kind = 'wifi'
        elif (row and row[1] == 'ethernet') or (Path('/sys/class/net') / iface / 'device').exists():
            kind = 'ethernet'
    speed = integer(read(Path('/sys/class/net') / iface / 'speed')) if iface else None
    ssid = None
    if kind == 'wifi':
        listed = output('nmcli', '-t', '-f', 'ACTIVE,SSID', 'device', 'wifi', 'list', 'ifname', iface, '--rescan', 'no')
        ssid = next((r[1] for line in (listed or '').splitlines() if len(r := nm_fields(line)) == 2 and r[0] == 'yes'), None)
    connectivity = output('nmcli', 'networking', 'connectivity')
    return dict(online=bool(addresses.get(iface)), internet=connectivity == 'full' if connectivity not in (None, 'unknown') else None,
                ip=next(iter(addresses.get(iface, [])), None), iface=iface, kind=kind,
                speed=speed if speed and speed > 0 else None, ssid=ssid, mdns=f'{hostname}.local')


def time_zone():
    try:
        return str(Path('/etc/localtime').resolve(strict=True).relative_to(ZONE))
    except (OSError, RuntimeError, ValueError):
        return read('/etc/timezone')


def power():
    if not Path('/dev/vcio').exists() and not Path('/dev/vchiq').exists():
        value = None
    else:
        match = re.fullmatch(r'throttled=0x([a-fA-F0-9]+)', output('vcgencmd', 'get_throttled') or '')
        value = int(match[1], 16) if match else None
    return {'low_now': bool(value & 1) if value is not None else None,
            'low_seen': bool(value & 1 << 16) if value is not None else None,
            'throttled': bool(value & ((1 << 2) | (1 << 18))) if value is not None else None}


def facts(config, dev=False):
    hostname = config.get('hostname') or ('rackhud' if dev else socket.gethostname())
    addresses = ipv4()
    net = network(addresses, hostname, dev=dev)
    if dev:
        return addresses, dict(device=dict(hostname=hostname, model='Raspberry Pi 5 Model B Rev 1.1', ram=8589934592,
                                           os='Debian GNU/Linux 13 (trixie)'), net=net,
                               time=dict(tz=config.get('tz') or 'America/Los_Angeles', country=config.get('country') or 'US', synced=True),
                               ssh={'enabled': config.get('ssh') or False},
                               power=dict(low_now=False, low_seen=False, throttled=False),
                               storage=dict(root=dict(used=6039797760, total=31914983424), nvme=None))
    sync = output('timedatectl', 'show', '-p', 'NTPSynchronized', '--value')
    ssh = output('systemctl', 'is-enabled', 'ssh.service')
    # is-enabled prints 'disabled' with nonzero exit status; is-active can still confirm a running daemon.
    if ssh is None:
        ssh = output('systemctl', 'is-active', 'ssh.service')
    return addresses, dict(device=dict(hostname=hostname, model=read('/proc/device-tree/model'), ram=ram_bytes(), os=read_os()),
                           net=net, time=dict(tz=config.get('tz') or time_zone(), country=config.get('country'),
                                              synced=(sync == 'yes') if sync in ('yes', 'no') else None),
                           ssh=dict(enabled=config.get('ssh') if config.get('ssh') is not None else bool(ssh)),
                           power=power(), storage=storage())


@functools.lru_cache(maxsize=1)
def countries():
    names, zones = {}, {}
    for line in (read(ZONE / 'iso3166.tab') or '').splitlines():
        if not line.startswith('#') and '\t' in line:
            code, name = line.split('\t', 1)
            names[code] = name
    for line in (read(ZONE / 'zone1970.tab') or read(ZONE / 'zone.tab') or '').splitlines():
        fields = line.split('\t')
        if line.startswith('#') or len(fields) < 3:
            continue
        for code in fields[0].split(','):
            zones.setdefault(code, []).append(fields[2])
    return sorted((dict(code=code, name=name, zones=sorted(zones.get(code, []))) for code, name in names.items()),
                  key=lambda row: row['name'])


def update_status(version, dev=False):
    if dev:
        return dict(current=version, available=None, busy=False, error=None)
    status = dict(current=version, available=None, busy=False, error=None)
    try:
        data = json.loads(UPDATE_FILE.read_text())
        status.update(busy=data['busy'] is True, error=data.get('error'))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    policy = output('apt-cache', 'policy', 'rackhud') or ''
    current = re.search(r'^\s*Installed:\s*(\S+)', policy, re.M)
    candidate = re.search(r'^\s*Candidate:\s*(\S+)', policy, re.M)
    if current and current[1] != '(none)':
        status['current'] = current[1]
    if candidate and candidate[1] not in ('(none)', status['current']):
        status['available'] = candidate[1]
    return status


def now():
    return int(time.time())
