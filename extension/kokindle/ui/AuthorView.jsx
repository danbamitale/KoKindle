import { authorBooks, authorLetters, authorPage } from '../data/sql.mjs';
import { Collection, useLetterRail, useScreenPrefs } from './Collection.jsx';
import { useScopeSearch } from './SearchView.jsx';
import { authorCaption, authorSummary, dirLine, nextPageHint, plural, withIndexed, withSeriesHeaders } from './logic.mjs';

// SPEC §3.7. Pages are cut in SQL (as many authors as fit, fetched by offset and count). Letter headers count as row slots,
// so the page spans come from the per-letter run counts (authorLetters, planPages): the A–Z rail and its letter -> page
// map need no author rows, and no author is out of reach however long the list. The rail needs the letters in order: the
// list view with the Last name or First name sort; cover view and the Books sort are plain pages.
export function AuthorList({ ctx }) {
  const prefs = useScreenPrefs('authors', 'list');
  const search = useScopeSearch(ctx, 'authors', undefined, prefs.view, prefs.sort);
  const lettered = prefs.view === 'list' && prefs.sort !== 'books';
  const { sections, ready, side } = useLetterRail(ctx, lettered ? authorLetters({ sort: prefs.sort }) : null, lettered);
  return (
    <Collection ctx={ctx} prefs={prefs} memoryKey="authors" listKind="authors" sections={sections} ready={ready}
      rangeLabel={lettered} note={authorCaption} secondary={authorCaption}
      build={(sort, limit, offset) => authorPage({ sort, limit, offset })}
      decorate={(rows) => rows.map((r) => ({ ...r, kind: 'author', name: r.author }))}
      onPress={(r) => ctx.dispatch({ type: 'push', screen: { name: 'authorDetail', author: r.author } })}
      side={side}
      emptyText="No authors yet."
      header={{ title: 'Authors', count: (n) => plural(n, 'author'), onSearch: search }}
      summary={(total, rows, indexed) => withIndexed(plural(total, 'author'), indexed)} />
  );
}

// SPEC §3.8. All of the author's books are fetched once; in the series sort they are grouped into series sections
// (a header links to the series) with Other books last. Cover view pages by tile rows, list view by row slots; the status
// line names the section the next page opens with. No Search.
export function AuthorDetail({ ctx, author }) {
  const prefs = useScreenPrefs('authorBooks', 'list');
  const grouped = prefs.sort === 'series';
  return (
    <Collection ctx={ctx} prefs={prefs} deps={[author]} memoryKey={`author:${author}`} whole numbered={grouped}
      build={(sort, limit, offset) => authorBooks({ author, sort, limit, offset })}
      decorate={(rows, view, sort) => (sort === 'series' ? withSeriesHeaders(rows) : rows)}
      onPress={ctx.openItem}
      onHeader={(h) => ctx.dispatch({ type: 'push', screen: { name: 'seriesDetail', series: h.series } })}
      onLongPress={(item) => ctx.dispatch({ type: 'push', screen: { name: 'actions', item } })}
      secondary={(b) => dirLine(b.dir)}
      lead={authorSummary} leadGap={grouped ? 0 : undefined}
      header={{ title: author, crumb: 'Authors ›' }}
      summary={(total, rows, indexed, nav) => (nav && nextPageHint(nav.pages, nav.page)) || withIndexed(plural(total, 'book'), indexed)} />
  );
}
