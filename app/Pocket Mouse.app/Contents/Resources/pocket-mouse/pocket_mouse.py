#!/usr/bin/env python3
"""Pocket Mouse - control the macOS mouse with a RadioMaster Pocket (EdgeTX USB Joystick).

Reads the radio directly over USB HID (hidapi), falling back to pygame.

Usage:
  python pocket_mouse.py           run the mouse control
  python pocket_mouse.py --show    print live axis values and pressed buttons
  python pocket_mouse.py --list    list connected joysticks
  python pocket_mouse.py --config path/to/config.json
  python pocket_mouse.py --check-input    check/request macOS Input Monitoring permission
  python pocket_mouse.py --check-accessibility
"""

VERSION = "Pocket Mouse v6.0"
import argparse
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def find_config():
    """The settings file. Share layout: ../Settings/config.json ; old layout: config.json next to the script."""
    parent = os.path.dirname(HERE)
    for path in (os.path.join(parent, "Settings", "config.json"),
                 os.path.join(HERE, "config.json"),
                 os.path.join(parent, "config.json")):
        if os.path.exists(path):
            return path
    if os.path.basename(HERE) != "pocket-mouse":
        return os.path.join(parent, "Settings", "config.json")
    return os.path.join(HERE, "config.json")


DEFAULT_CONFIG = find_config()

DEFAULTS = {
    "joystick_name_contains": ["Pocket", "RadioMaster", "EdgeTX"],
    "cursor_x_axis": 0,
    "cursor_y_axis": 1,
    "invert_cursor_x": False,
    "invert_cursor_y": True,
    "deadzone": 0.08,
    "expo": 0.6,
    "max_speed_px_per_sec": 1600,
    "scroll_axis": 3,
    "invert_scroll": False,
    "scroll_deadzone": 0.15,
    "scroll_speed_lines_per_sec": 25,
    "scroll_enable": None,
    "enable_switch": None,
    "left_click": "a2",
    "right_click": 1,
    "left_click_alt": None,
    "right_click_alt": None,
    "axis_threshold": 0.5,
    "update_rate_hz": 125,
    "auto_center": True,
}


# ---------------------------------------------------------------- config ----
def load_config(path):
    cfg = dict(DEFAULTS)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                user = json.load(f)
            if not isinstance(user, dict):
                raise ValueError("config must be a JSON object")
            for k, v in user.items():
                if not k.startswith("_"):
                    cfg[k] = v
        except (ValueError, OSError) as e:
            print("Could not read %s: %s\nUsing default settings instead." % (path, e))
    else:
        print("No config.json found next to the script; using default settings.")
    _sanitise(cfg)
    return cfg


def _num(cfg, key, cast=float):
    try:
        v = cfg[key]
        if isinstance(v, bool):
            raise ValueError
        return cast(v)
    except (TypeError, ValueError):
        print("config.json: %s should be a number (got %r); using default %r." % (key, cfg.get(key), DEFAULTS[key]))
        return cast(DEFAULTS[key])


def _sanitise(cfg):
    for key in ("cursor_x_axis", "cursor_y_axis", "scroll_axis"):
        cfg[key] = _num(cfg, key, int)
    for key in ("deadzone", "scroll_deadzone", "expo", "update_rate_hz", "max_speed_px_per_sec",
                "scroll_speed_lines_per_sec", "axis_threshold"):
        cfg[key] = _num(cfg, key, float)
    if cfg["max_speed_px_per_sec"] <= 0:
        cfg["max_speed_px_per_sec"] = DEFAULTS["max_speed_px_per_sec"]
    names = cfg.get("joystick_name_contains")
    if isinstance(names, str):
        names = [names]
    if not isinstance(names, list):
        names = DEFAULTS["joystick_name_contains"]
    cfg["joystick_name_contains"] = [str(n) for n in names if n]
    cfg["auto_center"] = bool(cfg.get("auto_center", True))
    # sanitise
    cfg["deadzone"] = _clamp(float(cfg["deadzone"]), 0.0, 0.9)
    cfg["scroll_deadzone"] = _clamp(float(cfg["scroll_deadzone"]), 0.0, 0.9)
    cfg["expo"] = _clamp(float(cfg["expo"]), 0.0, 1.0)
    cfg["update_rate_hz"] = _clamp(float(cfg["update_rate_hz"]), 20.0, 500.0)


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def parse_source(src):
    """A 'source' is a button/switch. Accepts:
       None / "" -> not used
       3 or "3"  -> button 3
       "b3"      -> button 3
       "a5" / "a5+" / "a5-" -> axis 5 used as a switch (high side, or low side with '-')
    Returns ("button", idx) / ("axis", idx, sign) / None. """
    if src is None:
        return None
    if isinstance(src, bool):
        return None
    if isinstance(src, (int, float)):
        return ("button", int(src))
    s = str(src).strip().lower()
    if s in ("", "none", "null", "off"):
        return None
    try:
        if s.startswith("b"):
            return ("button", int(s[1:]))
        if s.startswith("a"):
            sign = 1
            body = s[1:]
            if body.endswith("-"):
                sign, body = -1, body[:-1]
            elif body.endswith("+"):
                body = body[:-1]
            return ("axis", int(body), sign)
        return ("button", int(s))
    except ValueError:
        print("Ignoring bad switch setting in config: %r" % (src,))
        return None


def source_active(parsed, axes, buttons, threshold):
    if parsed is None:
        return False
    if parsed[0] == "button":
        i = parsed[1]
        return 0 <= i < len(buttons) and bool(buttons[i])
    i, sign = parsed[1], parsed[2]
    if not (0 <= i < len(axes)):
        return False
    return axes[i] * sign >= threshold


def describe_source(parsed):
    if parsed is None:
        return "not set"
    if parsed[0] == "button":
        return "button %d" % parsed[1]
    return "axis %d (%s side)" % (parsed[1], "high" if parsed[2] > 0 else "low")


# ----------------------------------------------------------------- logic ----
END_ZONE = 0.03   # top 3% of stick travel = full speed
MAX_DT = 0.05     # longest time step the cursor maths will use (a stall must not cause a jump)
def shape(v, deadzone, expo):
    """Deadzone + expo curve. Input -1..1, output -1..1, 0 inside the deadzone."""
    v = _clamp(v, -1.0, 1.0)
    a = abs(v)
    if a <= deadzone:
        return 0.0
    # The last END_ZONE of travel counts as full deflection, so a stick (or a radio
    # calibration) that doesn't quite reach the end still gives full speed.
    n = min(1.0, (a - deadzone) / max(0.05, 1.0 - deadzone - END_ZONE))
    curved = (1.0 - expo) * n + expo * n * n * n
    return curved if v > 0 else -curved


def cursor_velocity(x, y, cfg):
    """Returns (vx, vy) in pixels/second. Screen y grows downward; joystick
    pitch is usually negative when pushed up, so pushed-up moves the cursor up."""
    cx = shape(x, cfg["deadzone"], cfg["expo"])
    cy = shape(y, cfg["deadzone"], cfg["expo"])
    if cfg.get("invert_cursor_x"):
        cx = -cx
    if cfg.get("invert_cursor_y"):
        cy = -cy
    # Each axis is scaled on its own. (Scaling the pair down to a unit circle made one
    # axis slow down when the other was pushed to its end - that felt like sticking.)
    speed = float(cfg["max_speed_px_per_sec"])
    return cx * speed, cy * speed


def scroll_delta(shaped, cfg, dt):
    """Scroll amount (pynput dy, positive = scroll up) for this tick.
    Left stick pushed up = axis negative -> scroll up. Use invert_scroll to flip."""
    return -shaped * float(cfg["scroll_speed_lines_per_sec"]) * dt


class Edge:
    """Tracks press/release of a button so we can send proper mouse down/up."""

    def __init__(self):
        self.down = False

    def update(self, now_down):
        changed = now_down != self.down
        self.down = now_down
        return changed


def pick_joystick_index(names, preferred):
    if not names:
        return None
    for i, n in enumerate(names):
        low = (n or "").lower()
        for p in preferred:
            if p and p.lower() in low:
                return i
    return 0


# --------------------------------------------------------- accessibility ----
ACCESS_URL = "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"

ACCESS_MESSAGE = """
---------------------------------------------------------------
Pocket Mouse needs permission to move the mouse.

macOS should have just added Terminal to the Accessibility list and
opened System Settings > Privacy & Security > Accessibility.

  1. Find Terminal in the Accessibility list and turn its switch ON.
     (If macOS asks, enter your password or use Touch ID.)
  2. If Terminal is NOT in the list: click the + button under the list,
     enter your password, choose Applications > Utilities > Terminal,
     click Open, then turn its switch ON.

Pocket Mouse will continue by itself as soon as permission is on.
If it doesn't, close this window and double-click run.command again.
(Press Ctrl+C to quit.)
---------------------------------------------------------------
"""


def _load_ax():
    """Returns (check_fn, supports_prompt). check_fn(prompt: bool) -> bool or None if unknown."""
    import ctypes
    import ctypes.util
    appserv = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    try:
        appserv.AXIsProcessTrusted.restype = ctypes.c_bool
        appserv.AXIsProcessTrusted.argtypes = []
        plain = appserv.AXIsProcessTrusted
    except AttributeError:
        plain = None

    try:
        cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        key = ctypes.c_void_p.in_dll(appserv, "kAXTrustedCheckOptionPrompt")
        true_val = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue")
        false_val = ctypes.c_void_p.in_dll(cf, "kCFBooleanFalse")
        key_cbs = ctypes.c_void_p.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")
        val_cbs = ctypes.c_void_p.in_dll(cf, "kCFTypeDictionaryValueCallBacks")
        cf.CFDictionaryCreate.restype = ctypes.c_void_p
        cf.CFDictionaryCreate.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                         ctypes.POINTER(ctypes.c_void_p), ctypes.c_long,
                                         ctypes.c_void_p, ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        fn = appserv.AXIsProcessTrustedWithOptions
        fn.restype = ctypes.c_bool
        fn.argtypes = [ctypes.c_void_p]

        def check_with_options(prompt):
            keys = (ctypes.c_void_p * 1)(key.value)
            vals = (ctypes.c_void_p * 1)(true_val.value if prompt else false_val.value)
            d = cf.CFDictionaryCreate(None, keys, vals, 1, ctypes.byref(key_cbs), ctypes.byref(val_cbs))
            try:
                return bool(fn(d))
            finally:
                if d:
                    cf.CFRelease(d)
        return check_with_options, True
    except (AttributeError, ValueError, OSError):
        if plain is None:
            raise
        return (lambda prompt: bool(plain())), False


def macos_accessibility_trusted(prompt=False, loader=None):
    """True / False, or None if it can't be determined."""
    if sys.platform != "darwin" and loader is None:
        return True
    try:
        check, _ = (loader or _load_ax)()
        return check(prompt)
    except Exception:
        return None


def open_accessibility_pane(runner=None):
    import subprocess
    try:
        (runner or subprocess.run)(["open", ACCESS_URL], check=False)
        return True
    except Exception:
        return False


def ensure_accessibility(loader=None, runner=None, sleep=time.sleep, poll=2.0, platform=None):
    """On macOS, make sure we're allowed to control the mouse. Waits until allowed."""
    platform = sys.platform if platform is None else platform
    if platform != "darwin" and loader is None:
        return True
    trusted = macos_accessibility_trusted(prompt=True, loader=loader)
    if trusted:
        return True
    print(ACCESS_MESSAGE)
    open_accessibility_pane(runner)
    if trusted is None:
        print("(Couldn't check the permission automatically. If the pointer doesn't move,\n"
              " turn on Terminal in Accessibility, then close this window and double-click run.command again.)\n")
        return False
    try:
        while True:
            sleep(poll)
            if macos_accessibility_trusted(prompt=False, loader=loader):
                print("\nPermission granted. Starting Pocket Mouse...\n")
                return True
            sys.stdout.write(".")
            sys.stdout.flush()
    except KeyboardInterrupt:
        print("\nStopped before permission was given.")
        raise


# ------------------------------------------------------- input monitoring ----
INPUT_URL = "x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent"
KIOHID_REQUEST_LISTEN_EVENT = 1
HID_GRANTED, HID_DENIED, HID_UNKNOWN = 0, 1, 2

INPUT_MESSAGE = """
---------------------------------------------------------------
Pocket Mouse needs one more macOS permission: Input Monitoring.
Without it, macOS hides the radio from Pocket Mouse, so no joystick
is found even though the radio is plugged in.

macOS should have just asked about Input Monitoring and added Terminal
to the list. System Settings > Privacy & Security > Input Monitoring
should now be open.

  1. If macOS shows a pop-up, click "Open System Settings".
  2. Find Terminal in the Input Monitoring list and turn its switch ON.
     (Enter your password or use Touch ID if asked.)
  3. If Terminal is NOT in the list: click the + button under the list,
     enter your password, choose Applications > Utilities > Terminal,
     click Open, then turn its switch ON.
  4. IMPORTANT: quit Terminal completely with Command-Q. If macOS asks,
     choose "Quit & Reopen" (or "Terminate"). Then double-click
     run.command again.

Input Monitoring only takes effect after Terminal is fully restarted.
(Press Ctrl+C to quit.)
---------------------------------------------------------------
"""


class MacHID:
    """Minimal ctypes wrapper around IOKit HID + CoreFoundation."""

    def __init__(self):
        import ctypes
        self.ct = ctypes
        self.iokit = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/IOKit.framework/IOKit")
        self.cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cf = self.cf
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFGetTypeID.restype = ctypes.c_ulong
        cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
        cf.CFStringGetTypeID.restype = ctypes.c_ulong
        cf.CFNumberGetTypeID.restype = ctypes.c_ulong
        cf.CFNumberGetValue.restype = ctypes.c_bool
        cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        cf.CFSetGetCount.restype = ctypes.c_long
        cf.CFSetGetCount.argtypes = [ctypes.c_void_p]
        cf.CFSetGetValues.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        cf.CFRelease.argtypes = [ctypes.c_void_p]

    def _cfstr(self, text):
        return self.cf.CFStringCreateWithCString(None, text.encode("utf-8"), 0x08000100)

    def check_access(self):
        ct = self.ct
        fn = self.iokit.IOHIDCheckAccess
        fn.restype = ct.c_int
        fn.argtypes = [ct.c_uint32]
        return int(fn(KIOHID_REQUEST_LISTEN_EVENT))

    def request_access(self):
        ct = self.ct
        fn = self.iokit.IOHIDRequestAccess
        fn.restype = ct.c_bool
        fn.argtypes = [ct.c_uint32]
        return bool(fn(KIOHID_REQUEST_LISTEN_EVENT))

    def _prop(self, dev, key):
        ct = self.ct
        fn = self.iokit.IOHIDDeviceGetProperty
        fn.restype = ct.c_void_p
        fn.argtypes = [ct.c_void_p, ct.c_void_p]
        k = self._cfstr(key)
        try:
            v = fn(dev, k)
        finally:
            if k:
                self.cf.CFRelease(k)
        if not v:
            return None
        tid = self.cf.CFGetTypeID(v)
        if tid == self.cf.CFStringGetTypeID():
            buf = ct.create_string_buffer(512)
            if self.cf.CFStringGetCString(v, buf, 512, 0x08000100):
                return buf.value.decode("utf-8", "replace")
            return None
        if tid == self.cf.CFNumberGetTypeID():
            n = ct.c_longlong(0)
            if self.cf.CFNumberGetValue(v, 4, ct.byref(n)):  # kCFNumberSInt64Type
                return int(n.value)
        return None

    def list_devices(self):
        """All HID devices as dicts {name, vendor_id, product_id, usage_page, usage}.
        CopyDevices works without Input Monitoring permission."""
        ct = self.ct
        io = self.iokit
        io.IOHIDManagerCreate.restype = ct.c_void_p
        io.IOHIDManagerCreate.argtypes = [ct.c_void_p, ct.c_uint32]
        io.IOHIDManagerSetDeviceMatching.argtypes = [ct.c_void_p, ct.c_void_p]
        io.IOHIDManagerCopyDevices.restype = ct.c_void_p
        io.IOHIDManagerCopyDevices.argtypes = [ct.c_void_p]
        mgr = io.IOHIDManagerCreate(None, 0)
        if not mgr:
            return []
        out = []
        devices = None
        try:
            io.IOHIDManagerSetDeviceMatching(mgr, None)
            devices = io.IOHIDManagerCopyDevices(mgr)
            if not devices:
                return []
            n = self.cf.CFSetGetCount(devices)
            arr = (ct.c_void_p * max(n, 1))()
            self.cf.CFSetGetValues(devices, arr)
            for i in range(n):
                d = arr[i]
                out.append({
                    "name": self._prop(d, "Product"),
                    "vendor_id": self._prop(d, "VendorID"),
                    "product_id": self._prop(d, "ProductID"),
                    "usage_page": self._prop(d, "PrimaryUsagePage"),
                    "usage": self._prop(d, "PrimaryUsage"),
                })
        finally:
            if devices:
                self.cf.CFRelease(devices)
            self.cf.CFRelease(mgr)
        return out


def input_monitoring_status(hid_factory=None, platform=None):
    """0 granted, 1 denied, 2 unknown, or None if it can't be checked / not macOS."""
    platform = sys.platform if platform is None else platform
    if platform != "darwin" and hid_factory is None:
        return None
    try:
        return (hid_factory or MacHID)().check_access()
    except Exception:
        return None


def open_url(url, runner=None):
    import subprocess
    try:
        (runner or subprocess.run)(["open", url], check=False)
        return True
    except Exception:
        return False


def ensure_input_monitoring(hid_factory=None, runner=None, sleep=time.sleep, polls=10, poll=2.0,
                            platform=None):
    """Returns True if granted, False if not granted, None if it can't be checked."""
    platform = sys.platform if platform is None else platform
    if platform != "darwin" and hid_factory is None:
        return None
    try:
        hid = (hid_factory or MacHID)()
        status = hid.check_access()
    except Exception:
        print("(Couldn't check Input Monitoring permission automatically.)")
        return None
    if status == HID_GRANTED:
        print("Input Monitoring permission: OK")
        return True
    try:
        hid.request_access()  # shows the system prompt and adds the app to the list
    except Exception:
        pass
    print(INPUT_MESSAGE)
    open_url(INPUT_URL, runner)
    for _ in range(polls):
        sleep(poll)
        try:
            if hid.check_access() == HID_GRANTED:
                print("\nInput Monitoring is now on. If the radio still isn't found, quit Terminal\n"
                      "completely with Command-Q and double-click run.command again.\n")
                return True
        except Exception:
            break
        sys.stdout.write(".")
        sys.stdout.flush()
    print("\nInput Monitoring is still not on for this Terminal session.")
    print("Turn it on, quit Terminal completely with Command-Q, then double-click run.command again.\n")
    return False


RADIO_VID = 0x1209
RADIO_NAME_HINTS = ("radiomaster", "pocket", "edgetx", "opentx", "joystick")


def find_radio_devices(devices, cfg=None):
    hints = [h.lower() for h in RADIO_NAME_HINTS]
    if cfg:
        hints += [str(h).lower() for h in cfg.get("joystick_name_contains", [])]
    hits = []
    for d in devices or []:
        name = (d.get("name") or "").lower()
        if d.get("vendor_id") == RADIO_VID or any(h and h in name for h in hints):
            hits.append(d)
    return hits


def _format_tried(tried):
    lines = []
    if tried:
        lines.append("Ways of reading the radio that were tried:")
        for backend, msg in tried:
            lines.append("  - %s: %s" % (backend, msg))
    return lines


def diagnose_no_joystick(cfg=None, tried=None, hid_factory=None, platform=None):
    """Plain-English explanation when no backend could read the radio."""
    platform = sys.platform if platform is None else platform
    lines = []
    if platform != "darwin" and hid_factory is None:
        lines.append("No joystick found. Plug in the radio over USB-C and choose 'USB Joystick (HID)'.")
        lines.extend(_format_tried(tried))
        return "\n".join(lines)
    status = None
    devices = None
    try:
        hid = (hid_factory or MacHID)()
        try:
            status = hid.check_access()
        except Exception:
            status = None
        try:
            devices = hid.list_devices()
        except Exception:
            devices = None
    except Exception:
        pass
    lines.append("--- Why no joystick was found ---")
    if status is not None:
        lines.append("Input Monitoring permission: %s" % {0: "granted", 1: "DENIED", 2: "not granted yet"}.get(
            status, "status %s" % status))
    if devices is None:
        lines.append("Couldn't look at USB devices directly.")
    else:
        hits = find_radio_devices(devices, cfg)
        lines.append("USB devices macOS can see: %d" % len(devices))
        if hits:
            for d in hits:
                lines.append("  Found: %s (VID %s, PID %s, usage page %s, usage %s)" % (
                    d.get("name"), _hexid(d.get("vendor_id")), _hexid(d.get("product_id")),
                    d.get("usage_page"), d.get("usage")))
            lines.append("The radio IS plugged in and in joystick mode, but Pocket Mouse can't read it.")
            if status != HID_GRANTED:
                lines.append("This is almost certainly Input Monitoring permission. Turn on Terminal in")
                lines.append("System Settings > Privacy & Security > Input Monitoring, then quit Terminal")
                lines.append("completely with Command-Q and double-click run.command again.")
            else:
                if any("not installed" in m for _b, m in (tried or [])):
                    lines.append("The 'direct HID' method needs the hidapi package: double-click setup.command to install it.")
                lines.append("Permission looks OK. Quit Terminal completely with Command-Q and try again;")
                lines.append("if it still fails, unplug and replug the radio.")
        else:
            lines.append("No RadioMaster / EdgeTX joystick is visible to macOS.")
            lines.append("Check: the cable is in the radio's TOP USB-C port and carries data; and when the")
            lines.append("radio asks, pick 'USB Joystick (HID)' (not Storage or Serial). Unplug and replug.")
    lines.extend(_format_tried(tried))
    lines.append("---------------------------------")
    return "\n".join(lines)


def _hexid(v):
    try:
        return "0x%04x" % int(v)
    except (TypeError, ValueError):
        return str(v)


# --------------------------------------------------------------- devices ----
# Two ways to read the radio:
#   1. "direct HID": the hidapi package. Works on the Mac where SDL can't see the radio.
#   2. "pygame": SDL joystick support, used as a fallback.
# Both give the rest of the app the same thing: lists of axes (-1..1) and buttons (0/1).


class InputLost(Exception):
    """The radio went away (unplugged, or a read error)."""


_PYGAME = None
_HID_ERROR = None
MAX_DRAIN = 512     # most reports read per loop (the radio sends about 250 per second)
SILENT_SECS = 2.0   # no reports for this long -> check the radio is still plugged in


def _get_hid():
    """Returns the hidapi module ("import hid"), or None if it isn't usable."""
    global _HID_ERROR
    try:
        import hid
    except Exception as e:  # ImportError, or the native library failed to load
        _HID_ERROR = str(e) or e.__class__.__name__
        return None
    if not (hasattr(hid, "enumerate") and hasattr(hid, "device")):
        _HID_ERROR = "the installed 'hid' package is not hidapi (run: pip uninstall hid, then pip install hidapi)"
        return None
    _HID_ERROR = None
    return hid


# ---- HID report layout ----
HAT_TABLE = [(0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1)]


class ReportLayout:
    """Where the buttons and axes live inside one HID input report."""

    def __init__(self, report_id, report_bytes, buttons, axes, hats, source):
        self.report_id = report_id
        self.report_bytes = report_bytes
        self.buttons = buttons   # [(bit_offset, bit_size)]
        self.axes = axes         # [(bit_offset, bit_size, signed, logical_min, logical_max)]
        self.hats = hats         # [(bit_offset, bit_size, logical_min, logical_max)]
        self.source = source

    @property
    def n_axes(self):
        return len(self.axes)

    @property
    def n_buttons(self):
        return len(self.buttons)

    def expected_len(self):
        return self.report_bytes + (1 if self.report_id else 0)

    def parse(self, report, strict=False):
        """report -> (axes, buttons, hats) or None if it doesn't fit this layout.
        strict=True also rejects a report whose axis value is far outside the axis range
        (a glitch). Values only slightly out of range (e.g. channel limits above 100%) are
        always clamped to full deflection."""
        try:
            data = bytes(bytearray(report))
        except (TypeError, ValueError):
            return None
        if self.report_id:
            if not data or data[0] != self.report_id:
                return None
            data = data[1:]
        if len(data) < self.report_bytes:
            return None
        num = int.from_bytes(data[:self.report_bytes], "little")
        buttons = [1 if (num >> off) & ((1 << sz) - 1) else 0 for off, sz in self.buttons]
        axes = []
        for off, sz, signed, lmin, lmax in self.axes:
            v = (num >> off) & ((1 << sz) - 1)
            if signed and v >= (1 << (sz - 1)):
                v -= 1 << sz
            half = (lmax - lmin) / 2.0
            if strict and half > 0 and (v < lmin - half * 0.5 or v > lmax + half * 0.5):
                return None
            axes.append(_clamp((v - (lmin + lmax) / 2.0) / half, -1.0, 1.0) if half > 0 else 0.0)
        hats = []
        for off, sz, lmin, lmax in self.hats:
            v = (num >> off) & ((1 << sz) - 1)
            idx = v - lmin
            hats.append(HAT_TABLE[idx] if 0 <= idx < 8 else (0, 0))
        return axes, buttons, hats


def default_layout():
    """EdgeTX Classic joystick: 24 buttons (3 bytes, LSB first) then 8 axes, uint16 little-endian, 0..2047."""
    return ReportLayout(0, 19, [(i, 1) for i in range(24)],
                        [(24 + 16 * i, 16, False, 0, 2047) for i in range(8)], [], "built-in layout")


def parse_report_descriptor(desc):
    """Parse a HID report descriptor into a ReportLayout (or None if it has no buttons/axes)."""
    try:
        return _parse_descriptor(bytes(bytearray(desc)))
    except Exception:
        return None


def _parse_descriptor(d):
    glob = {"page": 0, "lmin": 0, "lmax": 0, "lmax_u": 0, "size": 0, "count": 0, "id": 0}
    stack = []
    usages = []          # explicit usages: (page, usage)
    umin = umax = None   # usage minimum / maximum
    offsets = {}         # report id -> next bit offset
    fields = {}          # report id -> buttons / axes / hats
    i, n = 0, len(d)
    while i < n:
        b = d[i]
        if b == 0xFE:  # long item: skip
            if i + 2 >= n:
                break
            i += 3 + d[i + 1]
            continue
        size = b & 3
        if size == 3:
            size = 4
        typ = (b >> 2) & 3
        tag = b >> 4
        raw = d[i + 1:i + 1 + size]
        i += 1 + size
        uval = int.from_bytes(raw, "little") if size else 0
        sval = uval - (1 << (8 * size)) if size and (uval >> (8 * size - 1)) & 1 else uval
        if typ == 1:  # global items
            if tag == 0:
                glob["page"] = uval
            elif tag == 1:
                glob["lmin"] = sval
            elif tag == 2:
                glob["lmax"] = sval
                glob["lmax_u"] = uval
            elif tag == 7:
                glob["size"] = uval
            elif tag == 8:
                glob["id"] = uval
            elif tag == 9:
                glob["count"] = uval
            elif tag == 0xA:
                stack.append(dict(glob))
            elif tag == 0xB and stack:
                glob = stack.pop()
        elif typ == 2:  # local items
            if tag == 0:
                if size == 4 and (uval >> 16):
                    usages.append((uval >> 16, uval & 0xFFFF))
                else:
                    usages.append((glob["page"], uval & 0xFFFF))
            elif tag == 1:
                umin = uval & 0xFFFF
            elif tag == 2:
                umax = uval & 0xFFFF
        elif typ == 0:  # main items
            if tag == 8:  # Input
                rid, sz, cnt = glob["id"], glob["size"], glob["count"]
                off = offsets.get(rid, 0)
                if cnt * sz > 8 * 4096:
                    return None
                f = fields.setdefault(rid, {"buttons": [], "axes": [], "hats": []})
                constant, variable = bool(uval & 1), bool(uval & 2)
                if variable and not constant:
                    lmin = glob["lmin"]
                    lmax = glob["lmax"] if lmin < 0 else glob["lmax_u"]
                    if umin is not None and umax is not None:
                        rng = [(glob["page"], u) for u in range(umin, umax + 1)]
                    else:
                        rng = usages
                    for k in range(cnt):
                        page, usage = rng[k] if k < len(rng) else (rng[-1] if rng else (glob["page"], 0))
                        pos = off + k * sz
                        if page == 9:
                            f["buttons"].append((pos, sz))
                        elif page == 1 and 0x30 <= usage <= 0x38:
                            f["axes"].append((pos, sz, lmin < 0, lmin, lmax))
                        elif page == 1 and usage == 0x39:
                            f["hats"].append((pos, sz, lmin, lmax))
                offsets[rid] = off + cnt * sz
            usages = []
            umin = umax = None
    best = None
    for rid, f in fields.items():
        score = len(f["buttons"]) + len(f["axes"])
        if score and (best is None or score > best[0]):
            best = (score, rid)
    if best is None:
        return None
    rid = best[1]
    f = fields[rid]
    return ReportLayout(rid, (offsets[rid] + 7) // 8, f["buttons"], f["axes"], f["hats"], "report descriptor")


# ---- direct HID backend ----
def hid_candidates(hid, cfg):
    """Radio entries from hid.enumerate(), best first (Game Pad / Joystick usage, then other page-1 entries)."""
    try:
        devices = list(hid.enumerate(0, 0))
    except Exception:
        return []
    hints = [str(h).lower() for h in (cfg.get("joystick_name_contains") or []) if h]
    matched, fallback = [], []
    for d in devices:
        name = (d.get("product_string") or "").lower()
        if d.get("vendor_id") == RADIO_VID or any(h in name for h in hints):
            matched.append(d)
        elif d.get("usage_page") == 1 and d.get("usage") in (4, 5):
            fallback.append(d)  # some other joystick/gamepad, used only if no radio is found
    pool = matched or fallback

    def rank(d):
        if d.get("usage_page") == 1 and d.get("usage") in (5, 4):
            return 0
        if d.get("usage_page") == 1:
            return 1
        return 2

    seen, out = set(), []
    for d in sorted(pool, key=rank):  # sorted() is stable
        key = d.get("path")
        if key in seen:
            continue
        seen.add(key)
        out.append(d)
    if any(rank(d) < 2 for d in out):
        out = [d for d in out if rank(d) < 2]
    return out


def _read_descriptor(dev):
    fn = getattr(dev, "get_report_descriptor", None)
    if fn is None:
        return None
    try:
        desc = fn()
    except Exception:
        return None
    return list(desc) if desc else None


def _probe_reports(dev, seconds):
    """Wait up to 'seconds' for the device to send a report; returns the latest one or None."""
    end = time.monotonic() + seconds
    while True:
        last = None
        for _ in range(MAX_DRAIN):
            r = dev.read(64)
            if not r:
                break
            last = r
        if last is not None:
            return last
        if time.monotonic() >= end:
            return None
        time.sleep(0.01)


def _dev_text(info):
    return "%s (usage page %s, usage %s)" % (info.get("product_string") or "HID device",
                                              info.get("usage_page"), info.get("usage"))


class HidInput:
    backend = "direct HID"

    def __init__(self, hid, dev, info, layout, first_report, candidates=None, clock=None):
        self.hid = hid
        self.dev = dev
        self.info = info
        self.layout = layout
        self.candidates = candidates or [info]
        self.clock = clock or time.monotonic
        self.read_size = max(64, layout.expected_len() + 1)
        self._const_first = None
        self._bad = 0
        decoded = self._decode(first_report)
        self.state = decoded or ([0.0] * layout.n_axes, [0] * layout.n_buttons, [])
        self.last_report = self.clock()
        self._last_check = self.last_report

    def _decode(self, report):
        if self.layout.source == "built-in layout":
            if len(report) == 20:  # a leading report-ID byte: strip it if it never changes
                if self._const_first is None:
                    self._const_first = report[0]
                if report[0] != self._const_first:
                    return None
                report = report[1:]
            elif len(report) < 19:
                return None
        st = self.layout.parse(report, strict=True)
        if st is not None:
            self._bad = 0
            return st
        st = self.layout.parse(report)
        if st is None:
            return None
        # An axis value far outside its range: drop a glitch, but if it keeps happening
        # trust the radio (its range may simply be wider than it says) - values are clamped.
        self._bad += 1
        return st if self._bad > 3 else None

    def poll(self):
        got = None
        try:
            for _ in range(MAX_DRAIN):
                r = self.dev.read(self.read_size)
                if not r:
                    break
                st = self._decode(r)
                if st is not None:
                    got = st
        except Exception as e:
            raise InputLost(str(e) or "read error")
        now = self.clock()
        if got is not None:
            self.state = got
            self.last_report = now
        elif now - self.last_report > SILENT_SECS and now - self._last_check > SILENT_SECS:
            self._last_check = now
            if not self._still_listed():
                raise InputLost("radio no longer listed")
        return self.state

    def _still_listed(self):
        try:
            path = self.info.get("path")
            for d in self.hid.enumerate(self.info.get("vendor_id") or 0, self.info.get("product_id") or 0):
                if d.get("path") == path:
                    return True
            return False
        except Exception:
            return True

    def describe(self):
        i = self.info
        return "Using direct HID: %s (VID %s, PID %s, usage page %s, usage %s) - %d axes, %d buttons (layout from %s)" % (
            i.get("product_string") or "HID device", _hexid(i.get("vendor_id")), _hexid(i.get("product_id")),
            i.get("usage_page"), i.get("usage"), self.layout.n_axes, self.layout.n_buttons, self.layout.source)

    def extra_lines(self):
        lines = []
        for c in self.candidates:
            lines.append("  %s%s" % (_dev_text(c), "   <- in use" if c is self.info else ""))
        return ["Radio entries seen by hidapi:"] + lines

    def close(self):
        try:
            self.dev.close()
        except Exception:
            pass


def open_hid_input(hid, cfg, report, probe_s=1.0):
    cands = hid_candidates(hid, cfg)
    if not cands:
        report.append(("direct HID (hidapi)", "no radio found (looked for VID 0x%04x or a name containing %s)" % (
            RADIO_VID, ", ".join(repr(h) for h in cfg.get("joystick_name_contains") or []))))
        return None
    for info in cands:
        label = _dev_text(info)
        dev = hid.device()
        try:
            dev.open_path(info.get("path"))
        except Exception as e:
            report.append(("direct HID (hidapi)", "could not open %s: %s" % (label, e)))
            continue
        try:
            dev.set_nonblocking(1)
        except Exception:
            pass
        try:
            first = _probe_reports(dev, probe_s)
        except Exception as e:
            first = None
            report.append(("direct HID (hidapi)", "read error on %s: %s" % (label, e)))
            _safe_close(dev)
            continue
        if first is None:
            report.append(("direct HID (hidapi)", "opened %s but it sent no reports in %.1fs" % (label, probe_s)))
            _safe_close(dev)
            continue
        layout = None
        desc = _read_descriptor(dev)
        if desc:
            layout = parse_report_descriptor(desc)
            if layout is not None and (len(first) < layout.expected_len() or layout.parse(first) is None):
                layout = None  # descriptor doesn't match what the radio really sends
        if layout is None:
            layout = default_layout()
        inp = HidInput(hid, dev, info, layout, first, candidates=cands)
        if inp._decode(first) is None:
            report.append(("direct HID (hidapi)", "%s sent %d-byte reports that I don't understand" % (label, len(first))))
            _safe_close(dev)
            continue
        return inp
    return None


def _safe_close(dev):
    try:
        dev.close()
    except Exception:
        pass


# ---- pygame backend ----
def init_pygame():
    global _PYGAME
    if _PYGAME is not None:
        return _PYGAME
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    # Don't let SDL grab the Mac's input or open windows it doesn't need.
    os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
    import pygame
    pygame.display.init()
    pygame.joystick.init()
    _PYGAME = pygame
    return pygame


def list_names(pygame):
    names = []
    for i in range(pygame.joystick.get_count()):
        try:
            names.append(pygame.joystick.Joystick(i).get_name())
        except pygame.error:
            names.append("?")
    return names


def open_joystick(pygame, cfg, announce=True):
    pygame.event.pump()
    names = list_names(pygame)
    idx = pick_joystick_index(names, cfg["joystick_name_contains"])
    if idx is None:
        return None
    try:
        js = pygame.joystick.Joystick(idx)
        js.init()
    except pygame.error:
        return None
    if announce:
        print("Using joystick %d: %s  (%d axes, %d buttons)" % (
            idx, names[idx], js.get_numaxes(), js.get_numbuttons()))
    return js


def read_state(pygame, js):
    pump_keep_latest_motion(pygame)
    axes = [js.get_axis(i) for i in range(js.get_numaxes())]
    buttons = [js.get_button(i) for i in range(js.get_numbuttons())]
    hats = [js.get_hat(i) for i in range(js.get_numhats())]
    return axes, buttons, hats


def pump_keep_latest_motion(pygame):
    """Update joystick state but drop queued motion events so the queue can't grow forever."""
    try:
        pygame.event.pump()
        pygame.event.clear([pygame.JOYAXISMOTION, pygame.JOYBALLMOTION, pygame.JOYHATMOTION])
    except Exception:
        pass


def still_connected(pygame, js):
    try:
        if hasattr(js, "get_init") and not js.get_init():
            return False
        pump_keep_latest_motion(pygame)
        removed = getattr(pygame, "JOYDEVICEREMOVED", None)
        if removed is not None and pygame.event.get(removed):
            return False
        js.get_numaxes()
        js.get_axis(0) if js.get_numaxes() else 0
        return pygame.joystick.get_count() > 0
    except Exception:
        return False


class PygameInput:
    backend = "pygame"

    def __init__(self, pygame, js):
        self.pygame = pygame
        self.js = js

    def poll(self):
        if not still_connected(self.pygame, self.js):
            raise InputLost("joystick disconnected")
        try:
            return read_state(self.pygame, self.js)
        except Exception as e:
            raise InputLost(str(e) or "read error")

    def describe(self):
        try:
            return "Using pygame: %s (%d axes, %d buttons)" % (
                self.js.get_name(), self.js.get_numaxes(), self.js.get_numbuttons())
        except Exception:
            return "Using pygame joystick"

    def extra_lines(self):
        try:
            return ["Joysticks seen by pygame: " + ", ".join(
                "%d=%s" % (i, n) for i, n in enumerate(list_names(self.pygame)))]
        except Exception:
            return []

    def close(self):
        try:
            self.js.quit()
        except Exception:
            pass


def open_pygame_input(cfg, report):
    try:
        pygame = init_pygame()
    except Exception as e:
        report.append(("pygame", "not available: %s" % e))
        return None
    try:
        pygame.joystick.quit()
        pygame.joystick.init()
        js = open_joystick(pygame, cfg, announce=False)
        count = pygame.joystick.get_count()
    except Exception as e:
        report.append(("pygame", "error: %s" % e))
        return None
    if js is None:
        report.append(("pygame", "no joystick seen (SDL reports %d)" % count))
        return None
    return PygameInput(pygame, js)


# ---- picking a backend ----
def open_input(cfg, report=None, announce=True):
    """Try direct HID first, then pygame. Returns an input object or None.
    'report' (a list) collects what each backend said, for the 'why no joystick' message."""
    if report is None:
        report = []
    inp = None
    hid = _get_hid()
    if hid is None:
        report.append(("direct HID (hidapi)", "not installed or not usable (%s). Double-click run.command again to install it." % (
            _HID_ERROR or "unknown reason")))
    else:
        try:
            inp = open_hid_input(hid, cfg, report)
        except Exception as e:
            report.append(("direct HID (hidapi)", "error: %s" % e))
    if inp is None:
        try:
            inp = open_pygame_input(cfg, report)
        except Exception as e:
            report.append(("pygame", "error: %s" % e))
    if inp is not None and announce:
        print("Backend in use: %s" % inp.backend)
        print(inp.describe())
    return inp


def wait_for_input(cfg, diagnose=None, clock=None, opener=None):
    diagnose = diagnose or diagnose_no_joystick
    clock = clock or time.monotonic
    opener = opener or open_input
    announced = False
    started = clock()
    diagnosed_at = None
    while True:
        report = []
        inp = opener(cfg, report=report)
        if inp is not None:
            return inp
        if not announced:
            print("Waiting for the radio... Plug it in over USB-C and choose 'USB Joystick (HID)'. (Ctrl+C to quit)")
            announced = True
        now = clock()
        # after a few seconds with nothing found, explain why; repeat every 30 s
        if now - started >= 3.0 and (diagnosed_at is None or now - diagnosed_at >= 30.0):
            try:
                print(diagnose(cfg, report))
            except Exception as e:
                print("(Couldn't work out why: %s)" % e)
            diagnosed_at = now
        time.sleep(1.0)


# ---- moving the pointer ----
def get_display_rects():
    """Pixel rectangles (x0, y0, x1, y1), inclusive, of every active display, or None if unknown."""
    try:
        import Quartz
        _err, ids, count = Quartz.CGGetActiveDisplayList(16, None, None)
        rects = []
        for d in list(ids)[:count]:
            b = Quartz.CGDisplayBounds(d)
            rects.append((float(b.origin.x), float(b.origin.y),
                          float(b.origin.x + b.size.width - 1), float(b.origin.y + b.size.height - 1)))
        return rects or None
    except Exception:
        return None


def clamp_to_displays(x, y, rects):
    """Nearest point to (x, y) that is on a display. With no display info, returns it unchanged."""
    if not rects:
        return x, y
    best = None
    for x0, y0, x1, y1 in rects:
        cx, cy = min(max(x, x0), x1), min(max(y, y0), y1)
        d = (cx - x) ** 2 + (cy - y) ** 2
        if best is None or d < best[0]:
            best = (d, cx, cy)
    return best[1], best[2]


class CursorMover:
    """Moves the pointer by whole pixels and never asks for a spot off the screen.

    pynput's own relative move reads the pointer back from macOS every time and then asks for
    a position that can be past the screen edge; at the edges that reads back wrong or is
    ignored, so the pointer stuck or jumped. Here we remember where we put the pointer, keep
    every target on a display, and only re-read it if something else (a real mouse) moved it."""

    RESYNC_PX = 6.0
    REFRESH_SECS = 2.0

    def __init__(self, mouse, rects_fn=None, clock=None):
        self.mouse = mouse
        self.rects_fn = rects_fn if rects_fn is not None else get_display_rects
        self.clock = clock or time.monotonic
        self.rects = self.rects_fn()
        self._rects_at = self.clock()
        self.pos = None

    def reset(self):
        self.pos = None

    def _read(self):
        try:
            p = self.mouse.position
            return float(p[0]), float(p[1])
        except Exception:
            return None

    def move(self, dx, dy):
        """Move by (dx, dy) pixels. Returns the (dx, dy) actually applied."""
        now = self.clock()
        if now - self._rects_at > self.REFRESH_SECS:
            self._rects_at = now
            self.rects = self.rects_fn() or self.rects
        actual = self._read()
        if not self.rects or actual is None:
            self.mouse.move(dx, dy)   # no screen info: plain relative move
            return dx, dy
        if self.pos is None or abs(actual[0] - self.pos[0]) > self.RESYNC_PX \
                or abs(actual[1] - self.pos[1]) > self.RESYNC_PX:
            self.pos = clamp_to_displays(actual[0], actual[1], self.rects)
        nx, ny = clamp_to_displays(self.pos[0] + dx, self.pos[1] + dy, self.rects)
        ax, ay = nx - self.pos[0], ny - self.pos[1]
        if ax or ay:
            self.mouse.position = (nx, ny)
            self.pos = (nx, ny)
        return ax, ay


# ---- stick centre ----
def apply_center(v, c):
    """Shift a stick reading so its resting position c becomes 0, keeping full travel at +/-1."""
    if not c:
        return v
    d = v - c
    span = (1.0 - c) if d >= 0 else (1.0 + c)
    return _clamp(d / max(span, 0.3), -1.0, 1.0)


def capture_center(inp, cfg, duration=0.5, clock=None, sleep=None, say=print):
    """Average the cursor sticks for a moment at startup so a slightly off-centre stick doesn't drift."""
    clock = clock or time.monotonic
    ids = sorted(set([cfg["cursor_x_axis"], cfg["cursor_y_axis"]]))
    samples = {i: [] for i in ids}
    end = clock() + duration
    while True:
        axes = inp.poll()[0]
        for i in ids:
            if 0 <= i < len(axes):
                samples[i].append(axes[i])
        if clock() >= end:
            break
        (sleep or time.sleep)(0.01)
    centers, notes = {}, []
    for i in ids:
        vals = samples[i]
        if not vals:
            continue
        mean = sum(vals) / len(vals)
        if max(vals) - min(vals) > 0.1 or abs(mean) > 0.35:
            notes.append("axis %d not at rest, using 0" % i)
            centers[i] = 0.0
        else:
            centers[i] = mean
            notes.append("axis %d centre %+.2f" % (i, mean))
    say("Stick centre recorded (keep the sticks untouched at start): " + ", ".join(notes))
    return centers


# ------------------------------------------------------------------ show ----
def run_show(cfg):
    print("SHOW MODE - move one stick or flip one switch at a time and note the number that changes.")
    print("Axes are numbered from 0. Buttons are numbered from 0. Ctrl+C to quit.\n")
    inp = None
    try:
        while True:
            if inp is None:
                inp = wait_for_input(cfg)
            try:
                axes, buttons, hats = inp.poll()
            except InputLost:
                print("\nRadio disconnected.")
                inp.close()
                inp = None
                continue
            ax = "  ".join("%d:%+.2f" % (i, v) for i, v in enumerate(axes))
            pressed = [str(i) for i, b in enumerate(buttons) if b]
            line = "[%s] AXES  %s   |  BUTTONS PRESSED: %s" % (
                inp.backend, ax, ",".join(pressed) if pressed else "-")
            if hats:
                line += "  | HATS: " + " ".join(str(h) for h in hats)
            sys.stdout.write("\r\033[K" + line)
            sys.stdout.flush()
            time.sleep(0.05)
    except KeyboardInterrupt:
        print("\nBye.")
    finally:
        if inp is not None:
            inp.close()


def run_list(cfg):
    report = []
    inp = open_input(cfg, report=report, announce=False)
    if inp is None:
        print("No joysticks found.")
        print(diagnose_no_joystick(cfg, report))
        return
    try:
        print("Backend in use: %s" % inp.backend)
        print(inp.describe())
        for line in inp.extra_lines():
            print(line)
    finally:
        inp.close()


# ------------------------------------------------------ live control ----
def detect_learn(base_axes, base_buttons, axes, buttons, exclude_axes=(), min_change=0.6, thr=0.5):
    """Which switch did the user just flip? Compares with how things were when learning began.
    Returns "b3" (button 3), "a2" (axis 2, high side), "a2-" (axis 2, low side) or None."""
    for i, v in enumerate(buttons):
        was = bool(base_buttons[i]) if i < len(base_buttons) else False
        if v and not was:
            return "b%d" % i
    best = None
    for i, v in enumerate(axes):
        if i in exclude_axes or i >= len(base_axes):
            continue
        change = v - base_axes[i]
        if abs(change) >= min_change and abs(v) >= thr:
            if best is None or abs(change) > best[0]:
                best = (abs(change), i, v)
    if best is not None:
        return ("a%d" % best[1]) if best[2] > 0 else ("a%d-" % best[1])
    return None


class ControlState:
    """Shared between the mouse loop (one thread) and the settings page (other threads).

    Settings are replaced as a whole dict, never edited in place, so the loop always
    sees a complete, consistent set. 'version' goes up each time they change."""

    LEARN_SECONDS = 15.0

    def __init__(self, cfg, clock=None):
        self.lock = threading.RLock()
        self.clock = clock or time.monotonic
        self._cfg = dict(cfg)
        self.version = 0
        self.paused = False
        self.connected = False
        self.backend = None
        self.device = None
        self.axes = []
        self.buttons = []
        self.enabled = False
        self._recenter = False
        self.learn_target = None
        self.learn_deadline = 0.0
        self.learn_base = None
        self.learn_id = 0
        self.learn_result = None

    @property
    def cfg(self):
        return self._cfg

    def set_cfg(self, cfg):
        with self.lock:
            self._cfg = dict(cfg)
            self.version += 1

    def set_paused(self, paused=None):
        with self.lock:
            self.paused = (not self.paused) if paused is None else bool(paused)
            return self.paused

    def set_connection(self, connected, backend=None, device=None):
        with self.lock:
            self.connected = bool(connected)
            self.backend = backend if connected else None
            self.device = device if connected else None
            if not connected:
                self.axes, self.buttons, self.enabled = [], [], False

    def publish(self, axes, buttons, enabled):
        with self.lock:
            self.axes = list(axes)
            self.buttons = [int(bool(b)) for b in buttons]
            self.enabled = bool(enabled)

    def request_recenter(self):
        with self.lock:
            self._recenter = True

    def take_recenter(self):
        with self.lock:
            r, self._recenter = self._recenter, False
            return r

    # learn mode: "press the switch on your radio"
    def start_learn(self, target, seconds=None):
        with self.lock:
            self.learn_target = target
            self.learn_deadline = self.clock() + (seconds or self.LEARN_SECONDS)
            self.learn_base = None
            self.learn_result = None

    def cancel_learn(self):
        with self.lock:
            self.learn_target = None
            self.learn_base = None

    @property
    def learning(self):
        return self.learn_target is not None

    def learn_seconds_left(self):
        with self.lock:
            if self.learn_target is None:
                return 0.0
            return max(0.0, self.learn_deadline - self.clock())

    def learn_step(self, axes, buttons, exclude_axes=()):
        """Called by the loop every tick while learning. Returns the finished result or None."""
        with self.lock:
            if self.learn_target is None:
                return None
            if self.learn_base is None:
                self.learn_base = (list(axes), list(buttons))
                return None
            found = detect_learn(self.learn_base[0], self.learn_base[1], axes, buttons, exclude_axes)
            timed_out = self.clock() >= self.learn_deadline
            if found is None and not timed_out:
                return None
            self.learn_id += 1
            self.learn_result = {"id": self.learn_id, "target": self.learn_target,
                                 "value": found, "timeout": found is None}
            self.learn_target = None
            self.learn_base = None
            return self.learn_result

    def snapshot(self):
        with self.lock:
            return {
                "connected": self.connected, "backend": self.backend, "device": self.device,
                "paused": self.paused, "enabled": self.enabled,
                "axes": list(self.axes), "buttons": list(self.buttons),
                "learn_target": self.learn_target, "learn_result": self.learn_result,
                "version": self.version,
            }


# ------------------------------------------------------------------- run ----
def run_mouse(cfg, state=None):
    try:
        from pynput.mouse import Controller, Button
    except Exception as e:
        print("Could not load mouse control (pynput): %s" % e)
        return 1
    mouse = Controller()
    mover = CursorMover(mouse)
    state = state if state is not None else ControlState(cfg)
    cfg = state.cfg
    seen_version = state.version

    def derive(c):
        """Everything worked out from the settings. Redone whenever they change."""
        click = []
        for name, btn in (("left_click", Button.left), ("right_click", Button.right)):
            srcs = [parse_source(c.get(name)), parse_source(c.get(name + "_alt"))]
            click.append((name, btn, [x for x in srcs if x is not None]))
        return (parse_source(c.get("enable_switch")), parse_source(c.get("scroll_enable")),
                float(c.get("axis_threshold", 0.5)), click, 1.0 / c["update_rate_hz"])

    enable_src, scroll_src, thr, click_map, period = derive(cfg)

    print("Pocket Mouse running.")
    print("  Move cursor: right stick (Mode 2 aileron/elevator = axes %s / %s)" % (
        cfg["cursor_x_axis"], cfg["cursor_y_axis"]))
    for name, _btn, srcs in click_map:
        print("  %s: %s" % (name.replace("_", " ").capitalize(),
                            " or ".join(describe_source(s) for s in srcs) if srcs else "not set"))
    print("  Scroll: axis %s%s" % (cfg["scroll_axis"],
                                  " OFF (no scroll switch set)" if scroll_src is None
                                  else " while " + describe_source(scroll_src) + " is on"))
    if enable_src is None:
        print("  Mouse control: always ON (no enable switch set). Ctrl+C to quit.")
    else:
        print("  Mouse control on/off: %s. Ctrl+C to quit." % describe_source(enable_src))
    print("Press Ctrl+C in this window to stop.")

    inp = None
    centers = {}
    edges = {name: Edge() for name, _b, _s in click_map}
    held = {name: False for name, _b, _s in click_map}
    frac_x = frac_y = 0.0
    scroll_acc = 0.0
    last_enabled = None
    last = time.monotonic()

    def release_all():
        for name, btn, _s in click_map:
            if held[name]:
                try:
                    mouse.release(btn)
                except Exception:
                    pass
                held[name] = False
            edges[name].down = False

    try:
        while True:
            if state.version != seen_version:
                old_cfg, cfg, seen_version = cfg, state.cfg, state.version
                enable_src, scroll_src, thr, click_map, period = derive(cfg)
                print("\nSettings updated.")
                if inp is not None and cfg.get("auto_center", True) and (
                        (old_cfg["cursor_x_axis"], old_cfg["cursor_y_axis"]) !=
                        (cfg["cursor_x_axis"], cfg["cursor_y_axis"])):
                    state.request_recenter()
            if inp is None:
                state.set_connection(False)
                inp = wait_for_input(state.cfg)
                cfg = state.cfg
                state.set_connection(True, getattr(inp, "backend", None), inp.describe())
                centers = {}
                if cfg.get("auto_center", True):
                    try:
                        centers = capture_center(inp, cfg)
                    except InputLost:
                        inp.close()
                        inp = None
                        continue
                last = time.monotonic()
                frac_x = frac_y = scroll_acc = 0.0
                mover.reset()
            try:
                axes, buttons, _hats = inp.poll()
            except InputLost as e:
                print("\nRadio disconnected (%s). Releasing mouse buttons." % e)
                release_all()
                state.set_connection(False)
                inp.close()
                inp = None
                last_enabled = None
                continue

            now = time.monotonic()
            dt = min(MAX_DT, max(0.0, now - last))
            last = now

            if state.take_recenter():
                try:
                    centers = capture_center(inp, cfg)
                except InputLost:
                    continue
                last = time.monotonic()
                continue
            learning = state.learning
            if learning:
                state.learn_step(axes, buttons, (cfg["cursor_x_axis"], cfg["cursor_y_axis"]))
            enabled = (not state.paused) and (
                True if enable_src is None else source_active(enable_src, axes, buttons, thr))
            state.publish(axes, buttons, enabled and not learning)
            if learning:
                release_all()
            if enabled != last_enabled:
                print("\nMouse control %s" % ("ON" if enabled else "OFF"))
                if not enabled:
                    release_all()
                last_enabled = enabled

            if enabled and not learning:
                def axis(i):
                    return axes[i] if isinstance(i, int) and 0 <= i < len(axes) else 0.0

                cxi, cyi = cfg["cursor_x_axis"], cfg["cursor_y_axis"]
                x = apply_center(axis(cxi), centers.get(cxi, 0.0))
                y = apply_center(axis(cyi), centers.get(cyi, 0.0))
                scroll_on = scroll_src is None or source_active(scroll_src, axes, buttons, thr)
                vx, vy = cursor_velocity(x, y, cfg)
                frac_x += vx * dt
                frac_y += vy * dt
                mx, my = int(frac_x), int(frac_y)
                if mx or my:
                    frac_x -= mx
                    frac_y -= my
                    ax, ay = mover.move(mx, my)
                    if ax != mx:      # hit the edge of the screen: don't wind up more movement
                        frac_x = 0.0
                    if ay != my:
                        frac_y = 0.0

                if scroll_src is not None and scroll_on:
                    s = shape(axis(cfg["scroll_axis"]), cfg["scroll_deadzone"], cfg["expo"])
                    if cfg.get("invert_scroll"):
                        s = -s
                    scroll_acc += scroll_delta(s, cfg, dt)
                    lines = int(scroll_acc)
                    if lines:
                        scroll_acc -= lines
                        mouse.scroll(0, lines)
                else:
                    scroll_acc = 0.0

                for name, btn, srcs in click_map:
                    down = any(source_active(s, axes, buttons, thr) for s in srcs)
                    if edges[name].update(down):
                        if down:
                            mouse.press(btn)
                            held[name] = True
                        else:
                            mouse.release(btn)
                            held[name] = False

            # keep the loop steady
            sleep = period - (time.monotonic() - now)
            if sleep > 0:
                time.sleep(sleep)
    except KeyboardInterrupt:
        pass
    finally:
        release_all()
        state.set_connection(False)
        if inp is not None:
            inp.close()
        print("\nStopped.")
    return 0


def start_settings_ui(state, config_path, open_browser=True, port_file=None):
    """Start the settings page. Returns the server, or None if it couldn't start (the mouse still works)."""
    try:
        import pm_settings
        server = pm_settings.SettingsServer(sys.modules[__name__], state, config_path, port_file=port_file)
        url = server.start()
    except Exception as e:
        print("(The settings page couldn't start: %s. Pocket Mouse still works; edit config.json instead.)" % e)
        return None
    print("")
    print("  Settings page: %s" % url)
    print("  (It opens in your browser. Change speed, buttons and more there.)")
    print("")
    if open_browser:
        pm_settings.open_in_browser(url)
    return server


def main(argv=None):
    ap = argparse.ArgumentParser(description="Control the mouse with a RadioMaster Pocket radio.")
    ap.add_argument("--show", action="store_true", help="print live axis values and pressed buttons")
    ap.add_argument("--list", action="store_true", help="list connected joysticks")
    ap.add_argument("--config", default=DEFAULT_CONFIG, help="path to config.json")
    ap.add_argument("--check-accessibility", action="store_true",
                    help="only check/request macOS Accessibility permission, then exit")
    ap.add_argument("--check-input", action="store_true",
                    help="only check/request macOS Input Monitoring permission, then exit")
    ap.add_argument("--version", action="store_true", help="print version and exit")
    ap.add_argument("--ui", action="store_true",
                    help="serve the settings page on 127.0.0.1 and open it in your browser")
    ap.add_argument("--no-browser", action="store_true", help="with --ui: don't open the browser")
    ap.add_argument("--port-file", default=None, help="with --ui: write the settings page port here")
    args = ap.parse_args(argv)
    print(VERSION)
    if args.version:
        return 0
    if args.check_input or args.check_accessibility:
        try:
            if args.check_input:
                ensure_input_monitoring()
            if args.check_accessibility:
                ensure_accessibility()
        except KeyboardInterrupt:
            return 1
        return 0
    # Reading the radio needs Input Monitoring, so check it in every mode.
    try:
        ensure_input_monitoring()
    except KeyboardInterrupt:
        return 1
    cfg = load_config(args.config)
    if args.list:
        run_list(cfg)
        return 0
    if args.show:
        run_show(cfg)
        return 0
    state = None
    server = None
    if args.ui:
        import signal
        # Make Ctrl+C / "Quit" / closing the window all stop cleanly (release the buttons).
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, signal.default_int_handler)
            except (ValueError, OSError):
                pass
        state = ControlState(cfg)
        server = start_settings_ui(state, args.config, open_browser=not args.no_browser,
                                   port_file=args.port_file)
    try:
        try:
            ensure_accessibility()
        except KeyboardInterrupt:
            return 1
        return run_mouse(cfg) if state is None else run_mouse(cfg, state)
    except KeyboardInterrupt:
        return 0
    finally:
        if server is not None:
            server.stop()


if __name__ == "__main__":
    sys.exit(main())
