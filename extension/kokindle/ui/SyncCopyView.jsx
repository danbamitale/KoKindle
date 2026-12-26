import { useEffect, useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { errorText, useMounted } from './common.jsx';
import { ActionRow, DialogBar, Rule } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { space, type } from './theme.mjs';
import { candidateRow, locationText, parentOf, syncCopyHeadline } from './logic.mjs';

// Book actions > Sync copy: the copies of this book on the sync server (found by title), Link to one, Unlink. Leaving the screen after a
// change goes back to the browse screen, where the status line says what happened.
export function SyncCopyView({ ctx, item }) {
  const mounted = useMounted();
  const [res, setRes] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    // --force: a book the user said Never to can still be linked from here.
    ctx.client.run('kosync-candidates', [item.path], ['--force']).then(
      (r) => mounted.current && setRes(r), (e) => mounted.current && setError(errorText(e)));
  }, [item.path]);
  const done = (message) => {
    ctx.dispatch({ type: 'back' });
    ctx.dispatch({ type: 'back' });
    ctx.setStatus(message);
  };
  const change = (document, message) => {
    if (busy) return;
    setBusy(true);
    ctx.client.run('kosync-link', [item.path, document]).then(
      () => { if (mounted.current) done(message); },
      (e) => { if (mounted.current) { setBusy(false); setError(errorText(e)); } });
  };
  const linked = res && res.linked;
  const list = res && Array.isArray(res.candidates) ? res.candidates : [];
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <DialogBar kind="action" title="Sync copy" onClose={() => ctx.dispatch({ type: 'back' })}
        context={locationText(parentOf(item.path || ''))} />
      <View style={{ marginTop: space.afterBar }}>
        <Text numberOfLines={1} style={textStyle(type.cardTitle, { bg: 'paper' })}>{item.title || item.name}</Text>
        <Text numberOfLines={2} style={[textStyle(type.meta, { bg: 'paper' }), { marginTop: space.hintGap }]}>
          {error || (res ? syncCopyHeadline(res) : 'Looking for copies on the sync server…')}
        </Text>
      </View>
      <View style={{ marginTop: space.actionsTop }}>
        <Rule />
        {list.map((c) => {
          const row = candidateRow(c, linked);
          return <ActionRow key={c.document} icon="refresh" label={row.label} value={row.value} disabled={busy}
            onPress={() => (c.document === linked ? ctx.dispatch({ type: 'back' }) : change(c.document, `Linked to ${c.device || 'another copy'}`))} />;
        })}
        {linked ? <ActionRow icon="refresh" label="Unlink" value="Sync this copy on its own again" disabled={busy}
          onPress={() => change('-', 'Unlinked')} /> : null}
      </View>
    </View>
  );
}
