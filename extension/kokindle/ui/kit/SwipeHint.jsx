import { View } from 'react-native';
import { Text } from 'react-kindle';
import { useSetting } from '@kppmods/react';
import { Pressable } from '../common.jsx';
import { border, color, size, space, type } from '../theme.mjs';
import { hintSeen } from '../logic.mjs';
import { Icon } from './Icon.jsx';
import { textStyle } from './style.mjs';

// The persisted `swipeHintSeen` flag. dismiss(event) with 'swipe', 'gotIt' or 'tap'. Whether the hint is drawn is showHint(seen, pages).
export function useSwipeHint() {
  const [seen, setSeen] = useSetting('swipeHintSeen', false);
  return { seen: seen === true, dismiss: (event) => { Promise.resolve(setSeen(hintSeen(seen === true, event))).catch(() => {}); } };
}

// SPEC §2.11: under the pager, 112 tall, a 3 px rule above; double-arrow icon, text 30/400, `Got it` 600. The whole row is one
// button, so a tap anywhere dismisses it.
export function SwipeHint({ onDismiss }) {
  return (
    <View style={{ alignSelf: 'stretch', borderTopWidth: border.rule, borderColor: color.rule }}>
      <Pressable label="Got it" onPress={() => onDismiss('gotIt')} style={{ height: size.hint, alignSelf: 'stretch', backgroundColor: color.paper }}
        face={{ flexDirection: 'row', alignItems: 'center', backgroundColor: color.paper }}>
        <Icon name="swipe" />
        <View style={{ flex: 1, marginLeft: space.swipeHintGap }}>
          <Text numberOfLines={1} style={textStyle(type.hintText, { bg: 'paper' })}>Swipe left or right to turn pages</Text>
        </View>
        <Text numberOfLines={1} style={[textStyle(type.hintAction, { bg: 'paper' }), { marginLeft: space.swipeHintGap }]}>Got it</Text>
      </Pressable>
    </View>
  );
}
