import { View } from 'react-native';
import { Pressable } from '../common.jsx';
import { border, color, size, tile } from '../theme.mjs';
import { mosaicCovers } from '../logic.mjs';
import { Collage, TileBar, TileCaption, TileTitle, tileStyle } from './TileParts.jsx';

// SPEC §2.7: the folder tile without the tab; a second 3 px outline sits 13 px right and 16 px up behind a 275 x 414 collage.
// Also draws author groups in cover view. title/meta come from the screen (series and author rows differ).
export function SeriesTile({ item, title, meta, onPress, onLongPress, style }) {
  const { width, height, backLeft, frontTop } = size.seriesBox;
  return (
    <Pressable label={title} onPress={onPress} onLongPress={onLongPress} style={tileStyle(style, tile.seriesHeight)}>
      <View style={{ width: size.cover.width, height: size.cover.height }}>
        <View style={{ position: 'absolute', left: backLeft, top: 0, width, height, borderWidth: border.folderTile,
          borderColor: color.ink, backgroundColor: color.paper }} />
        <Collage covers={mosaicCovers(item)} width={width} height={height} top={frontTop} />
      </View>
      <TileBar />
      <TileTitle>{title}</TileTitle>
      <TileCaption lines={2}>{meta || ''}</TileCaption>
    </Pressable>
  );
}
