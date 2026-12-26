import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { border, color, size, space, type } from '../theme.mjs';
import { textStyle } from './style.mjs';

// SPEC §3.7 A–Z rail, as two-letter cells (A–B … Y–Z) so each is a 112 px target: 3 px rule on its left, cells fill the
// height. cells come from logic railCells(); a cell without authors is disabled (grey) and does nothing; the cell of the
// page's first letter is 600 with a 6 px underline (a filled View under the label: a border on a content-sized View did not draw). Every cell is one stable host; the look is on the face.
export function Rail({ cells, onJump }) {
  return (
    <View style={{ width: size.rail + border.rule, marginLeft: space.railGap, alignSelf: 'stretch', borderLeftWidth: border.rule, borderColor: color.rule }}>
      {cells.map((c) => (
        <Pressable key={c.label} label={`Jump to ${c.label}`} disabled={c.disabled} onPress={() => onJump(c.page)}
          style={{ flex: 1, minHeight: size.tap, width: size.rail, backgroundColor: color.paper }}
          faceKey={`${c.disabled}:${c.current}`} face={{ backgroundColor: color.paper, alignItems: 'center', justifyContent: 'center' }}>
          <View style={{ backgroundColor: color.paper }}>
            <Text numberOfLines={1} style={textStyle(c.current ? type.railCurrent : type.railLetter, { color: c.disabled ? 'disabled' : 'ink', bg: 'paper' })}>
              {c.label}
            </Text>
            {c.current ? <View style={{ height: border.selectedUnderline, marginTop: space.underlineGap, backgroundColor: color.ink }} /> : null}
          </View>
        </Pressable>
      ))}
    </View>
  );
}
