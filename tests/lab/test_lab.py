import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))

from rackhud.lab import Lab, LabError


class LabContract(unittest.TestCase):
    def setUp(self):
        self.lab = Lab('/nonexistent', 'http://127.0.0.1:1', True, lambda *_: None)
        self.addCleanup(self.lab.stop)

    def test_snapshot_before_start(self):
        result = self.lab.snapshot()
        self.assertFalse(result['ok'])
        self.assertEqual(result['hosts'][-1]['id'], 'self')
        result['hosts'].clear()
        self.assertEqual(self.lab.snapshot()['hosts'][-1]['id'], 'self')

    def test_join_code_reuse_and_validation(self):
        minted = self.lab.join('http://127.0.0.1')
        self.assertRegex(minted['code'], r'^[23456789ABCDEFGHJKMNPQRSTVWXYZ]{4}$')
        self.assertEqual(self.lab.join('http://127.0.0.1')['code'], minted['code'])
        self.assertIsNone(self.lab.join_script('!!!!', 'http://127.0.0.1', '127.0.0.1'))
        self.assertFalse(self.lab.join_report('!!!!', {}, '127.0.0.1'))

    def test_self_cannot_be_removed(self):
        with self.assertRaises(LabError):
            self.lab.remove('self')
