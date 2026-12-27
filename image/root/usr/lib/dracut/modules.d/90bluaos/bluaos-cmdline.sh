#!/bin/sh
# bluaos.root=live or bluaos.root=disk: the system is Blu AOS's to mount (bluaos-mount.sh), not a device
# to wait for. The command line also says root=off, so that systemd mounts nothing at /sysroot itself
# (its generator would otherwise take any root= for a device, and wait for it in vain).

type getarg >/dev/null 2>&1 || . /lib/dracut-lib.sh

case "$(getarg bluaos.root=)" in
    live|disk)
        # shellcheck disable=SC2034
        root=bluaos
        # shellcheck disable=SC2034
        rootok=1
        ;;
esac
