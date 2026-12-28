# RackHUD microSD image

Run from the RackHUD checkout on the x86_64 Linux build host. Requirements: rootless Podman with ARM64 binfmt, `/dev/fuse`, Bash, GNU coreutils, `flock`, and a filesystem supporting sparse files and hole punching. Use a writable output directory on a local filesystem. No block device or sudo is needed. Treat the input `.deb` directory as trusted code: package maintainer scripts execute in the build chroot.

```sh
mkdir -p "$TMPDIR/rackhud-proof"
image/make-stub.sh "$TMPDIR/rackhud-proof"     # test only; do not ship this package
image/build.sh --debs "$TMPDIR/rackhud-proof/debs" \
    --out "$TMPDIR/rackhud-proof/rackhud.img" --factory
(cd "$TMPDIR/rackhud-proof" && sha256sum -c rackhud.img.sha256)
image/boot-test.sh image/cache/2026-12-24-raspios-trixie-arm64.img
image/boot-test.sh "$TMPDIR/rackhud-proof/rackhud.img"
```

For release, pass the directory with the built `.deb` packages instead and omit `--factory`; `--extra PKG...` takes unversioned apt names. The output is a sparse 9 GiB **regular file**, with a checksum, package manifest and file-fidelity TSV. An existing output is never overwritten. The input is the externally prepared cache file plus its `.ok` marker; the build checks its size and SHA-256 and never downloads or edits it. Debian/Raspberry Pi apt archives are cached in `image/cache/apt-arm64`; apt metadata is refreshed and versions are not pinned. Repeatable procedure does not mean bit-reproducible bytes across repository updates, timestamps or filesystem operations.

The ext4 filesystem is resized in place, not reconstructed, through a temporary partition file. FUSE modifies the same ext4 tree inside the rootless container. The original FAT is edited with mtools and only changes from the staging tree are written. The final ext4 and FAT pass read-only fsck before publication. Raspberry Pi first-boot partition growth, disk-ID rotation, SSH key generation, cloud-init, and the no-login session remain board-controlled; see [NOTES.md](NOTES.md).

## Boot harness

The VM script prints a proof directory in `$TMPDIR` and leaves screenshots, serial/kernel logs, guest checks and timing there. It boots Debian's generic ARM64 kernel and initramfs directly, using a disposable QCOW2 overlay backed by a read-only bind of the input image. Generic modules, serial root shell, graphics settings and a relay to the guest's loopback port 7800 exist only in the overlay. The VM network cannot reach the home network. Ports are bound only on host loopback: `17800` → `7800`, `18080` → `80`, `12222` → `22`. A forward does not enable a service; the LAN and SSH sockets should be closed unless explicitly activated for a test. The fixture on port 7800 is checked from both sides.

For an interactive observation window:

```sh
RACKHUD_VM_HOLD_SECONDS=120 image/boot-test.sh "$TMPDIR/rackhud-proof/rackhud.img"
# In another shell, substitute the printed proof directory:
python3 image/guestctl.py "$PROOF" serial 'journalctl -b -u lightdm --no-pager'
python3 image/guestctl.py "$PROOF" screen manual.png
python3 image/guestctl.py "$PROOF" tap 512 290
python3 image/guestctl.py "$PROOF" key tab
```

`RACKHUD_VM_TIMEOUT` sets seconds before first-session readiness (default 480). `RACKHUD_VM_PORTS=27800,28080,22222` lets two tests run concurrently. QMP snapshots are periodic and at graphical readiness / after scripted input. Shutdown is requested inside the guest; a forced shutdown is a test failure.

## Package integration

Use normal offline-safe Debian maintainer scripts (e.g. `dh_installsystemd`, `deb-systemd-helper`, `deb-systemd-invoke`); respect `policy-rc.d` and don't call a daemon or `systemctl start` directly in postinst. Keep unit enabling separate from starting. A real kernel, firmware, or initramfs dependency should use standard Debian triggers; the pipeline stages `/boot/firmware` so they can update it when needed. Don't ship a generated machine ID, SSH host keys, hard-coded password, personal Imager seed, SSH enablement or VM diagnostics. The session package should install its own XDG hook and own the transition away from piwiz, without changing the stock lightdm/Wayland/startup contract on already-provisioned cards.

The generic `virt` machine exercises systemd, LightDM/labwc, Wayland rendering and input transport. It does not exercise Pi firmware or the Pi kernel, `/dev/hwrng`-based disk-ID rotation, growth on a physical 16 GB card, the 1024×600 panel's HDMI/USB behavior, PoE+, NVMe, Wi-Fi, or the ESP32 bridge. Those require Pi 5 acceptance testing.
