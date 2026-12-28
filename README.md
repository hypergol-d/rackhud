# RackHUD

The software for [RackHUD](https://hyprmini.com), a 1U panel for 10-inch homelab racks: a Raspberry Pi 5 behind a 7-inch touchscreen, plus a small ESP32-S3 screen with a knob.

**Setting up a RackHUD? Follow the guide at [hyprmini.com/rackhud/start](https://hyprmini.com/rackhud/start).**

- A touchscreen setup wizard, then a dashboard for your homelab, any web page you choose, or the plain desktop.
- Monitoring by an unmodified, pinned [Pulse](https://github.com/rcourtman/Pulse), running on the Pi.
- Live stats on the small screen over USB.

## Install on your own card

Use Raspberry Pi OS with desktop, 64-bit, based on Debian 13 (trixie):

```sh
curl -fsSL https://hyprmini.com/rackhud/install | sudo sh
```

It adds a signed package source and installs `rackhud`. To undo it: `sudo apt purge rackhud rackhud-pulse`.

## Build and test

```sh
bash firmware/build.sh       # small-screen firmware (PlatformIO)
bash packaging/build.sh      # Debian packages (rootless Podman)
for t in core factory session lab; do python3 -m unittest discover -s tests/$t; done
bash tests/firmware/run.sh   # protocol, input and rendering, on the host
```

- [DESIGN.md](DESIGN.md): how the parts fit together, the HTTP API and the small-screen protocol
- [image/](image/): how the microSD image is made from official Raspberry Pi OS
- [examples/](examples/): other firmware for the small screen. These compile but have not been tested on hardware yet.

## License

MIT, see [LICENSE](LICENSE). Third-party parts are listed in [packaging/debian/THIRD-PARTY](packaging/debian/THIRD-PARTY) and [examples/THIRD-PARTY-NOTICES.txt](examples/THIRD-PARTY-NOTICES.txt). HyprMini is not affiliated with Raspberry Pi Ltd. Raspberry Pi is a trademark of Raspberry Pi Ltd.
