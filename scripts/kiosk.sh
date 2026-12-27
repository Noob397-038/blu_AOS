#!/bin/sh
# Blu AOS on the machine's own screen: a display server with nothing on it but the shell.
#
#   kiosk.sh               what bluaos.service runs (as the account "blu", on the first screen)
#   kiosk.sh --installer   what the installer pendrive's bluaos-installer.service runs (as root)
#
# It is not meant to be run by hand: to see Blu AOS from another machine use scripts/remote.sh.
#
# The display server is started for this account only: a fresh key is made each time, and nothing
# else on the machine, or on the network, can put a window on the screen or read what is typed. It
# starts without clearing the screen, so the boot splash's picture stays until Blu AOS draws over it.
#
# Exit codes, which the image's /usr/lib/bluaos/screen turns into a message on the boot splash:
#   3  the display server did not start (after two of those, /run/bluaos/safe-graphics is set, and the
#      next start draws the plainest way there is)
#   4  the shell would not stay up (scripts/session.sh gave up)

HERE=$(cd "$(dirname "$0")/.." && pwd) || exit 1
SCREEN=:0
DISPLAY_FAILED=3
SAFE_FLAG=/run/bluaos/safe-graphics

SESSION="$HERE/scripts/session.sh"
if [ "${1-}" = "--installer" ]; then
    SESSION="$HERE/scripts/session.sh --installer"
fi

XORG=$(command -v Xorg)
XINIT=$(command -v xinit)
if [ -z "$XORG" ] || [ -z "$XINIT" ]; then
    echo "kiosk.sh: no display server on this machine (run scripts/install.sh)" >&2
    exit 1
fi

set -- "$XORG" "$SCREEN" vt1 -keeptty -nolisten tcp -noreset -background none
if [ -e "$SAFE_FLAG" ]; then
    # Twice the display server would not start: the kernel's own mode setting, nothing accelerated, and
    # the shell's pages drawn in memory (as for a remote screen).
    set -- "$@" -config bluaos-safe.conf
    BLUAOS_REMOTE=1
    export BLUAOS_REMOTE
    echo "kiosk.sh: drawing the plainest way ($SAFE_FLAG)" >&2
fi
if command -v xauth >/dev/null 2>&1 && command -v mcookie >/dev/null 2>&1; then
    XAUTHORITY=${XDG_RUNTIME_DIR:-$HOME}/.bluaos-xauthority
    export XAUTHORITY
    rm -f "$XAUTHORITY"
    if (umask 077 && xauth -q -f "$XAUTHORITY" add "$SCREEN" . "$(mcookie)") 2>/dev/null; then
        set -- "$@" -auth "$XAUTHORITY"
    else
        unset XAUTHORITY
    fi
fi

# session.sh leaves this behind as soon as it runs: if it is not there afterwards, the display server
# never came up.
BLUAOS_SESSION_MARK=${XDG_RUNTIME_DIR:-/tmp}/bluaos-session.$$
export BLUAOS_SESSION_MARK
rm -f "$BLUAOS_SESSION_MARK"

cd "$HERE" || exit 1
# shellcheck disable=SC2086
"$XINIT" /bin/sh $SESSION -- "$@"
status=$?
if [ ! -e "$BLUAOS_SESSION_MARK" ]; then
    echo "kiosk.sh: the display server did not start" >&2
    exit "$DISPLAY_FAILED"
fi
rm -f "$BLUAOS_SESSION_MARK"
exit "$status"
