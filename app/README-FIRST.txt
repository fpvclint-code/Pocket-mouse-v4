POCKET MOUSE - Mac app (v6.0)
=============================

INSTALL
1. If an older Pocket Mouse.app is in Applications, drag it to the Trash first.
   (Your settings are kept. They live outside the app.)
2. Unzip (double-click the zip). You get "Pocket Mouse.app".
3. Drag "Pocket Mouse.app" into your Applications folder.

FIRST OPEN (macOS blocks apps from the internet the first time)
- Right-click (or Control-click) Pocket Mouse > Open > Open.
  If there is no Open button: click Done, then go to
  System Settings > Privacy & Security, scroll down, and click "Open Anyway".
- Still blocked? Open Terminal and paste this, then open the app again:

  xattr -dr com.apple.quarantine "/Applications/Pocket Mouse.app"

WHAT HAPPENS WHEN YOU OPEN IT
1. A Terminal window opens. That is normal: Pocket Mouse runs inside Terminal so
   it can use the permissions Terminal already has.
   First time only: it installs its parts (needs internet, about a minute).
2. Your browser opens the Pocket Mouse SETTINGS PAGE (a page on your own Mac at
   http://127.0.0.1:8765 - nothing goes over the internet).
3. The right stick moves the mouse.

THE SETTINGS PAGE
- See your sticks and switches move live.
- Change speed, curve, dead zone, flip directions, scrolling, and which switch
  does left click, right click, and the on/off switch. Changes apply instantly
  and are saved automatically.
- To pick a switch: press "Learn" next to it, then flip that switch on your radio.
- "Pause mouse" stops the pointer without quitting. "Reset to defaults" puts
  every setting back. "Quit Pocket Mouse" stops the app.
- Opening Pocket Mouse again while it is running just reopens this page.
- Lost the page? Open Pocket Mouse from Applications again, or look for the
  "Settings page:" line in the Terminal window.

PERMISSIONS
Pocket Mouse uses Terminal's permissions. If the old run.command worked on this
Mac, Terminal is already allowed and there is nothing to do. The top of the
settings page shows green dots when Accessibility and Input Monitoring are OK.
If one is red, turn ON Terminal in System Settings > Privacy & Security >
Input Monitoring (or Accessibility). After changing Input Monitoring, quit
Terminal completely with Command-Q, then open Pocket Mouse again.

QUIT
Click "Quit Pocket Mouse" on the settings page, or close the Terminal window, or
press Ctrl+C in it.

FILES
- Settings:     ~/Library/Application Support/Pocket Mouse/config.json
- Start script: ~/Library/Application Support/Pocket Mouse/Start Pocket Mouse.command
- Log:          ~/Library/Logs/Pocket Mouse.log   (send this if something breaks)
- To uninstall: delete the app and the "Pocket Mouse" folder in
  ~/Library/Application Support.
