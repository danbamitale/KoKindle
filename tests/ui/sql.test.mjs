import test from 'node:test';
import assert from 'node:assert/strict';
import * as sql from '../../extension/kokindle/data/sql.mjs';

test('sqlString doubles quotes', () => {
  assert.equal(sql.sqlString(`Bob's "Best"`), `'Bob''s "Best"'`);
});

test('folderPage escapes folder', () => {
  const q = sql.folderPage({ folder: "Death's End", sort: 'title', limit: 15, offset: 30 });
  assert.match(q, /folder = 'Death''s End'/);
  assert.match(q, /limit 15 offset 30/);
  assert.match(q, /count\(\*\) over \(\) as total/);
  assert.throws(() => sql.folderPage({ folder: '', sort: 'size', limit: 15, offset: 0 }));
});

test('folderPage orders folders first then by sort', () => {
  const q = sql.folderPage({ folder: '', sort: 'recent', limit: 15, offset: 0 });
  assert.match(q, /kind = 'book'/);
  assert.match(q, /last_opened desc nulls last/);
  assert.match(sql.folderPage({ folder: '', sort: 'added', limit: 1, offset: 0 }), /added_at desc/);
  assert.match(sql.folderPage({ folder: '', sort: 'author', limit: 1, offset: 0 }), /authors collate nocase/);
});

test('limits must be non-negative integers', () => {
  assert.throws(() => sql.folderPage({ folder: '', sort: 'title', limit: '1; drop', offset: 0 }));
  assert.throws(() => sql.seriesPage({ limit: 10, offset: -1 }));
});

test('series and author queries escape values', () => {
  assert.match(sql.seriesBooks({ series: "Ender's", limit: 15, offset: 0 }), /series = 'Ender''s'/);
  assert.match(sql.seriesBooks({ series: 'S', limit: 15, offset: 0 }), /series_index nulls last/);
  assert.match(sql.authorBooks({ author: "O'Brian", limit: 13, offset: 0 }), /author = 'O''Brian'/);
  assert.match(sql.authorPage({ limit: 13, offset: 0 }), /sort_key collate nocase/);
  assert.match(sql.seriesPage({ limit: 13, offset: 0 }), /from v_series/);
  assert.match(sql.childFolders("A'b"), /parent = 'A''b'/);
  assert.match(sql.folderInfo("A'b"), /path = 'A''b'/);
});

test('lastScan reads meta', () => {
  assert.equal(sql.lastScan(), "select value from meta where key = 'last_scan_at'");
});

test('every screen query takes its sort and rejects unknown sorts', () => {
  const p = { limit: 5, offset: 0 };
  assert.match(sql.seriesPage({ ...p, sort: 'count' }), /order by s\.count desc/);
  assert.match(sql.seriesPage({ ...p, sort: 'name' }), /order by s\.series collate nocase/);
  assert.match(sql.authorPage({ ...p, sort: 'books' }), /order by x\.count desc/);
  assert.match(sql.seriesBooks({ ...p, series: 'S', sort: 'recent' }), /last_opened desc nulls last/);
  assert.match(sql.seriesBooks({ ...p, series: 'S', sort: 'series' }), /series_index nulls last/);
  assert.match(sql.authorBooks({ ...p, author: 'A', sort: 'added' }), /added_at desc/);
  assert.match(sql.authorBooks({ ...p, author: 'A', sort: 'series' }), /series is null/);
  for (const f of [sql.seriesPage, sql.authorPage]) assert.throws(() => f({ ...p, sort: 'size' }));
  assert.throws(() => sql.seriesBooks({ ...p, series: 'S', sort: 'size' }));
  assert.throws(() => sql.authorBooks({ ...p, author: 'A', sort: 'size' }));
});

test('recentBooks pages within the 10 most recently opened books', () => {
  const q = sql.recentBooks({ limit: 5, offset: 5 });
  assert.match(q, /where last_opened is not null order by last_opened desc limit 10\)/);
  assert.match(q, /'book' as kind/);
  assert.match(q, /limit 5 offset 5$/);
});

test('recentBooks skip leaves the first books to the hero: others page within the rest, total excludes it', () => {
  const q = sql.recentBooks({ limit: 4, offset: 4, skip: 1 });
  assert.match(q, /order by last_opened desc limit 9 offset 1\)/);
  assert.match(q, /limit 4 offset 4$/);
  assert.match(sql.recentBooks({ limit: 1, offset: 0 }), /limit 10\)/);
  assert.throws(() => sql.recentBooks({ limit: 4, offset: 0, skip: -1 }));
  // Skipping the whole window or more still leaves a valid, bounded query.
  assert.match(sql.recentBooks({ limit: 4, offset: 0, skip: 10 }), /limit 1 offset 9\)/);
  assert.match(sql.recentBooks({ limit: 4, offset: 0, skip: 25 }), /limit 1 offset 9\)/);
});

test('foldText lowercases A-Z and folds Latin accents like the SQL fold', () => {
  assert.equal(sql.foldText('ÉMILE Zoë Straße'), 'emile zoe strasse');
  assert.equal(sql.foldText('Анна'), 'Анна');
  assert.equal(sql.foldText('E\u0301mile Garc\u0327on'), 'emile garcon');
});

test('search queries escape the query, match literally and ignore a blank query', () => {
  const q = sql.folderSearch({ folder: "Bob's", q: "Ender's", sort: 'title', limit: 5, offset: 0 });
  assert.match(q, /'Bob''s'/);
  assert.match(q, /'ender''s'/);
  assert.doesNotMatch(q, / like /i);
  assert.throws(() => sql.folderSearch({ folder: '', q: 'x', sort: 'bogus', limit: 5, offset: 0 }));
  assert.equal(sql.seriesPage({ limit: 5, offset: 0, q: '  ' }), sql.seriesPage({ limit: 5, offset: 0 }));
  assert.equal(sql.authorPage({ limit: 5, offset: 0, q: '' }), sql.authorPage({ limit: 5, offset: 0 }));
});

test('folder search folds each row once, not once per column', () => {
  const folds = (s) => s.match(/replace\(/g).length;
  const one = folds(sql.seriesPage({ limit: 5, offset: 0, q: 'x' }));
  // The filter runs on every book; matchField folds again, but only the page's rows, after the cut.
  const q = sql.folderSearch({ folder: '', q: 'x', sort: 'title', limit: 5, offset: 0 });
  const cut = q.indexOf(' limit 5 offset 0');
  assert.equal(folds(q.slice(0, cut)), one);
});

test('D5: folder and store rows carry subfolder, book and item counts; picker rows carry subfolders', () => {
  const q = sql.folderPage({ folder: '', sort: 'title', limit: 5, offset: 0 });
  for (const col of ['subfolders', 'books', 'items']) assert.match(q, new RegExp(`as ${col}\\b`));
  assert.match(sql.childFolders(''), /as subfolders/);
});

test('seriesLetters follows the name sort only', () => {
  assert.match(sql.seriesLetters(), /as firstRow/);
  assert.match(sql.seriesLetters(), /count\(\*\) as n/);
  assert.match(sql.seriesLetters(), /from v_series s/);
  assert.match(sql.seriesLetters({ sort: 'name' }), /order by s\.series collate nocase/);
  assert.equal(sql.seriesLetters(), sql.seriesLetters({ sort: 'name' }));
  assert.throws(() => sql.seriesLetters({ sort: 'count' }));
  assert.throws(() => sql.seriesLetters({ sort: 'size' }));
  assert.match(sql.seriesLetters({ q: "O'B" }), /'o''b'/);
  assert.equal(sql.seriesLetters({ q: '  ' }), sql.seriesLetters());
});

test('D6: series rows carry read, first_author and next_free', () => {
  const q = sql.seriesPage({ limit: 5, offset: 0 });
  for (const col of ['read', 'first_author', 'next_free']) assert.match(q, new RegExp(`as ${col}\\b`));
});

test('D7: upNext escapes the series and returns one path', () => {
  const q = sql.upNext("Ender's");
  assert.match(q, /series = 'Ender''s'/);
  assert.match(q, /limit 1$/);
});

test('D8: authorPage sorts by last name, first name or books and carries display', () => {
  const p = { limit: 5, offset: 0 };
  assert.match(sql.authorPage({ ...p, sort: 'last' }), /order by x\.sort_key collate nocase/);
  assert.match(sql.authorPage({ ...p, sort: 'first' }), /order by x\.author collate nocase/);
  assert.match(sql.authorPage({ ...p, sort: 'books' }), /order by x\.count desc, x\.sort_key collate nocase/);
  assert.equal(sql.authorPage(p), sql.authorPage({ ...p, sort: 'last' }));
  assert.match(sql.authorPage(p), /as display/);
  for (const sort of ['name', 'count']) assert.throws(() => sql.authorPage({ ...p, sort }));
});

test('D9: authorLetters follows the name sorts only', () => {
  assert.match(sql.authorLetters(), /as firstRow/);
  assert.match(sql.authorLetters(), /count\(\*\) as n/);
  assert.match(sql.authorLetters({ sort: 'first' }), /x\.author collate nocase/);
  assert.throws(() => sql.authorLetters({ sort: 'books' }));
  assert.match(sql.authorLetters({ q: "O'B" }), /'o''b'/);
});

test('D10: search scopes to the folder or the whole library and reports matchField', () => {
  const p = { q: 'x', sort: 'title', limit: 5, offset: 0 };
  const lib = sql.search({ ...p, scope: 'library', folder: "Bob's" });
  assert.doesNotMatch(lib, /Bob''s/);
  assert.match(sql.search({ ...p, scope: 'folder', folder: "Bob's" }), /'Bob''s'/);
  assert.match(lib, /as matchField/);
  assert.match(lib, /coalesce\(series, ''\)/);
  assert.throws(() => sql.search({ ...p, scope: 'shelf', folder: '' }));
  assert.equal(sql.folderSearch({ ...p, folder: 'A' }), sql.search({ ...p, scope: 'folder', folder: 'A' }));
});

test('D11: suggestions escape the query and return the top 5', () => {
  assert.match(sql.seriesSuggest("Ender's"), /'ender''s'/);
  assert.match(sql.authorSuggest("O'Brian"), /'o''brian'/);
  for (const q of [sql.authorSuggest('x'), sql.authorSuggest(' ')]) assert.match(q, /limit 5$/);
  // Series cut their top 5 first, then compute next_free for those rows only.
  for (const q of [sql.seriesSuggest('x'), sql.seriesSuggest('')]) assert.match(q, /limit 5\) select .* as next_free from s/);
});

test('folder sorts: progress puts books in progress first; every sort reaches search', () => {
  const q = sql.folderPage({ folder: '', sort: 'progress', limit: 5, offset: 0 });
  assert.match(q, /progress/);
  assert.match(sql.search({ scope: 'library', folder: '', q: 'x', sort: 'progress', limit: 5, offset: 0 }), /progress desc/);
  assert.ok(sql.SORTS.includes('progress'));
});

test('folderPage counts store rows apart from folders', () => {
  assert.match(sql.folderPage({ folder: '', sort: 'title', limit: 5, offset: 0 }), /sum\(i\.kind = 'store'\) over \(\) as stores/);
});

test('Batch B: series and author books carry up_next; the number sort is the series order; author rows count series', () => {
  const p = { limit: 5, offset: 0 };
  assert.match(sql.seriesBooks({ ...p, series: 'S' }), /as up_next/);
  assert.match(sql.authorBooks({ ...p, author: 'A' }), /as up_next/);
  assert.match(sql.seriesBooks({ ...p, series: 'S', sort: 'number' }), /series_index nulls last/);
  assert.match(sql.authorPage(p), /as series_count/);
  assert.match(sql.upNextAll("series = 'x'"), /series = 'x'/);
});

test('Batch B: search can be scoped to one series', () => {
  const p = { q: 'x', sort: 'title', limit: 5, offset: 0 };
  const q = sql.search({ ...p, scope: 'series', series: "Ender's" });
  assert.match(q, /series = 'Ender''s'/);
  assert.match(q, /as matchField/);
  assert.throws(() => sql.search({ ...p, scope: 'series' }));
});

test('syncLink reads the alias only for the file it was made for', () => {
  const q = sql.syncLink("A/Bob's.mobi");
  assert.match(q, /where s\.path = 'A\/Bob''s\.mobi'/);
  assert.match(q, /s\.alias_of = b\.kosync_id/);
});

test('libraryBooks takes the folder sorts and rejects others', () => {
  for (const sort of ['title', 'author', 'added', 'progress']) assert.match(sql.libraryBooks({ sort, limit: 5, offset: 10 }), /limit 5 offset 10/);
  assert.throws(() => sql.libraryBooks({ sort: 'size', limit: 5, offset: 0 }));
});
