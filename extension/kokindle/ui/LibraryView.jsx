import { libraryBooks } from '../data/sql.mjs';
import { Collection, useScreenPrefs } from './Collection.jsx';
import { useScopeSearch } from './SearchView.jsx';
import { bookPlace, plural } from './logic.mjs';

// Every book in one flat list, Kindle Store items included.
export function LibraryList({ ctx }) {
  const prefs = useScreenPrefs('library', 'list');
  const search = useScopeSearch(ctx, 'library', undefined, prefs.view, prefs.sort);
  return (
    <Collection ctx={ctx} prefs={prefs} memoryKey="library" secondary={bookPlace}
      build={(sort, limit, offset) => libraryBooks({ sort, limit, offset })}
      onPress={ctx.openItem}
      onLongPress={(item) => ctx.dispatch({ type: 'push', screen: { name: 'actions', item } })}
      emptyText="No books yet."
      header={{ title: 'Library', count: (n) => plural(n, 'book'), onSearch: search }}
      summary={(total, rows, indexed) => indexed} />
  );
}
