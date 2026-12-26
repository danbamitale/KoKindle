import { View } from 'react-native';
import { border, color, space } from '../theme.mjs';

// SPEC §2.3: the pinned bottom of a screen, a 3 px rule above and 8 px padding; holds the status row and pager.
export function BottomBlock({ children }) {
  return (
    <View style={{ alignSelf: 'stretch', borderTopWidth: border.rule, borderColor: color.rule, paddingTop: space.bottomPad }}>
      {children}
    </View>
  );
}
