import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { size, type } from '../theme.mjs';
import { rowCaption, tileMeta } from '../logic.mjs';
import { Thumb, bookTitle } from './Cover.jsx';
import { Gap, RowCaption, RowRule, RowText, rowStyle } from './RowParts.jsx';
import { textStyle } from './style.mjs';

// SPEC §2.8 book row, 140 tall: thumbnail 84 x 116 (flat fill without a cover), title and subtitle, trailing caption.
// subtitle defaults to the authors. badge: series number text (`#2.5`) in a leading 84 px column, or '' for a blank
// column (author detail list); undefined draws no column.
export function BookRow({ item, meta = tileMeta(item), subtitle = item.authors, badge, height = size.listRow, onPress, onLongPress }) {
  const title = bookTitle(item);
  return (
    <Pressable label={title} onPress={onPress} onLongPress={onLongPress} style={rowStyle(height)}>
      {badge === undefined ? null : (
        <View style={{ width: size.numberColumn, marginRight: size.rowGap }}>
          {badge ? <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{badge}</Text> : null}
        </View>
      )}
      <Thumb item={item} />
      <Gap />
      <RowText title={title} subtitle={subtitle} />
      <Gap />
      <RowCaption>{rowCaption(item, meta)}</RowCaption>
      <RowRule />
    </Pressable>
  );
}
