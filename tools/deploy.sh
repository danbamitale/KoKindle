#!/bin/sh
# Install the built IPK on the Kindle and reload kppmods.
# Defaults target the eink-emulator instance over SSH; set KOKINDLE_SSH_* for a device.
# KOKINDLE_TRANSPORT=telnet uses the jailbreak's telnet shell instead (KOKINDLE_TELNET_PORT, default 23):
# the Mac serves the IPK over HTTP for the length of the install and the Kindle fetches it with wget.
set -eu
ipk=${1:?usage: deploy.sh path/to.ipk}
transport=${KOKINDLE_TRANSPORT:-ssh}
name=$(basename "$ipk")
install=". /mnt/us/.eink-sdk/control/env && opkg install --force-reinstall /mnt/us/$name && rm -f /mnt/us/$name && kppmod reload && kppmod list"

case $transport in
ssh)
    host=${KOKINDLE_SSH_HOST:-127.0.0.1}
    port=${KOKINDLE_SSH_PORT:-2222}
    key=${KOKINDLE_SSH_KEY:-$(dirname "$0")/../../eink-emulator/build/ssh/id_ed25519}
    ssh_() { ssh -i "$key" -p "$port" -o StrictHostKeyChecking=accept-new -o LogLevel=ERROR "root@$host" "$@"; }
    ssh_ "cat > /mnt/us/$name" <"$ipk"
    ssh_ "$install"
    ;;
telnet)
    host=${KOKINDLE_TELNET_HOST:-${KOKINDLE_SSH_HOST:?set KOKINDLE_TELNET_HOST to the Kindle IP}}
    port=${KOKINDLE_TELNET_PORT:-23}
    run=$(dirname "$0")/telnet-run.exp
    # The Mac address the Kindle can reach: the source address of a route to it.
    # Overridable for the emulator: bind 127.0.0.1, fetch via the slirp host 192.168.15.201.
    me=${KOKINDLE_HTTP_BIND:-$(python3 -c 'import socket,sys; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect((sys.argv[1],9)); print(s.getsockname()[0])' "$host")}
    dir=$(mktemp -d)
    cp "$ipk" "$dir/$name"
    # Port 0: the OS picks a free port; the server prints it on its first line.
    python3 -u -c 'import http.server,functools,sys
h=functools.partial(http.server.SimpleHTTPRequestHandler,directory=sys.argv[2])
s=http.server.HTTPServer((sys.argv[1],0),h); print(s.server_address[1]); s.serve_forever()' "$me" "$dir" >"$dir/.port" 2>"$dir/.log" &
    srv=$!
    trap 'kill $srv 2>/dev/null; rm -rf "$dir"' EXIT INT TERM
    i=0; while [ ! -s "$dir/.port" ] && [ $i -lt 50 ]; do sleep 0.1; i=$((i + 1)); done
    hport=$(head -1 "$dir/.port")
    [ -n "$hport" ] || { echo "HTTP server did not start" >&2; exit 1; }
    url=http://${KOKINDLE_HTTP_HOST:-$me}:$hport/$name
    "$run" "$host" "$port" "rm -f /mnt/us/$name && wget -q -O /mnt/us/$name $url && $install"
    ;;
*)
    echo "KOKINDLE_TRANSPORT must be ssh or telnet" >&2; exit 2 ;;
esac
