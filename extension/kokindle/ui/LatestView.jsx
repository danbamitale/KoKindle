import { latestBooks } from '../data/sql.mjs';
import { Collection, useScreenPrefs } from './Collection.jsx';

// The newest arrivals. No sort and no search: the order is the point of the tab.
export function LatestList({ ctx }) {
  const prefs = useScreenPrefs('latest');
  return (
    <Collection ctx={ctx} prefs={prefs} memoryKey="latest"
      build={(sort, limit, offset) => latestBooks({ limit, offset })}
      onPress={ctx.openItem}
      onLongPress={(item) => ctx.dispatch({ type: 'push', screen: { name: 'actions', item } })}
      emptyText="Books you add appear here."
      header={{ title: 'Latest' }}
      summary={(total, rows, indexed) => indexed} />
  );
}
