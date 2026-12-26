import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { border, color, size, space, type } from '../theme.mjs';
import { Icon } from './Icon.jsx';
import { textStyle } from './style.mjs';

// SPEC §3.13 author chip: 112 tall, 3 px black border; order number, name 34/400, and a remove button. The chip is a
// plain View; only the remove button is tappable.
export function Chip({ index, name, onRemove }) {
  return (
    <View style={{ height: size.chip, flexDirection: 'row', alignItems: 'center', backgroundColor: color.paper, marginRight: space.chipGap,
      marginBottom: space.chipGap }}>
      <Text numberOfLines={1} style={[textStyle(type.chipIndex, { bg: 'paper' }), { marginLeft: space.chipPadLeft, marginRight: space.chipIndexGap }]}>{index}</Text>
      <Text numberOfLines={1} style={[textStyle(type.chipName, { bg: 'paper' }), { marginRight: space.chipNameGap }]}>{name}</Text>
      <Pressable label={`Remove ${name}`} onPress={onRemove} style={{ width: size.chipRemove, height: size.chip, backgroundColor: color.paper }}
        face={{ backgroundColor: color.paper, alignItems: 'center', justifyContent: 'center' }}>
        <Icon name="close" />
      </Pressable>
      {/* The border is drawn over the content, so the remove button keeps the full 112 x 112 under it. */}
      <View pointerEvents="none" style={{ position: 'absolute', left: 0, top: 0, right: 0, bottom: 0, borderWidth: border.minimum, borderColor: color.ink }} />
    </View>
  );
}
