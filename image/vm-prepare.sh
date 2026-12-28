#!/bin/bash
# Copyright (c) 2026 HyprMini; MIT
set -euo pipefail
cd /work
read -r _ _ root_offset root_size <<< "$(python3 /pipeline/partitions.py /input.img)"
dd if=/input.img of=root.ext4 bs=8M skip="$root_offset" count="$root_size" iflag=skip_bytes,count_bytes conv=sparse status=none
mkdir root kernel
tar -xf kernel.tar -C kernel
kernels=(kernel/boot/vmlinuz-*)
[[ ${#kernels[@]} == 1 && -f ${kernels[0]} ]]
ver=${kernels[0]##*/vmlinuz-}
[[ -f kernel/boot/initrd.img-$ver && -d kernel/usr/lib/modules/$ver ]]
fuse2fs -o rw root.ext4 root
trap 'if mountpoint -q root; then fusermount3 -u root; fi' EXIT
cp -a "kernel/usr/lib/modules/$ver" root/usr/lib/modules/
# Only the overlay receives host-facing test access and software rendering.
install -d root/etc/systemd/system/{multi-user.target.wants,sockets.target.wants}
cat > root/etc/systemd/system/rackhud-vm-console.service <<'EOF'
[Unit]
Description=RackHUD VM-only diagnostic console
After=systemd-user-sessions.service
Conflicts=serial-getty@ttyAMA0.service

[Service]
Type=simple
ExecStart=/bin/bash -c 'echo RACKHUD_VM_CONSOLE_READY; exec /bin/bash --noprofile --norc -i'
StandardInput=tty-force
StandardOutput=tty
StandardError=tty
TTYPath=/dev/ttyAMA0
Environment=TERM=vt100
Restart=always

[Install]
WantedBy=multi-user.target
EOF
cat > root/etc/systemd/system/rackhud-vm-proxy.socket <<'EOF'
[Unit]
Description=VM-only slirp relay to the RackHUD loopback listener
[Socket]
ListenStream=10.0.2.15:7800
FreeBind=yes
[Install]
WantedBy=sockets.target
EOF
cat > root/etc/systemd/system/rackhud-vm-proxy.service <<'EOF'
[Unit]
Description=VM-only relay to RackHUD port 7800
Requires=rackhud-vm-proxy.socket
After=rackhud-vm-proxy.socket
[Service]
ExecStart=/usr/lib/systemd/systemd-socket-proxyd 127.0.0.1:7800
EOF
ln -s ../rackhud-vm-console.service root/etc/systemd/system/multi-user.target.wants/
ln -s ../rackhud-vm-proxy.socket root/etc/systemd/system/sockets.target.wants/
install -d root/etc/systemd/system/lightdm.service.d
cat > root/etc/systemd/system/lightdm.service.d/rackhud-vm.conf <<'EOF'
[Service]
Environment=WLR_RENDERER=pixman LIBGL_ALWAYS_SOFTWARE=1
EOF
# PAM removes arbitrary environment variables for some LightDM sessions.
printf '\n# Overlay-only renderer settings\nWLR_RENDERER=pixman\nLIBGL_ALWAYS_SOFTWARE=1\n' >> root/etc/environment
fusermount3 -u root
qemu-img create -f qcow2 -F raw -b /input.img vm.qcow2
python3 /pipeline/vm-overlay.py /input.img root.ext4 "$root_offset" vm.qcow2
partuuid=$(python3 -c 'with open("/input.img", "rb") as f: f.seek(440); print(f.read(4)[::-1].hex()+"-02")')
export VM_KERNEL="/work/${kernels[0]}" VM_INITRD="/work/kernel/boot/initrd.img-$ver" VM_ROOT="$partuuid"
exec python3 /pipeline/vm-run.py
