import { View } from 'react-native';
import { Pressable } from '../common.jsx';
import { color, size, type } from '../theme.mjs';
import { isCoverPath } from '../logic.mjs';
import { CoverImage } from './Cover.jsx';
import { Icon } from './Icon.jsx';
import { Gap, RowRule, RowText, rowStyle } from './RowParts.jsx';

// SPEC §2.8 author row: one thumbnail (the first cover, flat fill without one), name 36/500, subtitle, chevron.
// Also draws series rows in list view. covers: paths, the first is used.
export function AuthorRow({ title, subtitle, covers = [], height = size.authorRow, onPress, onLongPress }) {
  const { width, height: th } = size.listThumb;
  return (
    <Pressable label={title} onPress={onPress} onLongPress={onLongPress} style={rowStyle(height)}>
      {isCoverPath(covers[0])
        ? <CoverImage path={covers[0]} width={width} height={th} />
        : <View style={{ width, height: th, backgroundColor: color.fill }} />}
      <Gap />
      <RowText title={title} subtitle={subtitle} titleType={type.authorRowTitle} />
      <Gap />
      <Icon name="chevronRight" size={size.rowChevron} />
      <RowRule />
    </Pressable>
  );
}
