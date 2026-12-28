# Copyright (c) 2026 HyprMini
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))


class StateTests(unittest.TestCase):
    def test_corrupt_file_is_preserved(self):
        from rackhud.store import Store
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.json'
            path.write_text('{')
            store = Store(tmp)
            self.assertEqual(store.config['phase'], 'setup')
            self.assertEqual(next(Path(tmp).glob('config.json.corrupt-*')).read_text(), '{')
            store.save(phase='ready')
            self.assertEqual(json.loads(path.read_text())['phase'], 'ready')
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
            store.save_secrets(pins={})
            self.assertEqual((Path(tmp) / 'secrets.json').stat().st_mode & 0o777, 0o600)

    def test_hostile_helper_arguments(self):
        from rackhud.priv import PrivError, Helper
        helper = Helper(dev=True)
        requests = [dict(op='exec'), dict(op='set_timezone', tz='../../etc/passwd'),
                    dict(op='set_country', country='XX'), dict(op='set_ssh', enabled=1),
                    dict(op='set_hostname', hostname='-bad'), dict(op='wifi_connect', ssid='--help', password=''),
                    dict(op='finish', path='/etc/shadow'), dict(op='eeprom_apply', values={'FREEFORM': '1'}),
                    dict(op='create_account', name='valid', password='abcdefgh\nroot:evil')]
        for request in requests:
            with self.subTest(request=request), self.assertRaises(PrivError):
                helper.dispatch(request)

    def test_account_only_once(self):
        from rackhud.priv import PrivError, Helper
        helper = Helper(dev=True)
        for name in ('root', 'UPPER', 'a_b', '-a'):
            with self.subTest(name=name), self.assertRaises(PrivError):
                helper.dispatch(dict(op='create_account', name=name, password='test-pass-123'))
        self.assertTrue(helper.dispatch(dict(op='create_account', name='test-rackhud', password='test-pass-123'))['ok'])
        with self.assertRaises(PrivError):
            helper.dispatch(dict(op='create_account', name='test-another', password='test-pass-123'))

    def test_helper_service_can_write_etc_and_switch_user(self):
        from pathlib import Path
        unit = (Path(__file__).parents[2] / 'src/systemd/rackhud-priv@.service').read_text().splitlines()
        self.assertFalse([line for line in unit if line.startswith('User=')])  # drops CAP_SETUID
        self.assertIn('ProtectSystem=yes', unit)  # "full" makes /etc read-only

    def test_interrupted_login_can_be_finished(self):
        from rackhud import priv
        def user(uid):
            return patch.object(priv.pwd, 'getpwnam', return_value=type('U', (), {'pw_uid': uid}))
        with user(1000):
            priv.validate_account('tester', 'test-pass-123')
            with self.assertRaises(priv.PrivError):
                priv.validate_account('pi', 'test-pass-123')
        with user(33), self.assertRaises(priv.PrivError):
            priv.validate_account('www-data', 'test-pass-123')

    def test_bench_operations_need_the_bench_card(self):
        from rackhud.priv import PrivError, Helper
        report = dict(op='factory_report', text='RackHUD bench report\nPASS')
        with self.assertRaises(PrivError):
            Helper(dev=True).dispatch(report)
        helper = Helper(dev=True, factory=True)
        self.assertEqual(helper.dispatch(report), {'ok': True})
        for text in ('', 'x' * 9000, 'tab\there', 'caf\u00e9', 5, None):
            with self.assertRaises(PrivError):
                helper.dispatch(dict(op='factory_report', text=text))
        self.assertTrue(helper.dispatch(dict(op='eeprom_apply', values={
            'PSU_MAX_CURRENT': '5000', 'PCIE_PROBE': '1', 'BOOT_ORDER': '0xf416'}))['ok'])

    def test_bench_card_opens_the_bench_page_until_setup_is_done(self):
        from rackhud.server import App
        for factory, page in ((True, '/factory.html'), (False, '/')):
            with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, RACKHUD_FACTORY='1' if factory else '0'):
                app = App(dev=True, state_dir=tmp)
                self.assertTrue(app.kiosk_target()['url'].endswith(':7800' + page))
                app.store.save(phase='ready', display={**app.store.config['display'], 'mode': 'monitor'})
                self.assertTrue(app.kiosk_target()['url'].endswith(':7800/'))


if __name__ == '__main__':
    unittest.main()
