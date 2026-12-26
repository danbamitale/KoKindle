import { memo, useEffect, useMemo, useRef, useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { useSetting } from '@kppmods/react';
import { PageArea, errorText, useMeasure, useMounted, usePaged } from './common.jsx';
import { AuthorRow, BookRow, BookTile, BottomBlock, FolderRow, FolderTile, Pager, ScreenHeader, SearchRow, SectionHeader, SeriesTile,
  Rail, StatusLine, SwipeHint, useSwipeHint } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { budget, grid, size, space, tile, type } from './theme.mjs';
import { SCREEN_SORTS, createPageMemory, startPage, emptyMessage, folderMeta, mosaicCovers, pageInfo, pageLayout, pageRangeLabel,
  layoutHeight, letterPages, pageFirstLetter, pageRows, pageSections, planPages, railCells, relTime, sectionsOf, seriesBadge, showHint, statusState, swipePage, validSort, withPlanHeaders } from './logic.mjs';

const pageMemory = createPageMemory();

const isFolder = (item) => item.kind === 'folder' || item.kind === 'store';
const keyOf = (item, i) => item.path || item.series || item.author || item.name || i;
const groupTitle = (item) => item.name || item.series || item.author;

// One tile per item by kind. note(item): caption of series/author tiles; numbered: series numbers in the caption.
function Tile({ item, note, numbered, onPress, onLongPress, style }) {
  const press = () => onPress(item);
  const long = () => onLongPress(item);
  if (item.kind === 'book') {
    return <BookTile item={item} number={numbered ? seriesBadge(item.series_index) : null} onPress={press} onLongPress={long} style={style} />;
  }
  if (isFolder(item)) return <FolderTile item={item} onPress={press} onLongPress={long} style={style} />;
  return <SeriesTile item={item} title={groupTitle(item)} meta={note(item) || ''} onPress={press} onLongPress={long} style={style} />;
}

// Rows of `grid.columns` (5) tiles; gaps are margins on the tiles, so a page adds one View per row only.
// Header rows (author detail) draw full width between the rows of the sections.
// Memoised: a page change renders Collection three times (loading, loaded, nav save); only `rows` changes the tiles.
const TileGrid = memo(function TileGrid({ rows, onHeader, ...rest }) {
  const blocks = [];
  let line = null;
  for (const r of rows) {
    if (r.kind === 'header') {
      blocks.push(r);
      line = null;
    } else {
      if (!line || line.length === grid.columns) blocks.push((line = []));
      line.push(r);
    }
  }
  return (
    <View>
      {blocks.map((b, i) => {
        if (!Array.isArray(b)) return <HeaderRow key={'h' + i + b.name} item={b} onHeader={onHeader} />;
        return (
          <View key={keyOf(b[0], i)} style={{ flexDirection: 'row', marginTop: i === 0 ? 0 : Array.isArray(blocks[i - 1]) ? grid.rowGap : space.sectionTop }}>
            {b.map((item, c) => (
              <Tile key={keyOf(item, c)} item={item} {...rest} style={c ? { marginLeft: grid.columnGap } : null} />
            ))}
          </View>
        );
      })}
    </View>
  );
});

// A section header row: a series header links to the series, a letter header is the shorter Authors one.
function HeaderRow({ item, onHeader }) {
  return <SectionHeader title={item.name} count={item.count} letter={item.letter} onPress={item.series ? () => onHeader(item) : undefined} />;
}

// secondary(item): row subtitle. numbered: a series-number column on book rows (blank for books outside a series).
// query: search results, whose book rows are the SearchRow with the match at 600.
const RowList = memo(function RowList({ rows, secondary, numbered, query, rowHeight, onPress, onLongPress, onHeader }) {
  return (
    <View style={{ alignSelf: 'stretch' }}>
      {rows.map((item, i) => {
        if (item.kind === 'header') return <HeaderRow key={'h' + i + item.name} item={item} onHeader={onHeader} />;
        const press = () => onPress(item);
        const long = () => onLongPress(item);
        const key = keyOf(item, i);
        if (isFolder(item)) {
          return <FolderRow key={key} item={item} meta={folderMeta(item)} onPress={press} onLongPress={long} />;
        }
        if (item.kind !== 'book') {
          return <AuthorRow key={key} title={item.display || groupTitle(item)} subtitle={secondary(item) || ''} covers={mosaicCovers(item)}
            height={rowHeight} onPress={press} onLongPress={long} />;
        }
        if (query != null) return <SearchRow key={key} item={item} query={query} height={rowHeight} onPress={press} onLongPress={long} />;
        return <BookRow key={key} item={item} subtitle={secondary(item) ?? item.authors}
          badge={numbered ? seriesBadge(item.series_index) || '' : undefined} height={rowHeight} onPress={press} onLongPress={long} />;
      })}
    </View>
  );
});

// View and sort for screens without their own store, kept in kppmods settings as <key>View / <key>Sort.
export function useScreenPrefs(key, defaultView = 'mosaic') {
  const sorts = SCREEN_SORTS[key];
  const [view, setView] = useSetting(`${key}View`, defaultView);
  const [sort, setSort] = useSetting(`${key}Sort`, sorts[0]);
  return { view: view === 'list' || view === 'mosaic' ? view : defaultView, sort: validSort(sorts, sort), sorts, setView, setSort };
}

// The A–Z rail of a list in a letter order (Authors, Series): lettersSql is the query of the letter runs (authorLetters,
// seriesLetters; null when `on` is false) and `on` says the list is lettered (list view, a letter sort). Returns the
// Collection props `sections`, `ready` and `side`; the rail needs no rows, only the runs. rangeLabel is `on`.
export function useLetterRail(ctx, lettersSql, on) {
  const mounted = useMounted();
  const [state, setState] = useState({ sql: null, runs: null });
  useEffect(() => {
    if (!on) return;
    ctx.client.query(lettersSql).then(
      (runs) => mounted.current && setState({ sql: lettersSql, runs }),
      (e) => { if (mounted.current) { ctx.setError(e); setState({ sql: lettersSql, runs: [] }); } });
  }, [on, lettersSql, ctx.refreshKey]);
  const runs = on && state.sql === lettersSql ? state.runs : null;
  const sections = useMemo(() => (runs && runs.length ? runs.map((r) => ({ title: r.letter, n: r.n, head: { letter: true } })) : null), [runs]);
  const side = ({ pages, page, setPage }) => (on
    ? <Rail cells={railCells(letterPages(pages), pageFirstLetter(pages[page] || []))} onJump={setPage} /> : null);
  return { sections, ready: !on || runs != null, side };
}

// A paged list/cover browser with view and sort controls; every browsing screen renders one.
// build(sort, limit, offset) -> SQL. decorate(rows, view, sort) -> rows to draw (e.g. header rows).
// memoryKey: identifies the screen, so returning to it reopens the last page.
// whole: fetch up to WHOLE_MAX rows once and page the decorated rows here (pageSections), so inserted header
// rows never push items off a page (SQL paging cannot know how many headers a page will gain).
// emptyView: drawn instead of the emptyText line when the page is plainly empty (SPEC §2.14).
// listKind: the pageLayout kind of the list view (authors, search rows are taller than book rows).
// rangeLabel: show the first-to-last letter header of the page (A–H) in the pager.
// lead(rows): a summary line under the header (series and author detail), leadGap below it. onHeader(headerRow): a series header was tapped.
// side({pages, page, setPage}): a column right of the page (the Authors A–Z rail); pages are the planned or whole-mode
// pages, each an array of header rows and rows.
// sections [{title, n, head?}]: a list paged in SQL whose headers take row slots (the Authors letters): the page spans come from
// the section counts (planPages), each page is fetched by its own offset and count and gets its headers back. List view only;
// null: plain pages. Give `ready` false until the counts are known.
const WHOLE_MAX = 1000;

// header: ScreenHeader parts {title, crumb?, count?(total), onSearch?, onNewFolder?}; Back comes from the nav stack.
// top(total, {loading}): a node drawn instead of the ScreenHeader (Recent's block, the Search bar); areaTop: space above the page area.
// query: search results (see RowList). scope: the screen's name in the Go to page bar. Swipe turns pages on every Collection,
// and the one-time hint sits under the pager (SPEC §2.11).
// summary(total, rows, indexed, nav): the idle status text, where indexed is e.g. 'indexed 2 min ago' (or null);
// nav {pages, page} in whole mode.
// numbered: series numbers on book tiles (caption) and rows (leading column).
export function Collection({ ctx, prefs, build, deps = [], onPress, onLongPress, onHeader, note, secondary, numbered = false,
  decorate, whole = false, sections = null, header = {}, top, areaTop = 0, query, scope, lead, leadGap = space.leadGap, side, emptyText, emptyView, ready = true, memoryKey, summary, listKind = 'list', rangeLabel = false }) {
  const { view, sort, sorts, setView, setSort } = prefs;
  const drawnRef = useRef(false);
  const [onLayout, box] = useMeasure(drawnRef);
  const hint = useSwipeHint();
  // The swipe hint never changes the page size: the box is judged as if the hint were drawn, by the state it was laid out in.
  const fit = layoutHeight(box.height, box.tag === true);
  const layout = pageLayout(view === 'mosaic' ? 'grid' : listKind, fit);
  const perPage = layout.perPage;
  const remember = memoryKey && ((p) => pageMemory.set(memoryKey, p));
  const plan = useMemo(() => (sections && view !== 'mosaic' ? planPages(sections, perPage) : null), [sections, view, perPage]);
  const { rows, info: sqlInfo, loading, error, setPage: setSqlPage } = usePaged({
    ready: ready && box.height > 0,
    client: ctx.client, size: whole ? WHOLE_MAX : perPage, deps: [...deps, ctx.refreshKey], resetDeps: [sort, view, whole],
    initialPage: whole ? 0 : startPage(ctx.screen, pageMemory, memoryKey),
    onPage: whole ? null : remember, plan,
    onError: ctx.setError,
    build: build && ((limit, offset) => build(sort, limit, offset)),
  });
  const [wholePage, setWholePageState] = useState(() => startPage(ctx.screen, pageMemory, memoryKey));
  const mountedOnce = useRef(false);
  useEffect(() => {
    if (!mountedOnce.current) { mountedOnce.current = true; return; }
    setWholePageState(0);
    if (memoryKey) pageMemory.set(memoryKey, 0);
  }, [sort, view]);
  const save = (p) => Promise.resolve(p).catch(ctx.setError);
  // Stable callbacks read the screen's latest ones, so the memoised bodies re-render only for new rows.
  const latest = useRef({});
  latest.current = { onPress, onLongPress, onHeader, note, secondary };
  const [stable] = useState(() => ({
    onPress: (item) => latest.current.onPress(item),
    onHeader: (item) => latest.current.onHeader?.(item),
    onLongPress: (item) => latest.current.onLongPress?.(item),
    note: (item) => latest.current.note?.(item),
    secondary: (item) => latest.current.secondary?.(item),
  }));
  // decorate is an inline function on most screens; its output depends only on these.
  const decorated = useMemo(() => (decorate ? decorate(rows, view, sort) : rows), [rows, view, sort]);
  // Planned pages: the headers of the page the rows belong to (sqlInfo.page is the page whose rows are shown).
  const planned = useMemo(() => (plan && plan[sqlInfo.page] ? withPlanHeaders(decorated, plan[sqlInfo.page].items) : decorated),
    [plan, decorated, sqlInfo.page]);
  // Cover pages hold whole tile rows (a header costs its height); list pages hold perPage slots, headers included.
  const room = fit > 0 ? fit : budget.content;
  const pages = useMemo(() => {
    if (!whole) return null;
    const sections = sectionsOf(decorated);
    if (view !== 'mosaic') return pageSections(sections, perPage);
    return pageRows(sections, room + grid.rowGap, { header: size.sectionHeader + space.sectionTop, row: tile.height + grid.rowGap, columns: grid.columns });
  }, [whole, decorated, perPage, view, room]);
  let shown = planned;
  let info = sqlInfo;
  let setPage = setSqlPage;
  if (whole) {
    const p = pageInfo(pages.length, wholePage, 1);
    shown = pages[p.page] || [];
    info = p;
    setPage = (n) => { setWholePageState(n); remember?.(n); };
  }
  const hintDrawn = showHint(hint.seen, info.pages);
  drawnRef.current = hintDrawn;
  const swipe = (vx) => {
    if (hintDrawn) hint.dismiss('swipe');
    const p = swipePage(vx, info.page, info.pages);
    if (p !== info.page) setPage(p);
  };
  const empty = emptyMessage({ loading, rows, emptyText, scanning: ctx.scanning, error: error && errorText(error) });
  const custom = Boolean(empty && emptyView && empty === emptyText);
  // The opener's page lives on its nav entry, so Back returns to it (the view persists in settings/DB).
  // Not while loading: the label still shows the previous page then.
  useEffect(() => { if (!loading) ctx.dispatch({ type: 'save', patch: { page: info.page } }); }, [info.page, loading]);
  // While a page reloads, the last count, summary line and idle text stay: blanking them costs an extra e-ink repaint each.
  const lastTotal = useRef(null);
  const lastIdle = useRef('');
  const lastLead = useRef('');
  const indexed = ctx.lastScanAt == null ? null : `indexed ${relTime(ctx.lastScanAt, Math.floor(Date.now() / 1000))}`;
  if (!loading) {
    lastTotal.current = rows.length ? rows[0].total : null;
    lastIdle.current = summary ? summary(lastTotal.current || 0, rows, indexed, whole ? { pages, page: info.page } : undefined) : indexed;
    lastLead.current = lead ? lead(rows) : '';
  }
  const total = lastTotal.current;
  const idleText = summary ? lastIdle.current : indexed;
  const headers = shown.filter((r) => r.kind === 'header');
  return (
    <View style={{ flex: 1, alignSelf: 'stretch' }}>
      {top ? top(total, { loading }) : (
        <ScreenHeader onBack={ctx.canGoBack ? () => ctx.dispatch({ type: 'back' }) : undefined} tight={Boolean(lead)}
          crumb={header.crumb} count={header.count && total != null ? header.count(total) : undefined} title={header.title}
          view={view} onView={(v) => save(setView(v))} sort={sort} sorts={sorts} onSort={(v) => save(setSort(v))}
          onSearch={header.onSearch} onNewFolder={header.onNewFolder} />
      )}
      {lead ? (
        <Text numberOfLines={1} style={[textStyle(type.lead, { bg: 'paper' }), { marginBottom: leadGap }]}>{lastLead.current || ' '}</Text>
      ) : null}
      <View style={{ flex: 1, flexDirection: 'row', alignSelf: 'stretch' }}>
        <PageArea onLayout={onLayout} box={box} onVelocity={swipe} style={areaTop ? { marginTop: areaTop } : null}>
          {view === 'mosaic'
            ? <TileGrid rows={shown} note={stable.note} numbered={numbered} onPress={stable.onPress} onLongPress={stable.onLongPress} onHeader={stable.onHeader} />
            : <RowList rows={shown} secondary={stable.secondary} numbered={numbered} query={query} rowHeight={layout.rowHeight}
              onPress={stable.onPress} onLongPress={stable.onLongPress} onHeader={stable.onHeader} />}
          {custom ? emptyView : null}
          {empty && !custom ? <Text numberOfLines={2} style={textStyle(type.meta, { bg: 'paper' })}>{empty}</Text> : null}
        </PageArea>
        {side && (pages || plan) ? side({ pages: pages || plan.map((p) => p.items), page: info.page, setPage }) : null}
      </View>
      <BottomBlock>
        <StatusLine state={statusState({ ...ctx.status, idleText })} onRefresh={ctx.refresh} />
        <Pager info={info} setPage={setPage} scope={scope || header.title}
          label={rangeLabel && headers.length ? pageRangeLabel(headers, (r) => r.name) : undefined} />
        {hintDrawn ? <SwipeHint onDismiss={hint.dismiss} /> : null}
      </BottomBlock>
    </View>
  );
}
