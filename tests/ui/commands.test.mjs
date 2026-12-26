import test from 'node:test';
import assert from 'node:assert/strict';
import os from 'node:os';
import { execFileSync } from 'node:child_process';
import { DB_URI, indexerArgv, openBookArgv, sqliteArgv } from '../../extension/kokindle/data/commands.mjs';

test('sqliteArgv passes sql as one argv', () => {
  const sql = "select 'a''b' as x";
  const argv = sqliteArgv(sql);
  assert.deepEqual(argv.slice(0, 2), ['/bin/sh', '-c']);
  assert.deepEqual(argv.slice(3), ['sh', sql]);
  assert.match(argv[2], /\. \/mnt\/us\/\.eink-sdk\/control\/env/);
  assert.ok(argv[2].includes(`sqlite3 -json -cmd '.timeout 3000' '${DB_URI}' "$1"`));
  assert.equal(DB_URI, 'file:/mnt/us/kokindle/index.db?mode=ro');
});

test('indexerArgv uses -- before positionals', () => {
  const argv = indexerArgv('/r', 'move', ['-a b.txt', "x'y"]);
  assert.deepEqual(argv.slice(0, 2), ['/bin/sh', '-c']);
  assert.deepEqual(argv.slice(3), ['sh', '/r', 'move', '--', '-a b.txt', "x'y"]);
  assert.ok(argv[2].startsWith('ROOT=$1; shift; cd "$ROOT" &&'));
  assert.ok(argv[2].endsWith('exec python3 -m kokindle_index "$@"'));
  assert.ok(!indexerArgv('/r', 'scan').includes('--'));
});

test('indexerArgv puts flags before the --', () => {
  const argv = indexerArgv('/r', 'kosync-push', ['-odd.epub'], ['--force']);
  assert.deepEqual(argv.slice(3), ['sh', '/r', 'kosync-push', '--force', '--', '-odd.epub']);
});

test('indexerArgv round-trips awkward args through sh', () => {
  const argv = indexerArgv(os.tmpdir(), 'move', ['-a b.txt', "x'y", 'é & $HOME `id`']);
  const script = argv[2]
    .replace('. /mnt/us/.eink-sdk/control/env', ':')
    .replace('exec python3 -m kokindle_index', "printf '%s\\n'");
  const out = execFileSync('/bin/sh', ['-c', script, ...argv.slice(3)], { encoding: 'utf8' });
  assert.deepEqual(out.trimEnd().split('\n'), ['move', '--', '-a b.txt', "x'y", 'é & $HOME `id`']);
});

test('openBookArgv', () => {
  assert.deepEqual(openBookArgv('/mnt/us/documents/a b.pdf'),
    ['/usr/bin/lipc-set-prop', 'com.lab126.appmgrd', 'start', 'app://com.lab126.booklet.reader/mnt/us/documents/a%20b.pdf']);
});

test('openBookArgv percent-encodes each path segment, keeping the slashes', () => {
  const argv = openBookArgv("/mnt/us/documents/Sci Fi/Ender's #2? 100% [x].pdf");
  assert.equal(argv[3], "app://com.lab126.booklet.reader/mnt/us/documents/Sci%20Fi/Ender's%20%232%3F%20100%25%20%5Bx%5D.pdf");
});

test('openBookArgv with a catalogue uuid prefers the converted book.kdf when it exists', () => {
  const argv = openBookArgv('/mnt/us/documents/A/b c.pdf', 'u-1');
  assert.deepEqual(argv.slice(0, 2), ['/bin/sh', '-c']);
  assert.match(argv[2], /if \[ -f "\$1" \]/);
  assert.deepEqual(argv.slice(3), ['sh', '/mnt/us/documents/A/b c.sdr/u-1/book.kdf',
    'app://com.lab126.booklet.reader/mnt/us/documents/A/b%20c.sdr/u-1/book.kdf',
    'app://com.lab126.booklet.reader/mnt/us/documents/A/b%20c.pdf']);
});
