#!/bin/sh
# Fails on undefined or unused names in an extension's JavaScript. Usage: lint-ui.sh [folder] (default: extension/)
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
eslint=${KPPMODS_ROOT:-$root/../kppmods}/node_modules/.bin/eslint
[ -x "$eslint" ] || { echo "lint-ui: no ESLint in kppmods; run npm ci there" >&2; exit 1; }
target=$(cd "${1:-$root/extension}" && pwd)
# ESLint only lints files under its working folder.
cd "$target"
exec "$eslint" -c "$root/tools/eslint.config.mjs" .
