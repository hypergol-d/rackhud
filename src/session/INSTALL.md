# How the RackHUD session is installed

`install-files.sh DEST` copies everything into a package tree. `packaging/build.sh` calls it.

| File | Goes to | Job |
|---|---|---|
| `rackhud-kiosk` | `/usr/lib/rackhud/session/` | Starts Chromium full screen and follows the app's orders |
| `holding.html` | same | Calm first page while the app starts |
| `rackhud-autostart.desktop` | `/etc/xdg/autostart/rackhud.desktop` | Starts the kiosk at login, in the first-boot session and in the user's own |
| `rackhud.desktop`, `rackhud.svg` | application menu and icon theme | Opens RackHUD again after "Exit to desktop" |
| `rackhud-desktop-link.desktop` | copied to the user's Desktop folder | A link, not a program: the file manager opens it without asking "Execute or open?" |
| `piwiz-shadow`, `piwiz-shadow.desktop` | `/usr/lib/rackhud/session/` | Hides the stock first-boot wizard |

## First boot

Raspberry Pi OS logs the user `rpi-first-boot-wizard` in automatically and starts its own wizard,
`piwiz`, from `/etc/xdg/autostart/piwiz.desktop`. We don't touch that file, so the piwiz package can
still be updated. `piwiz-shadow install` puts a link with the same name into the wizard user's private
autostart folder, and a user's entry wins over the system's. `postinst` runs it; it does nothing on a
card that already has a login.

If the app doesn't answer within 60 seconds, or Chromium fails three times, `rackhud-kiosk` starts
piwiz itself, so a buyer never sits in front of a dead screen.

The wizard user, its home and our link are deleted by Raspberry Pi OS after the login is created.
