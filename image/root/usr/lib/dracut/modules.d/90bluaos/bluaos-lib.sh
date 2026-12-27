#!/bin/sh
# Blu AOS in the start-up system (initrd): where its system is, and how it is put in place.
#
# The machine says nothing in text while it starts: what goes wrong here is shown on the boot screen as
# one of Blu AOS's own messages (plymouth display-message "bluaos:<what>", drawn by the bluaos theme), and
# written to the kernel's log for "Collect logs" to find. Nothing here ever leaves a console behind.
#
# Paths can be moved for the tests (tests/test_image_boot.py): BLUAOS_RUN, BLUAOS_DEV.

BLUAOS_RUN=${BLUAOS_RUN:-/run/bluaos}
BLUAOS_DEV=${BLUAOS_DEV:-/dev}
BLUAOS_WAIT=${BLUAOS_WAIT:-90}          # seconds to look for a device before saying it is missing
BLUAOS_PORT_AFTER=${BLUAOS_PORT_AFTER:-45}  # seconds with no pendrive before asking for it in another USB port
BLUAOS_GIVE_UP=${BLUAOS_GIVE_UP:-300}   # ... and before the computer starts again rather than wait for ever
BLUAOS_LABEL=BLUAOS                     # the installer pendrive's own name (image/iso.sh)

bluaos_log() {
    if [ -w /dev/kmsg ]; then printf '<4>bluaos: %s\n' "$*" > /dev/kmsg 2>/dev/null || true; fi
    mkdir -p "$BLUAOS_RUN" 2>/dev/null && printf '%s\n' "$*" >> "$BLUAOS_RUN/boot.log" 2>/dev/null || true
}

# One of Blu AOS's messages on the boot screen (the picture for "bluaos:$1" in the theme).
bluaos_say() {
    bluaos_log "message: $1"
    if command -v plymouth >/dev/null 2>&1; then plymouth display-message --text="bluaos:$1" 2>/dev/null || true; fi
}

# Blu AOS cannot start: say why on the screen, wait, and start the machine again.
bluaos_stop() {
    bluaos_say "$1"
    bluaos_log "cannot start: $1; restarting in ${BLUAOS_STOP_WAIT:-60} seconds"
    sleep "${BLUAOS_STOP_WAIT:-60}"
    if [ -n "${BLUAOS_TEST-}" ]; then return 1; fi
    sync
    echo b > /proc/sysrq-trigger
    sleep 30
}

# --- the installer pendrive --------------------------------------------------------------------------------

# Whether $1 (a mounted folder) holds Blu AOS's installer system.
bluaos_is_medium() {
    [ -f "$1/bluaos/system.erofs" ] && [ -f "$1/bluaos/system.verity" ] && [ -s "$1/bluaos/roothash" ]
}

# Mount whichever device holds the installer system at $BLUAOS_RUN/medium, read-only. The pendrive's own
# name is tried first; then every device there is (a copy written file by file has another name).
bluaos_find_medium() {
    medium=$BLUAOS_RUN/medium
    mkdir -p "$medium"
    for device in $(blkid -t "LABEL=$BLUAOS_LABEL" -o device 2>/dev/null) $(blkid -o device 2>/dev/null) \
                  $(ls "$BLUAOS_DEV"/sr* 2>/dev/null); do
        mount -o ro "$device" "$medium" 2>/dev/null || continue
        if bluaos_is_medium "$medium"; then
            echo "$device" > "$BLUAOS_RUN/medium-device"
            bluaos_log "installer system found on $device"
            return 0
        fi
        umount "$medium" 2>/dev/null
    done
    return 1
}

# The pendrive is looked for until it is found, but never for ever. Setup 02: on one of a laptop's USB ports
# the computer started from the pendrive and Linux then never saw it (it was found at once on the other
# port), and the start-up waited with no limit. So: after a while the screen asks for the pendrive in another
# port, and it is still looked for (a pendrive moved is found there); in the end the computer starts again.
bluaos_live() {
    newroot=$1
    waited=0
    said=no
    until bluaos_find_medium; do
        [ "$waited" -eq 0 ] && udevadm settle -t 10 2>/dev/null
        waited=$((waited + 1))
        if [ "$waited" -ge 20 ] && [ "$said" = no ]; then
            bluaos_say medium-missing       # stays on the screen; the pendrive may come back
            said=missing
        fi
        if [ "$waited" -ge "$BLUAOS_PORT_AFTER" ] && [ "$said" = missing ]; then
            bluaos_say medium-port
            bluaos_log "no pendrive after ${waited}s; USB devices: $(cat /sys/bus/usb/devices/*/product 2>/dev/null | tr '\n' ',')"
            said=port
        fi
        if [ "$waited" -ge "$BLUAOS_GIVE_UP" ]; then
            bluaos_stop medium-gone
            return 1
        fi
        if [ "$waited" -ge "$BLUAOS_WAIT" ] && [ -n "${BLUAOS_TEST-}" ]; then return 1; fi
        sleep 1
    done
    [ "$said" = no ] || bluaos_log "pendrive found after ${waited}s"
    medium=$BLUAOS_RUN/medium
    hash=$(tr -d ' \n' < "$medium/bluaos/roothash")
    data=$(losetup -r -f --show "$medium/bluaos/system.erofs") || { bluaos_stop medium-damaged; return 1; }
    tree=$(losetup -r -f --show "$medium/bluaos/system.verity") || { bluaos_stop medium-damaged; return 1; }
    # Every block read from the pendrive is checked: a copy that was written badly stops here, with a
    # message, and never reaches the disk it would be installed on.
    veritysetup open "$data" bluaos-live "$tree" "$hash" || { bluaos_stop medium-damaged; return 1; }
    mkdir -p "$BLUAOS_RUN/lower" "$BLUAOS_RUN/rw"
    mount -t erofs -o ro "$BLUAOS_DEV/mapper/bluaos-live" "$BLUAOS_RUN/lower" || { bluaos_stop medium-damaged; return 1; }
    mount -t tmpfs -o mode=0755,size=60% bluaos-rw "$BLUAOS_RUN/rw" || { bluaos_stop medium-damaged; return 1; }
    mkdir -p "$BLUAOS_RUN/rw/upper" "$BLUAOS_RUN/rw/work"
    mount -t overlay -o "lowerdir=$BLUAOS_RUN/lower,upperdir=$BLUAOS_RUN/rw/upper,workdir=$BLUAOS_RUN/rw/work" \
        bluaos "$newroot" || { bluaos_stop medium-damaged; return 1; }
    bluaos_live_machine "$newroot"
    bluaos_log "installer system in place"
}

# What is different about the installer's own session: it touches no disk by itself (the installed
# system's mounts and encrypted swap are not its), and it is a machine of its own. It runs from the pendrive, so
# a clean restart or power-off that cannot finish (the pendrive taken out, and what it needs no longer in memory:
# copying Blu's models pushes it out) is done at once by the kernel after 45 s, not after systemd's own 30 minutes
# (nothing is lost: the installed disk was flushed and let go of before the done page came up).
bluaos_live_machine() {
    newroot=$1
    printf '# The Blu AOS installer: nothing of the disk is mounted.\ntmpfs /tmp tmpfs nosuid,nodev,mode=1777 0 0\n' \
        > "$newroot/etc/fstab"
    : > "$newroot/etc/crypttab"
    for target in reboot poweroff; do
        mkdir -p "$newroot/etc/systemd/system/$target.target.d"
        printf '# The Blu AOS installer: done at once if it cannot finish (bluaos-lib.sh).\n[Unit]\nJobTimeoutSec=45s\nJobTimeoutAction=%s-immediate\n' \
            "$target" > "$newroot/etc/systemd/system/$target.target.d/bluaos-live.conf"
    done
    bluaos_machine_id "$newroot"
}

# --- an installed machine ----------------------------------------------------------------------------------

bluaos_wait_for() {
    waited=0
    while [ ! -e "$1" ]; do
        [ "$waited" -eq 0 ] && udevadm settle -t 10 2>/dev/null
        waited=$((waited + 1))
        [ "$waited" -ge "$BLUAOS_WAIT" ] && return 1
        sleep 1
    done
}

bluaos_disk() {
    newroot=$1
    slot=${2:-a}
    hash=$3
    # Only this installation's own disk's parts are linked here (61-bluaos-own-disk.rules, bluaos.disk=): another
    # Blu AOS disk in the same computer is never taken for this one.
    labels=$BLUAOS_DEV/disk/bluaos
    case "$slot" in a|b) ;; *) bluaos_stop system-damaged; return 1 ;; esac
    [ -n "$hash" ] || { bluaos_stop system-damaged; return 1; }
    for part in "system-$slot" "hash-$slot" state; do
        bluaos_wait_for "$labels/$part" || { bluaos_stop disk-missing; return 1; }
    done
    veritysetup open "$labels/system-$slot" bluaos-root "$labels/hash-$slot" "$hash" \
        || { bluaos_stop system-damaged; return 1; }
    mount -t erofs -o ro "$BLUAOS_DEV/mapper/bluaos-root" "$newroot" || { bluaos_stop system-damaged; return 1; }
    # The State partition: /etc's and /var's own changes, on top of the read-only system.
    e2fsck -p "$labels/state" >/dev/null 2>&1
    [ $? -lt 4 ] || e2fsck -y "$labels/state" >/dev/null 2>&1
    mount -t ext4 -o nosuid,nodev "$labels/state" "$newroot/state" || { bluaos_stop state-damaged; return 1; }
    for folder in etc var; do
        mkdir -p "$newroot/state/$folder/upper" "$newroot/state/$folder/work"
        mount -t overlay -o "lowerdir=$newroot/$folder,upperdir=$newroot/state/$folder/upper,workdir=$newroot/state/$folder/work" \
            "bluaos-$folder" "$newroot/$folder" || { bluaos_stop state-damaged; return 1; }
    done
    bluaos_machine_id "$newroot"
    bluaos_log "system $slot in place"
}

# A machine of its own: its identity is made the first time it starts, and kept (on State) after that.
bluaos_machine_id() {
    if [ ! -s "$1/etc/machine-id" ]; then
        od -An -N16 -tx1 /dev/urandom | tr -d ' \n' > "$1/etc/machine-id"
        echo >> "$1/etc/machine-id"
    fi
}
