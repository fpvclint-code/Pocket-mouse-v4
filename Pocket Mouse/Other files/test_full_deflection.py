"""Full-deflection tests: the stick pushed to its ends (0 / 2047 / a little beyond) must give smooth,
monotonic cursor speed, with no jumps or dead spots, and the pointer must never be sent off the screen."""
import os, sys, unittest
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pocket_mouse as pm
import test_loop_sim as sim

CFG = dict(pm.DEFAULTS)
SHIPPED = pm.load_config(pm.find_config())
RECT = [(0.0, 0.0, 1919.0, 1079.0)]


def report(raw_axes, buttons=0):
    """19-byte EdgeTX Classic report: 3 button bytes + 8 x uint16 little-endian."""
    raw = list(raw_axes) + [1024] * (8 - len(raw_axes))
    b = list(buttons.to_bytes(3, "little"))
    for v in raw:
        b += [v & 0xFF, (v >> 8) & 0xFF]
    return b


class TestRawExtremes(unittest.TestCase):
    def setUp(self):
        self.lay = pm.default_layout()

    def axis0(self, raw):
        return self.lay.parse(report([raw]))[0][0]

    def test_ends_are_exactly_full(self):
        self.assertEqual(self.axis0(0), -1.0)
        self.assertEqual(self.axis0(2047), 1.0)
        self.assertAlmostEqual(self.axis0(1024), 0.5 / 1023.5)

    def test_slightly_out_of_range_clamps_not_wraps(self):
        for raw in (2048, 2049, 2100, 2300, 2500):
            self.assertEqual(self.axis0(raw), 1.0, raw)

    def test_every_value_is_monotonic(self):
        prev = -2.0
        for raw in range(0, 2048):
            v = self.axis0(raw)
            self.assertGreater(v, prev)
            self.assertTrue(-1.0 <= v <= 1.0)
            prev = v

    def test_all_axes_independent_at_extremes(self):
        raws = [0, 2047, 0, 2047, 2047, 0, 2047, 0]
        axes = self.lay.parse(report(raws))[0]
        self.assertEqual(axes, [-1.0, 1.0, -1.0, 1.0, 1.0, -1.0, 1.0, -1.0])

    def test_buttons_do_not_leak_into_axes(self):
        axes, buttons, _ = self.lay.parse(report([2047] * 8, buttons=0xFFFFFF))
        self.assertEqual(buttons, [1] * 24)
        self.assertEqual(axes, [1.0] * 8)

    def test_packed_11_bit_layout_across_byte_boundaries(self):
        lay = pm.ReportLayout(0, 14, [(i, 1) for i in range(24)] if False else [],
                              [(11 * i, 11, False, 0, 2047) for i in range(8)], [], "test")
        for vals in ([0, 2047] * 4, [2047, 0] * 4, [1, 2046, 1023, 1024, 0, 2047, 5, 2042],
                     [0] * 8, [2047] * 8):
            num = 0
            for i, v in enumerate(vals):
                num |= v << (11 * i)
            data = num.to_bytes(14, "little")
            got = lay.parse(list(data))[0]
            want = [max(-1.0, min(1.0, (v - 1023.5) / 1023.5)) for v in vals]
            for g, w in zip(got, want):
                self.assertAlmostEqual(g, w)

    def test_signed_axis_wrap(self):
        lay = pm.ReportLayout(0, 2, [], [(0, 16, True, -2048, 2047)], [], "test")
        self.assertEqual(lay.parse([0xFF, 0x07])[0][0], 1.0)           # +2047
        self.assertEqual(lay.parse([0x00, 0xF8])[0][0], -1.0)          # -2048
        self.assertAlmostEqual(lay.parse([0xFF, 0xFF])[0][0], -1 / 2047.5 * 1.0, places=3)  # -1


class _Dev:
    def __init__(self):
        self.queue = []
    def read(self, n, timeout_ms=0):
        return self.queue.pop(0) if self.queue else []
    def close(self):
        pass


class TestGlitchReports(unittest.TestCase):
    def make(self):
        dev = _Dev()
        inp = pm.HidInput(None, dev, {}, pm.default_layout(), report([1024]))
        return inp, dev

    def test_single_wild_value_is_ignored(self):
        inp, dev = self.make()
        dev.queue.append(report([1100]))
        self.assertAlmostEqual(inp.poll()[0][0], (1100 - 1023.5) / 1023.5)
        dev.queue.append(report([0xFFFF]))      # glitch
        self.assertAlmostEqual(inp.poll()[0][0], (1100 - 1023.5) / 1023.5)
        dev.queue.append(report([2047]))
        self.assertEqual(inp.poll()[0][0], 1.0)

    def test_slightly_out_of_range_is_clamped_not_dropped(self):
        inp, dev = self.make()
        dev.queue.append(report([2300]))
        self.assertEqual(inp.poll()[0][0], 1.0)

    def test_persistent_wide_range_is_trusted_and_clamped(self):
        inp, dev = self.make()
        for _ in range(6):
            dev.queue.append(report([4000]))
            st = inp.poll()
        self.assertEqual(st[0][0], 1.0)


class TestSpeedCurve(unittest.TestCase):
    def sweep(self, cfg, centre, n=2000):
        """Speed of the pointer (signed, x axis) as the raw stick goes from one end to the other."""
        out = []
        for i in range(n + 1):
            raw = -1.0 + 2.0 * i / n
            x = pm.apply_center(raw, centre)
            out.append(pm.cursor_velocity(x, 0.0, cfg)[0])
        return out

    def test_shape_is_monotonic_smooth_and_full_at_end(self):
        for dz in (0.0, 0.08, 0.3):
            for expo in (0.0, 0.6, 1.0):
                prev, prev_v = -1.0, None
                for i in range(0, 1001):
                    s = pm.shape(i / 1000.0, dz, expo)
                    self.assertGreaterEqual(s, prev - 1e-12)
                    if prev_v is not None:
                        self.assertLess(s - prev_v, 0.01, (dz, expo, i))     # no jump
                    prev, prev_v = s, s
                self.assertAlmostEqual(pm.shape(1.0, dz, expo), 1.0)
                self.assertAlmostEqual(pm.shape(1 - pm.END_ZONE, dz, expo), 1.0)

    def test_full_stick_is_fastest_for_every_resting_position(self):
        for cfg in (CFG, SHIPPED):
            top = float(cfg["max_speed_px_per_sec"])
            for centre in (-0.2, -0.1, -0.02, 0.0, 0.02, 0.1, 0.2):
                v = self.sweep(cfg, centre)
                sgn = -1.0 if cfg.get("invert_cursor_x") else 1.0
                v = [sgn * a for a in v]
                self.assertAlmostEqual(v[-1], top, msg=(centre,))
                self.assertAlmostEqual(v[0], -top, msg=(centre,))
                self.assertLessEqual(max(abs(a) for a in v), top + 1e-6)
                for a, b in zip(v, v[1:]):
                    self.assertGreaterEqual(b, a - 1e-9, (centre,))                 # monotonic, no reversal
                    self.assertLess(b - a, top * 0.01, (centre,))                   # no jump (<1% of top per 0.1% stick)
                # no dead spot: once past the deadzone, speed keeps changing right up to the end zone
                for i, (p, q) in enumerate(zip(v, v[1:])):
                    if p > 0 and q < top - 1e-9:
                        self.assertGreater(q, p, (centre, i))
                    if q < 0 and p > -top + 1e-9:
                        self.assertGreater(q, p, (centre, i))

    def test_one_axis_never_slows_when_the_other_is_pushed(self):
        # pushing y to the end then adding x must not reduce y speed (that felt like sticking)
        for y in (0.5, 0.9, 1.0):
            prev = None
            for i in range(0, 101):
                vx, vy = pm.cursor_velocity(i / 100.0, y, CFG)
                if prev is not None:
                    self.assertGreaterEqual(abs(vy), abs(prev) - 1e-9)
                    self.assertGreaterEqual(vx, 0)
                prev = vy
        vx, vy = pm.cursor_velocity(1.0, 1.0, CFG)
        self.assertAlmostEqual(abs(vx), CFG["max_speed_px_per_sec"])
        self.assertAlmostEqual(abs(vy), CFG["max_speed_px_per_sec"])

    def test_inverted_y_still_full_at_both_ends(self):
        cfg = dict(SHIPPED)
        self.assertTrue(cfg["invert_cursor_y"])
        top = cfg["max_speed_px_per_sec"]
        self.assertAlmostEqual(pm.cursor_velocity(0.0, -1.0, cfg)[1], top)
        self.assertAlmostEqual(pm.cursor_velocity(0.0, 1.0, cfg)[1], -top)

    def test_apply_center_asymmetric_span_reaches_both_ends(self):
        for c in (-0.25, -0.1, 0.1, 0.25):
            self.assertAlmostEqual(pm.apply_center(1.0, c), 1.0)
            self.assertAlmostEqual(pm.apply_center(-1.0, c), -1.0)
            self.assertAlmostEqual(pm.apply_center(c, c), 0.0)
            prev = -2.0
            for i in range(-1000, 1001):
                v = pm.apply_center(i / 1000.0, c)
                self.assertGreaterEqual(v, prev)
                prev = v

    def test_far_off_centre_is_not_used(self):
        class Inp:
            def poll(self_):
                return [0.3 + 0.0 * 1, 0.0], [], []
        clock = iter(x * 0.1 for x in range(100))
        c = pm.capture_center(Inp(), CFG, clock=lambda: next(clock), sleep=lambda s: None, say=lambda *_: None)
        self.assertAlmostEqual(c[0], 0.3)
        class Inp2:
            def poll(self_):
                return [0.4, 0.0], [], []
        clock = iter(x * 0.1 for x in range(100))
        c = pm.capture_center(Inp2(), CFG, clock=lambda: next(clock), sleep=lambda s: None, say=lambda *_: None)
        self.assertEqual(c[0], 0.0)


class PosMouse:
    """Mouse that remembers where it is, and rejects anything off the screen like a real display would."""
    def __init__(self, x=960.0, y=540.0, rects=RECT):
        self._pos = (x, y)
        self.rects = rects
        self.sets = []
        self.log = []
    @property
    def position(self):
        return self._pos
    @position.setter
    def position(self, p):
        self.sets.append(tuple(p))
        self._pos = tuple(p)
        self.log.append(("pos",) + tuple(p))
    def move(self, dx, dy):
        self.log.append(("move", dx, dy))
    def press(self, b): self.log.append(("press", b))
    def release(self, b): self.log.append(("release", b))
    def scroll(self, dx, dy): self.log.append(("scroll", dy))


def inside(p, rects):
    return any(r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3] for r in rects)


class TestCursorMover(unittest.TestCase):
    def test_never_leaves_the_screen_and_stays_pinned_at_edge(self):
        m = PosMouse(100.0, 5.0)
        mv = pm.CursorMover(m, rects_fn=lambda: RECT)
        for _ in range(200):
            mv.move(-13, -13)                       # hold stick up-left at full speed
        self.assertTrue(all(inside(p, RECT) for p in m.sets), m.sets[-3:])
        self.assertEqual(m.position, (0.0, 0.0))
        self.assertEqual(mv.move(-13, -13), (0.0, 0.0))     # nothing sent once pinned
        n = len(m.sets)
        mv.move(-13, -13)
        self.assertEqual(len(m.sets), n)

    def test_leaves_the_edge_immediately(self):
        m = PosMouse(1919.0, 1079.0)
        mv = pm.CursorMover(m, rects_fn=lambda: RECT)
        for _ in range(50):
            mv.move(13, 13)
        self.assertEqual(mv.move(-7, -5), (-7.0, -5.0))
        self.assertEqual(m.position, (1912.0, 1074.0))

    def test_partial_move_to_edge_is_trimmed(self):
        m = PosMouse(3.0, 500.0)
        mv = pm.CursorMover(m, rects_fn=lambda: RECT)
        self.assertEqual(mv.move(-13, 4), (-3.0, 4.0))
        self.assertEqual(m.position, (0.0, 504.0))

    def test_ignores_wrong_readback_at_the_edge(self):
        class Flaky(PosMouse):
            @property
            def position(self):
                x, y = self._pos
                return (x + 1.0 if x >= 1919 else x, y - 1.0 if y <= 0 else y)   # the OS reads back off by a pixel
            @position.setter
            def position(self, p):
                PosMouse.position.fset(self, p)
        m = Flaky(1900.0, 20.0)
        mv = pm.CursorMover(m, rects_fn=lambda: RECT)
        for _ in range(100):
            mv.move(13, -13)
        self.assertTrue(all(inside(p, RECT) for p in m.sets))
        self.assertEqual(m._pos, (1919.0, 0.0))
        mv.move(-10, 10)
        self.assertEqual(m._pos, (1909.0, 10.0))

    def test_follows_a_real_mouse_that_moved_the_pointer(self):
        m = PosMouse(500.0, 500.0)
        mv = pm.CursorMover(m, rects_fn=lambda: RECT)
        mv.move(5, 5)
        m._pos = (900.0, 300.0)                     # user nudged a real mouse
        mv.move(5, 5)
        self.assertEqual(m._pos, (905.0, 305.0))

    def test_two_displays_side_by_side(self):
        rects = [(0.0, 0.0, 1919.0, 1079.0), (1920.0, 0.0, 3839.0, 1079.0)]
        m = PosMouse(1910.0, 500.0)
        mv = pm.CursorMover(m, rects_fn=lambda: rects)
        for _ in range(3):
            mv.move(13, 0)
        self.assertEqual(m._pos, (1949.0, 500.0))   # crossed over with no sticking
        for _ in range(300):
            mv.move(13, 13)
        self.assertTrue(all(inside(p, rects) for p in m.sets))
        self.assertEqual(m._pos, (3839.0, 1079.0))

    def test_display_unplugged_is_picked_up(self):
        state = {"r": [(0.0, 0.0, 1919.0, 1079.0), (1920.0, 0.0, 3839.0, 1079.0)]}
        t = [0.0]
        m = PosMouse(3000.0, 500.0)
        mv = pm.CursorMover(m, rects_fn=lambda: state["r"], clock=lambda: t[0])
        mv.move(1, 0)
        state["r"] = RECT
        t[0] = 10.0
        mv.move(1, 0)
        self.assertTrue(inside(m._pos, RECT), m._pos)

    def test_no_display_info_falls_back_to_relative_move(self):
        m = PosMouse()
        mv = pm.CursorMover(m, rects_fn=lambda: None)
        self.assertEqual(mv.move(4, -3), (4, -3))
        self.assertEqual(m.log, [("move", 4, -3)])

    def test_clamp_to_displays(self):
        self.assertEqual(pm.clamp_to_displays(-5, 2000, RECT), (0.0, 1079.0))
        self.assertEqual(pm.clamp_to_displays(10, 10, RECT), (10, 10))
        self.assertEqual(pm.clamp_to_displays(-5, 2000, None), (-5, 2000))


class FullLoop:
    """The real main loop with sticks slammed to the ends."""
    HID = True

    def run_it(self, frames, start=(960.0, 540.0), cfg=None):
        mice = []
        class M(PosMouse):
            def __init__(s):
                PosMouse.__init__(s, *start)
                mice.append(s)
        orig_cls, orig_rects = sim.FakeMouse, pm.get_display_rects
        sim.FakeMouse = M
        pm.get_display_rects = lambda: RECT
        try:
            sim.run_scenario(frames, cfg, hid=self.HID)
        finally:
            sim.FakeMouse, pm.get_display_rects = orig_cls, orig_rects
        return mice[0]

    def test_full_up_right_reaches_the_corner_and_never_off_screen(self):
        frames = [(sim.ax(a0=1.0, a1=-1.0), sim.B0)] * 120
        m = self.run_it(frames, cfg={"invert_cursor_y": True})
        self.assertTrue(all(inside(p, RECT) for p in m.sets))
        self.assertEqual(m.position[0], 1919.0)

    def test_every_frame_at_full_stick_moves_smoothly(self):
        frames = [(sim.ax(a0=-1.0), sim.B0)] * 60
        m = self.run_it(frames, start=(1900.0, 540.0))
        xs = [p[0] for p in m.sets]
        steps = [round(a - b) for a, b in zip(xs, xs[1:])]
        steps = [s for s in steps if s != 0]
        self.assertGreater(len(steps), 20)
        self.assertLessEqual(max(steps), 90)             # no frame jumps more than 0.05 s of full speed
        self.assertTrue(all(s > 0 for s in steps))       # always the same direction
        mid = steps[5:-5]
        med = sorted(mid)[len(mid) // 2]
        self.assertLessEqual(max(mid), 2 * med + 2)      # steady speed at full stick (timing is real, so allow jitter)

class FullLoopHid(FullLoop, unittest.TestCase):
    HID = True


class FullLoopPygame(FullLoop, unittest.TestCase):
    HID = False


if __name__ == "__main__":
    unittest.main()
