import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { size, type } from '../theme.mjs';
import { dirLine, highlight, rowCaption, searchSubtitle, tileMeta } from '../logic.mjs';
import { Thumb, bookTitle } from './Cover.jsx';
import { Gap, RowCaption, RowRule, rowStyle } from './RowParts.jsx';
import { textStyle } from './style.mjs';

// A line whose matched part is 600. Segments are separate Texts (each paints its own fill), so a long line is clipped, not wrapped.
function Matched({ text, query, plain = type.meta, match = type.metaStrong }) {
  return (
    <View style={{ flexDirection: 'row', overflow: 'hidden' }}>
      {highlight(text, query).map((s, i) => (
        <Text key={i} numberOfLines={1} style={textStyle(s.b ? match : plain, { bg: 'paper' })}>{s.t}</Text>
      ))}
    </View>
  );
}

// SPEC §3.4 / §2.8: 156 tall; thumbnail, title (34/500), `Authors · Series #n` and the folder path (28, the match at 600), caption.
// The title draws at 400 and its match at 600 (Medium), so a title match shows.
export function SearchRow({ item, query, onPress, onLongPress, height = size.searchRow }) {
  const title = bookTitle(item);
  return (
    <Pressable label={title} onPress={onPress} onLongPress={onLongPress} style={rowStyle(height)}>
      <Thumb item={item} />
      <Gap />
      <View style={{ flex: 1 }}>
        <Matched text={title} query={query} plain={type.searchTitle} match={type.searchTitleMatch} />
        <Matched text={searchSubtitle(item) || ' '} query={query} />
        <Matched text={dirLine(item.dir)} query={query} />
      </View>
      <Gap />
      <RowCaption>{rowCaption(item, tileMeta(item))}</RowCaption>
      <RowRule />
    </Pressable>
  );
}
