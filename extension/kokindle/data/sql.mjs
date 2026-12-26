// SQL for the indexer's views. Values are inlined as escaped literals: the sqlite3 CLI has no bind parameters.
export const SORTS = ['title', 'author', 'recent', 'added', 'progress'];

export function sqlString(s) {
  return `'${String(s).replaceAll("'", "''")}'`;
}

// Case and accent folding for search. SQLite's lower() maps only A-Z, so the table lists both cases;
// foldText applies the same steps in JS, so non-Latin text compares as stored on both sides.
const FOLD = [
  ['àáâãäåāăąÀÁÂÃÄÅĀĂĄ', 'a'], ['æÆ', 'ae'], ['çćĉċčÇĆĈĊČ', 'c'], ['ďđĎĐ', 'd'],
  ['èéêëēĕėęěÈÉÊËĒĔĖĘĚ', 'e'], ['ĝğġģĜĞĠĢ', 'g'], ['ĥħĤĦ', 'h'], ['ìíîïĩīĭįıÌÍÎÏĨĪĬĮİ', 'i'],
  ['ĵĴ', 'j'], ['ķĶ', 'k'], ['ĺļľŀłĹĻĽĿŁ', 'l'], ['ñńņňÑŃŅŇ', 'n'], ['òóôõöøōŏőÒÓÔÕÖØŌŎŐ', 'o'],
  ['œŒ', 'oe'], ['ŕŗřŔŖŘ', 'r'], ['śŝşšŚŜŞŠ', 's'], ['ß', 'ss'], ['ţťŧŢŤŦ', 't'],
  ['ùúûüũūŭůűųÙÚÛÜŨŪŬŮŰŲ', 'u'], ['ŵŴ', 'w'], ['ýÿŷÝŸŶ', 'y'], ['źżžŹŻŽ', 'z'], ['ðÐ', 'd'], ['þÞ', 'th'],
  // Combining marks, for names stored decomposed (NFD): grave to caron, ring, double acute, cedilla, ogonek.
  ['̧̨̀́̂̃̄̆̇̈̊̋̌', ''],
].flatMap(([chars, to]) => [...chars].map((c) => [c, to]));
const FOLD_MAP = new Map(FOLD);

export function foldText(s) {
  return [...String(s).replace(/[A-Z]/g, (c) => c.toLowerCase())].map((c) => FOLD_MAP.get(c) ?? c).join('');
}

function fold(expr) {
  return FOLD.reduce((acc, [c, to]) => `replace(${acc}, '${c}', '${to}')`, `lower(coalesce(${expr}, ''))`);
}

// instr, not like: '%' and '_' in the query match literally. Columns are joined and folded once per row
// (the fold is ~200 nested replaces); char(31) cannot be typed, so no match spans two columns.
function matches(columns, q) {
  const needle = sqlString(foldText(q.trim()));
  const joined = columns.map((c) => `coalesce(${c}, '')`).join(` || char(31) || `);
  return `instr(${fold(joined)}, ${needle}) > 0`;
}

const blank = (q) => !q || !q.trim();

// 1 when the folded column starts with the folded query (suggestions rank these first).
function startsWith(column, q) {
  return `(instr(${fold(column)}, ${sqlString(foldText(q.trim()))}) = 1)`;
}

// Finished, the same rule as the indexer's read_state and the UI's tileMeta (FINISHED_AT 0.995).
const isRead = (p = '') => `(coalesce(${p}read_state, '') = 'finished' or coalesce(${p}progress, 0) >= 0.995)`;

// floor(max index) + 1 over the series' books, 1 when no book has a number. cast truncates toward zero,
// so negative fractions step down one.
const nextFree = (seriesExpr) => `coalesce((select cast(m as integer) - (m < cast(m as integer)) + 1 from ` +
  `(select max(n.series_index) as m from v_books n where n.series = ${seriesExpr})), 1)`;

function int(n) {
  if (!Number.isInteger(n) || n < 0) throw new Error(`invalid limit/offset: ${n}`);
  return n;
}

function page(limit, offset) {
  return `limit ${int(limit)} offset ${int(offset)}`;
}

const BOOK_ORDER = {
  title: 'title collate nocase',
  author: 'authors collate nocase, title collate nocase',
  recent: 'last_opened desc nulls last, title collate nocase',
  added: 'added_at desc, title collate nocase',
  // Books in progress first (furthest along first), then unread, finished last.
  progress: "case when coalesce(read_state, '') = 'finished' or coalesce(progress, 0) >= 0.995 then 2 " +
    "when coalesce(progress, 0) > 0 then 0 else 1 end, progress desc, title collate nocase",
};

// JSON array of up to 4 cover paths, for a tile mosaic. `from` must alias the book table `c`.
const MOSAIC = 4;
// Grouped by file: duplicate books share one cover file, and a mosaic shows each once.
// order: sort terms, each wrapped in min() because the rows are grouped by cover.
function covers(from, where, order = ['c.title collate nocase']) {
  return `(select json_group_array(cover) from (select c.cover as cover from ${from} where c.cover is not null and (${where}) ` +
    `group by c.cover order by ${order.map((t) => `min(${t})`).join(', ')} limit ${MOSAIC}))`;
}

// Folder tiles draw from books at any depth; substr, not like, so '_' and '%' in names match literally.
const SUBFOLDERS = '(select count(*) from folders c where c.parent = p.path)';
const FOLDER_COVERS = covers('books c', "c.dir = p.path or substr(c.dir, 1, length(p.path) + 1) = p.path || '/'");

function orderBy(table, sort) {
  const order = table[sort];
  if (!order) throw new Error(`invalid sort: ${sort}`);
  return order;
}

const SERIES_ORDER = { name: 's.series collate nocase', count: 's.count desc, s.series collate nocase' };
// last: sort_key is `Last, First` (author_sort_key; single-word names and names with a comma unchanged).
const AUTHOR_ORDER = {
  last: 'x.sort_key collate nocase',
  first: 'x.author collate nocase',
  books: 'x.count desc, x.sort_key collate nocase',
};
const bookOrder = (prefix, series) => ({
  series,
  title: `${prefix}title collate nocase`,
  recent: `${prefix}last_opened desc nulls last, ${prefix}title collate nocase`,
  added: `${prefix}added_at desc, ${prefix}title collate nocase`,
});
const SERIES_BOOK_ORDER = bookOrder('', 'series_index nulls last, title collate nocase');
SERIES_BOOK_ORDER.number = SERIES_BOOK_ORDER.series;
const AUTHOR_BOOK_ORDER = bookOrder('b.',
  'b.series is null, b.series collate nocase, b.series_index, b.title collate nocase');

export function folderInfo(path) {
  return `select view_mode, sort from folders where path = ${sqlString(path)}`;
}

// Pages are cut first (CTE), then covers are computed for the page's rows only.
export function folderPage({ folder, sort, limit, offset }) {
  const order = `kind = 'book', case when kind = 'book' then null else name collate nocase end, ${orderBy(BOOK_ORDER, sort)}`;
  const group = (expr) => `case when p.kind <> 'book' then ${expr} end`;
  return `with p as (select i.*, count(*) over () as total, sum(i.kind <> 'book') over () as folders, sum(i.kind = 'store') over () as stores from v_folder_items i where i.folder = ${sqlString(folder)} ` +
    `order by ${order} ${page(limit, offset)}) ` +
    `select p.*, ${group(FOLDER_COVERS)} as covers, ${group(SUBFOLDERS)} as subfolders, ` +
    `${group('(select count(*) from books c where c.dir = p.path)')} as books, ${group('p.child_count')} as items ` +
    `from p order by ${order}`;
}

const SERIES_FIRST = ['coalesce(c.series_index, 1e18)', 'c.title collate nocase'];

const seriesWhere = (q) => (blank(q) ? '' : `where ${matches(['s.series'], q)} `);

export function seriesPage({ sort = 'name', limit, offset, q }) {
  const where = seriesWhere(q);
  return `with s as (select s.series, s.count, count(*) over () as total, sum(s.count) over () as books from v_series s ${where}` +
    `order by ${orderBy(SERIES_ORDER, sort)} ${page(limit, offset)}) ` +
    `select s.*, ${covers('v_books c', 'c.series = s.series', SERIES_FIRST)} as covers, ` +
    `(select count(*) from v_books c where c.series = s.series and ${isRead('c.')}) as read, ` +
    // The first author of the first book (in number order) that has one.
    `(select a.author from v_books c join book_authors a on a.path = c.path and a.position = 0 where c.series = s.series ` +
    `order by ${SERIES_FIRST.join(', ')} limit 1) as first_author, ${nextFree('s.series')} as next_free ` +
    `from s order by ${orderBy(SERIES_ORDER, sort)}`;
}

// Opened or begun: the same test as the UI's tileMeta (a book never opened and at 0% is `New`).
const STARTED = '(last_opened is not null or coalesce(progress, 0) > 0)';

// D7: the first unstarted, unread book numbered above the highest-numbered read one; the lowest number if none is
// read. A book in progress keeps its percent and is skipped (it neither is up next nor raises the bar). Equal numbers
// order by title, then path. A book without a number comes after every numbered one, and a read one does not raise
// the bar. No row: everything after the bar is read or started.
export function upNext(series) {
  return `with b as (select path, title, series_index as i, ${isRead()} as done, ${STARTED} as started from v_books ` +
    `where series = ${sqlString(series)}), ` +
    't as (select max(i) as m from b where done and i is not null) ' +
    'select b.path from b, t where not b.done and not b.started and (t.m is null or b.i is null or b.i > t.m) ' +
    'order by b.i is null, b.i, b.title collate nocase, b.path limit 1';
}

// D7 for many series at once: one path per series, the same rule as upNext. where: a condition on v_books columns that
// picks the series (e.g. "series = 'x'"); books and the read bar are taken over those series whole.
export function upNextAll(where) {
  const base = `select path, title, series, series_index as i, ${isRead()} as done, ${STARTED} as started from v_books ` +
    `where series is not null and series <> '' and (${where})`;
  return `select path from (select b.path, row_number() over (partition by b.series order by b.i is null, b.i, ` +
    `b.title collate nocase, b.path) as rn from (${base}) b left join (select series, max(i) as m from (${base}) ` +
    `where done and i is not null group by series) t on t.series = b.series ` +
    `where not b.done and not b.started and (t.m is null or b.i is null or b.i > t.m)) where rn = 1`;
}

const SUGGEST_MAX = 5;

// D11: case- and accent-insensitive substring; prefix matches first, then the most books. Blank: the largest.
// next_free is computed for the 5 kept rows only.
export function seriesSuggest(q) {
  const rank = blank(q) ? '' : `${startsWith('s.series', q)} desc, `;
  return `with s as (select s.series, s.count, row_number() over (order by ${rank}s.count desc, s.series collate nocase) as r ` +
    `from v_series s ${blank(q) ? '' : `where ${matches(['s.series'], q)} `}order by r limit ${SUGGEST_MAX}) ` +
    `select s.series, s.count, ${nextFree('s.series')} as next_free from s order by s.r`;
}

export function authorSuggest(q) {
  const rank = blank(q) ? '' : `${startsWith('x.author', q)} desc, `;
  return `select x.author, x.count from v_authors x ${blank(q) ? '' : `where ${matches(['x.author'], q)} `}` +
    `order by ${rank}x.count desc, x.author collate nocase limit ${SUGGEST_MAX}`;
}

// up_next: 1 on the book D7 picks (the same one upNext returns), so a caption can say `Up next` without a second query.
export function seriesBooks({ series, sort = 'number', limit, offset }) {
  return `select 'book' as kind, *, count(*) over () as total, ` +
    `coalesce(path = (${upNext(series)}), 0) as up_next from v_books where series = ${sqlString(series)} ` +
    `order by ${orderBy(SERIES_BOOK_ORDER, sort)} ${page(limit, offset)}`;
}

const authorWhere = (q) => (blank(q) ? '' : `where ${matches(['x.author'], q)} `);

// display: `Last, First` (the sort key), whatever the sort.
export function authorPage({ sort = 'last', limit, offset, q }) {
  return `with x as (select x.*, count(*) over () as total from v_authors x ${authorWhere(q)}` +
    `order by ${orderBy(AUTHOR_ORDER, sort)} ${page(limit, offset)}) ` +
    `select x.*, x.sort_key as display, ${covers('book_authors a join books c on c.path = a.path', 'a.author = x.author')} as covers, ` +
    `(select count(distinct b.series) from book_authors a join v_books b on b.path = a.path where a.author = x.author ` +
    `and b.series is not null and b.series <> '') as series_count from x order by ${orderBy(AUTHOR_ORDER, sort)}`;
}

// Runs of rows that share a folded initial, in `order`: firstRow is the 0-based row of the run's first row, n its length.
// `from` is the table with its alias, `where` its filter (with a trailing space) and `key` the column the initial comes from.
// The initial is A–Z folded, anything else is '#'. A letter can have two runs (É sorts after Z), so counts follow the rows.
function letterRuns(from, where, key, order) {
  return `select letter, min(rn) as firstRow, count(*) as n from (select letter, rn, ` +
    `rn - row_number() over (partition by letter order by rn) as g from (` +
    `select case when l between 'a' and 'z' then upper(l) else '#' end as letter, rn from ` +
    `(select substr(${fold(`substr(${key}, 1, 1)`)}, 1, 1) as l, row_number() over (order by ${order}) - 1 as rn ` +
    `from ${from} ${where}))) group by letter, g order by firstRow`;
}

// D9: the A–Z rail and the letter headers, in authorPage({sort, q}) order. The initial is that of the sort_key (last) or
// the name (first). The books sort has no letter order, so it has no letters.
export function authorLetters({ sort = 'last', q } = {}) {
  if (sort === 'books') throw new Error(`invalid sort: ${sort}`);
  return letterRuns('v_authors x', authorWhere(q), sort === 'first' ? 'x.author' : 'x.sort_key', orderBy(AUTHOR_ORDER, sort));
}

// The same for the series list, in seriesPage({sort: 'name', q}) order. The count sort has no letter order.
export function seriesLetters({ sort = 'name', q } = {}) {
  if (sort !== 'name') throw new Error(`invalid sort: ${sort}`);
  return letterRuns('v_series s', seriesWhere(q), 's.series', orderBy(SERIES_ORDER, sort));
}

export function authorBooks({ author, sort = 'series', limit, offset }) {
  const mine = `select p.series from v_books p join book_authors q on q.path = p.path where q.author = ${sqlString(author)}`;
  return `select 'book' as kind, b.*, count(*) over () as total, b.path in (${upNextAll(`series in (${mine})`)}) as up_next ` +
    `from v_books b join book_authors a on a.path = b.path where a.author = ${sqlString(author)} ` +
    `order by ${orderBy(AUTHOR_BOOK_ORDER, sort)} ${page(limit, offset)}`;
}

const SEARCH_FIELDS = [['title', 'title'], ['authors', 'author'], ['series', 'series']];

// D10: books whose title, authors, series or file name match, in the folder and all its subfolders
// ('folder'; every book when the folder is the root) or anywhere ('library').
// matchField: the first of title, author, series that matched, else 'file'; computed for the page's rows only.
// scope 'series': the books of one series (`series`), for Search on the series screen.
export function search({ scope, folder, series, q, sort, limit, offset }) {
  if (scope !== 'folder' && scope !== 'library' && scope !== 'series') throw new Error(`invalid scope: ${scope}`);
  if (scope === 'series' && typeof series !== 'string') throw new Error('series search needs a series');
  const root = scope === 'library' || folder === '';
  const f = sqlString(folder);
  let under = root ? '1' : `(dir = ${f} or substr(dir, 1, length(${f}) + 1) = ${f} || '/')`;
  if (scope === 'series') under = `series = ${sqlString(series)}`;
  const needle = sqlString(foldText(q.trim()));
  const field = SEARCH_FIELDS.map(([col, name]) => `when instr(${fold(`p.${col}`)}, ${needle}) > 0 then '${name}'`).join(' ');
  const order = orderBy(BOOK_ORDER, sort);
  return `with p as (select 'book' as kind, filename as name, *, count(*) over () as total from v_books ` +
    `where ${under} and ${matches(['title', 'authors', 'series', 'filename'], q)} ` +
    `order by ${order} ${page(limit, offset)}) ` +
    `select p.*, case ${field} else 'file' end as matchField from p order by ${order}`;
}

export function folderSearch({ folder, ...rest }) {
  return search({ scope: 'folder', folder, ...rest });
}

export function childFolders(path) {
  return `select p.path, p.name, ${SUBFOLDERS} as subfolders from folders p where p.parent = ${sqlString(path)} ` +
    'order by p.name collate nocase';
}

export const RECENT_MAX = 10;

// skip: the most recent books left out, shown elsewhere (the Recent hero), so totals count the rest.
export function recentBooks({ limit, offset, skip = 0 }) {
  const lead = Math.min(int(skip), RECENT_MAX - 1);
  return `select 'book' as kind, r.*, count(*) over () as total from (select * from v_books ` +
    `where last_opened is not null order by last_opened desc limit ${RECENT_MAX - lead}${lead ? ` offset ${lead}` : ''}) r ` +
    `order by r.last_opened desc ${page(limit, offset)}`;
}

export const LATEST_MAX = 50;
// One scan gives its books the same added_at, so the file date breaks ties; path keeps pages stable.
const LATEST_ORDER = 'added_at desc, mtime desc, title collate nocase, path';

export function latestBooks({ limit, offset }) {
  return `select 'book' as kind, r.*, count(*) over () as total from (select * from v_books ` +
    `order by ${LATEST_ORDER} limit ${LATEST_MAX}) r order by ${LATEST_ORDER} ${page(limit, offset)}`;
}

export function libraryBooks({ sort, limit, offset }) {
  return `select 'book' as kind, *, count(*) over () as total from v_books ` +
    `order by ${orderBy(BOOK_ORDER, sort)}, path ${page(limit, offset)}`;
}

export function hasRecent() {
  return 'select 1 as x from books where last_opened is not null limit 1';
}

export function bookUuid(path) {
  return `select cc_uuid from books where path = ${sqlString(path)}`;
}

export function lastScan() {
  return "select value from meta where key = 'last_scan_at'";
}

// Written by the indexer every 25 files during a scan; scan_state tells a live count from the last scan's.
export function scanProgress() {
  return "select key, value from meta where key in ('scan_done', 'scan_total', 'scan_state')";
}

// The link of a book (kosync_state.alias: '' declined, else the other copy's document). It only counts for the file it was made
// for, as the indexer decides: alias_of is that file's id.
export function syncLink(path) {
  return `select s.alias as alias from kosync_state s join books b on b.path = s.path where s.path = ${sqlString(path)} `
    + 'and s.alias_of = b.kosync_id';
}
