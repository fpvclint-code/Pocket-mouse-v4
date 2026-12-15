# Pocket Mouse (v6)

**New in v6: a settings page.** Run with `--ui` (the Mac app does this for you) and Pocket Mouse serves a page on
http://127.0.0.1:8765 (next free port if that one is busy) and opens it in your browser. It shows your sticks live, and
lets you change speed, curve, dead zone, flips, scrolling and every button/switch mapping (with a "Learn" button) while
it runs. Changes apply instantly and are saved to config.json. Without `--ui` nothing changes: run.command still works.


Use your RadioMaster Pocket radio to move the mouse on your Mac Mini.

## 1. Set up the radio

1. Turn the radio on and pick the model you want to use (a spare or sim model is a good idea).
2. Plug the radio into the Mac with a USB-C cable. Use the **top USB-C port** (the one used for simulators), and make sure the cable carries data, not just power.
3. When the radio asks what USB mode to use, pick **USB Joystick (HID)**.
4. Check the joystick mode: press **MDL**, and on the **Model Setup** page find **USB Joystick**. **Classic** is fine.
   - In Classic mode, channels 1-8 come through as axes (sticks) and channels 9-32 come through as buttons. A switch only shows up as a button if it is mixed onto channel 9 or higher. If a switch is on channels 5-8 it shows up as an axis instead. That still works here (see "Switches that show up as axes" below).
   - In **Advanced** mode you can set each channel's mode to **Btn** so any switch becomes a button.
   - If you change the joystick settings, unplug and replug the USB cable.
5. To make the switches work as clicks, make sure they are mixed to channels. Press **MDL** and go to the **Mixes** page. If a switch isn't on any channel, add a mix: pick an empty channel (CH9 or higher is best), set the source to that switch (for example SE), and set weight to 100.
6. Calibrate the sticks if the pointer drifts: long-press **SYS**, go to **Hardware**, then **Calibration**, and follow the steps.

## 2. Set up the Mac (first time only)

1. Double-click **setup.command**. A Terminal window opens, installs what's needed (it needs internet the first time), and starts Pocket Mouse.
   - If macOS says the file "can't be opened because it is from an unidentified developer", right-click (or Control-click) it, choose **Open**, then **Open** again. You only have to do this once per file.
   - If it says Python 3 is missing, install it from https://www.python.org/downloads/ and try again.
2. Pocket Mouse needs two macOS permissions. For each one, macOS shows a prompt and adds **Terminal** to the list, and Pocket Mouse opens the right settings page for you.
   - **Input Monitoring** lets Pocket Mouse see the radio. If it's off, no joystick is found even though the radio is plugged in. Turn **Terminal** on in **System Settings > Privacy & Security > Input Monitoring**. Then **quit Terminal completely with Command-Q** (choose **Quit & Reopen** if asked) and double-click **run.command** again. This permission only starts working after Terminal is fully restarted.
   - **Accessibility** lets Pocket Mouse move the mouse. Turn **Terminal** on in **System Settings > Privacy & Security > Accessibility**. Pocket Mouse notices when this one is on and starts by itself. If it doesn't, close the window and double-click **run.command** again.
   - If Terminal isn't in one of the lists, see Troubleshooting below.

After that, double-click **run.command** to start it, and press **Ctrl+C** in the Terminal window to stop it.

### How Pocket Mouse reads the radio

Pocket Mouse prints which method it is using:

- **direct HID** (preferred): it talks to the radio over USB using the **hidapi** package. This is what works on your Mac Mini. It reads the radio's report layout automatically.
- **pygame** (fallback): used only if hidapi isn't installed or can't open the radio.

The sticks, switches and numbers in config.json are the same for both.

## Default controls

These assume the usual Mode 2 layout with AETR channel order, the EdgeTX default on most radios. In Mode 2 the **right stick** is aileron (left/right, channel 1, axis 0) and elevator (up/down, channel 2, axis 1). The **left stick** is throttle (up/down, channel 3, axis 2) and rudder or yaw (left/right, channel 4, axis 3).

| Control | Does |
| --- | --- |
| Right stick | Moves the mouse pointer. Small movements are slow and precise, and full stick is fast. |
| Button 0 (first joystick button) | Left click. Hold it and move the stick to drag. |
| Button 1 | Right click. |
| Left stick left/right | Scrolls, but only while the scroll switch is on. Scrolling is off until you set a scroll switch. |
| Enable switch | Not set by default, so mouse control is always on. Set it to a switch (for example SA) so you can turn the mouse off when you're not using it. |

Which button number each switch gets depends on your model's mixes, so check with show mode. If your radio uses a different channel order (for example TAER), the right stick will be on different axes. Show mode tells you.

## 3. Find your numbers with show mode

Double-click **show.command** (or run ./run.command --show in Terminal). It prints the live value of every axis and the numbers of any pressed buttons, and which method (direct HID or pygame) is in use.

- Move one stick or flip one switch at a time and note which number changes.
- Axes go from -1.00 to +1.00. If a switch makes an axis jump between values, that switch is showing up as an axis.
- Press Ctrl+C to stop.

./run.command --list shows which radio was found and with which method.

## 4. Edit config.json

Open **config.json** in TextEdit (right-click it, choose Open With, then TextEdit). Change the numbers, save, and start Pocket Mouse again. Keep the quotes, commas and brackets as they are.

- `cursor_x_axis`, `cursor_y_axis`: the right stick's left/right and up/down axes.
- `invert_cursor_x`, `invert_cursor_y`: set to `true` if the pointer moves the wrong way.
- `deadzone`: how far the stick must move before the pointer moves (0.08 = 8%). Raise it if the pointer drifts.
- `auto_center`: when Pocket Mouse starts it measures where the cursor stick rests, for about half a second, and treats that as the middle. This stops a slightly off-centre stick from making the pointer drift. Keep the sticks untouched while it starts. Set to `false` to turn it off.
- `expo`: 0 is linear, 1 is very soft in the middle. 0.6 is a good start.
- `max_speed_px_per_sec`: top pointer speed.
- `left_click`, `right_click`: button numbers. `left_click_alt` / `right_click_alt` let a second switch do the same click.
- `enable_switch`: the switch that turns mouse control on and off, for example SA. Mouse control is on while that switch is on.
- `scroll_enable`: the switch that turns scrolling on. While it's on, moving `scroll_axis` scrolls.
- `scroll_axis`: default 3, the left stick left/right (yaw), which springs back to the middle. The left stick up/down (throttle, usually axis 2) doesn't spring back, so it would keep scrolling.
- `invert_scroll`: set to `true` if scrolling goes the wrong way.

### Switches that show up as axes

Anywhere a switch goes, you can write an axis instead of a button number, in quotes:

- `"a5"` means "axis 5 is pushed to the + side"
- `"a5-"` means "axis 5 is pushed to the - side"

Example: SA shows up as axis 4, and it reads +1.00 when flipped toward you. Set `"enable_switch": "a4"`.

## Troubleshooting

- **Which version is this?** Pocket Mouse prints its version at startup, for example "Pocket Mouse v5".
- **"Waiting for the radio" / no joystick found:** after a few seconds Pocket Mouse prints "Why no joystick was found", including which ways of reading the radio it tried.
  - If it says the radio **IS plugged in** but can't be read, check Input Monitoring: turn on Terminal in **System Settings > Privacy & Security > Input Monitoring**, quit Terminal completely with **Command-Q**, then double-click **run.command** again.
  - If it says "direct HID ... not installed", double-click **setup.command** to install hidapi.
  - If it says **no RadioMaster joystick is visible**, the radio isn't connected as a joystick. Use a data cable in the radio's top USB-C port, and pick **USB Joystick (HID)** when the radio asks.
- **Terminal isn't in the Input Monitoring list:** in **System Settings > Privacy & Security > Input Monitoring**, click the **+** button under the list, enter your password, go to **Applications > Utilities > Terminal**, click **Open**, turn Terminal's switch on, then quit Terminal completely with **Command-Q** and double-click **run.command** again.
- **Pointer sticks or jumps when the stick is pushed all the way to the edge (fixed in v5):** older versions asked macOS for pointer positions past the edge of the screen and let one stick axis slow down when the other was pushed to its end. v5 keeps the pointer on the screen, treats the last 3% of stick travel as full speed, and ignores a single bad reading from the radio. If it still sticks, send what "Test My Radio" shows with the stick at each end.
- **Pointer drifts when the sticks are untouched:** keep auto_center on and the sticks untouched when starting, raise `deadzone`, or calibrate the sticks on the radio (SYS > Hardware > Calibration).
- **Pointer doesn't move, but show mode sees the sticks:** Accessibility permission isn't on. Start Pocket Mouse again; it opens the Accessibility settings for you.
- **Terminal isn't in the Accessibility list:** in **System Settings > Privacy & Security > Accessibility**, click the **+** button under the list, enter your password, go to **Applications > Utilities > Terminal**, click **Open**, then turn Terminal's switch on. Then close the Terminal window and double-click **run.command** again.
- **Using a different terminal app:** the permission belongs to the app that opens the window. If you start Pocket Mouse from another terminal app (for example iTerm), that app is the one that must be switched on in Accessibility and Input Monitoring, not Terminal.
- **Permission was on but stopped working after a macOS update:** switch Terminal off and on again in Accessibility.
- **Pointer moves the wrong way:** flip `invert_cursor_x` or `invert_cursor_y`.
- **Clicks do nothing:** run show mode and flip the switch. If no button number appears and no axis changes, the switch isn't mixed to a channel on the radio.
- **Unplugging the radio:** Pocket Mouse lets go of any held mouse button and waits. When you plug the radio back in, it picks it up again.
