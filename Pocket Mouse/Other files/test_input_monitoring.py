import io, os, sys, unittest
from contextlib import redirect_stdout
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pocket_mouse as pm


class FakeHID:
    def __init__(self, statuses=(2,), devices=None, fail=False, list_fail=False):
        self.statuses = list(statuses)
        self.devices = devices
        self.fail = fail
        self.list_fail = list_fail
        self.requests = 0
        self.last = self.statuses[0] if self.statuses else 2

    def __call__(self):
        if self.fail:
            raise OSError("no IOKit")
        return self

    def check_access(self):
        if self.statuses:
            self.last = self.statuses.pop(0)
        return self.last

    def request_access(self):
        self.requests += 1
        return False

    def list_devices(self):
        if self.list_fail or self.devices is None:
            raise OSError("cannot list")
        return self.devices


class Runner:
    def __init__(self): self.calls = []
    def __call__(self, cmd, check=False): self.calls.append(cmd)


RADIO = {"name": "Radiomaster Pocket Joystick", "vendor_id": 0x1209, "product_id": 0x4f54,
         "usage_page": 1, "usage": 5}
KB = {"name": "Apple Keyboard", "vendor_id": 0x05ac, "product_id": 1, "usage_page": 1, "usage": 6}


def quiet(fn, *a, **k):
    out = io.StringIO()
    with redirect_stdout(out):
        r = fn(*a, **k)
    return r, out.getvalue()


class TestInput(unittest.TestCase):
    def test_non_mac(self):
        self.assertIsNone(pm.ensure_input_monitoring(platform="linux"))

    def test_granted(self):
        h = FakeHID([0]); r = Runner()
        res, out = quiet(pm.ensure_input_monitoring, hid_factory=h, runner=r, platform="darwin")
        self.assertTrue(res); self.assertEqual(h.requests, 0); self.assertEqual(r.calls, [])

    def test_unknown_requests_and_tells_restart(self):
        h = FakeHID([2]); r = Runner(); sl = []
        res, out = quiet(pm.ensure_input_monitoring, hid_factory=h, runner=r, sleep=sl.append,
                         polls=3, platform="darwin")
        self.assertFalse(res)
        self.assertEqual(h.requests, 1)
        self.assertEqual(r.calls, [["open", pm.INPUT_URL]])
        self.assertEqual(sl, [2.0] * 3)
        self.assertIn("Command-Q", out)
        self.assertIn("Input Monitoring", out)

    def test_denied_then_granted_during_poll(self):
        h = FakeHID([1, 1, 0]); r = Runner()
        res, out = quiet(pm.ensure_input_monitoring, hid_factory=h, runner=r, sleep=lambda t: None,
                         polls=5, platform="darwin")
        self.assertTrue(res)
        self.assertIn("Command-Q", out)

    def test_check_fails_gracefully(self):
        res, out = quiet(pm.ensure_input_monitoring, hid_factory=FakeHID(fail=True), runner=Runner(),
                         platform="darwin")
        self.assertIsNone(res)

    def test_real_machid_on_linux(self):
        if sys.platform != "darwin":
            self.assertIsNone(pm.input_monitoring_status(hid_factory=pm.MacHID))


class TestDiagnose(unittest.TestCase):
    def test_radio_visible_permission_missing(self):
        h = FakeHID([2], devices=[KB, RADIO])
        txt = pm.diagnose_no_joystick({}, hid_factory=h, platform="darwin")
        self.assertIn("Radiomaster Pocket Joystick", txt)
        self.assertIn("0x1209", txt)
        self.assertIn("IS plugged in", txt)
        self.assertIn("Input Monitoring", txt)
        self.assertIn("Command-Q", txt)

    def test_radio_not_visible(self):
        h = FakeHID([0], devices=[KB])
        txt = pm.diagnose_no_joystick({}, hid_factory=h, platform="darwin")
        self.assertIn("No RadioMaster", txt)
        self.assertIn("USB Joystick (HID)", txt)

    def test_vid_match_without_name(self):
        d = dict(RADIO, name=None)
        self.assertEqual(pm.find_radio_devices([KB, d]), [d])

    def test_list_fails(self):
        txt = pm.diagnose_no_joystick({}, hid_factory=FakeHID([2], list_fail=True), platform="darwin")
        self.assertIn("Couldn't look", txt)

    def test_iokit_unavailable(self):
        txt = pm.diagnose_no_joystick({}, hid_factory=FakeHID(fail=True), platform="darwin")
        self.assertIn("Why no joystick", txt)

    def test_wait_prints_diagnostic_after_3s(self):
        t = {"now": 0.0}
        printed = []
        calls = {"n": 0}

        def fake_sleep(_):
            t["now"] += 1.0
            calls["n"] += 1
            if calls["n"] > 40:
                raise KeyboardInterrupt
        orig = pm.time.sleep
        pm.time.sleep = fake_sleep
        try:
            with redirect_stdout(io.StringIO()):
                try:
                    pm.wait_for_input(dict(pm.DEFAULTS),
                                      diagnose=lambda cfg, tried: printed.append((t["now"], tried)) or "diag",
                                      clock=lambda: t["now"],
                                      opener=lambda cfg, report=None: report.append(("x", "y")))
                except KeyboardInterrupt:
                    pass
        finally:
            pm.time.sleep = orig
        self.assertTrue(printed)
        self.assertGreaterEqual(printed[0][0], 3.0)
        self.assertEqual(printed[0][1], [("x", "y")])
        self.assertEqual(len(printed), 2)  # at ~3s and ~33s within 40s


class TestMain(unittest.TestCase):
    def test_version_and_checks(self):
        seen = []
        oi, oa = pm.ensure_input_monitoring, pm.ensure_accessibility
        pm.ensure_input_monitoring = lambda *a, **k: seen.append("input")
        pm.ensure_accessibility = lambda *a, **k: seen.append("access")
        ol, os_ = pm.run_list, pm.run_show
        pm.run_list = pm.run_show = lambda cfg: None
        try:
            _, out = quiet(pm.main, ["--version"])
            self.assertIn("Pocket Mouse v4", out); self.assertEqual(seen, [])
            quiet(pm.main, ["--check-input"]); self.assertEqual(seen, ["input"]); seen.clear()
            quiet(pm.main, ["--list"]); self.assertEqual(seen, ["input"]); seen.clear()
            quiet(pm.main, ["--show"]); self.assertEqual(seen, ["input"]); seen.clear()
        finally:
            pm.ensure_input_monitoring, pm.ensure_accessibility = oi, oa
            pm.run_list, pm.run_show = ol, os_


if __name__ == "__main__":
    unittest.main(verbosity=2)
