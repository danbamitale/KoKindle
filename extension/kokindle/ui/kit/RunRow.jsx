import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { color, size, space, type } from '../theme.mjs';
import { Gap, RowRule } from './RowParts.jsx';
import { textStyle } from './style.mjs';

// SPEC 2.17: a full-width row that runs an action (no chevron): label 34/500 left, the result 28 right, 140 tall, rule below.
// Disabled: the label is grey and a press does nothing (Pressable checks); the look is on the face, remounted by faceKey.
export function RunRow({ label, result, disabled, onPress }) {
  const ink = disabled ? 'disabled' : 'ink';
  return (
    <Pressable label={label} disabled={disabled} onPress={onPress} style={{ height: size.toggleRow, alignSelf: 'stretch', backgroundColor: color.paper }}
      faceKey={String(Boolean(disabled))} face={{ flexDirection: 'row', alignItems: 'center', backgroundColor: color.paper }}>
      <Text numberOfLines={1} style={textStyle(type.rowTitle, { color: ink, bg: 'paper' })}>{label}</Text>
      <Gap />
      <View style={{ flex: 1, alignItems: 'flex-end', marginLeft: space.toggleGap }}>
        {result ? <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{result}</Text> : null}
      </View>
      <RowRule />
    </Pressable>
  );
}
