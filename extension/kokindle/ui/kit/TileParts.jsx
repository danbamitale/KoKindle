import { View } from 'react-native';
import { Text } from 'react-kindle';
import { border, color, size, tile, type } from '../theme.mjs';
import { isCoverPath } from '../logic.mjs';
import { CoverImage } from './Cover.jsx';
import { ProgressBar } from './ProgressBar.jsx';
import { textStyle } from './style.mjs';

// Tile host: one cell of the grid, the full measured tile height so rows never grow.
export const tileStyle = (style, height = tile.height) => [{ width: size.cover.width, height, backgroundColor: color.paper }, style];

// 6 px under the cover: the progress bar for a book in progress, an empty spacer otherwise so rows align.
// Keyed by the value: a native fill changed in place does not repaint.
export function TileBar({ meta }) {
  const bar = meta && meta.kind === 'progress';
  return (
    <View key={bar ? `bar:${meta.fraction}` : 'spacer'} style={{ height: size.progressBar.height, marginTop: tile.gap }}>
      {bar ? <ProgressBar fraction={meta.fraction} /> : null}
    </View>
  );
}

export function TileTitle({ children }) {
  return (
    <Text numberOfLines={type.tileTitle.maxLines} style={[textStyle(type.tileTitle, { bg: 'paper' }), { marginTop: tile.gap }]}>
      {children}
    </Text>
  );
}

export function TileCaption({ children, lines = 1 }) {
  if (!children) return null;
  return <Text numberOfLines={lines} style={[textStyle(type.caption, { bg: 'paper' }), { marginTop: tile.gap }]}>{children}</Text>;
}

// Bordered fill box with up to 4 covers in a 2 x 2 grid (padding 14, gap 10); empty cells stay fill.
// Cells are absolutely placed images, so a collage is one box plus one Image per cover.
export function Collage({ covers, width, height, left = 0, top = 0, bg = 'fill' }) {
  const inner = (v) => v - 2 * border.folderTile - 2 * size.collagePad;
  const cw = (inner(width) - size.collageGap) / 2;
  const ch = (inner(height) - size.collageGap) / 2;
  return (
    <View style={{ position: 'absolute', left, top, width, height, borderWidth: border.folderTile, borderColor: color.ink,
      backgroundColor: color[bg] }}>
      {covers.filter(isCoverPath).slice(0, 4).map((c, i) => (
        <CoverImage key={c} path={c} width={cw} height={ch}
          style={{ position: 'absolute', left: size.collagePad + (i % 2) * (cw + size.collageGap),
            top: size.collagePad + Math.floor(i / 2) * (ch + size.collageGap) }} />
      ))}
    </View>
  );
}
