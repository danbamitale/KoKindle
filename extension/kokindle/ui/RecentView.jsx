import { useEffect, useRef, useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { recentBooks } from '../data/sql.mjs';
import { Collection, useScreenPrefs } from './Collection.jsx';
import { errorText, useMounted } from './common.jsx';
import { Btn, Cover, IconButton, ProgressBar } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { bookTitle } from './kit/Cover.jsx';
import { border, color, size, space, type } from './theme.mjs';
import { openedLabel, progressLabel, recentLeadHeight, tileMeta } from './logic.mjs';

// SPEC §3.1: the most recently opened book, 420 tall. Cover 300 x 420 | `CONTINUE READING`, title (60/500, two lines at most),
// author, progress bar + percent + when it was opened | Resume (primary) and Book actions.
// The title is clamped to two lines so a long one never pushes the actions out of the 420.
function ContinueReading({ book, onResume, onActions }) {
  const meta = tileMeta(book);
  const fraction = meta.kind === 'read' ? 1 : meta.kind === 'progress' ? meta.fraction : 0;
  return (
    <View style={{ flexDirection: 'row', height: size.recentBlock, marginTop: space.recentTop }}>
      <Cover item={book} width={size.recentCover.width} height={size.recentCover.height} />
      <View style={{ flex: 1, marginLeft: space.recentGap }}>
        <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>CONTINUE READING</Text>
        <Text numberOfLines={2} style={[textStyle(type.hero, { bg: 'paper' }), { marginTop: space.recentTitleTop }]}>{bookTitle(book)}</Text>
        {book.authors ? (
          <Text numberOfLines={1} style={[textStyle(type.heroAuthor, { bg: 'paper' }), { marginTop: space.cardAuthorTop }]}>{book.authors}</Text>
        ) : null}
        <View style={{ flexDirection: 'row', alignItems: 'center', marginTop: space.recentBarTop }}>
          {/* Keyed by the value: a native fill changed in place does not repaint. */}
          <View key={`bar:${fraction}`}>
            <ProgressBar fraction={fraction} width={size.recentBar.width} height={size.recentBar.height} />
          </View>
          <Text numberOfLines={1} style={[textStyle(type.heroPercent, { bg: 'paper' }), { marginLeft: space.recentBarGap }]}>{progressLabel(fraction)}</Text>
          <Text numberOfLines={1} style={[textStyle(type.meta, { bg: 'paper' }), { marginLeft: space.recentBarGap, flex: 1 }]}>
            {openedLabel(book.last_opened, Math.floor(Date.now() / 1000))}
          </Text>
        </View>
        <View style={{ flex: 1 }} />
        <View style={{ flexDirection: 'row', alignItems: 'center' }}>
          <Btn variant="primary" width={size.openButton} onPress={onResume}>Resume</Btn>
          <View style={{ width: space.recentActionGap }} />
          <Btn width={size.bookActionsButton} onPress={onActions}>Book actions</Btn>
        </View>
      </View>
    </View>
  );
}

// 3 px rule above, `Recently opened` 40/500 and the cover/list toggle. The last toggle is drawn 28 px out, like the header's.
function SectionRow({ view, onView }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', alignSelf: 'stretch', marginTop: space.recentSectionTop, paddingTop: space.recentSectionPad,
      height: size.recentSectionRow + space.recentSectionPad + border.rule, borderTopWidth: border.rule, borderColor: color.rule }}>
      <View style={{ flex: 1 }}>
        <Text numberOfLines={1} style={textStyle(type.dialogTitle, { bg: 'paper' })}>Recently opened</Text>
      </View>
      <IconButton icon="coverView" label="Cover view" selected={view === 'mosaic'} onPress={() => { if (view !== 'mosaic') onView('mosaic'); }} />
      <View style={{ marginRight: -space.backShift }}>
        <IconButton icon="listView" label="List view" selected={view === 'list'} onPress={() => { if (view !== 'list') onView('list'); }} />
      </View>
    </View>
  );
}

// The hero is the newest book (its own query); the grid or list holds the rest, newest first (`skip`), so its total and
// pages leave the hero out. The hero stays on every page; the page turns through the others. undefined: not loaded yet.
export function RecentList({ ctx }) {
  const mounted = useMounted();
  const prefs = useScreenPrefs('recent');
  const [lead, setLead] = useState(undefined);
  const seq = useRef(0);
  useEffect(() => {
    const mine = ++seq.current;
    const live = () => mounted.current && mine === seq.current;
    ctx.client.query(recentBooks({ limit: 1, offset: 0 })).then(
      (r) => live() && setLead(r.length ? { book: r[0], others: r[0].total - 1 } : null),
      (e) => { if (live()) { setLead(null); ctx.setError(errorText(e)); } });
  }, [ctx.refreshKey]);
  const book = lead ? lead.book : null;
  const longPress = (item) => ctx.dispatch({ type: 'push', screen: { name: 'actions', item } });
  return (
    <Collection ctx={ctx} prefs={prefs} memoryKey="recent" scope="Recent" listKind="list"
      areaTop={lead === null ? space.recentTop : lead === undefined || lead.others > 0 ? space.recentGridTop : 0}
      build={(sort, limit, offset) => recentBooks({ limit, offset, skip: 1 })}
      ready={lead !== undefined}
      onPress={ctx.openItem} onLongPress={longPress}
      emptyText={lead === null ? 'Books you open appear here.' : undefined}
      // Until the hero loads its height is held empty, so the page area is measured once, with the hero in place.
      top={() => (lead === undefined ? <View style={{ height: recentLeadHeight(true) }} /> : book ? (
        <View>
          <ContinueReading book={book} onResume={() => ctx.openItem(book)} onActions={() => longPress(book)} />
          {lead.others > 0 ? <SectionRow view={prefs.view} onView={(v) => Promise.resolve(prefs.setView(v)).catch(ctx.setError)} /> : null}
        </View>
      ) : null)}
      summary={(total, rows, indexed) => indexed} />
  );
}
