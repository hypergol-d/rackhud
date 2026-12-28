import sys
import json
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))

from rackhud.lab.translate import translate


class Translation(unittest.TestCase):
    def test_demo(self):
        paths = list(Path(__file__).parent.glob('resources_all.json'))
        if not paths:
            self.skipTest('Saved Pulse demo sample is not available')
        data = json.loads(paths[0].read_text())['data']
        snapshot, _ = translate(data, [])
        self.assertTrue({'proxmox', 'truenas', 'macos', 'linux'} <= {h['kind'] for h in snapshot['hosts']})
        self.assertGreater(len(snapshot['guests']), 100)
        self.assertTrue(any(s['health'] == 'DEGRADED' for s in snapshot['storage']))
        self.assertEqual(snapshot['alerts'], [])

    def test_merge_keeps_same_named_nodes_in_different_clusters(self):
        def resource(rid, cluster, technology, ip):
            return dict(id=rid, name='n\tø\u0000de', type='agent', status='warning',
                        technology=technology, identity=dict(hostnames=['node'], ipAddresses=[ip], clusterName=cluster))
        entries = [resource('a', 'first', 'proxmox', '10.10.10.1'),
                   resource('b', 'second', 'proxmox', '10.10.10.2'),
                   resource('c', '', 'linux', '10.10.10.1')]
        snapshot, _ = translate(entries, [])
        self.assertEqual({r['id'] for r in snapshot['hosts']}, {'a', 'b'})
        self.assertTrue(all(r['status'] == 'warn' and r['cpu'] is None for r in snapshot['hosts']))
        self.assertTrue(all('\x00' not in r['name'] for r in snapshot['hosts']))
