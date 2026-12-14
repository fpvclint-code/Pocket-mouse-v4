import io, os, sys, unittest
from contextlib import redirect_stdout
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pocket_mouse as pm


class FakeAX:
    """Loader returning a check function whose answers follow a script."""
    def __init__(self, answers=None, fail=False):
        self.answers = list(answers or [])
        self.fail = fail
        self.prompts = []

    def __call__(self):
        if self.fail:
            raise OSError("framework not found")
        def check(prompt):
            self.prompts.append(prompt)
            return self.answers.pop(0) if self.answers else False
        return check, True


class FakeRunner:
    def __init__(self): self.calls = []
    def __call__(self, cmd, check=False): self.calls.append(cmd)


def run(loader, runner, sleeps):
    out = io.StringIO()
    with redirect_stdout(out):
        res = pm.ensure_accessibility(loader=loader, runner=runner,
                                      sleep=lambda t: sleeps.append(t), platform="darwin")
    return res, out.getvalue()


class TestAccess(unittest.TestCase):
    def test_non_mac_skips(self):
        self.assertTrue(pm.ensure_accessibility(platform="linux"))
        self.assertTrue(pm.macos_accessibility_trusted())  # not darwin -> True

    def test_already_trusted_prompts_once_no_pane(self):
        ax, r, sl = FakeAX([True]), FakeRunner(), []
        res, out = run(ax, r, sl)
        self.assertTrue(res)
        self.assertEqual(ax.prompts, [True])
        self.assertEqual(r.calls, [])

    def test_waits_until_trusted(self):
        ax, r, sl = FakeAX([False, False, False, True]), FakeRunner(), []
        res, out = run(ax, r, sl)
        self.assertTrue(res)
        self.assertEqual(ax.prompts, [True, False, False, False])  # prompt only on first call
        self.assertEqual(sl, [2.0, 2.0, 2.0])
        self.assertEqual(r.calls, [["open", pm.ACCESS_URL]])
        self.assertIn("turn its switch ON", out)
        self.assertIn("Permission granted", out)

    def test_lookup_failure_falls_back_without_blocking(self):
        r, sl = FakeRunner(), []
        res, out = run(FakeAX(fail=True), r, sl)
        self.assertFalse(res)
        self.assertEqual(sl, [])
        self.assertEqual(r.calls, [["open", pm.ACCESS_URL]])
        self.assertIn("Accessibility", out)

    def test_open_failure_is_tolerated(self):
        def bad(cmd, check=False): raise FileNotFoundError("open")
        res, out = run(FakeAX(fail=True), bad, [])
        self.assertFalse(res)

    def test_real_loader_on_linux_fails_gracefully(self):
        # On Linux the macOS frameworks don't exist; must return None, not crash.
        if sys.platform != "darwin":
            self.assertIsNone(pm.macos_accessibility_trusted(loader=pm._load_ax))

    def test_show_and_list_do_not_check(self):
        calls = []
        orig = pm.ensure_accessibility
        pm.ensure_accessibility = lambda *a, **k: calls.append(1) or True
        orig_show, orig_list = pm.run_show, pm.run_list
        pm.run_show = pm.run_list = lambda cfg: None
        try:
            pm.main(["--show"]); pm.main(["--list"])
        finally:
            pm.ensure_accessibility = orig
            pm.run_show, pm.run_list = orig_show, orig_list
        self.assertEqual(calls, [])


class TestConfigRobust(unittest.TestCase):
    def _load(self, text):
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_t.json")
        with open(p, "w") as f: f.write(text)
        try:
            with redirect_stdout(io.StringIO()):
                return pm.load_config(p)
        finally:
            os.remove(p)

    def test_bad_types(self):
        cfg = self._load('{"deadzone": "lots", "cursor_x_axis": null, "update_rate_hz": "abc", "joystick_name_contains": "Pocket"}')
        self.assertEqual(cfg["deadzone"], pm.DEFAULTS["deadzone"])
        self.assertEqual(cfg["cursor_x_axis"], 0)
        self.assertEqual(cfg["joystick_name_contains"], ["Pocket"])
        cfg = self._load('[1,2]')
        self.assertEqual(cfg["expo"], pm.DEFAULTS["expo"])
        cfg = self._load('{"cursor_y_axis": "1"}')
        self.assertEqual(cfg["cursor_y_axis"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
