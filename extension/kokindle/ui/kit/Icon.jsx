import { View } from 'react-native';
import { Image } from 'react-kindle';
import { useExtension } from '@kppmods/react';
import { px } from '../theme.mjs';
import { iconFile, nominalSize } from './icons.mjs';
import { tint } from './style.mjs';

// size is in style units and defaults to the icon's nominal size (the size its baked stroke is 3 px at).
// color/bg are theme token names or theme hex; bg must be the fill the icon sits on,
// since each (color, bg) pair is its own baked file (see icons.mjs).
export function Icon({ name, size = px(nominalSize(name)), color = 'ink', bg = 'paper' }) {
  const extension = useExtension();
  const f = iconFile(name, tint(color), tint(bg));
  if (!f) {
    console.warn(`kit Icon: no file for ${name} ${color} on ${bg}`);
    return <View style={{ width: size, height: size, backgroundColor: tint(bg) }} />;
  }
  // Keyed by file and invert: the native Image did not apply a changed invert mode in place.
  return <Image key={`${f.file}:${f.dark}`} source={extension.asset(f.file)} colorScheme={f.dark ? 'dark' : 'light'} resizeMode="contain"
    accessibilityLabel="" style={{ width: size, height: size }} />;
}
