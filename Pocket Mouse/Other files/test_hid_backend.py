import io, os, sys, unittest
from contextlib import redirect_stdout
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pocket_mouse as pm

# Real reports captured from the radio (19 bytes: 3 button bytes + 8 x uint16 little-endian).
SAMPLE_A = [0, 0, 0, 109, 3, 27, 5, 236, 3, 243, 3, 0, 0, 0, 4, 0, 4, 0, 0]
SAMPLE_B = [0, 0, 0, 109, 3, 8, 5, 236, 3, 243, 3, 0, 0, 0, 4, 0, 4, 0, 0]

# An EdgeTX-style descriptor: Game Pad, 24 one-bit buttons, 8 sixteen-bit axes 0..2047.
EDGETX_DESC = [
    0x05, 0x01, 0x09, 0x05, 0xA1, 0x01,
    0x05, 0x09, 0x19, 0x01, 0x29, 0x18, 0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x18, 0x81, 0x02,
    0x05, 0x01,
    0x09, 0x30, 0x09, 0x31, 0x09, 0x32, 0x09, 0x33, 0x09, 0x34, 0x09, 0x35, 0x09, 0x36, 0x09, 0x37,
    0x16, 0x00, 0x00, 0x26, 0xFF, 0x07, 0x75, 0x10, 0x95, 0x08, 0x81, 0x02,
    0xC0,
]
# The same thing with Report ID 1 (reports are then 20 bytes starting with 1).
EDGETX_DESC_ID = EDGETX_DESC[:6] + [0x85, 0x01] + EDGETX_DESC[6:]

INFO_USAGE5 = {"vendor_id": 0x1209, "product_id": 0x4f54, "product_string": "Radiomaster Pocket Joystick",
               "usage_page": 1, "usage": 5, "path": b"p5"}
INFO_USAGE0 = dict(INFO_USAGE5, usage=0, path=b"p0")
INFO_KEYBOARD = {"vendor_id": 0x05ac, "product_id": 1, "product_string": "Apple Keyboard",
                 "usage_page": 1, "usage": 6, "path": b"kb"}


def make_report(axes, buttons=()):
    """axes in -1..1 (8 of them) and button list -> 19-byte report."""
    bits = 0
    for i, b in enumerate(buttons):
        if b:
            bits |= 1 << i
    out = [bits & 255, (bits >> 8) & 255, (bits >> 16) & 255]
    for v in list(axes)[:8] + [0.0] * (8 - len(axes)):
        raw = int(round((v + 1.0) / 2.0 * 2047))
        out += [raw & 255, raw >> 8]
    return out


class FakeHidDevice:
    def __init__(self, descriptor=None, reports=None, fail_open=False):
        self.queue = list(reports or [])
        self.unplugged = False
        self.fail_open = fail_open
        self.closed = False
        self.nonblocking = None
        if descriptor is not None:
            self.get_report_descriptor = lambda: list(descriptor)

    def open_path(self, path):
        if self.fail_open:
            raise IOError("open failed")

    def set_nonblocking(self, v):
        self.nonblocking = v

    def read(self, n, timeout_ms=0):
        if self.unplugged:
            raise IOError("read error")
        return self.queue.pop(0) if self.queue else []

    def close(self):
        self.closed = True


class _Handle:
    def __init__(self, mod):
        self._mod = mod
        self._dev = None

    def open_path(self, path):
        for info, dev in self._mod.devices:
            if info["path"] == path:
                self._dev = dev
                return dev.open_path(path)
        raise IOError("no such device")

    def __getattr__(self, name):
        dev = self.__dict__.get("_dev")
        if dev is None:
            raise AttributeError(name)
        return getattr(dev, name)


class FakeHidModule:
    def __init__(self):
        self.devices = []

    def add(self, info, dev):
        self.devices.append((info, dev))
        return dev

    def enumerate(self, vid=0, pid=0):
        return [dict(i) for i, d in self.devices
                if not d.unplugged and (not vid or i["vendor_id"] == vid) and (not pid or i["product_id"] == pid)]

    def device(self):
        return _Handle(self)


CFG = dict(pm.DEFAULTS)


def quiet(fn, *a, **k):
    out = io.StringIO()
    with redirect_stdout(out):
        r = fn(*a, **k)
    return r, out.getvalue()


class TestDefaultLayout(unittest.TestCase):
    def test_sample_reports(self):
        lay = pm.default_layout()
        axes, buttons, hats = lay.parse(SAMPLE_A)
        self.assertEqual(len(axes), 8)
        self.assertEqual(len(buttons), 24)
        self.assertEqual(sum(buttons), 0)
        raw = [877, 1307, 1004, 1011, 0, 1024, 1024, 0]
        for a, r in zip(axes, raw):
            self.assertAlmostEqual(a, (r - 1023.5) / 1023.5, places=6)
        self.assertEqual(axes[4], -1.0)
        axes_b, _, _ = lay.parse(SAMPLE_B)
        self.assertAlmostEqual(axes_b[1], (1288 - 1023.5) / 1023.5, places=6)

    def test_button_bits_lsb_first(self):
        rep = list(SAMPLE_A)
        rep[0] = 0b00000101
        rep[2] = 0x80
        _, b, _ = pm.default_layout().parse(rep)
        self.assertEqual([i for i, v in enumerate(b) if v], [0, 2, 23])

    def test_range_and_short_reports(self):
        lay = pm.default_layout()
        axes, _, _ = lay.parse(make_report([1, -1, 0, 0, 0, 0, 0, 0]))
        self.assertEqual(axes[0], 1.0)
        self.assertEqual(axes[1], -1.0)
        self.assertIsNone(lay.parse([0] * 10))


class TestDescriptor(unittest.TestCase):
    def test_edgetx_descriptor(self):
        lay = pm.parse_report_descriptor(EDGETX_DESC)
        self.assertEqual((lay.n_buttons, lay.n_axes, lay.report_id, lay.report_bytes), (24, 8, 0, 19))
        self.assertEqual(lay.source, "report descriptor")
        self.assertEqual(lay.parse(SAMPLE_A), pm.default_layout().parse(SAMPLE_A))

    def test_report_id(self):
        lay = pm.parse_report_descriptor(EDGETX_DESC_ID)
        self.assertEqual((lay.report_id, lay.report_bytes, lay.expected_len()), (1, 19, 20))
        axes, _, _ = lay.parse([1] + SAMPLE_A)
        self.assertAlmostEqual(axes[0], (877 - 1023.5) / 1023.5)
        self.assertIsNone(lay.parse([2] + SAMPLE_A))   # some other report id
        self.assertIsNone(lay.parse(SAMPLE_A))         # id byte missing

    def test_signed_axes_padding_and_hat(self):
        desc = [
            0x05, 0x01, 0x09, 0x04, 0xA1, 0x01,
            0x05, 0x09, 0x19, 0x01, 0x29, 0x04, 0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x04, 0x81, 0x02,
            0x75, 0x04, 0x95, 0x01, 0x81, 0x03,               # 4 bits constant padding
            0x05, 0x01, 0x09, 0x30, 0x09, 0x31,
            0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x02, 0x81, 0x02,   # two signed 8-bit axes
            0x09, 0x39, 0x15, 0x00, 0x25, 0x07, 0x75, 0x08, 0x95, 0x01, 0x81, 0x42,   # hat
            0xC0,
        ]
        lay = pm.parse_report_descriptor(desc)
        self.assertEqual((lay.n_buttons, lay.n_axes, len(lay.hats), lay.report_bytes), (4, 2, 1, 4))
        axes, buttons, hats = lay.parse([0b00001010, 127, 0x81, 2])   # buttons 1 and 3, +1.0, -1.0, hat east
        self.assertEqual(buttons, [0, 1, 0, 1])
        self.assertAlmostEqual(axes[0], 1.0)
        self.assertAlmostEqual(axes[1], -1.0)
        self.assertEqual(hats, [(1, 0)])

    def test_garbage_descriptor(self):
        self.assertIsNone(pm.parse_report_descriptor([]))
        self.assertIsNone(pm.parse_report_descriptor([0x05]))
        self.assertIsNone(pm.parse_report_descriptor(None))
        self.assertIsNone(pm.parse_report_descriptor([0x05, 0x0C, 0x09, 0x01, 0xA1, 0x01, 0xC0]))


class TestSelection(unittest.TestCase):
    def test_order_prefers_usage5_then_other_page1(self):
        mod = FakeHidModule()
        for info in (INFO_KEYBOARD, INFO_USAGE0, INFO_USAGE5):
            mod.add(info, FakeHidDevice())
        c = pm.hid_candidates(mod, CFG)
        self.assertEqual([d["usage"] for d in c], [5, 0])

    def test_name_match_without_vid_and_fallback_gamepad(self):
        mod = FakeHidModule()
        mod.add(dict(INFO_USAGE5, vendor_id=0x1111, product_string="EdgeTX Something"), FakeHidDevice())
        self.assertEqual(len(pm.hid_candidates(mod, CFG)), 1)
        mod2 = FakeHidModule()
        mod2.add(INFO_KEYBOARD, FakeHidDevice())
        self.assertEqual(pm.hid_candidates(mod2, CFG), [])
        mod2.add({"vendor_id": 2, "product_id": 2, "product_string": "Xbox Pad", "usage_page": 1,
                  "usage": 5, "path": b"x"}, FakeHidDevice())
        self.assertEqual(pm.hid_candidates(mod2, CFG)[0]["product_string"], "Xbox Pad")

    def test_tries_each_until_one_yields_reports(self):
        mod = FakeHidModule()
        silent = mod.add(INFO_USAGE5, FakeHidDevice())                         # usage 5 sends nothing
        mod.add(INFO_USAGE0, FakeHidDevice(reports=[SAMPLE_A, SAMPLE_B]))
        rep = []
        inp = pm.open_hid_input(mod, CFG, rep, probe_s=0.05)
        self.assertIsNotNone(inp)
        self.assertEqual(inp.info["usage"], 0)
        self.assertTrue(silent.closed)
        self.assertTrue(any("no reports" in m for _b, m in rep))

    def test_open_failure_and_no_device(self):
        mod = FakeHidModule()
        rep = []
        self.assertIsNone(pm.open_hid_input(mod, CFG, rep, probe_s=0.01))
        self.assertIn("no radio found", rep[0][1])
        mod.add(INFO_USAGE5, FakeHidDevice(fail_open=True))
        rep = []
        self.assertIsNone(pm.open_hid_input(mod, CFG, rep, probe_s=0.01))
        self.assertIn("could not open", rep[0][1])

    def test_layout_choice(self):
        mod = FakeHidModule()
        mod.add(INFO_USAGE5, FakeHidDevice(descriptor=EDGETX_DESC, reports=[SAMPLE_A]))
        inp = pm.open_hid_input(mod, CFG, [], probe_s=0.05)
        self.assertEqual(inp.layout.source, "report descriptor")
        self.assertIn("report descriptor", inp.describe())
        mod = FakeHidModule()
        mod.add(INFO_USAGE5, FakeHidDevice(reports=[SAMPLE_A]))   # no get_report_descriptor at all
        inp = pm.open_hid_input(mod, CFG, [], probe_s=0.05)
        self.assertEqual(inp.layout.source, "built-in layout")

    def test_descriptor_that_does_not_match_falls_back(self):
        mod = FakeHidModule()
        mod.add(INFO_USAGE5, FakeHidDevice(descriptor=EDGETX_DESC_ID, reports=[SAMPLE_A]))  # says id 1, radio sends 19
        inp = pm.open_hid_input(mod, CFG, [], probe_s=0.05)
        self.assertEqual(inp.layout.source, "built-in layout")
        self.assertAlmostEqual(inp.state[0][0], (877 - 1023.5) / 1023.5)

    def test_unusable_reports(self):
        mod = FakeHidModule()
        mod.add(INFO_USAGE5, FakeHidDevice(reports=[[1, 2, 3]]))
        rep = []
        self.assertIsNone(pm.open_hid_input(mod, CFG, rep, probe_s=0.05))
        self.assertIn("don't understand", rep[0][1])


class TestHidInput(unittest.TestCase):
    def make(self, reports=None, clock=None):
        mod = FakeHidModule()
        dev = mod.add(INFO_USAGE5, FakeHidDevice(descriptor=EDGETX_DESC, reports=reports or [SAMPLE_A]))
        inp = pm.open_hid_input(mod, CFG, [], probe_s=0.05)
        if clock:
            inp.clock = clock
        return mod, dev, inp

    def test_drains_and_uses_latest(self):
        mod, dev, inp = self.make()
        dev.queue.extend([make_report([0.1] * 8) for _ in range(50)] + [make_report([0.9, -0.9, 0, 0, 0, 0, 0, 0], [1])])
        axes, buttons, _ = inp.poll()
        self.assertEqual(dev.queue, [])
        self.assertAlmostEqual(axes[0], 0.9, places=2)
        self.assertAlmostEqual(axes[1], -0.9, places=2)
        self.assertEqual(buttons[0], 1)
        # nothing new -> keeps the last state
        axes2, _, _ = inp.poll()
        self.assertEqual(axes2, axes)

    def test_unplug_raises(self):
        mod, dev, inp = self.make()
        dev.unplugged = True
        with self.assertRaises(pm.InputLost):
            inp.poll()

    def test_silent_and_gone_raises_but_silent_and_present_does_not(self):
        t = {"now": 0.0}
        mod, dev, inp = self.make(clock=lambda: t["now"])
        inp.last_report = inp._last_check = 0.0
        t["now"] = 10.0
        inp.poll()                       # still listed -> fine
        mod.devices[0][1].unplugged = True
        dev.read = lambda n, timeout_ms=0: []   # reads quietly return nothing, but it's no longer listed
        t["now"] = 20.0
        with self.assertRaises(pm.InputLost):
            inp.poll()

    def test_20_byte_reports_with_constant_first_byte(self):
        mod = FakeHidModule()
        dev = mod.add(INFO_USAGE5, FakeHidDevice(reports=[[7] + SAMPLE_A]))
        inp = pm.open_hid_input(mod, CFG, [], probe_s=0.05)
        self.assertAlmostEqual(inp.state[0][0], (877 - 1023.5) / 1023.5)
        dev.queue.append([7] + make_report([1.0] + [0] * 7))
        dev.queue.append([9] + make_report([-1.0] + [0] * 7))   # first byte changed -> ignored
        self.assertEqual(inp.poll()[0][0], 1.0)


class TestOpenInput(unittest.TestCase):
    def setUp(self):
        self._hid, self._py = pm._get_hid, pm.open_pygame_input
        self.py_called = 0

        def fake_py(cfg, report):
            self.py_called += 1
            report.append(("pygame", "stub: nothing"))
            return None
        pm.open_pygame_input = fake_py

    def tearDown(self):
        pm._get_hid, pm.open_pygame_input = self._hid, self._py

    def test_hid_first_no_pygame(self):
        mod = FakeHidModule()
        mod.add(INFO_USAGE5, FakeHidDevice(reports=[SAMPLE_A]))
        pm._get_hid = lambda: mod
        inp, out = quiet(pm.open_input, CFG)
        self.assertEqual(inp.backend, "direct HID")
        self.assertEqual(self.py_called, 0)
        self.assertIn("Backend in use: direct HID", out)

    def test_falls_back_when_hid_missing(self):
        pm._get_hid = lambda: None
        rep = []
        inp, _ = quiet(pm.open_input, CFG, report=rep)
        self.assertIsNone(inp)
        self.assertEqual(self.py_called, 1)
        self.assertIn("not installed", rep[0][1])

    def test_falls_back_when_no_device_or_hid_errors(self):
        pm._get_hid = lambda: FakeHidModule()
        inp, _ = quiet(pm.open_input, CFG)
        self.assertEqual(self.py_called, 1)

        class Boom:
            def enumerate(self, *a): raise RuntimeError("boom")
            def device(self): pass
        pm._get_hid = lambda: Boom()
        rep = []
        quiet(pm.open_input, CFG, report=rep)
        self.assertEqual(self.py_called, 2)

    def test_pygame_result_is_returned(self):
        sentinel = type("S", (), {"backend": "pygame", "describe": lambda self: "pg"})()
        pm.open_pygame_input = lambda cfg, report: sentinel
        pm._get_hid = lambda: None
        inp, out = quiet(pm.open_input, CFG)
        self.assertIs(inp, sentinel)
        self.assertIn("Backend in use: pygame", out)


class TestReconnect(unittest.TestCase):
    def test_wait_for_input_until_plugged_in(self):
        mod = FakeHidModule()
        pm._get_hid = lambda: mod
        orig_py, orig_sleep = pm.open_pygame_input, pm.time.sleep
        pm.open_pygame_input = lambda cfg, report: None
        n = {"sleeps": 0}

        def fake_sleep(t):
            n["sleeps"] += 1
            if n["sleeps"] == 3:
                mod.add(INFO_USAGE5, FakeHidDevice(reports=[SAMPLE_A]))
        pm.time.sleep = fake_sleep
        try:
            inp, out = quiet(pm.wait_for_input, CFG, diagnose=lambda cfg, tried: "DIAG")
        finally:
            pm.time.sleep = orig_sleep
            pm.open_pygame_input = orig_py
        self.assertEqual(inp.backend, "direct HID")
        self.assertIn("Waiting for the radio", out)
        self.assertGreaterEqual(n["sleeps"], 3)

    def test_unplug_then_replug_with_new_device(self):
        mod = FakeHidModule()
        old = mod.add(INFO_USAGE5, FakeHidDevice(reports=[SAMPLE_A]))
        pm._get_hid = lambda: mod
        orig_py = pm.open_pygame_input
        pm.open_pygame_input = lambda cfg, report: None
        try:
            inp, _ = quiet(pm.open_input, CFG)
            old.unplugged = True
            with self.assertRaises(pm.InputLost):
                inp.poll()
            inp.close()
            self.assertTrue(old.closed)
            self.assertIsNone(quiet(pm.open_input, CFG)[0])      # nothing plugged in
            mod.add(dict(INFO_USAGE5, path=b"new"), FakeHidDevice(reports=[SAMPLE_B]))
            inp2, _ = quiet(pm.open_input, CFG)
            self.assertEqual(inp2.info["path"], b"new")
            self.assertAlmostEqual(inp2.poll()[0][1], (1288 - 1023.5) / 1023.5)
        finally:
            pm.open_pygame_input = orig_py


class TestUi(unittest.TestCase):
    def test_version(self):
        self.assertTrue(pm.VERSION.startswith("Pocket Mouse v5"))

    def test_list_prints_backend(self):
        mod = FakeHidModule()
        mod.add(INFO_USAGE0, FakeHidDevice())
        mod.add(INFO_USAGE5, FakeHidDevice(reports=[SAMPLE_A]))
        pm._get_hid = lambda: mod
        _, out = quiet(pm.run_list, CFG)
        self.assertIn("Backend in use: direct HID", out)
        self.assertIn("24 buttons", out)
        self.assertIn("<- in use", out)

    def test_list_when_nothing(self):
        pm._get_hid = lambda: FakeHidModule()
        orig = pm.open_pygame_input
        pm.open_pygame_input = lambda cfg, report: report.append(("pygame", "no joystick seen")) or None
        try:
            _, out = quiet(pm.run_list, CFG)
        finally:
            pm.open_pygame_input = orig
        self.assertIn("No joysticks found", out)
        self.assertIn("direct HID", out)
        self.assertIn("pygame", out)

    def test_show_prints_backend_and_values(self):
        mod = FakeHidModule()
        mod.add(INFO_USAGE5, FakeHidDevice(reports=[make_report([0.5, 0, 0, 0, 0, 0, 0, 0], [0, 1])]))
        pm._get_hid = lambda: mod
        orig_sleep = pm.time.sleep

        def stop(_t):
            raise KeyboardInterrupt
        pm.time.sleep = stop
        try:
            _, out = quiet(pm.run_show, CFG)
        finally:
            pm.time.sleep = orig_sleep
        self.assertIn("Backend in use: direct HID", out)
        self.assertIn("[direct HID] AXES", out)
        self.assertIn("BUTTONS PRESSED: 1", out)

    def test_diagnose_lists_backends(self):
        tried = [("direct HID (hidapi)", "not installed or not usable"), ("pygame", "no joystick seen")]
        txt = pm.diagnose_no_joystick(CFG, tried, platform="linux")
        self.assertIn("direct HID (hidapi): not installed", txt)
        self.assertIn("pygame: no joystick seen", txt)

        class H:
            def check_access(self): return 0
            def list_devices(self): return [dict(name="Radiomaster Pocket Joystick", vendor_id=0x1209,
                                                 product_id=0x4f54, usage_page=1, usage=5)]
        txt = pm.diagnose_no_joystick(CFG, tried, hid_factory=lambda: H(), platform="darwin")
        self.assertIn("Ways of reading the radio that were tried", txt)
        self.assertTrue("Start Pocket Mouse" in txt or "setup.command" in txt)   # hidapi missing hint

    def test_scripts_install_and_require_hidapi(self):
        here = os.path.dirname(os.path.abspath(__file__))
        top = os.path.dirname(here)
        def read(path):
            with open(path) as f:
                return f.read()
        if os.path.exists(os.path.join(top, "Start Pocket Mouse.command")):
            start = read(os.path.join(top, "Start Pocket Mouse.command"))
            self.assertIn("hidapi", start)
            self.assertIn("--check-input", start)
            self.assertIn("--check-accessibility", start)
            self.assertIn("--upgrade pip", start)
            self.assertLess(start.index("--upgrade pip"), start.index('pip install "pygame'))
            self.assertIn("xattr -dr com.apple.quarantine", start)
            self.assertIn("--show", read(os.path.join(top, "Test My Radio.command")))
        else:
            self.assertIn("hidapi", read(os.path.join(here, "setup.command")))
            self.assertIn("import pygame, pynput, hid", read(os.path.join(here, "run.command")))


class TestCenter(unittest.TestCase):
    def test_apply_center(self):
        self.assertEqual(pm.apply_center(0.3, 0.0), 0.3)
        self.assertAlmostEqual(pm.apply_center(0.3, 0.3), 0.0)
        self.assertAlmostEqual(pm.apply_center(1.0, 0.3), 1.0)
        self.assertAlmostEqual(pm.apply_center(-1.0, 0.3), -1.0)
        self.assertAlmostEqual(pm.apply_center(-1.0, -0.14), -1.0)
        self.assertAlmostEqual(pm.apply_center(1.0, -0.14), 1.0)

    def _inp(self, seq):
        class I:
            def __init__(s): s.i = 0
            def poll(s):
                a = seq[s.i % len(seq)]; s.i += 1
                return a, [], []
        return I()

    def test_capture_center_removes_drift(self):
        t = {"n": 0.0}
        def clock():
            t["n"] += 0.1
            return t["n"]
        centers = pm.capture_center(self._inp([[-0.143, 0.277, 0, 0]]), CFG, clock=clock,
                                    sleep=lambda s: None, say=lambda *_: None)
        self.assertAlmostEqual(centers[0], -0.143)
        self.assertAlmostEqual(centers[1], 0.277)
        vx, vy = pm.cursor_velocity(pm.apply_center(-0.143, centers[0]), pm.apply_center(0.277, centers[1]), CFG)
        self.assertEqual((vx, vy), (0.0, 0.0))
        # without centring the sample would drift
        vx, vy = pm.cursor_velocity(-0.143, 0.277, CFG)
        self.assertNotEqual((vx, vy), (0.0, 0.0))

    def test_capture_ignores_moving_or_far_sticks(self):
        t = {"n": 0.0}
        def clock():
            t["n"] += 0.1
            return t["n"]
        c = pm.capture_center(self._inp([[0.6, 0.0], [-0.6, 0.0]]), CFG, clock=clock, sleep=lambda s: None, say=lambda *_: None)
        self.assertEqual(c[0], 0.0)      # moving
        c = pm.capture_center(self._inp([[0.9, 0.0]]), CFG, clock=clock, sleep=lambda s: None, say=lambda *_: None)
        self.assertEqual(c[0], 0.0)      # too far from centre to be "at rest"

    def test_config_flag(self):
        self.assertTrue(pm.DEFAULTS["auto_center"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
