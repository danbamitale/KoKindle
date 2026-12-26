import test from 'node:test';
import assert from 'node:assert/strict';
import * as L from '../../extension/kokindle/ui/logic.mjs';
import { border, budget, grid, px, size, space, tile } from '../../extension/kokindle/ui/theme.mjs';

const CONTENT = budget.content;
const u = (devicePx) => px(devicePx);

test('pageLayout: per-page counts at the design budget (1618 px of content)', () => {
  assert.deepEqual(L.pageLayout('grid', CONTENT), { perPage: 10, columns: 5, rows: 2 });
  assert.equal(L.pageLayout('list', CONTENT).perPage, 10);
  assert.equal(L.pageLayout('list', CONTENT).rowHeight, size.listRow);
  assert.equal(L.pageLayout('authors', CONTENT).perPage, 11);
  assert.equal(L.pageLayout('search', CONTENT).perPage, 10);
});

test('pageLayout: exact fits and one unit short, in style units', () => {
  assert.equal(L.pageLayout('list', u(1400)).perPage, 10);
  assert.equal(L.pageLayout('list', u(1399)).perPage, 9);
  assert.equal(L.pageLayout('grid', 2 * tile.height + grid.rowGap).perPage, 10);
  assert.equal(L.pageLayout('grid', 2 * tile.height + grid.rowGap - 1).perPage, 5);
  assert.equal(L.pageLayout('grid', tile.height).perPage, 5);
  assert.equal(L.pageLayout('search', u(156 * 9)).perPage, 9);
});

test('pageLayout: never below one row, never above the design page, unmeasured uses the budget', () => {
  assert.equal(L.pageLayout('list', 1).perPage, 1);
  assert.equal(L.pageLayout('grid', 1).perPage, 5);
  assert.equal(L.pageLayout('list', 5 * CONTENT).perPage, 10);
  assert.equal(L.pageLayout('grid', 5 * CONTENT).perPage, 10);
  assert.equal(L.pageLayout('list', 0).perPage, 10);
  assert.equal(L.pageLayout('grid', undefined).perPage, 10);
  assert.throws(() => L.pageLayout('mosaic', CONTENT));
});

test('pageInfo: the last page holds the remainder', () => {
  const gridPer = L.pageLayout('grid', CONTENT).perPage;
  const info = L.pageInfo(23, 2, gridPer);
  assert.deepEqual([info.pages, info.offset, info.hasNext], [3, 20, false]);
  assert.equal(23 - info.offset, 3);
  assert.equal(L.pageInfo(23, 1, L.pageLayout('list', CONTENT).perPage).pages, 3);
});

test('pageInfo edges', () => {
  assert.deepEqual(L.pageInfo(0, 0, 15), { page: 0, pages: 1, offset: 0, hasPrev: false, hasNext: false });
  assert.equal(L.pageInfo(30, 1, 15).hasNext, false);
  assert.deepEqual(L.pageInfo(31, 5, 15), { page: 2, pages: 3, offset: 30, hasPrev: true, hasNext: false });
  assert.equal(L.pageInfo(10, -1, 15).page, 0);
});

test('parse helpers', () => {
  assert.deepEqual(L.parseAuthors('Terry Pratchett & Neil Gaiman'), ['Terry Pratchett', 'Neil Gaiman']);
  assert.deepEqual(L.parseAuthors('A; B and C'), ['A', 'B', 'C']);
  assert.equal(L.parseAuthors('  '), null);
  assert.equal(L.parseIndex('2.5'), 2.5);
  assert.equal(L.parseIndex(' '), null);
  assert.ok(Number.isNaN(L.parseIndex('x')));
  assert.equal(L.stemOf('Algebraist, The - Iain M. Banks.epub'), 'Algebraist, The - Iain M. Banks');
  assert.equal(L.stemOf('noext'), 'noext');
});

test('navReducer', () => {
  let s = L.navReducer(undefined, { type: 'tab', tab: 'folders' });
  assert.deepEqual(s, [{ name: 'folder', path: '' }]);
  s = L.navReducer(s, { type: 'push', screen: { name: 'folder', path: 'A' } });
  assert.equal(s.length, 2);
  s = L.navReducer(s, { type: 'replace', screen: { name: 'folder', path: 'B' } });
  assert.deepEqual(s.at(-1), { name: 'folder', path: 'B' });
  s = L.navReducer(s, { type: 'back' });
  assert.deepEqual(s, [{ name: 'folder', path: '' }]);
  assert.equal(L.navReducer(s, { type: 'back' }).length, 1);
  assert.deepEqual(L.navReducer(s, { type: 'tab', tab: 'series' }), [{ name: 'series' }]);
  assert.deepEqual(L.navReducer(s, { type: 'tab', tab: 'authors' }), [{ name: 'authors' }]);
  assert.deepEqual(L.navReducer(s, { type: 'tab', tab: 'recent' }), [{ name: 'recent' }]);
  assert.deepEqual(L.SCREEN_SORTS.recent, ['recent']);
});

const ids = (a) => a.map((x) => x.id);

test('actionsFor store items', () => {
  assert.deepEqual(ids(L.actionsFor({ kind: 'book', store: 1, path: 'Downloads/Items01/x.kfx' }, {})), ['series', 'authors']);
  assert.deepEqual(ids(L.actionsFor({ kind: 'store', path: 'Downloads/Items01' }, {})), []);
  assert.deepEqual(ids(L.actionsFor({ kind: 'folder', path: 'A' }, {})), ['move', 'rename']);
  assert.deepEqual(ids(L.actionsFor({ kind: 'folder', path: 'Downloads' }, {})), []);
  const book = L.actionsFor({ kind: 'book', store: 0, path: 'a.pdf' }, { scanning: false });
  assert.deepEqual(book.map((a) => [a.id, a.label, a.enabled]),
    [['move', 'Move to…', true], ['rename', 'Rename', true], ['series', 'Set series', true], ['authors', 'Set authors', true]]);
});

test('actionsFor disables writes while scanning', () => {
  assert.ok(L.actionsFor({ kind: 'book', store: 0, path: 'a.pdf' }, { scanning: true }).every((a) => a.enabled === false));
});

test('pickerFolders hides self, descendants and store', () => {
  const rows = ['', 'A', 'A/B', 'AB', 'Downloads', 'Downloads/Items01'].map((path) => ({ path }));
  assert.deepEqual(L.pickerFolders(rows, { kind: 'folder', path: 'A' }).map((r) => r.path), ['', 'AB']);
  assert.deepEqual(L.pickerFolders(rows, { kind: 'book', path: 'A/x.pdf' }).map((r) => r.path), ['', 'A', 'A/B', 'AB']);
});

test('breadcrumb and parentOf', () => {
  assert.deepEqual(L.breadcrumb('A/B'), [{ name: 'Folders', path: '' }, { name: 'A', path: 'A' }, { name: 'B', path: 'A/B' }]);
  assert.deepEqual(L.breadcrumb(''), [{ name: 'Folders', path: '' }]);
  assert.equal(L.parentOf('A/B/x.pdf'), 'A/B');
  assert.equal(L.parentOf('x.pdf'), '');
  assert.ok(L.isStorePath('Downloads/Items01/x'));
  assert.ok(!L.isStorePath('Downloadsx'));
});

test('scanSummary reports only real changes', () => {
  assert.equal(L.scanSummary({ added: 0, updated: 0, moved: 0, removed: 0, skipped: 0 }), '');
  assert.equal(L.scanSummary({ added: 3, updated: 0, moved: 1, removed: 2, skipped: 1 }),
    '3 added, 1 moved, 2 removed, 1 unreadable');
  assert.equal(L.scanSummary({ added: 0, updated: 4, moved: 0, removed: 0 }), '4 updated');
});

test('withSeriesHeaders groups author books', () => {
  const rows = [{ kind: 'book', path: 'a', series: 'Dune' }, { kind: 'book', path: 'b', series: 'Dune' },
    { kind: 'book', path: 'c', series: null }];
  assert.deepEqual(L.withSeriesHeaders(rows).map((r) => r.kind === 'header' ? `#${r.name}` : r.path),
    ['#Dune', 'a', 'b', '#Other books', 'c']);
  assert.deepEqual(L.withSeriesHeaders([]), []);
});

test('editCommand builds indexer calls', () => {
  const book = { kind: 'book', path: 'A/x.epub', filename: 'x.epub', name: 'x.epub' };
  const folder = { kind: 'folder', path: 'A/B', name: 'B' };
  assert.deepEqual(L.editCommand('rename', book, { text: ' y ' }), ['rename', ['A/x.epub', 'y']]);
  assert.deepEqual(L.editCommand('rename', folder, { text: 'C' }), ['rename-folder', ['A/B', 'C']]);
  assert.deepEqual(L.editCommand('mkdir', null, { text: 'New', folder: 'A' }), ['mkdir', ['A', 'New']]);
  assert.deepEqual(L.editCommand('series', book, { text: 'Dune', index: '2' }), ['set-series', ['A/x.epub', 'Dune', '2']]);
  assert.deepEqual(L.editCommand('series', book, { text: 'Dune', index: '' }), ['set-series', ['A/x.epub', 'Dune']]);
  assert.deepEqual(L.editCommand('series', book, { text: ' ', index: '3' }), ['set-series', ['A/x.epub', '-']]);
  assert.deepEqual(L.editCommand('authors', book, { text: 'A & B' }), ['set-authors', ['A/x.epub', '["A","B"]']]);
  assert.deepEqual(L.editCommand('authors', book, { text: '' }), ['set-authors', ['A/x.epub', '-']]);
  assert.throws(() => L.editCommand('series', book, { text: 'Dune', index: 'x' }), /Series number must be a number/);
  assert.throws(() => L.editCommand('rename', book, { text: '  ' }), /Name cannot be empty/);
});

test('moveCommand', () => {
  assert.deepEqual(L.moveCommand({ kind: 'book', path: 'A/x.pdf' }, 'B'), ['move', ['A/x.pdf', 'B']]);
  assert.deepEqual(L.moveCommand({ kind: 'folder', path: 'A' }, ''), ['move-folder', ['A', '']]);
});

test('navReducer backWith pops and patches the revealed screen', () => {
  const s = [{ name: 'folder', path: '' }, { name: 'move', item: { path: 'x' }, at: '' }, { name: 'edit', kind: 'mkdir', folder: '' }];
  assert.deepEqual(L.navReducer(s, { type: 'backWith', patch: { at: 'New' } }),
    [{ name: 'folder', path: '' }, { name: 'move', item: { path: 'x' }, at: 'New' }]);
});

test('mosaicCovers parses the covers JSON and tolerates missing or bad values', () => {
  assert.deepEqual(L.mosaicCovers({ covers: '["/a","/b"]' }), ['/a', '/b']);
  assert.deepEqual(L.mosaicCovers({ covers: '[null,"/a"]' }), ['/a']);
  assert.deepEqual(L.mosaicCovers({ covers: null }), []);
  assert.deepEqual(L.mosaicCovers({ covers: 'nope' }), []);
  assert.deepEqual(L.mosaicCovers({ covers: '["1","2","3","4","5"]' }).length, 4);
});

test('nextSort cycles through a screen sort list and recovers from unknown values', () => {
  assert.equal(L.nextSort(L.SCREEN_SORTS.seriesBooks, 'number'), 'title');
  assert.equal(L.nextSort(L.SCREEN_SORTS.series, 'count'), 'name');
  assert.equal(L.nextSort(L.SCREEN_SORTS.authors, 'bogus'), 'last');
  // D8: the author sorts match sql.mjs; a stored 'name' from before falls back to last name.
  assert.deepEqual(L.SCREEN_SORTS.authors, ['last', 'first', 'books']);
  assert.equal(L.validSort(L.SCREEN_SORTS.authors, 'name'), 'last');
  // A stored 'count' (before the books sort existed) means books.
  assert.equal(L.validSort(L.SCREEN_SORTS.authors, 'count'), 'books');
  assert.equal(L.validSort(L.SCREEN_SORTS.series, 'count'), 'count');
  assert.deepEqual(['last', 'first', 'books'].map((k) => L.SORT_LABEL[k]), ['Last name', 'First name', 'Books']);
  assert.equal(L.validSort(L.SCREEN_SORTS.authorBooks, 'bogus'), 'series');
  assert.equal(L.SORT_LABEL.series, 'Series');
});

test('page memory returns the last page per screen and 0 for unseen screens', () => {
  const m = L.createPageMemory();
  assert.equal(m.get('folder:A'), 0);
  m.set('folder:A', 3);
  m.set('folder:B', 1);
  assert.equal(m.get('folder:A'), 3);
  m.set('folder:A', 0);
  assert.equal(m.get('folder:A'), 0);
  assert.equal(m.get('folder:B'), 1);
});

test('emptyMessage distinguishes errors and indexing from a truly empty page', () => {
  const base = { loading: false, rows: [], emptyText: 'This folder is empty.', scanning: false, error: null };
  assert.equal(L.emptyMessage(base), 'This folder is empty.');
  assert.equal(L.emptyMessage({ ...base, loading: true }), null);
  assert.equal(L.emptyMessage({ ...base, rows: [{}] }), null);
  assert.equal(L.emptyMessage({ ...base, scanning: true }), 'Indexing your library…');
  assert.equal(L.emptyMessage({ ...base, error: 'Library not indexed yet' }), 'Library not indexed yet');
});

const h = (n) => ({ kind: 'header', name: n });
const b = (n) => ({ kind: 'book', path: n });

test('pageSections: headers take a row slot and never end a page', () => {
  const sections = [{ title: 'A', rows: [b(1), b(2)] }, { title: 'B', rows: [b(3)] }, { title: 'C', rows: [b(4), b(5)] }];
  assert.deepEqual(L.pageSections(sections, 3), [[h('A'), b(1), b(2)], [h('B'), b(3)], [h('C'), b(4), b(5)]]);
  // 4 slots: B's header would be last on page 1, so it moves down.
  assert.deepEqual(L.pageSections(sections, 4), [[h('A'), b(1), b(2)], [h('B'), b(3), h('C'), b(4)], [{ ...h('C (cont.)'), cont: true }, b(5)]]);
});

test('pageSections: a section split across pages repeats its header with (cont.)', () => {
  const sections = [{ title: 'Saga', rows: [b(1), b(2), b(3), b(4), b(5)] }, { title: 'Other books', rows: [b(6)] }];
  const cont = { kind: 'header', name: 'Saga (cont.)', cont: true };
  assert.deepEqual(L.pageSections(sections, 3), [
    [h('Saga'), b(1), b(2)], [cont, b(3), b(4)], [cont, b(5)], [h('Other books'), b(6)],
  ]);
});

test('pageSections: untitled sections draw no header; empty input is one empty page', () => {
  assert.deepEqual(L.pageSections([{ title: null, rows: [b(1), b(2), b(3)] }], 2), [[b(1), b(2)], [b(3)]]);
  assert.deepEqual(L.pageSections([], 3), [[]]);
  assert.deepEqual(L.pageSections([{ title: 'A', rows: [] }], 3), [[]]);
  assert.deepEqual(L.pageSections([{ title: 'A', rows: [b(1), b(2)] }], 1), [[b(1)], [b(2)]]);
});

test('sectionsOf groups flat rows by their header rows', () => {
  assert.deepEqual(L.sectionsOf([b(0), h('A'), b(1), b(2), h('B'), b(3)]),
    [{ title: null, rows: [b(0)] }, { title: 'A', rows: [b(1), b(2)] }, { title: 'B', rows: [b(3)] }]);
  assert.deepEqual(L.sectionsOf([]), []);
});

test('pageRangeLabel: first and last letter of the page', () => {
  const r = (k) => ({ sort_key: k });
  assert.equal(L.pageRangeLabel([r('Adams, D'), r('Asimov, I'), r('Hobb, R')]), 'A–H');
  assert.equal(L.pageRangeLabel([r('Baker'), r('Brown')]), 'B');
  assert.equal(L.pageRangeLabel([r('7th Son'), r('Zelazny')]), '#–Z');
  assert.equal(L.pageRangeLabel([{ author: 'Le Guin, U' }, { author: 'Martin, G' }]), 'L–M');
  assert.equal(L.pageRangeLabel([]), '');
});

test('paging: go, load, and reset', () => {
  let s = L.pagingInit(2);
  assert.deepEqual([s.page, s.shownPage, s.loading], [2, 0, true]);
  s = L.pagingReducer(s, { type: 'loaded', rows: [{ total: 30 }] });
  assert.deepEqual([s.page, s.shownPage, s.total, s.loading, s.error], [2, 2, 30, false, null]);
  s = L.pagingReducer(s, { type: 'go', page: 3 });
  assert.deepEqual([s.page, s.shownPage, s.loading], [3, 2, true]);
  assert.equal(L.pagingReducer(s, { type: 'reset' }).page, 0);
});

test('paging: a failed load keeps showing the rows on screen', () => {
  let s = L.pagingReducer(L.pagingInit(0), { type: 'loaded', rows: [{ total: 30 }] });
  s = L.pagingReducer(s, { type: 'go', page: 1 });
  s = L.pagingReducer(s, { type: 'failed', error: 'busy' });
  assert.deepEqual([s.shownPage, s.loading, s.error], [0, false, 'busy']);
});

test('paging: a remembered page past the end steps back until rows appear', () => {
  let s = L.pagingInit(4);
  s = L.pagingReducer(s, { type: 'loaded', rows: [] });
  assert.deepEqual([s.page, s.loading], [3, true]);
  s = L.pagingReducer(s, { type: 'loaded', rows: [{ total: 16 }] });
  assert.deepEqual([s.page, s.shownPage, s.loading], [3, 3, false]);
  const empty = L.pagingReducer(L.pagingInit(0), { type: 'loaded', rows: [] });
  assert.deepEqual([empty.page, empty.total, empty.loading], [0, 0, false]);
});

test('optimisticWrite applies at once and restores the old value when the write fails', async () => {
  const seen = [];
  await L.optimisticWrite((v) => seen.push(v), 'mosaic', 'list', async () => {});
  assert.deepEqual(seen, ['list']);
  seen.length = 0;
  await assert.rejects(L.optimisticWrite((v) => seen.push(v), 'mosaic', 'list', async () => { throw new Error('busy'); }));
  assert.deepEqual(seen, ['list', 'mosaic']);
});

test('launchTab: Recent when books were opened or the index is only busy, else Folders', () => {
  assert.equal(L.launchTab({ rows: [{ x: 1 }] }), 'recent');
  assert.equal(L.launchTab({ rows: [] }), 'folders');
  assert.equal(L.launchTab({ error: { code: 'busy' } }), 'recent');
  assert.equal(L.launchTab({ error: { code: 'no-index' } }), 'folders');
});

test('breadcrumb collapses the store to Folders > Kindle Store', () => {
  assert.deepEqual(L.breadcrumb('Downloads/Items01'),
    [{ name: 'Folders', path: '' }, { name: 'Kindle Store', path: 'Downloads/Items01' }]);
  assert.deepEqual(L.breadcrumb('Downloads/Items01/X').map((c) => c.name), ['Folders', 'Kindle Store', 'X']);
});

test('openMode: native books open directly, EPUB and CBZ convert first, the rest cannot open', () => {
  assert.equal(L.openMode({ kind: 'book', readable: 1, path: 'a.pdf' }), 'native');
  assert.equal(L.openMode({ kind: 'book', readable: 0, path: 'A/b c.Epub' }), 'convert');
  assert.equal(L.openMode({ kind: 'book', readable: 0, path: 'x.cbz' }), 'convert');
  assert.equal(L.openMode({ kind: 'book', readable: 0, path: 'x.djvu' }), null);
});

test('paging: going to the page already shown is a no-op; a failure keeps the requested page for retry', () => {
  let s = L.pagingReducer(L.pagingInit(0), { type: 'loaded', rows: [{ total: 30 }] });
  assert.equal(L.pagingReducer(s, { type: 'go', page: 0 }), s);
  s = L.pagingReducer(s, { type: 'go', page: 1 });
  s = L.pagingReducer(s, { type: 'failed', error: 'busy' });
  assert.deepEqual([s.page, s.shownPage, s.loading, s.error], [1, 0, false, 'busy']);
  const retry = L.pagingReducer(s, { type: 'go', page: 1 });
  assert.notEqual(retry, s);
  assert.equal(retry.loading, true);
});

test('paging: past the end steps back once, then falls to page 0', () => {
  let s = L.pagingReducer(L.pagingInit(9), { type: 'loaded', rows: [] });
  assert.equal(s.page, 8);
  s = L.pagingReducer(s, { type: 'loaded', rows: [] });
  assert.equal(s.page, 0);
});

test('optimisticWrite only rolls back the latest write', async () => {
  const seen = [];
  let latest = 1;
  const first = L.optimisticWrite((v) => seen.push(v), 'mosaic', 'list', async () => { throw new Error('busy'); }, () => latest === 1);
  latest = 2;
  await assert.rejects(first);
  assert.deepEqual(seen, ['list']);
});

// A fake client whose waitReaderPaused is answered by hand, so the loop can be stepped.
function watchRig(opts = {}) {
  const waits = [];
  const runs = [];
  const delays = [];
  const paused = [];
  const state = { alive: true, clock: 0, refresh: async () => ({ mode: 'quick', changed: 1 }) };
  const client = {
    waitReaderPaused: () => new Promise((resolve, reject) => waits.push({ resolve, reject })),
    run: async (cmd) => { runs.push(cmd); return state.refresh(); },
  };
  const watch = L.createReaderWatch({
    client, alive: () => state.alive, onPaused: async (p) => { paused.push(p); },
    settleMs: 0, retryMs: 30000, minRoundMs: 5000, now: () => state.clock,
    wait: async (ms) => { delays.push(ms); }, ...opts,
  });
  const tick = async () => { for (let i = 0; i < 50; i++) await Promise.resolve(); };
  return { watch, waits, runs, delays, paused, state, tick };
}

test('createReaderWatch: refreshes when the reader pauses, then waits again', async () => {
  const r = watchRig();
  r.watch.start();
  await r.tick();
  assert.equal(r.waits.length, 1);
  r.waits[0].resolve(true);
  await r.tick();
  assert.deepEqual(r.runs, ['refresh']);
  assert.deepEqual(r.paused, [{ changed: true, extra: undefined }]);
  assert.equal(r.waits.length, 2);  // re-armed
  r.state.refresh = async () => ({ mode: 'quick', changed: 0 });
  r.waits[1].resolve(true);
  await r.tick();
  assert.deepEqual(r.paused[1], { changed: false, extra: undefined });
  assert.equal(r.waits.length, 3);
});

test('createReaderWatch: only one watcher runs, however often start is called', async () => {
  const r = watchRig();
  r.watch.start();
  r.watch.start();
  r.watch.attach(undefined);
  await r.tick();
  assert.equal(r.waits.length, 1);
});

test('createReaderWatch: an extra gets the wall time and uptime of the pause itself, before the settle wait and refresh', async () => {
  const r = watchRig({ client: undefined });
  const order = [];
  const client = {
    waitReaderPaused: () => new Promise((resolve) => r.waits.push({ resolve })),
    uptime: async () => { order.push('uptime'); return 640.5; },
    run: async () => { order.push('refresh'); return { mode: 'quick', changed: 0 }; },
  };
  const got = [];
  const watch = L.createReaderWatch({ client, alive: () => true, onPaused: async (p) => { got.push(p); }, settleMs: 0,
    now: () => 700400, wait: async () => {} });
  watch.start();
  watch.attach({ path: 'p' });
  await r.tick();
  r.waits[0].resolve(true);
  await r.tick();
  assert.deepEqual(order, ['uptime', 'refresh']);
  assert.deepEqual(got[0].closed, { at: 700, uptime: 640.5 });
  watch.stop();
});

test('createReaderWatch: an attached extra rides the pause being waited on, once', async () => {
  const r = watchRig();
  r.watch.start();
  await r.tick();
  const extra = { push: 1 };
  r.watch.attach(extra);
  assert.equal(r.waits.length, 1);  // no second wait
  r.waits[0].resolve(true);
  await r.tick();
  assert.equal(r.paused[0].extra, extra);
  r.waits[1].resolve(true);
  await r.tick();
  assert.equal(r.paused[1].extra, undefined);
});

test('createReaderWatch: an extra attached after the pause waits for the next one', async () => {
  const r = watchRig();
  let release;
  r.state.refresh = () => new Promise((ok) => { release = () => ok({ mode: 'quick', changed: 1 }); });
  r.watch.start();
  await r.tick();
  r.waits[0].resolve(true);
  await r.tick();
  const extra = { push: 2 };
  r.watch.attach(extra);  // the refresh of the earlier reading is still running
  release();
  r.state.refresh = async () => ({ mode: 'quick', changed: 1 });
  await r.tick();
  assert.equal(r.paused[0].extra, undefined);
  r.waits[1].resolve(true);
  await r.tick();
  assert.equal(r.paused[1].extra, extra);
});

test('createReaderWatch: stops on unmount, no refresh and no re-arm', async () => {
  const r = watchRig();
  r.watch.start();
  await r.tick();
  r.state.alive = false;
  r.waits[0].resolve(true);
  await r.tick();
  assert.deepEqual(r.runs, []);
  assert.deepEqual(r.paused, []);
  assert.equal(r.waits.length, 1);
});

test('createReaderWatch: stop() ends the loop after the wait in flight', async () => {
  const r = watchRig();
  r.watch.start();
  await r.tick();
  r.watch.stop();
  r.waits[0].resolve(true);
  await r.tick();
  assert.deepEqual(r.runs, []);
  assert.equal(r.waits.length, 1);
  r.watch.start();  // a stopped watcher stays stopped
  await r.tick();
  assert.equal(r.waits.length, 1);
});

test('createReaderWatch: a wait that fails at once backs off instead of spinning, and drops the extra', async () => {
  const r = watchRig();
  r.watch.start();
  await r.tick();
  r.watch.attach({ push: 3 });
  r.waits[0].resolve(false);  // clock unchanged: the round lasted 0 ms
  await r.tick();
  assert.deepEqual(r.delays, [30000]);
  assert.deepEqual(r.runs, []);
  assert.equal(r.waits.length, 2);
  r.waits[1].resolve(true);
  await r.tick();
  assert.equal(r.paused[0].extra, undefined);
});

test('createReaderWatch: a wait that timed out after a long round re-arms at once', async () => {
  const r = watchRig();
  r.watch.start();
  await r.tick();
  r.state.clock = 3_600_000;
  r.waits[0].resolve(false);
  await r.tick();
  assert.deepEqual(r.delays, []);
  assert.equal(r.waits.length, 2);
});

test('createReaderWatch: a long round that timed out keeps the extra for the next pause', async () => {
  const r = watchRig();
  r.watch.start();
  await r.tick();
  const extra = { push: 4 };
  r.watch.attach(extra);  // a book opened near the end of the 6 h window
  r.state.clock = 3_600_000;
  r.waits[0].resolve(false);
  await r.tick();
  assert.deepEqual(r.delays, []);
  assert.equal(r.waits.length, 2);
  r.waits[1].resolve(true);
  await r.tick();
  assert.equal(r.paused[0].extra, extra);
  r.waits[2].resolve(true);
  await r.tick();
  assert.equal(r.paused[1].extra, undefined);  // delivered once
});

test('createReaderWatch: a rejected wait is a failed round; a failed refresh still reports the pause', async () => {
  const r = watchRig();
  r.watch.start();
  await r.tick();
  r.waits[0].reject(new Error('lipc'));
  await r.tick();
  assert.deepEqual(r.delays, [30000]);
  r.state.refresh = async () => { throw new Error('busy'); };
  r.waits[1].resolve(true);
  await r.tick();
  assert.deepEqual(r.paused, [{ changed: false, extra: undefined }]);
});

test('createReaderWatch: a throwing onPaused does not kill the loop', async () => {
  const r = watchRig({ onPaused: async () => { throw new Error('x'); } });
  r.watch.start();
  await r.tick();
  r.waits[0].resolve(true);
  await r.tick();
  assert.equal(r.waits.length, 2);
});

test('progressLabel', () => {
  assert.equal(L.progressLabel(1), 'Read');
  assert.equal(L.progressLabel(0.41), '41%');
  assert.equal(L.progressLabel(0), '0%');
  assert.equal(L.progressLabel(0.29), '29%');
  // Not finished never reads as 100%.
  assert.equal(L.progressLabel(0.999), '99%');
  assert.equal(L.progressLabel(1.2), 'Read');
  assert.equal(L.progressLabel(-0.1), '0%');
  assert.equal(L.progressLabel(NaN), '0%');
});

test('statusState: idle, indexing with progress, message, opening', () => {
  const base = { message: '', busy: false, scanning: false, scanDone: null, scanTotal: null, opening: null,
    idleText: '3 folders, 23 books · indexed 2 min ago' };
  assert.deepEqual(L.statusState(base), { kind: 'idle', text: '3 folders, 23 books · indexed 2 min ago' });
  assert.deepEqual(L.statusState({ ...base, scanning: true, scanDone: 140, scanTotal: 512 }),
    { kind: 'indexing', text: 'Indexing your library… 140 of 512', progress: 140 / 512 });
  assert.deepEqual(L.statusState({ ...base, scanning: true }), { kind: 'indexing', text: 'Indexing your library…' });
  assert.deepEqual(L.statusState({ ...base, message: 'Moved "All Systems Red" to Martha Wells' }),
    { kind: 'message', text: 'Moved "All Systems Red" to Martha Wells' });
  assert.deepEqual(L.statusState({ ...base, message: 'Busy indexing, try again shortly', error: true }),
    { kind: 'message', text: 'Busy indexing, try again shortly', error: true });
  assert.deepEqual(L.statusState({ ...base, opening: 'Opening Dream Count…' }), { kind: 'opening', text: 'Opening Dream Count…' });
  assert.deepEqual(L.statusState({ ...base, idleText: undefined }), { kind: 'idle', text: '' });
});

test('statusState priority: opening beats a message, a message beats indexing', () => {
  const s = { message: 'Saved', busy: false, scanning: true, scanDone: 1, scanTotal: 2, opening: 'Opening X…', idleText: '' };
  assert.equal(L.statusState(s).kind, 'opening');
  assert.deepEqual(L.statusState({ ...s, opening: null }), { kind: 'message', text: 'Saved' });
  // A sticky (busy) message is progress text: it draws as indexing, with the scan counts.
  assert.deepEqual(L.statusState({ ...s, opening: null, message: 'Checking for changes…', busy: true }),
    { kind: 'indexing', text: 'Checking for changes… 1 of 2', progress: 0.5 });
  assert.deepEqual(L.statusState({ ...s, opening: null, message: 'Checking for changes…', busy: true, scanning: false }),
    { kind: 'indexing', text: 'Checking for changes…' });
  // Progress is clamped and a zero total shows no counts.
  assert.equal(L.statusState({ ...s, opening: null, message: '', scanDone: 9, scanTotal: 0 }).text, 'Indexing your library…');
  assert.equal(L.statusState({ ...s, opening: null, message: '', scanDone: 9, scanTotal: 4 }).progress, 1);
});

test('relTime gives a short age', () => {
  const now = 1_000_000;
  assert.equal(L.relTime(now - 20, now), 'just now');
  assert.equal(L.relTime(now + 30, now), 'just now');
  assert.equal(L.relTime(now - 150, now), '2 min ago');
  assert.equal(L.relTime(now - 3 * 3600 - 100, now), '3 h ago');
  assert.equal(L.relTime(now - 30 * 3600, now), 'yesterday');
  assert.equal(L.relTime(now - 5 * 86400, now), '5 days ago');
  assert.equal(L.relTime(null, now), null);
});

test('countsText and withIndexed build idle status text', () => {
  assert.equal(L.countsText(3, 23), '3 folders, 23 books');
  assert.equal(L.countsText(1, 1), '1 folder, 1 book');
  assert.equal(L.countsText(0, 8), '8 books');
  assert.equal(L.countsText(2, 0), '2 folders');
  assert.equal(L.countsText(0, 0), 'Empty');
  assert.equal(L.plural(1, 'series', 'series'), '1 series');
  assert.equal(L.plural(2, 'author'), '2 authors');
  assert.equal(L.withIndexed('3 folders', 'indexed 2 min ago'), '3 folders · indexed 2 min ago');
  assert.equal(L.withIndexed('', 'indexed 2 min ago'), 'indexed 2 min ago');
  assert.equal(L.withIndexed('3 folders', null), '3 folders');
});

test('navReducer: back restores the page saved on the opener', () => {
  let s = L.navReducer(undefined, { type: 'tab', tab: 'folders' });
  s = L.navReducer(s, { type: 'save', patch: { page: 2 } });
  s = L.navReducer(s, { type: 'push', screen: { name: 'folder', path: 'A' } });
  assert.deepEqual(s[1], { name: 'folder', path: 'A' });
  s = L.navReducer(s, { type: 'back' });
  assert.deepEqual(s, [{ name: 'folder', path: '', page: 2 }]);
  // push can carry the opener's state itself.
  s = L.navReducer(s, { type: 'push', screen: { name: 'actions' }, save: { page: 3 } });
  s = L.navReducer(s, { type: 'back' });
  assert.equal(s[0].page, 3);
  // An unchanged save keeps the same stack, so a re-render does not loop.
  assert.equal(L.navReducer(s, { type: 'save', patch: { page: 3 } }), s);
});

test('navReducer: tapping the active tab resets it to its root', () => {
  let s = L.navReducer(undefined, { type: 'tab', tab: 'folders' });
  s = L.navReducer(s, { type: 'save', patch: { page: 4 } });
  s = L.navReducer(s, { type: 'push', screen: { name: 'folder', path: 'A' } });
  assert.deepEqual(L.navReducer(s, { type: 'tab', tab: 'folders' }), [{ name: 'folder', path: '' }]);
  assert.equal(L.tabOf(s), 'folders');
  assert.equal(L.tabOf([{ name: 'authors' }, { name: 'authorDetail' }]), 'authors');
  assert.equal(L.isDialogScreen({ name: 'edit' }), true);
  assert.equal(L.isDialogScreen({ name: 'folder' }), false);
});

test('tileMeta: NEW only when never opened; progress, read and up next', () => {
  const b = (o) => ({ kind: 'book', readable: 1, path: 'a/b.azw3', ...o });
  assert.deepEqual(L.tileMeta(b({ last_opened: null, progress: null })), { kind: 'new' });
  assert.deepEqual(L.tileMeta(b({ last_opened: null, progress: 0 })), { kind: 'new' });
  assert.deepEqual(L.tileMeta(b({ last_opened: 1700000000, progress: 0 })), { kind: 'progress', fraction: 0 });
  assert.deepEqual(L.tileMeta(b({ last_opened: 1700000000, progress: null })), { kind: 'progress', fraction: 0 });
  // Progress without an open time (reader state from before KoKindle) still counts as opened.
  assert.deepEqual(L.tileMeta(b({ last_opened: null, progress: 0.41 })), { kind: 'progress', fraction: 0.41 });
  assert.deepEqual(L.tileMeta(b({ last_opened: 1, progress: 0.995 })), { kind: 'read', fraction: 1 });
  assert.deepEqual(L.tileMeta(b({ last_opened: 1, progress: 0.2, read_state: 'finished' })), { kind: 'read', fraction: 1 });
  assert.deepEqual(L.tileMeta(b({ last_opened: null }), { upNext: 'a/b.azw3' }), { kind: 'upNext' });
  assert.deepEqual(L.tileMeta(b({ last_opened: null }), { upNext: 'other' }), { kind: 'new' });
  // Converted formats behave like native ones.
  assert.deepEqual(L.tileMeta(b({ readable: 0, path: 'a/b.epub', last_opened: null })), { kind: 'new' });
  assert.deepEqual(L.tileMeta({ kind: 'folder' }), { kind: 'none' });
  // Unsupported formats cannot open: no tag on the tile; rows say why.
  const djvu = b({ readable: 0, path: 'a/b.djvu', last_opened: null });
  assert.deepEqual(L.tileMeta(djvu), { kind: 'none' });
  assert.equal(L.supportNote(djvu), 'Needs DJVU support');
  assert.equal(L.supportNote(b({ readable: 0, path: 'a/b.epub' })), null);
  assert.equal(L.supportNote(b({})), null);
});

test('coverKind: an image only for a usable cover path', () => {
  const img = '/mnt/us/kokindle/covers/abc-1.jpg';
  assert.equal(L.coverKind({ cover: img }), 'image');
  assert.equal(L.coverKind({ cover: '/x/y.JPEG' }), 'image');
  assert.equal(L.coverKind({ cover: '/x/y.png' }), 'image');
  assert.equal(L.coverKind({ cover: null }), 'generated');
  assert.equal(L.coverKind({}), 'generated');
  assert.equal(L.coverKind({ cover: '' }), 'generated');
  assert.equal(L.coverKind({ cover: '   ' }), 'generated');
  assert.equal(L.coverKind({ cover: 42 }), 'generated');
  // Relative paths and formats the native Image cannot decode are unreadable.
  assert.equal(L.coverKind({ cover: 'covers/abc.jpg' }), 'generated');
  assert.equal(L.coverKind({ cover: '/x/y.pdf' }), 'generated');
  assert.equal(L.coverKind({ cover: '/x/thumbnail' }), 'generated');
  assert.equal(L.coverKind(null), 'generated');
});

test('seriesBadge formats the series number', () => {
  assert.equal(L.seriesBadge(2.5), '#2.5');
  assert.equal(L.seriesBadge(1), '#1');
  assert.equal(L.seriesBadge(0.5), '#0.5');
  assert.equal(L.seriesBadge('3'), '#3');
  assert.equal(L.seriesBadge(null), null);
  assert.equal(L.seriesBadge(undefined), null);
  assert.equal(L.seriesBadge(NaN), null);
});

test('tileCaption: New, Read, N% read, Up next, prefixed by the series number', () => {
  assert.equal(L.tileCaption({ kind: 'new' }), 'New');
  assert.equal(L.tileCaption({ kind: 'read', fraction: 1 }), 'Read');
  assert.equal(L.tileCaption({ kind: 'progress', fraction: 0.18 }), '18% read');
  assert.equal(L.tileCaption({ kind: 'progress', fraction: 0.999 }), '99% read');
  assert.equal(L.tileCaption({ kind: 'upNext' }), 'Up next');
  assert.equal(L.tileCaption({ kind: 'new' }, '#2.5'), '#2.5 \u00b7 New');
  assert.equal(L.tileCaption({ kind: 'upNext' }, '#2.5'), '#2.5 \u00b7 Up next');
  assert.equal(L.tileCaption({ kind: 'progress', fraction: 0.4 }, '#1'), '#1 \u00b7 40% read');
  // A book that cannot open still shows its number; otherwise nothing.
  assert.equal(L.tileCaption({ kind: 'none' }), '');
  assert.equal(L.tileCaption({ kind: 'none' }, '#3'), '#3');
});

test('rowCaption: trailing caption of a list row', () => {
  const b = (o) => ({ kind: 'book', readable: 1, path: 'a/b.azw3', ...o });
  assert.equal(L.rowCaption(b({ progress: 0.62, last_opened: 1 }), { kind: 'progress', fraction: 0.62 }), '62%');
  assert.equal(L.rowCaption(b({}), { kind: 'read', fraction: 1 }), 'Read');
  assert.equal(L.rowCaption(b({}), { kind: 'new' }), 'New');
  assert.equal(L.rowCaption(b({}), { kind: 'upNext' }), 'Up next');
  assert.equal(L.rowCaption(b({ readable: 0, path: 'a/b.djvu' }), { kind: 'none' }), 'Needs DJVU support');
  assert.equal(L.rowCaption({ kind: 'folder' }, { kind: 'none' }), '');
});

test('seriesCaption: author, book count and read count', () => {
  assert.equal(L.seriesCaption({ first_author: 'Martha Wells', count: 6, read: 2 }), 'Martha Wells \u00b7 6 books, 2 read');
  assert.equal(L.seriesCaption({ first_author: 'Brian Herbert', count: 1, read: 0 }), 'Brian Herbert \u00b7 1 book');
  assert.equal(L.seriesCaption({ first_author: 'Chinua Achebe', count: 3, read: 0 }), 'Chinua Achebe \u00b7 3 books, 0 read');
  assert.equal(L.seriesCaption({ first_author: null, count: 3, read: 1 }), '3 books, 1 read');
  // Aggregates missing (older rows): the count, and the author when there is one.
  assert.equal(L.seriesCaption({ count: 2 }), '2 books');
  assert.equal(L.seriesCaption({ first_author: 'Peter Brown', count: 2, read: null }), 'Peter Brown \u00b7 2 books');
});

test('seriesTileCaption: one line when it fits, else the author over the counts (never a line ending in a dot)', () => {
  assert.equal(L.seriesTileCaption({ first_author: 'Jussi Adler-Olsen', count: 1, read: 0 }), 'Jussi Adler-Olsen\n1 book');
  assert.equal(L.seriesTileCaption({ first_author: 'Martha Wells', count: 6, read: 2 }), 'Martha Wells\n6 books, 2 read');
  assert.equal(L.seriesTileCaption({ first_author: null, count: 6, read: 2 }), '6 books, 2 read');
  assert.equal(L.seriesTileCaption({ count: 2 }), '2 books');
  // Measured at 288 px on the emulator: 23 characters fit one line, 24 wrap.
  assert.equal(L.seriesTileCaption({ first_author: 'Martha Wells', count: 12, read: null }), 'Martha Wells \u00b7 12 books');
  assert.equal(L.seriesTileCaption({ first_author: 'Becky Chambers', count: 4, read: null }), 'Becky Chambers\n4 books');
  // An author that alone overflows a line would push the counts onto a clipped third line: left to wrap in two.
  const long = L.seriesTileCaption({ first_author: 'Thomas J. Watson Ibm Research', count: 1, read: 0 });
  assert.ok(!long.includes('\n'), long);
  for (const r of [{ first_author: 'Chinua Achebe', count: 13, read: 12 }, { first_author: 'Peter Brown', count: 2, read: 1 }]) {
    assert.ok(!/\u00b7\n/.test(L.seriesTileCaption(r)));
  }
});

test('folderMeta: counts when known, else total items (mix unknown)', () => {
  assert.equal(L.folderMeta({ kind: 'folder', child_count: 14 }), '14 items');
  assert.equal(L.folderMeta({ kind: 'folder', child_count: 1 }), '1 item');
  assert.equal(L.folderMeta({ kind: 'folder', child_count: 0 }), 'Empty');
  assert.equal(L.folderMeta({ kind: 'folder' }), 'Empty');
  assert.equal(L.folderMeta({ kind: 'folder', subfolders: 3, books: 23, items: 26 }), '3 folders, 23 books');
  assert.equal(L.folderMeta({ kind: 'folder', subfolders: 0, books: 1, items: 1 }), '1 book');
  // Books only: "14 books" (quiet 4-up SPEC §2.6), no "items".
  assert.equal(L.folderMeta({ kind: 'folder', subfolders: 0, books: 14, items: 14 }), '14 books');
  assert.equal(L.folderMeta({ kind: 'folder', subfolders: 1, books: 1, items: 2 }), '1 folder, 1 book');
  assert.equal(L.folderMeta({ kind: 'folder', subfolders: 2, books: 0, items: 2 }), '2 folders');
  assert.equal(L.folderMeta({ kind: 'store', subfolders: 0, books: 0, items: 0 }), 'Empty');
  assert.equal(L.folderItems({ child_count: 14 }), 14);
  assert.equal(L.folderItems({ items: 26, child_count: 3 }), 26);
  assert.equal(L.folderItems({}), 0);
});

test('D15: a screen reopens on its page after Back, and after a tab switch from page memory', () => {
  const memory = L.createPageMemory();
  // Folders root on page 2 (Collection saves it on the nav entry and in memory), then into folder A.
  let s = L.navReducer(undefined, { type: 'tab', tab: 'folders' });
  s = L.navReducer(s, { type: 'save', patch: { page: 2 } });
  memory.set('folder:', 2);
  s = L.navReducer(s, { type: 'push', screen: { name: 'folder', path: 'A' } });
  assert.equal(L.startPage(s[s.length - 1], memory, 'folder:A'), 0);
  s = L.navReducer(s, { type: 'save', patch: { page: 1 } });
  memory.set('folder:A', 1);
  s = L.navReducer(s, { type: 'push', screen: { name: 'actions' } });
  s = L.navReducer(s, { type: 'back' });
  assert.equal(L.startPage(s[s.length - 1], memory, 'folder:A'), 1);
  s = L.navReducer(s, { type: 'back' });
  assert.equal(L.startPage(s[s.length - 1], memory, 'folder:'), 2);
  // A tab switch starts a fresh root entry; the session memory restores its page.
  s = L.navReducer(L.navReducer(s, { type: 'tab', tab: 'series' }), { type: 'tab', tab: 'folders' });
  assert.equal(s[0].page, undefined);
  assert.equal(L.startPage(s[0], memory, 'folder:'), 2);
  // The page on the entry wins over memory, including page 0; no key and no page starts at 0.
  assert.equal(L.startPage({ name: 'folder', path: '', page: 0 }, memory, 'folder:'), 0);
  assert.equal(L.startPage({ name: 'kit' }, memory, undefined), 0);
  assert.equal(L.startPage(undefined, memory, 'folder:'), 2);
});

test('prefetch: neighbour pages are the ones either side of the shown page that exist', () => {
  assert.deepEqual(L.neighbourPages(0, 40, 18), [1]);
  assert.deepEqual(L.neighbourPages(1, 40, 18), [2, 0]);
  assert.deepEqual(L.neighbourPages(2, 40, 18), [1]);
  assert.deepEqual(L.neighbourPages(0, 18, 18), []);
  assert.deepEqual(L.neighbourPages(0, 0, 18), []);
  assert.deepEqual(L.neighbourPages(0, 5, 0), []);
});

test('prefetch: the page cache keeps only the given pages and drops answers from before a clear', () => {
  const c = L.createPageCache();
  const at = c.epoch();
  c.put('p1', [{ total: 3 }], at);
  c.put('p2', [{ total: 3 }], at);
  assert.deepEqual(c.get('p1'), [{ total: 3 }]);
  c.keep(['p2', 'p3']);
  assert.equal(c.get('p1'), undefined);
  assert.deepEqual(c.get('p2'), [{ total: 3 }]);
  c.clear();
  assert.equal(c.get('p2'), undefined);
  // A prefetch started before the clear (refreshKey bump, sort change) answers late: not stored.
  c.put('p3', [{ total: 1 }], at);
  assert.equal(c.get('p3'), undefined);
  c.put('p3', [{ total: 1 }], c.epoch());
  assert.deepEqual(c.get('p3'), [{ total: 1 }]);
});

test('paging: go with cached rows shows them at once; a same-rows refetch keeps the state', () => {
  let s = L.pagingReducer(L.pagingInit(0), { type: 'loaded', rows: [{ id: 1, total: 30 }] });
  s = L.pagingReducer(s, { type: 'go', page: 1, rows: [{ id: 2, total: 30 }] });
  assert.deepEqual([s.page, s.shownPage, s.loading, s.rows[0].id, s.total], [1, 1, false, 2, 30]);
  // The background refetch of the shown page: unchanged rows return the same state (no re-render).
  assert.equal(L.pagingReducer(s, { type: 'loaded', rows: [{ id: 2, total: 30 }] }), s);
  const changed = L.pagingReducer(s, { type: 'loaded', rows: [{ id: 3, total: 31 }] });
  assert.deepEqual([changed.rows[0].id, changed.total], [3, 31]);
  // Empty cached rows are not used: go loads as before.
  const plain = L.pagingReducer(s, { type: 'go', page: 2, rows: [] });
  assert.deepEqual([plain.page, plain.shownPage, plain.loading], [2, 1, true]);
});

// ---- Batch A: forms, picker, actions, counts, input blocking ----

test('nameProblem mirrors the indexer name rules', () => {
  assert.equal(L.nameProblem('Murderbot'), null);
  assert.equal(L.nameProblem('Dune: Part 2'), "Names can't contain :");
  for (const c of '/\\:*?"<>|') assert.equal(L.nameProblem(`a${c}b`), `Names can't contain ${c}`);
  assert.equal(L.nameProblem('a\tb'), "Names can't contain control characters");
  assert.equal(L.nameProblem('..'), "Names can't be . or ..");
  assert.equal(L.nameProblem('.hidden'), "Names can't start with a dot");
  assert.equal(L.nameProblem('x.sdr'), "Names can't end with .sdr");
  // A whole name (folder) cannot end in a dot; a book stem can, the extension follows it.
  assert.equal(L.nameProblem('Vol.'), "Names can't end with a space or a dot");
  assert.equal(L.nameProblem('Vol.', { whole: false }), null);
  assert.equal(L.nameProblem(''), 'Enter a name');
});

test('nameForm: valid and changed gate Save; an empty field shows no error', () => {
  const f = (text, o = {}) => L.nameForm({ text, initial: 'All Systems Red', whole: false, ...o });
  assert.deepEqual(f('All Systems Red'), { value: 'All Systems Red', error: null, valid: true, changed: false, canSave: false });
  assert.equal(f('  All Systems Red  ').canSave, false);
  assert.equal(f('all systems red').canSave, true);
  assert.deepEqual(f(''), { value: '', error: null, valid: false, changed: true, canSave: false });
  const bad = f('A/B');
  assert.equal(bad.error, "Names can't contain /");
  assert.equal(bad.canSave, false);
  assert.equal(L.nameForm({ text: 'New', initial: '' }).canSave, true);
});

test('nameForm: a server error applies to the text it was checked for only', () => {
  const remote = { text: 'Taken', message: '"taken" already exists in this folder' };
  const same = L.nameForm({ text: ' Taken ', initial: 'x', remote });
  assert.equal(same.error, remote.message);
  assert.equal(same.canSave, false);
  const edited = L.nameForm({ text: 'Taken2', initial: 'x', remote });
  assert.equal(edited.error, null);
  assert.equal(edited.canSave, true);
});

test('checkNameCommand: the dry run of the command editCommand would run', () => {
  const book = { kind: 'book', path: 'A/x.epub' };
  const folder = { kind: 'folder', path: 'A/B' };
  assert.deepEqual(L.checkNameCommand('rename', book, { text: ' y ' }), ['check-name', ['rename', 'A/x.epub', 'y']]);
  assert.deepEqual(L.checkNameCommand('rename', folder, { text: 'C' }), ['check-name', ['rename-folder', 'A/B', 'C']]);
  assert.deepEqual(L.checkNameCommand('mkdir', null, { text: 'N', folder: 'A' }), ['check-name', ['mkdir', 'A', 'N']]);
  assert.equal(L.checkNameCommand('series', book, { text: 'S' }), null);
});

test('folderCounts leaves the Kindle Store row out of the folder count', () => {
  assert.deepEqual(L.folderCounts({ folders: 4, stores: 1 }, 12), { folders: 3, books: 8 });
  assert.deepEqual(L.folderCounts({ folders: 0, stores: 0 }, 5), { folders: 0, books: 5 });
  assert.deepEqual(L.folderCounts({}, 0), { folders: 0, books: 0 });
  assert.deepEqual(L.folderCounts(undefined, 0), { folders: 0, books: 0 });
});

test('folder sorts: title, author, recently added, progress', () => {
  assert.deepEqual(L.SCREEN_SORTS.folder, ['title', 'author', 'added', 'progress']);
  assert.deepEqual(L.SCREEN_SORTS.folder.map((k) => L.SORT_LABEL[k]), ['Title', 'Author', 'Recently added', 'Progress']);
  assert.equal(L.validSort(L.SCREEN_SORTS.folder, 'recent'), 'title');
});

test('pressAllowed: disabled or blocked input ignores a press', () => {
  assert.equal(L.pressAllowed({}), true);
  assert.equal(L.pressAllowed({ disabled: true }), false);
  assert.equal(L.pressAllowed({ blocked: true }), false);
  assert.equal(L.inputBlocked('Opening Dream Count…'), true);
  assert.equal(L.inputBlocked(null), false);
  assert.equal(L.inputBlocked(''), false);
});

test('status messages for move, rename and create', () => {
  const book = { kind: 'book', title: 'All Systems Red', path: 'A/x.epub' };
  assert.equal(L.movedMessage(book, 'Martha Wells'), 'Moved "All Systems Red" to Martha Wells');
  assert.equal(L.movedMessage(book, ''), 'Moved "All Systems Red" to Folders');
  assert.equal(L.movedMessage({ kind: 'folder', name: 'Old', path: 'Old' }, 'A/B'), 'Moved "Old" to B');
  assert.equal(L.renamedMessage('New name'), 'Renamed to "New name"');
  assert.equal(L.createdMessage('Murderbot'), 'Created "Murderbot"');
});

test('picker: subfolder text, current row, primary button', () => {
  assert.equal(L.subfolderText(0), 'No subfolders');
  assert.equal(L.subfolderText(1), '1 subfolder');
  assert.equal(L.subfolderText(3), '3 subfolders');
  assert.equal(L.subfolderText(null), 'No subfolders');
  const book = { kind: 'book', path: 'Test Library/x.epub', title: 'X' };
  assert.deepEqual(L.pickerPrimary({ item: book, at: '' }), { label: 'Move to Folders', disabled: false });
  assert.deepEqual(L.pickerPrimary({ item: book, at: 'Test Library' }), { label: 'Move to Test Library', disabled: true });
  assert.deepEqual(L.pickerPrimary({ item: book, at: 'Test Library/Deep' }), { label: 'Move to Deep', disabled: false });
  assert.deepEqual(L.pickerPrimary({ item: null, at: 'A' }), { label: 'Use A', disabled: false });
  assert.equal(L.locationText('Test Library/Deep'), 'Folders › Test Library › Deep');
  assert.equal(L.locationText(''), 'Folders');
  assert.equal(L.pickerTitle({ title: 'X' }), 'Move “X”');
  assert.equal(L.pickerTitle(null), 'Choose location');
});

test('pickerFolders with no item shows every non-store folder', () => {
  const rows = ['A', 'Downloads', 'Downloads/Items01'].map((path) => ({ path }));
  assert.deepEqual(L.pickerFolders(rows, null).map((r) => r.path), ['A']);
});

test('formSpec: copy per form', () => {
  const book = { kind: 'book', path: 'Test Library/All Systems Red.epub', filename: 'All Systems Red.epub', title: 'All Systems Red',
    authors: 'Martha Wells' };
  const r = L.formSpec('rename', book, '');
  assert.deepEqual([r.title, r.subtitle, r.label, r.primary, r.initial, r.ext, r.whole],
    ['Rename file', 'All Systems Red · Martha Wells', 'File name', 'Save', 'All Systems Red', '.epub', false]);
  assert.equal(r.hint, 'This renames the file on the Kindle, in Folders › Test Library. The extension stays .epub.');
  const f = L.formSpec('rename', { kind: 'folder', path: 'A/B', name: 'B' }, '');
  assert.deepEqual([f.title, f.subtitle, f.label, f.initial, f.ext, f.whole], ['Rename folder', 'B', 'Folder name', 'B', null, true]);
  assert.equal(f.hint, 'This renames the folder on the Kindle, in Folders › A.');
  const m = L.formSpec('mkdir', null, 'Test Library');
  assert.deepEqual([m.title, m.subtitle, m.label, m.primary, m.initial, m.whole], ['New folder', 'In Test Library', 'Folder name', 'Create', '', true]);
  assert.equal(L.formSpec('mkdir', null, '').subtitle, 'In Folders');
  assert.equal(L.FORBIDDEN_LINE, 'Not allowed: / \\ : * ? " < > |');
});

test('actionRows: values and labels for books and folders', () => {
  const book = { kind: 'book', store: 0, path: 'Test Library/All Systems Red.epub', filename: 'All Systems Red.epub',
    series: 'The Murderbot Diaries', series_index: 1, authors: 'Martha Wells' };
  const rows = L.actionRows(book, { scanning: false });
  assert.deepEqual(rows.map((r) => [r.id, r.label, r.value, r.enabled]), [
    ['move', 'Move to…', 'Now in Folders › Test Library', true],
    ['rename', 'Rename file', 'All Systems Red.epub', true],
    ['series', 'Set series', 'The Murderbot Diaries · #1', true],
    ['authors', 'Set authors', 'Martha Wells', true],
  ]);
  const bare = L.actionRows({ kind: 'book', store: 0, path: 'a.pdf', filename: 'a.pdf' }, {});
  assert.equal(bare.find((r) => r.id === 'series').value, 'Not in a series');
  assert.equal(bare.find((r) => r.id === 'authors').value, 'No authors');
  const folder = L.actionRows({ kind: 'folder', path: 'A/B', name: 'B' }, { scanning: true });
  assert.deepEqual(folder.map((r) => [r.id, r.label, r.value, r.enabled]), [
    ['move', 'Move to…', 'Now in Folders › A', false], ['rename', 'Rename', 'B', false]]);
});

test('bookDetails: series, progress and file lines', () => {
  const b = { kind: 'book', path: 'x.epub', filename: 'x.epub', series: 'S', series_index: 2.5, progress: 0.41, last_opened: 5, readable: 1 };
  assert.deepEqual(L.bookDetails(b, false), [['Series', 'S · #2.5'], ['Progress', '41%'], ['File', 'x.epub']]);
  assert.deepEqual(L.bookDetails({ ...b, series: null, progress: 1 }, true), [['Series', 'None'], ['Progress', 'Read'], ['File', 'x.epub · converted']]);
  assert.equal(L.bookDetails({ ...b, last_opened: null, progress: 0 }, false)[1][1], 'Not started');
  assert.equal(L.bookDetails({ ...b, readable: 0, path: 'x.djvu' }, false)[1][1], '–');
});

test('navReducer: a push can save fields on the opener, backWith patches it', () => {
  let s = L.navReducer(undefined, { type: 'tab', tab: 'folders' });
  s = L.navReducer(s, { type: 'push', screen: { name: 'edit', kind: 'mkdir', folder: 'A' } });
  s = L.navReducer(s, { type: 'push', save: { text: 'Typed' }, screen: { name: 'move', choose: true, at: 'A' } });
  assert.equal(s[1].text, 'Typed');
  s = L.navReducer(s, { type: 'backWith', patch: { folder: 'B' } });
  assert.deepEqual([s.length, s[1].folder, s[1].text], [2, 'B', 'Typed']);
});

test('pageLayout picker: 130 px folder rows', () => {
  assert.equal(L.pageLayout('picker', u(1300)).perPage, 10);
  assert.equal(L.pageLayout('picker', u(1299)).perPage, 9);
  assert.equal(L.pageLayout('picker', u(1299)).rowHeight, size.moveRow);
});


// ---- Batch B: series, authors, forms ----

test('stepIndex: steps of 1, decimals kept, never below 0', () => {
  assert.equal(L.stepIndex(1, +1), 2);
  assert.equal(L.stepIndex(2.5, -1), 1.5);
  assert.equal(L.stepIndex(2.5, +1), 3.5);
  assert.equal(L.stepIndex(0.5, -1), 0);
  assert.equal(L.stepIndex(0, -1), 0);
  assert.equal(L.stepIndex(0.1, +1), 1.1);
  // Nothing typed (or not a number): + starts at 1, - stays at 0.
  assert.equal(L.stepIndex(null, +1), 1);
  assert.equal(L.stepIndex(null, -1), 0);
  assert.equal(L.stepIndex(NaN, +1), 1);
});

test('highlight: the typed part is bold, matched case- and accent-insensitively', () => {
  assert.deepEqual(L.highlight('The Murderbot Diaries', 'murder'),
    [{ t: 'The ' }, { t: 'Murder', b: true }, { t: 'bot Diaries' }]);
  assert.deepEqual(L.highlight('The Murderbot Diaries', 'The Murder'), [{ t: 'The Murder', b: true }, { t: 'bot Diaries' }]);
  assert.deepEqual(L.highlight('Émile Zola', 'emil'), [{ t: 'Émil', b: true }, { t: 'e Zola' }]);
  assert.deepEqual(L.highlight('Martha Wells', 'wells'), [{ t: 'Martha ' }, { t: 'Wells', b: true }]);
  // Folding can change lengths (ß to ss); the match maps back to the original characters.
  assert.deepEqual(L.highlight('Straße', 'ss'), [{ t: 'Stra' }, { t: 'ß', b: true }, { t: 'e' }]);
  assert.deepEqual(L.highlight('Dune', 'zzz'), [{ t: 'Dune' }]);
  assert.deepEqual(L.highlight('Dune', ''), [{ t: 'Dune' }]);
  assert.deepEqual(L.highlight('Dune', '  '), [{ t: 'Dune' }]);
  assert.deepEqual(L.highlight('', 'x'), []);
});

test('authors: string form round-trips through parseAuthors; chips stay ordered', () => {
  assert.equal(L.authorsToString(['A', 'B']), 'A & B');
  assert.equal(L.authorsToString(['A']), 'A');
  assert.equal(L.authorsToString([]), '');
  assert.deepEqual(L.parseAuthors(L.authorsToString(['Tommy Arnold', 'M. Wells'])), ['Tommy Arnold', 'M. Wells']);
  let list = L.addAuthors(['A'], 'B');
  assert.deepEqual(list, ['A', 'B']);
  // A typed "X & Y" is two authors; a name already there (any case) is not added twice; blank adds nothing.
  assert.deepEqual(L.addAuthors(list, 'C & D'), ['A', 'B', 'C', 'D']);
  assert.deepEqual(L.addAuthors(list, ' a '), ['A', 'B']);
  assert.equal(L.addAuthors(list, '  '), list);
  // A picked suggestion keeps its exact text, even when it holds "and".
  assert.deepEqual(L.addAuthors(['A'], 'Simon and Schuster', { exact: true }), ['A', 'Simon and Schuster']);
  assert.deepEqual(L.removeAuthor(['A', 'B', 'C'], 1), ['A', 'C']);
  assert.deepEqual(L.removeAuthor(['A'], 0), []);
  assert.deepEqual(L.removeAuthor(['A'], 5), ['A']);
});

test('authorsForm: valid with one author at least, changed when the list or its order differs', () => {
  const book = { authors: 'Tommy Arnold & M. Wells' };
  assert.deepEqual(L.authorsForm(['Tommy Arnold', 'M. Wells'], book), { valid: true, changed: false, canSave: false, saved: 'Tommy Arnold & M. Wells' });
  assert.equal(L.authorsForm(['M. Wells', 'Tommy Arnold'], book).canSave, true);
  assert.equal(L.authorsForm(['Tommy Arnold'], book).canSave, true);
  const none = L.authorsForm([], book);
  assert.deepEqual([none.valid, none.canSave], [false, false]);
  assert.equal(L.authorsForm(['X'], { authors: null }).canSave, true);
  assert.equal(L.authorsForm([], { authors: null }).changed, false);
});

test('authorsCommand sends the chips as a JSON list, so a name with "and" survives', () => {
  assert.deepEqual(L.authorsCommand({ path: 'a/b.epub' }, ['A', 'Simon and Schuster']), ['set-authors', ['a/b.epub', '["A","Simon and Schuster"]']]);
  assert.throws(() => L.authorsCommand({ path: 'a' }, []));
});

test('seriesForm: valid when the number parses, changed when the series or number differs', () => {
  const book = { series: 'Murderbot', series_index: 1 };
  const f = (text, index, item = book) => L.seriesForm({ text, index, item });
  assert.deepEqual(f('Murderbot', '1'), { valid: true, changed: false, canSave: false, error: null });
  assert.equal(f('Murderbot', '2').canSave, true);
  assert.equal(f('Murderbot', '2.5').canSave, true);
  assert.equal(f('Murderbot ', '1').changed, false);
  assert.equal(f('Other', '1').canSave, true);
  // Clearing the series is a change; an empty book with an empty field is not.
  assert.equal(f('', '', book).canSave, true);
  assert.equal(f('', '', { series: null, series_index: null }).canSave, false);
  // The number is ignored once the series is cleared.
  assert.equal(f('', '7', { series: null, series_index: null }).changed, false);
  const bad = f('Murderbot', '1.2.3');
  assert.deepEqual([bad.valid, bad.canSave, bad.error], [false, false, 'Series number must be a number']);
  assert.equal(f('Murderbot', '1.0').changed, false);
  assert.equal(f('New', '', { series: null, series_index: null }).canSave, true);
});

test('pickSeries: an existing series pre-fills its next free number; a new one leaves the number alone', () => {
  assert.deepEqual(L.pickSeries({ kind: 'item', series: 'Murderbot', next_free: 5 }, '2'), { text: 'Murderbot', index: '5' });
  assert.deepEqual(L.pickSeries({ kind: 'new', text: 'Fresh' }, '2'), { text: 'Fresh', index: '2' });
});

test('suggestion rows: meta, the New row, and no New row for an exact match', () => {
  const rows = [{ series: 'Murderbot', count: 6, next_free: 5 }, { series: 'The Murder Club', count: 1, next_free: 2 }];
  assert.deepEqual(L.seriesSuggestRows(rows, 'murder'), [
    { kind: 'item', key: 'Murderbot', series: 'Murderbot', text: 'Murderbot', meta: '6 books \u00b7 next free #5', next_free: 5 },
    { kind: 'item', key: 'The Murder Club', series: 'The Murder Club', text: 'The Murder Club', meta: '1 book \u00b7 next free #2', next_free: 2 },
    { kind: 'new', key: '\u0000new', text: 'murder', label: 'New series \u201cmurder\u201d' },
  ]);
  assert.equal(L.seriesSuggestRows(rows, 'MURDERBOT').some((r) => r.kind === 'new'), false);
  assert.deepEqual(L.seriesSuggestRows([], ' x '), [{ kind: 'new', key: '\u0000new', text: 'x', label: 'New series \u201cx\u201d' }]);
  assert.deepEqual(L.seriesSuggestRows([], '  '), []);
  const a = [{ author: 'Martha Wells', count: 6 }, { author: 'Mark Twain', count: 1 }];
  assert.deepEqual(L.authorSuggestRows(a, 'mar', ['Mark Twain']), [
    { kind: 'item', key: 'Martha Wells', text: 'Martha Wells', meta: '6 books' },
    { kind: 'new', key: '\u0000new', text: 'mar', label: 'New author \u201cmar\u201d' },
  ]);
  // Already a chip (any case) or an exact match: no duplicate to add.
  assert.deepEqual(L.authorSuggestRows(a.slice(0, 1), 'martha wells', ['martha wells']), []);
  assert.equal(L.authorSuggestRows(a, 'Martha Wells', []).some((r) => r.kind === 'new'), false);
});

test('seriesSummary and authorSummary count from the books', () => {
  const book = (n, series, extra = {}) => ({ kind: 'book', path: `p${n}`, title: `T${n}`, authors: 'Martha Wells & Bo', series, series_index: n, read_state: null, progress: null, ...extra });
  const rows = [book(1, 'MB', { read_state: 'finished' }), book(2, 'MB', { progress: 0.18 }), book(0.5, 'MB', { progress: 1 }), book(3, 'MB')];
  assert.equal(L.seriesSummary(rows), 'Martha Wells \u00b7 4 books \u00b7 2 read');
  assert.equal(L.seriesSummary([book(1, 'MB')]), 'Martha Wells \u00b7 1 book \u00b7 0 read');
  assert.equal(L.seriesSummary([]), '');
  // First author of the first book in number order; a book without a number comes last.
  const x = [book(null, 'MB', { authors: 'Zed' }), book(2, 'MB', { authors: 'Amy' }), book(1, 'MB', { authors: null })];
  assert.equal(L.seriesSummary(x), 'Amy \u00b7 3 books \u00b7 0 read');
  const a = [book(1, 'MB', { read_state: 'finished' }), book(2, 'MB'), book(1, 'Other'), { ...book(1, null), series_index: null }, book(9, null)];
  assert.equal(L.authorSummary(a), '5 books \u00b7 2 series \u00b7 1 read');
  assert.equal(L.authorSummary([book(1, null)]), '1 book \u00b7 0 read');
  assert.equal(L.authorSummary([]), '');
});

test('authorCaption: books and series', () => {
  assert.equal(L.authorCaption({ count: 5, series_count: 1 }), '5 books \u00b7 1 series');
  assert.equal(L.authorCaption({ count: 1, series_count: 0 }), '1 book');
  assert.equal(L.authorCaption({ count: 2 }), '2 books');
  assert.equal(L.authorCaption({ count: 3, series_count: 2 }), '3 books \u00b7 2 series');
});

test('dirLine: a book folder as a path of names', () => {
  assert.equal(L.dirLine('Test Library/Martha Wells'), 'Test Library \u203a Martha Wells');
  assert.equal(L.dirLine(''), 'Folders');
  assert.equal(L.dirLine(null), 'Folders');
  assert.equal(L.dirLine('Downloads/Items01'), 'Kindle Store');
  assert.equal(L.dirLine('Downloads/Items01/X'), 'Kindle Store \u203a X');
});

test('tileMeta: up next replaces New only; a book in progress keeps its progress', () => {
  const bk = (o) => ({ kind: 'book', readable: 1, path: 'a/b.azw3', ...o });
  assert.deepEqual(L.tileMeta(bk({ last_opened: null, up_next: 1 })), { kind: 'upNext' });
  assert.deepEqual(L.tileMeta(bk({ last_opened: null, up_next: 0 })), { kind: 'new' });
  assert.deepEqual(L.tileMeta(bk({ last_opened: 5, progress: 0.18, up_next: 1 })), { kind: 'progress', fraction: 0.18 });
  assert.deepEqual(L.tileMeta(bk({ last_opened: 5, progress: 0.18 }), { upNext: 'a/b.azw3' }), { kind: 'progress', fraction: 0.18 });
  assert.deepEqual(L.tileMeta(bk({ progress: 1, up_next: 1 })), { kind: 'read', fraction: 1 });
  assert.equal(L.tileCaption(L.tileMeta(bk({ last_opened: null, up_next: 1 })), '#2.5'), '#2.5 \u00b7 Up next');
});

test('withSeriesHeaders: series headers link and count, Other books does not', () => {
  const bk = (path, series, extra = {}) => ({ kind: 'book', path, series, read_state: null, progress: null, ...extra });
  const out = L.withSeriesHeaders([bk('a', 'Dune', { read_state: 'finished' }), bk('b', 'Dune'), bk('c', null), bk('d', null)]);
  assert.deepEqual(out.filter((r) => r.kind === 'header'), [
    { kind: 'header', name: 'Dune', series: 'Dune', count: '2 books \u00b7 1 read' },
    { kind: 'header', name: 'Other books', series: null, count: '2 books' },
  ]);
});

test('pageRangeLabel folds accented initials', () => {
  assert.equal(L.pageRangeLabel([{ sort_key: 'Émile Zola' }, { sort_key: 'Zed' }]), 'E–Z');
  assert.equal(L.pageRangeLabel([{ sort_key: 'Åsa' }]), 'A');
  assert.equal(L.pageRangeLabel([{ sort_key: 'Ørsted' }, { sort_key: 'Ósa' }]), 'O');
});

const ah = (n, cont) => ({ kind: 'header', name: n, letter: true, ...(cont ? { cont: true } : null) });
const au = (n) => ({ kind: 'author', author: n });

test('letterPages: the page holding each letter header (D9, counting headers as row slots)', () => {
  const sections = [{ title: 'A', rows: [au(1), au(2), au(3)] }, { title: 'B', rows: [au(4)] }, { title: 'C', rows: [au(5), au(6)] }];
  const pages = L.pageSections(sections, 4);
  // A + 3 rows fill page 0; B and C share page 1 (header, row, header, row) and C continues on page 2.
  assert.deepEqual(L.letterPages(pages), { A: 0, B: 1, C: 1 });
  assert.deepEqual(L.letterPages([[]]), {});
  assert.deepEqual(L.letterPages([[ah('A (cont.)', true), au(1)], [ah('B'), au(2)]]), { B: 1 });
});

test('pageFirstLetter: the letter the page opens on, also for a continued header', () => {
  assert.equal(L.pageFirstLetter([ah('B'), au(1)]), 'B');
  assert.equal(L.pageFirstLetter([ah('C (cont.)', true), au(1)]), 'C');
  assert.equal(L.pageFirstLetter([au(1)]), null);
  assert.equal(L.pageFirstLetter([]), null);
});

test('railCells: 13 two-letter cells; empty pairs are disabled; a tap goes to the first letter that has authors', () => {
  const cells = L.railCells({ A: 0, B: 0, D: 1, H: 2, W: 3 }, 'D');
  assert.equal(cells.length, 13);
  assert.deepEqual(cells.map((c) => c.label).slice(0, 4), ['A\u2013B', 'C\u2013D', 'E\u2013F', 'G\u2013H']);
  assert.equal(cells[12].label, 'Y\u2013Z');
  assert.deepEqual(cells[0], { label: 'A\u2013B', letters: ['A', 'B'], page: 0, disabled: false, current: false });
  assert.deepEqual([cells[1].page, cells[1].current], [1, true]);
  assert.deepEqual([cells[2].page, cells[2].disabled], [null, true]);
  assert.deepEqual([cells[3].page, cells[3].disabled], [2, false]);
  assert.deepEqual([cells[11].page, cells[11].disabled], [3, false]);
  assert.deepEqual([cells[12].page, cells[12].disabled], [null, true]);
  // The tap lands on the first letter of the pair that has authors.
  assert.equal(L.railCells({ E: 2, F: 4 }, null)[2].page, 2);
  assert.equal(L.railCells({ F: 4 }, null)[2].page, 4);
  assert.equal(cells.filter((c) => c.current).length, 1);
  // # (digits, symbols) share the first cell; no current when the page has no letter.
  assert.equal(L.railCells({ '#': 0, A: 0 }, '#')[0].current, true);
  assert.equal(L.railCells({}, null).some((c) => c.current), false);
});

test('pageRows: the cover grid pages by whole rows; a header needs room for one row', () => {
  // Row = 10 units, header = 2, capacity 25: header + 2 rows (22) fits, header + 3 rows does not.
  const cap = { header: 2, row: 10, columns: 4 };
  const books = (n, from = 0) => Array.from({ length: n }, (_, i) => b(from + i));
  const pages = L.pageRows([{ title: 'Saga', rows: books(6) }, { title: 'Other books', rows: books(2, 6) }], 25, cap);
  assert.deepEqual(pages.map((p) => p.map((r) => (r.kind === 'header' ? r.name : r.path))),
    [['Saga', 0, 1, 2, 3, 4, 5], ['Other books', 6, 7]]);
  // Continued section: header repeated.
  const long = L.pageRows([{ title: 'Saga', rows: books(10) }], 25, cap);
  assert.deepEqual(long.map((p) => p.map((r) => (r.kind === 'header' ? r.name : r.path))),
    [['Saga', 0, 1, 2, 3, 4, 5, 6, 7], ['Saga (cont.)', 8, 9]]);
  assert.equal(long[1][0].cont, true);
  // Untitled: just rows of 4, two to a page when the room is 2 rows.
  const flat = L.pageRows([{ title: null, rows: books(9) }], 25, cap);
  assert.deepEqual(flat.map((p) => p.length), [8, 1]);
  assert.deepEqual(L.pageRows([], 25, cap), [[]]);
  // No room for a header and a row: headers dropped.
  assert.deepEqual(L.pageRows([{ title: 'S', rows: books(4) }], 11, cap), [books(4)]);
});

test('nextPageHint: names the section the next page opens with, and its book count there', () => {
  const pages = [[h('Saga'), b(1), b(2)], [h('Other books'), b(3), b(4)], [{ ...h('Other books (cont.)'), cont: true }, b(5)]];
  assert.equal(L.nextPageHint(pages, 0), 'Next page: Other books (2)');
  assert.equal(L.nextPageHint(pages, 1), 'Next page: Other books (1)');
  assert.equal(L.nextPageHint(pages, 2), null);
  assert.equal(L.nextPageHint([[b(1)], [b(2)]], 0), null);
});

test('series and author detail sorts', () => {
  assert.deepEqual(L.SCREEN_SORTS.seriesBooks, ['number', 'title']);
  assert.deepEqual(L.SCREEN_SORTS.authorBooks, ['series', 'title']);
  assert.equal(L.SORT_LABEL.number, 'Number');
  // Stored sorts from before: series (numbered) and anything else fall back to the first.
  assert.equal(L.validSort(L.SCREEN_SORTS.seriesBooks, 'series'), 'number');
  assert.equal(L.validSort(L.SCREEN_SORTS.seriesBooks, 'recent'), 'number');
  assert.equal(L.validSort(L.SCREEN_SORTS.authorBooks, 'added'), 'series');
});

test('formSubtitle: title and author for Set series, title and series number for Set authors', () => {
  const item = { title: 'Compulsory', authors: 'Martha Wells', series: 'The Murderbot Diaries', series_index: 0.5, filename: 'c.epub' };
  assert.equal(L.formSubtitle('series', item), 'Compulsory · Martha Wells');
  assert.equal(L.formSubtitle('authors', item), 'Compulsory · The Murderbot Diaries #0.5');
  assert.equal(L.formSubtitle('authors', { ...item, series_index: null }), 'Compulsory · The Murderbot Diaries');
  assert.equal(L.formSubtitle('authors', { ...item, series: null }), 'Compulsory');
  assert.equal(L.formSubtitle('series', { filename: 'c.epub', title: '', authors: null }), 'c');
});

test('stepperPad: left padding that centres the number text in the 192 px inner box (the input cannot centre itself)', () => {
  assert.equal(L.stepperPad(''), 96);
  assert.ok(L.stepperPad('4') < L.stepperPad(''));
  assert.ok(L.stepperPad('12') < L.stepperPad('1'));
  assert.ok(L.stepperPad('2.5') > L.stepperPad('2.55'));
  assert.equal(L.stepperPad('1'.repeat(40)), 0);
});


// Authors list: pages cut in SQL, planned from the per-letter run counts.
const runs = (...pairs) => pairs.map(([letter, n]) => ({ title: letter, n, head: { letter: true } }));

test('planPages: letter counts -> SQL spans per page, headers counted as row slots (the pageSections arithmetic)', () => {
  // A has 3 authors, B 1, C 2; 4 slots a page: [A hdr + 3 rows], [B hdr + 1 row + C hdr + 1 row], [C (cont.) + 1 row].
  const plan = L.planPages(runs(['A', 3], ['B', 1], ['C', 2]), 4);
  assert.deepEqual(plan.map((p) => [p.offset, p.count]), [[0, 3], [3, 2], [5, 1]]);
  assert.deepEqual(plan[1].items.map((r) => (r.kind === 'header' ? r.name : r)), ['B', 3, 'C', 4]);
  assert.deepEqual(plan[2].items.map((r) => (r.kind === 'header' ? `${r.name}|${r.cont}` : r)), ['C (cont.)|true', 5]);
  assert.equal(plan[0].items[0].letter, true);
  // Same pages as pageSections on real rows: every page's slots stay within perPage.
  for (const per of [2, 3, 4, 5, 11]) {
    const p = L.planPages(runs(['A', 7], ['B', 2], ['D', 9]), per);
    assert.ok(p.every((pg) => pg.items.length <= per || per < 2), `perPage ${per}`);
    assert.equal(p.reduce((n, pg) => n + pg.count, 0), 18);
    assert.deepEqual(p.map((pg) => pg.offset), p.reduce((acc, pg, i) => [...acc, i ? acc[i - 1] + p[i - 1].count : 0], []));
  }
  assert.deepEqual(L.planPages([], 11), [{ offset: 0, count: 0, items: [] }]);
});

test('plan -> letter pages (D9) and rail: a letter jumps to the page holding its first header', () => {
  const plan = L.planPages(runs(['A', 3], ['B', 1], ['C', 2], ['E', 1]), 4);
  const pages = plan.map((p) => p.items);
  assert.deepEqual(L.letterPages(pages), { A: 0, B: 1, C: 1, E: 2 });
  assert.equal(L.pageFirstLetter(pages[2]), 'C');
  const cells = L.railCells(L.letterPages(pages), L.pageFirstLetter(pages[2]));
  assert.deepEqual([cells[0].page, cells[1].page, cells[2].page, cells[1].current], [0, 1, 2, true]);
  // The same letter in two runs: the first run's page.
  const again = L.planPages(runs(['E', 2], ['Z', 1], ['E', 1]), 3).map((p) => p.items);
  assert.equal(L.letterPages(again).E, 0);
});

test('withPlanHeaders puts a page of rows between the planned headers', () => {
  const plan = L.planPages(runs(['A', 2], ['B', 3]), 4);
  const rows = [{ author: 'b1' }, { author: 'b2' }];
  const out = L.withPlanHeaders(rows, plan[1].items);
  assert.deepEqual(out.map((r) => (r.kind === 'header' ? r.name : r.author)), ['B', 'b1', 'b2']);
  assert.deepEqual(L.withPlanHeaders([], []), []);
  // Fewer rows than planned (the list changed): the headers that have no rows are dropped.
  assert.deepEqual(L.withPlanHeaders(rows.slice(0, 1), plan[1].items).filter((r) => r.kind !== 'header').length, 1);
});

// ---- Batch C: Recent, Search results, Go to page, swipe ----

const at = (y, mo, d, h, mi) => new Date(y, mo, d, h, mi).getTime() / 1000;

test('openedLabel: today with the time, yesterday, an older day as a short date', () => {
  const now = at(2026, 10, 25, 14, 30);
  assert.equal(L.openedLabel(at(2026, 10, 25, 1, 58), now), 'Opened today, 01:58');
  assert.equal(L.openedLabel(at(2026, 10, 25, 14, 30), now), 'Opened today, 14:30');
  assert.equal(L.openedLabel(at(2026, 10, 24, 23, 59), now), 'Opened yesterday');
  assert.equal(L.openedLabel(at(2026, 10, 23, 23, 59), now), 'Opened 23 Nov');
  assert.equal(L.openedLabel(at(2025, 11, 31, 9, 0), now), 'Opened 31 Dec 2025');
  // A clock moved back: a time later today still reads as today; null reads as nothing.
  assert.equal(L.openedLabel(at(2026, 10, 25, 20, 0), now), 'Opened today, 20:00');
  assert.equal(L.openedLabel(null, now), '');
});

test('openedLabel: yesterday counts calendar days, not 24 hours', () => {
  const now = at(2026, 10, 25, 0, 10);
  assert.equal(L.openedLabel(at(2026, 10, 24, 23, 50), now), 'Opened yesterday');
  assert.equal(L.openedLabel(at(2026, 2, 1, 12, 0), at(2026, 2, 2, 8, 0)), 'Opened yesterday');
});

test('keypad: digits append, back removes, a leading zero is ignored', () => {
  let s = { text: '' };
  s = L.keypad(s, '1', 12);
  s = L.keypad(s, '2', 12);
  assert.equal(s.text, '12');
  s = L.keypad(s, 'back', 12);
  assert.equal(s.text, '1');
  s = L.keypad(s, 'back', 12);
  s = L.keypad(s, 'back', 12);
  assert.equal(s.text, '');
  assert.equal(L.keypad({ text: '' }, '0', 12).text, '');
  assert.equal(L.keypad({ text: '1' }, '0', 12).text, '10');
});

test('keypad: Go is off for an empty value, 0 and anything above max', () => {
  assert.equal(L.keypad({ text: '' }, 'back', 12).canGo, false);
  assert.equal(L.keypad({ text: '1' }, '3', 12).canGo, false);
  assert.equal(L.keypad({ text: '1' }, '2', 12).canGo, true);
  assert.equal(L.keypad({ text: '' }, '7', 12).canGo, true);
  assert.equal(L.keypad({ text: '' }, '0', 12).canGo, false);
  assert.equal(L.keypad({ text: '12' }, '9', 12).text, '129');
  assert.equal(L.keypad({ text: '12' }, '9', 12).canGo, false);
  assert.equal(L.keypad({ text: '129' }, 'back', 12).canGo, true);
});

test('keypad: First and Last set the value, the length is capped, unknown keys change nothing', () => {
  assert.deepEqual(L.keypad({ text: '5' }, 'first', 12), { text: '1', canGo: true });
  assert.deepEqual(L.keypad({ text: '5' }, 'last', 12), { text: '12', canGo: true });
  assert.equal(L.keypad({ text: '123456' }, '7', 9999999).text, '123456');
  assert.equal(L.keypad({ text: '4' }, 'x', 12).text, '4');
  assert.equal(L.keypad({ text: '4' }, 'x', 12).canGo, true);
});

test('keypadPage turns the typed value into a page index', () => {
  assert.equal(L.keypadPage('7', 12), 6);
  assert.equal(L.keypadPage('13', 12), null);
  assert.equal(L.keypadPage('', 12), null);
});

test('swipePage: velocity sign picks Next or Previous, clamped to the pages', () => {
  assert.equal(L.swipePage(0.5567, 2, 5), 3);
  assert.equal(L.swipePage(-0.5567, 2, 5), 1);
  assert.equal(L.swipePage(0.5567, 4, 5), 4);
  assert.equal(L.swipePage(-0.5567, 0, 5), 0);
  assert.equal(L.swipePage(0, 2, 5), 2);
  assert.equal(L.swipePage(undefined, 2, 5), 2);
  assert.equal(L.swipePage(NaN, 2, 5), 2);
  assert.equal(L.swipePage(3, 0, 1), 0);
  assert.equal(L.swipeVelocity({ nativeEvent: { velocity: { x: 0.5, y: 0 } } }), 0.5);
  assert.equal(L.swipeVelocity({}), 0);
});

test('swipe hint: shown until seen and only where there is a page to turn; a swipe, Got it or a tap marks it seen', () => {
  assert.equal(L.showHint(false, 3), true);
  assert.equal(L.showHint(false, 1), false);
  assert.equal(L.showHint(true, 3), false);
  assert.equal(L.hintSeen(false, 'swipe'), true);
  assert.equal(L.hintSeen(false, 'gotIt'), true);
  assert.equal(L.hintSeen(false, 'tap'), true);
  assert.equal(L.hintSeen(false, 'other'), false);
  assert.equal(L.hintSeen(true, 'other'), true);
});

test('search result lines: count, empty text, subtitle with the series number', () => {
  assert.equal(L.resultsLabel(1), '1 result');
  assert.equal(L.resultsLabel(6), '6 results');
  assert.equal(L.noResults('wells'), 'No results for "wells"');
  assert.equal(L.searchSubtitle({ authors: 'Wells, Martha', series: 'Murderbot', series_index: 2.5 }), 'Wells, Martha · Murderbot #2.5');
  assert.equal(L.searchSubtitle({ authors: 'Wells, Martha', series: 'Murderbot', series_index: null }), 'Wells, Martha · Murderbot');
  assert.equal(L.searchSubtitle({ authors: 'A', series: null }), 'A');
  assert.equal(L.searchSubtitle({}), '');
});

test('searchScope: folder and series searches can widen to the whole library; the root and list searches cannot', () => {
  assert.deepEqual(L.searchScopeRow({ scope: 'folder', folder: 'Test Library/Martha Wells' }), { local: 'In Martha Wells', canWiden: true });
  assert.deepEqual(L.searchScopeRow({ scope: 'folder', folder: '' }), { local: 'In Folders', canWiden: false });
  assert.deepEqual(L.searchScopeRow({ scope: 'seriesBooks', series: 'Murderbot' }), { local: 'In Murderbot', canWiden: true });
  assert.deepEqual(L.searchScopeRow({ scope: 'series' }), { local: null, canWiden: false });
  assert.deepEqual(L.searchScopeRow({ scope: 'authors' }), { local: null, canWiden: false });
  assert.deepEqual(L.searchScopeRow({ scope: 'folder', folder: 'A', whole: true }), { local: 'In A', canWiden: true });
});

test('goToContext: scope, page count and the current page', () => {
  assert.equal(L.goToContext('Test Library', 12, 2), 'Test Library · 12 pages · now on 3');
  assert.equal(L.goToContext('', 2, 0), '2 pages · now on 1');
});

// ---- Batch C fix round ----

const HINT = size.hint + border.rule;

test('layoutHeight reserves the swipe hint: page size is the same with the hint drawn or not', () => {
  for (const kind of ['grid', 'list', 'search', 'authors']) {
    const hidden = CONTENT;
    const shown = CONTENT - HINT;
    assert.equal(L.layoutHeight(shown, true), L.layoutHeight(hidden, false), kind);
    assert.deepEqual(L.pageLayout(kind, L.layoutHeight(shown, true)), L.pageLayout(kind, L.layoutHeight(hidden, false)), kind);
  }
  assert.equal(L.layoutHeight(0, true), 0);
  assert.equal(L.layoutHeight(0, false), 0);
  assert.equal(L.layoutHeight(HINT / 2, false), 1);
});

test('first swipe with the hint showing: the target page and its offset do not move when the hint goes', () => {
  const perPage = (hint) => L.pageLayout('search', L.layoutHeight(hint ? CONTENT - HINT : CONTENT, hint)).perPage;
  const total = 31;
  const before = perPage(true);
  const next = L.swipePage(0.5567, 1, L.pageInfo(total, 1, before).pages);
  // The hint is dismissed by that swipe: the box grows, perPage must not change, so the page shown is the one swiped to.
  const after = perPage(false);
  assert.equal(after, before);
  assert.equal(L.pageInfo(total, next, after).offset, next * before);
  assert.equal(L.pageInfo(total, next, after).page, next);
});

test('recentLeadHeight: the hero block and section row take a fixed height, so the area is the same before and after the hero loads', () => {
  const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);
  near(L.recentLeadHeight(true), space.recentTop + size.recentBlock + space.recentSectionTop + size.recentSectionRow + space.recentSectionPad + border.rule);
  near(L.recentLeadHeight(false), space.recentTop + size.recentBlock);
  // One cover row of five (list: the rows that fit) in the area left under the tab bar, lead, grid gap and bottom block.
  const area = px(2112 - 103 - 211) - L.recentLeadHeight(true) - space.recentGridTop;
  assert.equal(L.pageLayout('grid', L.layoutHeight(area, true)).perPage, 5);
  assert.equal(L.pageLayout('list', L.layoutHeight(area, true)).perPage, 8);
});

test('Recent back on page 3: the saved page opens and survives the first load when the page size is right', () => {
  const screen = { name: 'recent', page: 2 };
  const memory = L.createPageMemory();
  assert.equal(L.startPage(screen, memory, 'recent'), 2);
  // 11 others (the hero is skipped): 5 + 5 + 1.
  let s = L.pagingInit(L.startPage(screen, memory, 'recent'));
  s = L.pagingReducer(s, { type: 'loaded', rows: [{ total: 11 }] });
  assert.equal(s.page, 2);
  assert.equal(s.shownPage, 2);
  assert.equal(L.pageInfo(s.total, s.shownPage, 5).pages, 3);
  // Why the size matters: the same page asked at size 10 is offset 20, past the end, and backs off.
  let wrong = L.pagingReducer(L.pagingInit(2), { type: 'loaded', rows: [] });
  assert.equal(wrong.page, 1);
});

test('searchCount: 0 results once loaded and empty, nothing while loading', () => {
  assert.equal(L.searchCount(null, true), null);
  assert.equal(L.searchCount(null, false), '0 results');
  assert.equal(L.searchCount(1, false), '1 result');
  assert.equal(L.searchCount(6, false), '6 results');
});

test('launchAction: first scan when never scanned, else a refresh at most once a minute', () => {
  assert.equal(L.launchAction(null, null, 1000), 'first-scan');
  assert.equal(L.launchAction(500, null, 1000), 'refresh');
  assert.equal(L.launchAction(500, 1000 - 59, 1000), 'none');
  assert.equal(L.launchAction(500, 1000 - 60, 1000), 'refresh');
  assert.equal(L.launchAction(500, 2000, 1000), 'refresh'); // clock went back
});

test('refreshSummary: report only real changes from a refresh', () => {
  assert.equal(L.refreshSummary({ mode: 'asleep', state: 'screenSaver' }), '');
  assert.equal(L.refreshSummary({ mode: 'quick', changed: 3 }), '');
  assert.equal(L.refreshSummary({ mode: 'scan', added: 2, updated: 0, moved: 0, removed: 1, skipped: 0, total: 9 }), '2 added, 1 removed');
});

test('refreshChanged: redraw after a scan with changes or a quick refresh that changed rows', () => {
  assert.equal(L.refreshChanged({ mode: 'quick', changed: 0 }), false);
  assert.equal(L.refreshChanged({ mode: 'quick', changed: 2 }), true);
  assert.equal(L.refreshChanged({ mode: 'scan', added: 0, updated: 0, moved: 0, removed: 0, skipped: 0 }), false);
  assert.equal(L.refreshChanged({ mode: 'scan', added: 0, updated: 1, moved: 0, removed: 0, skipped: 0 }), true);
  assert.equal(L.refreshChanged({ mode: 'asleep' }), false);
});

test('syncDecision: none when there is nothing to act on', () => {
  const remote = (o) => ({ device: 'KOReader', percentage: 0.5, same: false, offset: 5000, approx: false, ...o });
  const local = { offset: 5000, percentage: 0.5 };
  assert.equal(L.syncDecision(null), 'none');
  assert.equal(L.syncDecision({ enabled: false }), 'none');
  assert.equal(L.syncDecision({ mode: 'asleep' }), 'none');
  assert.equal(L.syncDecision({ enabled: true, skipped: 'not-epub' }), 'none');
  assert.equal(L.syncDecision({ enabled: true, remote: null, local }), 'none');
  assert.equal(L.syncDecision({ enabled: true, remote: remote({ same: true, offset: 99999 }), local }), 'none');
  assert.equal(L.syncDecision({ enabled: true, remote: remote({ offset: null }), local }), 'none');
});

test('syncDecision: ahead past a screen jumps, behind asks, within a screen is none', () => {
  const remote = (offset, more) => ({ device: 'KOReader', percentage: 0.5, same: false, offset, approx: false, ...more });
  const pull = (r, offset) => ({ enabled: true, remote: r, local: { offset, percentage: 0.1 } });
  assert.equal(L.syncDecision(pull(remote(10000), 5000)), 'jump');
  assert.equal(L.syncDecision(pull(remote(6501), 5000)), 'jump');
  assert.equal(L.syncDecision(pull(remote(6500), 5000)), 'none');
  assert.equal(L.syncDecision(pull(remote(3500), 5000)), 'none');
  assert.equal(L.syncDecision(pull(remote(3499), 5000)), 'ask-back');
  assert.equal(L.syncDecision(pull(remote(100), 5000)), 'ask-back');
  assert.equal(L.syncDecision(pull(remote(5000), 5000)), 'none');
});

test('syncDecision: an unknown local position never jumps by itself, in either direction', () => {
  const r = { device: 'KOReader', percentage: 0.5, same: false, offset: 9000, approx: false };
  assert.equal(L.syncDecision({ enabled: true, remote: r, local: { offset: null, percentage: null } }), 'ask-back');
  assert.equal(L.syncDecision({ enabled: true, remote: r }), 'ask-back');
  assert.equal(L.syncDecision({ enabled: true, remote: { ...r, offset: 10 }, local: { offset: null } }), 'ask-back');
  assert.equal(L.syncDecision({ enabled: true, remote: { ...r, approx: true }, local: { offset: null } }), 'ask-back');
  // a remote that is the same, or has no offset, is still none
  assert.equal(L.syncDecision({ enabled: true, remote: { ...r, same: true }, local: { offset: null } }), 'none');
  assert.equal(L.syncDecision({ enabled: true, remote: { ...r, offset: null }, local: { offset: null } }), 'none');
});

test('syncDecision: approx ahead is approx-jump, and a small gap stays none', () => {
  const r = { device: 'KOReader', percentage: 0.5, same: false, offset: 9000, approx: true };
  assert.equal(L.syncDecision({ enabled: true, remote: r, local: { offset: 1000 } }), 'approx-jump');
  assert.equal(L.syncDecision({ enabled: true, remote: { ...r, offset: 100 }, local: { offset: 9000 } }), 'ask-back');
  assert.equal(L.syncDecision({ enabled: true, remote: { ...r, offset: 1100 }, local: { offset: 1000 } }), 'none');
});

test('sync copy helpers', () => {
  const pull = { remote: { device: 'KOReader', percentage: 0.1049 }, local: { percentage: 0.254 } };
  assert.equal(L.askBackText(pull), 'KOReader is at 10%. You are at 25%.');
  assert.equal(L.askBackText({ remote: { device: null, percentage: 0.5 }, local: { percentage: 0.1 } }), 'Another device is at 50%. You are at 10%.');
  assert.equal(L.askBackText({ remote: { device: 'KOReader', percentage: 0.5 }, local: { offset: null, percentage: null } }),
    "KOReader is at 50%. This book's place on the Kindle is not known.");
  assert.deepEqual(L.askLabels({ remote: { percentage: 0.5 }, local: { percentage: 0.9 } }), { title: 'Jump back?', yes: 'Jump back' });
  assert.deepEqual(L.askLabels({ remote: { percentage: 0.5 }, local: { percentage: null } }), { title: 'Jump to the synced position?', yes: 'Jump there' });
  assert.equal(L.jumpedMessage(pull.remote), "Jumped to KOReader's position (10%)");
  assert.equal(L.jumpedMessage({ device: null, percentage: 0.5 }, true), "Jumped near the other device's position (50%)");
  assert.equal(L.jumpedMessage({ device: 'KindlePaperWhite', percentage: 0.0873 }, true), "Jumped near KindlePaperWhite's position (9%)");
  assert.equal(L.syncStatusLine({ configured: false }), 'Not logged in');
  assert.equal(L.syncStatusLine({ configured: true, enabled: true, username: 'ayo', pending: 0 }), 'Logged in as ayo');
  assert.equal(L.syncStatusLine({ configured: true, enabled: true, username: 'ayo', pending: 2 }), 'Logged in as ayo, 2 waiting to send');
  assert.equal(L.lastSyncLine(null, 1000), 'No sync yet');
  assert.equal(L.lastSyncLine({ at: 940, device: 'KOReader', kind: 'pull' }, 1000), 'Last pull 1 min ago, KOReader');
  assert.equal(L.lastSyncLine({ at: 1000, device: 'KoKindle', kind: 'push' }, 1000), 'Last push just now');
  assert.equal(L.lastSyncLine({ at: 1000, device: null, kind: 'pull' }, 1000), 'Last pull just now');
});

test('pushMessage maps kosync-push results', () => {
  assert.equal(L.pushMessage({ pushed: true, percentage: 0.456 }), 'Pushed progress (46%)');
  assert.equal(L.pushMessage({ queued: true }), 'Server not reachable, will retry');
  assert.equal(L.pushMessage({ skipped: 'no-map' }), 'No position map for this book yet');
  assert.equal(L.pushMessage({ skipped: 'no-position' }), 'Open the book first, then push');
  assert.equal(L.pushMessage({ skipped: 'unchanged' }), 'Already up to date');
  assert.equal(L.pushMessage({ skipped: 'no-id' }), 'Not synced yet, refresh the library first');
  assert.equal(L.pushMessage({ skipped: 'something-new' }), 'Nothing to push');
  assert.equal(L.pushMessage({ enabled: false }), 'Sync is off');
  assert.equal(L.pushMessage({ mode: 'asleep' }), '');
});

test('maskedEdit: keeps the real password behind bullets', () => {
  const B = '•';
  assert.deepEqual(L.maskedEdit('', 'a'), { real: 'a', shown: B });
  assert.deepEqual(L.maskedEdit('ab', `${B}${B}c`), { real: 'abc', shown: B + B + B });
  assert.deepEqual(L.maskedEdit('abc', `${B}${B}`), { real: 'ab', shown: B + B });
  assert.deepEqual(L.maskedEdit('abc', ''), { real: '', shown: '' });
  assert.deepEqual(L.maskedEdit('abc', `${B}x${B}${B}`), { real: 'axbc', shown: B + B + B + B });
});

test('actionsFor adds Push, Pull and Sync copy for EPUBs and MOBIs only when sync is on', () => {
  const epub = { kind: 'book', store: 0, path: 'a/b.epub' };
  assert.deepEqual(ids(L.actionsFor(epub, { sync: true })), ['move', 'rename', 'series', 'authors', 'push', 'pull', 'link']);
  assert.deepEqual(ids(L.actionsFor({ kind: 'book', store: 0, path: 'a/b.MOBI' }, { sync: true })),
    ['move', 'rename', 'series', 'authors', 'push', 'pull', 'link']);
  assert.deepEqual(ids(L.actionsFor({ kind: 'book', store: 0, path: 'a/b.azw3' }, { sync: true })), ['move', 'rename', 'series', 'authors']);
  assert.deepEqual(ids(L.actionsFor(epub, {})), ['move', 'rename', 'series', 'authors']);
  assert.deepEqual(ids(L.actionsFor({ kind: 'book', store: 0, path: 'a.pdf' }, { sync: true })), ['move', 'rename', 'series', 'authors']);
  const rows = L.actionRows(epub, { sync: true });
  assert.equal(rows[4].label, 'Push progress');
  assert.equal(rows[5].label, 'Pull progress');
  assert.equal(rows[6].label, 'Sync copy');
});

test('the Sync copy row says whether the book is linked', () => {
  const epub = { kind: 'book', store: 0, path: 'a/b.epub' };
  const value = (link) => L.actionRows(epub, { sync: true, link }).find((r) => r.id === 'link').value;
  assert.equal(value(undefined), 'Not linked');
  assert.equal(value({ linked: false }), 'Not linked');
  assert.equal(value({ linked: true }), 'Linked to another copy');
});

test('linkState reads the kosync_state row of a book', () => {
  assert.deepEqual(L.linkState([]), { linked: false, declined: false });
  assert.deepEqual(L.linkState(undefined), { linked: false, declined: false });
  assert.deepEqual(L.linkState([{ alias: '' }]), { linked: false, declined: true });
  assert.deepEqual(L.linkState([{ alias: null }]), { linked: false, declined: false });
  assert.deepEqual(L.linkState([{ alias: 'c'.repeat(32) }]), { linked: true, declined: false });
});

test('syncCopy is a dialog screen', () => {
  assert.equal(L.isDialogScreen({ name: 'syncCopy' }), true);
});

const CAND = (over = {}) => ({ document: 'c'.repeat(32), title: 'Chike and the River', author: 'Chinua Achebe', filename: 'Chike.mobi',
  device: 'KindlePaperWhite', ...over });
const NO_REMOTE = { enabled: true, remote: null, linked: null, declined: false, local: { offset: 1, percentage: 0 } };

test('linkOffer: only an unlinked, undecided book with nothing on the server, never on a manual pull', () => {
  assert.equal(L.linkOffer(NO_REMOTE, false), true);
  assert.equal(L.linkOffer(NO_REMOTE, true), false);
  assert.equal(L.linkOffer({ ...NO_REMOTE, linked: 'c'.repeat(32) }, false), false);
  assert.equal(L.linkOffer({ ...NO_REMOTE, declined: true }, false), false);
  assert.equal(L.linkOffer({ ...NO_REMOTE, remote: { offset: 5 } }, false), false);
  assert.equal(L.linkOffer({ enabled: false }, false), false);
  assert.equal(L.linkOffer({ ...NO_REMOTE, skipped: 'no-id' }, false), false);
  assert.equal(L.linkOffer({ mode: 'asleep' }, false), false);
  assert.equal(L.linkOffer(null, false), false);
});

test('linkChoice: one candidate asks, several leave it to Book actions, none or a closed door says nothing', () => {
  assert.deepEqual(L.linkChoice({ candidates: [CAND()] }), { kind: 'ask', candidate: CAND() });
  assert.deepEqual(L.linkChoice({ candidates: [CAND(), CAND({ document: 'd'.repeat(32) })] }), { kind: 'several' });
  for (const r of [null, undefined, {}, { candidates: [] }, { enabled: false }, { candidates: [CAND()], declined: true },
    { candidates: [CAND()], linked: 'c'.repeat(32) }, { candidates: [CAND()], unsupported: true }]) {
    assert.deepEqual(L.linkChoice(r), { kind: 'none' }, JSON.stringify(r));
  }
});

test('link texts', () => {
  assert.equal(L.linkPromptText(CAND()), 'Link \u201cChike and the River\u201d with the copy on KindlePaperWhite?');
  assert.equal(L.linkPromptText(CAND({ device: null })), 'Link \u201cChike and the River\u201d with a copy on the sync server?');
  assert.deepEqual(L.candidateRow(CAND(), null), { label: 'Chike and the River', value: 'Copy on KindlePaperWhite' });
  assert.deepEqual(L.candidateRow(CAND({ device: null, filename: 'x.mobi' }), CAND().document), { label: 'Chike and the River', value: 'x.mobi \u00b7 linked' });
  assert.equal(L.candidateRow(CAND({ device: null, filename: null }), null).value, 'Another copy');
  assert.equal(L.syncCopyHeadline({ linked: 'c'.repeat(32), candidates: [] }), 'Linked to another copy');
  assert.equal(L.syncCopyHeadline({ candidates: [CAND()] }), 'Pick the copy to sync with');
  assert.equal(L.syncCopyHeadline({ candidates: [] }), 'No other copy of this book found on the server');
  assert.equal(L.syncCopyHeadline({ candidates: [], unsupported: true }), 'This server cannot list its books, so a copy cannot be linked');
  assert.equal(L.syncCopyHeadline({ enabled: false }), 'Sync is off');
});

test('settings is a dialog screen; the gear leaves the tab unchanged', () => {
  assert.equal(L.isDialogScreen({ name: 'settings' }), true);
  assert.equal(L.isDialogScreen({ name: 'syncSettings' }), true);
  assert.equal(L.tabOf([{ name: 'authors' }, { name: 'settings' }]), 'authors');
});


test('withDeadline: value, rejection, and the fallback on a timeout', async () => {
  assert.equal(await L.withDeadline(Promise.resolve(5), 50, null), 5);
  await assert.rejects(L.withDeadline(Promise.reject(new Error('x')), 50, null), /x/);
  const t0 = Date.now();
  assert.equal(await L.withDeadline(new Promise(() => {}), 30, 'late'), 'late');
  assert.ok(Date.now() - t0 < 500);
});

test('manualNoneMessage says why a manual Pull did nothing', () => {
  assert.equal(L.manualNoneMessage(null), 'Could not reach the sync server');
  assert.equal(L.manualNoneMessage({ enabled: false }), 'Sync is off');
  assert.equal(L.manualNoneMessage({ enabled: true, remote: null }), 'No synced position yet');
  assert.equal(L.manualNoneMessage({ enabled: true, remote: { same: true } }), 'Already up to date');
});

test('usableSyncState keeps only a real kosync-status answer', () => {
  assert.equal(L.usableSyncState({ mode: 'asleep' }), null);
  assert.equal(L.usableSyncState(null), null);
  assert.deepEqual(L.usableSyncState({ configured: false, enabled: false }), { configured: false, enabled: false });
});


test('connectionMessage reads a kosync-status --test answer', () => {
  assert.equal(L.connectionMessage({ configured: false, enabled: false }), 'Log in first');
  assert.equal(L.connectionMessage({ configured: true, enabled: false }), 'Turn Progress sync on to test');
  assert.equal(L.connectionMessage({ configured: true, enabled: true, reachable: true }), 'Connection works');
  assert.equal(L.connectionMessage({ configured: true, enabled: true, reachable: true, error: 'Wrong username or password' }), 'Wrong username or password');
  assert.equal(L.connectionMessage({ configured: true, enabled: true, reachable: false, error: 'Could not reach the server' }), 'Could not reach the server');
});


test('the link dialog buttons say what Not now does', () => {
  assert.deepEqual(L.LINK_BUTTONS, { link: 'Link', later: 'Not now (ask in Sync copy)', never: 'Never' });
});

test('Settings navigation: gear opens the menu, the sync screen sits above it, Back and Close unwind one level', () => {
  let s = L.navReducer(undefined, { type: 'tab', tab: 'authors' });
  s = L.navReducer(s, { type: 'push', screen: { name: 'settings' } });
  s = L.navReducer(s, { type: 'push', screen: { name: 'syncSettings' } });
  assert.deepEqual(s.map((e) => e.name), ['authors', 'settings', 'syncSettings']);
  s = L.navReducer(s, { type: 'back' });
  assert.equal(s.at(-1).name, 'settings');
  s = L.navReducer(s, { type: 'back' });
  assert.deepEqual(s, [{ name: 'authors' }]);
  assert.equal(L.tabOf([{ name: 'folder', path: '' }, { name: 'settings' }, { name: 'syncSettings' }]), 'folders');
});

test('syncFromConfigText: missing file is off, enabled flag decides, anything unreadable is unknown', () => {
  assert.equal(L.syncFromConfigText(null), 'off');
  assert.equal(L.syncFromConfigText('{"url":"u","enabled":true,"key":"k"}'), 'on');
  assert.equal(L.syncFromConfigText('{"url":"u","enabled":false}'), 'off');
  assert.equal(L.syncFromConfigText('{"url":"u"}'), 'off');
  assert.equal(L.syncFromConfigText('{"enabled":"true"}'), 'off');
  assert.equal(L.syncFromConfigText(''), 'unknown');
  assert.equal(L.syncFromConfigText('{"enabled":tr'), 'unknown');
  assert.equal(L.syncFromConfigText('[]'), 'unknown');
  assert.equal(L.syncFromConfigText('null'), 'unknown');
  assert.equal(L.syncFromConfigText('3'), 'unknown');
});

test('syncStateFromConfigText: the status the UI keeps, never the key', () => {
  assert.deepEqual(L.syncStateFromConfigText(null), { configured: false, enabled: false, source: 'custom', auto: true });
  assert.deepEqual(L.syncStateFromConfigText('{"url":"u","username":"n","key":"secret","enabled":true}'),
    { configured: true, enabled: true, source: 'custom', auto: true, url: 'u' });
  assert.deepEqual(L.syncStateFromConfigText('{"url":"u","enabled":false}'), { configured: true, enabled: false, source: 'custom', auto: true, url: 'u' });
  assert.deepEqual(L.syncStateFromConfigText('{"url":"r","source":"readest","enabled":true,"auto":false}'),
    { configured: true, enabled: true, source: 'readest', auto: false, url: 'r' });
  assert.equal(L.syncStateFromConfigText('{"url":5,"enabled":true}').url, undefined);
  assert.equal(L.syncStateFromConfigText('oops'), null);
});

test('settingsRows: Progress sync with its current value', () => {
  const value = (st) => L.settingsRows(st).find((r) => r.id === 'sync').value;
  assert.deepEqual(L.settingsRows(null).map((r) => [r.id, r.label]), [['sync', 'Progress sync'], ['options', 'Sync options'], ['readest', 'Readest'], ['boot', 'Start at boot']]);
  assert.equal(value({ configured: true, enabled: true }), 'On');
  assert.equal(value({ configured: true, enabled: false }), 'Off');
  assert.equal(value({ configured: false, enabled: false }), 'Not set up');
  assert.equal(value(null), '');
});

test('settingsRows: Progress sync reads Readest when Readest is the source and sync is on', () => {
  const value = (st) => L.settingsRows(st).find((r) => r.id === 'sync').value;
  assert.equal(value({ configured: true, enabled: true, source: 'readest' }), 'Readest');
  assert.equal(value({ configured: true, enabled: false, source: 'readest' }), 'Off');
  assert.equal(value({ configured: true, enabled: true, source: 'custom' }), 'On');
});

test('settingsRows: Sync options says Automatic or Manual, nothing while unread', () => {
  const value = (o) => L.settingsRows(null, null, o).find((r) => r.id === 'options').value;
  assert.equal(value({ auto: true }), 'Automatic');
  assert.equal(value({ auto: false }), 'Manual');
  assert.equal(value(null), '');
});

test('settingsRows: Start at boot says On, Off or Not installed, nothing while unread', () => {
  const value = (b) => L.settingsRows(null, null, null, b).find((r) => r.id === 'boot').value;
  assert.equal(value('on'), 'On');
  assert.equal(value('off'), 'Off');
  assert.equal(value('missing'), 'Not installed');
  assert.equal(value(null), '');
  assert.equal(value(undefined), '');
  assert.equal(L.isDialogScreen({ name: 'startAtBoot' }), true);
});

test('settingsRows: the Readest row says Signed in, Not set up or nothing while unread', () => {
  const row = (rd) => L.settingsRows(null, rd).find((r) => r.id === 'readest');
  assert.equal(row({ configured: true, username: 'ann' }).value, 'Signed in');
  assert.equal(row({ configured: false }).value, 'Not set up');
  assert.equal(row(null).value, '');
  assert.equal(row(undefined).value, '');
  assert.ok(row(null).icon);
});

test('readest and readestLibrary are dialog screens', () => {
  assert.equal(L.isDialogScreen({ name: 'readest' }), true);
  assert.equal(L.isDialogScreen({ name: 'readestLibrary' }), true);
});

test('hostOf: the host of a url, without scheme, path or port-less noise', () => {
  assert.equal(L.hostOf('https://sync.crosspointreader.com'), 'sync.crosspointreader.com');
  assert.equal(L.hostOf('https://Sync.Example.org:8443/api/crosspoint'), 'Sync.Example.org:8443');
  assert.equal(L.hostOf('http://u:p@host.org/x'), 'host.org');
  assert.equal(L.hostOf('host.org/x'), 'host.org');
  assert.equal(L.hostOf(''), '');
  assert.equal(L.hostOf(null), '');
});

test('readestSyncRow: On only while Readest is the sync server and syncing', () => {
  assert.deepEqual(L.readestSyncRow({ configured: true, enabled: true, source: 'readest', url: 'r' }), { label: 'Server: Readest', on: true });
  // A paused Readest sync (an old master Off) shows Off, so On can turn it back on.
  assert.equal(L.readestSyncRow({ configured: true, enabled: false, source: 'readest', url: 'r' }).on, false);
  assert.equal(L.readestSyncRow({ configured: true, source: 'custom', url: 'https://a.org' }).on, false);
  assert.equal(L.readestSyncRow({ configured: true, url: 'https://a.org' }).on, false);
  assert.equal(L.readestSyncRow({ configured: false, source: 'custom' }).on, false);
  assert.equal(L.readestSyncRow({ configured: false, source: 'readest' }).on, false);
  assert.equal(L.readestSyncRow(null).on, false);
  assert.equal(L.readestSyncRow(undefined).label, 'Server: Readest');
});

test('serverCaption: derived from the state, never contradicting Progress sync', () => {
  const now = 10_000;
  const rd = { configured: true, enabled: true, source: 'readest', url: 'r' };
  assert.equal(L.serverCaption(rd, null, now), 'Syncing with Readest');
  assert.equal(L.serverCaption({ ...rd, last_sync: null }, null, now), 'Syncing with Readest');
  assert.equal(L.serverCaption({ ...rd, last_sync: { at: now - 180, kind: 'pull', device: 'x' } }, null, now), 'Syncing with Readest · last pull 3 min ago');
  assert.equal(L.serverCaption({ ...rd, last_sync: { at: now - 20, kind: 'push' } }, null, now), 'Syncing with Readest · last push just now');
  // Custom login active (Server: Readest Off): its host.
  assert.equal(L.serverCaption({ configured: true, enabled: true, source: 'custom', url: 'https://Sync.Example.org:8443/api' }, null, now),
    'Using Sync.Example.org:8443');
  assert.equal(L.serverCaption({ configured: true, enabled: true, url: 'https://a.org' }, null, now), 'Using a.org');
  // No url in the state: the parked login's host.
  assert.equal(L.serverCaption({ configured: true, enabled: true, source: 'custom' }, 'https://p.org/x', now), 'Using p.org');
  // Progress sync Off, or nothing set up: one message, on either server.
  assert.equal(L.serverCaption({ ...rd, enabled: false }, null, now), "Progress isn't synced");
  assert.equal(L.serverCaption({ configured: true, enabled: false, source: 'custom', url: 'https://a.org' }, null, now), "Progress isn't synced");
  assert.equal(L.serverCaption({ configured: false, enabled: false, source: 'custom' }, null, now), "Progress isn't synced");
  assert.equal(L.serverCaption(null, null, now), "Progress isn't synced");
});

test('progressSyncModel: nothing to draw until some state is known', () => {
  assert.equal(L.progressSyncModel({ status: null, sync: null, readest: null, now: 0 }), null);
});

test('progressSyncModel: under Readest, a note and the rows greyed, even while kosync-status loads', () => {
  const sync = { configured: true, enabled: true, source: 'readest', auto: true, url: 'r' };
  const m = L.progressSyncModel({ status: null, sync, readest: { configured: true }, now: 1000 });
  assert.equal(m.loaded, false);
  assert.equal(m.form, false);
  assert.deepEqual(m.note, { title: 'Progress syncs with Readest.', body: 'Manage it, or switch to your own server, on the Readest page.' });
  assert.equal(m.master, null);
  assert.equal(m.server, null);
  assert.equal(m.test.label, 'Test connection');
  assert.equal(m.test.disabled, true);
  assert.equal(m.auto, undefined);
});

test('progressSyncModel: a paused Readest sync says how to resume it', () => {
  const off = { configured: true, enabled: false, source: 'readest', auto: false, url: 'r', username: 'ann' };
  const m = L.progressSyncModel({ status: off, sync: off, readest: { configured: true }, now: 1000 });
  assert.deepEqual(m.note, { title: 'Readest sync is paused.', body: 'Resume it on the Readest page.' });
  assert.equal(m.master, null);
  assert.equal(m.test.disabled, true);
});

test('progressSyncModel: Readest signed in, Server Off: the custom login form is back', () => {
  const sync = { configured: true, enabled: true, source: 'custom', auto: true, url: 'https://a.org' };
  const m = L.progressSyncModel({ status: { ...sync, username: 'ann', pending: 0, last_sync: null }, sync, readest: { configured: true }, now: 1000 });
  assert.equal(m.form, true);
  assert.equal(m.note, null);
  assert.equal(m.server, null);
  assert.equal(m.test.result, 'Logged in as ann');
  assert.equal(m.master.caption, 'No sync yet');
  assert.equal(m.loaded, true);
});

test('progressSyncModel: no Readest login means no Server row; a custom login keeps the other rows', () => {
  const custom = { configured: true, enabled: true, source: 'custom', auto: false, url: 'https://a.org', username: 'ann', pending: 0,
    last_sync: { at: 940, kind: 'pull', device: null } };
  const m = L.progressSyncModel({ status: custom, sync: custom, readest: { configured: false }, now: 1000 });
  assert.equal(m.server, null);
  assert.equal(m.form, true);
  assert.equal(m.master.on, true);
  assert.equal(m.master.caption, 'Last pull 1 min ago');
  assert.equal(L.progressSyncModel({ status: custom, sync: custom, readest: null, now: 1000 }).server, null);
});

test('progressSyncModel: nothing configured: Off rows that cannot be pressed, the login form, no Readest row', () => {
  const none = { configured: false, enabled: false, source: 'custom' };
  const m = L.progressSyncModel({ status: null, sync: none, readest: { configured: false }, now: 1000 });
  assert.equal(m.form, true);
  assert.equal(m.server, null);
  assert.deepEqual(m.master, { label: 'Progress sync', on: false, caption: "Progress isn't synced", disabled: true });
  assert.equal(m.test.disabled, true);
  assert.equal(m.test.result, 'Not logged in');
});

test('progressSyncModel: Progress sync Off says so, and the test waits for it to be On', () => {
  const off = { configured: true, enabled: false, source: 'custom', auto: true, url: 'https://a.org', username: 'ann' };
  const m = L.progressSyncModel({ status: off, sync: off, readest: { configured: true }, now: 1000 });
  assert.equal(m.master.on, false);
  assert.equal(m.master.caption, "Progress isn't synced");
  assert.equal(m.master.disabled, false);
  assert.equal(m.test.disabled, true);
});

test('progressSyncModel: a test answer replaces the logged-in text', () => {
  const st = { configured: true, enabled: true, source: 'custom', url: 'https://a.org', username: 'ann', pending: 0 };
  assert.equal(L.progressSyncModel({ status: st, sync: st, readest: null, tested: 'Connection works', now: 1 }).test.result, 'Connection works');
  assert.equal(L.progressSyncModel({ status: { ...st, pending: 2 }, sync: st, readest: null, now: 1 }).test.result, 'Logged in as ann, 2 waiting to send');
});

test('mergeSyncState: the cat-read state keeps what only kosync-status knows, for the same login', () => {
  const full = { configured: true, enabled: true, source: 'readest', url: 'r', username: 'ann', last_sync: { at: 5, kind: 'pull' }, pending: 0 };
  const cat = { configured: true, enabled: true, source: 'readest', url: 'r', auto: true };
  assert.deepEqual(L.mergeSyncState(full, cat), { ...cat, username: 'ann', last_sync: { at: 5, kind: 'pull' } });
  assert.equal(L.mergeSyncState(full, { ...cat, source: 'custom' }).username, undefined);
  assert.equal(L.mergeSyncState(full, { ...cat, url: 'other' }).last_sync, undefined);
  assert.equal(L.mergeSyncState(full, { configured: false, enabled: false, source: 'custom' }).username, undefined);
  assert.equal(L.mergeSyncState(null, cat), cat);
  assert.deepEqual(L.mergeSyncState(full, { ...cat, last_sync: null }).last_sync, null);
});

test('readestAccountRows: the four toggle rows, Server first, with their captions', () => {
  const now = 10_000;
  const rd = { configured: true, username: 'ann', uploads: true, send_highlights: true, send_sessions: false };
  const sync = { configured: true, enabled: true, source: 'readest', auto: true, url: 'r', last_sync: { at: now - 180, kind: 'pull' } };
  assert.deepEqual(L.readestAccountRows(rd, sync, null, now), [
    { id: 'server', label: 'Server: Readest', on: true, caption: 'Syncing with Readest · last pull 3 min ago' },
    { id: 'highlights', label: 'Send highlights when closing a book', on: true },
    { id: 'sessions', label: 'Send reading time', on: false },
    { id: 'uploads', label: 'Uploads', on: true },
  ]);
  // Sync state unread: no Server row yet.
  assert.deepEqual(L.readestAccountRows(rd, null, null, now).map((r) => r.id), ['highlights', 'sessions', 'uploads']);
  // Server Off (a custom login runs): its host.
  const custom = { configured: true, enabled: true, source: 'custom', url: 'https://a.org' };
  assert.deepEqual(L.readestAccountRows({ configured: true }, custom, null, now)[0], { id: 'server', label: 'Server: Readest', on: false, caption: 'Using a.org' });
  // All Off.
  const off = L.readestAccountRows({ configured: true, uploads: false, send_highlights: false, send_sessions: false },
    { configured: false, enabled: false, source: 'custom' }, null, now);
  assert.deepEqual(off.map((r) => r.on), [false, false, false, false]);
  assert.equal(off[0].caption, "Progress isn't synced");
  assert.deepEqual(L.readestAccountRows({ configured: false }, custom, null, now), []);
  assert.deepEqual(L.readestAccountRows(null, custom, null, now), []);
});

test('readestPage: which page the Readest screen draws', () => {
  assert.equal(L.readestPage({ code: 'ABCD', question: null, readest: { configured: true } }), 'code');
  assert.equal(L.readestPage({ code: null, question: { replaces: '' }, readest: { configured: true } }), 'question');
  assert.equal(L.readestPage({ code: 'ABCD', question: { replaces: '' }, readest: { configured: true } }), 'code');
  assert.equal(L.readestPage({ code: null, question: null, readest: { configured: false } }), 'signedOut');
  assert.equal(L.readestPage({ code: null, question: null, readest: { configured: true } }), 'account');
  assert.equal(L.readestPage({ code: null, question: null, readest: null }), 'loading');
});

test('readestHeader: Close or Back on the left, Settings on the right except on two pages', () => {
  for (const page of ['signedOut', 'code', 'question', 'account', 'loading']) {
    assert.deepEqual(L.readestHeader(page), { left: 'close', settings: true }, page);
  }
  assert.deepEqual(L.readestHeader('library'), { left: 'back', settings: true });
  assert.deepEqual(L.readestHeader('settings'), { left: 'back', settings: false });
  assert.deepEqual(L.readestHeader('progress'), { left: 'back', settings: false });
});

test('uploadsRow: the Uploads switch follows the session flag', () => {
  assert.deepEqual(L.uploadsRow({ configured: true, uploads: true }), { label: 'Uploads', on: true });
  assert.deepEqual(L.uploadsRow({ configured: true, uploads: false }), { label: 'Uploads', on: false });
  assert.equal(L.uploadsRow({ configured: true }).on, false);
  assert.equal(L.uploadsRow(null).on, false);
});

test('readestTap over on_kindle and downloading', () => {
  const have = { id: 'a', on_kindle: true };
  const need = { id: 'b', on_kindle: false };
  assert.equal(L.readestTap(have, null), 'open');
  assert.equal(L.readestTap(need, null), 'download');
  assert.equal(L.readestTap(need, 'b'), 'none');
  assert.equal(L.readestTap(need, 'a'), 'none');
  assert.equal(L.readestTap(have, 'b'), 'open');
  assert.equal(L.readestTap(need, undefined), 'download');
});

test('readestRowCaption: the author, or Downloading… in its place; nothing for an unknown author', () => {
  assert.equal(L.readestRowCaption({ id: 'b', author: 'Ann Lee', on_kindle: false }, null), 'Ann Lee');
  assert.equal(L.readestRowCaption({ id: 'b', author: 'Ann Lee', on_kindle: false }, 'b'), 'Downloading…');
  assert.equal(L.readestRowCaption({ id: 'b', author: 'Ann Lee', on_kindle: false }, 'c'), 'Ann Lee');
  assert.equal(L.readestRowCaption({ id: 'b', author: '', on_kindle: true }, null), '');
  assert.equal(L.readestRowCaption({ id: 'b', on_kindle: false }, null), '');
  assert.equal(L.readestRowCaption({ id: 'b', author: 'Ann Lee', on_kindle: true }, 'b'), 'Ann Lee');
});

test('readestRowAction: + to download, ✓ to open, nothing while this book downloads', () => {
  const need = { id: 'b', title: 'Dune', on_kindle: false };
  const have = { id: 'a', title: 'Emma', on_kindle: true };
  assert.deepEqual(L.readestRowAction(need, null), { kind: 'need', label: 'Download Dune' });
  assert.deepEqual(L.readestRowAction(have, null), { kind: 'have', label: 'Open Emma' });
  assert.deepEqual(L.readestRowAction(need, 'b'), { kind: 'busy', label: '' });
  assert.deepEqual(L.readestRowAction(need, 'a'), { kind: 'need', label: 'Download Dune' });
  assert.deepEqual(L.readestRowAction(have, 'b'), { kind: 'have', label: 'Open Emma' });
  assert.equal(L.readestRowAction({ id: 'c', path: 'x/Scan 0412.epub', on_kindle: false }, null).label, 'Download Scan 0412');
});

test('signinNext maps each poll state', () => {
  assert.equal(L.signinNext({ state: 'pending' }), 'wait');
  assert.equal(L.signinNext({ state: 'done', username: 'a' }), 'done');
  assert.equal(L.signinNext({ state: 'expired' }), 'restart');
  assert.equal(L.signinNext({ state: 'none' }), 'restart');
  assert.equal(L.signinNext({ state: 'error', error: 'x' }), 'error');
  assert.equal(L.signinNext({ state: 'weird' }), 'error');
  assert.equal(L.signinNext(null), 'error');
});

function fakeTimers() {
  const pending = new Map();
  let n = 0;
  return {
    setTimer: (fn, ms) => { pending.set(++n, { fn, ms }); return n; },
    clearTimer: (id) => { pending.delete(id); },
    size: () => pending.size,
    last: () => [...pending.values()].pop(),
    fire: async () => {
      const [id, t] = [...pending.entries()][0];
      pending.delete(id);
      t.fn();
      await new Promise((r) => setImmediate(r));
    },
  };
}

test('signinPoll polls on its interval until done, honouring a slower interval', async () => {
  const timers = fakeTimers();
  const answers = [{ state: 'pending' }, { state: 'pending', interval: 10 }, { state: 'done', username: 'ann' }];
  const seen = [];
  let runs = 0;
  const p = L.createSigninPoller({ run: async () => answers[runs++], intervalMs: 5000, onResult: (r) => seen.push(r.state), ...timers });
  p.start();
  assert.equal(timers.last().ms, 5000);
  assert.equal(runs, 0);
  await timers.fire();
  assert.equal(timers.last().ms, 5000);
  await timers.fire();
  assert.equal(timers.last().ms, 10000);
  await timers.fire();
  assert.deepEqual(seen, ['pending', 'pending', 'done']);
  assert.equal(timers.size(), 0);
});

test('signinPoll stops on unmount: no further run, a late result is ignored', async () => {
  const timers = fakeTimers();
  let runs = 0;
  const seen = [];
  let release;
  const p = L.createSigninPoller({ run: () => { runs++; return new Promise((r) => { release = r; }); }, intervalMs: 1000,
    onResult: (r) => seen.push(r), ...timers });
  p.start();
  p.stop();
  assert.equal(timers.size(), 0);
  assert.equal(runs, 0);
  p.start();
  await timers.fire();
  assert.equal(runs, 1);
  p.stop();
  release({ state: 'done' });
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(seen, []);
  assert.equal(timers.size(), 0);
});

test('signinPoll stops on restart and error results, and turns a throw into an error result', async () => {
  const timers = fakeTimers();
  const seen = [];
  let step = 0;
  const run = async () => { if (step++ === 0) return { state: 'expired' }; throw new Error('Readest unreachable'); };
  const p = L.createSigninPoller({ run, intervalMs: 1000, tolerate: 0, onResult: (r) => seen.push(r.state), ...timers });
  p.start();
  await timers.fire();
  assert.deepEqual(seen, ['expired']);
  assert.equal(timers.size(), 0);
  p.start();
  await timers.fire();
  assert.deepEqual(seen, ['expired', 'error']);
  assert.equal(timers.size(), 0);
});

test('signinPoll: stop() inside onResult keeps it stopped', async () => {
  const timers = fakeTimers();
  let p;
  p = L.createSigninPoller({ run: async () => ({ state: 'pending' }), intervalMs: 1000, onResult: () => p.stop(), ...timers });
  p.start();
  await timers.fire();
  assert.equal(timers.size(), 0);
});

test('readest flags: page and query as one argument each, so a leading dash is data', () => {
  assert.deepEqual(L.readestBooksFlags(1, ''), ['--page=1']);
  assert.deepEqual(L.readestBooksFlags(3, ' -dune '), ['--page=3', '--q=-dune']);
  assert.deepEqual(L.readestDownloadFlags({ title: '-Odd', author: 'A B' }), ['--title=-Odd', '--author=A B']);
  assert.deepEqual(L.readestDownloadFlags({ title: '', author: '' }), []);
  assert.deepEqual(L.readestDownloadFlags({}), []);
});

test('readestOpenItem: an item the open flow accepts', () => {
  assert.deepEqual(L.readestOpenItem({ title: 'T', path: 'Readest/T.epub' }), { kind: 'book', path: 'Readest/T.epub', title: 'T', readable: 0 });
  assert.equal(L.readestOpenItem({ title: '', path: 'Readest/My Book.epub' }).title, 'My Book');
  assert.equal(L.openMode(L.readestOpenItem({ title: 'T', path: 'Readest/T.epub' })), 'convert');
  assert.equal(L.openMode(L.readestOpenItem({ title: 'T', path: 'Readest/T.pdf' })), 'native');
});

test('libraryStep walks the views of a loaded page, then the server pages', () => {
  const s = (page, more, view, count) => ({ page, more, view, count });
  assert.deepEqual(L.libraryStep(s(1, true, 0, 20), 1, 8), { page: 1, view: 1 });
  assert.deepEqual(L.libraryStep(s(1, true, 2, 20), 1, 8), { page: 2, view: 0 });
  assert.equal(L.libraryStep(s(2, false, 2, 20), 1, 8), null);
  assert.deepEqual(L.libraryStep(s(2, false, 1, 20), -1, 8), { page: 2, view: 0 });
  assert.deepEqual(L.libraryStep(s(2, false, 0, 20), -1, 8), { page: 1, view: 'last' });
  assert.equal(L.libraryStep(s(1, true, 0, 20), -1, 8), null);
  assert.equal(L.libraryStep(s(1, false, 0, 0), 1, 8), null);
});

test('libraryView and libraryRange: the rows shown and their numbers', () => {
  const items = Array.from({ length: 20 }, (_, i) => ({ id: String(i) }));
  assert.equal(L.libraryView(items, 0, 8).rows.length, 8);
  assert.equal(L.libraryView(items, 2, 8).rows.length, 4);
  assert.equal(L.libraryView(items, 'last', 8).view, 2);
  assert.equal(L.libraryView(items, 9, 8).view, 2);
  assert.equal(L.libraryView([], 'last', 8).view, 0);
  assert.equal(L.libraryRange(1, 0, 8, 8), '1–8');
  assert.equal(L.libraryRange(2, 2, 8, 4), '37–40');
  assert.equal(L.libraryRange(1, 0, 8, 0), '');
});

test('readestTitle: the title, else the file name without folder and extension, else Untitled', () => {
  assert.equal(L.readestTitle({ title: 'Dune', path: 'Readest/x.epub' }), 'Dune');
  assert.equal(L.readestTitle({ title: '', path: 'Readest/My Book.epub' }), 'My Book');
  assert.equal(L.readestTitle({ title: '', path: null }), 'Untitled');
  assert.equal(L.readestTitle({}), 'Untitled');
});

test('signinPoll tolerates two throws or stateless replies in a row, then stops with the error', async () => {
  const timers = fakeTimers();
  const seen = [];
  const answers = [new Error('Readest unreachable'), {}, new Error('Readest unreachable')];
  let i = 0;
  const run = async () => { const a = answers[i++]; if (a instanceof Error) throw a; return a; };
  const p = L.createSigninPoller({ run, intervalMs: 1000, onResult: (r) => seen.push(r), ...timers });
  p.start();
  await timers.fire();
  assert.equal(timers.size(), 1);
  await timers.fire();
  assert.equal(timers.size(), 1);
  assert.deepEqual(seen, []);
  await timers.fire();
  assert.equal(timers.size(), 0);
  assert.deepEqual(seen, [{ state: 'error', error: 'Readest unreachable' }]);
});

test('signinPoll reports a definitive error state at once, so a declined sign-in is shown', async () => {
  const timers = fakeTimers();
  const seen = [];
  const p = L.createSigninPoller({ run: async () => ({ state: 'error', error: 'Sign-in was declined' }), intervalMs: 1000,
    onResult: (r) => seen.push(r), ...timers });
  p.start();
  await timers.fire();
  assert.deepEqual(seen, [{ state: 'error', error: 'Sign-in was declined' }]);
  assert.equal(timers.size(), 0);
});

test('signinPoll: a good answer resets the error count; a throw counts like an error', async () => {
  const timers = fakeTimers();
  const seen = [];
  const answers = [new Error('x'), { state: 'pending' }, new Error('y'), new Error('z'), { state: 'pending' }, { state: 'done', username: 'a' }];
  let i = 0;
  const run = async () => { const a = answers[i++]; if (a instanceof Error) throw a; return a; };
  const p = L.createSigninPoller({ run, intervalMs: 1000, onResult: (r) => seen.push(r.state), ...timers });
  p.start();
  for (let n = 0; n < 6; n++) await timers.fire();
  assert.deepEqual(seen, ['pending', 'pending', 'done']);
  assert.equal(timers.size(), 0);
});

test('signinPoll stops at once on expired or none, and when the code lifetime has passed', async () => {
  const timers = fakeTimers();
  const seen = [];
  const p = L.createSigninPoller({ run: async () => ({ state: 'none' }), intervalMs: 1000, onResult: (r) => seen.push(r.state), ...timers });
  p.start();
  await timers.fire();
  assert.deepEqual(seen, ['none']);
  assert.equal(timers.size(), 0);

  let t = 0;
  let runs = 0;
  const seen2 = [];
  const q = L.createSigninPoller({ run: async () => { runs++; return { state: 'pending' }; }, intervalMs: 1000, expiresMs: 2500, now: () => t,
    onResult: (r) => seen2.push(r.state), ...timers });
  q.start();
  t = 1000; await timers.fire();
  t = 2000; await timers.fire();
  t = 3000; await timers.fire();
  assert.equal(runs, 2);
  assert.deepEqual(seen2, ['pending', 'pending', 'expired']);
  assert.equal(timers.size(), 0);
});

test('signinLinkText shows the link Readest returned, without scheme, query or fragment', () => {
  assert.equal(L.signinLinkText('https://web.readest.com/link'), 'web.readest.com/link');
  assert.equal(L.signinLinkText('https://web.readest.com/link?code=BCDF-GHJK#x'), 'web.readest.com/link');
  assert.equal(L.signinLinkText('http://127.0.0.1:8765/link/'), '127.0.0.1:8765/link');
  assert.equal(L.signinLinkText(undefined), 'web.readest.com/link');
  assert.equal(L.signinLinkText(''), 'web.readest.com/link');
});

// ---- Switches, upload, highlights, one close call ----

test('closeArgs: path, opened-at and opened-uptime, then force and jumped-to as the old push had them', () => {
  const opened = { path: 'a/b.epub', at: 1700000000, uptime: 12345.5 };
  assert.deepEqual(L.closeArgs({ path: 'a/b.epub', force: false }, opened),
    { args: ['a/b.epub'], flags: ['--opened-at=1700000000', '--opened-uptime=12345.5'] });
  assert.deepEqual(L.closeArgs({ path: 'a/b.epub', force: true, jumpedTo: 77 }, opened).flags,
    ['--opened-at=1700000000', '--opened-uptime=12345.5', '--force', '--jumped-to=77']);
  assert.deepEqual(L.closeArgs({ path: 'a/b.epub', force: false, jumpedTo: 0 }, opened).flags.slice(2), ['--jumped-to=0']);
});

test('closeArgs: no push (a jump that did not happen) says --no-push; a missing uptime is left out', () => {
  const r = L.closeArgs(undefined, { path: '-x.epub', at: 9, uptime: null });
  assert.deepEqual(r, { args: ['-x.epub'], flags: ['--opened-at=9', '--no-push'] });
  assert.ok(!L.closeArgs(undefined, { path: 'p', at: 9, uptime: undefined }).flags.some((f) => f.startsWith('--opened-uptime')));
});

test('closeArgs: opened-at is a whole number', () => {
  assert.equal(L.closeArgs({ path: 'p', force: false }, { path: 'p', at: 1700000000.9, uptime: 1 }).flags[0], '--opened-at=1700000000');
});

test('uploadMessage', () => {
  assert.equal(L.uploadMessage({ uploaded: true }, 'Dune'), 'Uploaded Dune');
  assert.equal(L.uploadMessage({ uploaded: true }), 'Uploaded');
  assert.equal(L.uploadMessage({ already: true }, 'Dune'), 'Already in Readest');
  assert.equal(L.uploadMessage({}), 'Nothing to upload');
});

test('highlightsMessage', () => {
  assert.equal(L.highlightsMessage({ sent: 3, skipped: 0, total: 3 }), 'Sent 3 highlights');
  assert.equal(L.highlightsMessage({ sent: 1, skipped: 0, total: 1 }), 'Sent 1 highlight');
  assert.equal(L.highlightsMessage({ sent: 0, skipped: 0, total: 4 }), 'No new highlights');
  assert.equal(L.highlightsMessage({ sent: 0, skipped: 0, total: 0 }), 'No new highlights');
  assert.equal(L.highlightsMessage({ sent: 5, skipped: 0, total: 300, capped: true }), 'Sent 5 highlights. Readest keeps 256 per book');
  assert.equal(L.highlightsMessage({ sent: 0, skipped: 0, total: 300, capped: true }), 'No new highlights. Readest keeps 256 per book');
});

test('bookReadestRows: EPUBs only, and only signed in; upload says when uploads are not allowed yet', () => {
  const epub = { kind: 'book', path: 'a/b.epub' };
  const signed = { configured: true, uploads: true };
  assert.deepEqual(L.bookReadestRows(epub, signed), [
    { id: 'upload', label: 'Upload to Readest' }, { id: 'highlights', label: 'Send highlights' }]);
  assert.deepEqual(L.bookReadestRows(epub, { configured: true, uploads: false }), [
    { id: 'upload', label: 'Upload to Readest (allow uploads first)' }, { id: 'highlights', label: 'Send highlights' }]);
  assert.deepEqual(L.bookReadestRows(epub, { configured: false }), []);
  assert.deepEqual(L.bookReadestRows(epub, null), []);
  assert.deepEqual(L.bookReadestRows({ kind: 'book', path: 'a/b.mobi' }, signed), []);
  assert.deepEqual(L.bookReadestRows({ kind: 'folder', path: 'a' }, signed), []);
  assert.deepEqual(L.bookReadestRows({ kind: 'book', path: 'Downloads/Items01/x.epub', store: 1 }, signed), []);
});

test('optionRows: the two Readest switches, On unless the field says false', () => {
  assert.deepEqual(L.optionRows({ configured: true }), [
    { id: 'highlights', label: 'Send highlights when closing a book', on: true },
    { id: 'sessions', label: 'Send reading time', on: true }]);
  assert.deepEqual(L.optionRows({ configured: true, send_highlights: false, send_sessions: true }).map((r) => r.on), [false, true]);
  assert.deepEqual(L.optionRows({ configured: false }), []);
  assert.deepEqual(L.optionRows(null), []);
});

test('openPlan: pull on open needs sync on AND automatic; the close watcher runs only when it has work', () => {
  const rd = { configured: true, send_highlights: true, send_sessions: true };
  assert.deepEqual(L.openPlan({ mode: 'on', auto: true }, null), { syncOn: true, closeOn: true });
  assert.deepEqual(L.openPlan({ mode: 'unknown', auto: true }, null), { syncOn: true, closeOn: true });
  assert.deepEqual(L.openPlan({ mode: 'on' }, null), { syncOn: true, closeOn: true });
  assert.deepEqual(L.openPlan({ mode: 'off', auto: true }, null), { syncOn: false, closeOn: false });
  assert.deepEqual(L.openPlan({ mode: 'off', auto: true }, rd), { syncOn: false, closeOn: true });
  // auto off, no Readest: the close would push nothing
  assert.deepEqual(L.openPlan({ mode: 'on', auto: false }, null), { syncOn: false, closeOn: false });
  assert.deepEqual(L.openPlan({ mode: 'on', auto: false }, { configured: false }), { syncOn: false, closeOn: false });
  assert.deepEqual(L.openPlan({ mode: 'on', auto: false }, rd), { syncOn: false, closeOn: true });
  // Readest signed in with both switches off has nothing to send either
  const quiet = { configured: true, send_highlights: false, send_sessions: false };
  assert.deepEqual(L.openPlan({ mode: 'on', auto: false }, quiet), { syncOn: false, closeOn: false });
  assert.deepEqual(L.openPlan({ mode: 'off', auto: true }, quiet), { syncOn: false, closeOn: false });
  assert.equal(L.openPlan({ mode: 'off', auto: true }, { configured: true, send_highlights: false, send_sessions: true }).closeOn, true);
  assert.equal(L.openPlan({ mode: 'off', auto: true }, { configured: true }).closeOn, true);
});

test('closeArgs: the close-time clocks go after the open ones', () => {
  const opened = { path: 'p.epub', at: 100, uptime: 50 };
  assert.deepEqual(L.closeArgs({ path: 'p.epub', force: true }, opened, { at: 700.4, uptime: 640.25 }),
    { args: ['p.epub'], flags: ['--opened-at=100', '--opened-uptime=50', '--closed-at=700', '--closed-uptime=640.25', '--force'] });
  assert.deepEqual(L.closeArgs(undefined, opened, { at: 700, uptime: null }).flags,
    ['--opened-at=100', '--opened-uptime=50', '--closed-at=700', '--no-push']);
  assert.deepEqual(L.closeArgs(undefined, opened, undefined).flags, ['--opened-at=100', '--opened-uptime=50', '--no-push']);
});

test('syncReadFromConfigText: mode and auto from kosync.json (auto missing means true)', () => {
  assert.deepEqual(L.syncReadFromConfigText('{"enabled":true}'), { mode: 'on', auto: true });
  assert.deepEqual(L.syncReadFromConfigText('{"enabled":true,"auto":false}'), { mode: 'on', auto: false });
  assert.deepEqual(L.syncReadFromConfigText(null), { mode: 'off', auto: true });
  assert.deepEqual(L.syncReadFromConfigText('oops'), { mode: 'unknown', auto: true });
});

test('navReducer open: a screen already in the stack is returned to, not stacked again', () => {
  let s = L.navReducer(undefined, { type: 'tab', tab: 'recent' });
  s = L.navReducer(s, { type: 'push', screen: { name: 'readest' } });
  s = L.navReducer(s, { type: 'push', screen: { name: 'readestLibrary' } });
  s = L.navReducer(s, { type: 'push', screen: { name: 'settings' } });
  s = L.navReducer(s, { type: 'open', screen: { name: 'readest' } });
  assert.deepEqual(s.map((e) => e.name), ['recent', 'readest']);
  s = L.navReducer(s, { type: 'push', screen: { name: 'settings' } });
  s = L.navReducer(s, { type: 'open', screen: { name: 'syncSettings' } });
  assert.deepEqual(s.map((e) => e.name), ['recent', 'readest', 'settings', 'syncSettings']);
  s = L.navReducer(s, { type: 'back' });
  assert.deepEqual(s.map((e) => e.name), ['recent', 'readest', 'settings']);
});

test('TABS: the order of the tab bar, each tab with a root', () => {
  assert.deepEqual(L.TABS.map(([, label]) => label), ['Recent', 'Latest', 'Folders', 'Series', 'Authors', 'Library']);
  for (const [tab] of L.TABS) assert.equal(L.tabOf(L.navReducer(undefined, { type: 'tab', tab })), tab);
});

test('Latest and Library are tabs with their own roots and sorts', () => {
  assert.deepEqual(L.navReducer(undefined, { type: 'tab', tab: 'latest' }), [{ name: 'latest' }]);
  assert.deepEqual(L.navReducer(undefined, { type: 'tab', tab: 'library' }), [{ name: 'library' }]);
  assert.equal(L.tabOf([{ name: 'library' }, { name: 'search', scope: 'library' }]), 'library');
  assert.deepEqual(L.SCREEN_SORTS.latest, ['added']);
  assert.deepEqual(L.SCREEN_SORTS.library, ['title', 'author', 'added', 'progress']);
});

test('bookPlace: author and folder of a Library row', () => {
  assert.equal(L.bookPlace({ authors: 'Ann', dir: 'A/B' }), 'Ann · A › B');
  assert.equal(L.bookPlace({ authors: null, dir: '' }), 'Folders');
});

test('isBookScope: searches whose results are books', () => {
  assert.deepEqual(['folder', 'seriesBooks', 'library', 'series', 'authors'].map(L.isBookScope), [true, true, true, false, false]);
  assert.deepEqual(L.searchScopeRow({ scope: 'library' }), { local: null, canWiden: false });
});
