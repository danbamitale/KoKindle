import { createContext, useCallback, useContext, useEffect, useReducer, useRef, useState } from 'react';
import { View } from 'react-native';
import { ScrollView } from 'react-kindle';
import { color } from './theme.mjs';
import { createPageCache, neighbourPages, pageInfo, pagingInit, pagingReducer, pressAllowed, swipeVelocity } from './logic.mjs';

// True while a book opens (Opening/Preparing): every Pressable then ignores presses (SPEC §2.10).
export const InputBlockContext = createContext(false);

// Raw stock host so tiles can hold images; Button only accepts a text label.
const NativeButton = 'KPPUnifiedButton';

// The native host is never remounted and its props never change with state: keyed remounts and handlers added
// or removed after a tap misrouted later taps to other buttons and crashed KPPMainApp on the emulator.
// So handlers are always attached and check `disabled` when they fire, and state that changes the look goes on
// `face`: an inner View (border, fill, layout) remounted by `faceKey`, since a host's own fill does not repaint.
export function Pressable({ onPress, onLongPress, label, style, face, faceKey, disabled, children }) {
  const blocked = useContext(InputBlockContext);
  const latest = useRef({});
  latest.current = { onPress, onLongPress, disabled, blocked };
  const [handlers] = useState(() => {
    let longHandled = false;
    return {
      onPressIn: () => { longHandled = false; },
      onLongPress: () => {
        if (!pressAllowed(latest.current)) return;
        longHandled = true;
        latest.current.onLongPress?.();
      },
      onClicked: () => {
        if (!longHandled && pressAllowed(latest.current)) latest.current.onPress?.();
        longHandled = false;
      },
    };
  });
  return (
    <NativeButton accessibilityRole="button" accessibilityLabel={label} type={0} active={false} style={style} {...handlers}>
      {face ? <View key={faceKey} style={[{ flex: 1, alignSelf: 'stretch' }, face]}>{children}</View> : children}
    </NativeButton>
  );
}

export function useMounted() {
  const mounted = useRef(true);
  useEffect(() => () => { mounted.current = false; }, []);
  return mounted;
}

// tag: a ref whose current value is stored with each measure (the swipe hint's drawn state when the box was laid out), so
// a render sees which layout the box belongs to.
export function useMeasure(tag) {
  const [box, setBox] = useState({ width: 0, height: 0, tag: undefined });
  const onLayout = useCallback((e) => {
    const { width, height } = e.nativeEvent.layout;
    const t = tag ? tag.current : undefined;
    setBox((b) => (Math.abs(b.width - width) < 1 && Math.abs(b.height - height) < 1 && b.tag === t ? b : { width, height, tag: t }));
  }, []);
  return [onLayout, box];
}

// Rows for a suggestion list: runs `build(text)` once typing pauses; only the latest answer is kept. Off: no rows.
// A failed query clears the rows (no stale matches) and goes to onError.
export function useSuggest(client, build, text, on, onError, delay = 350) {
  const mounted = useMounted();
  const [rows, setRows] = useState([]);
  const seq = useRef(0);
  useEffect(() => {
    const mine = ++seq.current;
    if (!on) { setRows([]); return undefined; }
    const timer = setTimeout(() => {
      client.query(build(text)).then(
        (r) => { if (mounted.current && mine === seq.current) setRows(r); },
        (e) => { if (mounted.current && mine === seq.current) { setRows([]); onError?.(e); } });
    }, delay);
    return () => clearTimeout(timer);
  }, [text, on]);
  return rows;
}

// Loads one page of rows; `build(limit, offset)` returns SQL, rows carry `total`.
// deps refetch the current page; resetDeps (e.g. sort) also return to page 0. Not on mount, so initialPage holds.
// Only the latest request's answer is applied, so fast taps or a sort change cannot show stale rows.
// Each sqlite3 exec costs ~0.7 s, so once a page loads the pages either side are prefetched: Next/Prev show
// cached rows at once and the page is refetched in the background (a changed answer re-renders it).
// deps and resetDeps (refreshKey among them) clear the cache.
// plan: pages of unequal length ([{offset, count}], logic planPages) instead of `size` rows a page, e.g. headers taking row
// slots; the page count comes from the plan, and a new plan (its `key`) clears the cache like any dep.
export function usePaged({ client, build, size, deps, resetDeps = [], onError, ready = true, initialPage = 0, onPage, plan }) {
  const [st, send] = useReducer(pagingReducer, initialPage, pagingInit);
  const seq = useRef(0);
  const first = useRef(true);
  const [cache] = useState(createPageCache);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    send({ type: 'reset' });
  }, resetDeps);
  useEffect(() => { onPage?.(st.page); }, [st.page]);
  // Declared before the fetch, so a bump clears the cache before the refetch runs.
  const planKey = plan ? JSON.stringify(plan.map((p) => [p.offset, p.count])) : '';
  useEffect(() => { cache.clear(); }, [...deps, ...resetDeps, size, planKey]);
  const span = (p) => {
    if (!plan) return [size, p * size];
    const at = plan[Math.min(p, plan.length - 1)];
    return [at.count, at.offset];
  };
  useEffect(() => {
    if (!build || !ready) return;
    const id = ++seq.current;
    const at = cache.epoch();
    const sqlOf = (p) => build(...span(p));
    const sql = sqlOf(st.page);
    client.query(sql).then(
      (rows) => {
        if (id !== seq.current) return;
        cache.put(sql, rows, at);
        send({ type: 'loaded', rows });
        const near = plan ? neighbourPages(st.page, plan.length, 1) : rows.length ? neighbourPages(st.page, rows[0].total, size) : [];
        cache.keep([sql, ...near.map(sqlOf)]);
        for (const p of near) {
          const s = sqlOf(p);
          if (!cache.get(s)) client.query(s).then((r) => cache.put(s, r, at), () => {});
        }
      },
      (e) => { if (id === seq.current) { send({ type: 'failed', error: e }); onError(e); } });
  }, [...deps, ...resetDeps, st.page, size, build ? 1 : 0, ready, planKey]);
  useEffect(() => () => { seq.current = -1; }, []);
  return {
    rows: st.rows, loading: st.loading, error: st.error,
    info: plan ? pageInfo(plan.length, st.shownPage, 1) : pageInfo(st.total, st.shownPage, size),
    setPage: (page) => send({ type: 'go', page, rows: build && ready ? cache.get(build(...span(page))) : undefined }),
  };
}

// App-level dialog: the stock Dialog cannot hold inputs, and inline inputs near the bottom sit under the keyboard.
// The node draws its own bar (Search form, Go to page); the layer is a plain full-size box.
export const DialogContext = createContext({ show: () => {}, hide: () => {} });

export function DialogLayer({ children }) {
  return <View style={{ flex: 1, alignSelf: 'stretch' }}>{children}</View>;
}

export function errorText(e) {
  if (e?.code === 'no-index') return 'Indexing your library for the first time…';
  if (e?.code === 'busy') return 'Busy indexing, try again shortly';
  return String(e?.message || e);
}

// A second swipe event this soon after one is the same gesture.
const SWIPE_GAP_MS = 300;

// Page area whose measured size cannot depend on its contents: an empty absolute layer is measured,
// and overflow is clipped. Measuring the content itself fed back into the page size and flickered.
// onVelocity(vx): makes the area a swipe surface (S6): a controlled horizontal ScrollView, the measured `box` its size and its
// content's, never scrolls but reports velocity.x at momentum begin (> 0 is Next). Ignored while a book opens.
export function PageArea({ onLayout, children, style, box, onVelocity }) {
  const blocked = useContext(InputBlockContext);
  const latest = useRef({});
  latest.current = { onVelocity, blocked };
  const [onBegin] = useState(() => {
    let last = 0;
    return (e) => {
      const { onVelocity: on, blocked: stop } = latest.current;
      const now = Date.now();
      if (!on || stop || now - last < SWIPE_GAP_MS) return;
      last = now;
      on(swipeVelocity(e));
    };
  });
  const size = box ? { width: box.width, height: box.height, backgroundColor: color.paper } : null;
  return (
    <View style={[{ flex: 1, alignSelf: 'stretch', overflow: 'hidden' }, style]}>
      <View pointerEvents="none" onLayout={onLayout}
        style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 }} />
      {onVelocity && size ? (
        <ScrollView mode="controlled" horizontal style={size} contentContainerStyle={size} onMomentumScrollBegin={onBegin}>
          {children}
        </ScrollView>
      ) : children}
    </View>
  );
}
