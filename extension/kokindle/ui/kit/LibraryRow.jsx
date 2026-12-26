import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { color, size, space, type } from '../theme.mjs';
import { Icon } from './Icon.jsx';
import { RowRule } from './RowParts.jsx';
import { textStyle } from './style.mjs';

// SPEC 3.20: a Readest library row, 140 tall, rule below. Title 34/500 over an optional caption (author, or Downloading...), then a
// 112 x 112 button: + (kind 'need', label Download <title>) or a check (kind 'have', label Open <title>); 'busy' draws no glyph.
// Row and button both call onPress. They are siblings, not nested (a native button inside a native button misroutes taps).
// The button stays mounted with stable handlers; its look is on the face, remounted by kind. blocked greys the + while another
// book downloads.
export function LibraryRow({ title, caption, action, blocked, onPress }) {
  const off = action.kind === 'busy' || (action.kind === 'need' && blocked);
  return (
    <View style={{ height: size.listRow, alignSelf: 'stretch', flexDirection: 'row', alignItems: 'center', backgroundColor: color.paper }}>
      <Pressable label={title} onPress={onPress} style={{ flex: 1, height: size.listRow, backgroundColor: color.paper }}
        faceKey={action.kind} face={{ justifyContent: 'center', backgroundColor: color.paper }}>
        <Text numberOfLines={1} style={textStyle(type.rowTitle, { bg: 'paper' })}>{title}</Text>
        {caption ? <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{caption}</Text> : null}
      </Pressable>
      <View style={{ marginLeft: space.headerGap, marginRight: -space.backShift }}>
        <Pressable label={action.label || title} disabled={off} onPress={onPress} style={{ width: size.iconButton, height: size.iconButton, backgroundColor: color.paper }}
          faceKey={`${action.kind}:${Boolean(off)}`} face={{ alignItems: 'center', justifyContent: 'center', backgroundColor: color.paper }}>
          {action.kind === 'busy' ? null : <Icon name={action.kind === 'have' ? 'check' : 'plus'} color={off ? 'disabled' : 'ink'} bg="paper" />}
        </Pressable>
      </View>
      <RowRule />
    </View>
  );
}
