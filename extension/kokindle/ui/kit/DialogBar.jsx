import { View } from 'react-native';
import { Text } from 'react-kindle';
import { border, color, size, space, type } from '../theme.mjs';
import { Btn } from './Btn.jsx';
import { IconButton } from './IconButton.jsx';
import { textStyle } from './style.mjs';

// SPEC §2.4; replaces the tab bar on dialog screens, 116 tall with a 3 px rule below.
// 'action': Close icon, title 40/500, context on the right. 'form': Cancel text button, title 44/500 over a 28
// subtitle, primary ({label, disabled, onPress}) on the right.
export function DialogBar({ kind = 'action', title, subtitle, context, onClose, onCancel, primary }) {
  const form = kind === 'form';
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', alignSelf: 'stretch', height: size.formBar,
      paddingBottom: form ? space.formBarPadBottom : space.headerGap / 2, borderBottomWidth: border.rule, borderColor: color.rule }}>
      {form
        ? <View style={{ marginLeft: -space.textButtonPadX }}><Btn width={size.cancelWidth} onPress={onCancel}>Cancel</Btn></View>
        : <View style={{ marginLeft: -space.backShift }}><IconButton icon="close" label="Close" onPress={onClose} /></View>}
      <View style={{ flex: 1, marginLeft: form ? space.headerGap * 3 : space.headerGap, justifyContent: 'center' }}>
        <Text numberOfLines={1} style={textStyle(form ? type.formTitle : type.dialogTitle, { bg: 'paper' })}>{title}</Text>
        {form && subtitle ? <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{subtitle}</Text> : null}
      </View>
      {!form && context ? (
        <View style={{ marginLeft: space.headerGap, flexShrink: 1 }}>
          <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{context}</Text>
        </View>
      ) : null}
      {form && primary ? (
        <View style={{ marginLeft: space.headerGap * 3 }}>
          <Btn variant="primary" disabled={primary.disabled} onPress={primary.onPress}>{primary.label}</Btn>
        </View>
      ) : null}
    </View>
  );
}
