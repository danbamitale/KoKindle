import { useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Btn } from './kit/Btn.jsx';
import { DialogBar } from './kit/DialogBar.jsx';
import { Keypad } from './kit/Keypad.jsx';
import { textStyle } from './kit/style.mjs';
import { border, color, size, space, type } from './theme.mjs';
import { goToContext, keypad, keypadPage } from './logic.mjs';

// SPEC §3.15, shown by the dialog layer in place of the page: bar, the typed value over `of <n>`, First and Last page, and
// an own keypad (never the native keyboard). Go is off for an empty, zero or out-of-range value. page is 0-based.
export function GoToPage({ pages, page, scope, onGo, onClose }) {
  const [state, setState] = useState({ text: '', canGo: false });
  const press = (key) => setState((s) => keypad(s, key, pages));
  const go = () => {
    const p = keypadPage(state.text, pages);
    if (p != null) onGo(p);
  };
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <DialogBar kind="action" title="Go to page" onClose={onClose} context={goToContext(scope, pages, page)} />
      <View style={{ width: size.goColumn, alignSelf: 'center', marginTop: space.goTop }}>
        <View style={{ flexDirection: 'row', alignItems: 'flex-end' }}>
          <View style={{ flex: 1, height: size.pageValueBox, borderBottomWidth: border.field, borderColor: color.ink, alignItems: 'center',
            justifyContent: 'center' }}>
            <Text numberOfLines={1} accessibilityLabel="Page number" style={textStyle(type.pageValue, { bg: 'paper' })}>{state.text || ' '}</Text>
          </View>
          <View style={{ width: size.pageOfWidth, marginLeft: space.goOfGap, paddingBottom: space.goOfBottom }}>
            <Text numberOfLines={1} style={textStyle(type.pageOf, { bg: 'paper' })}>{`of ${pages}`}</Text>
          </View>
        </View>
        <View style={{ flexDirection: 'row', marginTop: space.goKeysTop }}>
          <Btn width={size.goColumn / 2} onPress={() => press('first')}>First page</Btn>
          <Btn width={size.goColumn / 2} onPress={() => press('last')}>Last page</Btn>
        </View>
        <View style={{ marginTop: space.goKeysTop }}>
          <Keypad canGo={state.canGo} onKey={press} onGo={go} />
        </View>
      </View>
    </View>
  );
}
