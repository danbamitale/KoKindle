// Dev-only: the Components artboard rebuilt from kit parts, for side-by-side screenshots.
// Shown only when the `devKit` setting is true (see App.jsx); nothing in the normal UI links here.
import { useEffect, useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { color, grid, px, region, size, type } from './theme.mjs';
import { seriesBadge, tileMeta } from './logic.mjs';
import { AuthorRow, BookRow, BookTile, Btn, FolderRow, FolderTile, Icon, IconButton, ICONS, ProgressBar, Rule, SectionHeader,
  SeriesTile, StatusLine, TabBar } from './kit/index.js';
import { VARIANTS, iconFile } from './kit/icons.mjs';
import { textStyle } from './kit/style.mjs';

const row = (gap) => ({ flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', marginBottom: px(gap) });
const gapW = (w) => <View style={{ width: px(w) }} />;

function Heading({ children }) {
  return (
    <View style={{ marginBottom: px(16) }}>
      <Text numberOfLines={1} style={[textStyle(type.letterHeader, { bg: 'paper' }), { paddingBottom: px(10) }]}>{children}</Text>
      <Rule color="ruleStrong" />
    </View>
  );
}

function Cap({ children, bg = 'paper' }) {
  return <Text numberOfLines={1} style={textStyle(type.caption, { bg })}>{children}</Text>;
}

const VARIANT_ROWS = [
  ...VARIANTS.map(([stroke, bg]) => ({ stroke, bg })),
  { stroke: color.onInk, bg: color.ink },
];

// Sample items: neutral text, covers from the real cover cache.
function samples(covers) {
  const [a, b, c, d] = covers;
  const book = (o) => ({ kind: 'book', readable: 1, path: `kit/${o.title}.azw3`, last_opened: 1, ...o });
  return {
    image: book({ title: 'A real cover with a long title that wraps', authors: 'First Author', cover: a, progress: 0.41 }),
    generated: book({ title: 'Generated cover: a long title in the serif, clamped at six lines if it runs on and on',
      authors: 'Second Author & Other', cover: null, last_opened: null }),
    numbered: book({ title: 'Book two and a half', authors: 'Third Author', cover: null, series_index: 2.5, last_opened: null }),
    read: book({ title: 'Finished book', authors: 'Fourth Author', cover: b, progress: 1 }),
    djvu: { kind: 'book', readable: 0, path: 'kit/Scanned.djvu', title: 'Scanned book', authors: 'Fifth Author', cover: null },
    folder: { kind: 'folder', name: 'A folder', path: 'kit/f', subfolders: 0, books: 14, items: 14,
      covers: JSON.stringify([a, b, c].filter(Boolean)) },
    series: { kind: 'series', name: 'A series', count: 6, covers: JSON.stringify([c, d, a].filter(Boolean)) },
    author: { kind: 'author', name: 'Author, Sample', count: 5, covers: JSON.stringify([d, b].filter(Boolean)) },
  };
}

function TilesPage({ covers, tap }) {
  const s = samples(covers);
  const [, b, , d] = covers;
  const gap = { marginLeft: grid.columnGap };
  return (
    <View>
      <Heading>TILES · 288 × 430 COVER, 5 ACROSS</Heading>
      <View style={{ flexDirection: 'row', marginBottom: px(24) }}>
        <BookTile item={s.image} onPress={tap('Book tile')} onLongPress={tap('Book tile long')} />
        <BookTile item={s.generated} style={gap} onPress={tap('Generated tile')} />
        <BookTile item={s.numbered} meta={tileMeta(s.numbered, { upNext: s.numbered.path })} number={seriesBadge(2.5)} style={gap}
          onPress={tap('Numbered tile')} />
        <BookTile item={s.read} number={seriesBadge(1)} style={gap} onPress={tap('Read tile')} />
        <BookTile item={s.djvu} style={gap} onPress={tap('Unsupported tile')} />
      </View>
      <View style={{ flexDirection: 'row', marginBottom: px(32) }}>
        <FolderTile item={s.folder} onPress={tap('Folder tile')} onLongPress={tap('Folder tile long')} />
        <SeriesTile item={s.series} title={s.series.name} meta="Sixth Author · 6 books, 2 read" style={gap}
          onPress={tap('Series tile')} />
      </View>
      <Heading>ROWS · 140, SECTION HEADERS 80 / 64</Heading>
      <SectionHeader title="A series section" count="6 books · 2 read" onPress={tap('Section header')} />
      <BookRow item={s.image} badge={seriesBadge(1)} onPress={tap('Book row')} onLongPress={tap('Book row long')} />
      <BookRow item={s.numbered} badge="" meta={tileMeta(s.numbered, { upNext: s.numbered.path })} onPress={tap('Numbered row')} />
      <BookRow item={s.djvu} onPress={tap('Unsupported row')} />
      <FolderRow item={s.folder} meta="14 books" onPress={tap('Folder row')} />
      <SectionHeader letter title="A" />
      <AuthorRow title={s.author.name} subtitle="5 books · 1 series" covers={[d, b].filter(Boolean)} onPress={tap('Author row')} />
    </View>
  );
}

export function KitScreen({ ctx }) {
  const [page, setPage] = useState('controls');
  const [covers, setCovers] = useState([]);
  useEffect(() => {
    if (!ctx) return;
    ctx.client.query('select distinct cover from books where cover is not null limit 4')
      .then((rows) => setCovers(rows.map((r) => r.cover)), () => {});
  }, []);
  const [viewMode, setViewMode] = useState('cover');
  const [tab, setTab] = useState('folders');
  const [last, setLast] = useState('none');
  const tap = (what) => () => setLast(what);
  return (
    <View style={{ flex: 1, alignSelf: 'stretch', width: '100%', backgroundColor: color.paper,
      paddingTop: region.rootPaddingTop, paddingHorizontal: region.paddingX }}>
      <View style={row(8)}>
        <Btn selected={page === 'controls'} onPress={() => { setPage('controls'); setLast('Page controls'); }}>Controls</Btn>
        <Btn selected={page === 'tiles'} onPress={() => { setPage('tiles'); setLast('Page tiles'); }}>Tiles and rows</Btn>
        {gapW(24)}<Cap>{`Last tap: ${last}`}</Cap>
      </View>
      {page === 'tiles' ? <TilesPage covers={covers} tap={tap} /> : <View>
      <Heading>BUTTONS · 112 PX TAP AREA, NO BORDERS</Heading>
      <View style={row(16)}>
        <Btn variant="primary" onPress={tap('Primary')}>Primary</Btn>{gapW(24)}
        <Btn onPress={tap('Text')}>Text button</Btn>{gapW(24)}
        <Btn disabled onPress={tap('Disabled')}>Disabled</Btn>{gapW(24)}
        <Btn selected onPress={tap('Selected')}>Selected</Btn>{gapW(24)}
        <Btn variant="primary" disabled onPress={tap('Save (disabled)')}>Save</Btn>
      </View>
      <View style={row(16)}>
        <IconButton icon="chevronLeft" label="Back" onPress={tap('Back')} />
        <IconButton icon="close" label="Close" onPress={tap('Close')} />
        <IconButton icon="search" label="Search" onPress={tap('Search')} />
        <IconButton icon="newFolder" label="New folder" onPress={tap('New folder')} />
        <IconButton icon="up" label="Up" disabled onPress={tap('Up (disabled)')} />{gapW(16)}
        <IconButton icon="coverView" label="Cover view" selected={viewMode === 'cover'} onPress={() => { setViewMode('cover'); setLast('View cover'); }} />
        <IconButton icon="listView" label="List view" selected={viewMode === 'list'} onPress={() => { setViewMode('list'); setLast('View list'); }} />
        {gapW(16)}<Btn iconRight="chevronDown" onPress={tap('Sort')}>Title</Btn>
      </View>
      <TabBar active={tab} onTab={(t) => { setTab(t); setLast(`Tab ${t}`); }} />
      <View style={{ height: px(24) }} />

      <Heading>PROGRESS · BAR AND CAPTION</Heading>
      <View style={row(16)}>
        <ProgressBar fraction={0.41} />{gapW(16)}<Cap>41% read</Cap>
      </View>
      <View style={row(24)}>
        <View style={{ width: size.progressBar.width, height: size.progressBar.height }} />{gapW(16)}<Cap>#2.5 · Up next · finished and new show a spacer</Cap>
      </View>

      <Heading>STATUS · ONE 88 PX SLOT</Heading>
      <StatusLine state={{ kind: 'idle', text: '26 items · indexed 2 min ago' }} onRefresh={tap('Refresh')} />
      <StatusLine state={{ kind: 'indexing', text: 'Indexing your library… 140 of 512' }} />
      <StatusLine state={{ kind: 'message', text: 'Moved “All Systems Red” to Martha Wells' }} />
      <StatusLine state={{ kind: 'opening', text: 'Preparing Dream Count… converting EPUB' }} />
      <View style={{ height: px(24) }} />

      <Heading>ICONS · 3 PX STROKE, ONE FILE PER STROKE AND FILL</Heading>
      {VARIANT_ROWS.map(({ stroke, bg }) => (
        <View key={stroke + bg} style={{ flexDirection: 'row', alignItems: 'center', backgroundColor: bg,
          height: px(60), paddingHorizontal: px(8), marginBottom: px(8) }}>
          {Object.keys(ICONS).filter((name) => iconFile(name, stroke, bg)).map((name) => (
            <View key={name} style={{ flexDirection: 'row', backgroundColor: bg }}>
              <Icon name={name} size={px(34)} color={stroke} bg={bg} />{gapW(14)}
            </View>
          ))}
        </View>
      ))}
      </View>}
    </View>
  );
}
