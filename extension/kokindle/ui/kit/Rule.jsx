import { View } from 'react-native';
import { border } from '../theme.mjs';
import { tint } from './style.mjs';

// Full-width horizontal line. weight is style units (theme border.*), at least border.minimum.
export function Rule({ weight = border.rule, color = 'rule' }) {
  return <View style={{ alignSelf: 'stretch', height: Math.max(weight, border.minimum), backgroundColor: tint(color) }} />;
}
