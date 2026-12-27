#!/bin/sh
# The PC driver set: the drivers an ordinary PC may need beyond Linux's own, put into the system being built
# (image/build.sh, stage "drivers", as its pretend root). Which of them a PC gets is decided at every start
# by bluaos/drivers.py, from the set.json this writes; Blu's own machines will get a set of their own.
#
#   NVIDIA 580 (580.173.02, the version on Ubuntu Server 26.04.1's own installer image), for the NVIDIA
#   cards NVIDIA still supports (from 2014's Maxwell cards on: GeForce GTX 750 and the 900s), in its two
#   builds: the open kernel module (GeForce 16/20 and newer; the only one for the newest cards) and the
#   closed one (Maxwell, Pascal: the 900s and 10s). Both are signed by Canonical, so they load with Secure
#   Boot on: the closed one is linked
#   here from Canonical's own parts and checked against Canonical's sums, and Canonical's signatures are
#   put on it. Its programs and libraries go into the system, beside Mesa's.
#   Why 580-server and not 595-open (settled 4 Nov 2026, on blu2's RTX 4060, which runs 595-open from Ubuntu,
#   signed by Canonical): one image can carry only one version of NVIDIA's libraries, and 595 serves only
#   GeForce 16/20 and newer, while 580 is the last branch for the 900s and 10s still common in office PCs;
#   580-server is NVIDIA's long-term branch, and CUDA 13 programs (Blu Engine's, ~/blu-bench/build-cuda.sh)
#   run on it. Both are signed by Canonical for this kernel. An open-module card beside the processor's own
#   graphics gets it too (pc.json "second_chip"), so Blu Engine computes on it.
#   Broadcom's wl, for the Broadcom Wi-Fi cards Linux's own drivers cannot run here (pc-wl.ids): built
#   here from Broadcom's code for this kernel and signed with Blu AOS's driver key.
#
# Inputs, from image/build.sh: /run/drivers/iso (NVIDIA's packages, off Ubuntu's installer image) and
# /run/drivers/key (the driver key: drivers.key, drivers.der). The rest comes from Ubuntu's archive.

set -eu
KVER=7.0.0-30-generic
SET=/usr/lib/bluaos/drivers
IN=/run/drivers
WORK=/var/tmp/bluaos-drivers
APT="apt-get -y -q -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold -o APT::Sandbox::User=root"
# Needed only to make the drivers, and taken out again at the end.
BUILD_ONLY="make gcc-15 libc6-dev linux-headers-$KVER"

say() { printf '  %s\n' "$*"; }
fail() { printf 'pc.sh: %s\n' "$*" >&2; exit 1; }

[ -d /usr/lib/modules/$KVER ] || fail "the system's kernel is not $KVER"
[ -f "$IN/key/drivers.key" ] && [ -f "$IN/key/drivers.der" ] || fail "no driver key in $IN/key"
rm -rf "$WORK" "$SET"
mkdir -p "$WORK" "$SET/modules" "$SET/keys"
$APT update

# --- NVIDIA: the programs and libraries ------------------------------------------------------------------------
say "NVIDIA 580: libraries, display server driver, firmware"
nvidia=
for name in libnvidia-common libnvidia-compute libnvidia-gl libnvidia-cfg1 xserver-xorg-video-nvidia \
    nvidia-kernel-common nvidia-firmware nvidia-utils nvidia-compute-utils; do
    deb=$(ls "$IN"/iso/${name}-580-server*_580.173.02-*.deb 2>/dev/null | head -n 1)
    [ -n "$deb" ] || fail "no $name in $IN/iso"
    nvidia="$nvidia $deb"
done
# shellcheck disable=SC2086
$APT install --no-install-recommends $nvidia
# NVIDIA's packages keep Linux's own driver off every NVIDIA card: here bluaos-drivers decides that, card
# by card (an old card, or a laptop's second chip, keeps nouveau).
for conf in /lib/modprobe.d/nvidia-graphics-drivers.conf; do
    dpkg-divert --quiet --local --rename --divert "$conf.bluaos-off" --add "$conf"
done
[ ! -e /usr/lib/modprobe.d/nvidia-graphics-drivers.conf ] || fail "NVIDIA's blacklist of nouveau is still there"

# NVIDIA's own list of the cards each build serves (the set's device lists come from it). Ubuntu's minimal
# system keeps no /usr/share/doc, so it is read straight from the package.
dpkg-deb --fsys-tarfile "$(ls "$IN"/iso/nvidia-kernel-common-580-server_580.173.02-*.deb | head -n 1)" \
    | tar -xO ./usr/share/doc/nvidia-kernel-common-580-server/supported-gpus.json > "$WORK/supported-gpus.json"
[ -s "$WORK/supported-gpus.json" ] || fail "no supported-gpus.json in NVIDIA's package"

# --- NVIDIA: the kernel modules ---------------------------------------------------------------------------------
say "NVIDIA 580: the closed kernel module, linked from Canonical's parts, with Canonical's signatures"
mkdir -p "$WORK/closed"
for name in linux-objects-nvidia-580-server-$KVER linux-signatures-nvidia-$KVER; do
    deb=$(ls "$IN"/iso/${name}_*.deb 2>/dev/null | head -n 1)
    [ -n "$deb" ] || fail "no $name in $IN/iso"
    dpkg-deb -x "$deb" "$WORK/closed"
done
bits=$WORK/closed/lib/modules/$KVER/kernel/nvidia-580srv/bits
(cd "$bits" && sh ./BUILD >"$WORK/closed-build.log" 2>&1) || { tail -n 20 "$WORK/closed-build.log" >&2; fail "linking NVIDIA's closed module failed"; }
mkdir -p "$SET/modules/nvidia-closed"
for module in nvidia nvidia-modeset nvidia-drm nvidia-uvm; do
    install -m 644 "$bits/../$module.ko" "$SET/modules/nvidia-closed/$module.ko"
done

say "NVIDIA 580: the open kernel module, as Canonical built and signed it"
(cd "$WORK" && apt-get download -q -o APT::Sandbox::User=root "linux-modules-nvidia-580-server-open-$KVER") || fail "could not fetch NVIDIA's open module"
dpkg-deb -x "$WORK"/linux-modules-nvidia-580-server-open-${KVER}_*.deb "$WORK/open"
mkdir -p "$SET/modules/nvidia-open"
for module in nvidia nvidia-modeset nvidia-drm nvidia-uvm; do
    install -m 644 "$WORK/open/lib/modules/$KVER/kernel/nvidia-580srv-open/$module.ko" "$SET/modules/nvidia-open/$module.ko"
done

# --- Broadcom wl -------------------------------------------------------------------------------------------------
say "Broadcom wl: built for $KVER and signed with Blu AOS's driver key"
# shellcheck disable=SC2086
$APT install --no-install-recommends $BUILD_ONLY
(cd "$WORK" && apt-get download -q -o APT::Sandbox::User=root broadcom-sta-dkms) || fail "could not fetch Broadcom's wl"
dpkg-deb -x "$WORK"/broadcom-sta-dkms_*.deb "$WORK/wl"
src=$(ls -d "$WORK"/wl/usr/src/broadcom-sta-* | head -n 1)
(cd "$src" && make KVER=$KVER CC=x86_64-linux-gnu-gcc-15 >"$WORK/wl-build.log" 2>&1) \
    || { tail -n 30 "$WORK/wl-build.log" >&2; fail "building wl failed"; }
/usr/src/linux-headers-$KVER/scripts/sign-file sha512 "$IN/key/drivers.key" "$IN/key/drivers.der" "$src/wl.ko"
mkdir -p "$SET/modules/wl"
install -m 644 "$src/wl.ko" "$SET/modules/wl/wl.ko"
install -m 644 "$IN/key/drivers.der" "$SET/keys/bluaos-drivers.der"

# --- what the set holds, for bluaos-drivers ---------------------------------------------------------------------
say "The set's list (set.json)"
python3 /run/image/drivers/manifest.py "$SET" /run/image/drivers/pc.json
chmod -R u=rwX,go=rX "$SET"

# --- nothing of the making left behind ---------------------------------------------------------------------------
# shellcheck disable=SC2086
$APT purge $BUILD_ONLY linux-headers-7.0.0-30
$APT autoremove --purge
dpkg -l | awk 'NR > 5 && $1 ~ /c$/ { print $2 }' | xargs -r dpkg --purge
if dpkg -l | awk 'NR > 5 && $1 != "ii" { bad = 1 } END { exit !bad }'; then
    dpkg -l | awk 'NR > 5 && $1 != "ii"' >&2
    fail "some packages are not fully installed"
fi
rm -rf "$WORK" /usr/src/broadcom-sta-* /var/lib/apt/lists/* /var/cache/apt/*.bin
mkdir -p /var/lib/apt/lists/partial
[ "$(ls /usr/lib/modules)" = "$KVER" ] || fail "the kernel changed: $(ls /usr/lib/modules | tr '\n' ' ')"
say "Driver set: $(du -sh "$SET" | cut -f1) of modules, $(ls "$SET/modules" | tr '\n' ' ')"
