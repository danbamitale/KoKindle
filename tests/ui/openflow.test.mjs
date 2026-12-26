import test from 'node:test';
import assert from 'node:assert/strict';
import { closeBook, openFlow } from '../../extension/kokindle/ui/openflow.mjs';

const ITEM = { path: 'a/b.epub', title: 'B' };
const PULL = (offset, more = {}) => ({ enabled: true, remote: { device: 'KOReader', percentage: 0.8, same: false, offset, approx: false, ...more },
  local: { offset: 1000, percentage: 0.1 } });

function setup({ pull = null, cached = true, jumpOk = true, readyOk = true, answer = true, candidates = null, ...over } = {}) {
  const log = [];
  const calls = [];
  let pulls = 0;
  const nextPull = () => { pulls++; return typeof pull === 'function' ? pull(pulls) : pull; };
  const client = {
    isConverted: async () => cached,
    convertBook: async () => { log.push('convert'); return { out: '/c/x.azw3' }; },
    openFile: async () => { log.push('openFile'); },
    openBook: async () => { log.push('openBook'); },
    // The one process of an open: conversion, pull and lookup, each only when asked for.
    run: async (cmd, args = [], flags = []) => {
      log.push(cmd);
      calls.push([cmd, ...args]);
      if (cmd === 'open-prep') {
        return { convert: flags.includes('--convert') ? { out: '/c/x.azw3', cached } : null,
          pull: flags.includes('--sync') ? nextPull() : null, candidates: flags.includes('--lookup') ? candidates : null };
      }
      return nextPull();
    },
    waitReaderReady: async () => { log.push('ready?'); return readyOk; },
    gotoPosition: async (o) => { log.push(`goto ${o}`); if (!jumpOk) throw new Error('nope'); },
    ...over.client,
  };
  const flagsSeen = [];
  const run = client.run;
  client.run = async (cmd, args = [], flags = []) => { flagsSeen.push([cmd, flags]); return run(cmd, args, flags); };
  const watches = [];
  const statuses = [];
  const asked = new Set();
  const ui = {
    askLink: async (c) => { log.push('askLink'); return over.linkAnswer || 'link'; },
    linkSeen: (p) => { const seen = asked.has(p); asked.add(p); return seen; },
    say: (v) => log.push(`say ${v}`),
    status: (t) => statuses.push(t),
    ask: async () => { log.push('ask'); return answer; },
    watch: (extra) => { log.push('watch'); watches.push(extra); },
  };
  return { log, client, ui, watches, statuses, pulls: () => pulls, calls, flagsSeen };
}
const run = (s, o = {}) => openFlow({ client: s.client, item: ITEM, mode: 'convert', syncOn: true, manual: false, ui: s.ui, pullMs: 50, startMs: 0, ...o });

const MOBI = { path: 'Achebe/Chike.mobi', title: 'Chike' };
const native = (s, o = {}) => openFlow({ client: s.client, item: MOBI, mode: 'native', syncOn: true, manual: false, ui: s.ui, pullMs: 50, startMs: 0, ...o });

test('a native book opens and starts the close watcher at once', async () => {
  const s = setup();
  assert.equal(await openFlow({ client: s.client, item: ITEM, mode: 'native', syncOn: false, manual: false, ui: s.ui, pullMs: 50 }), true);
  assert.deepEqual(s.log, ['say Opening', 'openBook', 'watch']);
  assert.equal(s.watches[0], undefined);
});

test('sync off: no pull, plain open, no push', async () => {
  const s = setup();
  await run(s, { syncOn: false });
  assert.deepEqual(s.log, ['say Opening', 'convert', 'say Opening', 'openFile', 'watch']);
  assert.deepEqual(s.calls, []);
  assert.equal(s.watches[0], undefined);
});

test('a jump: listens before openFile, starts the watcher right after it, and pushes after the jump', async () => {
  let release;
  const s = setup({ pull: PULL(9000), client: { gotoPosition: async () => { await new Promise((r) => { release = r; }); } } });
  await run(s);
  const order = s.log;
  assert.ok(order.indexOf('ready?') < order.indexOf('openFile'));
  assert.ok(order.indexOf('openFile') < order.indexOf('watch'));
  // the flow returned while the jump is still pending
  let settled = false;
  const pushP = s.watches[0].push().then((v) => { settled = true; return v; });
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(settled, false, 'push waits for the jump');
  release();
  assert.deepEqual(await pushP, { path: 'a/b.epub', force: false, jumpedTo: 9000 });
  assert.equal(await s.watches[0].note(), "Jumped to KOReader's position (80%)");
  assert.deepEqual(s.statuses, ["Jumped to KOReader's position (80%)"]);
});

test('a failed jump says so and does not push', async () => {
  const s = setup({ pull: PULL(9000), jumpOk: false });
  await run(s);
  assert.equal(await s.watches[0].push(), undefined);
  assert.equal(await s.watches[0].note(), 'Could not jump to the synced position');
  assert.deepEqual(s.statuses, ['Could not jump to the synced position']);
});

test('the reader never becoming ready means no jump and no push', async () => {
  const s = setup({ pull: PULL(9000), readyOk: false });
  await run(s);
  assert.equal(await s.watches[0].push(), undefined);
  assert.ok(!s.log.some((l) => l.startsWith('goto')));
});

const BEHIND = { ...PULL(100, { percentage: 0.1 }), local: { offset: 9000, percentage: 0.9 } };

test('behind: Stay opens without jumping and forces the close push', async () => {
  const s = setup({ pull: BEHIND, answer: false });
  await run(s);
  assert.ok(s.log.includes('ask'));
  assert.ok(!s.log.includes('ready?'));
  assert.deepEqual(await s.watches[0].push(), { path: 'a/b.epub', force: true });
});

test('behind: Jump back jumps and does not force', async () => {
  const s = setup({ pull: BEHIND, answer: true });
  await run(s);
  assert.ok(s.log.includes('goto 100'));
  assert.deepEqual(await s.watches[0].push(), { path: 'a/b.epub', force: false, jumpedTo: 100 });
});

test('an open that never answers does not hold the open past its deadline, and converts on its own', async () => {
  const s = setup({ client: { run: () => new Promise(() => {}) } });
  const t0 = Date.now();
  assert.equal(await run(s, { pullMs: 40 }), true);
  assert.ok(Date.now() - t0 < 1000);
  assert.ok(s.log.includes('convert') && s.log.includes('openFile'));
  assert.deepEqual(await s.watches[0].push(), { path: 'a/b.epub', force: false });
});

test('open-prep failing is a plain open that converts on its own; a manual pull reports it', async () => {
  const s = setup({ client: { run: async () => { throw new Error('Could not reach the sync server'); } } });
  assert.equal(await run(s), true);
  assert.ok(s.log.includes('convert') && s.log.includes('openFile'));
  const m = setup({ client: { run: async () => { throw new Error('Wrong username or password'); } } });
  await assert.rejects(run(m, { manual: true }), /Wrong username/);
});

test('a pull the indexer could not make is a plain open; a manual pull shows its reason', async () => {
  const failed = { convert: { out: '/c/x.azw3' }, pull: null, candidates: null, pull_error: 'Wrong username or password' };
  const s = setup({ client: { run: async () => failed } });
  assert.equal(await run(s), true);
  assert.ok(s.log.includes('openFile') && !s.log.includes('convert') && s.statuses.length === 0);
  const m = setup({ client: { run: async () => ({ ...failed, convert: null }) } });
  await assert.rejects(run(m, { manual: true }), /Wrong username or password/);
});

test('one open starts one indexer process before the reader: an EPUB, cached or not', async () => {
  for (const cached of [true, false]) {
    const s = setup({ cached, pull: PULL(9000) });
    await run(s);
    assert.equal(s.calls.length, 1, `cached ${cached}`);
    assert.deepEqual(s.flagsSeen[0], ['open-prep', ['--sync', '--convert', '--lookup']]);
    assert.ok(!s.log.includes('convert') && s.log.indexOf('open-prep') < s.log.indexOf('openFile'));
    assert.ok(s.log.includes('goto 9000'));
    assert.equal(s.log[0], cached ? 'say Opening' : 'say Preparing');
  }
});

test('one open starts one indexer process before the reader: a MOBI', async () => {
  const s = setup({ pull: PULL(9000) });
  await native(s);
  assert.equal(s.calls.length, 1);
  assert.deepEqual(s.flagsSeen[0], ['open-prep', ['--sync', '--lookup']]);
  assert.ok(s.log.indexOf('open-prep') < s.log.indexOf('openBook'));
});

test('a book being converted has no deadline; a cached one does', async () => {
  const slow = (cached) => setup({ cached, pull: PULL(9000), client: { run: async (cmd, a, flags) => {
    await new Promise((r) => setTimeout(r, 120));
    return { convert: flags.includes('--convert') ? { out: '/c/x.azw3' } : null, pull: PULL(9000), candidates: null };
  } } });
  const preparing = slow(false);
  await run(preparing, { pullMs: 40 });
  assert.ok(!preparing.log.includes('convert') && preparing.log.includes('goto 9000'), 'waited for the conversion');
  const cachedBook = slow(true);
  await run(cachedBook, { pullMs: 40 });
  assert.ok(cachedBook.log.includes('convert') && !cachedBook.log.some((l) => l.startsWith('goto')), 'gave up and converted');
});

test('a manual pull says Pulling progress, and asks the server without converting when there is nothing to apply', async () => {
  const s = setup({ pull: { enabled: true, remote: null } });
  assert.equal(await run(s, { manual: true }), false);
  assert.equal(s.log[0], 'say Pulling progress for');
  assert.deepEqual(s.flagsSeen, [['open-prep', ['--sync', '--manual']]]);
  assert.ok(!s.log.includes('openFile') && !s.log.includes('convert') && !s.log.includes('say Opening'));
  assert.deepEqual(s.statuses, ['No synced position yet']);
  const t = setup({ client: { run: () => new Promise(() => {}) } });
  assert.equal(await run(t, { manual: true, pullMs: 30 }), false);
  assert.deepEqual(t.statuses, ['Could not reach the sync server']);
  assert.ok(!t.log.includes('convert'));
  const same = setup({ pull: PULL(9000, { same: true }) });
  assert.equal(await run(same, { manual: true }), false);
  assert.deepEqual(same.statuses, ['Already up to date']);
  assert.ok(!same.log.includes('convert'));
});

test('a manual pull that jumps converts, then opens, and only then says Opening', async () => {
  const s = setup({ pull: PULL(9000) });
  assert.equal(await run(s, { manual: true }), true);
  const at = (l) => s.log.indexOf(l);
  assert.deepEqual(s.log.slice(0, 3), ['say Pulling progress for', 'open-prep', 'convert']);
  assert.ok(at('convert') < at('ready?') && at('ready?') < at('say Opening') && at('say Opening') < at('openFile'));
  assert.equal(s.calls.length, 1, 'one open-prep, plus the convert command');
  assert.ok(s.log.includes('goto 9000'));
});

test('a manual pull of a book never converted has no offset yet: convert and ask once more, in one process', async () => {
  const s = setup({ cached: false, pull: (n) => (n === 1 ? PULL(null) : PULL(9000)) });
  assert.equal(await run(s, { manual: true }), true);
  assert.deepEqual(s.flagsSeen.map(([, f]) => f), [['--sync', '--manual'], ['--sync', '--convert']]);
  assert.ok(!s.log.includes('convert') && s.log.includes('goto 9000'));
  assert.deepEqual(s.log.filter((l) => l.startsWith('say')), ['say Pulling progress for', 'say Preparing', 'say Opening']);
});

test('a manual pull whose second answer has no pull says it could not reach the server, not up to date', async () => {
  const s = setup({ cached: false, pull: (n) => (n === 1 ? PULL(null) : null) });
  assert.equal(await run(s, { manual: true }), false);
  assert.deepEqual(s.statuses, ['Could not reach the sync server']);
  assert.ok(!s.log.includes('openFile'));
});

test('a manual pull with a jump on a MOBI never converts', async () => {
  const s = setup({ pull: PULL(9000) });
  assert.equal(await native(s, { manual: true }), true);
  assert.ok(!s.log.includes('convert') && s.log.includes('openBook') && s.log.includes('goto 9000'));
});

test('cache eviction: an unknown local position after the rebuild asks instead of jumping, Stay leaves it', async () => {
  const unknownLocal = { ...PULL(9000), local: { offset: null, percentage: null } };
  const s = setup({ cached: false, answer: false, pull: unknownLocal });
  await run(s);
  assert.equal(s.pulls(), 1);
  assert.ok(s.log.includes('ask'));
  assert.ok(s.log.indexOf('ask') < s.log.indexOf('openFile'));
  assert.ok(!s.log.some((l) => l.startsWith('goto')) && !s.log.includes('ready?'));
});

test('an unknown local position and the user says jump: the jump happens only after the answer', async () => {
  const unknownLocal = { ...PULL(9000), local: { offset: null, percentage: null } };
  const s = setup({ pull: unknownLocal, answer: true });
  await run(s);
  assert.ok(s.log.indexOf('ask') < s.log.indexOf('goto 9000'));
});

test('a remote that is the same position opens plainly with no question', async () => {
  const s = setup({ pull: PULL(9000, { same: true }) });
  await run(s);
  assert.ok(!s.log.includes('ask') && !s.log.some((l) => l.startsWith('goto')));
  assert.deepEqual(await s.watches[0].push(), { path: 'a/b.epub', force: false });
});

test('the close push after a jump names the jump target, so the indexer can skip an unread position', async () => {
  const s = setup({ pull: PULL(4321) });
  await run(s);
  assert.deepEqual(await s.watches[0].push(), { path: 'a/b.epub', force: false, jumpedTo: 4321 });
});


// ---- native books (a sideloaded MOBI opens in place) take the same sync path ----


test('native + sync: pull, listen, open in place, jump, and push on close like a converted book', async () => {
  const s = setup({ pull: PULL(9000) });
  assert.equal(await native(s), true);
  assert.deepEqual(s.log.filter((l) => l !== 'say Opening'), ['open-prep', 'ready?', 'openBook', 'watch', 'goto 9000']);
  assert.ok(!s.log.includes('convert') && !s.log.includes('openFile'));
  assert.deepEqual(await s.watches[0].push(), { path: 'Achebe/Chike.mobi', force: false, jumpedTo: 9000 });
  assert.equal(await s.watches[0].note(), "Jumped to KOReader's position (80%)");
});

test('native + sync with nothing to apply still watches for the close push', async () => {
  const s = setup({ pull: { enabled: true, remote: null, linked: null, declined: true } });
  await native(s);
  assert.deepEqual(s.log.filter((l) => !l.startsWith('say')), ['open-prep', 'openBook', 'watch']);
  assert.deepEqual(await s.watches[0].push(), { path: 'Achebe/Chike.mobi', force: false });
});

test('native + sync: behind asks, Stay opens and forces the push', async () => {
  const behind = { ...BEHIND, linked: null, declined: true };
  const s = setup({ pull: behind, answer: false });
  await native(s);
  assert.ok(s.log.indexOf('ask') < s.log.indexOf('openBook'));
  assert.ok(!s.log.some((l) => l.startsWith('goto')));
  assert.deepEqual(await s.watches[0].push(), { path: 'Achebe/Chike.mobi', force: true });
});

test('native + sync: a manual pull with nothing to apply does not open the book', async () => {
  const s = setup({ pull: { enabled: true, remote: null } });
  assert.equal(await native(s, { manual: true }), false);
  assert.ok(!s.log.includes('openBook'));
  assert.deepEqual(s.statuses, ['No synced position yet']);
});

test('native + sync: a pull that fails opens the book plainly', async () => {
  const s = setup({ client: { run: async () => { throw new Error('Could not reach the sync server'); } } });
  assert.equal(await native(s), true);
  assert.ok(s.log.includes('openBook'));
});

test('native with sync off keeps the plain open (no pull)', async () => {
  const s = setup({ pull: PULL(9000) });
  await native(s, { syncOn: false });
  assert.deepEqual(s.log, ['say Opening', 'openBook', 'watch']);
});

// ---- linking a book to another copy ----

const CAND = { document: 'c'.repeat(32), title: 'Chike and the River', author: 'Chinua Achebe', filename: 'x.mobi', device: 'KindlePaperWhite' };
const NO_REMOTE = { enabled: true, remote: null, linked: null, declined: false, local: { offset: 1000, percentage: 0.01 } };
const LINKED_PULL = { enabled: true, linked: CAND.document, declined: false, local: { offset: 1000, percentage: 0.01 },
  remote: { device: 'KindlePaperWhite', percentage: 0.0873, same: false, offset: 8500, approx: true } };
const ONE = { enabled: true, candidates: [CAND], linked: null };

// open-prep answers the first pull and the lookup; kosync-pull is the re-pull after a Link.
function linkSetup({ candidates = ONE, linkFails = false, delays = {}, ...over } = {}) {
  const calls = [];
  const wait = (ms) => new Promise((r) => setTimeout(r, ms || 0));
  const s = setup({
    ...over,
    client: {
      run: async (cmd, args = [], flags = []) => {
        s.log.push(cmd);
        calls.push([cmd, ...args]);
        if (cmd === 'open-prep') {
          await wait(delays.prep);
          return { convert: flags.includes('--convert') ? { out: '/c/x.azw3' } : null, pull: NO_REMOTE,
            candidates: flags.includes('--lookup') ? (typeof candidates === 'function' ? candidates() : candidates) : null };
        }
        if (cmd === 'kosync-pull') { await wait(delays.repull); return LINKED_PULL; }
        if (cmd === 'kosync-link') { if (linkFails) throw new Error('nope'); return { linked: args[1] === '-' ? null : args[1] }; }
        throw new Error(`unexpected ${cmd}`);
      },
      ...over.client,
    },
  });
  return { s, calls };
}

test('link: one copy on the server is offered, Link re-pulls under it and jumps near its position', async () => {
  const { s, calls } = linkSetup();
  await native(s);
  assert.deepEqual(calls, [['open-prep', MOBI.path], ['kosync-link', MOBI.path, CAND.document], ['kosync-pull', MOBI.path]]);
  assert.ok(s.log.indexOf('askLink') < s.log.indexOf('openBook'));
  assert.equal(await s.watches[0].note(), "Jumped near KindlePaperWhite's position (9%)");
  assert.ok(s.log.includes('goto 8500'));
  assert.deepEqual(s.statuses, ["Jumped near KindlePaperWhite's position (9%)"]);
  assert.deepEqual(await s.watches[0].push(), { path: MOBI.path, force: false, jumpedTo: 8500 });
});

test('link: Not now opens plainly, links nothing, and does not ask again in the same session', async () => {
  const { s, calls } = linkSetup({ linkAnswer: 'later' });
  await native(s);
  assert.ok(!calls.some(([c]) => c === 'kosync-link') && s.log.includes('openBook'));
  assert.ok(!s.log.some((l) => l.startsWith('goto')));
  await native(s);
  assert.deepEqual(s.flagsSeen.map(([, f]) => f.includes('--lookup')), [true, false], 'no second lookup');
  assert.equal(s.log.filter((l) => l === 'askLink').length, 1);
});

test('link: Never is stored with "-" and opens plainly', async () => {
  const { s, calls } = linkSetup({ linkAnswer: 'never' });
  await native(s);
  assert.deepEqual(calls.filter(([c]) => c === 'kosync-link'), [['kosync-link', MOBI.path, '-']]);
  assert.equal(calls.filter(([c]) => c === 'kosync-pull').length, 0);
  assert.ok(s.log.includes('openBook'));
});

test('link: several copies make no prompt, a closed door or an empty list neither', async () => {
  for (const candidates of [
    { enabled: true, candidates: [CAND, { ...CAND, document: 'd'.repeat(32) }], linked: null },
    { enabled: true, candidates: [], unsupported: true, linked: null },
    { enabled: true, candidates: [], declined: true, linked: null },
    { enabled: true, candidates: [], linked: null },
    null,
  ]) {
    const { s, calls } = linkSetup({ candidates });
    await native(s);
    assert.ok(!s.log.includes('askLink') && !calls.some(([c]) => c === 'kosync-link'), JSON.stringify(candidates));
    assert.ok(s.log.includes('openBook'));
  }
});

test('link: never offered on a manual pull (no lookup), nor when the server already has a position, nor when already decided', async () => {
  const manual = linkSetup();
  await native(manual.s, { manual: true });
  assert.ok(manual.s.flagsSeen.every(([, f]) => !f.includes('--lookup')));
  assert.ok(!manual.s.log.includes('askLink'));
  for (const pull of [PULL(9000), { ...NO_REMOTE, declined: true }, { ...NO_REMOTE, linked: CAND.document }, { enabled: false }]) {
    const s = setup({ pull, candidates: ONE });
    await native(s);
    assert.ok(!s.log.includes('askLink') && !s.log.includes('kosync-link'), JSON.stringify(pull));
  }
});

test('link: a lookup that found nothing, or a hanging open-prep, opens plainly', async () => {
  const none = linkSetup({ candidates: null });
  assert.equal(await native(none.s), true);
  assert.ok(none.s.log.includes('openBook') && !none.s.log.includes('askLink'));
  const hanging = linkSetup({ client: { run: () => new Promise(() => {}) } });
  const t0 = Date.now();
  assert.equal(await native(hanging.s, { pullMs: 40 }), true);
  assert.ok(Date.now() - t0 < 1000 && hanging.s.log.includes('openBook'));
});

test('link: a link that cannot be stored says so and opens plainly', async () => {
  const { s } = linkSetup({ linkFails: true });
  await native(s);
  assert.deepEqual(s.statuses, ['Could not link this book']);
  assert.ok(s.log.includes('openBook') && !s.log.some((l) => l.startsWith('goto')));
});

test('link: a converted EPUB is offered a link too, from the same process that converted it', async () => {
  const { s, calls } = linkSetup();
  await run(s);
  assert.ok(calls.some(([c]) => c === 'kosync-link'));
  assert.ok(!s.log.includes('convert'));
  assert.ok(s.log.indexOf('open-prep') < s.log.indexOf('askLink') && s.log.indexOf('askLink') < s.log.indexOf('openFile'));
  assert.ok(s.log.includes('goto 8500'));
});


// ---- waits ----

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

test('wait: a slow re-pull after Link opens plainly after its own deadline', async () => {
  const { s } = linkSetup({ delays: { repull: 400 } });
  const t0 = Date.now();
  assert.equal(await native(s, { pullMs: 100 }), true);
  assert.ok(Date.now() - t0 < 350);
  assert.ok(s.log.includes('openBook') && !s.log.some((l) => l.startsWith('goto')));
});

test('wait: the time the user spends in the dialog is not charged to the re-pull', async () => {
  const { s } = linkSetup({ delays: { repull: 10 } });
  s.ui.askLink = async () => { s.log.push('askLink'); await wait(250); return 'link'; };
  await native(s, { pullMs: 100 });
  assert.ok(s.log.includes('goto 8500'));
});

test('wait: a fast open-prep and re-pull still link and jump', async () => {
  const { s } = linkSetup({ delays: { prep: 20, repull: 20 } });
  await native(s, { pullMs: 200 });
  assert.ok(s.log.includes('goto 8500'));
});

test('wait: an open-prep slower than its limit drops the lookup and opens plainly', async () => {
  const { s } = linkSetup({ delays: { prep: 400 } });
  const t0 = Date.now();
  await native(s, { pullMs: 100 });
  assert.ok(Date.now() - t0 < 300);
  assert.ok(s.log.includes('openBook') && !s.log.includes('askLink'));
});

test('a dialog that fails does not fail the open', async () => {
  const { s } = linkSetup();
  s.ui.askLink = async () => { throw new Error('dialog gone'); };
  assert.equal(await native(s, { pullMs: 100 }), true);
  assert.ok(s.log.includes('openBook'));
  assert.ok(!s.log.includes('kosync-link'));
});

test('a linked copy that cannot be placed says so instead of silently not jumping', async () => {
  const unplaced = { enabled: true, linked: CAND.document, declined: false, local: { offset: 1000, percentage: 0.01 },
    remote: { device: 'KindlePaperWhite', percentage: 0.3, same: false, offset: null, approx: false } };
  const s = setup({ pull: unplaced });
  assert.equal(await native(s), true);
  assert.deepEqual(s.statuses, ['Linked copy found, but this book has no position map yet']);
  assert.ok(s.log.includes('openBook') && !s.log.some((l) => l.startsWith('goto')));
  assert.equal(await s.watches[0].note(), 'Linked copy found, but this book has no position map yet');
  assert.deepEqual(await s.watches[0].push(), { path: MOBI.path, force: false });
  // an unlinked remote with no offset stays quiet (nothing to say about a link)
  const q = setup({ pull: { ...unplaced, linked: null } });
  await native(q);
  assert.deepEqual(q.statuses, []);
});


test('a link whose re-pull got no answer says so, opens plainly, and the note stays for the watcher', async () => {
  const { s } = linkSetup({ delays: { repull: 400 } });
  assert.equal(await native(s, { pullMs: 100 }), true);
  const msg = "Linked. Couldn't fetch its position; open again to sync";
  assert.deepEqual(s.statuses, [msg]);
  assert.ok(s.log.includes('openBook') && !s.log.some((l) => l.startsWith('goto')));
  assert.equal(await s.watches[0].note(), msg);
  assert.deepEqual(await s.watches[0].push(), { path: MOBI.path, force: false });
});

test('a link whose re-pull answered says nothing extra', async () => {
  const { s } = linkSetup();
  await native(s, { pullMs: 200 });
  assert.ok(!s.statuses.includes("Linked. Couldn't fetch its position; open again to sync"));
});

// ---- Automatic off, Readest alone ----

test('auto off: no pull call at all, plain open, and the close watcher still runs (Readest)', async () => {
  const s = setup({ pull: PULL(9000) });
  await run(s, { syncOn: false, closeOn: true });
  assert.deepEqual(s.calls, []);
  assert.deepEqual(s.log, ['say Opening', 'convert', 'say Opening', 'openFile', 'watch']);
  assert.equal(s.watches[0].path, 'a/b.epub');
  assert.deepEqual(await s.watches[0].push(), { path: 'a/b.epub', force: false });
});

test('auto off on a native book: plain open, close watcher kept', async () => {
  const s = setup({ pull: PULL(9000) });
  await native(s, { syncOn: false, closeOn: true });
  assert.deepEqual(s.log, ['say Opening', 'openBook', 'watch']);
  assert.equal(s.watches[0].path, 'Achebe/Chike.mobi');
  assert.deepEqual(await s.watches[0].push(), { path: 'Achebe/Chike.mobi', force: false });
});

test('the close watcher follows sync when closeOn is not given, and carries the path even after a failed jump', async () => {
  const off = setup();
  await run(off, { syncOn: false });
  assert.equal(off.watches[0], undefined);
  const s = setup({ pull: PULL(9000), jumpOk: false });
  await run(s);
  assert.equal(s.watches[0].path, 'a/b.epub');
  assert.equal(await s.watches[0].push(), undefined);
});

// ---- the close: one readest-close call ----

function closeRig(opts = {}) {
  const { runImpl } = opts;
  const push = 'push' in opts ? opts.push : { path: 'a/b.epub', force: false };
  const calls = [];
  const client = { run: async (cmd, args = [], flags = []) => { calls.push({ cmd, args, flags }); return runImpl ? runImpl() : { push: null }; } };
  const extra = { path: 'a/b.epub', push: async () => push, opened: async () => ({ path: 'a/b.epub', at: 100, uptime: 50.5 }), note: async () => 'n' };
  return { calls, client, extra };
}

test('closeBook: one readest-close with the open and close clocks', async () => {
  const r = closeRig();
  await closeBook({ client: r.client, extra: r.extra, closed: { at: 700, uptime: 640.5 } });
  assert.equal(r.calls.length, 1);
  assert.deepEqual(r.calls[0], { cmd: 'readest-close', args: ['a/b.epub'],
    flags: ['--opened-at=100', '--opened-uptime=50.5', '--closed-at=700', '--closed-uptime=640.5'] });
});

test('closeBook: a failed jump gives --no-push, a forced push after a jump says so', async () => {
  const failed = closeRig({ push: undefined });
  await closeBook({ client: failed.client, extra: failed.extra, closed: { at: 700, uptime: 640 } });
  assert.ok(failed.calls[0].flags.includes('--no-push'));
  assert.equal(failed.calls.length, 1);
  const forced = closeRig({ push: { path: 'a/b.epub', force: true, jumpedTo: 9 } });
  await closeBook({ client: forced.client, extra: forced.extra, closed: { at: 700, uptime: 640 } });
  assert.deepEqual(forced.calls[0].flags.slice(-2), ['--force', '--jumped-to=9']);
});

test('closeBook: a jump that never settles is bounded and then pushes nothing; a failing call is swallowed', async () => {
  const r = closeRig();
  r.extra.push = () => new Promise(() => {});
  await closeBook({ client: r.client, extra: r.extra, closed: { at: 7, uptime: 1 }, jumpWaitMs: 10 });
  assert.ok(r.calls[0].flags.includes('--no-push'));
  const bad = closeRig({ runImpl: async () => { throw new Error('x'); } });
  await closeBook({ client: bad.client, extra: bad.extra, closed: { at: 7, uptime: 1 } });
  assert.equal(bad.calls.length, 1);
});

test('closeBook: not alive means no call', async () => {
  const r = closeRig();
  await closeBook({ client: r.client, extra: r.extra, closed: { at: 7, uptime: 1 }, alive: () => false });
  assert.deepEqual(r.calls, []);
});
