import { useColorScheme, View } from 'react-native';
import { Image, Text } from 'react-kindle';
import { border, color, px, size, type } from '../theme.mjs';
import { coverKind, stemOf } from '../logic.mjs';
import { textStyle } from './style.mjs';

const fileUri = (path) => ({ uri: 'file://' + path });

let loggedScheme;
// Device dark mode inverts the whole screen, which turns covers into negatives; the stock UI pre-inverts them
// (invertCoverInDarkMode). colorScheme="dark" asks the native image to invert, so the two cancel out.
function useDark() {
  const scheme = useColorScheme();
  if (scheme !== loggedScheme) { loggedScheme = scheme; console.warn(`kokindle colorScheme=${scheme}`); }
  return scheme === 'dark';
}

// One cover image, no wrapper. Also used for collage cells and list thumbnails.
// Keyed by path and scheme: the native Image keeps its old picture when a prop changes in place.
export function CoverImage({ path, width, height, style }) {
  const dark = useDark();
  return <Image key={`${path}:${dark}`} source={fileUri(path)} colorScheme={dark ? 'dark' : 'light'} resizeMode="cover"
    accessibilityLabel="" style={[{ width, height }, style]} />;
}

export const bookTitle = (item) => item.title || stemOf(item.name || item.filename || '');

// Text spans the full inner width: a centred child shrinks to its measured width, and the measure and the
// serif draw disagree, so a shrunk box wrapped "The Wild Robot" into "The / Wild R…" (emulator).
const centred = { alignSelf: 'stretch', textAlign: 'center' };

// SPEC §2.5 generated cover: fill, 3 px black border, serif title (6 lines at most), author under it. No icon, no caps.
function Generated({ item, width, height }) {
  return (
    <View style={{ width, height, backgroundColor: color.fill, borderWidth: border.generatedCover, borderColor: color.ink,
      borderRadius: 0, paddingHorizontal: px(26), paddingVertical: px(28), alignItems: 'center', justifyContent: 'center' }}>
      <Text numberOfLines={type.generatedCoverTitle.maxLines}
        style={[textStyle(type.generatedCoverTitle, { bg: 'fill' }), centred]}>{bookTitle(item)}</Text>
      {item.authors ? (
        <Text numberOfLines={1} style={[textStyle(type.coverAuthor, { bg: 'fill' }), centred, { marginTop: px(10) }]}>{item.authors}</Text>
      ) : null}
    </View>
  );
}

// A book's cover at tile size: the image alone, or the generated one.
export function Cover({ item, width = size.cover.width, height = size.cover.height }) {
  return coverKind(item) === 'image'
    ? <CoverImage path={item.cover.trim()} width={width} height={height} />
    : <Generated item={item} width={width} height={height} />;
}

// List thumbnail: the image, or a flat fill box.
export function Thumb({ item, width = size.listThumb.width, height = size.listThumb.height }) {
  if (coverKind(item) === 'image') return <CoverImage path={item.cover.trim()} width={width} height={height} />;
  return <View style={{ width, height, backgroundColor: color.fill }} />;
}
