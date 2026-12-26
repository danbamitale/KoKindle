import { View } from 'react-native';
import { Text } from 'react-kindle';
import { space, type } from '../theme.mjs';
import { textStyle } from './style.mjs';

// SPEC 3.17: the sign-in code, 170/600 with 14 px between characters. letterSpacing is not usable (the box is measured without it
// and clips), so each character is its own Text in a row.
export function SpacedCode({ code }) {
  const chars = String(code || '').split('');
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', height: type.readestCode.pitch }}>
      {chars.map((c, i) => (
        <View key={i} style={{ marginRight: i < chars.length - 1 ? space.codeSpacing : 0 }}>
          <Text numberOfLines={1} style={textStyle(type.readestCode, { bg: 'paper' })}>{c}</Text>
        </View>
      ))}
    </View>
  );
}
