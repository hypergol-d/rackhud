"""Bench checks: run with  python3 -m unittest discover -s tests/factory"""
import json
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))
from rackhud import factory  # noqa: E402


class FakePriv:
    def __init__(self):
        self.calls, self.config = [], {"BOOT_ORDER": "0xF461"}

    def call(self, op, **kw):
        self.calls.append((op, kw))
        if op == "eeprom_get":
            return {"ok": True, "values": self.config}
        if op == "eeprom_apply":
            self.config = {**self.config, **kw["values"]}
        return {"ok": True}


class FakePanel:
    st = {"connected": True, "firmware": "status", "version": "0.1.0", "bundled": "0.1.0", "busy": None}
    inputs = {"left": 0, "right": 2}

    def status(self):
        return dict(self.st)


class App:
    def __init__(self, d):
        self.store = types.SimpleNamespace(directory=d)
        self.priv, self.panel = FakePriv(), FakePanel()


def check(status, id_):
    return next(c for c in status["checks"] if c["id"] == id_)


class FactoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(self.tmp.name)
        self.f = factory.Factory(self.app)

    def tearDown(self):
        self.f.soak.stop()
        self.tmp.cleanup()

    def test_eeprom_wrong_then_applied(self):
        c = check(self.f.status(), "eeprom")
        self.assertEqual((c["state"], c["action"]), ("bad", "eeprom"))
        self.assertIn("BOOT_ORDER=0xf416", c["help"])
        self.f.action({"action": "eeprom"})
        self.assertEqual(check(self.f.status(), "eeprom")["action"], "reboot")
        # after the restart a new process reads the new settings
        self.assertEqual(check(factory.Factory(self.app).status(), "eeprom")["state"], "ok")

    def test_usbc_unit_leaves_bootloader_alone(self):
        self.f.action({"action": "power", "power": "usbc"})
        s = self.f.status()
        self.assertEqual(check(s, "eeprom")["state"], "ok")
        self.assertFalse([c for c in s["checks"] if c["id"] == "nvme" and c["state"] == "todo"])
        self.assertEqual(factory.Factory(self.app).data["power"], "usbc")

    def test_panel_needs_flash(self):
        self.app.panel.st = {"connected": True, "firmware": None, "version": None, "bundled": "0.1.0", "busy": None}
        self.assertEqual(check(self.f.status(), "panel")["action"], "flash")
        self.app.panel.st = {"connected": False}
        self.assertEqual(check(self.f.status(), "panel")["state"], "bad")

    def test_remote_access_must_be_off(self):
        for on, state in (([], "ok"), (["ssh"], "bad"), (None, "warn")):
            with mock.patch.object(factory, "remote_access", return_value=on):
                self.assertEqual(check(self.f.status(), "remote")["state"], state)
        answers = {"inactive\n" * 5: [], "active\ninactive\nfailed\ninactive\nactivating\n": ["ssh", "vncserver-virtuald"],
                   "": None}
        for out, want in answers.items():
            with mock.patch.object(factory.subprocess, "run", return_value=types.SimpleNamespace(stdout=out)):
                self.assertEqual(factory.remote_access(), want)

    def test_marks_and_bad_input(self):
        self.f.action({"action": "mark", "id": "sound", "ok": True})
        self.assertEqual(check(self.f.status(), "sound")["state"], "ok")
        for body in ({"action": "mark", "id": "nope"}, {"action": "x"}, {}, {"action": "power", "power": "nuclear"}):
            with self.assertRaises(ValueError):
                self.f.action(body)

    def test_report_goes_to_helper(self):
        text = self.f.action({"action": "report"})["text"]
        self.assertIn("RackHUD bench report", text)
        self.assertEqual(self.app.priv.calls[-1], ("factory_report", {"text": text}))


class SoakTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "soak.json")

    def tearDown(self):
        self.tmp.cleanup()

    def run_soak(self, bits, temps, volts):
        with mock.patch.object(factory, "throttled", side_effect=lambda: bits.pop(0) if len(bits) > 1 else bits[0]), \
             mock.patch.object(factory, "temperature", side_effect=lambda: temps.pop(0) if len(temps) > 1 else temps[0]), \
             mock.patch.object(factory, "supply_volts", side_effect=lambda: volts.pop(0) if len(volts) > 1 else volts[0]), \
             mock.patch.object(factory.os, "cpu_count", return_value=1):
            s = factory.Soak(self.path, seconds=0.4, sample=0.05)
            s.start()
            for _ in range(200):
                if s.status()["state"] != "running":
                    break
                time.sleep(0.05)
            return s

    def test_pass(self):
        s = self.run_soak([0], [50.0, 61.5, 60.0], [5.1, 4.98, 5.05])
        d = s.status()
        self.assertEqual(d["state"], "passed")
        self.assertEqual((d["max_temp"], d["min_volts"]), (61.5, 4.98))
        self.assertEqual(s.procs, [])

    def test_low_power_during_run_fails(self):
        self.assertIn("voltage", self.run_soak([0, 0x50005, 0x50000], [50.0], [4.6]).status()["reason"])

    def test_old_sticky_bit_does_not_fail(self):
        self.assertEqual(self.run_soak([0x50000], [50.0], [5.1]).status()["state"], "passed")

    def test_restart_is_caught(self):
        with open(self.path, "w") as f:
            json.dump({"state": "running", "started": 1000, "last": 1090, "boot_id": "other"}, f)
        d = factory.Soak(self.path).status()
        self.assertEqual(d["state"], "failed")
        self.assertIn("restarted by itself after about 2 minutes", d["reason"])

    def test_corrupt_state_file(self):
        with open(self.path, "w") as f:
            f.write('{"state": "run')
        self.assertEqual(factory.Soak(self.path).status()["state"], "idle")


if __name__ == "__main__":
    unittest.main()
