#!/bin/bash
# Copyright (c) 2026 HyprMini; MIT
# Runs inside the rootless tools container. Only regular partition files are writable.
set -euo pipefail
base_name=$1 base_hash=$2 factory=$3
shift 3
cd /work
image=/output/image.img
geometry=$(python3 /pipeline/partitions.py "$image")
read -r boot_offset boot_size root_offset root_size <<< "$geometry"
dd if="$image" of=boot.fat bs=8M skip="$boot_offset" count="$boot_size" iflag=skip_bytes,count_bytes conv=sparse status=none
dd if="$image" of=root.ext4 bs=8M skip="$root_offset" count="$root_size" iflag=skip_bytes,count_bytes conv=sparse status=none
mkdir -p root original boot-tree
# The default total is 9 GiB, leaving room on even a nominal 16 GB card.
read -r _ _ _ grown_size <<< "$(python3 /pipeline/partitions.py "$image" 9663676416)"
truncate -s "$grown_size" root.ext4
e2fsck -f -p root.ext4
resize2fs root.ext4
mcopy -s -i boot.fat '::*' boot-tree/
# allow_other: package scripts drop to other users inside the chroot; without it they can't even run /bin/sh.
fuse2fs -o rw,allow_other,default_permissions root.ext4 root
# fuse2fs 1.47.2 left old endings in shortened files (a hostname of "rackhud" plus "ypi"). Never build with such a tool.
echo 'a longer first version' > root/rackhud-truncate-test
echo short > root/rackhud-truncate-test
[[ $(stat -c %s root/rackhud-truncate-test) == 6 ]] || { echo 'fuse2fs does not shorten files; use 1.47.4 or newer' >&2; exit 1; }
rm root/rackhud-truncate-test
mounts=()
cleanup() {
    local i
    for ((i=${#mounts[@]}-1; i>=0; i--)); do umount -R "${mounts[i]}" || true; done
    if mountpoint -q root; then fusermount3 -u root || true; fi
    if mountpoint -q original; then fusermount3 -u original || true; fi
}
trap cleanup EXIT
bind() { mount --bind "$1" "$2"; mounts+=("$2"); }
bind "$PWD/boot-tree" "$PWD/root/boot/firmware"
bind /dev "$PWD/root/dev"
mount -t proc proc root/proc; mounts+=("$PWD/root/proc")
mount -t tmpfs tmpfs root/run; mounts+=("$PWD/root/run")
bind /apt-cache "$PWD/root/var/cache/apt/archives"
bind /debs "$PWD/root/mnt"
for p in /etc/resolv.conf /usr/sbin/policy-rc.d; do
    if [[ -e root$p || -L root$p ]]; then mv "root$p" "root$p.rackhud-save"; fi
done
cp -L /etc/resolv.conf root/etc/resolv.conf
printf '#!/bin/sh\nexit 101\n' > root/usr/sbin/policy-rc.d
chmod 755 root/usr/sbin/policy-rc.d
export DEBIAN_FRONTEND=noninteractive LC_ALL=C
inroot() { chroot root "$@"; }
inroot apt-get -o Acquire::Retries=3 update
inroot apt-cache policy labwc chromium esptool
shopt -s nullglob
local_debs=()
for p in /debs/*.deb; do local_debs+=("/mnt/${p##*/}"); done
inroot apt-get -y -o Acquire::Retries=3 -o APT::Keep-Downloaded-Packages=true install \
    chromium esptool python3 avahi-daemon "$@" "${local_debs[@]}"
printf 'rackhud\n' > root/etc/hostname
if ! grep -q '^127\.0\.1\.1[[:space:]]' root/etc/hosts; then printf '127.0.1.1\trackhud\n' >> root/etc/hosts; fi
sed -i '/^127\.0\.1\.1[[:space:]]/c\127.0.1.1\trackhud' root/etc/hosts
sed -i -E '/^# ?en_US\.UTF-8 UTF-8$/s/^# ?//' root/etc/locale.gen
inroot locale-gen en_US.UTF-8
inroot update-locale --reset LANG=en_US.UTF-8
sed -i '/^XKBLAYOUT=/c\XKBLAYOUT="us"' root/etc/default/keyboard
ln -sfn /usr/share/zoneinfo/Etc/UTC root/etc/localtime
printf 'Etc/UTC\n' > root/etc/timezone
systemctl_path=$(command -v systemctl || true)
# Use the guest's systemctl in offline mode; do not mask explicit Imager enablement.
inroot systemctl --root=/ disable ssh.service ssh.socket
# When a first boot starts with a writable root, systemd enables every service that has no preset rule. A Pi
# starts read-only, so that normally can't happen, but "remote access is off" must not hang on that.
install -d root/etc/systemd/system-preset
cat > root/etc/systemd/system-preset/10-rackhud-remote-access.preset <<'EOF'
# Off until the owner turns it on, in the RackHUD menu or with raspi-config.
disable ssh.service
disable ssh.socket
disable wayvnc.service
disable wayvnc-control.service
disable vncserver-x11-serviced.service
disable vncserver-virtuald.service
EOF
# Verify customization and regeneration are still enabled and no password/login was provisioned.
for unit in regenerate_ssh_host_keys.service rpi-resize.service; do inroot systemctl --root=/ is-enabled "$unit"; done
# A script that fails quietly in the chroot must not reach a customer: both wizards would open at first boot.
if [[ -e root/usr/lib/rackhud/session/piwiz-shadow ]]; then
    link=root/home/rpi-first-boot-wizard/.config/autostart/piwiz.desktop
    [[ $(readlink "$link") == /usr/lib/rackhud/session/piwiz-shadow.desktop ]] || { echo 'The stock wizard is not hidden' >&2; exit 1; }
    for user in rackhud rackhud-pulse; do inroot id "$user"; done
    for unit in rackhud.service rackhud-priv.socket rackhud-pulse.service; do inroot systemctl --root=/ is-enabled "$unit"; done
fi
inroot dpkg --audit
if [[ -n $(inroot dpkg --audit) ]]; then echo 'dpkg audit failed' >&2; exit 1; fi
{
    printf 'base=%s\nbase_sha256=%s\nfactory=%s\nimage_bytes=%s\n' "$base_name" "$base_hash" "$factory" "$(stat -c %s "$image")"
    echo '[input packages]'
    for package in "${local_debs[@]}"; do
        pkg=$(inroot dpkg-deb -f "$package" Package)
        want=$(inroot dpkg-deb -f "$package" Version)
        have=$(inroot dpkg-query -W -f='${Version}' "$pkg")
        [[ $have == "$want" ]]
        printf '%s\t%s\t%s\n' "$pkg" "$have" "${package##*/}"
    done
    echo '[installed packages: package, version, architecture]'
    inroot dpkg-query -W -f='${db:Status-Abbrev}\t${Package}\t${Version}\t${Architecture}\n' | awk -F '\t' '$1 ~ /^ii/ {print $2 "\t" $3 "\t" $4}' | sort
} > /output/image.manifest
for p in /etc/resolv.conf /usr/sbin/policy-rc.d; do
    rm -f "root$p"
    if [[ -e root$p.rackhud-save || -L root$p.rackhud-save ]]; then mv "root$p.rackhud-save" "root$p"; fi
done
for ((i=${#mounts[@]}-1; i>=0; i--)); do umount -R "${mounts[i]}"; done
mounts=()
rm -f root/etc/ssh/ssh_host_*_key* root/var/lib/systemd/random-seed
# A missing ID or 'uninitialized' counts as first boot under systemd; empty does not.
printf 'uninitialized\n' > root/etc/machine-id
if [[ ! -L root/var/lib/dbus/machine-id ]]; then rm -f root/var/lib/dbus/machine-id; fi
find root/var/lib/apt/lists root/var/cache/apt/archives -mindepth 1 -type f -delete
rm -f root/var/cache/apt/{pkgcache,srcpkgcache}.bin
find root/var/log -type f -exec truncate -s 0 {} +
find root/tmp root/var/tmp -mindepth 1 -delete
find root/root root/home -type f \( -name '.bash_history' -o -name '.lesshst' -o -name '.python_history' -o -name '.zsh_history' \) -delete
[[ $(df -Pk root | awk 'END {print $4}') -ge 524288 ]] || { echo 'Less than 512 MiB free after install' >&2; exit 1; }
fusermount3 -u root
python3 /pipeline/boot-fat.py boot.fat boot-tree "$factory"
e2fsck -fn root.ext4
fsck.vfat -n boot.fat
# A separate read-only check uses the *original* ext4, not a pre-build file-tree export.
dd if=/base.img of=original.ext4 bs=8M skip="$root_offset" count="$root_size" iflag=skip_bytes,count_bytes conv=sparse status=none
fuse2fs -o ro original.ext4 original
fuse2fs -o ro root.ext4 root
python3 /pipeline/fidelity.py original root /output/image.fidelity.tsv
fusermount3 -u root
fusermount3 -u original
# Write partition bytes, including zeros that replace previously occupied blocks.
dd if=boot.fat of="$image" bs=8M seek="$boot_offset" oflag=seek_bytes conv=notrunc status=none
fallocate --punch-hole --offset "$root_offset" --length "$grown_size" "$image"
dd if=root.ext4 of="$image" bs=8M seek="$root_offset" oflag=seek_bytes conv=notrunc,sparse status=none
