"""Normalize the Pulse resource inventory without carrying its schema to clients."""

from collections import Counter, defaultdict
from datetime import datetime
import math
import re
from urllib.parse import urlsplit


def obj(value):
    return value if isinstance(value, dict) else {}


def seq(value):
    return value if isinstance(value, list) else []


def clean(value, fallback=None, limit=160):
    if not isinstance(value, str):
        return fallback
    value = ' '.join(''.join(c if c.isprintable() else ' ' for c in value).split())
    return value[:limit] or fallback


def number(value, *, integral=False, signed=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if (value < 0 and not signed) or (isinstance(value, float) and not math.isfinite(value)):
        return None
    return int(value) if integral else value


def status(value):
    return {'online': 'up', 'running': 'up', 'up': 'up', 'healthy': 'up',
            'warning': 'warn', 'warn': 'warn', 'degraded': 'warn',
            'offline': 'down', 'stopped': 'down', 'down': 'down',
            'failed': 'down', 'unavailable': 'down'}.get(clean(value, '').lower(), 'unknown')


def memory(metric):
    return {k: number(metric.get(k), integral=True) for k in ('used', 'total')}


def cpu(resource):
    metric = obj(obj(resource.get('metrics')).get('cpu'))
    percent = number(metric.get('percent'))
    if percent is not None:
        return min(1, percent / 100)
    value = number(metric.get('value'))
    return None if value is None else min(1, value / 100 if metric.get('unit') in ('%', 'percent') else value)


def aliases(resource, key):
    return {s.casefold().rstrip('.') for item in seq(obj(resource.get('identity')).get(key))
            if (s := clean(item))}


def host_kind(resource):
    agent = obj(resource.get('agent'))
    source = seq(resource.get('sources'))
    if resource.get('proxmox') or resource.get('technology') == 'proxmox' or 'proxmox' in source:
        return 'proxmox'
    if resource.get('truenas') or 'truenas' in source:
        return 'truenas'
    if resource.get('type') == 'docker-host':
        return 'docker'
    os_name = clean(agent.get('osName'), '').lower()
    for label in ('unraid', 'synology', 'truenas'):
        if label in os_name:
            return label
    platform = clean(resource.get('technology'), clean(agent.get('platform'), '')).lower()
    return {'darwin': 'macos', 'macos': 'macos', 'linux': 'linux', 'windows': 'windows',
            'unraid': 'unraid', 'synology': 'synology', 'truenas': 'truenas'}.get(platform, 'other')


def epoch(value):
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
            return int(parsed.timestamp()) if parsed.tzinfo else None
        except (OverflowError, ValueError, OSError):
            return None
    result = number(value, integral=True)
    return result // 1000 if result is not None and result >= 10**12 else result


def is_noise(resource, storage):
    label = clean(resource.get('name'), '').lower()
    filesystem = clean(storage.get('type'), '').lower()
    return filesystem == 'squashfs' or label in ('efi', '/efi', '/boot/efi') or bool(
        re.match(r'^(?:/dev/loop\d|loop\d|/snap/|/var/lib/snapd/)', label))


def translate(resources, alerts, *, self_identities=()):
    """Return normalized fields and private host metadata used for removal/discovery."""
    resources = {r['id']: r for r in seq(resources) if isinstance(r, dict)
                 and isinstance(r.get('id'), str) and r['id'] and r['id'] != 'self'}
    hosts, guests, disks, alert_list, lookup = {}, [], {}, [], {}
    parent = {}
    candidates = [r for r in resources.values() if r.get('type') in ('agent', 'docker-host', 'pbs', 'pmg', 'node', 'host')]
    candidates.sort(key=lambda r: (0 if host_kind(r) == 'proxmox' else 2 if r.get('type') == 'docker-host' else 1, r['id']))
    pve_by_name = defaultdict(list)
    by_identity = defaultdict(set)

    def machine_keys(r):
        ident = obj(r.get('identity'))
        keys = {(k, v) for k in ('ipAddresses', 'macAddresses') for v in aliases(r, k)
                if v not in ('127.0.0.1', '::1', '00:00:00:00:00:00')}
        machine = clean(ident.get('machineId'))
        if machine:
            keys.add(('machineId', machine.casefold()))
        return keys

    self_keys = set(self_identities)
    for r in candidates:
        rid = r['id']
        pve, agent, docker = (obj(r.get(k)) for k in ('proxmox', 'agent', 'docker'))
        kind = host_kind(r)
        name = clean(r.get('name'), clean(agent.get('hostname'), clean(pve.get('nodeName'), 'Unnamed host')))
        node_names = aliases(r, 'hostnames')
        for host in (pve.get('nodeName'), agent.get('hostname'), docker.get('hostname')):
            if clean(host):
                node_names.add(host.casefold().rstrip('.'))
        machine = machine_keys(r)
        related = set().union(*(by_identity[key] for key in machine)) if machine else set()
        parent_id = clean(r.get('parentId'))
        agent_id = clean(agent.get('agentId'))
        if agent_id:
            related.update(by_identity['agentId', agent_id])
        matches = {item for n in node_names for item in pve_by_name[n]}
        if kind != 'proxmox' and not related and len(matches) == 1 and not machine:
            related = matches
        chosen = (next(iter(related)) if len(related) == 1 else None)
        if parent_id in hosts and kind == 'docker':
            chosen = parent_id
        reported_ids = {key for key in machine if key[0] == 'machineId'}
        local_ids = {key for key in self_keys if key[0] == 'machineId'}
        if ((reported_ids & local_ids) or (not (reported_ids and local_ids) and machine & self_keys)):
            parent[rid] = 'self'
            continue
        if chosen and kind == 'proxmox' and pve and lookup[chosen]['pve']:
            # Even re-used private addresses or cloned IDs must not collapse cluster nodes.
            old = lookup[chosen]['pve']
            if (pve.get('instance'), pve.get('nodeName')) != (old.get('instance'), old.get('nodeName')):
                chosen = None
        if chosen is None:
            chosen = rid
            hosts[chosen] = {'id': rid, 'name': name, 'kind': kind, 'self': False,
                             'status': status(r.get('status')), 'cpu': cpu(r),
                             'mem': memory(obj(obj(r.get('metrics')).get('memory')) or obj(pve.get('memory'))),
                             'uptime': number(r.get('uptime', agent.get('uptimeSeconds')), integral=True),
                             'temp': number(r.get('temperature', pve.get('temperature')), signed=True),
                             'guests': None, 'note': None, 'cpu_hist': []}
            lookup[chosen] = {'agent': {}, 'pve': {}, 'truenas': {}, 'pbs': {}, 'pmg': {},
                              'docker': {}, 'ips': set(), 'aliases': set()}
        else:
            h = hosts[chosen]
            if h['status'] in ('unknown', 'down') and status(r.get('status')) in ('up', 'warn'):
                h['status'] = 'warn' if h['status'] == 'down' else status(r.get('status'))
            for key, value in {'cpu': cpu(r), 'uptime': number(r.get('uptime'), integral=True),
                               'temp': number(r.get('temperature'), signed=True)}.items():
                if h[key] is None:
                    h[key] = value
            for key, value in memory(obj(obj(r.get('metrics')).get('memory'))).items():
                if h['mem'][key] is None:
                    h['mem'][key] = value
        meta = lookup[chosen]
        for k in ('pve', 'agent', 'truenas', 'pbs', 'pmg', 'docker'):
            metadata = {'pve': pve, 'agent': agent, 'docker': docker}.get(k, obj(r.get(k)))
            if metadata:
                meta[k] = metadata
        meta['ips'].update(v for k, v in machine if k == 'ipAddresses')
        for field in (pve.get('host'), obj(r.get('truenas')).get('hostUrl'), obj(r.get('pbs')).get('hostUrl')):
            if isinstance(field, str):
                try:
                    ip = urlsplit(field).hostname
                    if ip:
                        meta['ips'].add(ip)
                except ValueError:
                    pass
        meta['aliases'].update(node_names | {name.casefold(), rid})
        for key in machine:
            by_identity[key].add(chosen)
        if kind == 'proxmox':
            for n in node_names:
                pve_by_name[n].append(chosen)
        if agent_id:
            by_identity['agentId', agent_id].add(chosen)
            meta['aliases'].add(agent_id)
            parent[agent_id] = chosen
        parent[rid] = chosen
        source_id = clean(pve.get('sourceId'))
        if source_id:
            parent[source_id] = chosen
            meta['aliases'].add(source_id)

    def host_of(r):
        p = r.get('parentId')
        if isinstance(p, str) and p in parent:
            return parent[p]
        target = clean(obj(r.get('discoveryTarget')).get('agentId'))
        if target and target in parent:
            return parent[target]
        raw = obj(r.get('identity'))
        pve = obj(r.get('proxmox'))
        cluster = clean(raw.get('clusterName'), clean(pve.get('clusterName')))
        name = clean(pve.get('nodeName'), clean(r.get('parentName'), '')).casefold()
        listed = seq(obj(r.get('storage')).get('nodes'))
        names = {name} | {clean(item, '').casefold() for item in listed}
        found = {h for h, meta in lookup.items() if names.intersection(meta['aliases']) and
                 (not cluster or cluster == meta['pve'].get('clusterName'))}
        if len(found) == 1 or (found and listed):
            return min(found)
        if cluster and r.get('type') in ('storage', 'ceph'):
            cluster_hosts = [h for h, meta in lookup.items() if cluster == meta['pve'].get('clusterName')]
            if cluster_hosts:
                return min(cluster_hosts)
        return None

    guest_kind = {'vm': 'vm', 'system-container': 'lxc', 'lxc': 'lxc', 'app-container': 'container', 'container': 'container'}
    counts = defaultdict(lambda: [0, 0])
    for r in resources.values():
        rtype = clean(r.get('type'), '')
        if rtype not in guest_kind and rtype not in ('storage', 'ceph'):
            continue
        host = host_of(r)
        rid = r['id']
        state = status(r.get('status'))
        metrics = obj(r.get('metrics'))
        if rtype in guest_kind:
            guests.append({'id': rid, 'name': clean(r.get('name'), 'Unnamed guest'), 'host': host,
                           'kind': guest_kind[rtype], 'status': state, 'cpu': cpu(r),
                           'mem': memory(obj(metrics.get('memory')))})
            counts[host][0] += state in ('up', 'warn')
            counts[host][1] += 1
        else:
            s = obj(r.get('storage'))
            if is_noise(r, s):
                continue
            p = obj(r.get('proxmox'))
            disk_mem = memory(obj(metrics.get('disk')))
            health = obj(s.get('poolHealth')) or obj(obj(r.get('ceph')).get('poolHealth'))
            name = clean(r.get('name'), 'Unnamed storage')
            pool = s.get('topology') == 'pool' or s.get('isZfs') is True or s.get('isCeph') is True or rtype == 'ceph'
            row = {'id': rid, 'name': name, 'host': host, 'kind': 'pool' if pool else 'disk',
                   'status': state, 'health': clean(health.get('canonicalState'), clean(s.get('zfsPoolState'))), **disk_mem}
            cluster = clean(obj(r.get('identity')).get('clusterName'), clean(p.get('clusterName')))
            instance = clean(p.get('instance'), clean(obj(r.get('vmware')).get('connectionId')))
            if host in lookup:
                cluster = cluster or clean(lookup[host]['pve'].get('clusterName'))
            if s.get('shared') is True and (cluster or instance):
                key = (cluster or instance, clean(s.get('type')), name.casefold())
            else:
                key = rid
            if key not in disks or (row['total'] is not None, rid) > (disks[key]['total'] is not None, disks[key]['id']):
                disks[key] = row
    for hid, h in hosts.items():
        if hid in counts or h['kind'] in ('proxmox', 'docker') or lookup[hid]['docker']:
            h['guests'] = dict(zip(('up', 'total'), counts[hid]))
    for r in seq(alerts):
        r = obj(r)
        rid = clean(r.get('id'))
        if not rid:
            continue
        kind = clean(r.get('type'), '').lower()
        if kind in ('guest-stopped', 'guest_stopped', 'vm-stopped', 'vm_stopped'):
            continue
        raw_host = clean(r.get('node'), clean(r.get('hostname'), clean(r.get('instance'))))
        host = hosts.get(parent.get(clean(r.get('resourceId'))), {}).get('name', raw_host)
        alert_list.append({'id': rid, 'level': 'critical' if r.get('level', r.get('severity')) == 'critical' else 'warn',
                           'title': clean(r.get('message'), clean(r.get('title'), 'Monitoring alert'), 240),
                           'host': host, 'since': epoch(r.get('startTime', r.get('firstSeen', r.get('since'))))})

    def ordered(rows):
        return sorted(rows, key=lambda row: (hosts.get(row.get('host'), {}).get('name', '').casefold(), row['name'].casefold(), row['id']))

    return {'hosts': ordered(hosts.values()), 'guests': ordered(guests), 'storage': ordered(disks.values()),
            'alerts': sorted(alert_list, key=lambda a: (a['level'] != 'critical', -(a['since'] or 0), a['id']))}, lookup
