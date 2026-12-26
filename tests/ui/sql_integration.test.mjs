import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import * as sql from '../../extension/kokindle/data/sql.mjs';

const repo = path.resolve(import.meta.dirname, '../..');

test('every query runs against a real index', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kok-'));
  const docs = path.join(tmp, 'documents');
  fs.mkdirSync(path.join(docs, "Bob's Books"), { recursive: true });
  fs.mkdirSync(path.join(docs, 'Downloads/Items01'), { recursive: true });
  fs.writeFileSync(path.join(docs, "Bob's Books", "Death's End - Cixin Liu.pdf"), 'a');
  fs.writeFileSync(path.join(docs, 'Ann & Bo - X.txt'), 'b');
  fs.writeFileSync(path.join(docs, 'Downloads/Items01/s.kfx'), 'c');
  const env = { ...process.env, KOKINDLE_DOCUMENTS: docs, KOKINDLE_STATE: path.join(tmp, 'state'),
    KOKINDLE_CC_DB: path.join(tmp, 'cc.db'), PYTHONPATH: path.join(repo, 'extension/kokindle/indexer') };
  execFileSync(path.join(repo, '.venv/bin/python'), ['-m', 'kokindle_index', 'scan'], { env });
  execFileSync(path.join(repo, '.venv/bin/python'), ['-m', 'kokindle_index', 'set-series', '--',
    "Bob's Books/Death's End - Cixin Liu.pdf", "Ender's", '2'], { env });
  const db = path.join(tmp, 'state/index.db');
  const q = (s) => JSON.parse(execFileSync('sqlite3', ['-json', `file:${db}?mode=ro`, s], { encoding: 'utf8' }) || '[]');

  const root = q(sql.folderPage({ folder: '', sort: 'title', limit: 15, offset: 0 }));
  assert.deepEqual(root.map((r) => [r.kind, r.name]),
    [['folder', "Bob's Books"], ['store', 'Kindle Store'], ['book', 'Ann & Bo - X.txt']]);
  assert.equal(root[0].total, 3);
  // Folder and store rows are counted over the whole folder, for the status line.
  assert.equal(root[0].folders, 2);
  assert.equal(root[0].stores, 1);
  for (const sort of sql.SORTS) assert.equal(q(sql.folderPage({ folder: "Bob's Books", sort, limit: 5, offset: 0 })).length, 1);
  assert.equal(q(sql.folderInfo("Bob's Books"))[0].view_mode, 'mosaic');
  assert.deepEqual(q(sql.seriesPage({ limit: 5, offset: 0 })).map((r) => [r.series, r.count]), [["Ender's", 1]]);
  assert.equal(q(sql.seriesPage({ limit: 5, offset: 0 }))[0].books, 1);
  assert.deepEqual(q(sql.scanProgress()).map((r) => r.key).sort(), ['scan_done', 'scan_state', 'scan_total']);
  assert.equal(q(sql.seriesBooks({ series: "Ender's", limit: 5, offset: 0 }))[0].series_index, 2);
  assert.deepEqual(q(sql.authorPage({ limit: 5, offset: 0 })).map((r) => r.author), ['Cixin Liu', 'X']);
  assert.equal(q(sql.authorBooks({ author: 'Cixin Liu', limit: 5, offset: 0 }))[0].kind, 'book');
  assert.deepEqual(q(sql.childFolders('')).map((r) => r.path), ["Bob's Books", 'Downloads']);

  assert.deepEqual(q(sql.recentBooks({ limit: 5, offset: 0 })), []);
  assert.deepEqual(q(sql.hasRecent()), []);
  execFileSync(path.join(repo, '.venv/bin/python'), ['-m', 'kokindle_index', 'touch', '--', 'Ann & Bo - X.txt'], { env });
  const recent = q(sql.recentBooks({ limit: 5, offset: 0 }));
  assert.deepEqual(recent.map((r) => [r.kind, r.path, r.total]), [['book', 'Ann & Bo - X.txt', 1]]);
  assert.equal(q(sql.hasRecent()).length, 1);
  assert.equal(q(sql.bookUuid('Ann & Bo - X.txt')).length, 1);
});

test('folder, series and author rows carry up to 4 covers, folders including subfolders', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kok-'));
  const docs = path.join(tmp, 'documents');
  fs.mkdirSync(path.join(docs, 'Saga/Deep'), { recursive: true });
  fs.mkdirSync(path.join(docs, 'Sagas'), { recursive: true });
  for (const n of ['a', 'b', 'c']) fs.writeFileSync(path.join(docs, 'Saga', `${n} - Ann.pdf`), n);
  for (const n of ['d', 'e']) fs.writeFileSync(path.join(docs, 'Saga/Deep', `${n} - Ann.pdf`), n);
  fs.writeFileSync(path.join(docs, 'Sagas', '0 - Bo.pdf'), 'z');
  const env = { ...process.env, KOKINDLE_DOCUMENTS: docs, KOKINDLE_STATE: path.join(tmp, 'state'),
    KOKINDLE_CC_DB: path.join(tmp, 'cc.db'), PYTHONPATH: path.join(repo, 'extension/kokindle/indexer') };
  const py = path.join(repo, '.venv/bin/python');
  execFileSync(py, ['-m', 'kokindle_index', 'scan'], { env });
  for (const b of ['Saga/a - Ann.pdf', 'Saga/Deep/d - Ann.pdf']) {
    execFileSync(py, ['-m', 'kokindle_index', 'set-series', '--', b, 'S', '1'], { env });
  }
  const db = path.join(tmp, 'state/index.db');
  execFileSync(py, ['-c', "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); " +
    "c.execute(\"update books set cover = '/t/' || filename\"); c.commit()", db]);
  const q = (s) => JSON.parse(execFileSync('sqlite3', ['-json', `file:${db}?mode=ro`, s], { encoding: 'utf8' }) || '[]');
  const covers = (r) => JSON.parse(r.covers);

  const root = q(sql.folderPage({ folder: '', sort: 'title', limit: 15, offset: 0 }));
  const saga = root.find((r) => r.path === 'Saga');
  // Sagas/0 sorts first, so a prefix match leaking into the Saga sibling would show here.
  assert.deepEqual(covers(saga), ['/t/a - Ann.pdf', '/t/b - Ann.pdf', '/t/c - Ann.pdf', '/t/d - Ann.pdf']);
  assert.deepEqual(covers(root.find((r) => r.path === 'Sagas')), ['/t/0 - Bo.pdf']);
  const deep = q(sql.folderPage({ folder: 'Saga', sort: 'title', limit: 15, offset: 0 })).find((r) => r.kind === 'folder');
  assert.deepEqual(covers(deep), ['/t/d - Ann.pdf', '/t/e - Ann.pdf']);
  assert.deepEqual(covers(q(sql.seriesPage({ limit: 5, offset: 0 }))[0]), ['/t/a - Ann.pdf', '/t/d - Ann.pdf']);
  const ann = q(sql.authorPage({ limit: 5, offset: 0 })).find((r) => r.author === 'Ann');
  assert.equal(covers(ann).length, 4);

  // Duplicate books share a cover file; a mosaic lists each file once.
  execFileSync(py, ['-c', "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); " +
    "c.execute(\"update books set cover = '/t/same' where dir = 'Saga'\"); c.commit()", db]);
  const saga2 = q(sql.folderPage({ folder: '', sort: 'title', limit: 15, offset: 0 })).find((r) => r.path === 'Saga');
  assert.deepEqual(covers(saga2), ['/t/same', '/t/d - Ann.pdf', '/t/e - Ann.pdf']);
  // Paging still works with covers computed after the page is cut.
  const p2 = q(sql.folderPage({ folder: '', sort: 'title', limit: 1, offset: 1 }));
  assert.deepEqual(p2.map((r) => [r.path, r.total]), [['Sagas', 2]]);
  assert.deepEqual(Object.keys(q(sql.seriesPage({ limit: 5, offset: 0 }))[0]).sort(), ['books', 'count', 'covers', 'first_author', 'next_free', 'read', 'series', 'total']);
});

test('search folds case and accents, stays in the folder subtree and matches literally', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kok-'));
  const docs = path.join(tmp, 'documents');
  const files = ['Bob/Émile - Zola.txt', 'Bob/sub/Deep 100% - A.txt', 'Bobby/Emile Two - B.txt', 'Other/Ender_s - C.txt'];
  for (const f of files) {
    fs.mkdirSync(path.dirname(path.join(docs, f)), { recursive: true });
    fs.writeFileSync(path.join(docs, f), f);
  }
  const env = { ...process.env, KOKINDLE_DOCUMENTS: docs, KOKINDLE_STATE: path.join(tmp, 'state'),
    KOKINDLE_CC_DB: path.join(tmp, 'cc.db'), PYTHONPATH: path.join(repo, 'extension/kokindle/indexer') };
  const py = path.join(repo, '.venv/bin/python');
  execFileSync(py, ['-m', 'kokindle_index', 'scan'], { env });
  execFileSync(py, ['-m', 'kokindle_index', 'set-authors', '--', 'Bob/Émile - Zola.txt', '["Ålice Ørsted"]'], { env });
  execFileSync(py, ['-m', 'kokindle_index', 'set-series', '--', 'Other/Ender_s - C.txt', "Ender's Saga", '1'], { env });
  const db = path.join(tmp, 'state/index.db');
  const q = (s) => JSON.parse(execFileSync('sqlite3', ['-json', `file:${db}?mode=ro`, s], { encoding: 'utf8' }) || '[]');
  const find = (folder, text) => q(sql.folderSearch({ folder, q: text, sort: 'title', limit: 10, offset: 0 }));
  const paths = (rows) => rows.map((r) => r.path);

  assert.deepEqual(paths(find('Bob', 'EMILE')), ['Bob/Émile - Zola.txt']);
  assert.equal(find('Bob', 'EMILE')[0].kind, 'book');
  assert.deepEqual(paths(find('', '100%')), ['Bob/sub/Deep 100% - A.txt']);
  assert.deepEqual(paths(find('', '_')), ['Other/Ender_s - C.txt']);
  const all = find('', 'émile');
  assert.deepEqual(paths(all).sort(), ['Bob/Émile - Zola.txt', 'Bobby/Emile Two - B.txt']);
  assert.equal(all[0].total, 2);
  assert.deepEqual(paths(find('', 'alice orsted')), ['Bob/Émile - Zola.txt']);
  assert.deepEqual(q(sql.seriesPage({ limit: 5, offset: 0, q: "ENDER'S" })).map((r) => r.series), ["Ender's Saga"]);
  assert.deepEqual(q(sql.seriesPage({ limit: 5, offset: 0, q: 'nope' })), []);
  assert.deepEqual(q(sql.authorPage({ limit: 5, offset: 0, q: 'ALICE' })).map((r) => r.author), ['Ålice Ørsted']);
});

// Indexes the files (a trailing / makes an empty folder); edits: python lines run on connection c.
function fixture(files, edits = '') {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kok-'));
  const docs = path.join(tmp, 'documents');
  fs.mkdirSync(docs);
  for (const f of files) {
    const abs = path.join(docs, f);
    fs.mkdirSync(f.endsWith('/') ? abs : path.dirname(abs), { recursive: true });
    if (!f.endsWith('/')) fs.writeFileSync(abs, f);
  }
  const env = { ...process.env, KOKINDLE_DOCUMENTS: docs, KOKINDLE_STATE: path.join(tmp, 'state'),
    KOKINDLE_CC_DB: path.join(tmp, 'cc.db'), PYTHONPATH: path.join(repo, 'extension/kokindle/indexer') };
  const py = path.join(repo, '.venv/bin/python');
  execFileSync(py, ['-m', 'kokindle_index', 'scan'], { env });
  const db = path.join(tmp, 'state/index.db');
  const edit = (code) => execFileSync(py, ['-c', `import sqlite3,sys\nc=sqlite3.connect(sys.argv[1])\n${code}\nc.commit()`, db]);
  if (edits) edit(edits);
  const q = (s) => JSON.parse(execFileSync('sqlite3', ['-json', `file:${db}?mode=ro`, s], { encoding: 'utf8' }) || '[]');
  return { q, edit };
}

test('D5: folder rows count their subfolders and books; picker rows count subfolders', () => {
  const { q } = fixture(['Saga/a - A.pdf', 'Saga/b - A.pdf', 'Saga/Deep/c - A.pdf', 'Saga/Two/', 'Empty/', 'r - A.pdf',
    'Downloads/Items01/s.kfx']);
  const root = q(sql.folderPage({ folder: '', sort: 'title', limit: 15, offset: 0 }));
  const by = (p) => root.find((r) => r.path === p);
  assert.deepEqual([by('Saga').subfolders, by('Saga').books, by('Saga').items], [2, 2, 4]);
  assert.deepEqual([by('Empty').subfolders, by('Empty').books, by('Empty').items], [0, 0, 0]);
  assert.deepEqual([by('Downloads/Items01').subfolders, by('Downloads/Items01').books], [0, 1]);
  assert.deepEqual([by('r - A.pdf').subfolders, by('r - A.pdf').books, by('r - A.pdf').items], [null, null, null]);
  // The window count of folder rows is unchanged.
  assert.equal(root[0].folders, 3);
  assert.deepEqual(q(sql.childFolders('')).map((r) => [r.path, r.subfolders]), [['Downloads', 1], ['Empty', 0], ['Saga', 2]]);
});

const SERIES = ['1 - Martha Wells.epub', '2 - Martha Wells.epub', '2.5 - Martha Wells.epub', '3 - Martha Wells.epub',
  '4a - Martha Wells.epub', '4b - Martha Wells.epub', 'x - Martha Wells.epub', 'other - Bo.epub'];
const IN_SERIES = "for f, i in [('1', 1), ('2', 2), ('2.5', 2.5), ('3', 3), ('4a', 4), ('4b', 4), ('x', None)]: " +
  "c.execute(\"update books set series = 'MB', series_index = ? where filename = ? || ' - Martha Wells.epub'\", (i, f))";
const read = (names, p = 1.0) => names.map((n) => `c.execute("update books set progress = ${p}, read_state = '${p >= 0.995 ? 'finished' : 'reading'}' ` +
  `where filename = '${n} - Martha Wells.epub'")`).join('; ');

test('D6: series rows carry read count, first author and the next free number', () => {
  const { q, edit } = fixture(SERIES, `${IN_SERIES}\n${read(['1', '2'])}; ${read(['3'], 0.995)}; ${read(['4a'], 0.5)}`);
  const [mb] = q(sql.seriesPage({ limit: 5, offset: 0 }));
  assert.deepEqual([mb.series, mb.count, mb.read, mb.first_author, mb.next_free], ['MB', 7, 3, 'Martha Wells', 5]);
  edit("c.execute(\"update books set series_index = 6.5 where filename like 'x -%'\")");
  assert.equal(q(sql.seriesPage({ limit: 5, offset: 0 }))[0].next_free, 7);
  edit("c.execute('update books set series_index = null')");
  assert.equal(q(sql.seriesPage({ limit: 5, offset: 0 }))[0].next_free, 1);
});

test('D7: upNext is the first unread book after the highest-numbered read one', () => {
  const { q, edit } = fixture(SERIES, IN_SERIES);
  const next = () => {
    const rows = q(sql.upNext('MB'));
    return rows.length ? rows[0].path : null;
  };
  // Nothing read: the lowest number.
  assert.equal(next(), '1 - Martha Wells.epub');
  // A book in progress keeps its percent and is skipped: up next is the first unstarted unread book above the bar.
  edit(`${read(['1'])}; ${read(['2'], 0.4)}`);
  assert.equal(next(), '2.5 - Martha Wells.epub');
  // Opened (even at 0%) counts as started.
  edit("c.execute(\"update books set last_opened = 5 where filename like '2.5 -%'\")");
  assert.equal(next(), '3 - Martha Wells.epub');
  edit("c.execute(\"update books set last_opened = null where filename like '2.5 -%'\")");
  // Read books are skipped over: #2.5 is unread but below the highest read (#3); #2 is in progress.
  edit(read(['3']));
  assert.equal(next(), '4a - Martha Wells.epub');
  // Equal numbers: by title, then path; one of them read raises the bar past both.
  edit(read(['4a']));
  assert.equal(next(), 'x - Martha Wells.epub');
  // A book without a number comes after every numbered one; a read one does not raise the bar.
  edit(read(['4b', 'x']));
  assert.equal(next(), null);
  edit("c.execute('update books set progress = null, read_state = null'); " + read(['x']));
  assert.equal(next(), '1 - Martha Wells.epub');
  assert.deepEqual(q(sql.upNext('nope')), []);
});

test('D8, D9: authors sort by last name, first name or books; letters map to their first row', () => {
  const { q } = fixture(['a - Martha Wells.pdf', 'b - Martha Wells.pdf', 'c - Ann Leckie.pdf', 'd - Plato.pdf',
    'e - Émile Zola.pdf', 'f - 50cent.pdf']);
  const authors = (sort) => q(sql.authorPage({ sort, limit: 10, offset: 0 })).map((r) => r.display);
  assert.deepEqual(authors('last'), ['50cent', 'Leckie, Ann', 'Plato', 'Wells, Martha', 'Zola, Émile']);
  assert.deepEqual(q(sql.authorPage({ sort: 'first', limit: 10, offset: 0 })).map((r) => r.author),
    ['50cent', 'Ann Leckie', 'Martha Wells', 'Plato', 'Émile Zola']);
  assert.deepEqual(authors('books')[0], 'Wells, Martha');
  assert.deepEqual(q(sql.authorLetters()), [{ letter: '#', firstRow: 0, n: 1 }, { letter: 'L', firstRow: 1, n: 1 },
    { letter: 'P', firstRow: 2, n: 1 }, { letter: 'W', firstRow: 3, n: 1 }, { letter: 'Z', firstRow: 4, n: 1 }]);
  // Accents fold into the plain letter, so É files under E.
  assert.deepEqual(q(sql.authorLetters({ sort: 'first' })).map((r) => [r.letter, r.firstRow]),
    [['#', 0], ['A', 1], ['M', 2], ['P', 3], ['E', 4]]);
  // With a query, rows count within the filtered list, as authorPage pages it.
  assert.deepEqual(q(sql.authorLetters({ q: 'a' })).map((r) => [r.letter, r.firstRow]),
    [['L', 0], ['P', 1], ['W', 2], ['Z', 3]]);
});

test('seriesLetters returns runs of series in seriesPage name order, with their counts', () => {
  // Under nocase É sorts after Z, so E has two runs; '100 Years' and '_Odd' share the # run (digits, symbols).
  const names = ['100 Years', '_Odd', 'Alpha', 'Atlas', 'Beta', 'Eve', 'Zed', 'Émile'];
  const { q } = fixture(names.map((n, i) => `s${i} - Au.pdf`),
    `for i, n in enumerate(${JSON.stringify(names)}):\n c.execute("update books set series = ?, series_index = 1 where filename = ?", (n, f's{i} - Au.pdf'))`);
  const page = q(sql.seriesPage({ limit: 50, offset: 0 })).map((r) => r.series);
  assert.deepEqual(page, ['100 Years', '_Odd', 'Alpha', 'Atlas', 'Beta', 'Eve', 'Zed', 'Émile']);
  const runs = q(sql.seriesLetters()).map((r) => [r.letter, r.firstRow, r.n]);
  assert.deepEqual(runs, [['#', 0, 2], ['A', 2, 2], ['B', 4, 1], ['E', 5, 1], ['Z', 6, 1], ['E', 7, 1]]);
  assert.equal(runs.reduce((a, r) => a + r[2], 0), page.length);
  // A query narrows the list the rows are counted in, as seriesPage pages it; accents fold in the match.
  assert.deepEqual(q(sql.seriesLetters({ q: 'emile' })).map((r) => [r.letter, r.firstRow, r.n]), [['E', 0, 1]]);
  assert.deepEqual(q(sql.seriesLetters({ q: 'zz' })), []);
  assert.throws(() => sql.seriesLetters({ sort: 'count' }));
});

test('D10: search by scope, matching title, author or series, with the matched field', () => {
  const { q } = fixture(['Sci/Dune - Frank Herbert.epub', 'Sci/Deep/Children of Dune - Frank Herbert.epub',
    'Other/Sandworms - Kevin Dunewalker.epub', 'Other/Arrakis Tales - Bo.epub'],
  "c.execute(\"update books set series = 'Dune Saga' where filename like 'Arrakis%'\")");
  const find = (scope, folder, text) => q(sql.search({ scope, folder, q: text, sort: 'title', limit: 10, offset: 0 }))
    .map((r) => [r.path, r.matchField]);
  assert.deepEqual(find('library', 'Sci', 'dune'), [
    ['Other/Arrakis Tales - Bo.epub', 'series'],
    ['Sci/Deep/Children of Dune - Frank Herbert.epub', 'title'],
    ['Sci/Dune - Frank Herbert.epub', 'title'],
    ['Other/Sandworms - Kevin Dunewalker.epub', 'author'],
  ]);
  assert.deepEqual(find('folder', 'Sci', 'dune').map((r) => r[0]),
    ['Sci/Deep/Children of Dune - Frank Herbert.epub', 'Sci/Dune - Frank Herbert.epub']);
  assert.deepEqual(find('folder', 'Sci', 'herbert.epub'), [
    ['Sci/Deep/Children of Dune - Frank Herbert.epub', 'file'], ['Sci/Dune - Frank Herbert.epub', 'file']]);
  assert.equal(q(sql.search({ scope: 'library', folder: '', q: 'dune', sort: 'title', limit: 1, offset: 0 }))[0].total, 4);
});

test('D11: series and author suggestions, prefix matches first, then by size, top 5', () => {
  const files = [];
  const names = ['Murderbot', 'Murderbot', 'Murderbot', 'The Murder Club', 'Murder Ballads', 'Ballads', 'A', 'B', 'C', 'D'];
  names.forEach((s, i) => files.push(`b${i} - ${i < 3 ? 'Martha Wells' : 'Mark Twain'}.pdf`));
  const { q } = fixture(files, `for i, s in enumerate(${JSON.stringify(names)}): ` +
    "c.execute('update books set series = ?, series_index = ? where filename like ?', (s, i + 0.5, f'b{i} -%'))");
  assert.deepEqual(q(sql.seriesSuggest('MURDER')).map((r) => [r.series, r.count, r.next_free]),
    [['Murderbot', 3, 3], ['Murder Ballads', 1, 5], ['The Murder Club', 1, 4]]);
  assert.equal(q(sql.seriesSuggest('')).length, 5);
  assert.deepEqual(q(sql.seriesSuggest(''))[0].series, 'Murderbot');
  assert.deepEqual(q(sql.authorSuggest('mar')).map((r) => [r.author, r.count]), [['Mark Twain', 7], ['Martha Wells', 3]]);
  assert.deepEqual(q(sql.authorSuggest('wells')).map((r) => r.author), ['Martha Wells']);
  assert.deepEqual(q(sql.authorSuggest('zzz')), []);
});

test('Batch B: up_next on series and author books agrees with upNext; author rows count their series', () => {
  const files = [...SERIES, 'Sol/9 - Martha Wells.epub', 'o1 - Bo.epub', 'o2 - Bo.epub'];
  const { q, edit } = fixture(files, `${IN_SERIES}\n` +
    "c.execute(\"update books set series = 'Bo Saga', series_index = 1 where filename like 'o1 -%'\"); " +
    "c.execute(\"update books set series = 'Bo Saga', series_index = 2 where filename like 'o2 -%'\"); " +
    "c.execute(\"update books set series = 'MB', series_index = 9 where filename like '9 -%'\")");
  const flagged = (rows) => rows.filter((r) => r.up_next).map((r) => r.path);
  const bySeries = (series) => flagged(q(sql.seriesBooks({ series, limit: 50, offset: 0 })));
  const wells = () => flagged(q(sql.authorBooks({ author: 'Martha Wells', limit: 50, offset: 0 })));
  const same = () => assert.deepEqual(bySeries('MB'), q(sql.upNext('MB')).map((r) => r.path));
  assert.deepEqual(bySeries('Bo Saga'), ['o1 - Bo.epub']);
  assert.deepEqual(wells(), ['1 - Martha Wells.epub']);
  same();
  edit(read(['1', '2', '2.5', '3']));
  assert.deepEqual(wells(), ['4a - Martha Wells.epub']);
  same();
  // One of the equal numbers read raises the bar past both: the next number up.
  edit(read(['4a']));
  assert.deepEqual(wells(), ['Sol/9 - Martha Wells.epub']);
  same();
  edit(read(['9']));
  assert.deepEqual(wells(), ['x - Martha Wells.epub']);
  edit(read(['x']));
  assert.deepEqual(wells(), []);
  same();
  // o1 is in progress, so Bo Saga's up next moves to o2.
  edit(read(['o1'], 0.4).replace(/ - Martha Wells/g, ' - Bo'));
  assert.deepEqual(flagged(q(sql.authorBooks({ author: 'Bo', limit: 5, offset: 0 }))), ['o2 - Bo.epub']);
  const row = (a) => q(sql.authorPage({ limit: 10, offset: 0 })).find((r) => r.author === a);
  assert.deepEqual([row('Martha Wells').count, row('Martha Wells').series_count], [8, 1]);
  assert.deepEqual([row('Bo').count, row('Bo').series_count], [3, 1]);
});

test('Batch B: search in one series matches its books only, literally', () => {
  const { q } = fixture(['a - Martha Wells.epub', 'b_ - Martha Wells.epub', 'c - Bo.epub'],
    "c.execute(\"update books set series = 'MB' where filename like 'a -%' or filename like 'b_ -%'\"); " +
    "c.execute(\"update books set series = 'Other' where filename like 'c -%'\")");
  const find = (series, text) => q(sql.search({ scope: 'series', series, q: text, sort: 'title', limit: 10, offset: 0 })).map((r) => r.path);
  assert.deepEqual(find('MB', 'wells'), ['a - Martha Wells.epub', 'b_ - Martha Wells.epub']);
  assert.deepEqual(find('MB', '_'), ['b_ - Martha Wells.epub']);
  assert.deepEqual(find('MB', 'bo'), []);
  assert.deepEqual(find('Other', 'bo'), ['c - Bo.epub']);
});


test('D9: authorLetters returns runs of rows in page order, with their counts', () => {
  // Under the first-name sort É sorts after Z (nocase folds A-Z only), so the letter E has two runs: the counts must
  // follow the rows, not the letter, or the headers of a page would be misplaced.
  const names = ['Ann Adams', 'Alan Adler', 'Bea Brown', 'Eve Smith', 'Émile Zola', 'Zed Young'];
  const { q } = fixture(names.map((n) => `b - ${n}.pdf`));
  const runs = q(sql.authorLetters({ sort: 'first' })).map((r) => [r.letter, r.firstRow, r.n]);
  assert.deepEqual(runs, [['A', 0, 2], ['B', 2, 1], ['E', 3, 1], ['Z', 4, 1], ['E', 5, 1]]);
  const total = q(sql.authorPage({ sort: 'first', limit: 50, offset: 0 })).length;
  assert.equal(runs.reduce((a, r) => a + r[2], 0), total);
  assert.deepEqual(q(sql.authorLetters({ sort: 'last', q: 'zz' })), []);
});

test('latestBooks and libraryBooks against a real index', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'kok-'));
  const docs = path.join(tmp, 'documents');
  fs.mkdirSync(path.join(docs, 'Downloads/Items01'), { recursive: true });
  const env = { ...process.env, KOKINDLE_DOCUMENTS: docs, KOKINDLE_STATE: path.join(tmp, 'state'),
    KOKINDLE_CC_DB: path.join(tmp, 'cc.db'), PYTHONPATH: path.join(repo, 'extension/kokindle/indexer') };
  const py = path.join(repo, '.venv/bin/python');
  const scan = () => execFileSync(py, ['-m', 'kokindle_index', 'scan'], { env });
  const db = path.join(tmp, 'state/index.db');
  const q = (s) => JSON.parse(execFileSync('sqlite3', ['-json', `file:${db}?mode=ro`, s], { encoding: 'utf8' }) || '[]');
  const put = (name, mtime) => { fs.writeFileSync(path.join(docs, name), name); fs.utimesSync(path.join(docs, name), mtime, mtime); };
  scan();
  assert.deepEqual(q(sql.latestBooks({ limit: 10, offset: 0 })), []);
  assert.deepEqual(q(sql.libraryBooks({ sort: 'title', limit: 10, offset: 0 })), []);

  const names = Array.from({ length: 55 }, (_, i) => `b${String(i).padStart(2, '0')}.pdf`);
  names.forEach((n, i) => put(n, 1000 + i));
  put('Downloads/Items01/s.kfx', 500);
  scan(); // one batch: all share added_at, so the file date decides
  const first = q(sql.latestBooks({ limit: 10, offset: 0 }));
  assert.deepEqual(first.map((r) => r.path), names.slice(-10).reverse());
  assert.equal(first[0].total, 50);
  assert.equal(first[0].kind, 'book');
  assert.equal(q(sql.latestBooks({ limit: 10, offset: 45 })).length, 5);

  execFileSync(py, ['-c', "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('update books set added_at = 1000'); c.commit()", db]);
  put('ancient.pdf', 1);
  scan();
  assert.equal(q(sql.latestBooks({ limit: 1, offset: 0 }))[0].path, 'ancient.pdf');

  const all = q(sql.libraryBooks({ sort: 'title', limit: 100, offset: 0 }));
  assert.equal(all.length, 57);
  assert.equal(all[0].total, 57);
  assert.ok(all.some((r) => r.path === 'Downloads/Items01/s.kfx'));
  for (const sort of ['author', 'added', 'progress']) assert.equal(q(sql.libraryBooks({ sort, limit: 5, offset: 55 })).length, 2);
});

test('libraryBooks: each sort orders the books, and pages join up', () => {
  // file, title, author, added_at, progress
  const books = [['a', 'birch', 'D', 400, 0], ['b', 'Date', 'F', 600, 0], ['c', 'Ash', 'B', 200, 1],
    ['d', 'Fir', 'E', 500, 0.8], ['e', 'Cedar', 'A', 100, 0], ['f', 'elm', 'C', 300, 0.3]];
  const { q } = fixture(books.map(([f]) => `${f}.pdf`), books.map(([f, title, author, added, progress]) =>
    `c.execute("update books set title = '${title}', authors = '${author}', added_at = ${added}, progress = ${progress} ` +
    `where filename = '${f}.pdf'")`).join('\n'));
  const order = (sort, limit = 10, offset = 0) => q(sql.libraryBooks({ sort, limit, offset })).map((r) => r.path[0]).join('');
  for (const [sort, want] of [['title', 'caebfd'], ['author', 'ecfadb'], ['added', 'bdafce'], ['progress', 'dfaebc']]) {
    assert.equal(order(sort), want, sort);
    assert.equal(order(sort, 3, 0) + order(sort, 3, 3), want, `${sort} pages`);
  }
});
