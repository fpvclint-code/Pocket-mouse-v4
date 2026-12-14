"""Runs the real main loop against a simulated radio + mouse (both the direct-HID and pygame backends)."""
import os, sys, types, unittest
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pocket_mouse as pm
from test_hid_backend import FakeHidModule, FakeHidDevice, INFO_USAGE5, make_report


class FakeJS:
    def __init__(self, name, axes, buttons):
        self.name, self.axes, self.buttons = name, list(axes), list(buttons)
        self.alive = True
    def init(self): pass
    def get_init(self): return self.alive
    def get_name(self): return self.name
    def get_numaxes(self):
        if not self.alive: raise RuntimeError("gone")
        return len(self.axes)
    def get_numbuttons(self): return len(self.buttons)
    def get_numhats(self): return 0
    def get_axis(self, i): return self.axes[i]
    def get_button(self, i): return self.buttons[i]
    def get_hat(self, i): return (0, 0)


class FakeMouse:
    def __init__(self): self.log = []
    def move(self, dx, dy): self.log.append(("move", dx, dy))
    def press(self, b): self.log.append(("press", b))
    def release(self, b): self.log.append(("release", b))
    def scroll(self, dx, dy): self.log.append(("scroll", dy))


def run_scenario(script, cfg_over=None, hid=False):
    """script: list of (axes, buttons) frames; None = unplugged. Returns mouse log."""
    mouse = FakeMouse()
    fake_pynput = types.ModuleType("pynput")
    fake_mouse_mod = types.ModuleType("pynput.mouse")
    fake_mouse_mod.Controller = lambda: mouse
    fake_mouse_mod.Button = types.SimpleNamespace(left="L", right="R")
    fake_pynput.mouse = fake_mouse_mod
    saved = {k: sys.modules.get(k) for k in ("pynput", "pynput.mouse")}
    sys.modules["pynput"] = fake_pynput
    sys.modules["pynput.mouse"] = fake_mouse_mod

    state = {"frame": 0, "dev": None, "n": 0}
    frames = script
    orig = {}

    def patch(obj, name, fn):
        orig[(obj, name)] = getattr(obj, name)
        setattr(obj, name, fn)

    if hid:
        mod = FakeHidModule()
        patch(pm, "_get_hid", lambda: mod)
        patch(pm, "open_pygame_input", lambda cfg, report: None)

        def set_frame(i):
            f = frames[i]
            if f is None:
                if state["dev"] is not None:
                    state["dev"].unplugged = True
                    state["dev"] = None
            else:
                if state["dev"] is None:
                    state["n"] += 1
                    state["dev"] = mod.add(dict(INFO_USAGE5, path=b"p%d" % state["n"]), FakeHidDevice())
                for _ in range(3):
                    state["dev"].queue.append(make_report(f[0], f[1]))
    else:
        import pygame
        J = pygame.joystick
        patch(pm, "_get_hid", lambda: None)
        patch(J, "get_count", lambda: 1 if state["dev"] else 0)
        patch(J, "Joystick", lambda i: state["dev"])
        patch(J, "quit", lambda: None)
        patch(J, "init", lambda: None)
        patch(pygame.event, "pump", lambda: None)
        patch(pygame.event, "clear", lambda *a, **k: None)
        patch(pygame.event, "get", lambda *a, **k: [])
        patch(pygame.display, "init", lambda: None)

        def set_frame(i):
            f = frames[i]
            if f is None:
                if state["dev"]:
                    state["dev"].alive = False
                state["dev"] = None
            else:
                if state["dev"] is None or not state["dev"].alive:
                    state["dev"] = FakeJS("EdgeTX RadioMaster Pocket", f[0], f[1])
                state["dev"].axes, state["dev"].buttons = list(f[0]), list(f[1])

    set_frame(0)

    def fake_sleep(t):
        orig_sleep(0.02)
        nxt = state["frame"] + 1
        if nxt >= len(frames):
            raise KeyboardInterrupt
        state["frame"] = nxt
        set_frame(nxt)
    import time as _t
    orig_sleep = _t.sleep
    _t.sleep = fake_sleep

    cfg = dict(pm.DEFAULTS)
    cfg["update_rate_hz"] = 100
    cfg["auto_center"] = False
    cfg["left_click"] = 0  # these tests use button 0 for left click
    cfg["invert_cursor_y"] = False
    cfg.update(cfg_over or {})
    orig_load = pm.load_config
    pm.load_config = lambda p: cfg
    orig_im, orig_ac = pm.ensure_input_monitoring, pm.ensure_accessibility
    pm.ensure_input_monitoring = lambda *a, **k: None
    pm.ensure_accessibility = lambda *a, **k: True
    try:
        pm.main([])
    finally:
        pm.load_config = orig_load
        pm.ensure_input_monitoring, pm.ensure_accessibility = orig_im, orig_ac
        _t.sleep = orig_sleep
        for (o, n), v in orig.items():
            setattr(o, n, v)
        for k, v in saved.items():
            if v is None: sys.modules.pop(k, None)
            else: sys.modules[k] = v
    return mouse.log


C = [0, 0, -1.0, 0, 0, 0, 0, 0]  # sticks centered, throttle down
def ax(**kw):
    a = list(C)
    for k, v in kw.items():
        a[int(k[1:])] = v
    return a
B0 = [0, 0, 0, 0]


class Base:
    HID = False

    def sim(self, frames, cfg=None):
        return run_scenario(frames, cfg, hid=self.HID)

    def test_move_click_drag_release(self):
        frames = [
            (ax(), B0),
            (ax(a0=1.0), B0),               # full right
            (ax(a1=-1.0), B0),              # full up
            (ax(), [1, 0, 0, 0]),           # left press
            (ax(a0=0.5), [1, 0, 0, 0]),     # drag
            (ax(), B0),                     # release
            (ax(), [0, 1, 0, 0]),           # right press
            (ax(), B0),
        ]
        log = self.sim([f for f in frames for _ in range(5)])
        moves = [e for e in log if e[0] == "move"]
        self.assertTrue(any(e[1] > 0 and e[2] == 0 for e in moves), log)
        self.assertTrue(any(e[2] < 0 and e[1] == 0 for e in moves), log)
        clicks = [e for e in log if e[0] in ("press", "release")]
        self.assertEqual(clicks, [("press", "L"), ("release", "L"), ("press", "R"), ("release", "R")])
        i_press = log.index(("press", "L")); i_rel = log.index(("release", "L"))
        self.assertTrue(any(e[0] == "move" for e in log[i_press:i_rel]))

    def test_enable_switch_and_scroll(self):
        cfg = {"enable_switch": "a4", "scroll_enable": 2}
        frames = []
        frames += [(ax(a0=1.0, a3=1.0), B0)] * 5
        frames += [(ax(a0=1.0, a4=1.0, a3=1.0), B0)] * 5
        frames += [(ax(a4=1.0, a3=1.0), [0, 0, 1, 0])] * 10
        frames += [(ax(a0=1.0, a4=1.0), [1, 0, 0, 0])] * 3
        frames += [(ax(a0=1.0), [1, 0, 0, 0])] * 3
        log = self.sim(frames, cfg)
        self.assertTrue(any(e[0] == "move" for e in log))
        self.assertTrue(any(e[0] == "scroll" for e in log), log)
        clicks = [e for e in log if e[0] in ("press", "release")]
        self.assertEqual(clicks, [("press", "L"), ("release", "L")])

    def test_scroll_off_when_no_switch(self):
        log = self.sim([(ax(a3=1.0), B0)] * 10)
        self.assertFalse(any(e[0] == "scroll" for e in log))

    def test_unplug_replug_releases_button(self):
        frames = [(ax(), [1, 0, 0, 0])] * 3 + [None] * 3 + [(ax(), B0)] * 3 + [(ax(a0=-1.0), B0)] * 5
        log = self.sim(frames)
        clicks = [e for e in log if e[0] in ("press", "release")]
        self.assertEqual(clicks, [("press", "L"), ("release", "L")])
        self.assertTrue(any(e[0] == "move" and e[1] < 0 for e in log), log)

    def test_auto_center_stops_drift_on_off_centre_stick(self):
        off = (ax(a0=-0.143, a1=0.277), B0)
        log = self.sim([off] * 60, {"auto_center": True})
        self.assertFalse(any(e[0] == "move" for e in log), log[:5])
        log = self.sim([off] * 15, {"auto_center": False})
        self.assertTrue(any(e[0] == "move" for e in log))


class LoopSimPygame(Base, unittest.TestCase):
    HID = False


class LoopSimHid(Base, unittest.TestCase):
    HID = True


if __name__ == "__main__":
    unittest.main(verbosity=2)
