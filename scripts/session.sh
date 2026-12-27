#!/bin/sh
# What runs on Blu AOS's screen once the display server is up: the shell, and nothing else.
# Started by scripts/kiosk.sh. There is no window manager and no desktop underneath.
#
#   session.sh               the shell (python3 -m bluaos)
#   session.sh --installer   the installer pendrive's installer (python3 -m bluaos.installer)
#
# If the shell stops, it is started again on the same screen, after a moment of Blu AOS's own screen
# saying so (python3 -m bluaos.fallback), never a console. If it cannot stay up (three times running it
# lasted less than twenty seconds) the whole session is given up (exit 4), and systemd starts a fresh
# one, display server included.

HERE=$(cd "$(dirname "$0")/.." && pwd) || exit 1
cd "$HERE" || exit 1

# The display server is up (scripts/kiosk.sh looks for this).
[ -n "${BLUAOS_SESSION_MARK-}" ] && : > "$BLUAOS_SESSION_MARK"

PROGRAM=bluaos
if [ "${1-}" = "--installer" ]; then
    PROGRAM=bluaos.installer
fi

export XCURSOR_THEME=${XCURSOR_THEME:-DMZ-White} XCURSOR_SIZE=${XCURSOR_SIZE:-24}
# This screen is the machine's own, so the graphics card draws it. On a card that will not cooperate
# (pages blank, or slow), BLUAOS_REMOTE=1 in /etc/default/bluaos has them drawn without it.
export BLUAOS_REMOTE="${BLUAOS_REMOTE:-0}"
# The shell is started again whenever it stops (below), so it may stop itself to take a new setting.
export BLUAOS_SESSION=1
SHELL_FAILED=4

# Right after the machine started, the boot splash is still on the screen holding the boot animation's
# card: the shell's animation then begins from that very moment, so the picture carries straight on.
uptime_seconds=$(cut -d. -f1 /proc/uptime 2>/dev/null || echo 9999)
if [ "$uptime_seconds" -lt 300 ]; then
    export BLUAOS_BOOT_FROM=1.5
fi

xset s off -dpms s noblank 2>/dev/null
# The display server can start in the small mode the boot splash left: the screen's own mode first (the
# shell then sets what Settings chose).
xrandr --auto 2>/dev/null
# Until the shell's first frame, Blu AOS's own picture holds the screen where the boot splash left it
# (the display server itself starts on a blank one): python3 -m bluaos.fallback hold.
BLUAOS_SHOWN_MARK=${XDG_RUNTIME_DIR:-/tmp}/bluaos-shown.$$
export BLUAOS_SHOWN_MARK
rm -f "$BLUAOS_SHOWN_MARK"
if [ -n "${BLUAOS_BOOT_FROM-}" ]; then
    python3 -m bluaos.fallback hold 120 2>/dev/null &
fi
quick=0
first=yes
while :; do
    # The screen stays on. Before the very first start the splash's picture is left as it is; after
    # that, what shows before the shell's first frame is its own background.
    xset s off -dpms s noblank 2>/dev/null
    [ "$first" = yes ] || xsetroot -solid '#030A12' 2>/dev/null

    began=$(date +%s)
    python3 -m "$PROGRAM"
    status=$?
    lasted=$(( $(date +%s) - began ))
    first=no
    unset BLUAOS_BOOT_FROM

    if [ "$lasted" -lt 20 ]; then quick=$((quick + 1)); else quick=0; fi
    if [ "$quick" -ge 3 ]; then
        echo "session.sh: $PROGRAM stopped three times in a row; starting the session afresh" >&2
        exit "$SHELL_FAILED"
    fi
    if [ "$status" -ne 0 ]; then
        # It stopped by itself, not because it asked to be started again: say so on Blu AOS's own screen.
        echo "session.sh: $PROGRAM stopped (status $status); starting it again" >&2
        python3 -m bluaos.fallback restarting 2>/dev/null
    fi
    sleep 1
done
