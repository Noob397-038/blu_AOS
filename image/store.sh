#!/bin/sh
# Put a build into the version store (docs/VERSIONING.md, "The version archive"):  image/store.sh VERSION
#
#   /srv/bluaos/Versions/BluAOS-VERSION/
#     bluaos-VERSION.iso                 the image (none for a build that failed before it had one)
#     bluaos-VERSION.update              its update package, signed (bluaos/updatepkg.py; image/update-package.py)
#     docs/                              everything else about it
#       bluaos-VERSION.iso.sha256
#       bluaos-VERSION.update.sha256
#       version.json                     what the build wrote about itself (number, channel, commit, date)
#       build.log                        the build's own record, when there is one ($WORK/build-VERSION.log)
#       tests/                           one folder per test: reports, photos, video, logs
#       CHANGES.md                       written by hand: what changed, status, known issues
#
# The store is a space of its own, outside the repository and every image and build ($BLUAOS_STORE, default
# /srv/bluaos/Versions). Nothing in it is ever overwritten or deleted from here: a version that is stored
# already is refused, and the copy is read back and checked against the image's sum before it counts.
#
# An update package for a version stored before there were any, made from its own stored image:
#   image/store.sh --package VERSION
#
# Copy a stored version to the second store on the portable SSD, only when asked:
#   image/store.sh --to-ssd VERSION
# The version's whole folder goes across in the same layout ($BLUAOS_SSD_STORE, default
# /srv/bluaos-ssd/Versions). A version already there gets what it lacks (image/store-sync.py): every file the laptop
# has that the SSD does not, and every record only added to since (a CHANGES.md with new notes). Nothing else there is
# overwritten (an image, a package or a sum never; a file that differs otherwise is said, and left), nothing deleted. The SSD is exFAT, which has no owners and no read-only locks, so neither store's
# rules lean on them: "never overwritten" is the check that the version is not there yet, and "the same image"
# is its SHA-256, checked before the copy and read back after it.

set -eu
WORK=${BLUAOS_BUILD:-$HOME/bluaos-build}
OUT=$WORK/out
STORE=${BLUAOS_STORE:-/srv/bluaos/Versions}
SSD=${BLUAOS_SSD_STORE:-/srv/bluaos-ssd/Versions}

fail() { printf 'store.sh: %s\n' "$*" >&2; exit 1; }
sum_of() { sha256sum "$1" | cut -d' ' -f1; }

TO_SSD=
PACKAGE=
[ "${1:-}" = "--to-ssd" ] && { TO_SSD=1; shift; }
[ "${1:-}" = "--package" ] && { PACKAGE=1; shift; }
VERSION=${1:-}
printf '%s\n' "$VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$' ||
    fail "give the version: image/store.sh 1.1.3.0  (or image/store.sh --to-ssd 1.1.3.0)"
[ -d "$STORE" ] || fail "no version store at $STORE (it is made once: see docs/VERSIONING.md)"
HOME_OF=$STORE/BluAOS-$VERSION

if [ -n "$TO_SSD" ]; then
    [ -d "$SSD" ] || fail "no SSD store at $SSD (plug the SSD in and mount it: mount /srv/bluaos-ssd)"
    [ -d "$HOME_OF" ] || fail "$VERSION is not in the version store ($HOME_OF): store it first"
    THERE=$SSD/BluAOS-$VERSION
    if [ -d "$THERE" ]; then
        echo "$THERE is on the SSD already: adding what it lacks"
        python3 "$(dirname "$0")/store-sync.py" "$HOME_OF" "$THERE"
        exit $?
    fi
    [ ! -e "$THERE.part" ] || fail "an unfinished copy is at $THERE.part (left by an earlier run): nothing changed"
    IMAGE=$HOME_OF/bluaos-$VERSION.iso
    sum=
    if [ -f "$IMAGE" ]; then
        sum=$(cut -d' ' -f1 "$HOME_OF/docs/bluaos-$VERSION.iso.sha256")
        [ "$(sum_of "$IMAGE")" = "$sum" ] || fail "$IMAGE does not match its stored sum: nothing copied"
    fi
    # Into a .part folder first, so a copy that stops halfway can never be taken for a stored version.
    mkdir "$THERE.part"
    cp -R --preserve=timestamps "$HOME_OF/." "$THERE.part/"
    sync
    if [ -n "$sum" ] && [ "$(sum_of "$THERE.part/bluaos-$VERSION.iso")" != "$sum" ]; then
        rm -rf "$THERE.part"; fail "the copy on the SSD did not read back the same: nothing kept"
    fi
    diff -rq --exclude="bluaos-$VERSION.iso" "$HOME_OF" "$THERE.part" >/dev/null || {
        rm -rf "$THERE.part"; fail "the docs on the SSD did not read back the same: nothing kept"; }
    mv "$THERE.part" "$THERE"
    echo "copied to the SSD: $THERE${sum:+ ($sum)}"
    exit 0
fi

# A package into its version's folder: copied as .part, checked against its sum, then named; never overwritten.
keep_package() {
    from=$1 sums=$2
    target=$HOME_OF/bluaos-$VERSION.update
    [ ! -e "$target" ] || fail "$target is there already: nothing changed"
    psum=$(cut -d' ' -f1 "$sums")
    [ "$(sum_of "$from")" = "$psum" ] || fail "$from does not match its own sum"
    cp "$from" "$target.part"
    [ "$(sum_of "$target.part")" = "$psum" ] || { rm -f "$target.part"; fail "the package did not read back the same"; }
    mv "$target.part" "$target"
    chmod a-w "$target" 2>/dev/null || true
    [ -e "$HOME_OF/docs/bluaos-$VERSION.update.sha256" ] || printf '%s  bluaos-%s.update\n' "$psum" "$VERSION" \
        > "$HOME_OF/docs/bluaos-$VERSION.update.sha256"
    echo "stored: $target ($psum)"
}

if [ -n "$PACKAGE" ]; then
    [ -f "$HOME_OF/bluaos-$VERSION.iso" ] || fail "$VERSION has no stored image to make its package from"
    [ ! -e "$HOME_OF/bluaos-$VERSION.update" ] || fail "$HOME_OF holds its package already: nothing changed"
    work=$(mktemp -d "$WORK/package-XXXXXX")
    trap 'rm -rf "$work"' EXIT
    record=$HOME_OF/docs/version.json
    set -- "$HOME_OF/bluaos-$VERSION.iso" "$VERSION" --out "$work" \
        --key "${BLUAOS_UPDATE_KEY:-$HOME/bluaos-build/keys/update-signing.pem}"
    [ -n "${BLUAOS_UPDATE_PUBLIC:-}" ] && set -- "$@" --public "$BLUAOS_UPDATE_PUBLIC"
    [ -f "$record" ] && set -- "$@" --record "$record"
    python3 "$(dirname "$0")/update-package.py" "$@" > "$work/made.log" || { cat "$work/made.log" >&2; fail "no package made"; }
    keep_package "$work/bluaos-$VERSION.update" "$work/bluaos-$VERSION.update.sha256"
    exit 0
fi

IMAGE=$OUT/bluaos-$VERSION.iso
[ ! -e "$HOME_OF/bluaos-$VERSION.iso" ] || fail "$HOME_OF holds its image already: nothing changed"

mkdir -p "$HOME_OF/docs/tests"
if [ -f "$IMAGE" ]; then
    sum=$(cut -d' ' -f1 "$IMAGE.sha256")
    [ "$(sum_of "$IMAGE")" = "$sum" ] || fail "$IMAGE does not match its own sum"
    cp "$IMAGE" "$HOME_OF/bluaos-$VERSION.iso.part"
    [ "$(sum_of "$HOME_OF/bluaos-$VERSION.iso.part")" = "$sum" ] || {
        rm -f "$HOME_OF/bluaos-$VERSION.iso.part"; fail "the copy did not read back the same"; }
    mv "$HOME_OF/bluaos-$VERSION.iso.part" "$HOME_OF/bluaos-$VERSION.iso"
    # Read-only where the store can hold that (ext4); exFAT cannot, and the rule above does not need it.
    chmod a-w "$HOME_OF/bluaos-$VERSION.iso" 2>/dev/null || true
    [ -e "$HOME_OF/docs/bluaos-$VERSION.iso.sha256" ] || cp "$IMAGE.sha256" "$HOME_OF/docs/bluaos-$VERSION.iso.sha256"
    echo "stored: $HOME_OF/bluaos-$VERSION.iso ($sum)"
    if [ -f "$OUT/bluaos-$VERSION.update" ]; then
        keep_package "$OUT/bluaos-$VERSION.update" "$OUT/bluaos-$VERSION.update.sha256"
    fi
else
    echo "no image for $VERSION: storing its record only (a build that failed before it had one)"
fi
# Each build's own record and log, kept under its version so a later build cannot be taken for it.
RECORD=$OUT/version-$VERSION.json
[ -f "$RECORD" ] || RECORD=$OUT/version.json
if grep -q "\"version\": \"$VERSION\"" "$RECORD" 2>/dev/null; then
    [ -e "$HOME_OF/docs/version.json" ] || cp "$RECORD" "$HOME_OF/docs/version.json"
fi
if [ -f "$WORK/build-$VERSION.log" ] && [ ! -e "$HOME_OF/docs/build.log" ]; then
    cp "$WORK/build-$VERSION.log" "$HOME_OF/docs/build.log"
fi
[ -f "$HOME_OF/docs/CHANGES.md" ] || echo "now write $HOME_OF/docs/CHANGES.md (what changed, status, known issues)"
