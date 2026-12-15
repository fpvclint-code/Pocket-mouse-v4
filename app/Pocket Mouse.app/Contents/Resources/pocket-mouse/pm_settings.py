"""Pocket Mouse settings page: a small web server on 127.0.0.1 (standard library only).

Serves a settings page, a JSON API for it, and applies changes to the running mouse
loop through a ControlState (see pocket_mouse.py). Changes are also saved to config.json.
"""
import json
import math
import os
import re
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PORTS = tuple(range(8765, 8775))
MAX_AXIS = 15

# What the page shows. Every key here is a setting the engine really uses.
# kind: slider | toggle | axis | source | text.   min/max = what is accepted.
# smin/smax = the range of the slider on the page (defaults to min/max).
SCHEMA = [
    {"key": "cursor_x_axis", "group": "cursor", "kind": "axis", "label": "Pointer left/right axis",
     "hint": "Which stick channel moves the pointer sideways. The right stick is usually axis 0."},
    {"key": "cursor_y_axis", "group": "cursor", "kind": "axis", "label": "Pointer up/down axis",
     "hint": "Which stick channel moves the pointer up and down. The right stick is usually axis 1."},
    {"key": "invert_cursor_x", "group": "cursor", "kind": "toggle", "label": "Flip left/right",
     "hint": "Turn on if the pointer goes the wrong way sideways."},
    {"key": "invert_cursor_y", "group": "cursor", "kind": "toggle", "label": "Flip up/down",
     "hint": "Turn on if pushing the stick up moves the pointer down."},
    {"key": "max_speed_px_per_sec", "group": "cursor", "kind": "slider", "label": "Top speed",
     "hint": "How fast the pointer moves with the stick pushed all the way. Higher is faster.",
     "min": 100, "max": 8000, "smin": 200, "smax": 4000, "step": 50, "unit": " px/s", "int": True},
    {"key": "deadzone", "group": "cursor", "kind": "slider", "label": "Dead zone",
     "hint": "How far you push before the pointer starts to move. Raise it if the pointer drifts on its own.",
     "min": 0, "max": 0.9, "smax": 0.5, "step": 0.01, "percent": True},
    {"key": "expo", "group": "cursor", "kind": "slider", "label": "Curve (expo)",
     "hint": "0 = steady. Higher = gentle near the middle for precise aiming, fast near the ends.",
     "min": 0, "max": 1, "step": 0.05, "percent": True},

    {"key": "scroll_enable", "group": "scroll", "kind": "source", "label": "Scroll switch",
     "hint": "Scrolling only works while this switch is on. Not set = scrolling is off."},
    {"key": "scroll_axis", "group": "scroll", "kind": "axis", "label": "Scroll stick axis",
     "hint": "Which stick channel scrolls. Usually axis 3 (left stick, sideways)."},
    {"key": "scroll_speed_lines_per_sec", "group": "scroll", "kind": "slider", "label": "Scroll speed",
     "hint": "How many lines per second at full stick.",
     "min": 1, "max": 200, "smax": 100, "step": 1, "unit": " lines/s", "int": True},
    {"key": "scroll_deadzone", "group": "scroll", "kind": "slider", "label": "Scroll dead zone",
     "hint": "How far you push before scrolling starts.",
     "min": 0, "max": 0.9, "smax": 0.5, "step": 0.01, "percent": True},
    {"key": "invert_scroll", "group": "scroll", "kind": "toggle", "label": "Flip scroll direction",
     "hint": "Turn on if scrolling goes the wrong way."},

    {"key": "left_click", "group": "buttons", "kind": "source", "label": "Left click",
     "hint": "Hold it and move the stick to drag. Pick a switch, or use Learn and flip it on your radio."},
    {"key": "left_click_alt", "group": "buttons", "kind": "source", "label": "Left click (second switch)",
     "hint": "Optional. A second switch that also left-clicks."},
    {"key": "right_click", "group": "buttons", "kind": "source", "label": "Right click",
     "hint": "The switch that right-clicks."},
    {"key": "right_click_alt", "group": "buttons", "kind": "source", "label": "Right click (second switch)",
     "hint": "Optional. A second switch that also right-clicks."},
    {"key": "enable_switch", "group": "buttons", "kind": "source", "label": "Mouse on/off switch",
     "hint": "The mouse only works while this switch is on. Not set = always on."},
    {"key": "axis_threshold", "group": "buttons", "kind": "slider", "label": "Switch sensitivity",
     "hint": "How far an axis-type switch must move to count as on. Lower = triggers sooner.",
     "min": 0.1, "max": 0.95, "step": 0.05, "percent": True},

    {"key": "update_rate_hz", "group": "advanced", "kind": "slider", "label": "Update rate",
     "hint": "How many times per second the radio is read. 125 is smooth; leave it unless you know why.",
     "min": 20, "max": 500, "smin": 30, "smax": 250, "step": 5, "unit": " Hz", "int": True},
    {"key": "auto_center", "group": "advanced", "kind": "toggle", "label": "Auto-center sticks",
     "hint": "Measures where the pointer stick rests when it connects, so a slightly off-center stick doesn't drift."},
    {"key": "joystick_name_contains", "group": "advanced", "kind": "text", "label": "Radio name contains",
     "hint": "Words that identify your radio, separated by commas. Applies the next time the radio connects."},
]
BY_KEY = {item["key"]: item for item in SCHEMA}
SOURCE_RE = re.compile(r"^(?:b?(\d{1,3})|a(\d{1,2})([+-]?))$")


class ValidationError(Exception):
    pass


def normalise_source(value):
    """A button or switch setting, tidied: None, a button number, "a2" or "a2-". Raises ValidationError."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValidationError("pick a button or axis, or Not set")
    if isinstance(value, (int, float)):
        if value != int(value) or not 0 <= int(value) < 128:
            raise ValidationError("button number must be 0 to 127")
        return int(value)
    if not isinstance(value, str):
        raise ValidationError("not a button or axis")
    s = value.strip().lower()
    if s in ("", "none", "null", "off"):
        return None
    m = SOURCE_RE.match(s)
    if not m:
        raise ValidationError("%r isn't a button (like b3) or axis switch (like a2 or a2-)" % value)
    if m.group(1) is not None:
        n = int(m.group(1))
        if n >= 128:
            raise ValidationError("button number must be 0 to 127")
        return n
    n = int(m.group(2))
    if n > MAX_AXIS:
        raise ValidationError("axis number must be 0 to %d" % MAX_AXIS)
    return "a%d%s" % (n, "-" if m.group(3) == "-" else "")


def _number(value, item):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError("must be a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValidationError("must be a number")
    if value < item["min"] or value > item["max"]:
        raise ValidationError("must be between %g and %g" % (item["min"], item["max"]))
    if item.get("int"):
        return int(round(value))
    return round(float(value), 4)


def validate_value(item, value):
    kind = item["kind"]
    if kind == "slider":
        return _number(value, item)
    if kind == "toggle":
        if not isinstance(value, bool):
            raise ValidationError("must be on or off")
        return value
    if kind == "axis":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
            raise ValidationError("must be a whole axis number")
        if not 0 <= int(value) <= MAX_AXIS:
            raise ValidationError("axis number must be 0 to %d" % MAX_AXIS)
        return int(value)
    if kind == "source":
        return normalise_source(value)
    if kind == "text":
        if isinstance(value, str):
            value = [v.strip() for v in value.split(",")]
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValidationError("must be a list of words")
        words = [v.strip() for v in value if v.strip()]
        if not words:
            raise ValidationError("needs at least one word")
        if len(words) > 8 or any(len(w) > 40 for w in words):
            raise ValidationError("too many or too long")
        return words
    raise ValidationError("unsupported")


def validate_updates(updates, current):
    """Returns (new_settings, errors). If there are any errors, nothing should be applied."""
    errors = {}
    new = dict(current)
    if not isinstance(updates, dict) or not updates:
        return new, {"_": "nothing to change"}
    for key, value in updates.items():
        item = BY_KEY.get(key)
        if item is None:
            errors[key] = "not a setting Pocket Mouse has"
            continue
        try:
            new[key] = validate_value(item, value)
        except ValidationError as e:
            errors[key] = str(e)
    if not errors and new["cursor_x_axis"] == new["cursor_y_axis"]:
        errors["cursor_y_axis"] = "must be a different axis from the left/right one"
    return new, errors


def save_config(path, cfg, defaults_order):
    """Write settings to config.json (keeps any "_help" notes). Atomic. Returns None or an error text."""
    notes = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            old = json.load(f)
        if isinstance(old, dict):
            notes = {k: v for k, v in old.items() if k.startswith("_")}
    except (OSError, ValueError):
        pass
    data = dict(notes)
    for k in defaults_order:
        if k in cfg:
            data[k] = cfg[k]
    for k in cfg:
        if k not in data and not k.startswith("_"):
            data[k] = cfg[k]
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except OSError as e:
        return str(e)
    return None


class Settings:
    """Validates changes, applies them to the running loop, saves them. Safe to call from any thread."""

    def __init__(self, pm, state, config_path):
        self.pm = pm
        self.state = state
        self.path = config_path
        self.lock = threading.Lock()

    def public_config(self, cfg=None):
        cfg = cfg or self.state.cfg
        keys = [i["key"] for i in SCHEMA]
        return {k: cfg.get(k) for k in keys}

    def _commit(self, new):
        self.pm._sanitise(new)
        self.state.set_cfg(new)
        err = save_config(self.path, new, list(self.pm.DEFAULTS))
        return err

    def update(self, updates):
        """Returns {"ok", "errors", "config", "saved", "save_error"}."""
        with self.lock:
            new, errors = validate_updates(updates, self.state.cfg)
            if errors:
                return {"ok": False, "errors": errors, "config": self.public_config(),
                        "saved": False, "save_error": None}
            err = self._commit(new)
            return {"ok": True, "errors": {}, "config": self.public_config(),
                    "saved": err is None, "save_error": err}

    def reset(self):
        with self.lock:
            new = dict(self.state.cfg)
            for item in SCHEMA:
                new[item["key"]] = json.loads(json.dumps(self.pm.DEFAULTS[item["key"]]))
            err = self._commit(new)
            return {"ok": True, "errors": {}, "config": self.public_config(),
                    "saved": err is None, "save_error": err}


def open_in_browser(url):
    try:
        return webbrowser.open(url)
    except Exception:
        return False


def default_permissions(pm):
    """{'accessibility': 'ok'|'off'|'unknown', 'input_monitoring': ...}, cheap enough to call every few seconds."""
    out = {}
    try:
        t = pm.macos_accessibility_trusted(prompt=False)
        out["accessibility"] = "ok" if t is True else ("off" if t is False else "unknown")
    except Exception:
        out["accessibility"] = "unknown"
    try:
        st = pm.input_monitoring_status()
        out["input_monitoring"] = "ok" if st == 0 else ("off" if st in (1, 2) else "unknown")
    except Exception:
        out["input_monitoring"] = "unknown"
    return out


class SettingsServer:
    def __init__(self, pm, state, config_path, ports=DEFAULT_PORTS, host="127.0.0.1", port_file=None,
                 perm_fn=None, quit_fn=None):
        self.pm = pm
        self.state = state
        self.settings = Settings(pm, state, config_path)
        self.ports = list(ports)
        self.host = host
        self.port_file = port_file
        self.perm_fn = perm_fn or (lambda: default_permissions(pm))
        self.quit_fn = quit_fn or self._default_quit
        self.token = secrets.token_urlsafe(16)
        self.httpd = None
        self.port = None
        self._perm_cache = (0.0, {})
        self._perm_lock = threading.Lock()

    # -- helpers
    @staticmethod
    def _default_quit():
        import signal
        os.kill(os.getpid(), signal.SIGINT)

    def permissions(self):
        with self._perm_lock:
            at, val = self._perm_cache
            if time.monotonic() - at > 3.0:
                try:
                    val = self.perm_fn()
                except Exception:
                    val = {"accessibility": "unknown", "input_monitoring": "unknown"}
                self._perm_cache = (time.monotonic(), val)
            return val

    def state_json(self):
        snap = self.state.snapshot()
        result = snap["learn_result"]
        return {
            "app": getattr(self.pm, "VERSION", "Pocket Mouse"),
            "connected": snap["connected"], "backend": snap["backend"], "device": snap["device"],
            "paused": snap["paused"], "enabled": snap["enabled"],
            "axes": [round(a, 3) for a in snap["axes"]], "buttons": snap["buttons"],
            "config": self.settings.public_config(),
            "permissions": self.permissions(),
            "learn": {"target": snap["learn_target"], "seconds_left": round(self.state.learn_seconds_left(), 1),
                      "result": result},
        }

    def page(self):
        with open(os.path.join(HERE, "settings.html"), "r", encoding="utf-8") as f:
            return f.read().replace("__TOKEN__", self.token)

    def start(self):
        outer = self
        allowed_hosts = set()

        class Handler(BaseHTTPRequestHandler):
            server_version = "PocketMouse"
            protocol_version = "HTTP/1.0"

            def log_message(self, *a):
                pass

            def _send(self, code, body, ctype="application/json"):
                if isinstance(body, (dict, list)):
                    body = json.dumps(body)
                if isinstance(body, str):
                    body = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _host_ok(self):
                return (self.headers.get("Host") or "").lower() in allowed_hosts

            def do_GET(self):
                if not self._host_ok():
                    return self._send(403, {"error": "bad host"})
                path = self.path.split("?", 1)[0]
                try:
                    if path in ("/", "/index.html"):
                        return self._send(200, outer.page(), "text/html; charset=utf-8")
                    if path == "/api/state":
                        return self._send(200, outer.state_json())
                    if path == "/api/schema":
                        return self._send(200, SCHEMA)
                    if path == "/api/ping":
                        return self._send(200, {"ok": True, "app": "pocket-mouse"})
                    if path in ("/icon.png", "/favicon.ico"):
                        with open(os.path.join(HERE, "icon.png"), "rb") as f:
                            return self._send(200, f.read(), "image/png")
                except FileNotFoundError:
                    return self._send(404, {"error": "missing file"})
                except Exception as e:
                    return self._send(500, {"error": str(e)})
                return self._send(404, {"error": "not found"})

            def do_POST(self):
                if not self._host_ok():
                    return self._send(403, {"error": "bad host"})
                origin = self.headers.get("Origin")
                if origin and origin.lower() not in {"http://" + h for h in allowed_hosts}:
                    return self._send(403, {"error": "bad origin"})
                if self.headers.get("X-PM-Token") != outer.token:
                    return self._send(403, {"error": "bad token - reload the page"})
                if "application/json" not in (self.headers.get("Content-Type") or ""):
                    return self._send(415, {"error": "send JSON"})
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 20000:
                        return self._send(413, {"error": "too big"})
                    body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                    if not isinstance(body, dict):
                        raise ValueError("not an object")
                except (ValueError, UnicodeDecodeError):
                    return self._send(400, {"error": "bad JSON"})
                path = self.path.split("?", 1)[0]
                try:
                    return self._post(path, body)
                except Exception as e:
                    return self._send(500, {"error": str(e)})

            def _post(self, path, body):
                st = outer.state
                if path == "/api/config":
                    res = outer.settings.update(body.get("updates"))
                    return self._send(200 if res["ok"] else 400, res)
                if path == "/api/reset":
                    return self._send(200, outer.settings.reset())
                if path == "/api/pause":
                    p = body.get("paused")
                    return self._send(200, {"ok": True, "paused": st.set_paused(p if isinstance(p, bool) else None)})
                if path == "/api/learn":
                    if body.get("cancel"):
                        st.cancel_learn()
                        return self._send(200, {"ok": True})
                    target = body.get("target")
                    item = BY_KEY.get(target)
                    if item is None or item["kind"] != "source":
                        return self._send(400, {"ok": False, "error": "can't learn that setting"})
                    if not st.connected:
                        return self._send(409, {"ok": False, "error": "The radio isn't connected yet."})
                    st.start_learn(target)
                    return self._send(200, {"ok": True})
                if path == "/api/recenter":
                    st.request_recenter()
                    return self._send(200, {"ok": True})
                if path == "/api/quit":
                    self._send(200, {"ok": True})
                    threading.Timer(0.3, outer.quit_fn).start()
                    return
                return self._send(404, {"error": "not found"})

        last_err = None
        for port in self.ports:
            try:
                self.httpd = ThreadingHTTPServer((self.host, port), Handler)
                break
            except OSError as e:
                last_err = e
        if self.httpd is None:
            raise OSError("no free port for the settings page (%s)" % last_err)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        allowed_hosts.update(["127.0.0.1:%d" % self.port, "localhost:%d" % self.port])
        threading.Thread(target=self.httpd.serve_forever, name="pocket-mouse-settings", daemon=True).start()
        if self.port_file:
            try:
                with open(self.port_file, "w") as f:
                    f.write(str(self.port))
            except OSError:
                pass
        return self.url

    @property
    def url(self):
        return "http://127.0.0.1:%d/" % self.port

    def stop(self):
        if self.httpd is not None:
            try:
                threading.Thread(target=self.httpd.shutdown, daemon=True).start()
                self.httpd.server_close()
            except Exception:
                pass
            self.httpd = None
        if self.port_file:
            try:
                os.remove(self.port_file)
            except OSError:
                pass
