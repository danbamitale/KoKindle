import { useEffect, useRef, useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { folderInfo, folderPage } from '../data/sql.mjs';
import { Collection } from './Collection.jsx';
import { Btn, Icon } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { size, space, type } from './theme.mjs';
import { useScopeSearch } from './SearchView.jsx';
import { useMounted } from './common.jsx';
import { SCREEN_SORTS, breadcrumb, countsText, folderCounts, isStorePath, optimisticWrite, validSort, withIndexed } from './logic.mjs';

// SPEC §2.14: shown in place of the page when the folder has nothing. The Kindle Store takes no new folders.
function EmptyFolder({ ctx, path, store }) {
  const { dispatch, canGoBack } = ctx;
  return (
    <View style={{ flex: 1, alignSelf: 'stretch', alignItems: 'center', justifyContent: 'center' }}>
      <Icon name="folder" size={size.emptyIcon} />
      <Text numberOfLines={1} style={[textStyle(type.formTitle, { bg: 'paper' }), { marginTop: space.emptyTitleTop }]}>This folder is empty</Text>
      {store ? null : (
        <Text numberOfLines={2} style={[textStyle(type.emptyBody, { bg: 'paper' }), { marginTop: space.hintGap, textAlign: 'center' }]}>
          Long-press any book and choose Move to… to put it here.
        </Text>
      )}
      <View style={{ flexDirection: 'row', alignItems: 'center', marginTop: space.locationTop }}>
        {canGoBack ? <Btn onPress={() => dispatch({ type: 'back' })}>Back</Btn> : null}
        {canGoBack && !store ? <View style={{ width: space.footerGap }} /> : null}
        {store ? null : <Btn variant="primary" onPress={() => dispatch({ type: 'push', screen: { name: 'edit', kind: 'mkdir', folder: path } })}>New folder</Btn>}
      </View>
    </View>
  );
}

const DEFAULT_PREFS = { view_mode: 'mosaic', sort: 'title' };
// Per-folder view/sort, so revisits start the page query without waiting for folderInfo.
const prefsCache = new Map();

export function FolderView({ ctx, path }) {
  const { client, dispatch, refreshKey, openItem } = ctx;
  const mounted = useMounted();
  const [stored, setStoredState] = useState(() => prefsCache.get(path) || null);
  const setStored = (next) => setStoredState((p) => {
    const v = typeof next === 'function' ? next(p) : next;
    prefsCache.set(path, v);
    return v;
  });
  const store = isStorePath(path);

  useEffect(() => {
    client.query(folderInfo(path)).then(
      (r) => mounted.current && setStored(r[0] || DEFAULT_PREFS),
      (e) => { if (mounted.current) { setStored(DEFAULT_PREFS); ctx.setError(e); } });
  }, [path, refreshKey]);

  // Shown at once; undone if the write fails (e.g. busy during a scan), so a later refresh cannot flip it back.
  const writes = useRef({});
  function setPref(command, column, value) {
    const set = (v) => setStored((p) => ({ ...p, [column]: v }));
    const n = (writes.current[column] = (writes.current[column] || 0) + 1);
    return optimisticWrite(set, stored?.[column], value, () => client.run(command, [path, value]),
      () => writes.current[column] === n);
  }
  const loaded = stored != null;
  const sorts = SCREEN_SORTS.folder;
  const prefs = {
    view: stored?.view_mode === 'list' ? 'list' : 'mosaic',
    sort: validSort(sorts, stored?.sort),
    sorts,
    setView: (v) => setPref('set-view', 'view_mode', v),
    setSort: (v) => setPref('set-sort', 'sort', v),
  };

  const longPress = (item) => dispatch({ type: 'push', screen: { name: 'actions', item } });
  const search = useScopeSearch(ctx, 'folder', path, prefs.view, prefs.sort);
  const crumbs = breadcrumb(path);
  const parents = crumbs.slice(0, -1).map((c) => c.name);
  return (
    <Collection ctx={ctx} prefs={prefs} deps={[path]} ready={loaded} memoryKey={`folder:${path}`}
      build={(sort, limit, offset) => folderPage({ folder: path, sort, limit, offset })}
      onPress={openItem} onLongPress={longPress} emptyText="This folder is empty." emptyView={<EmptyFolder ctx={ctx} path={path} store={store} />}
      header={{
        title: crumbs[crumbs.length - 1].name,
        crumb: parents.length ? `${parents.join(' › ')} ›` : undefined,
        onSearch: search,
        onNewFolder: store ? undefined : () => dispatch({ type: 'push', screen: { name: 'edit', kind: 'mkdir', folder: path } }),
      }}
      summary={(total, rows, indexed) => {
        const { folders, books } = folderCounts(rows[0], total);
        return withIndexed(countsText(folders, books), indexed);
      }} />
  );
}
