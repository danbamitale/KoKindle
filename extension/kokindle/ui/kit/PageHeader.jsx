import { View } from 'react-native';
import { Text } from 'react-kindle';
import { border, color, size, space, type } from '../theme.mjs';
import { Btn } from './Btn.jsx';
import { IconButton } from './IconButton.jsx';
import { textStyle } from './style.mjs';

// SPEC 2.15: Readest page header, 124 tall with a 3 px rule below. left: 'close' (the root pages) or 'back'. Title 50/600.
// onSettings omitted: no Settings button (Settings and Progress sync). Close/Back are drawn 28 px and Settings 20 px outside
// the content edge, so glyph and text align with the margins.
export function PageHeader({ title, left = 'close', onLeft, onSettings }) {
  const back = left === 'back';
  return (
    <View style={{ alignSelf: 'stretch', marginTop: space.headerTop, height: size.readestHeader, flexDirection: 'row', alignItems: 'center',
      borderBottomWidth: border.rule, borderColor: color.rule }}>
      <View style={{ marginLeft: -space.backShift }}>
        <IconButton icon={back ? 'chevronLeft' : 'close'} label={back ? 'Back' : 'Close'} onPress={onLeft} />
      </View>
      <View style={{ flex: 1, marginLeft: space.headerGap, justifyContent: 'center' }}>
        <Text numberOfLines={1} style={textStyle(type.screenTitle, { bg: 'paper' })}>{title}</Text>
      </View>
      {onSettings ? <View style={{ marginRight: -space.textButtonPadX }}><Btn onPress={onSettings}>Settings</Btn></View> : null}
    </View>
  );
}
