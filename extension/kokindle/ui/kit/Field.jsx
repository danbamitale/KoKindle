import { View } from 'react-native';
import { Text, TextInput } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { border, color, size, space, type } from '../theme.mjs';
import { Icon } from './Icon.jsx';
import { textStyle } from './style.mjs';

// SPEC §2.12: label above, then a 120 tall box (4 px black border, white fill, 38/400 text, 32 left padding), a clear
// button at the right (112 wide) and, for Rename, a read-only extension box (170 wide, fill). The inner box is 112 tall,
// so the clear button keeps its 112 tap height. Borders go on the box View: TextInput ignores its own.
export function Field({ label, value, onChangeText, ext }) {
  const inner = size.field - 2 * border.field;
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <Text numberOfLines={1} style={textStyle(type.fieldLabel, { bg: 'paper' })}>{label}</Text>
      <View style={{ height: size.field, marginTop: space.fieldLabelGap, flexDirection: 'row', alignItems: 'center', alignSelf: 'stretch',
        borderWidth: border.field, borderColor: color.ink, backgroundColor: color.input }}>
        <View style={{ flex: 1, paddingLeft: space.fieldPad, height: inner, justifyContent: 'center', backgroundColor: color.input }}>
          <TextInput accessibilityLabel={label} value={value} onChangeText={onChangeText}
            style={{ width: '100%', height: inner, fontSize: type.input.fontSize, fontFamily: type.input.fontFamily }} />
        </View>
        {/* One host, always mounted; handlers are stable and the look is on the face, so an empty field draws no icon and a tap does nothing. */}
        <Pressable label="Clear" disabled={!value} onPress={() => onChangeText('')} style={{ width: size.fieldClear, height: inner, backgroundColor: color.input }}
          faceKey={String(Boolean(value))} face={{ backgroundColor: color.input, alignItems: 'center', justifyContent: 'center' }}>
          {value ? <Icon name="close" color="ink" bg="input" /> : null}
        </Pressable>
        {ext ? (
          <View accessibilityLabel="Extension, can't be changed" style={{ width: size.extensionBox, height: inner, backgroundColor: color.fill,
            alignItems: 'center', justifyContent: 'center' }}>
            <Text numberOfLines={1} style={textStyle(type.input, { color: 'textSecondary', bg: 'fill' })}>{ext}</Text>
          </View>
        ) : null}
      </View>
    </View>
  );
}

// A line under a field. error replaces the hint: 28/600 beside a warning icon (SPEC §3.11). Keyed so the fill repaints.
export function Hint({ children, error }) {
  if (!children) return null;
  return (
    <View key={error ? 'error' : 'hint'} style={{ marginTop: space.hintTop, flexDirection: 'row', alignItems: 'center', alignSelf: 'stretch' }}>
      {error ? <View style={{ marginRight: space.iconGap }}><Icon name="warning" /></View> : null}
      <View style={{ flex: 1 }}>
        <Text numberOfLines={2} style={textStyle(error ? type.metaStrong : type.meta, { color: error ? 'ink' : undefined, bg: 'paper' })}>{children}</Text>
      </View>
    </View>
  );
}
