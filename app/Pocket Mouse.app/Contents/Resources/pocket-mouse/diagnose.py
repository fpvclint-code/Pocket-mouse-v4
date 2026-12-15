"""Startup check printed in the Terminal window. Never stops Pocket Mouse."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def main():
    try:
        import pocket_mouse as pm
    except Exception as e:
        print("Couldn't run the check: %s" % e)
        return 0
    path = sys.argv[1] if len(sys.argv) > 1 else pm.DEFAULT_CONFIG
    try:
        cfg = pm.load_config(path)
    except Exception:
        cfg = None

    if sys.platform != "darwin":
        print("Check skipped (not a Mac).")
        return 0

    # Accessibility (lets Pocket Mouse move the mouse)
    try:
        trusted = pm.macos_accessibility_trusted(prompt=False)
    except Exception:
        trusted = None
    if trusted is True:
        print("Accessibility permission: OK")
    elif trusted is False:
        print("Accessibility permission: NOT ON. The cursor won't move.")
        print("  Turn on Terminal in System Settings > Privacy & Security > Accessibility.")
    else:
        print("Accessibility permission: couldn't check")

    # Input Monitoring (lets Pocket Mouse read the radio)
    status = None
    devices = None
    try:
        hid = pm.MacHID()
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
    if status is not None:
        print("Input Monitoring permission: %s" % {0: "OK", 1: "NOT ON", 2: "NOT ON yet"}.get(status, status))
        if status != 0:
            print("  Turn on Terminal in System Settings > Privacy & Security > Input Monitoring,")
            print("  then quit Terminal completely with Command-Q and open Pocket Mouse again.")

    # Radio
    hits = pm.find_radio_devices(devices, cfg) if devices is not None else []
    if hits:
        names = ", ".join(sorted(set((d.get("name") or "radio") for d in hits)))
        print("Radio: found (%s)" % names)
    else:
        print("Radio: not found. Plug in the radio and choose USB Joystick.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
