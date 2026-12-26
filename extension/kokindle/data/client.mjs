import { indexerArgv, openBookArgv, sqliteArgv } from './commands.mjs';
import { bookUuid, sqlString } from './sql.mjs';

const DOCS = '/mnt/us/documents/';
const CONVERTED = '/mnt/us/kokindle/converted/';
const SYNC_CONFIG = '/mnt/us/kokindle/kosync.json';
const SYNC_CUSTOM = '/mnt/us/kokindle/kosync-custom.json';
const SYNC_PREFS = '/mnt/us/kokindle/kosync-prefs.json';
const READEST_CONFIG = '/mnt/us/kokindle/readest.json';
// The boot hook (kppmods-kokindle-boot): its Upstart job, its script and its off switch.
const BOOT_JOB = '/etc/upstart/kokindle-boot.conf';
const BOOT_SCRIPT = '/mnt/us/.eink-sdk/usr/lib/kokindle-boot/kokindle-boot.sh';
const NOBOOT = '/mnt/us/kokindle/noboot';

export class ClientError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
    this.payload = null;
  }
}

const USER = 'framework';
// sync: kosync-* commands; the indexer bounds each network call (2 s connect, 5 s read), the rest covers a busy lock.
const TIMEOUT = { read: 20, scan: 900, write: 30, open: 10, convert: 300, sync: 60, activate: 15, close: 180 };
// Give up after a 6 h reading session. exec allows at most 3600 s, so wait in rounds.
const READING_S = 21600;
const ROUND_S = 3500;

function fromStderr(stderr) {
  const text = (stderr || '').trim();
  if (/unable to open database|no such table/.test(text)) return new ClientError('no-index', text);
  if (/database is locked/.test(text)) return new ClientError('busy', text);
  return new ClientError('failed', text || 'command failed');
}

function parseObject(text) {
  if (text == null) return null;
  try {
    const data = JSON.parse(text);
    return data && typeof data === 'object' && !Array.isArray(data) ? data : null;
  } catch {
    return null;
  }
}

// Text of a small state file, null when it does not exist; any other failure throws.
async function catFile(exec, path) {
  const r = await exec(['/bin/cat', path], { user: USER, timeout: TIMEOUT.read });
  check(r);
  if (r.exitCode === 0) return r.stdout;
  if (/No such file/.test(r.stderr || '')) return null;
  throw fromStderr(r.stderr);
}

function check(result) {
  if (result.truncated) throw new ClientError('too-large', 'result too large');
}

export function createClient(exec, { root }) {
  return {
    async query(sql) {
      const r = await exec(sqliteArgv(sql), { user: USER, timeout: TIMEOUT.read });
      check(r);
      if (r.exitCode !== 0) throw fromStderr(r.stderr);
      const text = r.stdout.trim();
      return text ? JSON.parse(text) : [];
    },

    // flags: options placed before the "--" (e.g. ['--force']).
    async run(command, args = [], flags = []) {
      // open-prep converts, so it gets the convert limit; the indexer bounds its network part itself (7 s).
      const timeout = command === 'scan' || command === 'refresh' ? TIMEOUT.scan
        : command === 'convert' || command === 'open-prep' ? TIMEOUT.convert
          : command === 'readest-download' || command === 'readest-upload' ? TIMEOUT.scan
            : command === 'readest-close' || command === 'readest-highlights' ? TIMEOUT.close
              : command.startsWith('kosync-') || command.startsWith('readest-') ? TIMEOUT.sync : TIMEOUT.write;
      const r = await exec(indexerArgv(root, command, args, flags), { user: USER, timeout });
      check(r);
      let payload;
      try {
        payload = JSON.parse(r.stdout.trim().split('\n').pop());
      } catch {
        throw fromStderr(r.stderr);
      }
      if (!payload.ok) {
        const busy = payload.error === 'busy, try again';
        const e = new ClientError(busy ? 'busy' : 'failed', payload.error);
        // The indexer's own answer, as opposed to a crash or exec failure (fromStderr): safe to show as a user error.
        e.rejected = !busy;
        // Kept whole: the UI reads fields such as signed_out from it, never the message text.
        e.payload = payload;
        throw e;
      }
      const { ok, ...rest } = payload;
      return rest;
    },

    // The text of kosync.json, or null when there is none (sync never set up). Plain cat: no indexer process on the open
    // path. Any other failure throws (the caller treats it as unknown).
    syncConfig() {
      return catFile(exec, SYNC_CONFIG);
    },

    // Same read for readest.json: {configured, username, uploads, send_highlights, send_sessions}, never a secret. Configured means a key string is present. A missing,
    // unparsable or keyless file is not configured (the indexer treats it so); a failed read is retried once, then counts the same.
    async readestConfig() {
      let text;
      try {
        text = await catFile(exec, READEST_CONFIG);
      } catch {
        try {
          text = await catFile(exec, READEST_CONFIG);
        } catch {
          return { configured: false };
        }
      }
      const data = parseObject(text);
      if (!data || typeof data.key !== 'string' || !data.key) return { configured: false };
      // uploads: a session is stored (the answer to Allow uploads). Only booleans and the name leave; no key or token.
      return {
        configured: true,
        username: typeof data.username === 'string' ? data.username : '',
        uploads: Boolean(data.session) && typeof data.session === 'object',
        send_highlights: data.send_highlights !== false,
        send_sessions: data.send_sessions !== false,
      };
    },

    // Seconds the device has been awake (the uptime counter stops while it sleeps), or null when it cannot be read.
    async uptime() {
      try {
        const n = parseFloat(((await catFile(exec, '/proc/uptime')) || '').trim().split(/\s+/)[0]);
        return Number.isFinite(n) && n >= 0 ? n : null;
      } catch {
        return null;
      }
    },

    // {auto}: Sync automatically from kosync-prefs.json, else from a kosync.json an older build wrote, else on (the indexer's
    // auto_on). Only the flag leaves this method. A failed read throws.
    async syncOptions() {
      const prefs = parseObject(await catFile(exec, SYNC_PREFS));
      if (prefs && typeof prefs.auto === 'boolean') return { auto: prefs.auto };
      const sync = parseObject(await catFile(exec, SYNC_CONFIG));
      return { auto: !(sync && sync.auto === false) };
    },

    // Whether kppmods starts at boot: 'on', 'off' (noboot exists) or 'missing' (no boot hook; a firmware update can remove its job).
    async autoStart() {
      const script = 'if [ ! -f "$1" ] || [ ! -f "$2" ]; then echo missing; elif [ -e "$3" ]; then echo off; else echo on; fi';
      const r = await exec(['/bin/sh', '-c', script, 'sh', BOOT_JOB, BOOT_SCRIPT, NOBOOT], { user: USER, timeout: TIMEOUT.read });
      const state = (r.stdout || '').trim();
      if (r.exitCode !== 0 || !['on', 'off', 'missing'].includes(state)) throw fromStderr(r.stderr);
      return state;
    },

    // Applies at the next boot. Resolves to the state read back afterwards.
    async setAutoStart(on) {
      const r = await exec(['/bin/sh', '-c', on ? 'rm -f "$1"' : ': > "$1"', 'sh', NOBOOT], { user: USER, timeout: TIMEOUT.write });
      if (r.exitCode !== 0) throw fromStderr(r.stderr);
      return this.autoStart();
    },

    // The url of the custom login parked while Readest is the sync server, or null. Only the url leaves this method.
    async customSyncUrl() {
      const data = parseObject(await catFile(exec, SYNC_CUSTOM));
      return data && typeof data.url === 'string' && data.url ? data.url : null;
    },

    // Whether a converted copy (KF8 or MOBI6) is already cached; picks "Opening" vs "Preparing".
    // Existence only: a stale copy still reads "Opening" while convert refreshes it.
    async isConverted(path) {
      const rows = await this.query(`select content_id from books where path = ${sqlString(path)}`);
      if (!rows.length) return false;
      const base = CONVERTED + rows[0].content_id;
      const r = await exec(['/bin/sh', '-c', '[ -f "$1" ] || [ -f "$2" ]', 'sh', `${base}.azw3`, `${base}.mobi`],
        { user: USER, timeout: TIMEOUT.read });
      return r.exitCode === 0;
    },

    // EPUB -> cached KF8 or MOBI6 (indexer `convert`); returns { out, cached }.
    convertBook(path) {
      return this.run('convert', [path]);
    },

    // True once the reader is paused (the user left the book); false on timeout or error.
    // KPP itself pauses when the reader opens, so wait for the reader's own appPaused.
    async waitReaderPaused() {
      const deadline = Date.now() + READING_S * 1000;
      for (;;) {
        const left = Math.min(ROUND_S, Math.ceil((deadline - Date.now()) / 1000));
        if (left <= 0) return false;
        const started = Date.now();
        const r = await exec(['/usr/bin/lipc-wait-event', '-s', String(left), 'com.lab126.appmgrd', 'appPaused'],
          { user: USER, timeout: left + 60 });
        const out = (r.stdout || '').trim();
        if (!out) {
          // Exit 255 and no output: the round timed out, or lipc failed at once (stop rather than spin).
          if (Date.now() - started < (left * 1000) / 2) return false;
          continue;
        }
        if (!out.includes('"com.lab126.booklet.reader"')) continue;
        // Sleep or the screensaver also pause the reader; it is still the active app then.
        const app = await exec(['/usr/bin/lipc-get-prop', 'com.lab126.appmgrd', 'activeApp'], { user: USER, timeout: TIMEOUT.read });
        if (!(app.stdout || '').includes('com.lab126.booklet.reader')) return true;
      }
    },

    // True once the reader has rendered the book (kppReader updatePosition; this firmware sends no appActivated for the
    // reader) within `limitS` seconds (default 15), or at the timeout when the reader is already the active app. Start it
    // BEFORE opening the book, so the event cannot be missed; false means no jump should be tried.
    async waitReaderReady(limitS = TIMEOUT.activate) {
      const started = Date.now();
      const r = await exec(['/usr/bin/lipc-wait-event', '-s', String(Math.max(1, Math.ceil(limitS))), 'com.lab126.kppReader', 'updatePosition'],
        { user: USER, timeout: Math.ceil(limitS) + 10 });
      if ((r.stdout || '').trim()) return true;
      // Nothing came: lipc failed at once (give up), or the wait ran out. An already-open book sends no first update.
      if (Date.now() - started < (limitS * 1000) / 2) return false;
      const app = await exec(['/usr/bin/lipc-get-prop', 'com.lab126.appmgrd', 'activeApp'], { user: USER, timeout: TIMEOUT.read });
      return (app.stdout || '').includes('com.lab126.booklet.reader');
    },

    // Reader jump to a text offset (the offset the indexer returns); the book must be open. The reader registers the
    // property only once the book has loaded ("Property not registered" before), so a failure is retried every `gapMs`
    // for up to `tries` attempts or `limitMs` in all (one-shot per open, while the reader is on screen); the last error is thrown.
    async gotoPosition(offset, { tries = 15, gapMs = 2000, limitMs = 45000 } = {}) {
      let failure;
      const started = Date.now();
      for (let i = 0; i < tries; i++) {
        // exec can also reject ("Command result unavailable" seen on the emulator): retried like a failed exit.
        try {
          const r = await exec(['/usr/bin/lipc-set-prop', 'com.lab126.kppReader', 'gotoPosition', String(Math.trunc(offset))],
            { user: USER, timeout: TIMEOUT.open });
          if (r.exitCode === 0) return;
          failure = fromStderr(r.stderr);
        } catch (e) {
          failure = e;
        }
        if (i + 1 < tries && Date.now() - started < limitMs) await new Promise((ok) => setTimeout(ok, gapMs));
        else break;
      }
      throw failure;
    },

    // An absolute path outside the catalogue, e.g. a converted EPUB.
    async openFile(absPath) {
      const r = await exec(openBookArgv(absPath), { user: USER, timeout: TIMEOUT.open });
      if (r.exitCode !== 0) throw fromStderr(r.stderr);
    },

    // path: relative to /mnt/us/documents.
    async openBook(path) {
      // No fallback on a failed lookup: opening a converted PDF by its .pdf path fails and can wedge the reader.
      const rows = await this.query(bookUuid(path));
      const uuid = Array.isArray(rows) ? rows[0]?.cc_uuid : null;
      const r = await exec(openBookArgv(DOCS + path, uuid), { user: USER, timeout: TIMEOUT.open });
      if (r.exitCode !== 0) throw fromStderr(r.stderr);
    },
  };
}
