import { spawnSync } from 'node:child_process';
import { chmodSync, existsSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';
import { ClientError, createClient } from '../../extension/kokindle/data/client.mjs';

function fake(result) {
  const calls = [];
  const exec = async (argv, opts) => { calls.push({ argv, opts }); return { exitCode: 0, stdout: '', stderr: '', truncated: false, ...result }; };
  return { exec, calls };
}

test('client parses rows and empty output', async () => {
  assert.deepEqual(await createClient(fake({ stdout: '[{"a":1}]\n' }).exec, { root: '/r' }).query('q'), [{ a: 1 }]);
  assert.deepEqual(await createClient(fake({ stdout: '' }).exec, { root: '/r' }).query('q'), []);
});

test('client maps missing index', async () => {
  for (const stderr of ['Error: unable to open database "file:..."', 'Parse error: no such table: v_books']) {
    const c = createClient(fake({ exitCode: 1, stderr }).exec, { root: '/r' });
    await assert.rejects(c.query('q'), (e) => e instanceof ClientError && e.code === 'no-index');
  }
});

test('client maps busy', async () => {
  const c = createClient(fake({ exitCode: 1, stdout: '{"ok": false, "error": "busy, try again"}\n' }).exec, { root: '/r' });
  await assert.rejects(c.run('move', ['a', 'b']), (e) => e.code === 'busy');
  const r = createClient(fake({ exitCode: 1, stderr: 'Error: database is locked' }).exec, { root: '/r' });
  await assert.rejects(r.query('q'), (e) => e.code === 'busy');
});

test('client maps truncated', async () => {
  const c = createClient(fake({ stdout: '[{"a":', truncated: true }).exec, { root: '/r' });
  await assert.rejects(c.query('q'), (e) => e.code === 'too-large' && e.message === 'result too large');
});

test('client maps failures with indexer error text', async () => {
  const c = createClient(fake({ exitCode: 1, stdout: '{"ok": false, "error": "already exists: a.pdf"}' }).exec, { root: '/r' });
  await assert.rejects(c.run('move', ['a', 'b']), (e) => e.code === 'failed' && e.message === 'already exists: a.pdf');
  const s = createClient(fake({ exitCode: 1, stderr: 'boom' }).exec, { root: '/r' });
  await assert.rejects(s.query('q'), (e) => e.code === 'failed' && e.message === 'boom');
});

test('client run returns ok payload', async () => {
  const c = createClient(fake({ stdout: '{"ok": true, "path": "A/x.pdf"}\n' }).exec, { root: '/r' });
  assert.deepEqual(await c.run('move', ['x.pdf', 'A']), { path: 'A/x.pdf' });
});

test('client passes users and timeouts', async () => {
  const f = fake({ stdout: '{"ok": true}' });
  const c = createClient(f.exec, { root: '/r' });
  await c.query('q');
  await c.run('scan');
  await c.run('mkdir', ['', 'x']);
  await c.openBook('a.pdf');
  assert.deepEqual(f.calls.map((x) => x.opts), [
    { user: 'framework', timeout: 20 }, { user: 'framework', timeout: 900 },
    { user: 'framework', timeout: 30 }, { user: 'framework', timeout: 20 },
    { user: 'framework', timeout: 10 }]);
  assert.deepEqual(f.calls[2].argv.slice(4), ['/r', 'mkdir', '--', '', 'x']);
});

test('openBook failure surfaces stderr', async () => {
  const c = createClient(fake({ exitCode: 1, stderr: 'lipc failed' }).exec, { root: '/r' });
  await assert.rejects(c.openBook('x.pdf'), (e) => e.code === 'failed' && e.message === 'lipc failed');
});

test('openBook looks up the catalogue uuid, then opens with it', async () => {
  const f = fake({ stdout: '[{"cc_uuid":"u-1"}]' });
  await createClient(f.exec, { root: '/r' }).openBook("A/b's c.pdf");
  assert.match(f.calls[0].argv[4], /select cc_uuid from books where path = 'A\/b''s c.pdf'/);
  assert.equal(f.calls[1].argv[4], "/mnt/us/documents/A/b's c.sdr/u-1/book.kdf");
});

test('openBook without a uuid opens the file itself', async () => {
  const f = fake({ stdout: '[]' });
  await createClient(f.exec, { root: '/r' }).openBook('a b.mobi');
  assert.deepEqual(f.calls[1].argv, ['/usr/bin/lipc-set-prop', 'com.lab126.appmgrd', 'start',
    'app://com.lab126.booklet.reader/mnt/us/documents/a%20b.mobi']);
});

test('openBook does not open when the uuid lookup fails', async () => {
  const calls = [];
  const exec = async (argv) => {
    calls.push(argv);
    return argv[0] === '/bin/sh' && argv[2].includes('sqlite3')
      ? { exitCode: 1, stdout: '', stderr: 'Error: database is locked', truncated: false }
      : { exitCode: 0, stdout: '', stderr: '', truncated: false };
  };
  await assert.rejects(createClient(exec, { root: '/r' }).openBook('a.pdf'), (e) => e.code === 'busy');
  assert.equal(calls.length, 1);
});

test('convertBook runs the indexer convert with a long timeout and returns the output path', async () => {
  const f = fake({ stdout: '{"ok": true, "path": "a.epub", "out": "/mnt/us/kokindle/converted/x.v1.mobi", "cached": false}' });
  const r = await createClient(f.exec, { root: '/r' }).convertBook('a.epub');
  assert.equal(r.out, '/mnt/us/kokindle/converted/x.v1.mobi');
  assert.deepEqual(f.calls[0].argv.slice(4), ['/r', 'convert', '--', 'a.epub']);
  assert.equal(f.calls[0].opts.timeout, 300);
});

test('openFile opens an absolute path directly', async () => {
  const f = fake({});
  await createClient(f.exec, { root: '/r' }).openFile('/mnt/us/kokindle/converted/x y.mobi');
  assert.deepEqual(f.calls[0].argv, ['/usr/bin/lipc-set-prop', 'com.lab126.appmgrd', 'start',
    'app://com.lab126.booklet.reader/mnt/us/kokindle/converted/x%20y.mobi']);
});

test('isConverted looks for a cached KF8 or MOBI6 copy by content id', async () => {
  const calls = [];
  const exec = async (argv) => {
    calls.push(argv);
    if (calls.length === 1) return { exitCode: 0, stdout: '[{"content_id":"abc-12"}]', stderr: '', truncated: false };
    return { exitCode: 0, stdout: '', stderr: '', truncated: false };
  };
  assert.equal(await createClient(exec, { root: '/r' }).isConverted("Bob's/x.epub"), true);
  assert.match(calls[0].join(' '), /path = 'Bob''s\/x\.epub'/);
  assert.ok(calls[1].includes('/mnt/us/kokindle/converted/abc-12.azw3'));
  assert.ok(calls[1].includes('/mnt/us/kokindle/converted/abc-12.mobi'));

  const missing = async (argv) => (argv.includes('-json') || String(argv).includes('select')
    ? { exitCode: 0, stdout: '[{"content_id":"abc-12"}]', stderr: '', truncated: false }
    : { exitCode: 1, stdout: '', stderr: '', truncated: false });
  assert.equal(await createClient(missing, { root: '/r' }).isConverted('x.epub'), false);
  assert.equal(await createClient(fake({ stdout: '' }).exec, { root: '/r' }).isConverted('x.epub'), false);
});

test('waitReaderPaused ignores other apps pausing', async () => {
  const outs = ['appPaused "com.lab126.KPPMainApp"\n', 'appPaused "com.lab126.booklet.reader"\n', 'com.lab126.KPPMainApp\n'];
  const calls = [];
  const exec = async (argv, opts) => { calls.push({ argv, opts }); return { exitCode: 0, stdout: outs.shift(), stderr: '', truncated: false }; };
  assert.equal(await createClient(exec, { root: '/r' }).waitReaderPaused(), true);
  assert.equal(calls.length, 3);
  assert.deepEqual(calls[0].argv, ['/usr/bin/lipc-wait-event', '-s', '3500', 'com.lab126.appmgrd', 'appPaused']);
  assert.equal(calls[0].opts.timeout, 3560);
});

test('waitReaderPaused gives up on timeout or error', async () => {
  assert.equal(await createClient(fake({ exitCode: 1 }).exec, { root: '/r' }).waitReaderPaused(), false);
  assert.equal(await createClient(fake({ stdout: '' }).exec, { root: '/r' }).waitReaderPaused(), false);
});

test('waitReaderPaused keeps waiting while the reader is still in front (sleep)', async () => {
  const outs = ['appPaused "com.lab126.booklet.reader"\n', 'com.lab126.booklet.reader\n',
    'appPaused "com.lab126.booklet.reader"\n', 'com.lab126.KPPMainApp\n'];
  const calls = [];
  const exec = async (argv) => { calls.push(argv); return { exitCode: 0, stdout: outs.shift(), stderr: '', truncated: false }; };
  assert.equal(await createClient(exec, { root: '/r' }).waitReaderPaused(), true);
  assert.deepEqual(calls[1], ['/usr/bin/lipc-get-prop', 'com.lab126.appmgrd', 'activeApp']);
  assert.equal(calls.length, 4);
});

test('waitReaderPaused waits in rounds that fit the 3600 s exec limit', async () => {
  const realNow = Date.now;
  let clock = 1_000_000;
  Date.now = () => clock;
  try {
    const calls = [];
    const outs = ['', 'appPaused "com.lab126.booklet.reader"\n', 'com.lab126.KPPMainApp\n'];
    const exec = async (argv, opts) => {
      calls.push({ argv, opts });
      if (calls.length === 1) clock += 3500 * 1000; // a full round with no event: lipc-wait-event times out
      const stdout = outs[calls.length - 1];
      return { exitCode: stdout ? 0 : 255, stdout, stderr: '', truncated: false };
    };
    assert.equal(await createClient(exec, { root: '/r' }).waitReaderPaused(), true);
    assert.ok(calls.every((c) => c.opts.timeout <= 3600));
    assert.equal(calls.length, 3);
  } finally {
    Date.now = realNow;
  }
});

test('run marks an indexer refusal as rejected; a crash or missing interpreter is not', async () => {
  const refused = createClient(fake({ exitCode: 1, stdout: '{"ok": false, "error": "\\"a\\" already exists in this folder"}' }).exec, { root: '/r' });
  await assert.rejects(refused.run('check-name', ['mkdir', '', 'a']), (e) => e.code === 'failed' && e.rejected === true);
  const crashed = createClient(fake({ exitCode: 1, stderr: 'Traceback (most recent call last)' }).exec, { root: '/r' });
  await assert.rejects(crashed.run('check-name', ['mkdir', '', 'a']), (e) => e.code === 'failed' && !e.rejected);
  const busy = createClient(fake({ exitCode: 1, stdout: '{"ok": false, "error": "busy, try again"}' }).exec, { root: '/r' });
  await assert.rejects(busy.run('move', ['a', 'b']), (e) => e.code === 'busy' && !e.rejected);
});

test('run passes flags and gives kosync commands a network timeout', async () => {
  const f = fake({ stdout: '{"ok": true, "enabled": true, "pushed": true}\n' });
  const c = createClient(f.exec, { root: '/r' });
  assert.deepEqual(await c.run('kosync-push', ['-a.epub'], ['--force']), { enabled: true, pushed: true });
  assert.deepEqual(f.calls[0].argv.slice(-4), ['kosync-push', '--force', '--', '-a.epub']);
  assert.ok(f.calls[0].opts.timeout >= 30 && f.calls[0].opts.timeout < 900);
});

test('open-prep takes the convert timeout, since it converts', async () => {
  const f = fake({ stdout: '{"ok": true, "convert": null, "pull": null, "candidates": null}\n' });
  const c = createClient(f.exec, { root: '/r' });
  await c.run('open-prep', ['a.epub'], ['--convert', '--sync']);
  assert.deepEqual(f.calls[0].argv.slice(-5), ['open-prep', '--convert', '--sync', '--', 'a.epub']);
  assert.equal(f.calls[0].opts.timeout, 300);
});

test('waitReaderReady waits for the first position update of the reader', async () => {
  const calls = [];
  const exec = async (argv, opts) => { calls.push({ argv, opts }); return { exitCode: 0, stdout: 'updatePosition {"start_pos":"1"}\n', stderr: '', truncated: false }; };
  assert.equal(await createClient(exec, { root: '/r' }).waitReaderReady(), true);
  assert.deepEqual(calls[0].argv, ['/usr/bin/lipc-wait-event', '-s', '15', 'com.lab126.kppReader', 'updatePosition']);
  assert.equal(calls.length, 1);
});

test('waitReaderReady gives up on an immediate failure, and accepts an active reader after a timeout', async () => {
  assert.equal(await createClient(fake({ exitCode: 255, stdout: '' }).exec, { root: '/r' }).waitReaderReady(), false);
  let t = 1000;
  const realNow = Date.now;
  Date.now = () => t;
  try {
    const exec = async (argv) => {
      if (argv[0].endsWith('lipc-wait-event')) { t += 15000; return { exitCode: 255, stdout: '', stderr: '', truncated: false }; }
      return { exitCode: 0, stdout: 'com.lab126.booklet.reader\n', stderr: '', truncated: false };
    };
    assert.equal(await createClient(exec, { root: '/r' }).waitReaderReady(), true);
    const other = async (argv) => (argv[0].endsWith('lipc-wait-event')
      ? (t += 15000, { exitCode: 255, stdout: '', stderr: '', truncated: false })
      : { exitCode: 0, stdout: 'com.lab126.KPPMainApp\n', stderr: '', truncated: false });
    assert.equal(await createClient(other, { root: '/r' }).waitReaderReady(), false);
  } finally { Date.now = realNow; }
});

test('gotoPosition sets the reader property as framework', async () => {
  const f = fake({});
  await createClient(f.exec, { root: '/r' }).gotoPosition(12345);
  assert.deepEqual(f.calls[0].argv, ['/usr/bin/lipc-set-prop', 'com.lab126.kppReader', 'gotoPosition', '12345']);
  assert.equal(f.calls[0].opts.user, 'framework');
  assert.equal(f.calls.length, 1);
});

test('gotoPosition retries until the reader registers the property', async () => {
  let n = 0;
  const exec = async () => (++n < 3 ? { exitCode: 8, stdout: '', stderr: 'Property not registered', truncated: false }
    : { exitCode: 0, stdout: '', stderr: '', truncated: false });
  await createClient(exec, { root: '/r' }).gotoPosition(7, { gapMs: 1 });
  assert.equal(n, 3);
});

test('gotoPosition gives up after its tries with the last error', async () => {
  let n = 0;
  const exec = async () => { n++; return { exitCode: 8, stdout: '', stderr: 'nope', truncated: false }; };
  await assert.rejects(createClient(exec, { root: '/r' }).gotoPosition(1, { tries: 3, gapMs: 1 }), (e) => e.code === 'failed' && e.message === 'nope');
  assert.equal(n, 3);
});

test('gotoPosition retries when exec itself rejects', async () => {
  let n = 0;
  const exec = async () => {
    if (++n < 2) throw new Error('Command result unavailable');
    return { exitCode: 0, stdout: '', stderr: '', truncated: false };
  };
  await createClient(exec, { root: '/r' }).gotoPosition(7, { gapMs: 1 });
  assert.equal(n, 2);
  const dead = async () => { throw new Error('gone'); };
  await assert.rejects(createClient(dead, { root: '/r' }).gotoPosition(7, { tries: 2, gapMs: 1 }), /gone/);
});

test('gotoPosition stops at its time limit', async () => {
  let n = 0;
  const exec = async () => { n++; return { exitCode: 8, stdout: '', stderr: 'nope', truncated: false }; };
  await assert.rejects(createClient(exec, { root: '/r' }).gotoPosition(1, { tries: 1000, gapMs: 5, limitMs: 30 }), (e) => e.message === 'nope');
  assert.ok(n >= 2 && n < 1000);
});

test('syncConfig reads kosync.json with cat: text, null when missing, an error otherwise', async () => {
  const f = fake({ stdout: '{"enabled":true}' });
  assert.equal(await createClient(f.exec, { root: '/r' }).syncConfig(), '{"enabled":true}');
  assert.deepEqual(f.calls[0].argv, ['/bin/cat', '/mnt/us/kokindle/kosync.json']);
  const missing = fake({ exitCode: 1, stderr: 'cat: can\'t open \'/mnt/us/kokindle/kosync.json\': No such file or directory' });
  assert.equal(await createClient(missing.exec, { root: '/r' }).syncConfig(), null);
  const denied = fake({ exitCode: 1, stderr: 'cat: Permission denied' });
  await assert.rejects(createClient(denied.exec, { root: '/r' }).syncConfig(), (e) => e instanceof ClientError);
  const big = fake({ stdout: '{', truncated: true });
  await assert.rejects(createClient(big.exec, { root: '/r' }).syncConfig(), (e) => e.code === 'too-large');
});

test('a refusal keeps the indexer payload, so the UI can read signed_out', async () => {
  const out = fake({ exitCode: 1, stdout: '{"ok": false, "error": "Sign in again", "signed_out": true}' });
  await assert.rejects(createClient(out.exec, { root: '/r' }).run('readest-books'),
    (e) => e.code === 'failed' && e.message === 'Sign in again' && e.payload.signed_out === true);
  const plain = fake({ exitCode: 1, stdout: '{"ok": false, "error": "Download failed"}' });
  await assert.rejects(createClient(plain.exec, { root: '/r' }).run('readest-download', ['b1']), (e) => e.payload.signed_out === undefined);
});

test('a readest command answered while the Kindle sleeps is a rejection the UI can show', async () => {
  const out = fake({ exitCode: 1, stdout: '{"ok": false, "error": "Kindle is asleep"}' });
  await assert.rejects(createClient(out.exec, { root: '/r' }).run('readest-books'),
    (e) => e.code === 'failed' && e.rejected === true && e.message === 'Kindle is asleep');
});

test('readest commands: download takes the scan timeout, the others the sync timeout', async () => {
  const f = fake({ stdout: '{"ok": true, "path": "Readest/a.epub"}\n' });
  const c = createClient(f.exec, { root: '/r' });
  await c.run('readest-download', ['b1'], ['--title=T']);
  await c.run('readest-books', [], ['--page=2']);
  await c.run('readest-signin-poll');
  assert.deepEqual(f.calls.map((x) => x.opts.timeout), [900, 60, 60]);
  assert.deepEqual(f.calls[0].argv.slice(4), ['/r', 'readest-download', '--title=T', '--', 'b1']);
});

test('readestConfig: cat of readest.json without the key; missing or unreadable file is not configured', async () => {
  const f = fake({ stdout: '{"version":1,"base_url":"https://x","key":"secret","key_id":"k1","username":"ann"}' });
  const r = await createClient(f.exec, { root: '/r' }).readestConfig();
  assert.deepEqual(r, { configured: true, username: 'ann', uploads: false, send_highlights: true, send_sessions: true });
  assert.ok(!('key' in r));
  assert.deepEqual(f.calls[0].argv, ['/bin/cat', '/mnt/us/kokindle/readest.json']);
  const noName = fake({ stdout: '{"key":"secret"}' });
  assert.deepEqual(await createClient(noName.exec, { root: '/r' }).readestConfig(),
    { configured: true, username: '', uploads: false, send_highlights: true, send_sessions: true });
  for (const stdout of ['{"username":"ann"}', '{"key":"","username":"ann"}', '{"key":5}']) {
    assert.deepEqual(await createClient(fake({ stdout }).exec, { root: '/r' }).readestConfig(), { configured: false });
  }
  const missing = fake({ exitCode: 1, stderr: "cat: can't open '/mnt/us/kokindle/readest.json': No such file or directory" });
  assert.deepEqual(await createClient(missing.exec, { root: '/r' }).readestConfig(), { configured: false });
  for (const stdout of ['oops', '[]', 'null', '']) {
    assert.deepEqual(await createClient(fake({ stdout }).exec, { root: '/r' }).readestConfig(), { configured: false });
  }
});

test('readestConfig: a failed read is retried once, then counts as not configured', async () => {
  const denied = fake({ exitCode: 1, stderr: 'cat: Permission denied' });
  assert.deepEqual(await createClient(denied.exec, { root: '/r' }).readestConfig(), { configured: false });
  assert.equal(denied.calls.length, 2);
  let n = 0;
  const flaky = async () => (n++ === 0 ? { exitCode: 1, stdout: '', stderr: 'cat: busy', truncated: false }
    : { exitCode: 0, stdout: '{"key":"k","username":"ann"}', stderr: '', truncated: false });
  assert.deepEqual(await createClient(flaky, { root: '/r' }).readestConfig(),
    { configured: true, username: 'ann', uploads: false, send_highlights: true, send_sessions: true });
  assert.equal(n, 2);
});

test('catFile is not part of the client surface', () => {
  assert.equal(createClient(fake({}).exec, { root: '/r' }).catFile, undefined);
});

test('customSyncUrl: the parked custom login url only, null when none', async () => {
  const f = fake({ stdout: '{"url":"https://sync.example.org/x","username":"u","key":"secret"}' });
  assert.equal(await createClient(f.exec, { root: '/r' }).customSyncUrl(), 'https://sync.example.org/x');
  assert.deepEqual(f.calls[0].argv, ['/bin/cat', '/mnt/us/kokindle/kosync-custom.json']);
  const missing = fake({ exitCode: 1, stderr: 'cat: x: No such file or directory' });
  assert.equal(await createClient(missing.exec, { root: '/r' }).customSyncUrl(), null);
  assert.equal(await createClient(fake({ stdout: 'oops' }).exec, { root: '/r' }).customSyncUrl(), null);
  assert.equal(await createClient(fake({ stdout: '{"username":"u"}' }).exec, { root: '/r' }).customSyncUrl(), null);
});

test('syncOptions: auto from kosync-prefs.json, else from an older kosync.json, else on', async () => {
  const f = fake({ stdout: '{"auto":false}' });
  assert.deepEqual(await createClient(f.exec, { root: '/r' }).syncOptions(), { auto: false });
  assert.deepEqual(f.calls[0].argv, ['/bin/cat', '/mnt/us/kokindle/kosync-prefs.json']);
  const byPath = (texts) => ({ exec: async (argv) => (texts[argv[1]] == null
    ? { exitCode: 1, stdout: '', stderr: 'cat: x: No such file or directory' } : { exitCode: 0, stdout: texts[argv[1]], stderr: '' }) });
  const old = byPath({ '/mnt/us/kokindle/kosync.json': '{"url":"u","key":"secret","auto":false}' });
  assert.deepEqual(await createClient(old.exec, { root: '/r' }).syncOptions(), { auto: false });
  assert.deepEqual(await createClient(byPath({}).exec, { root: '/r' }).syncOptions(), { auto: true });
  assert.deepEqual(await createClient(byPath({ '/mnt/us/kokindle/kosync-prefs.json': 'oops' }).exec, { root: '/r' }).syncOptions(), { auto: true });
});

test('readestConfig: uploads and the two switches, and no secret', async () => {
  const text = JSON.stringify({ version: 2, key: 'K-secret', key_id: 'k1', username: 'ann', send_highlights: false, send_sessions: false,
    session: { access_token: 'A-secret', refresh_token: 'R-secret', expires_at: 5 } });
  const r = await createClient(fake({ stdout: text }).exec, { root: '/r' }).readestConfig();
  assert.deepEqual(r, { configured: true, username: 'ann', uploads: true, send_highlights: false, send_sessions: false });
  assert.ok(!JSON.stringify(r).includes('secret'));
  const missing = await createClient(fake({ stdout: '{"key":"k","session":"nope"}' }).exec, { root: '/r' }).readestConfig();
  assert.equal(missing.uploads, false);
  assert.equal(missing.send_highlights, true);
});

test('uptime: the first number of /proc/uptime, null on any failure', async () => {
  const f = fake({ stdout: '12345.67 9876.5\n' });
  assert.equal(await createClient(f.exec, { root: '/r' }).uptime(), 12345.67);
  assert.deepEqual(f.calls[0].argv, ['/bin/cat', '/proc/uptime']);
  assert.equal(await createClient(fake({ exitCode: 1, stderr: 'cat: boom' }).exec, { root: '/r' }).uptime(), null);
  assert.equal(await createClient(fake({ stdout: 'oops' }).exec, { root: '/r' }).uptime(), null);
  assert.equal(await createClient(fake({ stdout: '-3 1' }).exec, { root: '/r' }).uptime(), null);
  assert.equal(await createClient(async () => { throw new Error('gone'); }, { root: '/r' }).uptime(), null);
});

test('readest-upload takes the long timeout; readest-close and readest-highlights 180 s', async () => {
  const f = fake({ stdout: '{"ok": true, "uploaded": true}\n' });
  const c = createClient(f.exec, { root: '/r' });
  assert.deepEqual(await c.run('readest-upload', ['a.epub']), { uploaded: true });
  await c.run('readest-close', ['a.epub'], ['--opened-at=5']);
  await c.run('readest-highlights', ['a.epub']);
  await c.run('readest-option', ['sessions', 'on']);
  assert.deepEqual(f.calls.map((x) => x.opts.timeout), [900, 180, 180, 60]);
});

// Runs the client's own shell text, with the Kindle paths moved into a temporary folder.
function bootSandbox({ job = true, script = true, noboot = false } = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'kk-boot-'));
  const at = (p) => join(dir, p.replaceAll('/', '_'));
  const JOB = '/etc/upstart/kokindle-boot.conf';
  const SCRIPT = '/mnt/us/.eink-sdk/usr/lib/kokindle-boot/kokindle-boot.sh';
  const NOBOOT = '/mnt/us/kokindle/noboot';
  if (job) writeFileSync(at(JOB), '');
  if (script) writeFileSync(at(SCRIPT), '');
  if (noboot) writeFileSync(at(NOBOOT), '');
  const exec = async (argv) => {
    const r = spawnSync(argv[0], argv.slice(1).map((a) => (a.startsWith('/') ? at(a) : a)), { encoding: 'utf8' });
    return { exitCode: r.status, stdout: r.stdout, stderr: r.stderr };
  };
  return { dir, noboot: at(NOBOOT), client: createClient(exec, { root: '/r' }) };
}

test('autoStart: on, off when noboot exists, missing when either boot hook file is gone', async () => {
  assert.equal(await bootSandbox().client.autoStart(), 'on');
  assert.equal(await bootSandbox({ noboot: true }).client.autoStart(), 'off');
  assert.equal(await bootSandbox({ job: false }).client.autoStart(), 'missing');
  assert.equal(await bootSandbox({ script: false, noboot: true }).client.autoStart(), 'missing');
});

test('autoStart: a failure or an unknown answer throws, never reads as on', async () => {
  await assert.rejects(createClient(fake({ exitCode: 1, stderr: 'boom' }).exec, { root: '/r' }).autoStart(), /boom/);
  await assert.rejects(createClient(fake({ stdout: '' }).exec, { root: '/r' }).autoStart());
});

test('setAutoStart: off creates noboot, on deletes it, both safe to repeat, and the new state comes back', async () => {
  const b = bootSandbox();
  assert.equal(await b.client.setAutoStart(false), 'off');
  assert.equal(existsSync(b.noboot), true);
  assert.equal(await b.client.setAutoStart(false), 'off');
  assert.equal(await b.client.setAutoStart(true), 'on');
  assert.equal(existsSync(b.noboot), false);
  assert.equal(await b.client.setAutoStart(true), 'on');
});

test('setAutoStart: a failed write throws', async () => {
  const b = bootSandbox();
  chmodSync(b.dir, 0o555);
  await assert.rejects(b.client.setAutoStart(false));
  chmodSync(b.dir, 0o755);
  assert.equal(await b.client.autoStart(), 'on');
});
