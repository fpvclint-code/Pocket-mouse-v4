import json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pocket_mouse as pm

HERE = os.path.dirname(os.path.abspath(__file__))


class TestShape(unittest.TestCase):
    def test_deadzone(self):
        self.assertEqual(pm.shape(0.05, 0.08, 0.6), 0.0)
        self.assertEqual(pm.shape(-0.08, 0.08, 0.6), 0.0)
        self.assertEqual(pm.shape(0.0, 0.08, 0.6), 0.0)

    def test_full(self):
        self.assertAlmostEqual(pm.shape(1.0, 0.08, 0.6), 1.0)
        self.assertAlmostEqual(pm.shape(-1.0, 0.08, 0.6), -1.0)
        self.assertAlmostEqual(pm.shape(1.5, 0.08, 0.6), 1.0)  # clamped

    def test_symmetry_and_monotonic(self):
        prev = 0.0
        for i in range(9, 101):
            v = i / 100
            s = pm.shape(v, 0.08, 0.6)
            self.assertGreaterEqual(s, prev)
            self.assertAlmostEqual(pm.shape(-v, 0.08, 0.6), -s)
            prev = s

    def test_expo_softens_middle(self):
        lin = pm.shape(0.3, 0.08, 0.0)
        exp = pm.shape(0.3, 0.08, 0.6)
        self.assertLess(exp, lin)
        self.assertGreater(exp, 0)


class TestVelocity(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(pm.DEFAULTS)

    def test_center_still(self):
        self.assertEqual(pm.cursor_velocity(0, 0, self.cfg), (0.0, 0.0))

    def test_directions(self):
        vx, vy = pm.cursor_velocity(1.0, 0.0, self.cfg)
        self.assertGreater(vx, 0); self.assertEqual(vy, 0.0)
        self.cfg["invert_cursor_y"] = False
        vx, vy = pm.cursor_velocity(0.0, -1.0, self.cfg)  # stick up
        self.assertLess(vy, 0)  # cursor up
        self.cfg["invert_cursor_y"] = True
        self.assertGreater(pm.cursor_velocity(0.0, -1.0, self.cfg)[1], 0)

    def test_speed_cap(self):
        vx, vy = pm.cursor_velocity(1.0, 1.0, self.cfg)   # each axis is capped on its own
        self.assertLessEqual(abs(vx), self.cfg["max_speed_px_per_sec"] + 1e-6)
        self.assertLessEqual(abs(vy), self.cfg["max_speed_px_per_sec"] + 1e-6)


class TestSources(unittest.TestCase):
    def test_parse(self):
        self.assertIsNone(pm.parse_source(None))
        self.assertIsNone(pm.parse_source("none"))
        self.assertEqual(pm.parse_source(2), ("button", 2))
        self.assertEqual(pm.parse_source("2"), ("button", 2))
        self.assertEqual(pm.parse_source("b4"), ("button", 4))
        self.assertEqual(pm.parse_source("a5"), ("axis", 5, 1))
        self.assertEqual(pm.parse_source("a5+"), ("axis", 5, 1))
        self.assertEqual(pm.parse_source("A5-"), ("axis", 5, -1))
        self.assertIsNone(pm.parse_source("junk"))

    def test_active(self):
        axes = [0, 0, -1.0, 0, 0.9, -0.9]
        buttons = [0, 1]
        self.assertTrue(pm.source_active(pm.parse_source(1), axes, buttons, 0.5))
        self.assertFalse(pm.source_active(pm.parse_source(0), axes, buttons, 0.5))
        self.assertFalse(pm.source_active(pm.parse_source(7), axes, buttons, 0.5))  # out of range
        self.assertTrue(pm.source_active(pm.parse_source("a4"), axes, buttons, 0.5))
        self.assertFalse(pm.source_active(pm.parse_source("a4-"), axes, buttons, 0.5))
        self.assertTrue(pm.source_active(pm.parse_source("a5-"), axes, buttons, 0.5))
        self.assertFalse(pm.source_active(pm.parse_source("a2"), axes, buttons, 0.5))
        self.assertFalse(pm.source_active(pm.parse_source("a20"), axes, buttons, 0.5))
        self.assertFalse(pm.source_active(None, axes, buttons, 0.5))


class TestEdge(unittest.TestCase):
    def test_edges(self):
        e = pm.Edge()
        self.assertFalse(e.update(False))
        self.assertTrue(e.update(True))    # press
        self.assertFalse(e.update(True))   # held -> stays pressed (drag)
        self.assertTrue(e.update(False))   # release


class TestPick(unittest.TestCase):
    def test_pick(self):
        pref = ["Pocket", "RadioMaster", "EdgeTX"]
        self.assertIsNone(pm.pick_joystick_index([], pref))
        self.assertEqual(pm.pick_joystick_index(["Xbox", "EdgeTX RadioMaster Pocket"], pref), 1)
        self.assertEqual(pm.pick_joystick_index(["Xbox", "PS5"], pref), 0)


class TestConfig(unittest.TestCase):
    def test_shipped_config(self):
        path = pm.find_config()
        self.assertTrue(os.path.exists(path), path)
        cfg = pm.load_config(path)
        with open(path) as f:
            raw = json.load(f)
        for k in raw:
            if not k.startswith("_"):
                self.assertIn(k, pm.DEFAULTS, k)
        self.assertEqual(pm.parse_source(cfg["left_click"]), ("axis", 2, 1))
        self.assertTrue(cfg["invert_cursor_y"])
        self.assertIsNone(pm.parse_source(cfg["scroll_enable"]))

    def test_missing_and_bad(self):
        self.assertEqual(pm.load_config("/nonexistent/x.json")["deadzone"], pm.DEFAULTS["deadzone"])
        p = os.path.join(HERE, "_bad.json")
        with open(p, "w") as f:
            f.write("{not json")
        try:
            cfg = pm.load_config(p)
            self.assertEqual(cfg["expo"], pm.DEFAULTS["expo"])
        finally:
            os.remove(p)

    def test_clamp(self):
        p = os.path.join(HERE, "_clamp.json")
        with open(p, "w") as f:
            json.dump({"deadzone": 5, "expo": -1}, f)
        try:
            cfg = pm.load_config(p)
            self.assertEqual(cfg["deadzone"], 0.9)
            self.assertEqual(cfg["expo"], 0.0)
        finally:
            os.remove(p)


class TestScroll(unittest.TestCase):
    def test_direction(self):
        cfg = dict(pm.DEFAULTS)
        up = pm.shape(-1.0, 0.15, 0.6)  # stick pushed up
        self.assertGreater(pm.scroll_delta(up, cfg, 0.1), 0)  # positive dy = scroll up


if __name__ == "__main__":
    unittest.main(verbosity=2)
