#!/bin/sh
# Run inside the system being built (image/build.sh, stage "packages"), as its pretend root.
#   packages.sh "REMOVE..." "ADD..." "KEEP..."
# Takes away what Blu AOS never uses, adds what it runs on, and leaves no downloaded package behind.

set -eu
REMOVE=$1
ADD=$2
KEEP=$3

export DEBIAN_FRONTEND=noninteractive

# ucf and ucfr empty their environment before they look at who they run as, which takes fakeroot away
# from them: here they would believe they are not root, and refuse. For the build only, they are
# diverted to copies that keep fakeroot's own variables; the originals come back at the end.
for tool in ucf ucfr; do
    if [ -f "/usr/bin/$tool" ] && ! dpkg-divert --list "/usr/bin/$tool" | grep -q bluaos; then
        dpkg-divert --quiet --local --rename --divert "/usr/bin/$tool.bluaos-real" --add "/usr/bin/$tool"
        sed 's/^\(\s*\)PATH|PWD|TERM) ;;/\1PATH|PWD|TERM|LD_PRELOAD|FAKEROOT*) ;;/' "/usr/bin/$tool.bluaos-real" > "/usr/bin/$tool"
        chmod 755 "/usr/bin/$tool"
        grep -q 'LD_PRELOAD|FAKEROOT' "/usr/bin/$tool" || { echo "packages.sh: could not adapt $tool" >&2; exit 1; }
    fi
done
undivert() {
    for tool in ucf ucfr; do
        if dpkg-divert --list "/usr/bin/$tool" | grep -q bluaos; then
            rm -f "/usr/bin/$tool"
            dpkg-divert --quiet --local --rename --remove "/usr/bin/$tool"
        fi
    done
}
trap undivert EXIT
APT="apt-get -y -q -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold -o APT::Sandbox::User=root"

# The kernel, its modules and the firmware stay whatever metapackage goes with what is removed.
firmware=$(dpkg-query -W -f '${Package} ${Status}\n' 'linux-firmware-*' 2>/dev/null | awk '/install ok installed/ { print $1 }')
keep=
for package in $KEEP $firmware; do
    case " $REMOVE " in *" $package "*) continue ;; esac
    keep="$keep $package"
done
# shellcheck disable=SC2086
apt-mark manual $keep >/dev/null
kernels_before=$(ls /usr/lib/modules)

$APT update
dpkg --configure -a || true
$APT -f install         # a run that stopped half way is finished first

# Only what is actually there is asked to go (a name that is not installed would stop apt).
present=
for package in $REMOVE; do
    if dpkg-query -W -f '${Status}' "$package" 2>/dev/null | grep -q "install ok installed"; then
        present="$present $package"
    fi
done
# shellcheck disable=SC2086
[ -z "$present" ] || $APT purge $present

# shellcheck disable=SC2086
$APT install --no-install-recommends $ADD
$APT autoremove --purge
# Every package the image has is set up; anything left half-way stops the build here.
dpkg --configure -a
# Gone but for their settings files (a removal that an earlier, stopped run began): gone entirely.
dpkg -l | awk 'NR > 5 && $1 ~ /c$/ { print $2 }' | xargs -r dpkg --purge
if dpkg -l | awk 'NR > 5 && $1 != "ii" { bad = 1 } END { exit !bad }'; then
    dpkg -l | awk 'NR > 5 && $1 != "ii"' >&2
    echo "packages.sh: some packages are not fully installed" >&2
    exit 1
fi
# The image's kernel is the one from the installer image, signed: no other may have come in on the side.
if [ "$(ls /usr/lib/modules)" != "$kernels_before" ]; then
    echo "packages.sh: the kernel changed ($(ls /usr/lib/modules | tr '\n' ' ')); expected $kernels_before" >&2
    exit 1
fi
# (The downloaded packages stay in the build's own cache, outside the image.)
rm -rf /var/lib/apt/lists/* /var/cache/apt/*.bin
mkdir -p /var/lib/apt/lists/partial
