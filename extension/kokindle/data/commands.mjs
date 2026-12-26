// argv builders: user data always travels as separate argv entries ("$@"), never inside shell text.
export const DB_URI = 'file:/mnt/us/kokindle/index.db?mode=ro';
const ENV = '. /mnt/us/.eink-sdk/control/env';

export function sqliteArgv(sql) {
  return ['/bin/sh', '-c', `${ENV} && exec sqlite3 -json -cmd '.timeout 3000' '${DB_URI}' "$1"`, 'sh', sql];
}

// `flags` (e.g. ['--force']) go before the "--"; everything in `args` is a positional, even when it starts with "-".
export function indexerArgv(root, command, args = [], flags = []) {
  const script = `ROOT=$1; shift; cd "$ROOT" && ${ENV} && PYTHONPATH=indexer exec python3 -m kokindle_index "$@"`;
  return ['/bin/sh', '-c', script, 'sh', root, command, ...flags, ...(args.length ? ['--', ...args] : [])];
}

const LIPC_START = ['/usr/bin/lipc-set-prop', 'com.lab126.appmgrd', 'start'];

// The reader parses this as a URI: an unencoded space fails with "StartError ... URI Syntax".
function readerUri(absPath) {
  return `app://com.lab126.booklet.reader${absPath.split('/').map(encodeURIComponent).join('/')}`;
}

// 5.19 converts sideloaded PDFs to <stem>.sdr/<cc.db uuid>/book.kdf and the reader opens only that
// ("Book is null" for the .pdf). Prefer it when present; other formats open from the file itself.
export function openBookArgv(absPath, ccUuid) {
  if (!ccUuid) return [...LIPC_START, readerUri(absPath)];
  const kdf = `${absPath.replace(/\.[^./]*$/, '')}.sdr/${ccUuid}/book.kdf`;
  const script = `if [ -f "$1" ]; then exec ${LIPC_START.join(' ')} "$2"; else exec ${LIPC_START.join(' ')} "$3"; fi`;
  return ['/bin/sh', '-c', script, 'sh', kdf, readerUri(kdf), readerUri(absPath)];
}
