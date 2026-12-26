import { useEffect, useRef, useState } from 'react';
import { ScrollView, View } from 'react-native';
import { KindleProvider, Text } from 'react-kindle';
import { useExtension } from '@kppmods/react';

const NativeButton = 'KPPUnifiedButton';
const SERVER = '/mnt/us/.eink-sdk/control/ssh-server';

// setsid detaches dropbear from the exec process group, which the broker kills on exit.
const COMMANDS = {
  status: `sh ${SERVER} status`,
  start: `setsid sh ${SERVER} start </dev/null >/dev/null 2>&1; sleep 1; sh ${SERVER} status`,
  stop: `sh ${SERVER} stop; sleep 1; sh ${SERVER} status`,
  address: "ip -4 -o addr show wlan0 2>/dev/null | awk '{print $4}' | cut -d/ -f1"
};

function Button({ label, disabled, onPress }) {
  return (
    <NativeButton accessibilityRole="button" accessibilityLabel={label}
      disabled={disabled} type={0} active={false} onClicked={onPress}>
      <View style={styles.button}><Text size={22}>{label}</Text></View>
    </NativeButton>
  );
}

function SshControl() {
  const extension = useExtension();
  const mounted = useRef(false);
  const [running, setRunning] = useState(null);
  const [address, setAddress] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  function run(name) {
    setBusy(true);
    setMessage('');
    return extension.exec(COMMANDS[name], { user: 'root', timeout: 30 }).then(
      (result) => {
        if (!mounted.current) return;
        // ssh-server status exits 0 only while dropbear runs.
        setRunning(result.exitCode === 0);
        setMessage((result.stdout || result.stderr).trim());
        setBusy(false);
      },
      (error) => {
        if (!mounted.current) return;
        setMessage(String(error.message || error));
        setBusy(false);
      }
    );
  }

  function refresh() {
    run('status');
    extension.exec(COMMANDS.address, { timeout: 10 }).then(
      (result) => mounted.current && setAddress(result.stdout.trim()),
      () => {}
    );
  }

  useEffect(() => {
    mounted.current = true;
    refresh();
    return () => {
      mounted.current = false;
    };
  }, []);

  const state = running === null ? 'Checking…' : running ? 'Running' : 'Stopped';
  return (
    <KindleProvider firmware={extension.firmware} presentation="unified" fontScale={1}>
      <ScrollView style={styles.screen} contentContainerStyle={styles.content}>
        <Text variant="title" size={32}>SSH</Text>
        <Text size={24} style={styles.line}>Status: {state}</Text>
        {running && address ? (
          <Text size={20} style={styles.line}>ssh root@{address}</Text>
        ) : null}
        <Text size={16} style={styles.line}>Key-only login; Wi-Fi port 22.</Text>
        <View style={styles.row}>
          <Button label="Start" disabled={busy || running === true} onPress={() => run('start')} />
          <Button label="Stop" disabled={busy || running === false} onPress={() => run('stop')} />
          <Button label="Refresh" disabled={busy} onPress={refresh} />
        </View>
        {message ? <Text size={16} style={styles.line}>{message}</Text> : null}
      </ScrollView>
    </KindleProvider>
  );
}

export function activate(extension) {
  extension.tabs.add({ id: 'control', title: 'SSH', component: SshControl, footer: false });
}

const styles = {
  screen: { flex: 1, backgroundColor: '#FFFFFF' },
  content: { padding: 24 },
  line: { marginTop: 16 },
  row: { flexDirection: 'row', marginTop: 32 },
  button: { paddingHorizontal: 24, paddingVertical: 14, marginRight: 16, borderWidth: 2, borderColor: '#000000' }
};
