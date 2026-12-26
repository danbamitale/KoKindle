import { useEffect, useRef, useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { childFolders } from '../data/sql.mjs';
import { PageArea, errorText, useMeasure, useMounted } from './common.jsx';
import { Btn, DialogBar, FolderRow, IconButton, Pager, Rule, StatusLine } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { border, color, size, space, type } from './theme.mjs';
import { locationText, moveCommand, movedMessage, pageInfo, pageLayout, parentOf, pickerFolders, pickerPrimary, pickerTitle, statusState, subfolderText }
  from './logic.mjs';

// SPEC §3.10. `at` lives on the nav entry, so Back from New folder here returns to the same place. item: what moves;
// null in choose mode (New folder's Change…), where the primary returns the location instead of moving.
export function MovePicker({ ctx, item, at, choose }) {
  const mounted = useMounted();
  const [folders, setFolders] = useState([]);
  const [page, setPage] = useState(0);
  const [error, setError] = useState('');
  const [moving, setMoving] = useState(false);
  const [onLayout, box] = useMeasure();
  const seq = useRef(0);

  useEffect(() => {
    setPage(0);
    const mine = ++seq.current;
    ctx.client.query(childFolders(at)).then(
      (rows) => mounted.current && mine === seq.current && (setError(''), setFolders(pickerFolders(rows, item))),
      (e) => mounted.current && mine === seq.current && setError(errorText(e)));
  }, [at, ctx.refreshKey]);

  const perPage = pageLayout('picker', box.height).perPage;
  const info = pageInfo(folders.length, page, perPage);
  const primary = pickerPrimary({ item, at });
  const status = statusState({ ...ctx.status, idleText: '' });
  const here = item ? parentOf(item.path) : null;
  const goTo = (path) => ctx.dispatch({ type: 'save', patch: { at: path } });
  const back = () => ctx.dispatch({ type: 'back' });

  function confirm() {
    if (primary.disabled || moving) return;
    if (choose) { ctx.dispatch({ type: 'backWith', patch: { folder: at } }); return; }
    setMoving(true);
    ctx.client.run(...moveCommand(item, at)).then(() => {
      if (!mounted.current) return;
      ctx.setStatus(movedMessage(item, at));
      ctx.bump();
      ctx.dispatch({ type: 'back' });
    }, (e) => { if (mounted.current) { setMoving(false); setError(errorText(e)); } });
  }

  const newHere = () => ctx.dispatch({ type: 'push', screen: { name: 'edit', kind: 'mkdir', folder: at, fromPicker: true } });
  return (
    <View style={{ flex: 1, alignSelf: 'stretch' }}>
      <DialogBar kind="action" title={pickerTitle(item)} onClose={back}
        context={item ? `Now in ${locationText(parentOf(item.path))}` : undefined} />
      <View style={{ flexDirection: 'row', alignItems: 'center', marginTop: space.pickerTop, height: size.headerRow }}>
        <View style={{ marginLeft: -space.backShift }}>
          <IconButton icon="up" label="Up one level" disabled={at === ''} onPress={() => goTo(parentOf(at))} />
        </View>
        <View style={{ flex: 1, marginLeft: space.headerGap }}>
          <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>Choose a destination</Text>
          <Text numberOfLines={1} style={textStyle(type.screenTitle, { bg: 'paper' })}>{locationText(at).split(' › ').slice(-1)[0]}</Text>
        </View>
      </View>
      <View style={{ marginTop: space.pickerListTop }}><Rule /></View>
      <PageArea onLayout={onLayout}>
        {folders.slice(info.offset, info.offset + perPage).map((f) => (
          <FolderRow key={f.path} item={f} chevron height={size.moveRow} titleType={type.authorRowTitle} subtitle={subfolderText(f.subfolders)}
            meta={f.path === here ? 'Current' : ''} onPress={() => goTo(f.path)} />
        ))}
        {folders.length === 0 && !error ? (
          <Text numberOfLines={1} style={[textStyle(type.meta, { bg: 'paper' }), { marginTop: space.hintTop }]}>No subfolders here.</Text>
        ) : null}
        {error ? <Text numberOfLines={2} style={[textStyle(type.metaStrong, { bg: 'paper' }), { marginTop: space.hintTop }]}>{error}</Text> : null}
      </PageArea>
      {info.pages > 1 ? <Pager info={info} setPage={setPage} /> : null}
      {/* New folder here returns to this picker: its `Created "<name>"` message needs a line to show on (idle shows nothing). */}
      {status.kind === 'message' ? <StatusLine state={status} /> : null}
      <View style={{ alignSelf: 'stretch', borderTopWidth: border.rule, borderColor: color.rule, paddingTop: space.footerTop,
        flexDirection: 'row', alignItems: 'center' }}>
        <View style={{ marginLeft: -space.textButtonPadX }}><Btn icon="newFolder" onPress={newHere}>New folder here</Btn></View>
        <View style={{ flex: 1 }} />
        <Btn width={size.cancelWidth} onPress={back}>Cancel</Btn>
        <View style={{ width: space.footerGap }} />
        <Btn variant="primary" width={size.moveButton} disabled={primary.disabled || moving} onPress={confirm}>{primary.label}</Btn>
      </View>
    </View>
  );
}
