import { useEffect, useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { useMounted } from './common.jsx';
import { ActionRow, Btn, Cover, DialogBar, Rule } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { size, space, type } from './theme.mjs';
import { syncLink } from '../data/sql.mjs';
import { actionRows, bookDetails, bookReadestRows, folderMeta, linkState, locationText, openMode, parentOf } from './logic.mjs';

// SPEC §3.9. Book: card (cover, title, author, details, Open book) over the action rows. Folder: title and count,
// Move to… and Rename. No Cancel button: Close is the way out.
export function ActionsPage({ ctx, item }) {
  const mounted = useMounted();
  const [link, setLink] = useState({ linked: false });
  const readestRows = bookReadestRows(item, ctx.readest).map((r) => ({ ...r, enabled: !ctx.scanning,
    icon: r.id === 'upload' ? 'up' : 'rename', value: r.id === 'upload' ? 'Add this book to your Readest library' : 'Send the Kindle highlights of this book' }));
  const rows = [...actionRows(item, { scanning: ctx.scanning, sync: Boolean(ctx.sync && ctx.sync.enabled), link }), ...readestRows];
  const book = item.kind === 'book';
  const [converted, setConverted] = useState(false);
  useEffect(() => { if (item.kind === 'book') { ctx.refreshSync(); ctx.refreshReadest(); } }, [item.path]);
  // A local read of the book's link (no network): the row says whether it is linked.
  useEffect(() => {
    if (item.kind !== 'book') return;
    ctx.client.query(syncLink(item.path)).then((r) => mounted.current && setLink(linkState(r)), () => {});
  }, [item.path]);
  // "converted" tells a cached KF8/MOBI copy opens instead of the file itself.
  useEffect(() => {
    if (openMode(item) !== 'convert') return;
    ctx.client.isConverted(item.path).then((c) => mounted.current && setConverted(c), () => {});
  }, [item.path]);
  const go = (id) => {
    // Push and Pull report on the screen behind (a dialog screen has no status line); Pull opens the book.
    if (id === 'push' || id === 'pull') {
      ctx.dispatch({ type: 'back' });
      if (id === 'push') ctx.pushBook(item); else ctx.openItem(item, { pull: true });
      return;
    }
    if (id === 'upload' || id === 'highlights') {
      // Without a session the upload row leads to Allow uploads; the answers show on the screen behind.
      if (id === 'upload' && !(ctx.readest && ctx.readest.uploads)) {
        ctx.dispatch({ type: 'push', screen: { name: 'readest' } });
        return;
      }
      ctx.dispatch({ type: 'back' });
      if (id === 'upload') ctx.uploadBook(item); else ctx.sendHighlights(item);
      return;
    }
    if (id === 'link') {
      ctx.dispatch({ type: 'push', screen: { name: 'syncCopy', item } });
      return;
    }
    ctx.dispatch({
      type: 'replace',
      screen: id === 'move' ? { name: 'move', item, at: parentOf(item.path) } : { name: 'edit', kind: id, item },
    });
  };
  // Pop first, so the Opening line shows on the screen the user returns to.
  const open = () => { ctx.dispatch({ type: 'back' }); ctx.openItem(item); };
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <DialogBar kind="action" title={book ? 'Book' : 'Folder'} onClose={() => ctx.dispatch({ type: 'back' })}
        context={locationText(parentOf(item.path || ''))} />
      <View style={{ flexDirection: 'row', marginTop: space.cardTop }}>
        {book ? <Cover item={item} width={size.coverDialog.width} height={size.coverDialog.height} /> : null}
        <View style={{ flex: 1, marginLeft: book ? space.cardGap : 0, justifyContent: 'space-between' }}>
          <View>
            <Text numberOfLines={2} style={textStyle(type.cardTitle, { bg: 'paper' })}>{item.title || item.name}</Text>
            {book && item.authors ? (
              <Text numberOfLines={1} style={[textStyle(type.cardAuthor, { bg: 'paper' }), { marginTop: space.cardAuthorTop }]}>{item.authors}</Text>
            ) : null}
            {book ? (
              <View style={{ marginTop: space.detailTop }}>
                {bookDetails(item, converted).map(([label, value], i) => (
                  <View key={label} style={{ flexDirection: 'row', alignItems: 'center', marginTop: i ? space.detailRowGap : 0 }}>
                    <View style={{ width: size.detailLabel }}>
                      <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{label}</Text>
                    </View>
                    <View style={{ flex: 1 }}>
                      <Text numberOfLines={1} style={textStyle(type.detailValue, { bg: 'paper' })}>{value}</Text>
                    </View>
                  </View>
                ))}
              </View>
            ) : <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{folderMeta(item)}</Text>}
          </View>
          {book ? (
            <View style={{ alignSelf: 'flex-start', marginTop: space.detailTop }}>
              <Btn variant="primary" width={size.openButton} disabled={!openMode(item)} onPress={open}>Open book</Btn>
            </View>
          ) : null}
        </View>
      </View>
      <View style={{ marginTop: space.actionsTop }}>
        <Rule />
        {rows.length === 0 ? (
          <Text numberOfLines={1} style={[textStyle(type.meta, { bg: 'paper' }), { marginTop: space.hintTop }]}>Kindle Store items cannot be changed.</Text>
        ) : null}
        {ctx.scanning && rows.length ? (
          <Text numberOfLines={1} style={[textStyle(type.meta, { bg: 'paper' }), { marginVertical: space.hintGap }]}>Busy indexing, try again shortly</Text>
        ) : null}
        {rows.map((a) => <ActionRow key={a.id} icon={a.icon} label={a.label} value={a.value} disabled={!a.enabled} onPress={() => go(a.id)} />)}
      </View>
    </View>
  );
}
