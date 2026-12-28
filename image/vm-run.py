# Copyright (c) 2026 HyprMini; MIT
import os
from pathlib import Path
import signal
import socket
import subprocess
import time
import urllib.request

from PIL import Image
import guestctl


def run():
    os.chdir('/proof')
    timeout = int(os.environ.get('RACKHUD_VM_TIMEOUT', '480'))
    hold = int(os.environ.get('RACKHUD_VM_HOLD_SECONDS', '0'))
    ports = tuple(map(int, os.environ.get('RACKHUD_VM_PORTS', '17800,18080,12222').split(',')))
    if len(ports) != 3 or len(set(ports)) != 3 or any(not 1024 <= p < 65536 for p in ports):
        raise ValueError('RACKHUD_VM_PORTS needs three distinct unprivileged ports')
    net = 'user,id=net0,restrict=on' + ''.join(
        f',hostfwd=tcp:127.0.0.1:{host}-:{guest}' for host, guest in zip(ports, (7800, 80, 22))
    )
    qemu = [
        'qemu-system-aarch64', '-machine', 'virt', '-cpu', 'cortex-a76',
        '-accel', 'tcg,thread=multi', '-smp', '4', '-m', '4096',
        # Setup ends with a restart; keep the VM alive through it when asked to.
        *(() if os.environ.get('RACKHUD_VM_REBOOT') else ('-no-reboot',)),
        '-nodefaults', '-display', 'none', '-monitor', 'none',
        '-kernel', os.environ['VM_KERNEL'], '-initrd', os.environ['VM_INITRD'],
        '-append', f'root=PARTUUID={os.environ["VM_ROOT"]} rootfstype=ext4 rootwait ro console=tty0 console=ttyAMA0,115200 '  # read-only first, like a real Pi
                   'systemd.mask=serial-getty@ttyAMA0.service',
        '-drive', 'if=none,id=disk,file=/work/vm.qcow2,format=qcow2',
        '-device', 'virtio-blk-pci,drive=disk', '-netdev', net, '-device', 'virtio-net-pci,netdev=net0,romfile=',
        '-device', 'virtio-rng-pci', '-device', 'virtio-keyboard-pci', '-device', 'virtio-tablet-pci',
        '-device', 'virtio-gpu-pci,xres=1024,yres=600',
        '-qmp', 'unix:qmp.sock,server=on,wait=off',
        '-chardev', 'socket,id=guestserial,path=serial.sock,server=on,wait=off,logfile=serial.log',
        '-serial', 'chardev:guestserial',
    ]
    start = time.monotonic()
    print(f'Loopback forwards: {dict(zip((7800,80,22), ports))}', flush=True)
    timings = Path('timings.txt')

    def record(message):
        line = f'{time.monotonic()-start:.1f}s {message}'
        print(line, flush=True)
        with timings.open('a') as f:
            print(line, file=f)

    def stop(_sig, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    with open('qemu.log', 'wb') as log:
        vm = subprocess.Popen(qemu, stdout=log, stderr=log)
        ready = False
        next_screen = start

        def sample():
            nonlocal next_screen
            t = time.monotonic()
            if t >= next_screen:
                try:
                    guestctl.screenshot(f'boot-{int(t-start):04}.png')
                except (OSError, RuntimeError, EOFError, ValueError):
                    pass  # not all early firmware/kernel states expose a scanout
                next_screen = t+10

        try:
            while time.monotonic()-start < timeout:
                if vm.poll() is not None:
                    raise RuntimeError(f'QEMU exited with {vm.returncode}; see qemu.log')
                sample()
                if not ready and Path('serial.log').exists() and b'RACKHUD_VM_CONSOLE_READY' in Path('serial.log').read_bytes():
                    record('root serial console ready')
                    ready = True
                if ready:
                    try:
                        rc, result = guestctl.serial('pgrep -u rpi-first-boot-wizard -x labwc >/dev/null && '
                                                     '(pgrep -u rpi-first-boot-wizard -x piwiz || '
                                                     'pgrep -u rpi-first-boot-wizard -x chromium)', timeout=60)
                    except (TimeoutError, EOFError):
                        rc = None  # emulation is slow while the desktop starts: ask again
                    if rc == 0:
                        record('labwc and first-boot wizard running')
                        break
                time.sleep(3)
            else:
                raise RuntimeError('Timed out waiting for the first-boot desktop; see serial.log')
            time.sleep(8)  # let the widget draw and the display settle
            guestctl.screenshot('graphical-first-boot.png')
            with Image.open('graphical-first-boot.png') as image:
                if image.size != (1024,600):
                    raise RuntimeError(f'Guest screenshot is {image.size}, expected 1024x600')
            record('saved 1024x600 graphical-first-boot.png')
            rc, result = guestctl.serial('hostname; uname -r; id rpi-first-boot-wizard; '
                                         'pgrep -a -u rpi-first-boot-wizard -x labwc; '
                                         'pgrep -a -u rpi-first-boot-wizard -x piwiz; '
                                         'systemctl is-active lightdm; lsblk -o NAME,SIZE,FSTYPE,PARTUUID; '
                                         'cloud-init status --long; '
                                         'if dpkg-query -W rackhud-image-stub >/dev/null 2>&1; then '
                                         'systemctl is-active rackhud-image-stub && '
                                         'curl -fsS http://127.0.0.1:7800/; fi', timeout=180)
            Path('guest-checks.txt').write_text(result)
            if rc:
                raise RuntimeError('Guest checks failed; see guest-checks.txt')
            _, remote = guestctl.serial('systemctl is-active ssh.service ssh.socket wayvnc.service '
                                        'vncserver-x11-serviced.service vncserver-virtuald.service; '
                                        'echo listening:; ss -Hltn', timeout=180)
            Path('remote-access.txt').write_text(remote)
            if 'active' in remote.split('listening:')[0].split():
                raise RuntimeError('Remote access is on after a first boot; see remote-access.txt')
            record('SSH and VNC are off')
            if 'RackHUD build fixture</h1>' in result:
                with urllib.request.urlopen(f'http://127.0.0.1:{ports[0]}/', timeout=20) as page:
                    if b'RackHUD build fixture</h1>' not in page.read():
                        raise RuntimeError('Unexpected body from forwarded fixture')
                record('loopback fixture verified in guest and via forwarded port')
            guestctl.tap(512, 290)
            guestctl.key('tab')
            time.sleep(2)
            guestctl.screenshot('after-input.png')
            record('QMP tablet and keyboard input sent')
            end_hold = time.monotonic()+hold
            while time.monotonic() < end_hold:
                sample()
                time.sleep(min(2, max(0, end_hold-time.monotonic())))
        finally:
            if vm.poll() is None:
                if ready:
                    try:
                        with guestctl.connect('serial.sock') as sock:
                            sock.sendall(b'systemctl poweroff\n')
                            vm.wait(timeout=400)
                    except (OSError, EOFError, subprocess.TimeoutExpired):
                        pass
                if vm.poll() is None:
                    try:
                        guestctl.qmp('system_powerdown')
                        vm.wait(timeout=20)
                    except (OSError, EOFError, RuntimeError, subprocess.TimeoutExpired):
                        vm.terminate()
                        try:
                            vm.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            vm.kill()
                            vm.wait()
                        raise RuntimeError('Guest did not power off cleanly')
                if vm.returncode:
                    raise RuntimeError(f'QEMU exited with {vm.returncode}')
                record('guest powered off cleanly')


if __name__ == '__main__':
    run()
