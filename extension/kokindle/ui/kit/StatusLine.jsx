import { View } from 'react-native';
import { ActivityIndicator, Text } from 'react-kindle';
import { color, size, space, type } from '../theme.mjs';
import { Btn } from './Btn.jsx';
import { Icon } from './Icon.jsx';
import { textStyle } from './style.mjs';

// SPEC §2.10, one fixed-height (88) slot, text only. state comes from logic statusState().
// Idle: grey text and Refresh (112 tap, drawn 20 px outside the edge); Indexing: spinner + text; Message: check + text;
// Opening: black fill, white text + static refresh icon (blocks input). onRefresh omitted hides Refresh. Keyed by kind so fills remount.
export function StatusLine({ state, onRefresh }) {
  const { kind, text, error } = state;
  const row = { height: size.statusLine, flexDirection: 'row', alignItems: 'center', alignSelf: 'stretch' };
  if (kind === 'idle') {
    return (
      <View key="idle" style={row}>
        <View style={{ flex: 1, marginRight: space.headerGap }}>
          <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{text || ' '}</Text>
        </View>
        {onRefresh ? (
          <View style={{ marginRight: -space.refreshShift }}>
            <Btn icon="refresh" onPress={onRefresh}>Refresh</Btn>
          </View>
        ) : null}
      </View>
    );
  }
  const inverted = kind === 'opening';
  const fill = inverted ? 'ink' : 'paper';
  return (
    <View key={kind} style={[row, { backgroundColor: color[fill], paddingHorizontal: inverted ? space.statusGap + 4 : 0 }]}>
      <View style={{ marginRight: space.statusGap }}>
        {kind === 'message'
          ? <Icon name={error ? 'warning' : 'check'} color="ink" bg="paper" />
          // The native spinner paints a white box, which shows on the black line: a static white refresh icon there.
          : inverted ? <Icon name="refresh" color="onInk" bg="ink" /> : <ActivityIndicator size={size.statusIcon} />}
      </View>
      <View style={{ flex: 1 }}>
        <Text numberOfLines={1} style={textStyle(type.meta, { color: inverted ? 'onInk' : 'ink', bg: fill })}>{text}</Text>
      </View>
    </View>
  );
}
