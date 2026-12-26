import { useEffect, useState } from 'react';
import { View } from 'react-native';
import { errorText, useMounted } from './common.jsx';
import { Hint, PageHeader, ToggleRow } from './kit/index.js';
import { space } from './theme.mjs';

const NOTE = {
  off: 'After a restart, open KPP Mods in your Kindle library to start them.',
  missing: 'The boot hook is not installed.',
};

// Settings > Start at boot: the boot hook's off switch (client.autoStart). It covers every kppmods extension and takes effect at
// the next restart.
export function StartAtBootView({ ctx }) {
  const mounted = useMounted();
  const [state, setState] = useState(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState(null);
  const settle = (promise) => promise.then((s) => { if (mounted.current) { setBusy(false); setState(s); } },
    (e) => { if (mounted.current) { setBusy(false); setFailure(errorText(e)); } });
  useEffect(() => { settle(ctx.client.autoStart()); }, []);
  const change = (on) => {
    if (busy) return;
    setBusy(true);
    setFailure(null);
    settle(ctx.client.setAutoStart(on));
  };
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <PageHeader title="Start at boot" left="back" onLeft={() => ctx.dispatch({ type: 'back' })} />
      <View style={{ height: space.menuTop }} />
      <ToggleRow label="Start at boot" caption="Load KoKindle and your other extensions when the Kindle starts"
        on={state !== 'off' && state !== 'missing'} disabled={busy || (state !== 'on' && state !== 'off')} onChange={change} />
      <Hint error={Boolean(failure)}>{failure || NOTE[state]}</Hint>
    </View>
  );
}
