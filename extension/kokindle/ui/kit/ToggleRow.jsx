import { View } from 'react-native';
import { Text } from 'react-kindle';
import { color, size, space, type } from '../theme.mjs';
import { RowRule } from './RowParts.jsx';
import { Btn } from './Btn.jsx';
import { textStyle } from './style.mjs';

// SPEC 2.16: min height 140, 3 px rule below. Label 34/500 (wraps) with an optional caption 28 under it; then On | Off, 112 x 112
// text buttons. Exactly one is selected (`on`); pressing the selected one does nothing, the other calls onChange(next).
// disabled greys the label and both buttons and keeps their handlers (Btn); the label is keyed so the native text remounts. The accessibility label of each button names the row.
export function ToggleRow({ label, caption, on, disabled, onChange }) {
  return (
    <View style={{ alignSelf: 'stretch', minHeight: size.toggleRow, flexDirection: 'row', alignItems: 'center', backgroundColor: color.paper }}>
      <View key={String(Boolean(disabled))} style={{ flex: 1, paddingVertical: space.toggleLabelPad, marginRight: space.toggleGap }}>
        <Text style={textStyle(type.rowTitle, { color: disabled ? 'disabled' : 'ink', bg: 'paper' })}>{label}</Text>
        {caption ? <Text style={textStyle(type.meta, { bg: 'paper' })}>{caption}</Text> : null}
      </View>
      <Btn width={size.tap} label={`${label}: On`} selected={on} disabled={disabled} onPress={() => { if (!on) onChange(true); }}>On</Btn>
      <Btn width={size.tap} label={`${label}: Off`} selected={!on} disabled={disabled} onPress={() => { if (on) onChange(false); }}>Off</Btn>
      <RowRule />
    </View>
  );
}
