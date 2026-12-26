import { View } from 'react-native';
import { Pressable } from '../common.jsx';
import { size, type } from '../theme.mjs';
import { Icon } from './Icon.jsx';
import { Gap, RowCaption, RowRule, RowText, rowStyle } from './RowParts.jsx';

// SPEC §2.8 folder row: a folder icon where the thumbnail goes, name over "Folder", trailing count (`14 books`).
// meta: count text or none; chevron: a trailing chevron (move picker rows, with titleType authorRowTitle and height moveRow).
export function FolderRow({ item, meta, subtitle = 'Folder', chevron, height = size.listRow, titleType = type.rowTitle, onPress, onLongPress }) {
  const { width, height: th } = size.listThumb;
  return (
    <Pressable label={item.name} onPress={onPress} onLongPress={onLongPress} style={rowStyle(height)}>
      <View style={{ width, height: th, alignItems: 'center', justifyContent: 'center' }}>
        <Icon name="folder" />
      </View>
      <Gap />
      <RowText title={item.name} subtitle={subtitle} titleType={titleType} />
      <Gap />
      <RowCaption>{meta}</RowCaption>
      {chevron ? (
        <>
          {meta ? <Gap /> : null}
          <Icon name="chevronRight" size={size.rowChevron} />
        </>
      ) : null}
      <RowRule />
    </Pressable>
  );
}
