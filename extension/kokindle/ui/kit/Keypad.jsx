import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { border, color, size, space, type } from '../theme.mjs';
import { Icon } from './Icon.jsx';
import { textStyle } from './style.mjs';

const ROWS = [['1', '2', '3'], ['4', '5', '6'], ['7', '8', '9'], ['back', '0', 'go']];
const KEY_W = (size.goColumn - 2 * space.keypadGap) / 3;

// SPEC §3.15 key: 150 tall, 3 px `rule` border, paper fill. Go is the one primary: black while it can go, else grey on paper.
// The border is on the face View (a host draws its own border black); the face is keyed by state so a fill repaints.
function Key({ name, label, canGo, onPress, last }) {
  const go = name === 'go';
  const filled = go && canGo;
  const ink = filled ? 'onInk' : go ? 'disabled' : 'ink';
  const fill = filled ? 'ink' : 'paper';
  return (
    <Pressable label={label} disabled={go && !canGo} onPress={onPress}
      style={{ width: KEY_W, height: size.keypadKey, marginRight: last ? 0 : space.keypadGap, backgroundColor: color.paper }}
      faceKey={`${go}:${filled}`}
      face={{ backgroundColor: color[fill], alignItems: 'center', justifyContent: 'center', borderWidth: border.rule, borderColor: filled ? color.ink : color.rule }}>
      {name === 'back' ? <Icon name="backspace" />
        : <Text numberOfLines={1} style={textStyle(go ? type.keypadGo : type.keypadDigit, { color: ink, bg: fill })}>{go ? 'Go' : name}</Text>}
    </Pressable>
  );
}

// 3 x 4 keys: 1-9, backspace, 0, Go. onKey gets '0'-'9' or 'back'; onGo runs Go.
export function Keypad({ canGo, onKey, onGo }) {
  return (
    <View>
      {ROWS.map((row, r) => (
        <View key={r} style={{ flexDirection: 'row', marginTop: r ? space.keypadGap : 0 }}>
          {row.map((k, c) => (
            <Key key={k} name={k} canGo={canGo} last={c === 2}
              label={k === 'back' ? 'Delete digit' : k === 'go' ? 'Go' : k}
              onPress={() => (k === 'go' ? onGo() : onKey(k))} />
          ))}
        </View>
      ))}
    </View>
  );
}
