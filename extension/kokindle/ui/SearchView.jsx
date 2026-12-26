import { View } from 'react-native';
import { Text } from 'react-kindle';
import { authorPage, folderSearch, search as searchBooks, seriesPage } from '../data/sql.mjs';
import { Collection } from './Collection.jsx';
import { Btn, Icon, IconButton, Rule } from './kit/index.js';
import { Pressable } from './common.jsx';
import { useSearchDialog } from './SearchDialog.jsx';
import { textStyle } from './kit/style.mjs';
import { border, color, size, space, type } from './theme.mjs';
import { SCREEN_SORTS, authorCaption, bookPlace, isBookScope, noResults, searchCount, searchScopeRow, seriesCaption, seriesTileCaption, validSort } from './logic.mjs';

const SCOPES = {
  folder: {
    sorts: SCREEN_SORTS.folder, secondary: bookPlace,
    build: (screen, q, sort, limit, offset) => folderSearch({ folder: screen.folder, q, sort, limit, offset }),
  },
  seriesBooks: {
    sorts: SCREEN_SORTS.folder, secondary: bookPlace,
    build: (screen, q, sort, limit, offset) => searchBooks({ scope: 'series', series: screen.series, q, sort, limit, offset }),
  },
  library: {
    sorts: SCREEN_SORTS.folder, secondary: bookPlace,
    build: (screen, q, sort, limit, offset) => searchBooks({ scope: 'library', q, sort, limit, offset }),
  },
  series: {
    sorts: SCREEN_SORTS.series, note: seriesTileCaption, secondary: seriesCaption,
    build: (screen, q, sort, limit, offset) => seriesPage({ q, sort, limit, offset }),
    decorate: (rows) => rows.map((r) => ({ ...r, kind: 'series', name: r.series })),
    open: (r) => ({ name: 'seriesDetail', series: r.series }),
  },
  authors: {
    sorts: SCREEN_SORTS.authors, note: authorCaption, secondary: authorCaption,
    build: (screen, q, sort, limit, offset) => authorPage({ q, sort, limit, offset }),
    decorate: (rows) => rows.map((r) => ({ ...r, kind: 'author', name: r.author })),
    open: (r) => ({ name: 'authorDetail', author: r.author }),
  },
};

const STATUS = { folder: 'Searching titles, authors and series', seriesBooks: 'Searching titles, authors and series', library: 'Searching titles, authors and series',
  series: 'Searching series names', authors: 'Searching author names' };

// The header's Search for a list screen: opens the search form, then pushes the search screen with its view and sort.
// series: the series a seriesBooks search is limited to.
export function useScopeSearch(ctx, scope, folder, view, sort, series) {
  return useSearchDialog((q) => ctx.dispatch({ type: 'push', screen: { name: 'search', scope, folder, series, q, view, sort } }));
}

// Back | the query as an underlined button with a search icon (tap edits it) | Clear. The text paints on paper; the underline is on
// the face, since a host draws its own border black.
function QueryBar({ q, onBack, onEdit, onClear }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', alignSelf: 'stretch', height: size.headerRow, marginTop: space.headerTop }}>
      <View style={{ marginLeft: -space.backShift, marginRight: space.headerGap }}>
        <IconButton icon="chevronLeft" label="Back" onPress={onBack} />
      </View>
      <View style={{ flex: 1, height: size.headerRow }}>
        <Pressable label={`Edit search: ${q}`} onPress={onEdit} style={{ height: size.headerRow, backgroundColor: color.paper }}
          face={{ flexDirection: 'row', alignItems: 'center', paddingHorizontal: space.queryPadX, backgroundColor: color.paper,
            borderBottomWidth: border.rule, borderColor: color.ink }}>
          <Icon name="search" />
          <View style={{ flex: 1, marginLeft: space.queryGap }}>
            <Text numberOfLines={1} style={textStyle(type.queryText, { bg: 'paper' })}>{q}</Text>
          </View>
        </Pressable>
      </View>
      <View style={{ marginLeft: space.headerGap, marginRight: -space.textButtonPadX }}>
        <Btn onPress={onClear}>Clear</Btn>
      </View>
    </View>
  );
}

// `In <folder>` (current: 600 and a 6 px underline) | `Whole library`, and the result count at the right. Without a wider scope
// (the root folder, the Library, series and author lists) only the count shows.
function ScopeBar({ scope, whole, onWhole, count }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', alignSelf: 'stretch', height: size.scopeRow, marginTop: space.scopeTop }}>
      {scope.canWiden ? (
        <>
          <View style={{ marginLeft: -space.textButtonPadX }}>
            <Btn selected={!whole} onPress={() => { if (whole) onWhole(false); }}>{scope.local}</Btn>
          </View>
          <Btn selected={whole} onPress={() => { if (!whole) onWhole(true); }}>Whole library</Btn>
        </>
      ) : null}
      <View style={{ flex: 1 }} />
      {count ? <Text numberOfLines={1} style={textStyle(type.resultCount, { bg: 'paper' })}>{count}</Text> : null}
    </View>
  );
}

// SPEC §3.4 / D10. Back or Clear pops this screen, and the one below reopens on its own page. Sort, whole-library and page
// live in the screen entry and page memory, so returning from a result's detail screen restores them. Results are rows only.
export function SearchView({ ctx, screen }) {
  const whole = Boolean(screen.whole) && (screen.scope === 'folder' || screen.scope === 'seriesBooks');
  const s = SCOPES[whole ? 'library' : screen.scope];
  const sort = validSort(s.sorts, screen.sort);
  const scope = searchScopeRow(screen);
  // A new query starts on its first page, not the saved page of the old one.
  const again = useSearchDialog((q) => ctx.dispatch({ type: 'replace', screen: { ...screen, q, page: 0 } }), screen.q, scope.local || undefined);
  const back = () => ctx.dispatch({ type: 'back' });
  const widen = (on) => ctx.dispatch({ type: 'replace', screen: { ...screen, whole: on, page: 0 } });
  const book = isBookScope(screen.scope);
  const prefs = { view: 'list', sort, sorts: s.sorts, setView: () => {}, setSort: () => {} };
  const none = (
    <View style={{ alignSelf: 'stretch' }}>
      <Text numberOfLines={2} style={[textStyle(type.dialogTitle, { bg: 'paper' }), { marginTop: space.hintTop }]}>{noResults(screen.q)}</Text>
      {scope.canWiden && !whole ? <View style={{ marginTop: space.hintGap, marginLeft: -space.textButtonPadX, alignSelf: 'flex-start' }}>
        <Btn onPress={() => widen(true)}>Search whole library</Btn>
      </View> : null}
    </View>
  );
  return (
    <Collection ctx={ctx} prefs={prefs} deps={[screen.scope, screen.folder, screen.series, screen.q, whole]} query={book ? screen.q : undefined}
      listKind="search" scope={`“${screen.q}”`}
      memoryKey={`search:${whole ? 'library' : screen.scope}:${screen.folder ?? ''}:${screen.series ?? ''}:${screen.q}`}
      build={(sortBy, limit, offset) => s.build(screen, screen.q, sortBy, limit, offset)}
      decorate={s.decorate} note={s.note} secondary={s.secondary}
      onPress={book ? ctx.openItem : (r) => ctx.dispatch({ type: 'push', screen: s.open(r) })}
      onLongPress={book ? (item) => ctx.dispatch({ type: 'push', screen: { name: 'actions', item } }) : undefined}
      summary={() => STATUS[whole ? 'library' : screen.scope]}
      emptyText={noResults(screen.q)} emptyView={none}
      top={(total, { loading }) => (
        <View>
          <QueryBar q={screen.q} onBack={back} onEdit={again} onClear={back} />
          <ScopeBar scope={scope} whole={whole} onWhole={widen} count={searchCount(total, loading)} />
          <View style={{ marginTop: space.scopeListTop }}><Rule /></View>
        </View>
      )} />
  );
}
