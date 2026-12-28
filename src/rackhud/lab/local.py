"""Read RackHUD's own telemetry without installing an agent."""

import fcntl
import os
from pathlib import Path
import re
import socket
import struct

from .translate import clean


def interfaces():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for _, interface in socket.if_nameindex():
            if interface == 'lo':
                continue
            try:
                request = struct.pack('256s', interface.encode()[:15])
                result = fcntl.ioctl(sock.fileno(), 0x8915, request)  # SIOCGIFADDR
                yield socket.inet_ntoa(result[20:24])
            except OSError:
                continue


def identities():
    keys = {('ipAddresses', addr) for addr in interfaces()}
    for file, key in [(Path('/etc/machine-id'), 'machineId'),
                      *((p, 'macAddresses') for p in Path('/sys/class/net').glob('*/address'))]:
        try:
            value = file.read_text().strip().lower()
            if value and value != '00:00:00:00:00:00':
                keys.add((key, value))
        except OSError:
            pass
    return keys


class LocalHost:
    def __init__(self):
        self.ticks = None

    def sample(self):
        host = {'id': 'self', 'name': clean(socket.gethostname(), 'RackHUD'), 'kind': 'rackhud',
                'self': True, 'status': 'up', 'cpu': None, 'mem': {'used': None, 'total': None},
                'uptime': None, 'temp': None, 'guests': None, 'note': None, 'cpu_hist': []}
        try:
            with open('/proc/stat') as file:
                ticks = [int(x) for x in file.readline().split()[1:9]]
            current = (sum(ticks), ticks[3] + ticks[4])
            if self.ticks and current[0] > self.ticks[0]:
                idle = (current[1] - self.ticks[1]) / (current[0] - self.ticks[0])
                host['cpu'] = max(0.0, min(1.0, 1 - idle))
            self.ticks = current
        except (OSError, ValueError, IndexError):
            pass
        try:
            info = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())
            total = int(info['MemTotal'].split()[0]) * 1024
            available = int(info['MemAvailable'].split()[0]) * 1024
            host['mem'] = {'used': max(0, total - available), 'total': total}
        except (OSError, ValueError, KeyError, IndexError):
            pass
        try:
            host['uptime'] = int(float(Path('/proc/uptime').read_text().split()[0]))
        except (OSError, ValueError, IndexError):
            pass
        for zone in sorted(Path('/sys/class/thermal').glob('thermal_zone*')):
            try:
                sensor = (zone / 'type').read_text().strip().lower()
                if not any(word in sensor for word in ('cpu', 'soc', 'package')):
                    continue
                host['temp'] = int((zone / 'temp').read_text()) / 1000
                break
            except (OSError, ValueError):
                pass
        return host, disk_stats()


def disk_stats():
    nvme = set()
    for device in Path('/sys/block').glob('nvme*n*'):
        for partition in [device, *device.glob('nvme*p*')]:
            try:
                nvme.add((partition / 'dev').read_text().strip())
            except OSError:
                pass
    mounts = {'/': ('self-root', 'Root disk')}
    seen = set()
    try:
        for mount in Path('/proc/self/mountinfo').read_text().splitlines():
            fields = mount.split(' - ', 1)[0].split()
            if len(fields) < 5 or fields[2] not in nvme or fields[2] in seen:
                continue
            where = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), fields[4])
            if where not in ('/', '/boot', '/boot/efi', '/efi') and not where.startswith(('/snap/', '/var/lib/snapd/')):
                seen.add(fields[2])
                mounts[where] = ('self-nvme-' + fields[2], 'NVMe ' + where)
    except OSError:
        pass
    result = []
    for path, (rid, name) in mounts.items():
        try:
            st = os.statvfs(path)
            used, total = (st.f_blocks - st.f_bfree) * st.f_frsize, st.f_blocks * st.f_frsize
        except OSError:
            used, total = None, None
        result.append({'id': rid, 'name': clean(name), 'host': 'self', 'kind': 'disk',
                       'status': 'up' if total is not None else 'unknown', 'used': used, 'total': total, 'health': None})
    return result
