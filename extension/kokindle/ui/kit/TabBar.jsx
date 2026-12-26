import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { TABS } from '../logic.mjs';
import { border, color, size, type } from '../theme.mjs';
import { IconButton } from './IconButton.jsx';
import { Rule } from './Rule.jsx';
import { textStyle } from './style.mjs';

// SPEC §2.1: six text segments, 100 tall, then a 3 px rule under the whole bar. The current one is 600 with a 6 px
// black underline (borderColor: a per-side border colour is ignored and draws black, measured on the emulator).
// Every segment stays tappable: the current one returns its tab to the root.
// The underline is on the Pressable face (remounted by faceKey); the native host itself never remounts.
// onSettings: a gear icon button (112 tap) at the right end, opening Settings; omitted, no gear.
export function TabBar({ active, onTab, onSettings }) {
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <View style={{ flexDirection: 'row', height: size.tabHeight }}>
        {TABS.map(([tab, label]) => {
          const on = tab === active;
          return (
            <Pressable key={tab} label={label} onPress={() => onTab(tab)}
              style={{ flex: 1, height: size.tabHeight, backgroundColor: color.paper }}
              faceKey={String(on)}
              face={{ backgroundColor: color.paper, alignItems: 'center', justifyContent: 'center',
                ...(on ? { borderBottomWidth: border.tabUnderline, borderColor: color.ink } : null) }}>
              <Text numberOfLines={1} style={textStyle(on ? type.tabCurrent : type.tab, { bg: 'paper' })}>{label}</Text>
            </Pressable>
          );
        })}
        {onSettings ? (
          <View style={{ width: size.iconButton, height: size.tabHeight, justifyContent: 'center', backgroundColor: color.paper }}>
            <IconButton icon="settings" label="Settings" onPress={onSettings} />
          </View>
        ) : null}
      </View>
      <Rule />
    </View>
  );
}
