#!/bin/sh
# Serve Blu AOS to a VNC viewer: a virtual screen (TigerVNC's Xvnc) with the shell running on it.
#
#   scripts/remote.sh [--dev] [--setup]       (extra arguments go to `python3 -m bluaos`)
#
# The server only listens on this machine (localhost), so reach it through an SSH tunnel:
#   ssh -L 5900:localhost:5900 <user>@<this-machine>      then connect the viewer to localhost:5900
#
# Needs, once:  sudo apt install tigervnc-standalone-server
# Settings (environment): BLUAOS_VNC_PORT (5900), BLUAOS_VNC_SIZE (1920x1080), BLUAOS_VNC_DISPLAY (:9)
# The size is only where the screen starts: the shell follows it if a viewer resizes it, and
# Settings > Display changes it.

PORT=${BLUAOS_VNC_PORT:-5900}
SIZE=${BLUAOS_VNC_SIZE:-1920x1080}
DISP=${BLUAOS_VNC_DISPLAY:-:9}

XVNC=$(command -v Xtigervnc || command -v Xvnc)
if [ -z "$XVNC" ]; then
    echo "remote.sh: no VNC server found. Install one with:" >&2
    echo "    sudo apt install tigervnc-standalone-server" >&2
    exit 1
fi
case "$SIZE" in
    [0-9][0-9][0-9]*x[0-9][0-9][0-9]*) ;;
    *) echo "remote.sh: BLUAOS_VNC_SIZE must look like 1600x900" >&2; exit 1 ;;
esac
case "$PORT" in
    ''|*[!0-9]*) echo "remote.sh: BLUAOS_VNC_PORT must be a number" >&2; exit 1 ;;
esac

cd "$(dirname "$0")/.." || exit 1

"$XVNC" "$DISP" -geometry "$SIZE" -rfbport "$PORT" -localhost yes -SecurityTypes None -AlwaysShared \
    >/dev/null 2>&1 &
XVNC_PID=$!
APP_PID=
trap 'kill $APP_PID "$XVNC_PID" 2>/dev/null' EXIT INT TERM

# Wait for the display to come up (or the server to give up, e.g. the port is taken).
n=0
while [ ! -S "/tmp/.X11-unix/X${DISP#:}" ]; do
    if ! kill -0 "$XVNC_PID" 2>/dev/null; then
        echo "remote.sh: the VNC server did not start (is port $PORT or display $DISP already in use?)" >&2
        exit 1
    fi
    n=$((n + 1))
    [ "$n" -gt 100 ] && { echo "remote.sh: the VNC server did not come up" >&2; exit 1; }
    sleep 0.1
done

echo "Blu AOS is on VNC port $PORT (localhost only), screen $SIZE. Ctrl+C stops it."
unset QT_QPA_PLATFORM
# BLUAOS_REMOTE tells the shell its screen is being watched over a network: it draws the apps' pages
# without the graphics card (which a VNC screen cannot use well) and sends fewer frames of Blu.
DISPLAY=$DISP BLUAOS_REMOTE=${BLUAOS_REMOTE:-1} python3 -m bluaos "$@" &
APP_PID=$!
wait "$APP_PID"
