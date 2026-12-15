#!/bin/bash
# Builds evo-os.iso: Debian 13 live system that boots straight into Evo OS in a kiosk browser.
set -euo pipefail
SRC="$1"            # folder with bundle/ and overlay/
OUT="$2"            # where to copy the finished ISO
B=/root/evo-iso
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq debootstrap xorriso squashfs-tools mtools dosfstools isolinux syslinux-common \
  grub-efi-amd64-bin grub-pc-bin wget cpio imagemagick qemu-system-x86 qemu-utils >/dev/null
if ! dpkg -s live-build 2>/dev/null | grep -q '20250505'; then
  wget -q -O /tmp/lb.deb https://deb.debian.org/debian/pool/main/l/live-build/live-build_20250505+deb13u1_all.deb
  apt-get install -y -qq /tmp/lb.deb >/dev/null
fi
[ -e /usr/share/debootstrap/scripts/trixie ] || ln -s sid /usr/share/debootstrap/scripts/trixie
# Debian archive keyring for debootstrap on Ubuntu
if [ ! -s /usr/share/keyrings/debian-archive-keyring.gpg ]; then apt-get install -y -qq debian-archive-keyring >/dev/null; fi
mkdir -p $B; cd $B
lb clean --purge >/dev/null 2>&1 || true
rm -rf config
lb config --mode debian --distribution trixie --architectures amd64 \
  --binary-image iso-hybrid --bootloaders "grub-efi,syslinux" \
  --archive-areas "main contrib non-free-firmware" \
  --mirror-bootstrap http://deb.debian.org/debian/ --mirror-binary http://deb.debian.org/debian/ \
  --keyring-packages debian-archive-keyring \
  --debian-installer none --apt-recommends false --firmware-chroot false --firmware-binary false \
  --memtest none --iso-volume EVO_OS --iso-application "Evo OS" --iso-publisher "Evolutions" \
  --bootappend-live "boot=live components quiet noautologin username=evo hostname=evo-os"
cat > config/package-lists/evo.list.chroot <<'PK'
live-boot
live-config
live-config-systemd
systemd-sysv
dbus
libpam-systemd
xserver-xorg
xinit
x11-xserver-utils
chromium
chromium-sandbox
fonts-dejavu-core
fonts-noto-color-emoji
network-manager
ca-certificates
tzdata
alsa-utils
qemu-guest-agent
spice-vdagent
python3-xlib
xfonts-base
systemd-timesyncd
e2fsprogs
grub-pc-bin
grub-efi-amd64-bin
grub2-common
dosfstools
squashfs-tools
parted
unattended-upgrades
apt-utils
python3-cryptography
PK
# files
mkdir -p config/includes.chroot/opt
rm -rf config/includes.chroot/opt/evo-os
cp -r "$SRC/bundle" config/includes.chroot/opt/evo-os
cp -r "$SRC/overlay/." config/includes.chroot/
chmod +x config/includes.chroot/etc/skel/.xinitrc
chmod +x config/includes.chroot/usr/local/bin/evo-manager config/includes.chroot/usr/local/lib/evo/evo-sysguard
mkdir -p config/hooks/normal config/includes.chroot/etc/systemd/system/getty@tty1.service.d
cat > config/hooks/normal/9000-evo-user.hook.chroot <<'HK'
#!/bin/sh
set -e
G=""; for g in audio video input netdev render; do getent group $g >/dev/null && G="$G${G:+,}$g"; done
id evo >/dev/null 2>&1 || useradd -m -s /bin/bash ${G:+-G $G} evo
passwd -d evo
chmod +x /usr/local/lib/evo/evo-setupd /usr/local/bin/evo-manager
systemctl enable evo-setupd.service
# only the Evo OS screen (tty1) logs in by itself; other consoles need the password
rm -f /lib/systemd/system-generators/live-config-getty-generator /usr/lib/systemd/system-generators/live-config-getty-generator
HK
chmod +x config/hooks/normal/9000-evo-user.hook.chroot
printf '[Service]\nExecStart=\nExecStart=-/sbin/agetty --autologin evo --noclear %%I $TERM\n' > config/includes.chroot/etc/systemd/system/getty@tty1.service.d/evo-autologin.conf
# boot menu branding: Evo splash and labels, short timeout
mkdir -p config/bootloaders
cp -r /usr/share/live/build/bootloaders/syslinux_common /usr/share/live/build/bootloaders/isolinux config/bootloaders/ 2>/dev/null || true
cp -r /usr/share/live/build/bootloaders/grub-pc config/bootloaders/ 2>/dev/null || true
grep -rl "Live system" config/bootloaders | xargs -r sed -i 's/Live system/Evo OS/g' || true
grep -rl "^timeout" config/bootloaders 2>/dev/null | xargs -r sed -i 's/^timeout .*/timeout 30/' || true
grep -rl "set timeout=" config/bootloaders 2>/dev/null | xargs -r sed -i 's/set timeout=.*/set timeout=3/' || true
echo "=== building (this takes a while)"
# UEFI menu: Evo OS labels and a 3 second timeout (it otherwise waits forever)
cat > config/hooks/normal/9100-evo-grub.hook.binary <<'HK'
#!/bin/sh
for f in boot/grub/grub.cfg; do
  [ -f "$f" ] || continue
  sed -i 's/Live system/Evo OS/g' "$f"
  grep -q '^set timeout=' "$f" || sed -i '1i set default=0\nset timeout=3' "$f"
done
HK
chmod +x config/hooks/normal/9100-evo-grub.hook.binary
lb build 2>&1 | tail -n 60; test -n "$(ls -1 $B/*.iso 2>/dev/null)"
ISO=$(ls -1 $B/*.iso | head -1)
cp "$ISO" "$OUT/evo-os.iso"
ls -la "$OUT/evo-os.iso"
