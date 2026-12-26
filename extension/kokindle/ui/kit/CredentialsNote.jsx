import { View } from 'react-native';
import { Text } from 'react-kindle';
import { border, color, space, type } from '../theme.mjs';
import { textStyle } from './style.mjs';

export const CREDENTIALS_NOTE = "Credentials are stored on the Kindle's storage, readable over USB.";

// SPEC 2.18: pinned to the bottom of the page under a 3 px rule; only where credentials are entered or managed.
export function CredentialsNote() {
  return (
    <View style={{ alignSelf: 'stretch', borderTopWidth: border.rule, borderColor: color.rule, paddingTop: space.noteTop, paddingBottom: space.bottomPad }}>
      <Text numberOfLines={2} style={textStyle(type.meta, { bg: 'paper' })}>{CREDENTIALS_NOTE}</Text>
    </View>
  );
}
