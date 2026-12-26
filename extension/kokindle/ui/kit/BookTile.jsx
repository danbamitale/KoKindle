import { Pressable } from '../common.jsx';
import { tileCaption, tileMeta } from '../logic.mjs';
import { Cover, bookTitle } from './Cover.jsx';
import { TileBar, TileCaption, TileTitle, tileStyle } from './TileParts.jsx';

// SPEC §2.5. meta: tileMeta() (defaults to the item's own); number: series number text (`#2.5`) or null,
// which the caption prefixes (`#2.5 · New`).
export function BookTile({ item, meta = tileMeta(item), number, onPress, onLongPress, style }) {
  const title = bookTitle(item);
  return (
    <Pressable label={title} onPress={onPress} onLongPress={onLongPress} style={tileStyle(style)}>
      <Cover item={item} />
      <TileBar meta={meta} />
      <TileTitle>{title}</TileTitle>
      <TileCaption>{tileCaption(meta, number)}</TileCaption>
    </Pressable>
  );
}
