# RackHUD local web fixtures

From the RackHUD checkout:

```sh
python3 tests/web/mock_server.py --scenario setup --port 7800
# Open http://127.0.0.1:7800/ in Chromium.
python3 tests/web/mock_server.py --lan --require-code --scenario dense --port 7801
# Open http://127.0.0.1:7801/ and enter K7QM.
```

Choose a fixture with `--scenario`; `--help` lists the choices. `existing` skips account creation, `offline` simulates no network, `panel-missing` and `panel-silent` cover the two small-screen fallback states, `flash-error` fails a flash, and `solo`, `home`, `dense`, `lab-error`, `stale`, `holding`, `desktop`, `factory` exercise ready-mode layouts. For offline Wi-Fi, use `Workshop` and `workshop-pass`, or pick the open guest network. For URL tests, `http://login.test/` requires sign-in, `https://cert.test/` has a trustable fixture certificate, and `http://offline.test/` times out. These addresses are simulated by the loopback server and never probed by the mock.

Switch a running fixture, or simulate a temporary outage and a page becoming reachable:

```sh
curl -fsS http://127.0.0.1:7800/__mock/scenario -H 'Content-Type: application/json' -H 'X-RackHUD: 1' -d '{"scenario":"dense"}'
curl -fsS http://127.0.0.1:7800/__mock/control -H 'Content-Type: application/json' -H 'X-RackHUD: 1' -d '{"drop":4}'
curl -fsS http://127.0.0.1:7800/__mock/control -H 'Content-Type: application/json' -H 'X-RackHUD: 1' -d '{"reachable":true}'
```

Press Ctrl+C to stop a manual server. The mock uses Python 3.11+ standard library only, binds only to loopback, and does not run commands, probe hosts, update software or flash hardware. The displayed `/add` command is a no-op fixture. The factory page and full monitoring app are separate deliverables; the mock serves neither.

## Screenshot regression run

```sh
PYTHONDONTWRITEBYTECODE=1 python3 tests/web/capture.py
```

Requires a matching `chromium` and `chromedriver` on `PATH`; override the browser binary with `CHROMIUM`. It starts its own temporary local/LAN listeners and Chromium profile, cleans them up on exit, and writes PNGs to `tests/web/shots/`. It drives four complete wizard paths, dispatches browser touch events instead of mocking pointer handlers, checks focus/geometry and console/CSP errors, and tests LAN code exchange and the fallback copy path. Output dimensions are asserted from the PNG headers. Approved snapshots use native 1024×600 and LAN 360×800, 390×844, and 1440×900. No image assets or fonts are fetched externally.

The external page, reboot, software update, Wi-Fi, small-screen connection and panel firmware states are mocked. Browser tests do not validate Chromium kiosk startup/idle control, actual UI readability on the 7-inch hardware, real Pulse sign-in, or code rate limiting. Use the screenshots for visual review and the fixture for repeatable interaction review; do not treat them as deployment tests.
