#!/bin/sh
# Usage: install.sh install|remove
# Writes /etc/upstart/kokindle-boot.conf on the real root filesystem. While kppmods runs,
# /etc/upstart is its RAM overlay, so the file goes through a bind mount of / instead.
set -eu
action=${1:?usage: install.sh install|remove}
MOUNT=${KOKINDLE_MOUNT:-/bin/mount}
UMOUNT=${KOKINDLE_UMOUNT:-/bin/umount}
JOB_SRC=${KOKINDLE_JOB_SRC:-$(dirname "$0")/kokindle-boot.conf}
case $action in install|remove) ;; *) echo "unknown action: $action" >&2; exit 2 ;; esac

if ! "$MOUNT" -o remount,rw /; then
    echo "kokindle-boot: cannot remount / read-write; nothing changed" >&2
    exit 1
fi
BIND=
bound=0
restore() {
    rc=$?
    if [ "$bound" = 1 ] && ! "$UMOUNT" "$BIND"; then
        echo "kokindle-boot: warning: $BIND still bound until reboot" >&2
    fi
    [ -z "$BIND" ] || [ -n "${KOKINDLE_BIND_DIR:-}" ] || rmdir "$BIND" 2>/dev/null || true
    if ! "$MOUNT" -o remount,ro /; then
        echo "kokindle-boot: error: / left read-write" >&2
        rc=1
    fi
    exit "$rc"
}
# Set before anything that can fail after the rw remount, so / always goes back to ro.
trap restore EXIT
trap 'exit 1' HUP INT TERM
BIND=${KOKINDLE_BIND_DIR:-$(mktemp -d /var/run/kokindle-root.XXXXXX)}

"$MOUNT" --bind / "$BIND"
bound=1
job=$BIND/etc/upstart/kokindle-boot.conf
if [ "$action" = install ]; then
    cp "$JOB_SRC" "$job.new"
    chmod 0644 "$job.new"
    mv "$job.new" "$job"
    echo "kokindle-boot: installed /etc/upstart/kokindle-boot.conf"
else
    rm -f "$job" "$job.new"
    echo "kokindle-boot: removed /etc/upstart/kokindle-boot.conf"
fi
