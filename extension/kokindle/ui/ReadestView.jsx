import { useEffect, useRef, useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { errorText, useMounted } from './common.jsx';
import { Btn, CredentialsNote, Hint, PageHeader, SpacedCode, ToggleRow } from './kit/index.js';
import { RowRule } from './kit/RowParts.jsx';
import { textStyle } from './kit/style.mjs';
import { border, color, size, space, type } from './theme.mjs';
import { createSigninPoller, hostOf, optionRows, readestAccountRows, readestHeader, readestPage, readestSyncRow, signinLinkText, signinNext,
  syncStateFromConfigText, uploadsRow } from './logic.mjs';

const MIN_POLL_MS = 2000;
const DEFAULT_EXPIRES_S = 600;

// Every Readest page: header (Close, Readest, Settings), the page, and the credentials note pinned to the bottom where it applies.
function Frame({ ctx, page, note, children }) {
  const h = readestHeader(page);
  return (
    <View style={{ flex: 1, alignSelf: 'stretch' }}>
      <PageHeader title="Readest" left={h.left} onLeft={() => ctx.dispatch({ type: 'back' })}
        onSettings={() => ctx.dispatch({ type: 'open', screen: { name: 'settings' } })} />
      <View style={{ flex: 1, alignSelf: 'stretch' }}>{children}</View>
      {note ? <CredentialsNote /> : null}
    </View>
  );
}

// 44/500 body statement (SPEC 3.16, 3.17, 3.18).
function Statement({ children }) {
  return (
    <View style={{ marginTop: space.statementTop, maxWidth: size.statementWidth }}>
      <Text numberOfLines={2} style={textStyle(type.formTitle, { bg: 'paper' })}>{children}</Text>
    </View>
  );
}

// Settings > Readest, as pages (SPEC 3.16-3.19): signed out, the sign-in code (also for Uploads), the question after a sign-in
// while another server syncs, and the account (browse library, the four On/Off rows, sign out). The Settings button opens the
// Settings menu. Secrets pass through the UI process's `cat` read of readest.json but are never kept or shown: only flags and the
// username are used (client.readestConfig).
export function ReadestView({ ctx }) {
  const mounted = useMounted();
  const [code, setCode] = useState(null);
  // From the end of a sign-in until the question is answered: {replaces} (the host the answer would replace), or {checking} while
  // the sync state is read, so the account page does not flash first.
  const [question, setQuestion] = useState(null);
  const [link, setLink] = useState(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState(null);
  const [customUrl, setCustomUrl] = useState(null);
  const poller = useRef(null);
  // A second tap can land before the busy state has rendered, so the guard is a ref too.
  const working = useRef(false);
  const { client } = ctx;

  const loadCustom = () => client.customSyncUrl().then((u) => { if (mounted.current) setCustomUrl(u); }, () => {});
  useEffect(() => {
    ctx.refreshReadest();
    ctx.refreshSync();
    loadCustom();
    return () => { if (poller.current) poller.current.stop(); };
  }, []);

  const take = () => {
    if (working.current) return false;
    working.current = true;
    setBusy(true);
    setFailure(null);
    return true;
  };
  const release = () => {
    working.current = false;
    if (mounted.current) setBusy(false);
  };
  const fail = (e) => {
    working.current = false;
    if (mounted.current) { setBusy(false); setFailure(errorText(e)); }
  };
  // done runs once the switch has been read back.
  const switchTo = (to, done) => {
    if (!take()) return;
    client.run('kosync-source', [to]).then(() => Promise.all([ctx.refreshSync(), loadCustom()]).then(() => {
      if (done && mounted.current) done();
    }), fail).then(() => {
      if (working.current) release();
    });
  };

  const finishSignin = () => {
    ctx.refreshReadest();
    setQuestion({ checking: true });
    // Fresh read: the question depends on which server syncs now, not on what the screen last saw.
    client.syncConfig().then((t) => t, () => undefined).then((text) => {
      const st = syncStateFromConfigText(text);
      ctx.refreshSync();
      loadCustom();
      if (!mounted.current) return;
      if (st && st.configured && st.source === 'readest') { setQuestion(null); return; }
      setQuestion({ replaces: st && st.configured ? hostOf(st.url) : null });
    });
  };

  // kind 'signin' | 'uploads': the same code flow, with the session grant for uploads.
  const begin = (kind) => {
    if (poller.current) poller.current.stop();
    client.run(`readest-${kind}-start`).then((r) => {
      if (!mounted.current) { working.current = false; return; }
      release();
      setCode(r.user_code);
      setLink(signinLinkText(r.verification_uri));
      poller.current = createSigninPoller({
        run: () => client.run(`readest-${kind}-poll`),
        intervalMs: Math.max(MIN_POLL_MS, (Number(r.interval) || 5) * 1000),
        expiresMs: (Number(r.expires_in) || DEFAULT_EXPIRES_S) * 1000,
        setTimer: (f, ms) => setTimeout(f, ms),
        clearTimer: (t) => clearTimeout(t),
        onResult: (res) => {
          if (!mounted.current) return;
          const next = signinNext(res);
          if (next === 'wait') return;
          setCode(null);
          if (next === 'done') { if (kind === 'uploads') ctx.refreshReadest(); else finishSignin(); }
          else setFailure(next === 'restart' ? (kind === 'uploads' ? 'Code expired. Turn Uploads on again' : 'Code expired. Sign in again') : (res && res.error) || 'Sign-in failed');
        },
      });
      poller.current.start();
    }, (e) => { setCode(null); fail(e); });
  };
  const signIn = () => {
    if (take()) begin('signin');
  };
  const allowUploads = () => {
    if (take()) begin('uploads');
  };
  const setOption = (id, on) => {
    const row = optionRows(ctx.readest).find((r) => r.id === id);
    if (!row || row.on === on || !take()) return;
    client.run('readest-option', [id, on ? 'on' : 'off']).then(() => ctx.refreshReadest(), fail).then(() => {
      if (working.current) release();
    });
  };
  // Off removes the upload session only; On starts the code flow, and the row stays Off until the poll succeeds.
  const setUploads = (on) => {
    if (uploadsRow(ctx.readest).on === on) return;
    if (on) { allowUploads(); return; }
    if (!take()) return;
    client.run('readest-uploads-off').then(() => ctx.refreshReadest(), fail).then(() => {
      if (working.current) release();
    });
  };
  const setSyncSource = (on) => {
    if (readestSyncRow(ctx.sync).on === on) return;
    switchTo(on ? 'readest' : 'custom');
  };
  const cancel = () => {
    if (poller.current) poller.current.stop();
    setCode(null);
  };
  const signOut = () => {
    if (!take()) return;
    client.run('readest-signout').then(() => Promise.all([ctx.refreshReadest(), ctx.refreshSync(), loadCustom()]), fail).then(() => {
      if (working.current) release();
    });
  };

  const now = Math.floor(Date.now() / 1000);
  const change = (id, on) => {
    if (id === 'server') setSyncSource(on);
    else if (id === 'uploads') setUploads(on);
    else setOption(id, on);
  };
  const rd = ctx.readest;
  const page = readestPage({ code, question, readest: rd });
  const shown = (children, note) => <Frame ctx={ctx} page={page} note={note}>{children}</Frame>;
  const row = { flexDirection: 'row', alignItems: 'center' };

  if (page === 'code') {
    return shown(
      <>
        <Statement>{`Go to ${link || signinLinkText()} and enter this code`}</Statement>
        <View style={{ marginTop: space.codeTop }}><SpacedCode code={code} /></View>
        <View style={{ ...row, justifyContent: 'space-between', height: size.pager, marginTop: space.waitTop, borderTopWidth: border.rule, borderColor: color.rule }}>
          <Text numberOfLines={1} style={textStyle(type.textButton, { color: 'textSecondary', bg: 'paper' })}>Waiting for sign-in…</Text>
          <View style={{ marginRight: -space.textButtonPadX }}><Btn onPress={cancel}>Cancel</Btn></View>
        </View>
      </>, true);
  }

  if (page === 'question') {
    if (question.checking) return shown(null);
    return shown(
      <>
        <Statement>Use Readest for progress sync?</Statement>
        {question.replaces ? (
          <View style={{ marginTop: space.hintGap }}>
            <Text numberOfLines={2} style={textStyle(type.meta, { bg: 'paper' })}>{`This replaces ${question.replaces}.`}</Text>
          </View>
        ) : null}
        <View style={{ ...row, marginTop: space.buttonTop }}>
          <Btn variant="primary" width={size.useButton} disabled={busy} onPress={() => switchTo('readest', () => setQuestion(null))}>
            {busy ? 'Working…' : 'Use Readest'}
          </Btn>
          <View style={{ marginLeft: space.searchGap }}><Btn width={size.notNowButton} disabled={busy} onPress={() => setQuestion(null)}>Not now</Btn></View>
        </View>
        <Hint error>{failure || undefined}</Hint>
      </>);
  }

  if (page === 'signedOut') {
    return shown(
      <>
        <Statement>Sign in to download books from your Readest library.</Statement>
        <View style={{ ...row, marginTop: space.buttonTop }}>
          <Btn variant="primary" width={size.signInButton} disabled={busy} onPress={signIn}>{busy ? 'Working…' : 'Sign in'}</Btn>
        </View>
        <Hint error>{failure || undefined}</Hint>
      </>, true);
  }

  if (page === 'loading') return shown(null);

  return shown(
    <>
      <View style={{ ...row, height: size.toggleRow }}>
        <View style={{ flex: 1 }}>
          {rd.username ? <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>Signed in as</Text> : null}
          <Text numberOfLines={1} style={textStyle(type.actionLabel, { bg: 'paper' })}>{rd.username || 'Signed in'}</Text>
        </View>
        <View style={{ marginRight: -space.textButtonPadX }}><Btn disabled={busy} onPress={signOut}>Sign out</Btn></View>
        <RowRule />
      </View>
      <View style={{ ...row, marginTop: space.browseTop }}>
        <Btn variant="primary" width={size.browseButton} onPress={() => ctx.dispatch({ type: 'push', screen: { name: 'readestLibrary' } })}>Browse library</Btn>
      </View>
      <View style={{ marginTop: space.browseTop }}>
        {readestAccountRows(rd, ctx.sync, customUrl, now).map((r) => (
          <ToggleRow key={r.id} label={r.label} caption={r.caption} on={r.on} disabled={busy} onChange={(on) => change(r.id, on)} />
        ))}
      </View>
      <Hint error>{failure || undefined}</Hint>
    </>, true);
}
