import { seriesBooks, seriesLetters, seriesPage } from '../data/sql.mjs';
import { Collection, useLetterRail, useScreenPrefs } from './Collection.jsx';
import { useScopeSearch } from './SearchView.jsx';
import { plural, seriesCaption, seriesSummary, seriesTileCaption } from './logic.mjs';

// The list view in the Name sort has letter headers and the A–Z rail, as the Authors list (cover view and the Books sort are
// plain pages). Pages are cut in SQL from the per-letter runs (seriesLetters).
export function SeriesList({ ctx }) {
  const prefs = useScreenPrefs('series');
  const search = useScopeSearch(ctx, 'series', undefined, prefs.view, prefs.sort);
  const lettered = prefs.view === 'list' && prefs.sort === 'name';
  const { sections, ready, side } = useLetterRail(ctx, lettered ? seriesLetters({ sort: prefs.sort }) : null, lettered);
  return (
    <Collection ctx={ctx} prefs={prefs} memoryKey="series" sections={sections} ready={ready} rangeLabel={lettered} side={side}
      note={seriesTileCaption} secondary={seriesCaption}
      build={(sort, limit, offset) => seriesPage({ sort, limit, offset })}
      decorate={(rows) => rows.map((r) => ({ ...r, kind: 'series', name: r.series }))}
      onPress={(r) => ctx.dispatch({ type: 'push', screen: { name: 'seriesDetail', series: r.series } })}
      emptyText="No series yet."
      header={{ title: 'Series', count: (n) => plural(n, 'series', 'series'), onSearch: search }}
      summary={(total, rows) => `${plural(total, 'series', 'series')} · ${plural(rows.length ? rows[0].books || 0 : 0, 'book')} in a series`} />
  );
}

// SPEC §3.6: every book of the series is fetched once and paged here (a series is small), so the summary line counts them
// all and a page turn needs no query. Captions carry `#n`, and Up next comes with the rows (D7).
export function SeriesDetail({ ctx, series }) {
  const prefs = useScreenPrefs('seriesBooks');
  const search = useScopeSearch(ctx, 'seriesBooks', undefined, prefs.view, prefs.sort, series);
  return (
    <Collection ctx={ctx} prefs={prefs} deps={[series]} memoryKey={`series:${series}`} whole numbered
      build={(sort, limit, offset) => seriesBooks({ series, sort, limit, offset })}
      onPress={ctx.openItem}
      onLongPress={(item) => ctx.dispatch({ type: 'push', screen: { name: 'actions', item } })}
      lead={seriesSummary}
      header={{ title: series, crumb: 'Series ›', onSearch: search }}
      summary={() => "Numbers come from the book's series metadata"} />
  );
}
