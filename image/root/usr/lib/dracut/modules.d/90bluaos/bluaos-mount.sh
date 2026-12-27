#!/bin/sh
# dracut's mount hook: put Blu AOS's system at $NEWROOT (see bluaos-lib.sh).

type getarg >/dev/null 2>&1 || . /lib/dracut-lib.sh
. /lib/bluaos-lib.sh

case "$(getarg bluaos.root=)" in
    live) bluaos_live "$NEWROOT" ;;
    disk) bluaos_disk "$NEWROOT" "$(getarg bluaos.slot=)" "$(getarg bluaos.roothash=)" ;;
esac
