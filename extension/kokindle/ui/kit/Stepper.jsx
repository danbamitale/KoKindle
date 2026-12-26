import { View } from 'react-native';
import { TextInput } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { border, color, px, size, space, type } from '../theme.mjs';
import { stepperPad } from '../logic.mjs';
import { Icon } from './Icon.jsx';

// 112 px square with a 3 px border (SPEC §3.12). Disabled: grey border and icon; the host keeps its handlers.
function StepButton({ icon, label, disabled, onPress }) {
  return (
    <Pressable label={label} disabled={disabled} onPress={onPress} style={{ width: size.tap, height: size.tap, backgroundColor: color.paper }}
      faceKey={String(Boolean(disabled))}
      face={{ backgroundColor: color.paper, alignItems: 'center', justifyContent: 'center', borderWidth: border.stepperButton,
        borderColor: disabled ? color.disabled : color.ink }}>
      <Icon name={icon} color={disabled ? 'disabled' : 'ink'} />
    </Pressable>
  );
}

// `−` | value (200 wide, 44/500, 4 px border; free text, so 2.5 can be typed) | `+`. The border is on the box View: TextInput ignores
// its own. The input ignores textAlign, so a wrapping View centres the text with left padding.
export function Stepper({ value, onChangeText, onStep, canDecrease }) {
  const inner = size.tap - 2 * border.field;
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center' }}>
      <StepButton icon="minus" label="Decrease number" disabled={!canDecrease} onPress={() => onStep(-1)} />
      <View style={{ width: size.stepperValue, height: size.tap, marginHorizontal: space.stepperGap, borderWidth: border.field, borderColor: color.ink,
        backgroundColor: color.input, justifyContent: 'center' }}>
        <View style={{ flex: 1, paddingLeft: px(stepperPad(value)), backgroundColor: color.input, justifyContent: 'center' }}>
          <TextInput accessibilityLabel="Number in series" value={value} onChangeText={onChangeText}
            style={{ width: '100%', height: inner, fontSize: type.stepperValue.fontSize, fontFamily: type.stepperValue.fontFamily }} />
        </View>
      </View>
      <StepButton icon="plus" label="Increase number" onPress={() => onStep(1)} />
    </View>
  );
}
