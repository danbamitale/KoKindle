import { View } from 'react-native';
import { Pressable } from '../common.jsx';
import { color, size } from '../theme.mjs';
import { folderMeta, mosaicCovers } from '../logic.mjs';
import { Collage, TileBar, TileCaption, TileTitle, tileStyle } from './TileParts.jsx';

// SPEC §2.6: black tab 108 x 22, collage box 288 x 411 overlapping it by 3 px; no count badge, the count is the caption.
export function FolderTile({ item, onPress, onLongPress, style }) {
  const { width, height } = size.cover;
  return (
    <Pressable label={item.name} onPress={onPress} onLongPress={onLongPress} style={tileStyle(style)}>
      <View style={{ width, height }}>
        <View style={{ position: 'absolute', left: 0, top: 0, width: size.folderTab.width, height: size.folderTab.height,
          backgroundColor: color.ink }} />
        <Collage covers={mosaicCovers(item)} width={size.folderBox.width} height={size.folderBox.height} top={size.folderBox.top} />
      </View>
      <TileBar />
      <TileTitle>{item.name}</TileTitle>
      <TileCaption>{folderMeta(item)}</TileCaption>
    </Pressable>
  );
}
