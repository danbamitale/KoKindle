import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { color, size, space, type } from '../theme.mjs';
import { Icon } from './Icon.jsx';
import { Gap, RowRule } from './RowParts.jsx';
import { textStyle } from './style.mjs';

// SPEC §3.9 action row: 130 tall, rule below; icon | label 38/500 over the current value (28) | chevron. A disabled row
// keeps its handlers (Pressable checks) and greys its text and icons on a remounted face.
// menu: the Settings menu row (SPEC 3.21), 140 tall with the title at 34/500.
export function ActionRow({ icon, label, value, disabled, menu, onPress }) {
  const ink = disabled ? 'disabled' : 'ink';
  return (
    <Pressable label={label} disabled={disabled} onPress={onPress}
      style={{ height: menu ? size.listRow : size.actionRow, alignSelf: 'stretch', backgroundColor: color.paper }}
      faceKey={String(Boolean(disabled))}
      face={{ flexDirection: 'row', alignItems: 'center', backgroundColor: color.paper }}>
      <View style={{ width: size.icon + space.iconGap, alignItems: 'center' }}><Icon name={icon} color={ink} /></View>
      <Gap />
      <View style={{ flex: 1 }}>
        <Text numberOfLines={1} style={textStyle(menu ? type.rowTitle : type.actionLabel, { color: ink, bg: 'paper' })}>{label}</Text>
        {value ? <Text numberOfLines={1} style={textStyle(type.meta, { color: disabled ? 'disabled' : undefined, bg: 'paper' })}>{value}</Text> : null}
      </View>
      <Gap />
      <Icon name="chevronRight" size={size.rowChevron} color={ink} />
      <RowRule />
    </Pressable>
  );
}
