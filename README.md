# Pocket Mouse

## Pocket Mouse 6.0 — Mac app

Pocket Mouse 6.0 is a Mac app. Opening it starts the mouse control and a settings page in your browser.

**[Download Pocket Mouse 6.0](https://github.com/fpvclint-code/Pocket-mouse-v4/raw/main/Pocket-Mouse-App.zip)**

### Install

1. Unzip `Pocket-Mouse-App.zip`. You get **Pocket Mouse.app**.
2. Drag **Pocket Mouse.app** into your Applications folder.
3. Right-click **Pocket Mouse** and choose **Open**, then click **Open**. macOS blocks a first open from a download.
   If there is no Open button, click **Done**, then **System Settings > Privacy & Security > Open Anyway**.
   If it is still blocked, open Terminal and run this, then open the app again:

   ```bash
   xattr -dr com.apple.quarantine "/Applications/Pocket Mouse.app"
   ```

### Permissions

Pocket Mouse runs in a Terminal window. That window is the app. Terminal needs both of these in **System Settings > Privacy & Security**:

- **Input Monitoring**, so it can see the radio
- **Accessibility**, so it can move the mouse

The top of the settings page shows a green dot for each one when it is on. After you change Input Monitoring, quit Terminal completely with **Command-Q**, then open Pocket Mouse again.

### Settings page

The settings page opens in the browser at [http://127.0.0.1:8765](http://127.0.0.1:8765). Nothing on that page leaves your Mac.

The page has a live stick view. You can set pointer speed, dead zone, curve, and the left/right and up/down flips. Click and scroll switches are mapped on the page, and **Learn** watches the radio while you flip the switch you want. **Pause mouse**, **Reset to defaults**, and **Quit Pocket Mouse** are on the page. Changes apply immediately.

![Pocket Mouse 6.0 settings page](docs/settings.png)

The source inside the app is in [`app/`](app/) if you want to read it. The zip above is the download.

---

# Pocket Mouse

Pocket Mouse lets a RadioMaster Pocket, or any EdgeTX radio in USB Joystick (HID) mode, control the Mac mouse cursor.

This is v5. It fixes the cursor sticking or jumping at full stick and at the screen edges.

## Download

**[Download Pocket Mouse for Mac](https://github.com/fpvclint-code/Pocket-mouse-v4/raw/main/Pocket-Mouse-for-Mac.zip)**

That zip is the whole app. Unzip it and you get one folder named `Pocket Mouse`.

Original download: [pocket-mouse.zip](https://github.com/fpvclint-code/Pocket-mouse-v4/raw/main/pocket-mouse.zip)

## What you need

- A Mac
- A radio that runs EdgeTX (a RadioMaster Pocket works)
- A USB cable that carries data (some charging cables do not)
- On the radio, when you plug in the cable, pick **USB Joystick (HID)**

## Steps

1. Unzip `Pocket-Mouse-for-Mac.zip`.
2. Right-click **Start Pocket Mouse**, choose **Open**, then click **Open** again. macOS blocks a first open from a download; you only need the right-click once.

   If macOS says it can't verify the app, click **Done**, then **System Settings > Privacy & Security > Open Anyway**.
3. The first start installs what it needs. It takes a minute and needs the internet. If a window asks to install "command line developer tools", click Install and wait.
4. macOS asks for two permissions. In **System Settings > Privacy & Security**, turn **Terminal** on in both of these lists:
   - **Input Monitoring** (so it can see the radio)
   - **Accessibility** (so it can move the mouse)

   If Terminal is not in a list, click the **+** under the list, go to **Applications > Utilities > Terminal**, and click **Open**.
5. Quit Terminal completely with **Command-Q**. If it asks, choose **Quit & Reopen**.
6. Double-click **Start Pocket Mouse** again.

After that, double-click **Start Pocket Mouse** whenever you want it. Press **Control-C** in the Terminal window, or close the window, to stop.

Leave the sticks alone for a second when it starts, so it can learn where the middle is.

## Default controls

These are the settings the app ships with:

- The **right stick** moves the cursor.
- **Throttle pushed up** past about 3/4 is a **left click**. Hold it there and move the right stick to drag.
- **Button 1** is a **right click**.
- Up and down are inverted in `Settings/config.json` (`invert_cursor_y` is `true`).

## Change the settings

1. Double-click **Test My Radio**. Move one stick or flip one switch at a time and watch which number changes. Press **Control-C** to stop.
2. Open `Settings/config.json` in TextEdit, change the numbers, and save.
3. The full list of settings is in `Other files/README.md`.

## How it reads the radio

Pocket Mouse reads the radio directly with **hidapi**. SDL and pygame did not see the Pocket on recent macOS, so the direct USB read is the one that works. Pygame is only a fallback.

## Tested on

- RadioMaster Pocket
- Mac mini
- macOS 27
