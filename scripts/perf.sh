#!/bin/sh
# Measure the shell on a virtual screen, as it is seen over VNC.
#
#   scripts/perf.sh [repository]        (another checkout to measure instead: an older commit, say)
#
# Starts a VNC server of its own (so it never touches a session someone is using), runs the shell
# on it as scripts/remote.sh would, measures it (scripts/perf.py) and prints a table.
# Settings (environment): PERF_SIZE (1920x1080), PERF_DISPLAY (:77), PERF_PORT (5977), PERF_SECONDS (6),
# VNC_ENCODING (tight, lossless or zrle: how the measuring viewer asks for pictures),
# BLUAOS_REMOTE (1; "0" measures it as a screen attached to the machine would be driven).

SIZE=${PERF_SIZE:-1920x1080}
DISP=${PERF_DISPLAY:-:77}
PORT=${PERF_PORT:-5977}
XVNC=$(command -v Xtigervnc || command -v Xvnc)
[ -n "$XVNC" ] || { echo "perf.sh: needs a VNC server: sudo apt install tigervnc-standalone-server" >&2; exit 1; }
cd "$(dirname "$0")/.." || exit 1

"$XVNC" "$DISP" -geometry "$SIZE" -rfbport "$PORT" -localhost yes -SecurityTypes None -AlwaysShared >/dev/null 2>&1 &
XVNC_PID=$!
trap 'kill "$XVNC_PID" 2>/dev/null' EXIT INT TERM
n=0
while [ ! -S "/tmp/.X11-unix/X${DISP#:}" ]; do
    kill -0 "$XVNC_PID" 2>/dev/null || { echo "perf.sh: the VNC server did not start (is $DISP or port $PORT in use?)" >&2; exit 1; }
    n=$((n + 1)); [ "$n" -gt 100 ] && { echo "perf.sh: the VNC server did not come up" >&2; exit 1; }
    sleep 0.1
done

REMOTE=${BLUAOS_REMOTE:-1}
if [ "$REMOTE" = "1" ]; then      # what bluaos/__main__.py sets up for a screen served over VNC
    export QT_QUICK_BACKEND=software
    export QTWEBENGINE_CHROMIUM_FLAGS="${QTWEBENGINE_CHROMIUM_FLAGS} --disable-gpu"
fi
DISPLAY=$DISP QT_QPA_PLATFORM=xcb BLUAOS_REMOTE=$REMOTE python3 -u scripts/perf.py "$PORT" "$@" 2>/dev/null
