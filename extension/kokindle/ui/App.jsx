import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import { View } from 'react-native';
import { KindleProvider } from 'react-kindle';
import { useExtension, useSetting } from '@kppmods/react';
import { createClient } from '../data/client.mjs';
import { hasRecent, lastScan, scanProgress } from '../data/sql.mjs';
import { DialogContext, DialogLayer, InputBlockContext, errorText, useMounted } from './common.jsx';
import { TabBar } from './kit/index.js';
import { color, region } from './theme.mjs';
import { FolderView } from './FolderView.jsx';
import { AuthorDetail, AuthorList } from './AuthorView.jsx';
import { SeriesDetail, SeriesList } from './SeriesView.jsx';
import { ActionsPage } from './ActionsPage.jsx';
import { SeriesForm } from './SeriesForm.jsx';
import { AuthorsForm } from './AuthorsForm.jsx';
import { NameForm } from './NameForm.jsx';
import { MovePicker } from './MovePicker.jsx';
import { RecentList } from './RecentView.jsx';
import { LatestList } from './LatestView.jsx';
import { LibraryList } from './LibraryView.jsx';
import { SearchView } from './SearchView.jsx';
import { KitScreen } from './KitScreen.jsx';
import { SettingsView } from './SettingsView.jsx';
import { StartAtBootView } from './StartAtBootView.jsx';
import { SyncOptionsView } from './SyncOptionsView.jsx';
import { SyncSettingsView } from './SyncSettingsView.jsx';
import { ReadestView } from './ReadestView.jsx';
import { ReadestLibraryView } from './ReadestLibraryView.jsx';
import { AskBackDialog } from './AskBackDialog.jsx';
import { LinkDialog } from './LinkDialog.jsx';
import { SyncCopyView } from './SyncCopyView.jsx';
import { highlightsMessage, inputBlocked, isDialogScreen, launchTab, mergeSyncState, navReducer, openMode, openPlan, createReaderWatch, launchAction,
  pushMessage, refreshChanged, refreshSummary, scanSummary, syncReadFromConfigText, syncStateFromConfigText, tabOf, uploadMessage,
  withDeadline } from './logic.mjs';
import { closeBook, openFlow } from './openflow.mjs';

const STATUS_MS = 5000;
// Module scope: survives the tab remounting, so a remount within a minute does not start the indexer again.
let lastRefreshAt = null;
const PROGRESS_MS = 3000;
// The close push waits at most this long for a jump still in progress (it is bounded to about a minute).
const JUMP_WAIT_MS = 90000;
// The kosync.json read on open waits at most this long, then the open goes on as if sync state were unknown.
const SYNC_READ_MS = 2000;

function Screen({ ctx, screen }) {
  switch (screen.name) {
    case 'recent':
      return <RecentList ctx={ctx} />;
    case 'latest':
      return <LatestList ctx={ctx} />;
    case 'library':
      return <LibraryList ctx={ctx} />;
    case 'folder':
      return <FolderView key={screen.path} ctx={ctx} path={screen.path} />;
    case 'series':
      return <SeriesList ctx={ctx} />;
    case 'seriesDetail':
      return <SeriesDetail key={screen.series} ctx={ctx} series={screen.series} />;
    case 'authors':
      return <AuthorList ctx={ctx} />;
    case 'authorDetail':
      return <AuthorDetail key={screen.author} ctx={ctx} author={screen.author} />;
    case 'search':
      return <SearchView key={`${screen.scope}:${screen.folder}:${screen.series}:${screen.q}:${Boolean(screen.whole)}`} ctx={ctx} screen={screen} />;
    case 'actions':
      return <ActionsPage ctx={ctx} item={screen.item} />;
    case 'edit':
      if (screen.kind === 'series') return <SeriesForm key="series" ctx={ctx} item={screen.item} />;
      if (screen.kind === 'authors') return <AuthorsForm key="authors" ctx={ctx} item={screen.item} />;
      return <NameForm key={screen.kind} ctx={ctx} kind={screen.kind} item={screen.item} folder={screen.folder} fromPicker={screen.fromPicker}
        text={screen.text} />;
    case 'move':
      return <MovePicker ctx={ctx} item={screen.item} at={screen.at} choose={screen.choose} />;
    case 'settings':
      return <SettingsView ctx={ctx} />;
    case 'syncSettings':
      return <SyncSettingsView ctx={ctx} />;
    case 'syncOptions':
      return <SyncOptionsView ctx={ctx} />;
    case 'startAtBoot':
      return <StartAtBootView ctx={ctx} />;
    case 'readest':
      return <ReadestView ctx={ctx} />;
    case 'readestLibrary':
      return <ReadestLibraryView ctx={ctx} />;
    case 'syncCopy':
      return <SyncCopyView key={screen.item.path} ctx={ctx} item={screen.item} />;
    case 'kit':
      return <KitScreen ctx={ctx} />;
    default:
      return null;
  }
}

export function App() {
  const extension = useExtension();
  const mounted = useMounted();
  const [client] = useState(() => createClient((argv, opts) => extension.exec(argv, opts), { root: extension.root }));
  const [nav, dispatch] = useReducer(navReducer, undefined, () => navReducer(undefined, { type: 'tab', tab: 'recent' }));
  const [message, setMessage] = useState({ text: '', busy: false, error: false });
  const statusTimer = useRef(null);
  // Progress text stays until replaced; everything else clears after STATUS_MS.
  const setStatus = useCallback((msg, { sticky = false, error = false } = {}) => {
    clearTimeout(statusTimer.current);
    setMessage({ text: msg, busy: Boolean(msg) && sticky, error });
    if (msg && !sticky) statusTimer.current = setTimeout(() => mounted.current && setMessage({ text: '', busy: false, error: false }), STATUS_MS);
  }, []);
  const setError = useCallback((e) => setStatus(errorText(e), { error: true }), []);
  const [opening, setOpening] = useState(null);
  // Set the moment a book starts opening, before any status text: input is blocked for the whole open (SPEC §2.10).
  const [openLock, setOpenLock] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [scanCounts, setScanCounts] = useState({ done: null, total: null });
  const [lastScanAt, setLastScanAt] = useState(null);
  const readLastScan = useCallback(() => client.query(lastScan()).then((rows) => {
    const last = rows.length ? Number(rows[0].value) : null;
    if (mounted.current) setLastScanAt(last);
    return last;
  }), [client]);
  const [refreshKey, setRefreshKey] = useState(0);
  // KOSync state ({configured, enabled, ...}) from kosync.json or kosync-status; null until known.
  const [sync, setSync] = useState(null);
  // Re-read on each EPUB/MOBI open, on Settings and on Book actions, so one failed read cannot turn sync off for the session.
  // A plain cat of kosync.json (no indexer process); resolves {mode: 'on' | 'off' | 'unknown', auto} and keeps the last state when unknown.
  const refreshSync = useCallback(() => client.syncConfig().then((text) => {
    const st = syncStateFromConfigText(text);
    if (mounted.current && st) setSync((prev) => mergeSyncState(prev, st));
    return syncReadFromConfigText(text);
  }, () => ({ mode: 'unknown', auto: true })), [client]);
  useEffect(() => { refreshSync(); }, []);
  // {configured, username, uploads, send_highlights, send_sessions} from readest.json (never a secret); null until read.
  const [readest, setReadest] = useState(null);
  // The last answer, for an open whose 2 s read timed out.
  const readestSeen = useRef(null);
  const refreshReadest = useCallback(() => client.readestConfig().then((st) => {
    readestSeen.current = st;
    if (mounted.current) setReadest(st);
    return st;
  }, () => null), [client]);
  useEffect(() => { refreshReadest(); }, []);
  const [dialogNode, setDialogNode] = useState(null);
  const [dialogApi] = useState(() => ({ show: (node) => setDialogNode(node), hide: () => setDialogNode(null) }));
  const bump = useCallback(() => setRefreshKey((k) => k + 1), []);
  // Dev only: devKit true in /var/local/kppmods/state/data/kokindle.json, then kppmod reload, shows the kit.
  const [devKit] = useSetting('devKit', false);

  // quiet: automatic launch check; only real changes are reported.
  const scan = useCallback((quiet) => {
    setScanning(true);
    setStatus(quiet ? 'Checking for changes…' : 'Indexing your library…', { sticky: true });
    setScanCounts({ done: null, total: null });
    client.run('scan').then((r) => {
      if (!mounted.current) return;
      setScanning(false);
      readLastScan().catch(() => {});
      const summary = scanSummary(r);
      setStatus(summary || (quiet ? '' : `Up to date: ${r.total} books`));
      if (summary || !quiet) bump();
    }, (e) => { if (mounted.current) { setScanning(false); setError(e); } });
  }, [client]);

  // The indexer writes scan_done every 25 files; a locked read mid-commit is skipped.
  useEffect(() => {
    if (!scanning) return undefined;
    const timer = setInterval(() => {
      client.query(scanProgress()).then((rows) => {
        if (!mounted.current) return;
        const v = Object.fromEntries(rows.map((r) => [r.key, r.key === 'scan_state' ? r.value : Number(r.value)]));
        if (v.scan_state !== 'running') return;
        setScanCounts((c) => (c.done === v.scan_done && c.total === v.scan_total ? c : { done: v.scan_done, total: v.scan_total }));
      }, () => {});
    }, PROGRESS_MS);
    return () => clearInterval(timer);
  }, [scanning]);

  // No screen until the launch tab is known, so nothing flashes; a tab tapped meanwhile wins.
  const [launching, setLaunching] = useState(true);
  const launchingRef = useRef(true);
  const goTab = useCallback((tab) => {
    launchingRef.current = false;
    setLaunching(false);
    dispatch({ type: 'tab', tab });
  }, []);
  useEffect(() => {
    const settle = (result) => { if (mounted.current && launchingRef.current) goTab(launchTab(result)); };
    client.query(hasRecent()).then((rows) => settle({ rows }), (error) => settle({ error }));
  }, []);

  useEffect(() => {
    readLastScan().then(
      (last) => {
        if (!mounted.current) return;
        const now = Math.floor(Date.now() / 1000);
        const action = launchAction(last, lastRefreshAt, now);
        if (action === 'first-scan') { scan(false); return; }
        if (action === 'none') return;
        lastRefreshAt = now;
        // Quiet: no status while it checks; only real changes are reported.
        client.run('refresh').then((r) => {
          if (!mounted.current) return;
          const summary = refreshSummary(r);
          if (summary) setStatus(summary);
          if (r.mode === 'scan') readLastScan().catch(() => {});
          if (refreshChanged(r)) bump();
        }, () => {});
      },
      () => {
        if (!mounted.current) return;
        scan(false);
        setStatus('Indexing your library for the first time…', { sticky: true });
      });
  }, []);

  // The page stays mounted while the reader is open, so the launch refresh does not run on return. One app-wide watcher
  // (logic.mjs createReaderWatch) refreshes after every reader pause, whether the book was opened here or from the stock Library.
  // extra (from a book opened here, when the close has work): { path, push, note, opened } (openflow.mjs closeBook). After the refresh
  // one readest-close call pushes the position, sends highlights and the reading session, and the note is shown again.
  const [readerWatch] = useState(() => createReaderWatch({
    client,
    alive: () => mounted.current,
    onPaused: async ({ changed, extra, closed }) => {
      if (changed) bump();
      if (!extra || !mounted.current) return;
      await closeBook({ client, extra, closed, jumpWaitMs: JUMP_WAIT_MS, alive: () => mounted.current });
      const note = await withDeadline(extra.note(), 1000, undefined).catch(() => undefined);
      if (note && mounted.current) setStatus(note);
    },
  }));
  useEffect(() => {
    readerWatch.start();
    return () => readerWatch.stop();
  }, []);
  // The open records its wall time and the device uptime (awake time) for the reading session of the close.
  const refreshAfterReading = useCallback((extra) => {
    if (!extra) { readerWatch.attach(undefined); return; }
    const at = Math.floor(Date.now() / 1000);
    const up = client.uptime();
    readerWatch.attach({ ...extra, opened: async () => ({ path: extra.path, at, uptime: await up }) });
  }, [client]);

  const pushBook = useCallback((item) => {
    setStatus('Pushing progress…', { sticky: true });
    client.run('kosync-push', [item.path], ['--force']).then((r) => {
      if (mounted.current) setStatus(pushMessage(r));
    }, (e) => { if (mounted.current) setError(e); });
  }, [client]);

  // Book actions Upload to Readest and Send highlights: the answer shows on the screen behind (a dialog screen has no status line).
  // One run per book and kind: a repeat tap while it runs only says so.
  const inFlight = useRef(new Set());
  const uploadBook = useCallback((item) => {
    const key = `${item.path}:upload`;
    if (inFlight.current.has(key)) { setStatus('Already uploading…', { sticky: true }); return; }
    inFlight.current.add(key);
    const name = item.title || item.name;
    setStatus(`Uploading ${name}…`, { sticky: true });
    client.run('readest-upload', [item.path]).then((r) => {
      if (mounted.current) setStatus(uploadMessage(r, name));
    }, (e) => {
      if (!mounted.current) return;
      setError(e);
      refreshReadest();
    }).finally(() => inFlight.current.delete(key));
  }, [client]);
  const sendHighlights = useCallback((item) => {
    const key = `${item.path}:highlights`;
    if (inFlight.current.has(key)) { setStatus('Already sending…', { sticky: true }); return; }
    inFlight.current.add(key);
    setStatus('Sending highlights…', { sticky: true });
    client.run('readest-highlights', [item.path]).then((r) => {
      if (mounted.current) setStatus(highlightsMessage(r));
    }, (e) => { if (mounted.current) setError(e); }).finally(() => inFlight.current.delete(key));
  }, [client]);

  const openBusy = useRef(false);
  // Books already looked at for a link this session: one lookup and at most one question each, whatever the answer.
  const linkAsked = useRef(new Set());
  // opts.pull: the Pull progress action (see openFlow). A plain open ignores pull errors.
  const openItem = useCallback((item, opts = {}) => {
    if (item.kind === 'folder' || item.kind === 'store') {
      dispatch({ type: 'push', screen: { name: 'folder', path: item.path } });
      return;
    }
    const mode = openMode(item);
    // One open at a time: a second tap during "Preparing…" would start a second conversion.
    if (!mode || openBusy.current) return;
    openBusy.current = true;
    setOpenLock(true);
    const name = item.title || item.name;
    const ext = (/\.([^./]+)$/.exec(item.path || '')?.[1] || '').toUpperCase();
    const say = (verb) => mounted.current
      && setOpening(verb === 'Preparing' ? `Preparing ${name}… converting ${ext}` : `${verb} ${name}…`);
    const ui = {
      say,
      status: (text) => { if (mounted.current) setStatus(text); },
      watch: refreshAfterReading,
      ask: (pull) => new Promise((resolve) => {
        // The open lock blocks every button: lift it while the dialog is up.
        setOpening(null);
        setOpenLock(false);
        dialogApi.show(<AskBackDialog pull={pull} onAnswer={(jump) => { dialogApi.hide(); setOpenLock(true); resolve(jump); }} />);
      }),
      askLink: (candidate) => new Promise((resolve) => {
        setOpening(null);
        setOpenLock(false);
        dialogApi.show(<LinkDialog candidate={candidate} onAnswer={(a) => { dialogApi.hide(); setOpenLock(true); resolve(a); }} />);
      }),
      linkSeen: (path) => { const seen = linkAsked.current.has(path); linkAsked.current.add(path); return seen; },
    };
    // Sync is on unless known to be off: an unreadable config must not silence it. The pull answers {enabled:false} when it is off.
    // With Sync automatically off nothing is pulled on open (a manual Pull still is). The close watcher also runs for Readest
    // alone (highlights, reading time). Both reads are cats, bounded so a stalled exec cannot hold the open.
    const syncable = ext === 'EPUB' || ext === 'MOBI';
    const off = { mode: 'off', auto: true };
    const decide = syncable
      ? Promise.all([withDeadline(refreshSync(), SYNC_READ_MS, { mode: 'unknown', auto: true }), withDeadline(refreshReadest(), SYNC_READ_MS, null)])
      : Promise.resolve([off, null]);
    decide.then(([syncRead, rd]) => {
      const plan = openPlan(syncRead, rd || readestSeen.current);
      return openFlow({ client, item, mode, syncOn: opts.pull ? syncRead.mode !== 'off' : plan.syncOn, closeOn: plan.closeOn,
        manual: Boolean(opts.pull), ui });
    }).then((opened) => {
      if (mounted.current) setOpening(null);
      // Recent stays current without waiting for a scan; a failed touch does not undo the open.
      return opened ? client.run('touch', [item.path]).then(() => mounted.current && bump()) : undefined;
    }).catch((e) => { if (mounted.current) { setOpening(null); setError(e); } })
      .finally(() => { openBusy.current = false; if (mounted.current) setOpenLock(false); });
  }, [client]);

  const top = nav[nav.length - 1];
  const status = { message: message.text, busy: message.busy, error: message.error, scanning,
    scanDone: scanCounts.done, scanTotal: scanCounts.total, opening };
  const refresh = () => scan(false);
  const ctx = { canGoBack: nav.length > 1, client, dispatch, scanning, setStatus, setError, refreshKey, bump, openItem,
    status, refresh, lastScanAt, screen: top, sync, setSync, refreshSync, readest, setReadest, refreshReadest, pushBook, uploadBook, sendHighlights };
  // Every screen draws its own status line (browse screens above the pager); dialog screens have none (SPEC §2.13).
  const dialog = isDialogScreen(top);
  if (devKit) {
    return (
      <KindleProvider firmware={extension.firmware} presentation="unified" fontScale={1}>
        <Screen ctx={ctx} screen={{ name: 'kit' }} />
      </KindleProvider>
    );
  }
  return (
    <KindleProvider firmware={extension.firmware} presentation="unified" fontScale={1}>
      <InputBlockContext.Provider value={openLock || inputBlocked(opening)}>
      <View style={{ flex: 1, width: '100%', alignSelf: 'stretch', backgroundColor: color.paper, paddingHorizontal: region.paddingX,
        paddingTop: region.rootPaddingTop, paddingBottom: region.rootPaddingBottom }}>
        {/* Dialogs replace the page and the tab bar (SPEC §0.7); dialog screens draw their own dialog bar. */}
        {dialog || dialogNode ? null : <TabBar active={tabOf(nav)} onTab={goTab} onSettings={() => dispatch({ type: 'push', screen: { name: 'settings' } })} />}
        {/* Native widgets draw above any overlay, so the page is hidden (kept mounted) while a dialog shows. */}
        <View style={{ flex: 1, display: dialogNode ? 'none' : 'flex' }}>
          <DialogContext.Provider value={dialogApi}>
            {launching ? null : <Screen ctx={ctx} screen={top} />}
          </DialogContext.Provider>
        </View>
        {dialogNode ? <DialogLayer>{dialogNode}</DialogLayer> : null}
      </View>
      </InputBlockContext.Provider>
    </KindleProvider>
  );
}
