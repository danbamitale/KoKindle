import { useEffect, useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { md5 } from '../data/md5.mjs';
import { errorText, useMounted } from './common.jsx';
import { Btn, Field, Hint, PageHeader, RunRow, ToggleRow } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { size, space, type } from './theme.mjs';
import { connectionMessage, maskedEdit, progressSyncModel, usableSyncState } from './logic.mjs';

export const DEFAULT_SYNC_URL = 'https://sync.crosspointreader.com';
const BULLET = '•';

// Settings > Progress sync (SPEC 3.22): rows Progress sync (the master switch, with the last sync), the custom server's login form
// and Test connection. While Readest is the server, a note and an Open Readest button take the place of the master row and the
// form, and Test connection is greyed: the server is chosen on the Readest page only. Sync automatically is on Sync options.
// This screen alone asks the indexer for kosync-status (the rest of the app reads kosync.json, see client.syncConfig). That call
// takes about 10 s on the device,
// so until it answers the rows come from the kosync.json state (ctx.sync) and press nothing; the login form never flashes first.
// The password field shows bullets (maskedEdit; a password containing the bullet character cannot be entered, and a deletion in the
// middle is taken as from the end); only md5(password) reaches the indexer, and the field is cleared after a successful login.
export function SyncSettingsView({ ctx }) {
  const mounted = useMounted();
  const [status, setStatus] = useState(null);
  const [url, setUrl] = useState(DEFAULT_SYNC_URL);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState(null);
  const [tested, setTested] = useState(null);

  // One silent retry: the first call can time out while the guest is busy, and its error must not outlive a good answer.
  // The fields follow a custom login; under Readest they keep what they had, and a switch back with no login resets them.
  const apply = (st) => {
    setFailure(null);
    setStatus(st);
    ctx.setSync(st);
    if (st.source === 'readest') return;
    setUrl(st.configured ? st.url || DEFAULT_SYNC_URL : DEFAULT_SYNC_URL);
    setUsername(st.configured ? st.username || '' : '');
  };
  useEffect(() => {
    let timer = null;
    const load = (again) => ctx.client.run('kosync-status').then((r) => {
      const st = usableSyncState(r);
      if (!mounted.current || !st) return;
      apply(st);
    }, (e) => {
      if (!mounted.current) return;
      if (again) timer = setTimeout(() => load(false), 2000);
      else setFailure(errorText(e));
    });
    load(true);
    return () => clearTimeout(timer);
  }, []);
  // A new edit starts over: a shown error is about the previous input.
  const edited = (set) => (v) => { setFailure(null); setTested(null); set(v); };

  const ready = url.trim() && username.trim() && password && !busy;
  const login = () => {
    if (!ready) return;
    setBusy(true);
    setFailure(null);
    setTested(null);
    ctx.client.run('kosync-login', [url.trim(), username.trim(), md5(password)]).then((r) => {
      if (!mounted.current) return;
      setBusy(false);
      setPassword('');
      const next = { configured: true, enabled: r.enabled, url: r.url, username: r.username, source: 'custom', pending: 0 };
      setStatus(next);
      ctx.setSync(next);
    }, (e) => { if (mounted.current) { setBusy(false); setFailure(errorText(e)); } });
  };
  const test = () => {
    if (busy) return;
    setBusy(true);
    setFailure(null);
    setTested(null);
    setTested('Testing…');
    ctx.client.run('kosync-status', [], ['--test']).then((r) => {
      if (!mounted.current) return;
      setBusy(false);
      setTested(connectionMessage(r));
      const st = usableSyncState(r);
      if (st) setStatus(st);
      // A revoked Readest key switches the source back inside the test: read the state it left.
      if (st && st.source === 'readest' && r.error) {
        ctx.client.run('kosync-status').then((r2) => {
          const after = usableSyncState(r2);
          if (mounted.current && after) apply(after);
        }, () => {});
      }
    }, (e) => { if (mounted.current) { setBusy(false); setTested(null); setFailure(errorText(e)); } });
  };
  const toggle = (on) => {
    if (busy || !status || !status.configured || Boolean(status.enabled) === on) return;
    setBusy(true);
    setFailure(null);
    ctx.client.run('kosync-enable', [on ? 'on' : 'off']).then((r) => {
      if (!mounted.current) return;
      setBusy(false);
      const next = { ...status, enabled: r.enabled };
      setStatus(next);
      ctx.setSync(next);
    }, (e) => { if (mounted.current) { setBusy(false); setFailure(errorText(e)); } });
  };

  // A failed first read with no kosync.json state either: treat it as not set up, so the login form is there to use.
  const known = ctx.sync || (failure ? { configured: false, enabled: false, source: 'custom' } : null);
  const now = Math.floor(Date.now() / 1000);
  const m = progressSyncModel({ status, sync: known, tested, now });
  // Rows press nothing until kosync-status has answered (it holds the index, so a second call would only be refused as busy).
  const locked = busy || !status;
  const hint = <Hint error>{failure || undefined}</Hint>;
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <PageHeader title="Progress sync" left="back" onLeft={() => ctx.dispatch({ type: 'back' })} />
      {m ? (
        <>
          {m.note ? (
            <View style={{ marginTop: space.statementTop, marginBottom: space.statementTop, maxWidth: size.statementWidth }}>
              <Text numberOfLines={2} style={textStyle(type.formTitle, { bg: 'paper' })}>{m.note.title}</Text>
              <Text numberOfLines={2} style={textStyle(type.meta, { bg: 'paper' })}>{m.note.body}</Text>
              <View style={{ marginTop: space.hintTop, flexDirection: 'row' }}>
                <Btn variant="primary" width={size.useButton} onPress={() => ctx.dispatch({ type: 'open', screen: { name: 'readest' } })}>Open Readest</Btn>
              </View>
            </View>
          ) : null}
          {m.master ? (
            <ToggleRow label={m.master.label} caption={m.master.caption} on={m.master.on} disabled={locked || m.master.disabled} onChange={toggle} />
          ) : null}
          {m.form ? (
            <View style={{ marginTop: space.hintTop }}>
              <Field label="Server URL" value={url} onChangeText={edited(setUrl)} />
              <View style={{ height: space.hintGap }} />
              <Field label="Username" value={username} onChangeText={edited(setUsername)} />
              <View style={{ height: space.hintGap }} />
              <Field label="Password" value={BULLET.repeat(password.length)} onChangeText={(t) => { setFailure(null); setPassword(maskedEdit(password, t).real); }} />
              {hint}
              <View style={{ marginTop: space.hintGap, marginBottom: space.hintTop, flexDirection: 'row', alignItems: 'center' }}>
                <Btn variant="primary" disabled={!ready} onPress={login}>{busy ? 'Working…' : 'Log in'}</Btn>
              </View>
            </View>
          ) : null}
          <RunRow label={m.test.label} result={m.test.result} disabled={locked || m.test.disabled} onPress={test} />
          {m.form ? null : hint}
        </>
      ) : null}
    </View>
  );
}
