import { useEffect, useState } from 'react';
import { View } from 'react-native';
import { ActionRow, PageHeader } from './kit/index.js';
import { useMounted } from './common.jsx';
import { space } from './theme.mjs';
import { settingsRows } from './logic.mjs';

const SCREEN = { sync: { name: 'syncSettings' }, options: { name: 'syncOptions' }, readest: { name: 'readest' },
  boot: { name: 'startAtBoot' } };

// Settings menu (SPEC 3.21): one row per area, each opening its own screen; the only rule is the header's. The values are read from
// kosync.json, kosync-prefs.json and readest.json (ctx.refreshSync, client.syncOptions, ctx.refreshReadest) and the boot hook's files (client.autoStart), so the menu starts no indexer process. A screen already
// below this one (Readest, when Settings was opened from it) is returned to, not stacked again.
export function SettingsView({ ctx }) {
  const mounted = useMounted();
  const [options, setOptions] = useState(null);
  const [boot, setBoot] = useState(null);
  useEffect(() => {
    ctx.refreshSync();
    ctx.refreshReadest();
    ctx.client.syncOptions().then((o) => { if (mounted.current) setOptions(o); }, () => {});
    ctx.client.autoStart().then((b) => { if (mounted.current) setBoot(b); }, () => {});
  }, []);
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <PageHeader title="Settings" left="back" onLeft={() => ctx.dispatch({ type: 'back' })} />
      <View style={{ height: space.menuTop }} />
      {settingsRows(ctx.sync, ctx.readest, options, boot).map((r) => (
        <ActionRow key={r.id} menu icon={r.icon} label={r.label} value={r.value} onPress={() => ctx.dispatch({ type: 'open', screen: SCREEN[r.id] })} />
      ))}
    </View>
  );
}
