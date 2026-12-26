#!/bin/sh
# Started in the background by /etc/upstart/kokindle-boot.conf at framework_ready.
# Every path exits 0: a failure only leaves the stock state (kppmods not running).
set -u
US=${KOKINDLE_US:-/mnt/us}
MOUNTS=${KOKINDLE_MOUNTS:-/proc/mounts}
# kppmods restarts KPP, so the boot screen stays blank longer either way. On the emulator a 5 s wait
# gave the shortest blank (about 38 s vs 24 s stock); no wait was slower (44 s+): kppmods-start
# then competes with KPP's first load.
DELAY=${KOKINDLE_BOOT_DELAY:-5}
# Right after boot, initctl can time out while Upstart is busy; kppmods-start is safe to rerun.
# Back-off between attempts: RETRY_DELAY, then doubled each time (5, 10, 20 s).
ATTEMPTS=4
RETRY_DELAY=${KOKINDLE_RETRY_DELAY:-5}
SLEEP=${KOKINDLE_SLEEP:-sleep}
# Not $SLEEP: tests stub that to record back-off delays.
WATCH_SLEEP=sleep
CONTROL_RUN=${KOKINDLE_CONTROL_RUN:-$US/.eink-sdk/control/run}
# The real file in the store; /var/run/eink-sdk/usr/bin/kppmods-start is a link that may not exist yet.
KPPMODS_START=${KOKINDLE_KPPMODS_START:-$US/.eink-sdk/usr/bin/kppmods-start}
START=${KOKINDLE_START:-sh $CONTROL_RUN /var/run/eink-sdk/usr/bin/kppmods-start}
RECOVER="reinstall kppmods from $US/kokindle/kppmods-current/ (see the readme, Recovery)"
PRETTYVERSION=${KOKINDLE_PRETTYVERSION:-/etc/prettyversion.txt}
FIRMWARE=${KOKINDLE_FIRMWARE_FILE:-$US/kokindle/firmware.txt}
# One attempt must not hang the retry loop. Killed with TERM, then KILL 2 s later.
START_TIMEOUT=${KOKINDLE_START_TIMEOUT:-120}
LOG=$US/kokindle/boot.log
# Used when the userstore is mounted but read-only.
FALLBACK_LOG=${KOKINDLE_FALLBACK_LOG:-/var/run/kokindle-boot.log}
# tmpfs: gone at reboot. framework_ready can fire again in one boot if the framework restarts.
MARKER=${KOKINDLE_MARKER:-/var/run/kokindle-boot.done}

# USB storage mode at boot: no userstore, nowhere to log.
awk -v p="$US" '$2 == p {f=1} END {exit !f}' "$MOUNTS" 2>/dev/null || exit 0
mkdir -p "$US/kokindle" 2>/dev/null
# Subshell: a failed redirect on a special builtin would exit a plain sh.
writable() { ( : >>"$1" ) 2>/dev/null; }
LOG_NOTE=
if ! writable "$LOG"; then
    LOG_NOTE="$US/kokindle/boot.log not writable; logging to $FALLBACK_LOG"
    LOG=$FALLBACK_LOG
    writable "$LOG" || LOG=/dev/null
fi
# Everything below runs with stdout and stderr in $LOG.
log() { echo "$*"; }

# Run $START with stdout/stderr inherited; returns its status, or 143 if killed on timeout.
run_start() {
    $START &
    pid=$!
    (
        # Each sleep runs in the background so the TERM sent on normal completion can kill it too.
        trap 'kill "$nap" 2>/dev/null; exit 0' TERM
        $WATCH_SLEEP "$START_TIMEOUT" & nap=$!
        wait "$nap"
        log "timed out after ${START_TIMEOUT}s; killing"
        kill "$pid" 2>/dev/null
        $WATCH_SLEEP 2 & nap=$!
        wait "$nap"
        kill -9 "$pid" 2>/dev/null
    ) &
    watcher=$!
    wait "$pid"
    rc=$?
    kill "$watcher" 2>/dev/null
    wait "$watcher" 2>/dev/null
    return "$rc"
}

if [ -e "$MARKER" ]; then
    echo "kokindle-boot: already ran this boot $(date '+%Y-%m-%d %H:%M:%S')" >>"$LOG" 2>/dev/null
    exit 0
fi
# $PRETTYVERSION is replaced by firmware updates; a change means kppmods may be gone.
firmware_check() {
    NEW=
    { read -r NEW <"$PRETTYVERSION"; } 2>/dev/null
    [ -n "$NEW" ] || return 0
    OLD=
    { read -r OLD <"$FIRMWARE"; } 2>/dev/null
    [ "$NEW" != "$OLD" ] || return 0
    [ -z "$OLD" ] || log "firmware changed: $OLD -> $NEW"
    ( echo "$NEW" >"$FIRMWARE" ) 2>/dev/null
    return 0
}

{
    firmware_check
    log "kokindle-boot: start $(date '+%Y-%m-%d %H:%M:%S')"
    [ -z "$LOG_NOTE" ] || log "$LOG_NOTE"
    if [ -e "$US/kokindle/noboot" ]; then
        echo "skipped: $US/kokindle/noboot exists"
        exit 0
    fi
    if [ ! -f "$CONTROL_RUN" ]; then
        echo "skipped: SDK control/run missing; $RECOVER"
        exit 0
    fi
    if [ ! -e "$KPPMODS_START" ]; then
        echo "skipped: kppmods-start missing; $RECOVER"
        exit 0
    fi
    : >"$MARKER"
    [ "$DELAY" = 0 ] || $SLEEP "$DELAY"
    n=1
    while :; do
        echo "attempt $n"
        run_start 2>&1
        rc=$?
        echo "exit=$rc"
        [ "$rc" = 0 ] || [ "$n" -ge "$ATTEMPTS" ] || {
            $SLEEP "$RETRY_DELAY"
            RETRY_DELAY=$((RETRY_DELAY * 2))
            n=$((n + 1))
            continue
        }
        break
    done
} >"$LOG" 2>&1
exit 0
