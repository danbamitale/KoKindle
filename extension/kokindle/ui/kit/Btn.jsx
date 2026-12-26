import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { border, color, size, space, type } from '../theme.mjs';
import { Icon } from './Icon.jsx';
import { atLeastTouch, textStyle } from './style.mjs';

// Quiet buttons (SPEC §0.2, §2.4). 'text' (default): no border or fill, 112 tap height, 32/400.
// 'primary': black fill, white 34/500, the one per screen. Disabled (either): no fill, text in color.disabled.
// selected (text only): 32/600 with a 6 px black underline, 100 tall. A disabled button keeps its handlers (Pressable
// checks `disabled` when they fire), and the look is on the face, remounted by faceKey.
// icon / iconRight: kit icon names drawn before / after the label in the label's colour.
export function Btn({ variant = 'text', disabled, selected, width, onPress, onLongPress, label, children, icon, iconRight, iconSize }) {
  const primary = variant === 'primary';
  const filled = primary && !disabled;
  const fill = filled ? 'ink' : 'paper';
  const text = typeof children === 'string' ? children : label;
  const ink = filled ? 'onInk' : disabled ? 'disabled' : 'ink';
  const token = primary ? type.button : selected ? type.textButtonCurrent : type.textButton;
  const glyph = (name, side) => (
    <View style={{ [side]: space.iconGap }}>
      <Icon name={name} size={iconSize} color={ink} bg={fill} />
    </View>
  );
  const marked = selected && !primary;
  return (
    <Pressable label={label || text} disabled={disabled} onPress={onPress} onLongPress={onLongPress}
      style={{ width: width && atLeastTouch(width), minWidth: size.tap, height: size.textButton, backgroundColor: color.paper }}
      faceKey={`${variant}:${fill}:${Boolean(disabled)}:${Boolean(marked)}`}
      face={{ backgroundColor: color[fill], paddingHorizontal: primary ? space.primaryPadX : space.textButtonPadX,
        flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
        ...(marked ? { flex: 0, height: size.selectedIconButtonHeight, marginTop: (size.textButton - size.selectedIconButtonHeight) / 2,
          borderBottomWidth: border.selectedUnderline, borderColor: disabled ? color.disabled : color.ink } : null) }}>
      {icon ? glyph(icon, 'marginRight') : null}
      <Text numberOfLines={1} style={textStyle(token, { color: ink, bg: fill })}>{text}</Text>
      {iconRight ? glyph(iconRight, 'marginLeft') : null}
    </Pressable>
  );
}
