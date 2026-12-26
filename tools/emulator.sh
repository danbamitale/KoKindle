#!/bin/sh
# Start the kokindle-s2 eink-emulator instance and bring kppmods up.
# Usage: tools/emulator.sh start | status | ssh [cmd...]
# EINK_EMULATOR (default: eink-emulator next to this repository), EINK_MACHINE (default kokindle-s2).
# Stop it from inside the guest (`sync; poweroff`), never by killing QEMU: that can corrupt /var/local.
set -eu
emu=${EINK_EMULATOR:-$(cd "$(dirname "$0")/../.." && pwd)/eink-emulator}
machine=${EINK_MACHINE:-kokindle-s2}
log=${EINK_LOG:-$emu/machines/$machine/run.log}
key=$emu/build/ssh/id_ed25519

ssh_() { ssh -i "$key" -p 2222 -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new -o LogLevel=ERROR root@127.0.0.1 "$@"; }
running() { pgrep -f "qemu-system.*$machine" >/dev/null; }

case ${1:-start} in
start)
    if running; then
        echo "already running"
    else
        nixprof=/nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
        [ -f "$nixprof" ] && . "$nixprof"
        (cd "$emu" && nohup nix --extra-experimental-features 'nix-command flakes' develop \
            --command ./eink run "$machine" --qmp-socket >"$log" 2>&1 &)
        echo "booting (log: $log)"
    fi
    # The home screen is up once the KPPMainApp window is mapped; cold boot takes ~2 min.
    i=0
    until ssh_ 'DISPLAY=:0 xwininfo -root -tree 2>/dev/null | grep -q "KPPMainApp_ASR.*IsViewable"' 2>/dev/null; do
        running || { echo "QEMU exited; see $log" >&2; exit 1; }
        i=$((i + 1)); [ $i -gt 60 ] && { echo "home screen not up after 10 min" >&2; exit 1; }
        sleep 10
    done
    echo "home screen up"
    # kppmods only starts at boot when the boot hook is installed.
    ssh_ '. /mnt/us/.eink-sdk/control/env
          kppmod status >/dev/null 2>&1 || /mnt/us/.eink-sdk/control/run kppmods-start >/dev/null 2>&1
          sleep 5; kppmod status | grep -o "\"errors\":[0-9]*"'
    ;;
status)
    running && echo "QEMU running" || echo "QEMU not running"
    ssh_ '. /mnt/us/.eink-sdk/control/env; uptime; kppmod status 2>&1 | grep -o "\"errors\":[0-9]*" || echo "kppmods not running"'
    ;;
ssh)
    shift; ssh_ "$@" ;;
*)
    echo "usage: emulator.sh start | status | ssh [cmd...]" >&2; exit 2 ;;
esac
