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
