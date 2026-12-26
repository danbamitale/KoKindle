import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { color, size, space, type } from '../theme.mjs';
import { highlight } from '../logic.mjs';
import { Icon } from './Icon.jsx';
import { RowRule } from './RowParts.jsx';
import { textStyle } from './style.mjs';

// SPEC §2.12 suggestion: 112 tall on paper, 3 px rule below; icon, the text with the typed part at 600, trailing meta.
// A row with `label` is the `New <thing> "<typed>"` row: plus icon, plain text. The segments are separate Texts (each
// paints its own fill), so a long name is clipped, not wrapped.
export function SuggestionRow({ icon, text, query, label, meta, onPress }) {
  return (
    <Pressable label={label || text} onPress={onPress} style={{ height: size.suggestionRow, alignSelf: 'stretch', backgroundColor: color.paper }}
      face={{ flexDirection: 'row', alignItems: 'center', paddingHorizontal: space.suggestionPad, backgroundColor: color.paper }}>
      <Icon name={label ? 'plus' : icon} />
      <View style={{ flex: 1, flexDirection: 'row', marginLeft: space.suggestionGap, overflow: 'hidden' }}>
        {label
          ? <Text numberOfLines={1} style={textStyle(type.suggestion, { bg: 'paper' })}>{label}</Text>
          : highlight(text, query).map((s, i) => (
            <Text key={i} numberOfLines={1} style={textStyle(s.b ? type.suggestionMatch : type.suggestion, { bg: 'paper' })}>{s.t}</Text>
          ))}
      </View>
      {meta ? <Text numberOfLines={1} style={[textStyle(type.meta, { bg: 'paper' }), { marginLeft: space.suggestionGap }]}>{meta}</Text> : null}
      <RowRule />
    </Pressable>
  );
}
