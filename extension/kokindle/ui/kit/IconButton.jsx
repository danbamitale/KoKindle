import { Pressable } from '../common.jsx';
import { border, color, size as sizes } from '../theme.mjs';
import { atLeastTouch } from './style.mjs';
import { Icon } from './Icon.jsx';

// Borderless icon with a 112 px tap area; label is the accessibility name. selected: 6 px black underline, 100 tall
// (the view toggle). iconSize defaults to the icon's nominal size.
export function IconButton({ icon, label, onPress, onLongPress, disabled, selected, size: asked = sizes.iconButton, iconSize }) {
  const size = atLeastTouch(asked);
  const mark = selected && !disabled;
  return (
    <Pressable label={label} disabled={disabled} onPress={onPress} onLongPress={onLongPress}
      style={{ width: size, height: size, backgroundColor: color.paper }} faceKey={`${Boolean(disabled)}:${Boolean(mark)}`}
      face={{ backgroundColor: color.paper, alignItems: 'center', justifyContent: 'center',
        ...(mark ? { flex: 0, height: sizes.selectedIconButtonHeight, marginTop: (size - sizes.selectedIconButtonHeight) / 2,
          borderBottomWidth: border.selectedUnderline, borderColor: color.ink } : null) }}>
      <Icon name={icon} size={iconSize} color={disabled ? 'disabled' : 'ink'} bg="paper" />
    </Pressable>
  );
}
