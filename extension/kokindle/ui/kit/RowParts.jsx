import { View } from 'react-native';
import { Text } from 'react-kindle';
import { border, color, size, type } from '../theme.mjs';
import { textStyle } from './style.mjs';

// Row host (SPEC §2.8): fixed height, no horizontal padding, children in a row with 32 px gaps (Gap); RowRule draws the rule.
export const rowStyle = (height) => ({ height, alignSelf: 'stretch', flexDirection: 'row', alignItems: 'center',
  backgroundColor: color.paper });

// The button host draws its own border colour black (measured: #888888 came out #000000), so the rule is a View.
export const RowRule = ({ tone = 'rule' }) => (
  <View style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: border.rule, backgroundColor: color[tone] }} />
);

export const Gap = () => <View style={{ width: size.rowGap }} />;

// Title (34/500) and subtitle (28), one line each, ellipsised.
export function RowText({ title, subtitle, titleType = type.rowTitle }) {
  return (
    <View style={{ flex: 1 }}>
      <Text numberOfLines={1} style={textStyle(titleType, { bg: 'paper' })}>{title}</Text>
      {subtitle ? <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{subtitle}</Text> : null}
    </View>
  );
}

// Trailing caption (28, textSecondary): `62%`, `Read`, `14 books`.
export const RowCaption = ({ children }) => (children
  ? <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{children}</Text> : null);
