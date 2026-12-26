import { useEffect, useState } from 'react';
import { View } from 'react-native';
import { errorText, useMounted } from './common.jsx';
import { Hint, PageHeader, ToggleRow } from './kit/index.js';
import { space } from './theme.mjs';

// Settings > Sync options: Sync automatically (the pull on open and the push on close; Book actions Push and Pull work either
// way). It lives in kosync-prefs.json, apart from any login, so it can be changed under Readest, your own server or no server.
// The value is read with a cat; the change runs kosync-auto, then the app re-reads kosync.json, which carries a copy for opens.
export function SyncOptionsView({ ctx }) {
  const mounted = useMounted();
  const [auto, setAuto] = useState(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState(null);
  useEffect(() => {
    ctx.client.syncOptions().then((o) => { if (mounted.current) setAuto(o.auto); }, (e) => { if (mounted.current) setFailure(errorText(e)); });
  }, []);
  const change = (on) => {
    if (busy || auto === null || auto === on) return;
    setBusy(true);
    setFailure(null);
    ctx.client.run('kosync-auto', [on ? 'on' : 'off']).then((r) => {
      if (!mounted.current) return;
      setBusy(false);
      setAuto(r.auto !== false);
      ctx.refreshSync();
    }, (e) => { if (mounted.current) { setBusy(false); setFailure(errorText(e)); } });
  };
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <PageHeader title="Sync options" left="back" onLeft={() => ctx.dispatch({ type: 'back' })} />
      <View style={{ height: space.menuTop }} />
      <ToggleRow label="Sync automatically" caption="Pull when you open a book, push when you close it" on={auto !== false}
        disabled={busy || auto === null} onChange={change} />
      <Hint error>{failure || undefined}</Hint>
    </View>
  );
}
