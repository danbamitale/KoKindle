#!/bin/sh
# Build kppmods-kokindle-boot: the boot hook that starts kppmods at framework_ready.
# Same outer layout as build-ipk.sh; not a kppmods extension, so no staging or .links.
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
src=$root/system/kokindle-boot
out=${KOKINDLE_BUILD_OUT:-$root/build}
pkg=kppmods-kokindle-boot
version=$(cat "$src/VERSION")
lib=/mnt/us/.eink-sdk/usr/lib/kokindle-boot

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/data$lib" "$work/control"
for f in kokindle-boot.sh install.sh kokindle-boot.conf; do cp "$src/$f" "$work/data$lib/$f"; done
chmod 755 "$work/data$lib/kokindle-boot.sh" "$work/data$lib/install.sh"
chmod 644 "$work/data$lib/kokindle-boot.conf"

size=$(du -sk "$work/data" | cut -f1)
cat >"$work/control/control" <<CONTROL
Package: $pkg
Version: $version
Architecture: kindlehf
Maintainer: KoKindle
Section: utils
Priority: optional
Depends: kppmods (>= 2.0.0)
Installed-Size: $((size * 1024))
Description: Start KPP Mods at boot (off switch: /mnt/us/kokindle/noboot).
CONTROL
for hook in postinst:install prerm:remove; do
    cat >"$work/control/${hook%%:*}" <<HOOK
#!/bin/sh
set -e
[ -z "\${IPKG_INSTROOT:-}" ] || exit 0
sh $lib/install.sh ${hook#*:}
HOOK
done
chmod 755 "$work/control/postinst" "$work/control/prerm"

tarc() { COPYFILE_DISABLE=1 tar --numeric-owner --uid 0 --gid 0 --no-xattrs -czf "$@"; }
(cd "$work/control" && tarc "$work/control.tar.gz" ./control ./postinst ./prerm)
(cd "$work/data" && tarc "$work/data.tar.gz" .)
printf '2.0\n' >"$work/debian-binary"
mkdir -p "$out"
ipk=$out/${pkg}_${version}_kindlehf.ipk
(cd "$work" && tarc "$ipk" ./debian-binary ./data.tar.gz ./control.tar.gz)
echo "$ipk"
