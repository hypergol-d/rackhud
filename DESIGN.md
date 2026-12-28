# RackHUD setup experience: design and contract

This file describes the interfaces between the parts: the web app, the root helper, the small-screen firmware, the monitoring engine and the kiosk session.

## 1. What we are building

RackHUD (by HyprMini, hyprmini.com) is a 1U panel for 10-inch homelab racks: a Raspberry Pi 5 behind a 7" 1024x600 HDMI touchscreen, a 2.4" 320x240 ESP32-S3 screen with a rotary knob and one key (K0), and an optional US-layout mini keyboard with touchpad on a USB receiver. The Pi and the ESP32 are joined by one USB cable. The standard unit is powered by a PoE+ HAT that also takes an NVMe drive.

Each unit ships with a microSD card that is **official Raspberry Pi OS (64-bit, desktop) plus our package**. The buyer is a homelabber who may never have used a Pi. From first power-on:

1. The small screen shows a QR code to `https://hyprmini.com/rackhud/start`. The 7" boots into a full-screen setup wizard.
2. The wizard: create a login, check the network, pick country/time zone and SSH on/off, then choose what the screen shows: **Monitor my homelab**, **A page I already have** (any URL), or **Just the desktop**.
3. For monitoring, one short command is shown, for example `curl -fsSL http://192.168.1.50/add/K7QM | sh`. It works on Proxmox and on Linux, Raspberry Pi OS, Unraid and Synology. Pasting it on a system adds that system. A QR code lets the user continue on a laptop or phone, where copy and paste are easy.
4. From then on the Pi boots to the dashboard, and the small screen switches from the QR code to live stats by itself.

The Pi itself is always in the list, so the dashboard is never empty. Everything needed is on the card; nothing on the critical path needs the internet.

The same package must also install on a stock Raspberry Pi OS card that already has a user account.

## 2. Ground rules

- Python: 3.11+, standard library only at runtime (small vendored single-file MIT/BSD/Apache modules are fine, with their license kept). Runs on Debian trixie (Python 3.13). Web: plain HTML/CSS/JS, no build step, no CDN, no external requests.
- Everything we ship is MIT licensed (`Copyright (c) 2026 HyprMini`). Keep third-party notices.
- User-facing text: plain, short, US spelling, sentence case. Say what to do and what happens. The brand is written "HyprMini" and "RackHUD".

## 3. Tree

```
src/rackhud/     web app, panel bridge, root helper, bench page
src/rackhud/lab/ monitoring: Pulse client, join command, network scan
src/web/         setup wizard, dashboard, bench page
src/session/     kiosk launcher for the desktop session
src/systemd/     units and system users
firmware/        small-screen firmware
examples/        other firmware for the small screen
packaging/       Debian packages, signed apt source, installer, card writer
image/           Raspberry Pi OS image build and boot test
print/           quick-start card and labels
tests/           by area
```

Installed paths:

| What | Where |
|---|---|
| Python package | `/usr/lib/rackhud/rackhud/` (run as `PYTHONPATH=/usr/lib/rackhud python3 -m rackhud`) |
| Web files | `/usr/share/rackhud/web/` |
| Panel firmware | `/usr/share/rackhud/firmware/` (`index.json` + `.bin` files) |
| Session files | `/usr/lib/rackhud/session/`, `/etc/xdg/autostart/rackhud.desktop`, `/usr/share/applications/rackhud.desktop` |
| State | `/var/lib/rackhud/` (`config.json` 0640, `secrets.json` 0600), owner `rackhud` |
| Monitoring engine (Pulse, pinned v6.11.1) | `/opt/rackhud-pulse/`, data in `/var/lib/rackhud-pulse/`, unit `rackhud-pulse.service`, port 7655 |

Every path must be overridable through environment variables for development: `RACKHUD_STATE_DIR`, `RACKHUD_WEB_DIR`, `RACKHUD_FIRMWARE_DIR`, `RACKHUD_PRIV_SOCKET`, `RACKHUD_LOCAL_PORT`, `RACKHUD_LAN_PORT`, `RACKHUD_PULSE_URL`, `RACKHUD_PANEL_PORT`. `RACKHUD_DEV=1` makes every privileged or hardware action a logged no-op with realistic fake answers, so the whole thing runs on an x86 laptop.

## 4. Processes and trust

- `rackhud.service`: the web app and panel bridge, one Python process, system user `rackhud` (groups `dialout`, `video`), sandboxed (`NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`, `StateDirectory`), `AmbientCapabilities=CAP_NET_BIND_SERVICE`.
- `rackhud-priv.socket` + `rackhud-priv@.service`: root helper on `/run/rackhud/priv.sock` (0660 root:rackhud, `Accept=yes`). One JSON line in, one JSON line out: `{"op":"set_timezone","tz":"America/Los_Angeles"}` -> `{"ok":true}` or `{"ok":false,"error":"..."}`. Whitelisted ops only, every argument validated again in the helper, no shell strings.
- **Local listener** `127.0.0.1:7800`: what the kiosk browser uses. Full control.
- **LAN listener** port 80 (8080 if 80 is taken), **closed by default**. It opens for 30 minutes when the person at the screen asks for it or opens "Add a system", and the time is extended while that page is in use. It needs a 4-character code (alphabet `23456789ABCDEFGHJKMNPQRSTVWXYZ`), shown on the screen and embedded in the QR link `http://IP/?c=CODE`, exchanged for a cookie. Wrong codes are rate limited (5 per minute per address, 20 in total, then the code changes). `GET /add/<code>` and `POST /add/<code>/report` need only the code.
- LAN clients can use only the endpoints marked **L** below. Passwords, Wi-Fi, SSH, power, flashing and updates work only at the screen, so no password ever crosses the network.
- Every state-changing request needs the header `X-RackHUD: 1`. Both listeners check `Host` against known names and addresses. No CORS headers. This stops a web page shown in the kiosk from driving the API.
- The user's desktop session runs the kiosk launcher, which starts Chromium and takes orders by long-polling the local listener.

## 5. HTTP API

JSON in and out. Errors: HTTP 4xx/5xx with `{"error":"Sentence the user can read."}`.

`GET /healthz` -> `{"ok":true}`.

**L** `GET /api/state`:
```json
{"version":"0.1.0","phase":"setup","local":true,
 "account":{"needed":true,"name":null},
 "device":{"hostname":"rackhud","model":"Raspberry Pi 5 Model B Rev 1.1","ram":8589934592,"os":"Debian GNU/Linux 13 (trixie)"},
 "net":{"online":true,"internet":true,"ip":"192.168.1.50","iface":"eth0","kind":"ethernet","speed":1000,"ssid":null,"mdns":"rackhud.local"},
 "time":{"tz":"America/Los_Angeles","country":"US","synced":true,"now":1798423812},
 "ssh":{"enabled":false},
 "display":{"mode":null,"url":null,"idle_return":60,"zoom":1.0},
 "panel":{"connected":true,"firmware":"status","version":"0.1.0","bundled":"0.1.0","busy":null},
 "lan":{"open":false,"url":null,"code":null,"link":null,"expires":null},
 "lab":{"ready":true,"detail":""},
 "power":{"low_now":false,"low_seen":false,"throttled":false},
 "storage":{"root":{"used":0,"total":0},"nvme":null},
 "factory":false}
```
`phase` is `setup` until `POST /api/setup/finish` succeeds, then `ready`. `account.needed` is true only on our card before a login exists. `net.kind` is `ethernet`, `wifi` or `none`. `display.mode` is `monitor`, `url`, `desktop` or null. `panel.connected` true with `firmware` null means a serial device is there but does not answer as a RackHUD panel. `panel.busy` is null or `{"action":"flash","percent":40}`. `storage.nvme` is null or `{"model":"...","size":0}`. For LAN clients `local` is false and `lan.code` is omitted.

| Method and path | Who | Body -> answer |
|---|---|---|
| `POST /api/setup/account` | local, setup phase | `{name,password}` -> `{ok}`. Validates and keeps it in memory only. Name: `^[a-z][a-z0-9-]{0,31}$`, not an existing system user. Password: 8+ characters. |
| `POST /api/setup/finish` | local | `{}` -> `{ok,reboot:bool}`. Creates the account if needed, stores the choices, sets phase `ready`. Reboots only if an account was created. |
| `GET /api/countries` | L | `[{"code":"US","name":"United States","zones":["America/New_York",...]}]` from `/usr/share/zoneinfo` tables |
| `POST /api/system` | local | any of `{country,timezone,ssh,hostname}` -> `{ok}`. Country also sets the Wi-Fi region. |
| `GET /api/wifi` | local | `{"available":true,"networks":[{"ssid":"Home","signal":78,"secure":true,"active":false}]}` |
| `POST /api/wifi` | local | `{ssid,password}` -> `{ok}` or an error that says whether the password was wrong |
| `POST /api/display` | L | `{mode,url?,idle_return?,zoom?}` -> `{ok}` |
| `POST /api/display/test` | L | `{url}` -> `{ok,status,final_url,title,error,cert:{trusted,subject,sha256}}` |
| `POST /api/display/trust` | local | `{url,sha256}` pins that exact certificate for the kiosk browser -> `{ok}` |
| `POST /api/lan` | local | `{open:bool}` -> the `lan` object |
| `GET /api/qr.svg?text=...` | L | SVG QR code, dark on light, 4-module quiet zone |
| `GET /api/lab` | L | lab snapshot (section 6) |
| `POST /api/lab/join` | L | `{}` -> `{code,command,expires}`; opens the LAN listener. Calling it again while the code is valid returns the same code and extends it. |
| `GET /api/lab/join` | L | `{"code":"K7QM","command":"...","expires":0,"attempts":[{"id":"a1","ip":"192.168.1.20","name":"pve","kind":"proxmox","state":"working","detail":"Creating a read-only user"}]}`; `state` is `working`, `connected` or `failed` |
| `GET /add/<code>` | code | shell script (section 7) |
| `POST /add/<code>/report` | code | `{id,name,kind,state,detail}` -> `{ok}` |
| `POST /api/lab/scan` | L | starts a network scan -> `{ok}` |
| `GET /api/lab/scan` | L | `{"running":false,"found":[{"ip":"192.168.1.20","name":"pve","kind":"proxmox","url":"https://192.168.1.20:8006","added":false}]}` |
| `POST /api/lab/remove` | L | `{id}` -> `{ok}` |
| `GET /api/lab/admin` | local | `{url,user,password}` for the full Pulse interface |
| `GET /api/panel` | L | `{panel:{...as in state},"firmwares":[{"id":"status","name":"Live stats","about":"...","version":"0.1.0"}]}` |
| `POST /api/panel/flash` | local | `{firmware}` -> `{ok}`; progress in `state.panel.busy`, last failure in `panel.error` |
| `POST /api/panel/side` | local | `{side}`, `left` or `right` -> `{ok}`; also `state.panel.side`, `left` until changed |
| `POST /api/kiosk` | local | `{action:"exit"}` or `"menu"`, `"reload"`, `"home"` -> `{ok}` |
| `GET /api/kiosk/next?after=N&timeout=25` | local | long poll, see below |
| `POST /api/power` | local | `{action:"reboot"}` or `"poweroff"` -> `{ok}` |
| `GET /api/update` / `POST /api/update` | local | `{current,available,busy,checking,checked,error}` / starts an update of our packages |
| `POST /api/update/check` | local | refreshes the package list of our source; the page calls it when it opens |
| `GET /api/factory`, `POST /api/factory` | local | only when `factory` is true; module `factory.py` |

Kiosk long poll answer: `{"seq":12,"events":[{"seq":12,"action":"menu"}],"target":{"mode":"setup","url":"http://127.0.0.1:7800/","idle_return":60,"zoom":1.0,"pins":["<base64 sha256 of SPKI>"]}}`. `target.mode` is `setup`, `monitor`, `url` or `desktop`. With no news it answers after `timeout` seconds with an empty `events`.

Static files: `/` serves `index.html`; the page picks setup, home or menu itself from `/api/state`. Unknown non-API paths serve 404.

## 6. Lab snapshot

One shape for the 7" dashboard and the small screen, whatever engine is behind it. Never contains Pulse-specific fields.

```json
{"v":1,"at":1798423812,"ok":true,"error":null,
 "hosts":[{"id":"self","name":"rackhud","kind":"rackhud","self":true,"status":"up","cpu":0.07,
   "mem":{"used":0,"total":0},"uptime":86400,"temp":48.5,"guests":null,"note":null,"cpu_hist":[0.05,0.07]}],
 "guests":[{"id":"x","name":"immich","host":"h1","kind":"vm","status":"up","cpu":0.01,"mem":{"used":0,"total":0}}],
 "storage":[{"id":"y","name":"tank","host":"h1","kind":"pool","status":"up","used":0,"total":0,"health":"ONLINE"}],
 "alerts":[{"id":"z","level":"warn","title":"tank is 91% full","host":"pve","since":1798420000}]}
```

- Host `kind`: `rackhud`, `proxmox`, `truenas`, `unraid`, `synology`, `linux`, `docker`, `macos`, `windows`, `other`. Host and storage `status`: `up`, `warn`, `down`, `unknown`. Guest `status`: `up`, `down`, `warn`, `unknown`; guest `kind`: `vm`, `lxc`, `container`.
- A missing reading is null, never 0. `cpu` is 0 to 1. Sizes are bytes. `cpu_hist` is up to 60 samples, oldest first, kept in memory. A host's `guests` is null or `{"up":12,"total":14}`. `warn` means running with a problem, so it counts as up in totals.
- Order: the `self` host last, others by name; guests and storage by host then name.
- `ok:false` with `error` when the engine can't be reached; `self` is still filled in from `/proc`.
- A stopped guest is `down` but is not an alert by itself.

Python interface, module `rackhud.lab`:
```python
class Lab:
    def __init__(self, state_dir: str, pulse_url: str, dev: bool, log): ...
    def start(self) -> None          # background threads; returns at once
    def stop(self) -> None
    def status(self) -> dict         # {"ready": bool, "detail": str}
    def snapshot(self) -> dict       # cached, instant, never raises
    def join(self, base_url: str) -> dict                 # {"code","command","expires"}; same code until it expires
    def join_status(self) -> dict                         # GET /api/lab/join answer
    def join_script(self, code: str, base_url: str, client_ip: str) -> str | None   # None = bad code
    def join_report(self, code: str, body: dict, client_ip: str) -> bool
    def scan_start(self) -> None
    def scan_status(self) -> dict
    def remove(self, host_id: str) -> None                # raises LabError(message)
    def admin(self) -> dict                               # {"url_path_port": 7655, "user", "password"}
class LabError(Exception): ...
```
Core owns the LAN listener and passes `base_url` (for example `http://192.168.1.50`).

## 7. The join command

`curl -fsSL http://IP/add/CODE | sh`, POSIX sh, works from a root shell (Proxmox has no sudo) or as a normal user (it re-runs itself through sudo). It prints a few plain lines saying what it will do, detects the system and:

- **Proxmox VE** (`pveversion` exists): uses Pulse's own setup script and one-time token to create a read-only user and API token, and registers the node. Proxmox's API has no temperatures, so it then installs the Pulse agent as an unprivileged user, only for those. If that fails, or another Pulse agent is already there, the node is still added.
- **Everything else supported by Pulse's agent** (Linux, Raspberry Pi OS, Unraid, Synology): installs the Pulse agent from the RackHUD's own Pulse server, monitoring only, remote commands off.
- **Anything else** (macOS, TrueNAS, no systemd...): changes nothing and prints what to do instead.

It reports progress to `/add/CODE/report` so the wizard can show it, exits non-zero on failure with a readable reason, and prints how to undo it. Secrets never appear in the process list or in the command the user pastes.

## 8. Small screen protocol

USB serial, CH340C, 115200 8N1, one JSON object per line from the Pi (max 6143 bytes, printable ASCII; other characters are replaced before sending), short text lines from the panel.

Pi to panel:
- `{"t":"hello"}`: identify yourself.
- `{"t":"setup","url":"HTTPS://HYPRMINI.COM/RACKHUD/START","l1":"Setting up","l2":"Follow the 7-inch screen"}`: show this QR code and text.
- `{"t":"lab","sum":[hostsUp,hosts,guestsUp,guests,alerts],"h":[[name,kind,status,cpu,memUsedMB,memTotalMB,uptimeS,tempC,guestsUp,guests],...],"g":[[name,hostIndex,status,kind],...],"s":[[name,hostIndex,status,usedMB,totalMB],...],"a":[[level,text],...]}`. `cpu` is 0 to 1000 or -1; missing numbers are -1. `status`: 0 down, 1 up, 2 warn, 3 unknown. `kind`: the first letter of the snapshot kind, except Proxmox `x`; guests `v`, `l`, `c`. `level`: 1 warn, 2 critical. At most 12 hosts, 40 guests, 16 storage, 8 alerts; names cut to 20 characters, alert text to 48. Sent every 5 s.
- `{"t":"err","msg":"No data yet"}`.
- `{"t":"side","pi":"left"}` or `"right"`: which side the Pi is on, seen from the front. The rack panel mounts either way up, so this turns the picture over. The panel stores it. Sent after HELLO and on change. `left` is the default of a new panel.

Panel to Pi, each on its own line:
- `HELLO rackhud-panel 1 <version> <firmware-id>` at boot and in answer to `hello`. The Pi sends nothing else to a serial device until it has seen this line.
- `R`: send data now.
- `EV side left`, `EV side right`: the picture was turned over with the buttons (knob and K0 held together for 2 s); the Pi saves it.
- `EV knob 1`, `EV knob -1`, `EV push`, `EV hold`, `EV k0`, `EV k0hold`. The Pi reacts to `EV hold` (opens the RackHUD menu on the 7") and ignores the rest for now.

With no Pi talking to it the panel shows the QR code to `HTTPS://HYPRMINI.COM/RACKHUD/START`. After it has shown data and the Pi goes quiet for 35 s it keeps the last data and says so. Holding K0 shows the QR code again at any time.

`firmware/dist/index.json`: `[{"id":"status","name":"Live stats","about":"...","version":"0.1.0","file":"rackhud-status-0.1.0.bin","offset":0,"sha256":"..."}]`. Each file is one merged image flashed at offset 0 with `esptool --chip esp32s3 --no-stub` (Debian's esptool has no stub).

## 9. Look

Dark theme for the 7" and small screen (always on, in a rack). Brand: accent `#e0612a`, ink `#16161a`, paper `#f3f1ec`, ok `#1f7a4d`, error `#b3261e` (lighten for contrast on dark). Fonts: Archivo (variable, `wdth` axis) and JetBrains Mono, both OFL, woff2 files in `~/Work/hyprmini-site/node_modules/@fontsource*`. Wordmark: monospace `hypr` + accent `MINI`. The page design is for exactly 1024x600 with finger-sized targets (at least 56 px), and must also work on a phone and a laptop for LAN use.
