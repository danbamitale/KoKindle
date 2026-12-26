import { useEffect, useRef, useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { errorText, useMounted } from './common.jsx';
import { Btn, BottomBlock, Field, LibraryRow, PageHeader, StatusLine } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { list as listToken, size, space, type } from './theme.mjs';
import { libraryRange, libraryStep, libraryView, noResults, readestBooksFlags, readestDownloadFlags, readestOpenItem, readestRowAction,
  readestRowCaption, readestTap, readestTitle, statusState } from './logic.mjs';

// Nothing scrolls, so a server page (20 books) is drawn ten rows at a time (libraryStep).
const PER_VIEW = listToken.rowsPerPage;

// Readest > Browse library (SPEC 3.20): the books on the Readest account, a search, and a download or open per tap.
export function ReadestLibraryView({ ctx }) {
  const mounted = useMounted();
  const { client } = ctx;
  const [text, setText] = useState('');
  const [list, setList] = useState({ q: '', page: 1, view: 0, items: [], more: false, loaded: false });
  const [loading, setLoading] = useState(true);
  const [note, setNote] = useState(null);
  const [downloading, setDownloading] = useState(null);
  const seq = useRef(0);
  // A second tap can land before `downloading` has rendered.
  const downloadBusy = useRef(false);

  // The indexer reported the key gone: the sign-in screen takes this screen's place.
  const fail = (e) => {
    if (e && e.payload && e.payload.signed_out) {
      ctx.setReadest({ configured: false });
      ctx.refreshSync();
      ctx.dispatch({ type: 'replace', screen: { name: 'readest' } });
      return;
    }
    setNote({ text: errorText(e), error: true });
  };

  const load = (q, page, view) => {
    const mine = ++seq.current;
    setLoading(true);
    setNote(null);
    client.run('readest-books', [], readestBooksFlags(page, q)).then((r) => {
      if (!mounted.current || mine !== seq.current) return;
      setLoading(false);
      setList({ q, page: r.page || page, view: libraryView(r.items, view, PER_VIEW).view, items: r.items, more: Boolean(r.more), loaded: true });
    }, (e) => {
      if (!mounted.current || mine !== seq.current) return;
      setLoading(false);
      setList((l) => ({ ...l, loaded: true }));
      fail(e);
    });
  };
  useEffect(() => { load('', 1, 0); }, []);

  const shown = libraryView(list.items, list.view, PER_VIEW);
  const at = { page: list.page, more: list.more, view: shown.view, count: list.items.length };
  const prev = libraryStep(at, -1, PER_VIEW);
  const next = libraryStep(at, 1, PER_VIEW);
  const go = (step) => {
    if (!step || loading) return;
    if (step.page === list.page) setList((l) => ({ ...l, view: step.view }));
    else load(list.q, step.page, step.view);
  };

  const press = (item) => {
    const action = readestTap(item, downloading);
    if (action === 'open') {
      ctx.openItem(readestOpenItem(item));
    } else if (action === 'download' && !downloadBusy.current) {
      downloadBusy.current = true;
      setDownloading(item.id);
      setNote(null);
      client.run('readest-download', [item.id], readestDownloadFlags(item)).then((r) => {
        downloadBusy.current = false;
        // Before the mounted check: a book downloaded after the user left must still appear in the library.
        ctx.bump();
        if (!mounted.current) return;
        setDownloading(null);
        setList((l) => ({ ...l, items: l.items.map((x) => (x.id === item.id ? { ...x, on_kindle: true, path: r.path } : x)) }));
        setNote({ text: `Downloaded ${readestTitle(item)}`, error: false });
      }, (e) => {
        downloadBusy.current = false;
        if (!mounted.current) return;
        setDownloading(null);
        fail(e);
      });
    }
  };

  const busyItem = downloading != null ? list.items.find((x) => x.id === downloading) : null;
  // The App's own line shows Opening/Preparing and an open's error (set by ctx.openItem); it wins over this screen's notes.
  const app = statusState({ opening: ctx.status.opening, message: ctx.status.message, busy: ctx.status.busy, error: ctx.status.error });
  let status = { kind: 'idle', text: 'Readest library' };
  if (app.kind === 'opening') status = app;
  else if (busyItem) status = { kind: 'indexing', text: `Downloading ${readestTitle(busyItem)}…` };
  else if (app.kind !== 'idle') status = app;
  else if (note) status = { kind: 'message', text: note.text, error: note.error };
  else if (loading) status = { kind: 'indexing', text: 'Loading…' };

  const empty = list.loaded && !loading && !list.items.length;
  const goSettings = () => ctx.dispatch({ type: 'open', screen: { name: 'settings' } });
  return (
    <View style={{ flex: 1, alignSelf: 'stretch' }}>
      <PageHeader title="Readest library" left="back" onLeft={() => ctx.dispatch({ type: 'back' })} onSettings={goSettings} />
      <View style={{ marginTop: space.sectionTop, flexDirection: 'row', alignItems: 'flex-end', alignSelf: 'stretch' }}>
        <View style={{ flex: 1 }}><Field label="Search" value={text} onChangeText={setText} /></View>
        <View style={{ marginLeft: space.searchGap, marginBottom: (size.field - size.textButton) / 2 }}>
          <Btn variant="primary" width={size.searchButton} disabled={loading || downloading != null} onPress={() => load(text.trim(), 1, 0)}>Search</Btn>
        </View>
      </View>
      <View style={{ flex: 1, alignSelf: 'stretch', marginTop: space.listTop }}>
        {shown.rows.map((item) => (
          <LibraryRow key={item.id} title={readestTitle(item)} caption={readestRowCaption(item, downloading)} action={readestRowAction(item, downloading)}
            blocked={downloading != null} onPress={() => press(item)} />
        ))}
        {empty ? (
          <Text numberOfLines={2} style={[textStyle(type.meta, { bg: 'paper' }), { marginTop: space.hintGap }]}>
            {list.q ? noResults(list.q) : 'No books in your Readest library'}
          </Text>
        ) : null}
      </View>
      <BottomBlock>
        <StatusLine state={status} />
        {prev || next ? (
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', alignSelf: 'stretch', height: size.pager }}>
            <View style={{ marginLeft: -space.textButtonPadX }}>
              <Btn disabled={!prev || loading} onPress={() => go(prev)}>{'‹ Previous'}</Btn>
            </View>
            <Text numberOfLines={1} style={textStyle(type.textButton, { bg: 'paper' })}>{libraryRange(list.page, shown.view, PER_VIEW, shown.rows.length)}</Text>
            <View style={{ marginRight: -space.textButtonPadX }}>
              <Btn disabled={!next || loading} onPress={() => go(next)}>{'Next ›'}</Btn>
            </View>
          </View>
        ) : <View style={{ height: size.pager }} />}
      </BottomBlock>
    </View>
  );
}
