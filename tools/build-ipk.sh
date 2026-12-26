#!/bin/sh
# Build a kindlehf IPK for a KoKindle extension (default: kokindle) without the private eink-sdk.
# Usage: build-ipk.sh [extension-id]
# Layout mirrors published feed packages (e.g. kppmods-koreader): a gzipped tar
# of debian-binary, control.tar.gz and data.tar.gz.
set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
kppmods=${KPPMODS_ROOT:-$root/../kppmods}
id=${1:-kokindle}
pkg=kppmods-$id
src=$root/extension/$id
out=$root/build
version=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$src/manifest.json")
store=/mnt/us/.eink-sdk
ext=usr/lib/kppmods/extensions/$id

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

"$root/tools/lint-ui.sh" "$src"

# Stage: compiles main.jsx to main.js and copies the manifest and assets.
(cd "$kppmods" && python3 tools/packaging/package.py "$id" "$work/staged" --source "$src")

mkdir -p "$work/data$store/$ext" "$work/data$store/manifests" "$work/control"
cp -R "$work/staged/." "$work/data$store/$ext/"
# Build-time inputs and bytecode caches are not payload.
rm -rf "$work/data$store/$ext/packaging"
find "$work/data$store/$ext" -name __pycache__ -type d -prune -exec rm -rf {} +

depends="kppmods (>= 2.0.0)"
if [ -f "$src/packaging/depends" ]; then
    while read -r dep; do [ -n "$dep" ] && depends="$depends, $dep"; done <"$src/packaging/depends"
fi

# eink-sdk-links mirrors store files into /var/run/eink-sdk, where kppmods discovers them.
links=$work/data$store/manifests/$pkg.links
{
    for d in usr usr/lib usr/lib/kppmods usr/lib/kppmods/extensions; do
        printf 'directory\t-\t/var/run/eink-sdk/%s\n' "$d"
    done
    (cd "$work/data$store" && find "$ext" -type d | sort) |
        while read -r d; do printf 'directory\t-\t/var/run/eink-sdk/%s\n' "$d"; done
    (cd "$work/data$store" && find "$ext" -type f | sort) |
        while read -r f; do printf 'file\t%s/%s\t/var/run/eink-sdk/%s\n' "$store" "$f" "$f"; done
} >"$links"

size=$(du -sk "$work/data" | cut -f1)
cat >"$work/control/control" <<CONTROL
Package: $pkg
Version: $version
Architecture: kindlehf
Maintainer: KoKindle
Section: utils
Priority: optional
Depends: $depends
Installed-Size: $((size * 1024))
Description: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["description"])' "$src/manifest.json")
CONTROL

cat >"$work/control/postinst" <<HOOK
#!/bin/sh
set -e
[ -z "\${IPKG_INSTROOT:-}" ] || exit 0
"$store/usr/libexec/eink-sdk-links" apply /var/run/eink-sdk "$store/manifests/$pkg.links"
exit 0
HOOK
cat >"$work/control/prerm" <<HOOK
#!/bin/sh
set -e
[ -z "\${IPKG_INSTROOT:-}" ] || exit 0
"$store/usr/libexec/eink-sdk-links" remove /var/run/eink-sdk "$store/manifests/$pkg.links"
exit 0
HOOK
chmod 755 "$work/control/postinst" "$work/control/prerm"

# Numeric root ownership and no macOS metadata, matching feed packages.
tarc() { COPYFILE_DISABLE=1 tar --numeric-owner --uid 0 --gid 0 --no-xattrs -czf "$@"; }
(cd "$work/control" && tarc "$work/control.tar.gz" ./control ./postinst ./prerm)
(cd "$work/data" && tarc "$work/data.tar.gz" .)
printf '2.0\n' >"$work/debian-binary"

mkdir -p "$out"
ipk=$out/${pkg}_${version}_kindlehf.ipk
(cd "$work" && tarc "$ipk" ./debian-binary ./data.tar.gz ./control.tar.gz)
echo "$ipk"
