#!/bin/sh
# Build the Blu AOS installer image: one .iso that starts on UEFI (Secure Boot on or off) and on older
# BIOS machines, shows only Blu AOS from the first picture on, checks the machine, and installs Blu AOS
# onto its disk in the agreed layout.
#
#   image/build.sh [UBUNTU_SERVER_ISO]          build, or carry on from where the last build stopped
#   image/build.sh --from STAGE [ISO]           build again from STAGE on (stages are listed below)
#   image/build.sh --clean [ISO]                throw the work away and build from the start
#   image/build.sh --until STAGE ...            stop once STAGE is done (the rest later, with --from)
#
# The Ubuntu Server 26.04.1 installer image is the starting point (default: the newest
# ubuntu-*-live-server-amd64.iso in $HOME). Its base system, kernel and signed boot loaders are used as
# they are; what Blu AOS needs on top comes from Ubuntu's package archive (so this needs the internet).
# Nothing here needs administrator rights: the system is put together in a user namespace (bwrap),
# with fakeroot keeping who owns each file.
#
# Work and result go to $BLUAOS_BUILD (default ~/bluaos-build). The image is named by its version
# (docs/VERSIONING.md): $BLUAOS_BUILD/out/bluaos-1.1.3.0.iso, with out/bluaos.iso pointing at the newest. A
# new build number is taken each time Blu AOS is put in (the blu stage), whether the build then works or not;
# image/store.sh puts the result in the version store.
# Blu inside (B = 2): with BLUAOS_BLU=DIR (made by blu-theAGENT's packaging/bundle.py: DIR/blu-1.3.0.D/ with root/ and
# version.json, and DIR/models/), the image carries Blu under /opt/blu, its services, and its default models for the
# installer to put on the models volume; the version is then 1.2.C.D, D being the Blu build inside.
# Blu's worker (a third-party agent framework underneath Blu): with BLUAOS_WORKER=DIR (the framework's folder, with its licence), the
# image carries it at /usr/lib/blu/worker (engine/, LICENSE, lib/ installed from DIR/wheels with no network).
# Google Chrome comes from Google's signed archive (image/chrome.sh): its key is checked by GOOGLE_KEY's fingerprint.
# The driver key (Blu AOS's own, for the drivers it signs itself) is kept in $BLUAOS_BUILD/keys, never in the
# repository: made there on the first build. It is a development key until the signing step replaces it.
#
# Stages, in order:
#   tools     the image tools this machine lacks are fetched into the work folder (nothing is installed)
#   base      Ubuntu Server's minimal system, taken out of the installer image
#   packages  what Blu AOS runs on added from the archive, what it never uses taken away
#   drivers   the driver set (image/drivers/$BLUAOS_DRIVERS.sh, default pc): the drivers a machine may need
#             beyond Linux's own, each one used only on the hardware that needs it (bluaos/drivers.py)
#   blu       Blu AOS itself, read-only under /opt/bluaos
#   config    the machine set up: the blu account, the services, no terminal anywhere, the Blu name
#   boot      the boot pictures drawn, the start-up system (initrd) made
#   system    the read-only system image (erofs) and its dm-verity hash tree
#   iso       the bootable .iso

set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
WORK=${BLUAOS_BUILD:-$HOME/bluaos-build}
ROOT=$WORK/rootfs
STATE=$WORK/fakeroot.state
OUT=$WORK/out
TREE=$OUT/tree
STAGES="tools base packages drivers blu config boot system iso update"
DRIVERS=${BLUAOS_DRIVERS:-pc}
BLU_BUNDLE=""
BLU_MODELS=""
if [ -n "${BLUAOS_BLU:-}" ]; then
    BLU_BUNDLE=$(ls -d "$BLUAOS_BLU"/blu-1.3.0.* 2>/dev/null | grep -v '\.update' | sort -V | tail -n 1)
    BLU_MODELS=$BLUAOS_BLU/models
    [ -n "$BLU_BUNDLE" ] && [ -f "$BLU_BUNDLE/version.json" ] || { echo "build.sh: no Blu build in $BLUAOS_BLU" >&2; exit 1; }
fi
KEYS=$WORK/keys
WORKER=${BLUAOS_WORKER:-}
GOOGLE_KEY_URL=https://dl.google.com/linux/linux_signing_key.pub
GOOGLE_KEY=EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796      # Google's Linux package signing key (since 2016)

say()  { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
fail() { printf 'build.sh: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

# --- what goes into the system ---------------------------------------------------------------------------

# Taken away from Ubuntu Server's minimal system: what a Blu AOS machine never uses. Snaps, cloud
# set-up and Ubuntu's own updaters (Blu AOS is updated as a whole image), kernel headers and debugging
# tools, and firmware for data-centre hardware (network switches, storage adapters, ARM laptops).
REMOVE="linux-generic linux-image-generic linux-firmware snapd cloud-init cloud-init-base cloud-initramfs-copymods cloud-initramfs-dyn-netconf
    ubuntu-pro-client ubuntu-pro-client-l10n landscape-common apport apport-core-dump-handler python3-apport
    unattended-upgrades update-notifier-common update-manager-core motd-news-config lxd-agent-loader
    linux-headers-generic linux-headers-7.0.0-30 linux-headers-7.0.0-30-generic linux-tools-common
    linux-tools-7.0.0-30 linux-tools-7.0.0-30-generic linux-perf bpftrace crash
    linux-firmware-mellanox-spectrum linux-firmware-marvell-prestera linux-firmware-netronome
    linux-firmware-qlogic linux-firmware-qualcomm-misc linux-firmware-qualcomm-graphics
    plymouth-theme-ubuntu-text popularity-contest"

# Added, as scripts/install.sh adds them to an ordinary Ubuntu (the same lists), and what the image
# itself needs: the boot splash, and the installer's tools for disks and boot loaders.
ADD_SCREEN="xserver-xorg-core xserver-xorg-input-libinput xserver-xorg-video-fbdev xinit xauth
    x11-xserver-utils x11-xkb-utils libgl1-mesa-dri libegl-mesa0 libglx-mesa0 dmz-cursor-theme xvfb"
ADD_SHELL="python3 python3-pyqt6 python3-pyqt6.qtwebengine python3-pyqt6.qtqml fonts-noto-core fonts-noto-color-emoji fonts-dejavu-mono
    fonts-dejavu-core python3-cryptography"
ADD_MACHINE="bluez pipewire pipewire-audio pipewire-pulse wireplumber pulseaudio-utils alsa-utils udisks2
    upower polkitd wpasupplicant network-manager network-manager-config-connectivity-ubuntu wireless-regdb
    ca-certificates pciutils thermald tlp nftables modemmanager mobile-broadband-provider-info
    usb-modeswitch usb-modeswitch-data usbmuxd usb.ids bubblewrap libnss-mdns avahi-daemon"
ADD_IMAGE="plymouth plymouth-themes gdisk dosfstools e2fsprogs lvm2 efibootmgr grub-pc-bin
    cryptsetup-bin xz-utils zstd kmod"
# Blu's English voice: espeak-ng turns words into the sounds Piper's voice speaks (run as a program of its own).
ADD_BLU="espeak-ng"
# Apps (docs/contract/APP-PACKAGE.md, "The sandbox"): what an app finds in /usr besides Python, so it need not bring
# them (Blu Docs: pictures in .xlsx); and pdftotext, with which Blu AOS reads an app's PDF for Blu (bluaos/appfiles.py).
ADD_APPS="python3-lxml python3-pil poppler-utils"
# Music: GStreamer plays mp3, m4a/aac (libav), flac, wav and ogg, and hears what the computer plays (the nucleus).
ADD_MEDIA="gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-pulseaudio gstreamer1.0-libav
    gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 python3-gst-1.0"

# Kept although the metapackages that brought them go: the installer image's own kernel (it is signed,
# so it starts with Secure Boot on) and its modules, microcode, and the firmware every kind of PC needs
# (every linux-firmware-* part that is not in REMOVE stays too: image/packages.sh).
KEEP="linux-image-7.0.0-30-generic linux-modules-7.0.0-30-generic amd64-microcode intel-microcode
    firmware-sof-signed"

# --- the work folder ---------------------------------------------------------------------------------------

FROM=
UNTIL=
CLEAN=no
ISO_IN=
while [ $# -gt 0 ]; do
    case "$1" in
        --from) [ $# -ge 2 ] || fail "--from needs a stage: $STAGES"; FROM=$2; shift ;;
        --clean) CLEAN=yes ;;
        --until) [ $# -ge 2 ] || fail "--until needs a stage: $STAGES"; UNTIL=$2; shift ;;
        -h|--help) awk 'NR > 1 && /^#/ { print; next } NR > 1 { exit }' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        -*) fail "unknown option: $1" ;;
        *) ISO_IN=$1 ;;
    esac
    shift
done
for named in $FROM $UNTIL; do
    case " $STAGES " in *" $named "*) ;; *) fail "no stage \"$named\": $STAGES" ;; esac
done
if [ -z "$ISO_IN" ]; then
    ISO_IN=$(ls -1 "$HOME"/ubuntu-*-live-server-amd64.iso 2>/dev/null | sort | tail -n 1 || true)
fi
[ -n "$ISO_IN" ] && [ -f "$ISO_IN" ] || fail "no Ubuntu Server installer image: give its path (ubuntu-26.04.1-live-server-amd64.iso)"

mkdir -p "$WORK" "$OUT" "$WORK/drivers"
# out/bluaos.iso only points at the newest image; one that is a file of its own is an older build's only copy.
if [ -f "$OUT/bluaos.iso" ] && [ ! -L "$OUT/bluaos.iso" ]; then
    fail "$OUT/bluaos.iso is an image of its own: rename it bluaos-<its version>.iso (and store it) first"
fi
if [ "$CLEAN" = yes ]; then
    step "Starting afresh"
    for stage in $STAGES; do rm -f "$WORK/.done-$stage"; done
fi
# --from STAGE: that stage and every later one are done again.
if [ -n "$FROM" ]; then
    redo=no
    for stage in $STAGES; do
        [ "$stage" = "$FROM" ] && redo=yes
        [ "$redo" = yes ] && rm -f "$WORK/.done-$stage"
    done
fi
done_already() { [ -f "$WORK/.done-$1" ]; }
mark_done() { date -u +%FT%TZ > "$WORK/.done-$1"; }

# Tools fetched by the tools stage live here, and are used before the machine's own.
TOOLS=$WORK/tools/root
PATH=$TOOLS/usr/bin:$TOOLS/usr/sbin:$PATH
LD_LIBRARY_PATH=$TOOLS/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
export PATH LD_LIBRARY_PATH

# Run a command inside the system being built, as if root there: bwrap gives it the system as its own /,
# and fakeroot answers for who owns what (recorded in $STATE, so the image is made with the right owners).
in_root() {
    bwrap --unshare-user --unshare-pid --die-with-parent \
        --bind "$ROOT" / --dev /dev --proc /proc --ro-bind /sys /sys --tmpfs /tmp --tmpfs /run \
        --ro-bind /run/systemd/resolve /run/systemd/resolve \
        --bind "$WORK/cache/apt" /var/cache/apt/archives \
        --ro-bind "$HERE" /run/image --ro-bind "$OUT" /run/out --bind "$WORK/drivers" /run/drivers \
        --dir /run/fr --ro-bind "$(command -v faked-sysv)" /run/fr/faked \
        --ro-bind "$FAKEROOT_LIB" /run/fr/libfakeroot.so \
        --ro-bind "$(command -v fakeroot)" /run/fr/fakeroot --bind "$STATE" /run/fr/state \
        --setenv PATH /usr/sbin:/usr/bin:/sbin:/bin --setenv LANG C.UTF-8 --setenv HOME /root \
        --setenv DEBIAN_FRONTEND noninteractive --setenv SYSTEMD_OFFLINE 1 --unsetenv LD_LIBRARY_PATH \
        --setenv FAKEROOTDONTTRYCHOWN 1 \
        /bin/sh /run/fr/fakeroot -f /run/fr/faked -l /run/fr/libfakeroot.so -i /run/fr/state -s /run/fr/state -- "$@"
}

# The same pretend root on this side, for reading the system with its owners (making the image).
as_root() { FAKEROOTDONTTRYCHOWN=1 fakeroot -i "$STATE" -s "$STATE" -- "$@"; }

FAKEROOT_LIB=/usr/lib/x86_64-linux-gnu/libfakeroot/libfakeroot-sysv.so

# --- stages ------------------------------------------------------------------------------------------------

stage_tools() {
    step "Checking the tools"
    for tool in bwrap fakeroot faked-sysv unsquashfs mkfs.vfat veritysetup python3; do
        have "$tool" || fail "$tool is missing on this machine (packages: bubblewrap fakeroot squashfs-tools dosfstools cryptsetup-bin)"
    done
    [ -f "$FAKEROOT_LIB" ] || fail "fakeroot's library is missing ($FAKEROOT_LIB)"
    python3 -c "import PyQt6.QtGui" 2>/dev/null || fail "python3-pyqt6 is missing: the boot pictures are drawn with Blu AOS's own code"
    missing=
    have xorriso || missing="$missing xorriso"
    have mkfs.erofs || missing="$missing erofs-utils"
    have mcopy || missing="$missing mtools"
    if [ -n "$missing" ]; then
        say "Fetching into the work folder (nothing is installed):$missing"
        mkdir -p "$WORK/tools/debs"
        # shellcheck disable=SC2086
        urls=$(apt-get install --no-install-recommends --print-uris -y -o Debug::NoLocking=1 $missing 2>/dev/null \
            | sed -n "s/^'\([^']*\)'.*/\1/p")
        [ -n "$urls" ] || fail "apt could not say where to get:$missing"
        (cd "$WORK/tools/debs" && for url in $urls; do wget -q -nc "$url" || exit 1; done) || fail "could not download the tools"
        for deb in "$WORK"/tools/debs/*.deb; do dpkg-deb -x "$deb" "$TOOLS"; done
    fi
    for tool in xorriso mkfs.erofs mcopy mformat; do have "$tool" || fail "$tool still missing"; done
}

stage_base() {
    step "Taking Ubuntu Server's minimal system out of $(basename "$ISO_IN")"
    mkdir -p "$WORK/iso-x"
    rm -rf "$WORK/iso-x/EFI" "$WORK/iso-x/boot-grub"
    xorriso -osirrox on -indev "$ISO_IN" \
        -extract /casper/ubuntu-server-minimal.squashfs "$WORK/iso-x/minimal.squashfs" \
        -extract /EFI "$WORK/iso-x/EFI" -extract /boot/grub "$WORK/iso-x/boot-grub" >/dev/null 2>&1 \
        || fail "could not read $(basename "$ISO_IN")"
    chmod -R u+w "$WORK/iso-x"
    if [ -d "$ROOT" ]; then
        chmod -R u+w "$ROOT" 2>/dev/null || true
        rm -rf "$ROOT"
    fi
    rm -f "$STATE"; : > "$STATE"
    as_root unsquashfs -q -n -d "$ROOT" "$WORK/iso-x/minimal.squashfs"
    rm -f "$ROOT/etc/apt/sources.list.d/cdrom.sources"
}

stage_packages() {
    step "Adding what Blu AOS runs on, taking away what it never uses"
    mkdir -p "$WORK/cache/apt/partial"
    # Nothing is started while packages are put in.
    printf '#!/bin/sh\nexit 101\n' > "$ROOT/usr/sbin/policy-rc.d"
    chmod 755 "$ROOT/usr/sbin/policy-rc.d"
    in_root /bin/sh /run/image/packages.sh "$(echo $REMOVE)" "$(echo $ADD_SCREEN $ADD_SHELL $ADD_MACHINE $ADD_IMAGE $ADD_MEDIA $ADD_BLU $ADD_APPS)" \
        "$(echo $KEEP)"
    step "Adding Google Chrome (from Google's signed archive)"
    mkdir -p "$WORK/chrome"
    curl -fsSL "$GOOGLE_KEY_URL" -o "$WORK/chrome/google.asc" || fail "could not fetch Google's signing key"
    found=$(gpg --show-keys --with-colons "$WORK/chrome/google.asc" 2>/dev/null | awk -F: '$1 == "fpr" { print $10 }')
    echo "$found" | grep -qx "$GOOGLE_KEY" || fail "Google's signing key is not the one expected ($GOOGLE_KEY)"
    gpg --dearmor < "$WORK/chrome/google.asc" > "$WORK/chrome/google-chrome.gpg"
    as_root install -D -m 644 "$WORK/chrome/google-chrome.gpg" "$ROOT/usr/share/keyrings/google-chrome.gpg"
    in_root /bin/sh /run/image/chrome.sh
}

stage_drivers() {
    step "Adding the driver set \"$DRIVERS\" (image/drivers/$DRIVERS.sh)"
    [ -f "$HERE/drivers/$DRIVERS.sh" ] || fail "no driver set image/drivers/$DRIVERS.sh"
    # Blu AOS's driver key: made once, kept beside the work, never in the repository.
    if [ ! -f "$KEYS/drivers.key" ] || [ ! -f "$KEYS/drivers.der" ]; then
        say "Making Blu AOS's driver key (development key) in $KEYS"
        mkdir -p "$KEYS"
        chmod 700 "$KEYS"
        openssl req -new -x509 -newkey rsa:2048 -nodes -sha256 -days 36500 \
            -subj "/CN=Blu AOS driver key (development)/" \
            -addext "extendedKeyUsage=codeSigning,1.3.6.1.4.1.2312.16.1.2" -addext "keyUsage=digitalSignature" \
            -keyout "$KEYS/drivers.key" -outform DER -out "$KEYS/drivers.der" >/dev/null 2>&1 \
            || fail "could not make the driver key (openssl)"
        chmod 600 "$KEYS/drivers.key"
    fi
    rm -rf "$WORK/drivers"
    mkdir -p "$WORK/drivers/iso" "$WORK/drivers/key"
    cp "$KEYS/drivers.key" "$KEYS/drivers.der" "$WORK/drivers/key/"
    # NVIDIA's packages as Ubuntu's own installer image carries them: the libraries of the same version as
    # Canonical's signed kernel modules for this kernel.
    for deb in $(xorriso -indev "$ISO_IN" -find /pool -name '*-580-server*.deb' 2>/dev/null | tr -d "'") \
        $(xorriso -indev "$ISO_IN" -find /pool -name 'linux-signatures-nvidia-*.deb' 2>/dev/null | tr -d "'"); do
        xorriso -osirrox on -indev "$ISO_IN" -extract "$deb" "$WORK/drivers/iso/$(basename "$deb")" >/dev/null 2>&1 \
            || fail "could not read $deb from $(basename "$ISO_IN")"
    done
    chmod -R u+w "$WORK/drivers/iso"
    [ -n "$(ls "$WORK/drivers/iso")" ] || fail "no NVIDIA packages on $(basename "$ISO_IN")"
    printf '#!/bin/sh\nexit 101\n' > "$ROOT/usr/sbin/policy-rc.d"
    chmod 755 "$ROOT/usr/sbin/policy-rc.d"
    in_root /bin/sh "/run/image/drivers/$DRIVERS.sh"
    # Every part Blu AOS promises (image/drivers/parts.json) has its modules and firmware in the system.
    python3 "$HERE/drivers/check-parts.py" "$ROOT" || fail "a promised PC part has no driver or firmware (see above)"
    rm -rf "$WORK/drivers"
    mkdir -p "$WORK/drivers"
}

# --- which build this is (docs/VERSIONING.md) -------------------------------------------------------------

STORE=${BLUAOS_STORE:-/srv/bluaos/Versions}

# C, the Blu AOS build count: one more than the highest used so far, here ($WORK/build-number) or in the
# version store, so that a number is never used twice. 1.1.1.0 and 1.1.2.0 were built before it was counted.
take_version() {
    last=$(cat "$WORK/build-number" 2>/dev/null || echo 2)
    for folder in "$STORE"/BluAOS-*; do
        used=$(printf '%s\n' "${folder##*/}" | sed -n 's/^BluAOS-[0-9]*\.[0-9]*\.\([0-9]*\)\.[0-9]*$/\1/p')
        [ -n "$used" ] && [ "$used" -gt "$last" ] && last=$used
    done
    [ "$last" -ge 2 ] || last=2
    number=$((last + 1))
    echo "$number" > "$WORK/build-number"
    parts=$(cd "$REPO" && python3 -c 'from bluaos import version; print(version.GENERATION, version.PACKAGE)')
    VERSION="${parts% *}.${parts#* }.$number.0"
    blu=""
    if [ -n "$BLU_BUNDLE" ]; then
        # Blu inside: B = 2, and D is the Blu build that is inside (Blu alone is 1.3.0.D).
        d=$(sed -n 's/.*"version": "1\.3\.0\.\([0-9]*\)".*/\1/p' "$BLU_BUNDLE/version.json")
        [ -n "$d" ] || fail "$BLU_BUNDLE/version.json says no Blu build (1.3.0.D)"
        VERSION="${parts% *}.2.$number.$d"
        blu=$(sed -n 's/.*"version": "\([0-9.]*\)".*"commit": "\([^"]*\)".*/, "blu": {"version": "\1", "commit": "\2"}/p' \
            "$BLU_BUNDLE/version.json")
    fi
    commit=$(git -C "$REPO" rev-parse --short=7 HEAD 2>/dev/null || echo "")
    # A build from a tree with changes not yet committed says so: its commit alone would not be what it is.
    if [ -n "$commit" ] && [ -n "$(git -C "$REPO" status --porcelain --untracked-files=no 2>/dev/null)" ]; then
        commit="$commit+"
    fi
    kind=$(key_kind)
    keyfield=""
    [ "$kind" = "test" ] && keyfield=', "key": "test"'
    printf '{"version": "%s", "channel": "Internal", "commit": "%s", "date": "%s"%s, "owner": "%s"%s}\n' \
        "$VERSION" "$commit" "$(date -u +%F)" "$blu" "OceanBlu Technologies & Ventures Ltd." "$keyfield" > "$OUT/version.json"
    [ "$kind" = "test" ] && say "Signed with this build machine's TEST key: the image says so"
    cp "$OUT/version.json" "$OUT/version-$VERSION.json"      # kept per version: the next build writes version.json again
    say "This is build $VERSION (commit ${commit:-unknown})"
}

# Which update key signs this build: the one whose public half is in the repository ("release"), or a build machine's
# own TEST key ("test": the image then carries that key's public half and says "test key" in its record and in
# Settings › About), or none.
update_key() { echo "${BLUAOS_UPDATE_KEY:-$HOME/bluaos-build/keys/update-signing.pem}"; }
key_kind() {
    python3 - "$(update_key)" "$REPO/bluaos/data/update-key.pub" <<'PY'
import sys
from pathlib import Path
from cryptography.hazmat.primitives import serialization as s
try:
    key = s.load_pem_private_key(Path(sys.argv[1]).read_bytes(), None)
except (OSError, ValueError):
    print("none")
    raise SystemExit
public = key.public_key().public_bytes(s.Encoding.PEM, s.PublicFormat.SubjectPublicKeyInfo)
print("release" if public == Path(sys.argv[2]).read_bytes() else "test")
PY
}

# The build's own number: the record's first "version" (with Blu inside, the record also holds Blu's own version).
built_version() {
    sed -n 's/^{"version": "\([0-9.]*\)".*/\1/p' "$OUT/version.json" 2>/dev/null
}

stage_blu() {
    step "Putting Blu AOS in (read-only, under /opt/bluaos)"
    take_version
    as_root rm -rf "$ROOT/opt/bluaos"          # with fakeroot watching, so its record of these files goes too
    mkdir -p "$ROOT/opt/bluaos"
    # What a machine needs, and nothing of the work on it: no tests, no design references.
    (cd "$REPO" && tar --exclude=__pycache__ --exclude='*.pyc' -cf - bluaos screens scripts install sdk README.md NOTICE.md) \
        | as_root tar -C "$ROOT/opt/bluaos" --no-same-owner -xf -
    # The apps' module, where their sandbox finds it (docs/contract/APP-SDK.md).
    as_root mkdir -p "$ROOT/usr/lib/bluaos"
    as_root ln -sfn /opt/bluaos/sdk "$ROOT/usr/lib/bluaos/sdk"
    as_root cp "$OUT/version.json" "$ROOT/opt/bluaos/version.json"
    if grep -q '"key": "test"' "$OUT/version.json"; then
        # The TEST key's public half, in place of the release key's: this image takes updates signed with it only.
        python3 "$HERE/update-key.py" --public "$(update_key)" > "$WORK/update-key-test.pub" || fail "no TEST public key"
        as_root cp "$WORK/update-key-test.pub" "$ROOT/opt/bluaos/bluaos/data/update-key.pub"
    fi
    in_root /bin/sh -c 'chown -R root:root /opt/bluaos && chmod -R u=rwX,go=rX /opt/bluaos && chmod 755 /opt/bluaos/scripts/*.sh &&
        python3 -m compileall -q -d /opt/bluaos/bluaos /opt/bluaos/bluaos >/dev/null'
    as_root rm -rf "$ROOT/opt/blu" "$ROOT/etc/systemd/system/multi-user.target.wants/blu-"*.service \
        "$ROOT/etc/systemd/system/bluaos.service.d/blu-breakers.conf" "$ROOT/etc/systemd/system/bluaos-update.service.d/blu-breakers.conf"
    if [ -n "$BLU_BUNDLE" ]; then
        step "Putting Blu in (read-only, under /opt/blu), with its services (configure.sh switches them on)"
        (cd "$BLU_BUNDLE/root" && tar -cf - .) | as_root tar -C "$ROOT" --no-same-owner -xf -
        in_root /bin/sh -c 'chown -R root:root /opt/blu && chmod -R u=rwX,go=rX /opt/blu && chmod 755 /opt/blu/bin/* &&
            python3 -m compileall -q -d /opt/blu/blu /opt/blu/blu >/dev/null'
    fi
    as_root rm -rf "$ROOT/usr/lib/blu/worker"
    if [ -n "$WORKER" ]; then
        step "Putting Blu's worker's framework in (third-party framework, MIT, with its licence: /usr/lib/blu/worker)"
        [ -f "$WORKER/engine/run_agent.py" ] && [ -f "$WORKER/LICENSE" ] && [ -d "$WORKER/wheels" ] \
            || fail "no worker in $WORKER"
        rm -rf "$WORK/worker-lib"
        python3 -m pip install --quiet --no-index --no-deps --find-links "$WORKER/wheels" --target "$WORK/worker-lib" \
            -r "$WORKER/requirements.txt" || fail "the worker's packages did not install"
        as_root mkdir -p "$ROOT/usr/lib/blu/worker"
        (cd "$WORKER" && tar -cf - engine LICENSE COMMIT) | as_root tar -C "$ROOT/usr/lib/blu/worker" --no-same-owner -xf -
        (cd "$WORK" && tar -cf - worker-lib) | as_root tar -C "$ROOT/usr/lib/blu/worker" --no-same-owner -xf -
        as_root mv "$ROOT/usr/lib/blu/worker/worker-lib" "$ROOT/usr/lib/blu/worker/lib"
        in_root /bin/sh -c 'chown -R root:root /usr/lib/blu/worker && chmod -R u=rwX,go=rX /usr/lib/blu/worker'
    fi
}

stage_config() {
    step "Setting the machine up"
    # The signed boot loaders and GRUB's font, from Ubuntu's installer image, for configure.sh to put in.
    mkdir -p "$OUT/efi" "$OUT/grub"
    for file in bootx64.efi grubx64.efi mmx64.efi; do
        install -m 644 "$WORK/iso-x/EFI/boot/$file" "$OUT/efi/$file" || fail "no $file in $(basename "$ISO_IN")"
    done
    install -m 644 "$WORK/iso-x/boot-grub/fonts/unicode.pf2" "$OUT/grub/unicode.pf2"
    in_root /bin/sh /run/image/configure.sh
}

stage_boot() {
    step "Drawing the boot pictures"
    rm -rf "$OUT/art"
    QT_QPA_PLATFORM=offscreen python3 "$HERE/render.py" "$OUT/art" 2>&1 | grep -v "OpenType support missing" >&2 || true
    [ -f "$OUT/art/plymouth/card.png" ] || fail "the boot pictures were not drawn"
    in_root /bin/sh -c 'mkdir -p /usr/share/plymouth/themes/bluaos /usr/lib/bluaos/grub &&
        cp /run/out/art/plymouth/* /usr/share/plymouth/themes/bluaos/ && cp /run/out/art/grub/sky.png /usr/lib/bluaos/grub/'
    step "Making the start-up system (initrd)"
    in_root /bin/sh /run/image/initrd.sh
    mkdir -p "$TREE/bluaos"
    kver=$(ls "$ROOT/usr/lib/modules" | sort -V | tail -n 1)
    if [ -f "$ROOT/boot/vmlinuz-$kver" ]; then cp "$ROOT/boot/vmlinuz-$kver" "$TREE/bluaos/vmlinuz"; fi
    [ -f "$TREE/bluaos/vmlinuz" ] || fail "no kernel: $ROOT/boot/vmlinuz-$kver"
    cp "$ROOT/boot/initrd.bluaos" "$TREE/bluaos/initrd"
    # The kernel and initrd travel beside the system image (the boot loader reads them from there, and the
    # installer copies them to the boot partition); inside the image they would only be a second copy.
    in_root /bin/sh -c 'rm -f /boot/vmlinuz* /boot/initrd*'
}

stage_system() {
    step "Making the read-only system image"
    mkdir -p "$TREE/bluaos"
    rm -f "$TREE/bluaos/system.erofs" "$TREE/bluaos/system.verity"
    # zstd: nearly as small as xz, and several times quicker to read back on an old processor (level 9: the
    # higher levels took four times as long here for a few per cent). mkfs.erofs
    # keeps a working file as large as the image: it goes in the work folder, not in /tmp.
    mkdir -p "$WORK/tmp"
    # Its file-system UUID is the version's own (bluaos/version.py, system_uuid), the same wherever it is built.
    fsuuid=$(cd "$HERE/.." && python3 -c 'import sys; from bluaos.version import system_uuid; print(system_uuid(sys.argv[1]))' \
        "$(built_version)")
    TMPDIR=$WORK/tmp as_root mkfs.erofs -zzstd,level=9 -Efragments,ztailpacking -T0 -U"$fsuuid" --quiet \
        "$TREE/bluaos/system.erofs" "$ROOT"
    rm -rf "$WORK/tmp"
    veritysetup format "$TREE/bluaos/system.erofs" "$TREE/bluaos/system.verity" > "$WORK/verity.txt"
    sed -n 's/^Root hash:[[:space:]]*//p' "$WORK/verity.txt" > "$TREE/bluaos/roothash"
    [ -s "$TREE/bluaos/roothash" ] || fail "no root hash from veritysetup"
    say "System image: $(du -h "$TREE/bluaos/system.erofs" | cut -f1), root hash $(cut -c1-16 "$TREE/bluaos/roothash")..."
}

stage_iso() {
    step "Making the bootable image"
    VERSION=$(built_version)
    [ -n "$VERSION" ] || fail "no version: build again from the blu stage (--from blu)"
    # Nothing built before is ever overwritten: a version's image is made once.
    [ ! -e "$OUT/bluaos-$VERSION.iso" ] || fail "$OUT/bluaos-$VERSION.iso exists already: build again from the blu stage"
    # Blu's default models travel beside the system image, for the installer to put on the models volume (they are
    # never in a system copy, so an update never carries them: a model travels alone, when it changes).
    rm -rf "$TREE/models"
    if [ -n "$BLU_BUNDLE" ]; then
        [ -f "$BLU_MODELS/MANIFEST.json" ] || fail "no $BLU_MODELS/MANIFEST.json (blu-theAGENT packaging/bundle.py)"
        cp -rL "$BLU_MODELS" "$TREE/models"
    fi
    sh "$HERE/iso.sh" "$WORK" "$TREE" "$OUT/bluaos-$VERSION.iso"
    ln -sfn "bluaos-$VERSION.iso" "$OUT/bluaos.iso"
}

# The version's update package (bluaos/updatepkg.py), beside its image: signed with the update key, which is this build
# laptop's alone (image/update-key.py made it; never in any repository). Elsewhere there is no key, and no package.
stage_update() {
    step "Making the update package"
    VERSION=$(built_version)
    key=$(update_key)
    if [ ! -f "$key" ]; then
        say "(no update signing key at $key: no update package for $VERSION)"
        return 0
    fi
    record=$OUT/version-$VERSION.json
    [ -f "$record" ] || record=$OUT/version.json
    [ ! -e "$OUT/bluaos-$VERSION.update" ] || fail "$OUT/bluaos-$VERSION.update exists already"
    # A TEST-key build's package is checked against the TEST key's public half, the one its image carries.
    public=""
    if grep -q '"key": "test"' "$record"; then
        python3 "$HERE/update-key.py" --public "$key" > "$WORK/update-key-test.pub" || fail "no TEST public key"
        public="$WORK/update-key-test.pub"
    fi
    python3 "$HERE/update-package.py" "$OUT/bluaos-$VERSION.iso" "$VERSION" --record "$record" --key "$key" \
        ${public:+--public "$public"} --out "$OUT" > "$WORK/update-package.log" || fail "no update package (see $WORK/update-package.log)"
    tail -n 1 "$WORK/update-package.log"
}

for stage in $STAGES; do
    if done_already "$stage"; then
        say "($stage: done already)"
        continue
    fi
    case "$stage" in tools|base) ;; *) python3 "$HERE/prune-fakeroot.py" "$STATE" "$ROOT" ;; esac
    "stage_$stage"
    mark_done "$stage"
    if [ "$stage" = "$UNTIL" ]; then
        step "Stopped after \"$UNTIL\" (go on with: image/build.sh --from <next stage>)"
        exit 0
    fi
done

VERSION=$(built_version)
size=$(stat -c %s "$OUT/bluaos-$VERSION.iso")
step "Done: Blu AOS $VERSION, $OUT/bluaos-$VERSION.iso, $(( size / 1048576 )) MiB (store it: image/store.sh $VERSION)"
