// Pure UI rules, tested on the host with node --test.
import { foldText } from '../data/sql.mjs';
import { border, budget, grid, list, size, space, tile } from './theme.mjs';

// Float slack so an exact fit (px() round trip) is not lost to 9.999999.
const fit = (available, each) => Math.max(1, Math.floor(available / each + 1e-6));

// What one page holds. `available` is the page area's height in style units (what onLayout measures,
// same unit as theme.mjs tokens); 0/undefined means not measured yet, so the design budget applies.
// kind: grid (cover tiles), list (book rows), authors (rows + letter headers), search (result rows).
// Headers draw shorter than a row, so counting one as a row slot (pageSections) never overflows.
export function pageLayout(kind, available) {
  const room = available > 0 ? available : budget.content;
  switch (kind) {
    case 'grid': {
      const rows = Math.min(grid.rows, fit(room + grid.rowGap, tile.height + grid.rowGap));
      return { perPage: grid.columns * rows, columns: grid.columns, rows };
    }
    case 'list':
      return { perPage: Math.min(list.rowsPerPage, fit(room, size.listRow)), rowHeight: size.listRow };
    case 'authors':
      return { perPage: fit(room, size.authorRow), rowHeight: size.authorRow };
    case 'search':
      return { perPage: fit(room, size.searchRow), rowHeight: size.searchRow };
    case 'picker':
      return { perPage: fit(room, size.moveRow), rowHeight: size.moveRow };
    default:
      throw new Error(`unknown page kind: ${kind}`);
  }
}

export function pageInfo(total, page, size) {
  const pages = Math.max(1, Math.ceil(total / size));
  const p = Math.min(Math.max(0, page), pages - 1);
  return { page: p, pages, offset: p * size, hasPrev: p > 0, hasNext: p < pages - 1 };
}

const extOf = (path) => (/\.([^./]+)$/.exec(path || '')?.[1] || '').toLowerCase();

const CONVERTIBLE = new Set(['epub', 'cbz']);

// 'native': the stock reader opens it; 'convert': converted to MOBI on first open (Goal 2); null: cannot open.
export function openMode(item) {
  if (item.kind !== 'book') return null;
  if (item.readable === 1) return 'native';
  return CONVERTIBLE.has(extOf(item.path)) ? 'convert' : null;
}

const unsupported = (item) => item.kind === 'book' && item.readable === 0 && !CONVERTIBLE.has(extOf(item.path));

// Rows only: why a book cannot open.
export function supportNote(item) {
  return unsupported(item) ? `Needs ${extOf(item.path).toUpperCase()} support` : null;
}

// What a tile or row shows under the title. NEW means never opened; up next (item.up_next from the series and
// author queries, or ctx.upNext, a path) replaces NEW only: a book already in progress keeps its progress.
// Finished wins over everything; a book that cannot open shows nothing.
export function tileMeta(item, ctx = {}) {
  if (item.kind !== 'book' || unsupported(item)) return { kind: 'none' };
  const p = Number.isFinite(item.progress) ? item.progress : 0;
  if (item.read_state === 'finished' || p >= 0.995) return { kind: 'read', fraction: 1 };
  if (item.last_opened == null && !(p > 0)) {
    return item.up_next || (ctx.upNext != null && ctx.upNext === item.path) ? { kind: 'upNext' } : { kind: 'new' };
  }
  return { kind: 'progress', fraction: p };
}

// Tile caption (SPEC §2.5): `New`, `Read`, `18% read`, `Up next`; a series or author view prefixes `#2.5 · `.
export function tileCaption(meta, number) {
  let text = '';
  if (meta.kind === 'new') text = 'New';
  else if (meta.kind === 'upNext') text = 'Up next';
  else if (meta.kind === 'read') text = 'Read';
  else if (meta.kind === 'progress') text = `${progressLabel(meta.fraction)} read`;
  if (!number) return text;
  return text ? `${number} \u00b7 ${text}` : number;
}

// Trailing caption of a list row (SPEC §2.8): `62%`, `Read`, `New`, `Up next`; a book that cannot open says why.
export function rowCaption(item, meta) {
  if (meta.kind === 'new') return 'New';
  if (meta.kind === 'upNext') return 'Up next';
  if (meta.kind === 'read') return 'Read';
  if (meta.kind === 'progress') return progressLabel(meta.fraction);
  return supportNote(item) || '';
}

// Series row caption (SPEC §2.7): `Author · 6 books, 2 read`; older rows without the D6 aggregates show the count.
export function seriesCaption(r) {
  const count = r.count ?? 0;
  const counts = r.read == null || count === 1 ? plural(count, 'book') : `${plural(count, 'book')}, ${r.read} read`;
  return r.first_author ? `${r.first_author} \u00b7 ${counts}` : counts;
}

// The one-line caption holds this many characters at 26 px in a 288 px tile (measured on the emulator: 23 fit, 24 wrapped).
const TILE_LINE_CHARS = 23;

// Tile caption: the row caption when it fits one line, else the author over the counts, so a wrap never leaves `·`
// at the end of line 1 or `read` alone on line 2 (the tile reserves two caption lines). An author longer than a line
// is left to wrap: author over counts would need three lines.
export function seriesTileCaption(r) {
  const one = seriesCaption(r);
  if (!r.first_author || one.length <= TILE_LINE_CHARS || r.first_author.length > TILE_LINE_CHARS) return one;
  return `${r.first_author}\n${one.slice(r.first_author.length + 3)}`;
}

// Author tile and row caption (SPEC §3.7): `5 books · 1 series`.
export function authorCaption(r) {
  const books = plural(r.count ?? 0, 'book');
  return r.series_count > 0 ? `${books} \u00b7 ${plural(r.series_count, 'series', 'series')}` : books;
}

// The top folder has no name of its own; `Library` is the tab with every book.
export const ROOT_NAME = 'Folders';

// A book's folder as a path of names, without the root (list rows in author detail and Library).
export const dirLine = (dir) => (dir ? breadcrumb(dir).slice(1).map((c) => c.name).join(' \u203a ') : ROOT_NAME);

// Author and folder (Library rows). The row's trailing column shows progress or why the book cannot open.
export const bookPlace = (r) => [r.authors, dirLine(r.dir)].filter(Boolean).join(' \u00b7 ');

// The native Image decodes these; no path, a relative one or another format gets a generated cover.
// A file deleted after indexing still counts as an image here: the JS side cannot stat it.
const COVER_EXT = new Set(['jpg', 'jpeg', 'png', 'gif', 'bmp']);
export const isCoverPath = (path) => typeof path === 'string' && path.trim().startsWith('/') && COVER_EXT.has(extOf(path.trim()));

export function coverKind(item) {
  return item && isCoverPath(item.cover) ? 'image' : 'generated';
}

export function seriesBadge(index) {
  if (index == null || index === '') return null;
  const n = Number(index);
  return Number.isFinite(n) ? `#${n}` : null;
}

// Total items in a folder (D5 `items`, else the direct child count).
export function folderItems(row) {
  return row.items ?? row.child_count ?? 0;
}

// Folder tile and row caption (SPEC §2.6): `14 books`, `1 folder, 1 book`, `Empty`.
// Without the D5 split the mix is unknown, so the total reads as items.
export function folderMeta(row) {
  if (row.subfolders != null && row.books != null) return countsText(row.subfolders, row.books);
  const n = folderItems(row);
  return n ? plural(n, 'item') : 'Empty';
}

export function stemOf(filename) {
  const i = filename.lastIndexOf('.');
  return i > 0 ? filename.slice(0, i) : filename;
}

export function parseAuthors(text) {
  const list = (text || '').split(/\s*(?:&|;|\band\b)\s*/).map((s) => s.trim()).filter(Boolean);
  return list.length ? list : null;
}

export function parseIndex(text) {
  const t = (text || '').trim();
  if (!t) return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : NaN;
}

// The tab bar, in order.
export const TABS = [['recent', 'Recent'], ['latest', 'Latest'], ['folders', 'Folders'], ['series', 'Series'], ['authors', 'Authors'], ['library', 'Library']];

const TAB_ROOT = {
  recent: { name: 'recent' },
  latest: { name: 'latest' },
  folders: { name: 'folder', path: '' },
  series: { name: 'series' },
  authors: { name: 'authors' },
  library: { name: 'library' },
};

// Patches the top entry; the same stack when nothing changes, so a save on every render cannot loop.
function patchTop(stack, patch) {
  const top = stack[stack.length - 1];
  if (!patch || Object.keys(patch).every((k) => top[k] === patch[k])) return stack;
  return [...stack.slice(0, -1), { ...top, ...patch }];
}

// 'save' stores the top screen's {page} on its entry, so Back to it finds them there.
export function navReducer(stack = [TAB_ROOT.folders], action) {
  switch (action.type) {
    case 'tab':
      return [TAB_ROOT[action.tab]];
    case 'save':
      return patchTop(stack, action.patch);
    case 'push':
      return [...patchTop(stack, action.save), action.screen];
    case 'replace':
      return [...stack.slice(0, -1), action.screen];
    // A screen already in the stack is returned to (what lies above it goes), so a menu loop cannot stack the same page twice.
    case 'open': {
      const at = stack.map((e) => e.name).lastIndexOf(action.screen.name);
      return at < 0 ? [...patchTop(stack, action.save), action.screen] : [...stack.slice(0, at), action.screen];
    }
    case 'back':
      return stack.length > 1 ? stack.slice(0, -1) : stack;
    case 'backWith': {
      if (stack.length < 2) return stack;
      const rest = stack.slice(0, -1);
      return [...rest.slice(0, -1), { ...rest[rest.length - 1], ...action.patch }];
    }
    default:
      return stack;
  }
}

export function tabOf(stack) {
  return Object.keys(TAB_ROOT).find((t) => TAB_ROOT[t].name === stack[0].name);
}

// Screens that replace the page: no tab bar, a dialog bar instead (SPEC §0.7).
const DIALOG_SCREENS = new Set(['actions', 'edit', 'move', 'settings', 'syncSettings', 'syncOptions', 'startAtBoot', 'syncCopy', 'readest', 'readestLibrary']);
export const isDialogScreen = (screen) => DIALOG_SCREENS.has(screen.name);

export function isStorePath(path) {
  return path === 'Downloads' || (path || '').startsWith('Downloads/');
}

export function parentOf(path) {
  const i = path.lastIndexOf('/');
  return i < 0 ? '' : path.slice(0, i);
}

const SYNC_EXTS = new Set(['epub', 'mobi']);
const LABELS = { move: 'Move to…', rename: 'Rename', series: 'Set series', authors: 'Set authors', push: 'Push progress', pull: 'Pull progress', link: 'Sync copy' };

// sync: KOSync is on; EPUBs and MOBIs then also get Push progress, Pull progress and Sync copy.
export function actionsFor(item, { scanning, sync } = {}) {
  const store = item.kind === 'store' || item.store === 1 || isStorePath(item.path);
  let ids;
  if (item.kind === 'book') {
    ids = store ? ['series', 'authors'] : ['move', 'rename', 'series', 'authors'];
    if (sync && !store && SYNC_EXTS.has(extOf(item.path))) ids = [...ids, 'push', 'pull', 'link'];
  } else if (item.kind === 'folder' && !store) ids = ['move', 'rename'];
  else ids = [];
  return ids.map((id) => ({ id, label: LABELS[id], enabled: !scanning }));
}

// item: what is being moved; null when only a location is being chosen (New folder's Change…).
export function pickerFolders(rows, item) {
  const under = (p, root) => p === root || p.startsWith(root + '/');
  return rows.filter((r) => !isStorePath(r.path) && !(item && item.kind === 'folder' && under(r.path, item.path)));
}

const STORE = 'Downloads/Items01';

// The store's Downloads parent is hidden at the root, so its crumbs collapse to Folders > Kindle Store.
export function breadcrumb(path) {
  const crumbs = [{ name: ROOT_NAME, path: '' }];
  if (!path) return crumbs;
  const store = path === STORE || path.startsWith(STORE + '/');
  const rest = store ? path.slice(STORE.length + 1) : path;
  if (store) crumbs.push({ name: 'Kindle Store', path: STORE });
  if (!rest) return crumbs;
  const base = store ? STORE + '/' : '';
  const parts = rest.split('/');
  parts.forEach((name, i) => crumbs.push({ name, path: base + parts.slice(0, i + 1).join('/') }));
  return crumbs;
}

// Launch: the very first scan, else a refresh (the indexer scans only when the documents tree changed, and
// never while the device is asleep), at most once a minute however often the tab remounts.
export const REFRESH_MIN_GAP_S = 60;

export function launchAction(lastScanAt, lastRefreshAt, nowS) {
  if (lastScanAt == null) return 'first-scan';
  if (lastRefreshAt == null) return 'refresh';
  const gap = nowS - lastRefreshAt;
  return gap < 0 || gap >= REFRESH_MIN_GAP_S ? 'refresh' : 'none';
}

export function refreshSummary(r) {
  return r && r.mode === 'scan' ? scanSummary(r) : '';
}

export function refreshChanged(r) {
  if (!r) return false;
  if (r.mode === 'quick') return r.changed > 0;
  return r.mode === 'scan' && scanSummary(r) !== '';
}

export function scanSummary(r) {
  return [['added', 'added'], ['updated', 'updated'], ['moved', 'moved'], ['removed', 'removed'], ['skipped', 'unreadable']]
    .filter(([k]) => r[k] > 0).map(([k, label]) => `${r[k]} ${label}`).join(', ');
}

// Author detail: insert a header row wherever the series changes; books without a series come last.
// A series header links to the series and counts the author's books in it; `Other books` does neither.
export function withSeriesHeaders(rows) {
  const out = [];
  let current;
  let at = -1;
  const close = () => {
    if (at < 0) return;
    const group = out.slice(at + 1);
    const read = group.filter((r) => tileMeta(r).kind === 'read').length;
    const head = out[at];
    out[at] = { ...head, count: head.series ? `${plural(group.length, 'book')} \u00b7 ${read} read` : plural(group.length, 'book') };
  };
  for (const r of rows) {
    const s = r.series || null;
    if (s !== current) {
      close();
      at = out.length;
      out.push({ kind: 'header', name: s || 'Other books', series: s });
      current = s;
    }
    out.push(r);
  }
  close();
  return out;
}

// Edit form -> [indexer command, args]. Throws Error(message) for input the user must fix.
export function editCommand(kind, item, { text = '', index = '', folder = '' } = {}) {
  const value = text.trim();
  switch (kind) {
    case 'rename':
    case 'mkdir':
      if (!value) throw new Error('Name cannot be empty');
      if (kind === 'mkdir') return ['mkdir', [folder, value]];
      return item.kind === 'folder' ? ['rename-folder', [item.path, value]] : ['rename', [item.path, value]];
    case 'series': {
      if (!value) return ['set-series', [item.path, '-']];
      const n = parseIndex(index);
      if (Number.isNaN(n)) throw new Error('Series number must be a number');
      return ['set-series', [item.path, value, ...(n == null ? [] : [String(n)])]];
    }
    case 'authors': {
      const list = parseAuthors(value);
      return ['set-authors', [item.path, list ? JSON.stringify(list) : '-']];
    }
    default:
      throw new Error(`unknown edit: ${kind}`);
  }
}

export function moveCommand(item, dest) {
  return item.kind === 'folder' ? ['move-folder', [item.path, dest]] : ['move', [item.path, dest]];
}

// Cover paths for a folder/series/author tile mosaic; sqlite3 -json returns the array as a string.
export function mosaicCovers(item) {
  try {
    const v = JSON.parse(item.covers);
    return Array.isArray(v) ? v.filter((c) => typeof c === 'string' && c).slice(0, 4) : [];
  } catch {
    return [];
  }
}

// Sort options per screen, first is the default. Values match the sql.mjs order tables.
export const SCREEN_SORTS = {
  recent: ['recent'],
  latest: ['added'],
  library: ['title', 'author', 'added', 'progress'],
  folder: ['title', 'author', 'added', 'progress'],
  series: ['name', 'count'],
  authors: ['last', 'first', 'books'],
  seriesBooks: ['number', 'title'],
  authorBooks: ['series', 'title'],
};

export const SORT_LABEL = { title: 'Title', author: 'Author', recent: 'Recent', added: 'Recently added', progress: 'Progress', name: 'Name', count: 'Books', series: 'Series',
  last: 'Last name', first: 'First name', books: 'Books', number: 'Number' };

// Sorts stored before a screen's list changed: the author list's `count` is now `books`, the series' `series` is `number`.
const SORT_RENAMED = { count: 'books', series: 'number' };

export function validSort(sorts, sort) {
  if (sorts.includes(sort)) return sort;
  return sorts.includes(SORT_RENAMED[sort]) ? SORT_RENAMED[sort] : sorts[0];
}

export function nextSort(sorts, sort) {
  const i = sorts.indexOf(sort);
  return i < 0 ? sorts[0] : sorts[(i + 1) % sorts.length];
}

// Last page shown per screen for this session, so Back and the breadcrumb return to it.
export function createPageMemory() {
  const pages = new Map();
  return {
    get: (key) => pages.get(key) ?? 0,
    set: (key, page) => (page ? pages.set(key, page) : pages.delete(key)),
  };
}

// The page a screen opens on: the one saved on its nav entry (Back), else this session's memory (tab switch).
export function startPage(screen, memory, key) {
  if (screen && screen.page != null) return screen.page;
  return key ? memory.get(key) : 0;
}

// Pages to prefetch next to the shown one: the next first (the likelier turn), then the previous.
export function neighbourPages(page, total, size) {
  if (!(size > 0)) return [];
  const pages = Math.ceil(total / size);
  return [page + 1, page - 1].filter((p) => p >= 0 && p < pages);
}

// Rows of prefetched pages, keyed by their SQL. clear() starts a new epoch: answers to queries sent before it
// (old sort, refreshKey bump) are dropped by put().
export function createPageCache() {
  let rows = new Map();
  let epoch = 0;
  return {
    epoch: () => epoch,
    get: (sql) => rows.get(sql),
    put: (sql, value, at) => { if (at === epoch) rows.set(sql, value); },
    keep: (sqls) => { for (const k of [...rows.keys()]) if (!sqls.includes(k)) rows.delete(k); },
    clear: () => { epoch += 1; rows = new Map(); },
  };
}

const sameRows = (a, b) => a === b || JSON.stringify(a) === JSON.stringify(b);

export const INDEXING = 'Indexing your library…';

// What an empty page says: nothing while loading, the error if the fetch failed, indexing during a scan.
export function emptyMessage({ loading, rows, emptyText, scanning, error }) {
  if (loading || rows.length) return null;
  if (error) return error;
  if (scanning) return INDEXING;
  return emptyText || null;
}

// Sections [{title, rows, head?}] -> pages of at most `capacity` units. A title draws a header that costs `header` and
// is never the last on a page; a section continued on the next page repeats its header as `<title> (cont.)`.
// Each row costs `item`. title null: no header. A header needs room for itself and one row, else it is dropped.
// head: extra fields of the header row (a link target, a count).
function paginate(sections, capacity, header, item) {
  const EPS = 1e-6;
  const pages = [[]];
  let used = 0;
  for (const { title, rows, head } of sections) {
    const titled = title != null && capacity + EPS >= header + item;
    let first = true;
    for (let i = 0; i < rows.length;) {
      let cur = pages[pages.length - 1];
      if (cur.length && used + (titled ? header : 0) + item > capacity + EPS) {
        pages.push((cur = []));
        used = 0;
      }
      if (titled) {
        cur.push(first ? { kind: 'header', ...head, name: title } : { kind: 'header', ...head, name: `${title} (cont.)`, cont: true });
        used += header;
      }
      const n = Math.max(1, Math.min(Math.floor((capacity - used + EPS) / item), rows.length - i));
      cur.push(...rows.slice(i, i + n));
      used += n * item;
      i += n;
      first = false;
    }
  }
  return pages;
}

// List pages: every row and every header is one slot of `perPage` (a header draws shorter than a row, so this never overflows).
export const pageSections = (sections, perPage) => paginate(sections, perPage, 1, 1);

// Cover pages: books fill rows of `columns`, a page holds whole rows. capacity, header and row are heights in one unit.
export function pageRows(sections, capacity, { header, row, columns }) {
  const lines = sections.map((s) => {
    const rows = [];
    for (let i = 0; i < s.rows.length; i += columns) rows.push(s.rows.slice(i, i + columns));
    return { ...s, rows };
  });
  return paginate(lines, capacity, header, row).map((page) => page.flatMap((x) => (Array.isArray(x) ? x : [x])));
}

// Flat rows with {kind: 'header', name} rows -> sections; rows before the first header get title null.
// Other fields of a header row (series, count, letter) travel as `head`.
export function sectionsOf(rows) {
  const out = [];
  for (const r of rows) {
    if (r.kind === 'header') {
      const { kind, name, ...head } = r;
      out.push(Object.keys(head).length ? { title: name, rows: [], head } : { title: name, rows: [] });
    } else {
      if (!out.length) out.push({ title: null, rows: [] });
      out[out.length - 1].rows.push(r);
    }
  }
  return out;
}

// The status hint on a page that is followed by a new section: `Next page: Other books (2)`.
export function nextPageHint(pages, page) {
  const next = pages[page + 1];
  if (!next || !next.length || next[0].kind !== 'header') return null;
  const end = next.findIndex((r, i) => i > 0 && r.kind === 'header');
  const count = (end < 0 ? next.length : end) - 1;
  return `Next page: ${next[0].name.replace(/ \(cont\.\)$/, '')} (${count})`;
}

// First character of a name filed under A-Z (accents folded), else `#`; other alphabets keep their own letter.
function initialOf(text) {
  const ch = foldText(String(text).trim()).charAt(0);
  return ch.toUpperCase() !== ch.toLowerCase() ? ch.toUpperCase() : '#';
}

// Authors pager label: first and last initial on the page, e.g. `A–H`; digits and symbols file under `#`.
export function pageRangeLabel(rows, keyOf = (r) => r.sort_key ?? r.author ?? r.name ?? '') {
  if (!rows.length) return '';
  const first = initialOf(keyOf(rows[0]));
  const last = initialOf(keyOf(rows[rows.length - 1]));
  return first === last ? first : `${first}–${last}`;
}

// ---- Authors: letter headers and the A–Z rail ----

// D9: letter -> index of the page holding its header, from the pages themselves (headers count as row slots there).
export function letterPages(pages) {
  const out = {};
  pages.forEach((page, i) => {
    for (const r of page) if (r.kind === 'header' && !r.cont && !(r.name in out)) out[r.name] = i;
  });
  return out;
}

// Pages cut in SQL for a list with section headers (the Authors list), from the sections' row counts, e.g. the runs of
// authorLetters: sections [{title, n, head?}] -> [{offset, count, items}], where [offset, offset + count) are the rows to
// fetch for the page and items the page as drawn: header rows (a section continued from the page before repeats its header
// as `<title> (cont.)`) and the numbers of its rows. Headers count as row slots, exactly as in pageSections.
export function planPages(sections, perPage) {
  let row = 0;
  const pages = pageSections(sections.map((s) => ({ title: s.title, head: s.head, rows: Array.from({ length: s.n }, () => row++) })), perPage);
  return pages.map((items) => {
    const first = items.find((r) => r.kind !== 'header');
    return { offset: first === undefined ? 0 : first, count: items.filter((r) => r.kind !== 'header').length, items };
  });
}

// The fetched rows of one planned page between its header rows. Headers left without rows (the list shrank since the
// plan) are dropped.
export function withPlanHeaders(rows, items) {
  const out = [];
  let at = 0;
  let head = null;
  for (const it of items) {
    if (it.kind === 'header') {
      head = it;
    } else if (at < rows.length) {
      if (head) out.push(head);
      head = null;
      out.push(rows[at]);
      at += 1;
    }
  }
  return out;
}

// The letter a page opens on; a continued section's header counts.
export function pageFirstLetter(page) {
  return page.length && page[0].kind === 'header' ? page[0].name.charAt(0) : null;
}

const RAIL_PAIRS = Array.from({ length: 13 }, (_, i) => [String.fromCharCode(65 + 2 * i), String.fromCharCode(66 + 2 * i)]);

// Two letters to a cell, so every cell is a 112 px target. page: the first letter of the pair that has authors (null:
// neither does, the cell is disabled). current: the cell of the current page's first letter (`#` files under the first).
export function railCells(pages, currentLetter) {
  return RAIL_PAIRS.map((letters, i) => {
    const has = letters.find((l) => l in pages);
    return { label: `${letters[0]}\u2013${letters[1]}`, letters, page: has ? pages[has] : null, disabled: !has,
      current: letters.includes(currentLetter) || (i === 0 && currentLetter === '#') };
  });
}

// Paging state machine for usePaged. page: requested; shownPage: the page whose rows are on screen.
export function pagingInit(page = 0) {
  return { page, shownPage: 0, rows: [], total: 0, loading: true, error: null, backedOff: false };
}

// A failed load keeps `page` (the request) so tapping again retries it; the label shows shownPage.
export function pagingReducer(s, a) {
  switch (a.type) {
    case 'go':
      if (a.page === s.page && !s.error) return s;
      // Prefetched rows show at once; usePaged still refetches the page and applies any change.
      if (a.rows && a.rows.length) {
        return { ...s, page: a.page, rows: a.rows, total: a.rows[0].total, shownPage: a.page, loading: false, error: null,
          backedOff: false };
      }
      return { ...s, page: a.page, loading: true, error: null, backedOff: false };
    case 'reset':
      return { ...s, page: 0, loading: true, backedOff: false };
    case 'loaded':
      // A refetch that matches what is shown changes nothing, so the page does not re-render.
      if (!s.loading && !s.error && s.shownPage === s.page && sameRows(s.rows, a.rows)) return s;
      // Past the end (items removed since the page was remembered): one page back, then the first.
      if (!a.rows.length && s.page > 0) return { ...s, page: s.backedOff ? 0 : s.page - 1, loading: true, backedOff: true };
      return { ...s, rows: a.rows, total: a.rows.length ? a.rows[0].total : 0, shownPage: s.page, loading: false,
        error: null, backedOff: false };
    case 'failed':
      return { ...s, loading: false, error: a.error };
    default:
      return s;
  }
}

// Shows `next` at once; puts `prev` back and rethrows if the write fails, unless a newer write
// has started since (its own outcome decides what stays shown).
export async function optimisticWrite(set, prev, next, write, isLatest = () => true) {
  set(next);
  try {
    await write();
  } catch (e) {
    if (isLatest()) set(prev);
    throw e;
  }
}

// Launch tab from the hasRecent query: a busy index still means the user has history.
export function launchTab({ rows, error }) {
  if (error) return error.code === 'busy' ? 'recent' : 'folders';
  return rows.length ? 'recent' : 'folders';
}

// The one app-wide reader watcher. The page stays mounted while the reader (started from here or from the stock Library) is
// open, so a refresh must follow every reader pause. Each round blocks in client.waitReaderPaused (a lipc wait, no CPU), lets
// the reader write its state file (settleMs), runs the quick refresh, reports it through onPaused({ changed, extra }), then
// waits again. start() is idempotent: there is never more than one loop. attach(extra) hands a KoKindle-started book's close
// work (the sync push) to the pause being waited on; one attached after that pause rides the next. A round that ends without
// a pause after at least minRoundMs (the 6 h bound) carries the extra to the next round; one that ended sooner (lipc failing)
// drops it and backs off retryMs so a broken lipc cannot spin. The loop ends when alive() turns false (unmount) or on stop(), and never restarts.
export function createReaderWatch({ client, alive, onPaused, settleMs = 3000, retryMs = 30000, minRoundMs = 5000,
  now = Date.now, wait = (ms) => new Promise((ok) => setTimeout(ok, ms)) }) {
  let running = false;
  let stopped = false;
  let waiting = false;
  let extra;
  let queued;
  const live = () => !stopped && alive();

  async function round() {
    extra = queued;
    queued = undefined;
    const started = now();
    waiting = true;
    let paused = false;
    try { paused = await client.waitReaderPaused(); } catch { paused = false; }
    waiting = false;
    if (!live()) return;
    if (!paused) {
      if (now() - started < minRoundMs) {
        extra = undefined;
        await wait(retryMs);
      } else if (queued === undefined) {
        queued = extra;  // the 6 h bound ran out under a book opened late in it: its pause is still to come
      }
      extra = undefined;
      return;
    }
    const mine = extra;
    extra = undefined;
    // The clocks of the pause itself: the settle wait and the refresh that follow are not reading time.
    let closed;
    if (mine) {
      closed = { at: Math.floor(now() / 1000), uptime: null };
      try { if (client.uptime) closed.uptime = await client.uptime(); } catch { /* the indexer falls back */ }
    }
    await wait(settleMs);
    if (!live()) return;
    let changed = false;
    try {
      // refresh, not progress: it also picks up native books' progress from the stock catalogue.
      changed = refreshChanged(await client.run('refresh'));
    } catch { changed = false; }
    if (!live()) return;
    try { await onPaused(mine ? { changed, extra: mine, closed } : { changed, extra: mine }); } catch { /* the loop goes on */ }
  }

  async function loop() {
    try {
      while (live()) await round();
    } finally { running = false; }
  }

  return {
    start() {
      if (running || !live()) return;
      running = true;
      loop();
    },
    attach(next) {
      if (!live()) return;
      if (waiting) extra = next; else queued = next;
      this.start();
    },
    stop() { stopped = true; },
  };
}

// Progress text next to a bar: 'Read' only when finished; anything short of 1 caps at 99%.
export function progressLabel(fraction) {
  const f = Number.isFinite(fraction) ? fraction : 0;
  if (f >= 1) return 'Read';
  return `${Math.min(99, Math.max(0, Math.round(f * 100)))}%`;
}

// SPEC §2.10, one slot: opening beats a message, a message beats indexing. A busy (sticky) message is
// progress text, so it draws as indexing. Times are seconds.
export function statusState({ message, busy, scanning, scanDone, scanTotal, opening, idleText, error }) {
  if (opening) return { kind: 'opening', text: opening };
  if (message && !busy) return error ? { kind: 'message', text: message, error: true } : { kind: 'message', text: message };
  if (scanning || (message && busy)) {
    const base = (busy && message) || INDEXING;
    if (!scanning || !(scanTotal > 0)) return { kind: 'indexing', text: base };
    const done = Math.min(Math.max(0, scanDone || 0), scanTotal);
    return { kind: 'indexing', text: `${base} ${done} of ${scanTotal}`, progress: done / scanTotal };
  }
  return { kind: 'idle', text: idleText || '' };
}

// Age of a past time in seconds; a future time (clock moved) reads 'just now'.
export function relTime(ts, now) {
  if (ts == null) return null;
  const age = now - ts;
  if (age < 60) return 'just now';
  if (age < 3600) return `${Math.floor(age / 60)} min ago`;
  if (age < 86400) return `${Math.floor(age / 3600)} h ago`;
  if (age < 2 * 86400) return 'yesterday';
  return `${Math.floor(age / 86400)} days ago`;
}

export function plural(n, one, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

export function countsText(folders, books) {
  const parts = [folders && plural(folders, 'folder'), books && plural(books, 'book')].filter(Boolean);
  return parts.length ? parts.join(', ') : 'Empty';
}

export function withIndexed(text, indexed) {
  return [text, indexed].filter(Boolean).join(' · ');
}

// ---- Forms, move picker, book and folder actions (SPEC §2.4, §2.12, §3.9-§3.11, §3.14) ----

export const FORBIDDEN_LINE = 'Not allowed: / \\ : * ? " < > |';

const FORBIDDEN = '/\\:*?"<>|';

// The indexer's name rules (fsops._check_name), so most mistakes show while typing. The clash check needs the
// disk: the indexer's check-name does that. whole: a full entry name (folder), not a book's stem.
export function nameProblem(name, { whole = true } = {}) {
  if (!name.trim()) return 'Enter a name';
  if (name === '.' || name === '..') return "Names can't be . or ..";
  for (const c of name) {
    if (FORBIDDEN.includes(c)) return `Names can't contain ${c}`;
    const n = c.charCodeAt(0);
    if (n < 32 || n === 127) return "Names can't contain control characters";
  }
  if (name.startsWith('.')) return "Names can't start with a dot";
  if (name.endsWith('.sdr')) return "Names can't end with .sdr";
  if (whole && /[ .]$/.test(name)) return "Names can't end with a space or a dot";
  return null;
}

// Form state for a name field. remote: {text, message} from the indexer's check-name, valid for that text only.
// Save needs a non-empty valid name that differs from the starting one (SPEC §2.4); an empty field shows no error.
export function nameForm({ text, initial = '', whole = true, remote = null }) {
  const value = text.trim();
  const problem = value ? nameProblem(value, { whole }) : null;
  const refused = remote && remote.text === value ? remote.message : null;
  const error = problem || refused || null;
  const valid = value !== '' && !error;
  const changed = value !== initial.trim();
  return { value, error, valid, changed, canSave: valid && changed };
}

// The dry run of the command a name form would send (indexer check-name); null for forms without a name check.
export function checkNameCommand(kind, item, opts) {
  if (kind !== 'rename' && kind !== 'mkdir') return null;
  const [command, [target, name]] = editCommand(kind, item, opts);
  return ['check-name', [command, target, name]];
}

// Counts for the status line. The Kindle Store row is not a folder of the user's (SPEC §3.2).
export function folderCounts(row, total) {
  const all = (row && row.folders) || 0;
  const stores = (row && row.stores) || 0;
  return { folders: Math.max(0, all - stores), books: Math.max(0, (total || 0) - all) };
}

// A press does nothing while the control is disabled or input is blocked (SPEC §2.10: Opening blocks input).
export const pressAllowed = ({ disabled, blocked } = {}) => !disabled && !blocked;

export const inputBlocked = (opening) => Boolean(opening);

const lastName = (path) => breadcrumb(path).slice(-1)[0].name;

export const locationText = (path) => breadcrumb(path).map((c) => c.name).join(' \u203a ');

const itemTitle = (item) => (item.kind === 'folder' ? item.name : item.title || stemOf(item.filename || item.name || ''));

export const movedMessage = (item, dest) => `Moved "${itemTitle(item)}" to ${lastName(dest)}`;
export const renamedMessage = (name) => `Renamed to "${name}"`;
export const createdMessage = (name) => `Created "${name}"`;

export const subfolderText = (n) => (n > 0 ? plural(n, 'subfolder') : 'No subfolders');

// item null: choosing a location only. The primary is off on the item's own folder (nothing to move).
export function pickerPrimary({ item, at }) {
  const name = lastName(at);
  if (!item) return { label: `Use ${name}`, disabled: false };
  return { label: `Move to ${name}`, disabled: at === parentOf(item.path) };
}

export const pickerTitle = (item) => (item ? `Move \u201c${itemTitle(item)}\u201d` : 'Choose location');

const extOfName = (filename) => {
  const i = filename.lastIndexOf('.');
  return i > 0 ? filename.slice(i) : '';
};

// Copy and starting value of the Rename and New folder forms. `folder`: the parent for a new folder.
export function formSpec(kind, item, folder = '') {
  if (kind === 'mkdir') {
    return { title: 'New folder', subtitle: `In ${lastName(folder)}`, label: 'Folder name', primary: 'Create', initial: '', ext: null,
      whole: true, hint: null };
  }
  if (kind !== 'rename') return undefined;
  if (item.kind === 'folder') {
    return { title: 'Rename folder', subtitle: item.name, label: 'Folder name', primary: 'Save', initial: item.name, ext: null,
      whole: true, hint: `This renames the folder on the Kindle, in ${locationText(parentOf(item.path))}.` };
  }
  const filename = item.filename || item.name;
  const ext = extOfName(filename);
  return { title: 'Rename file', subtitle: [item.title, item.authors].filter(Boolean).join(' \u00b7 ') || stemOf(filename),
    label: 'File name', primary: 'Save', initial: stemOf(filename), ext: ext || null, whole: false,
    hint: `This renames the file on the Kindle, in ${locationText(parentOf(item.path))}.${ext ? ` The extension stays ${ext}.` : ''}` };
}

const seriesLine = (item) => {
  if (!item.series) return null;
  const n = seriesBadge(item.series_index);
  return n ? `${item.series} \u00b7 ${n}` : item.series;
};

// Action rows of the Book and Folder actions dialog (SPEC §3.9): label, current value, icon name.
const ROW_ICON = { move: 'folder', rename: 'listView', series: 'series', authors: 'authors', push: 'up', pull: 'refresh', link: 'refresh' };

export function actionRows(item, { scanning, sync, link } = {}) {
  const folder = item.kind === 'folder';
  return actionsFor(item, { scanning, sync }).map((a) => {
    let value = '';
    if (a.id === 'push') value = 'Send this position to the sync server';
    else if (a.id === 'pull') value = 'Open at the position from the sync server';
    else if (a.id === 'link') value = link && link.linked ? 'Linked to another copy' : 'Not linked';
    if (a.id === 'move') value = `Now in ${locationText(parentOf(item.path || ''))}`;
    else if (a.id === 'rename') value = folder ? item.name : item.filename || item.name || '';
    else if (a.id === 'series') value = seriesLine(item) || 'Not in a series';
    else if (a.id === 'authors') value = item.authors || 'No authors';
    return { ...a, label: a.id === 'rename' && !folder ? 'Rename file' : a.label, value, icon: ROW_ICON[a.id] };
  });
}

// Detail lines of the Book actions card: Series, Progress, File ("converted" when a cached copy opens instead).
export function bookDetails(item, converted) {
  const meta = tileMeta(item);
  let progress = '\u2013';
  if (meta.kind === 'read') progress = 'Read';
  else if (meta.kind === 'progress') progress = progressLabel(meta.fraction);
  else if (meta.kind === 'new' || meta.kind === 'upNext') progress = 'Not started';
  const file = item.filename || item.name || '';
  return [['Series', seriesLine(item) || 'None'], ['Progress', progress], ['File', converted ? `${file} \u00b7 converted` : file]];
}

// ---- Series and author detail summaries ----

const firstAuthor = (rows) => {
  const byNumber = [...rows].sort((a, b) => (a.series_index == null) - (b.series_index == null) || a.series_index - b.series_index
    || String(a.title).localeCompare(String(b.title)));
  for (const r of byNumber) {
    const list = parseAuthors(r.authors);
    if (list) return list[0];
  }
  return null;
};

const readCount = (rows) => rows.filter((r) => tileMeta(r).kind === 'read').length;

// `Martha Wells · 6 books · 2 read` under the series name (SPEC §3.6).
export function seriesSummary(rows) {
  if (!rows.length) return '';
  const author = firstAuthor(rows);
  return [author, plural(rows.length, 'book'), `${readCount(rows)} read`].filter(Boolean).join(' · ');
}

// `8 books · 1 series · 2 read` under the author's name (SPEC §3.8).
export function authorSummary(rows) {
  if (!rows.length) return '';
  const series = new Set(rows.map((r) => r.series).filter(Boolean)).size;
  return [plural(rows.length, 'book'), series ? plural(series, 'series', 'series') : null, `${readCount(rows)} read`].filter(Boolean).join(' · ');
}

// ---- Set series and Set authors (SPEC §3.12, §3.13) ----

// Number stepper: whole steps from whatever is typed (decimals kept), never below 0; nothing typed starts at 0.
export function stepIndex(value, delta) {
  const v = Number.isFinite(value) ? value : 0;
  return Math.max(0, Math.round((v + delta) * 1000) / 1000);
}

// Splits `text` around the typed query, matched like the SQL search (case and accents folded): [{t}, {t, b: true}, {t}].
export function highlight(text, query) {
  const chars = [...String(text ?? '')];
  if (!chars.length) return [];
  const q = foldText(String(query ?? '').trim());
  if (!q) return [{ t: chars.join('') }];
  let folded = '';
  const from = [];
  chars.forEach((ch, i) => {
    const f = foldText(ch);
    for (let k = 0; k < f.length; k += 1) from.push(i);
    folded += f;
  });
  const at = folded.indexOf(q);
  if (at < 0) return [{ t: chars.join('') }];
  const start = from[at];
  const end = from[at + q.length - 1] + 1;
  return [{ t: chars.slice(0, start).join('') }, { t: chars.slice(start, end).join(''), b: true }, { t: chars.slice(end).join('') }]
    .filter((s) => s.t);
}

// The saved form of an author list; parseAuthors reads it back.
export const authorsToString = (list) => (list || []).join(' & ');

const sameName = (a, b) => foldText(a.trim()) === foldText(b.trim());

// Adds typed names (`A & B` is two) at the end, skipping any already there. exact: a picked suggestion, kept as one name.
export function addAuthors(list, typed, { exact = false } = {}) {
  const names = exact ? [String(typed).trim()].filter(Boolean) : parseAuthors(typed) || [];
  const out = [...list];
  for (const n of names) if (!out.some((a) => sameName(a, n))) out.push(n);
  return out.length === list.length ? list : out;
}

export function removeAuthor(list, index) {
  return index >= 0 && index < list.length ? list.filter((_, i) => i !== index) : list;
}

// Valid: at least one author. Changed: another list or order than the book has. saved: the string that is written.
export function authorsForm(list, item) {
  const initial = parseAuthors(item.authors) || [];
  const valid = list.length > 0;
  const changed = JSON.stringify(list) !== JSON.stringify(initial);
  return { valid, changed, canSave: valid && changed, saved: authorsToString(list) };
}

// The chips go as a JSON list, so a name containing "and" or "&" is not split again.
export function authorsCommand(item, list) {
  if (!list.length) throw new Error('Add at least one author');
  return ['set-authors', [item.path, JSON.stringify(list)]];
}

// Series field + number text vs the book. An empty series takes the book out of its series (the number is ignored).
export function seriesForm({ text, index, item }) {
  const value = text.trim();
  const n = parseIndex(index);
  const was = (item.series || '').trim();
  if (!value) return { valid: true, changed: was !== '', canSave: was !== '', error: null };
  if (Number.isNaN(n)) return { valid: false, changed: true, canSave: false, error: 'Series number must be a number' };
  const had = item.series_index ?? null;
  const changed = value !== was || n !== had;
  return { valid: true, changed, canSave: changed, error: null };
}

// What picking a suggestion sets: an existing series pre-fills its next free number, a new one keeps the number typed.
export function pickSeries(row, index) {
  if (row.kind === 'new') return { text: row.text, index };
  return { text: row.series, index: row.next_free != null ? String(row.next_free) : index };
}

const NEW_KEY = '\u0000new';

// D11 rows -> suggestion rows: the match with its meta, then `New series "<typed>"` unless that name exists.
export function seriesSuggestRows(rows, typed) {
  const t = typed.trim();
  const out = rows.map((r) => ({ kind: 'item', key: r.series, series: r.series, text: r.series,
    meta: `${plural(r.count, 'book')} · next free #${r.next_free}`, next_free: r.next_free }));
  if (t && !rows.some((r) => sameName(r.series, t))) out.push({ kind: 'new', key: NEW_KEY, text: t, label: `New series “${t}”` });
  return out;
}

// chips: the names already on the book; they are not offered again, and a typed duplicate gets no New row.
export function authorSuggestRows(rows, typed, chips = []) {
  const t = typed.trim();
  const taken = (name) => chips.some((c) => sameName(c, name));
  const out = rows.filter((r) => !taken(r.author)).map((r) => ({ kind: 'item', key: r.author, text: r.author, meta: plural(r.count, 'book') }));
  if (t && !taken(t) && !rows.some((r) => sameName(r.author, t))) out.push({ kind: 'new', key: NEW_KEY, text: t, label: `New author “${t}”` });
  return out;
}

// Second line of the Set series / Set authors form bar.
export function formSubtitle(kind, item) {
  const title = item.title || stemOf(item.filename || item.name || '');
  if (kind === 'series') return [title, item.authors].filter(Boolean).join(' · ');
  const n = seriesBadge(item.series_index);
  return [title, item.series ? (n ? `${item.series} ${n}` : item.series) : null].filter(Boolean).join(' · ');
}

// The number input shows its text from the left, so the box centres it with left padding: device px, from the
// advance of a 44/500 digit (about 25) and dot (about 12), measured on the emulator.
export function stepperPad(text, inner = 192) {
  const width = [...String(text)].reduce((w, c) => w + (c === '.' ? 12 : 25), 0);
  return Math.max(0, Math.round((inner - width) / 2));
}

// ---- Recent, Search results, Go to page, swipe (Batch C) ----

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const two = (n) => String(n).padStart(2, '0');
const dayStart = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();

// The Recent hero's line (seconds, local time): `Opened today, 01:58`, `Opened yesterday`, else `Opened 23 Nov` (+ year if not this one).
export function openedLabel(ts, now) {
  if (ts == null) return '';
  const d = new Date(ts * 1000);
  const days = Math.round((dayStart(new Date(now * 1000)) - dayStart(d)) / 86400000);
  if (days <= 0) return `Opened today, ${two(d.getHours())}:${two(d.getMinutes())}`;
  if (days === 1) return 'Opened yesterday';
  const base = `Opened ${d.getDate()} ${MONTHS[d.getMonth()]}`;
  return d.getFullYear() === new Date(now * 1000).getFullYear() ? base : `${base} ${d.getFullYear()}`;
}

const KEYPAD_DIGITS = 6;

// Go to page keypad (SPEC §3.15): state {text}; keys '0'-'9', 'back', 'first', 'last'. canGo: 1..max.
// A leading zero is ignored; a value above max can be typed (Go is off), the length is capped.
export function keypad(state, key, max) {
  let text = state.text || '';
  if (/^[0-9]$/.test(key)) {
    if (!(key === '0' && text === '') && text.length < KEYPAD_DIGITS) text += key;
  } else if (key === 'back') text = text.slice(0, -1);
  else if (key === 'first') text = '1';
  else if (key === 'last') text = String(max);
  const n = text ? Number(text) : 0;
  return { text, canGo: n >= 1 && n <= max };
}

// The page index a typed value goes to, or null when Go is off.
export function keypadPage(text, max) {
  const s = keypad({ text }, 'none', max);
  return s.canGo ? Number(text) - 1 : null;
}

// Swipe (D13): the sign of velocity.x is the direction (> 0 Next); never past the first or last page. Pages are 0-based.
export function swipePage(vx, page, pages) {
  if (!(vx > 0 || vx < 0)) return page;
  return Math.min(Math.max(0, page + (vx > 0 ? 1 : -1)), Math.max(0, pages - 1));
}

export const swipeVelocity = (e) => {
  const v = e && e.nativeEvent && e.nativeEvent.velocity && e.nativeEvent.velocity.x;
  return Number.isFinite(v) ? v : 0;
};

// Swipe hint (SPEC §2.11): shown on a screen with more than one page until seen.
export const showHint = (seen, pages) => !seen && pages > 1;
export const hintSeen = (seen, event) => seen || event === 'swipe' || event === 'gotIt' || event === 'tap';

export const resultsLabel = (n) => plural(n, 'result');
export const noResults = (q) => `No results for "${q}"`;

// Search row subtitle (SPEC §3.4): `Wells, Martha · Murderbot #2.5`.
export function searchSubtitle(r) {
  const series = r.series ? (seriesBadge(r.series_index) ? `${r.series} ${seriesBadge(r.series_index)}` : r.series) : '';
  return [r.authors, series].filter(Boolean).join(' · ');
}

// Searches whose results are books; the others list series or authors.
const BOOK_SCOPES = new Set(['folder', 'seriesBooks', 'library']);
export const isBookScope = (scope) => BOOK_SCOPES.has(scope);

// The scope row of a search: `local` is the current-scope label (null: no toggle), canWiden: Whole library is a choice.
export function searchScopeRow(screen) {
  if (screen.scope === 'folder') {
    return { local: `In ${screen.folder ? lastName(screen.folder) : ROOT_NAME}`, canWiden: Boolean(screen.folder) };
  }
  if (screen.scope === 'seriesBooks') return { local: `In ${screen.series}`, canWiden: true };
  return { local: null, canWiden: false };
}

export const goToContext = (scope, pages, page) => [scope, plural(pages, 'page'), `now on ${page + 1}`].filter(Boolean).join(' · ');

// Height the swipe hint takes under the pager (112 and its 3 px rule).
const HINT_TOTAL = size.hint + border.rule;

// The page area's height as far as the page size goes: always the height left while the hint is drawn, so showing or
// dismissing the hint (the box grows or shrinks by HINT_TOTAL) never changes perPage or the offsets. 0: not measured.
export function layoutHeight(boxHeight, hintDrawn) {
  if (!(boxHeight > 0)) return 0;
  return hintDrawn ? boxHeight : Math.max(1, boxHeight - HINT_TOTAL);
}

// Recent: the hero block (and the section row under it) above the page area. The screen draws this height before the hero
// loads, so the area is measured once, with the hero in place.
export function recentLeadHeight(withSection) {
  return space.recentTop + size.recentBlock
    + (withSection ? space.recentSectionTop + size.recentSectionRow + space.recentSectionPad + border.rule : 0);
}

// The result count on a search: nothing while the page loads, `0 results` once it is empty.
export const searchCount = (total, loading) => (total != null ? resultsLabel(total) : loading ? null : resultsLabel(0));

// ---- KOSync ----

// One screen is about 1500 offset units (roughly 10 locations): inside it, nothing happens.
const SCREEN_UNITS = 1500;

// What to do with a kosync-pull result: none | jump | approx-jump | ask-back. The local position comes from the pull
// (pull.local) unless passed. A null remote offset never jumps; the indexer already folds "same paragraph" into remote.same.
export function syncDecision(pull, local) {
  const remote = pull && pull.enabled !== false && !pull.skipped && !pull.mode ? pull.remote : null;
  if (!remote || remote.same || !Number.isFinite(remote.offset)) return 'none';
  const here = local || pull.local || {};
  // No saved position here (the book was converted again, or never opened): ahead or behind cannot be told, so ask.
  // Counting it as the start of the book would jump backward over reading that was never pushed.
  if (!Number.isFinite(here.offset)) return 'ask-back';
  const delta = remote.offset - here.offset;
  if (delta > SCREEN_UNITS) return remote.approx ? 'approx-jump' : 'jump';
  if (delta < -SCREEN_UNITS) return 'ask-back';
  return 'none';
}

const pct = (f) => `${Math.min(100, Math.max(0, Math.round((Number.isFinite(f) ? f : 0) * 100)))}%`;
const deviceName = (device) => device || 'Another device';

export function askBackText(pull) {
  const who = deviceName(pull.remote.device);
  const here = pull.local && Number.isFinite(pull.local.percentage) ? pull.local.percentage : null;
  if (here == null) return `${who} is at ${pct(pull.remote.percentage)}. This book's place on the Kindle is not known.`;
  return `${who} is at ${pct(pull.remote.percentage)}. You are at ${pct(here)}.`;
}

// Dialog title and the yes button: "Jump back" only when the remote is known to be behind.
export function askLabels(pull) {
  const known = pull.local && Number.isFinite(pull.local.percentage);
  return known ? { title: 'Jump back?', yes: 'Jump back' } : { title: 'Jump to the synced position?', yes: 'Jump there' };
}

export function jumpedMessage(remote, approx) {
  const who = remote.device ? `${remote.device}'s` : "the other device's";
  return `Jumped ${approx ? 'near' : 'to'} ${who} position (${pct(remote.percentage)})`;
}

// ---- Linking a book to another copy ----

// kosync_state row of a book (the alias only counts for the file it was made for; see syncLinkSql): linked, or declined ('').
export function linkState(rows) {
  const alias = Array.isArray(rows) && rows[0] ? rows[0].alias : null;
  return { linked: typeof alias === 'string' && alias !== '', declined: alias === '' };
}

// After the first pull: is a link worth offering? Only when the server has nothing under this copy's id, the book is not linked
// or already decided, and the user did not ask for a pull by hand (that has its own row, Sync copy).
export function linkOffer(pull, manual) {
  if (manual || !pull || pull.enabled === false || pull.skipped || pull.mode) return false;
  return !pull.remote && !pull.linked && !pull.declined;
}

// kosync-candidates answer: ask about the only copy; with several, Book actions > Sync copy lets the user pick (no prompt).
export function linkChoice(res) {
  if (!res || res.enabled === false || res.declined || res.linked || res.unsupported) return { kind: 'none' };
  const list = Array.isArray(res.candidates) ? res.candidates : [];
  if (list.length === 1) return { kind: 'ask', candidate: list[0] };
  return list.length > 1 ? { kind: 'several' } : { kind: 'none' };
}

// Not now is asked once: the question does not come back, the book's Sync copy row is the way to link it later.
export const LINK_BUTTONS = { link: 'Link', later: 'Not now (ask in Sync copy)', never: 'Never' };

export function linkPromptText(c) {
  return `Link \u201c${c.title}\u201d with ${c.device ? `the copy on ${c.device}` : 'a copy on the sync server'}?`;
}

// A candidate as a Sync copy row; `linked` is the document the book is linked to now, if any.
export function candidateRow(c, linked) {
  const base = c.device ? `Copy on ${c.device}` : c.filename || 'Another copy';
  return { label: c.title, value: linked && c.document === linked ? `${base} \u00b7 linked` : base };
}

export function syncCopyHeadline(res) {
  if (!res || res.enabled === false) return 'Sync is off';
  if (res.unsupported) return 'This server cannot list its books, so a copy cannot be linked';
  if (res.linked) return 'Linked to another copy';
  return Array.isArray(res.candidates) && res.candidates.length ? 'Pick the copy to sync with' : 'No other copy of this book found on the server';
}

// kosync-status result, for the Settings status line.
export function syncStatusLine(st) {
  if (!st || !st.configured) return 'Not logged in';
  const base = `Logged in as ${st.username}`;
  return st.enabled && st.pending > 0 ? `${base}, ${st.pending} waiting to send` : base;
}

// info: { at (s), device, kind: 'push' | 'pull' }, kept by the indexer (kosync-status last_sync).
export function lastSyncLine(info, now) {
  if (!info) return 'No sync yet';
  const age = relTime(info.at, now);
  return `Last ${info.kind === 'pull' ? 'pull' : 'push'} ${age}${info.kind === 'pull' && info.device ? `, ${info.device}` : ''}`;
}

// Message for a manual Push; '' says nothing (asleep).
export function pushMessage(r) {
  if (r.pushed) return `Pushed progress (${pct(r.percentage)})`;
  if (r.queued) return 'Server not reachable, will retry';
  if (r.enabled === false) return 'Sync is off';
  if (r.mode) return '';
  switch (r.skipped) {
    case 'no-map': return 'No position map for this book yet';
    case 'no-position': return 'Open the book first, then push';
    case 'unchanged': return 'Already up to date';
    case 'not-epub': return 'Only EPUBs sync';
    case 'no-id': return 'Not synced yet, refresh the library first';
    default: return 'Nothing to push';
  }
}

const BULLET = '\u2022';

// The password field shows bullets, since the native input has no masking. `shown` is what the input now holds after an
// edit, `real` the password. New characters are the non-bullets; bullets before the first of them stay, bullets after it too.
// With no new character the edit was a deletion, taken as from the end.
export function maskedEdit(real, shown) {
  const first = shown.split('').findIndex((c) => c !== BULLET);
  const mask = (n) => BULLET.repeat(n);
  if (first < 0) {
    const kept = real.slice(0, shown.length);
    return { real: kept, shown: mask(kept.length) };
  }
  const added = shown.split('').filter((c) => c !== BULLET).join('');
  const after = shown.length - first - added.length;
  const next = real.slice(0, first) + added + (after > 0 ? real.slice(real.length - after) : '');
  return { real: next, shown: mask(next.length) };
}

// promise, or `fallback` after `ms`. The timer is always cleared; a rejection passes through.
export function withDeadline(promise, ms, fallback) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => resolve(fallback), ms);
    promise.then((v) => { clearTimeout(timer); resolve(v); }, (e) => { clearTimeout(timer); reject(e); });
  });
}

// Why a manual Pull progress did nothing.
export function manualNoneMessage(pull) {
  if (!pull) return 'Could not reach the sync server';
  if (pull.enabled === false) return 'Sync is off';
  if (!pull.remote) return 'No synced position yet';
  return 'Already up to date';
}

// Only a real kosync-status answer is kept; {mode:'asleep'} and the like would read as "sync off".
export const usableSyncState = (r) => (r && typeof r === 'object' && 'configured' in r ? r : null);

// Sync on/off from the text of kosync.json (null: no file), without starting the indexer. 'unknown' (unreadable or not an
// object) keeps today's safe behaviour: the open tries a pull, which answers enabled:false when sync is off.
export function syncFromConfigText(text) {
  if (text == null) return 'off';
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    return 'unknown';
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) return 'unknown';
  return data.enabled === true ? 'on' : 'off';
}

// {mode, auto} from kosync.json: auto (Sync automatically) is true unless the file says false.
export function syncReadFromConfigText(text) {
  const mode = syncFromConfigText(text);
  let auto = true;
  if (mode !== 'unknown' && text != null) auto = JSON.parse(text).auto !== false;
  return { mode, auto };
}

// What an open does. syncOn: pull first (sync on and automatic). closeOn: watch for the close only when it has work: a push
// (sync on and automatic) or Readest signed in with highlights or reading time on. The indexer decides each part again at the close.
export function openPlan({ mode, auto } = {}, readest) {
  const push = mode !== 'off' && auto !== false;
  const sends = Boolean(readest && readest.configured && (readest.send_highlights !== false || readest.send_sessions !== false));
  return { syncOn: push, closeOn: push || sends };
}

// The same read as the state the UI keeps ({configured, enabled, source, url}); null when unknown. Never carries the key.
export function syncStateFromConfigText(text) {
  const mode = syncFromConfigText(text);
  if (mode === 'unknown') return null;
  const st = { configured: text != null, enabled: mode === 'on', source: 'custom', auto: true };
  if (text != null) {
    const data = JSON.parse(text);
    if (data.source === 'readest') st.source = 'readest';
    if (data.auto === false) st.auto = false;
    if (typeof data.url === 'string') st.url = data.url;
  }
  return st;
}

// Rows of the Settings menu. value: what the row currently says ('' while unread). options: {auto} from client.syncOptions; boot: client.autoStart.
const BOOT_VALUE = { on: 'On', off: 'Off', missing: 'Not installed' };
export function settingsRows(sync, readest, options, boot) {
  let value = '';
  if (sync) value = !sync.configured ? 'Not set up' : !sync.enabled ? 'Off' : sync.source === 'readest' ? 'Readest' : 'On';
  const signedIn = readest ? (readest.configured ? 'Signed in' : 'Not set up') : '';
  return [
    { id: 'sync', label: 'Progress sync', icon: 'refresh', value },
    { id: 'options', label: 'Sync options', icon: 'settings', value: options ? (options.auto === false ? 'Manual' : 'Automatic') : '' },
    { id: 'readest', label: 'Readest', icon: 'series', value: signedIn },
    { id: 'boot', label: 'Start at boot', icon: 'power', value: BOOT_VALUE[boot] || '' },
  ];
}

// host[:port] of a url, for words like "Use sync.example.org".
export function hostOf(url) {
  if (typeof url !== 'string') return '';
  return url.replace(/^[a-z][a-z0-9+.-]*:\/\//i, '').replace(/[/?#].*$/, '').replace(/^.*@/, '');
}

// Where to type the sign-in code: the verification_uri Readest returned, shown without scheme, query or fragment.
export function signinLinkText(uri) {
  const text = typeof uri === 'string' ? uri.replace(/^[a-z][a-z0-9+.-]*:\/\//i, '').replace(/[?#].*$/, '').replace(/\/+$/, '') : '';
  return text || 'web.readest.com/link';
}

const NOT_SYNCED = "Progress isn't synced";
const READEST_SYNCING = { title: 'Progress syncs with Readest.', body: 'Manage it, or switch to your own server, on the Readest page.' };
const READEST_PAUSED = { title: 'Readest sync is paused.', body: 'Resume it on the Readest page.' };

// The "Server: Readest" On/Off row (Readest page only): On only while Readest is the sync server and syncing. A paused Readest
// sync (master Off from an older build) shows Off, so pressing On runs kosync-source readest, which turns it back on.
export function readestSyncRow(st) {
  return { label: 'Server: Readest', on: Boolean(st && st.configured && st.enabled && st.source === 'readest') };
}

// The caption under that row, from the same state as the Progress sync row, so the two never disagree: nothing syncs while
// Progress sync is Off or nothing is set up. On: Readest, with the last sync the indexer knows. Off: the custom login that
// runs instead (its url, or the parked login's customUrl when the state carries none).
export function serverCaption(st, customUrl, now) {
  if (!st || !st.configured || !st.enabled) return NOT_SYNCED;
  if (st.source === 'readest') {
    const last = st.last_sync;
    return last && last.at != null ? `Syncing with Readest · last ${last.kind === 'push' ? 'push' : 'pull'} ${relTime(last.at, now)}` : 'Syncing with Readest';
  }
  const host = hostOf(st.url) || hostOf(customUrl);
  return host ? `Using ${host}` : 'Using your own server';
}

// Rows of the Progress sync screen. status: the kosync-status answer (null while it loads, about 10 s on the device);
// sync: the state read from kosync.json (cat); readest: readest.json's. The rows come from whichever is known, status first, so the
// screen never shows the login form while it waits. form is the custom login form. Under Readest the server is chosen on the Readest
// page only: this screen shows note in place of the master row and greys Test connection. Sync automatically is on Sync options.
export function progressSyncModel({ status, sync, tested, now }) {
  const st = status || sync || null;
  if (!st) return null;
  const configured = Boolean(st.configured);
  const enabled = configured && Boolean(st.enabled);
  const viaReadest = configured && st.source === 'readest';
  let result;
  if (tested) result = tested;
  else if (!configured) result = 'Not logged in';
  else result = st.username ? syncStatusLine(st) : '';
  let lastLine = '';
  if (configured) lastLine = st.last_sync ? lastSyncLine(st.last_sync, now) : status ? lastSyncLine(null, now) : '';
  return {
    loaded: Boolean(status),
    configured,
    form: st.source !== 'readest',
    note: viaReadest ? (enabled ? READEST_SYNCING : READEST_PAUSED) : null,
    master: viaReadest ? null : { label: 'Progress sync', on: enabled, caption: enabled ? lastLine : NOT_SYNCED, disabled: !configured },
    server: null,
    test: { label: 'Test connection', result, disabled: viaReadest || !enabled },
  };
}

// The cat-read state (App.refreshSync) keeps what only kosync-status knows (username, last sync) while it is the same login.
export function mergeSyncState(prev, next) {
  if (!prev || !next || !prev.configured || !next.configured || prev.source !== next.source || prev.url !== next.url) return next;
  const out = { ...next };
  if (next.last_sync === undefined && prev.last_sync !== undefined) out.last_sync = prev.last_sync;
  if (!next.username && prev.username) out.username = prev.username;
  return out;
}

// The Readest account page's four toggle rows: Server (once the sync state is read), highlights, reading time, Uploads.
export function readestAccountRows(readest, sync, customUrl, now) {
  if (!readest || !readest.configured) return [];
  const server = sync ? [{ id: 'server', ...readestSyncRow(sync), caption: serverCaption(sync, customUrl, now) }] : [];
  return [...server, ...optionRows(readest), { id: 'uploads', ...uploadsRow(readest) }];
}

// 'code' while a sign-in code is shown, then the question after a sign-in, else by the sign-in state.
export function readestPage({ code, question, readest }) {
  if (code) return 'code';
  if (question) return 'question';
  if (!readest) return 'loading';
  return readest.configured ? 'account' : 'signedOut';
}

// SPEC 2.15: Close on the root pages, Back below them; the Settings button everywhere but on Settings and Progress sync.
export function readestHeader(page) {
  const down = page === 'library' || page === 'settings' || page === 'progress';
  return { left: down ? 'back' : 'close', settings: page !== 'settings' && page !== 'progress' };
}

// The Readest screen's Uploads On/Off row: On while an upload session is held.
export function uploadsRow(readest) {
  return { label: 'Uploads', on: Boolean(readest && readest.uploads) };
}

// ---- Readest ------------------------------------------------------------------------------------------------

// item: a readest-books row. downloadingId: the id being downloaded, or null.
export function readestRowCaption(item, downloadingId) {
  if (!item.on_kindle && downloadingId != null && item.id === downloadingId) return 'Downloading…';
  return item.author || '';
}

// The end of a library row: + (download), ✓ (open) or nothing while this book downloads. label names the button.
export function readestRowAction(item, downloadingId) {
  if (item.on_kindle) return { kind: 'have', label: `Open ${readestTitle(item)}` };
  if (downloadingId != null && item.id === downloadingId) return { kind: 'busy', label: '' };
  return { kind: 'need', label: `Download ${readestTitle(item)}` };
}

// One download at a time: a book already on the Kindle still opens while one runs.
export function readestTap(item, downloadingId) {
  if (item.on_kindle) return 'open';
  return downloadingId != null ? 'none' : 'download';
}

// 'wait' | 'done' | 'restart' (the code ran out, or none is pending) | 'error'.
export function signinNext(result) {
  switch (result && result.state) {
    case 'pending': return 'wait';
    case 'done': return 'done';
    case 'expired':
    case 'none': return 'restart';
    default: return 'error';
  }
}

// Polls readest-signin-poll every intervalMs (the server may slow it with `interval`, in seconds) until a result is not 'wait'.
// A failed poll (a throw, or a reply with no state) is tolerated `tolerate` times in a row, then reported. A reply with a
// state (such as a declined sign-in's 'error') is definitive and reported at once. After expiresMs (the code's lifetime) it
// reports 'expired' without asking. stop() cancels the timer, and a result in flight then is dropped. Timers and the clock are injected.
export function createSigninPoller({ run, intervalMs, onResult, setTimer, clearTimer, expiresMs = Infinity, tolerate = 2, now = Date.now }) {
  let timer = null;
  let gen = 0;
  let wait = intervalMs;
  let failed = 0;
  let deadline = Infinity;
  const tick = (mine) => {
    timer = null;
    if (now() >= deadline) { onResult({ state: 'expired' }); return; }
    run().then((r) => ({ r }), (e) => ({ r: { state: 'error', error: String((e && e.message) || e) }, thrown: true })).then(({ r, thrown }) => {
      if (mine !== gen) return;
      const next = signinNext(r);
      const soft = thrown || !(r && r.state);
      if (next === 'error' && soft && ++failed <= tolerate) {
        timer = setTimer(() => tick(mine), wait);
        return;
      }
      failed = 0;
      if (r && typeof r.interval === 'number' && r.interval > 0) wait = r.interval * 1000;
      onResult(r && r.state ? r : { state: 'error', error: 'Readest unavailable' });
      if (mine === gen && next === 'wait') timer = setTimer(() => tick(mine), wait);
    });
  };
  const stop = () => {
    gen += 1;
    if (timer != null) clearTimer(timer);
    timer = null;
  };
  return {
    start() {
      stop();
      failed = 0;
      deadline = now() + expiresMs;
      const mine = gen;
      timer = setTimer(() => tick(mine), wait);
    },
    stop,
  };
}

// Flags are single "--name=value" arguments, so a title or query starting with "-" stays data.
export function readestBooksFlags(page, q) {
  const text = (q || '').trim();
  return [`--page=${page}`, ...(text ? [`--q=${text}`] : [])];
}

export function readestDownloadFlags(item) {
  return [...(item.title ? [`--title=${item.title}`] : []), ...(item.author ? [`--author=${item.author}`] : [])];
}

// The title to show: the file's name when Readest sent none.
export function readestTitle(item) {
  if (item.title) return item.title;
  const base = (item.path || '').split('/').pop().replace(/\.[^.]*$/, '');
  return base || 'Untitled';
}

// What ctx.openItem takes: Readest books are EPUBs (converted on first open); anything else opens natively.
export function readestOpenItem(item) {
  return { kind: 'book', path: item.path, title: readestTitle(item), readable: CONVERTIBLE.has(extOf(item.path)) ? 0 : 1 };
}

// The library is fetched 20 books a page but drawn a few rows at a time (nothing scrolls). Step through those views,
// then the server pages. dir 1 | -1; view 'last' (arriving from the next page) is clamped by libraryView.
export function libraryStep({ page, more, view, count }, dir, perView) {
  const views = Math.max(1, Math.ceil(count / perView));
  if (dir > 0) {
    if (view + 1 < views) return { page, view: view + 1 };
    return more ? { page: page + 1, view: 0 } : null;
  }
  if (view > 0) return { page, view: view - 1 };
  return page > 1 ? { page: page - 1, view: 'last' } : null;
}

export function libraryView(items, view, perView) {
  const views = Math.max(1, Math.ceil(items.length / perView));
  const v = view === 'last' ? views - 1 : Math.min(Math.max(0, view), views - 1);
  return { rows: items.slice(v * perView, (v + 1) * perView), view: v, views };
}

// "1\u20138": the numbers of the books on screen (a server page holds 20).
export function libraryRange(page, view, perView, shown) {
  if (!shown) return '';
  const first = (page - 1) * 20 + view * perView + 1;
  return `${first}\u2013${first + shown - 1}`;
}

// A kosync-status --test answer, in words.
export function connectionMessage(r) {
  if (!r || !r.configured) return 'Log in first';
  if (!r.enabled) return 'Turn Progress sync on to test';
  if (r.error) return r.error;
  return r.reachable ? 'Connection works' : 'Could not reach the server';
}

// ---- Switches, upload, highlights, the one close call ----

// readest-close arguments. push: the old close push ({path, force, jumpedTo?}), or undefined when the jump did not happen (the
// local position must not overwrite the server's). opened: {path, at (s), uptime (s) | null} taken at open; closed: {at, uptime}
// taken when the reader paused (the indexer falls back to its own clocks without them).
export function closeArgs(push, opened, closed) {
  const num = (v) => typeof v === 'number' && Number.isFinite(v);
  const flags = [`--opened-at=${Math.floor(opened.at)}`];
  if (num(opened.uptime)) flags.push(`--opened-uptime=${opened.uptime}`);
  if (closed && num(closed.at)) flags.push(`--closed-at=${Math.floor(closed.at)}`);
  if (closed && num(closed.uptime)) flags.push(`--closed-uptime=${closed.uptime}`);
  if (!push) flags.push('--no-push');
  else {
    if (push.force) flags.push('--force');
    if (push.jumpedTo != null) flags.push(`--jumped-to=${push.jumpedTo}`);
  }
  return { args: [opened.path], flags };
}

// readest-upload answer. title: the book's, for "Uploaded <title>".
export function uploadMessage(r, title) {
  if (r && r.uploaded) return title ? `Uploaded ${title}` : 'Uploaded';
  if (r && r.already) return 'Already in Readest';
  return 'Nothing to upload';
}

// readest-highlights answer. capped: Readest's per-book limit was reached.
export function highlightsMessage(r) {
  const sent = r && r.sent > 0 ? `Sent ${plural(r.sent, 'highlight')}` : 'No new highlights';
  return r && r.capped ? `${sent}. Readest keeps 256 per book` : sent;
}

// Readest rows of Book actions (EPUBs, signed in). Upload needs the session (Allow uploads) and leads there when missing.
export function bookReadestRows(item, readest) {
  if (!item || item.kind !== 'book' || !readest || !readest.configured) return [];
  if (item.store === 1 || isStorePath(item.path) || extOf(item.path) !== 'epub') return [];
  return [
    { id: 'upload', label: readest.uploads ? 'Upload to Readest' : 'Upload to Readest (allow uploads first)' },
    { id: 'highlights', label: 'Send highlights' },
  ];
}

// The Readest screen's On/Off rows (signed in). Both are On unless the field says false.
export function optionRows(readest) {
  if (!readest || !readest.configured) return [];
  return [
    { id: 'highlights', label: 'Send highlights when closing a book', on: readest.send_highlights !== false },
    { id: 'sessions', label: 'Send reading time', on: readest.send_sessions !== false },
  ];
}
