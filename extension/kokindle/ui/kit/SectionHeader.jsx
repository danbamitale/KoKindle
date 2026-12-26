import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Pressable } from '../common.jsx';
import { color, size, space, type } from '../theme.mjs';
import { Icon } from './Icon.jsx';
import { RowRule } from './RowParts.jsx';
import { textStyle } from './style.mjs';

// SPEC §2.9: 80 tall, title 34/600, count 28, a 3 px ruleStrong line below, 28 px above. letter: the 64 px Authors
// letter header (30/600, bottom-aligned). onPress makes it a link (chevron); count is the right-hand text.
// The line is a grey View: a Pressable host draws its own border black.
export function SectionHeader({ title, count, letter, onPress }) {
  const style = { height: letter ? size.letterHeader : size.sectionHeader, alignSelf: 'stretch', flexDirection: 'row',
    alignItems: letter ? 'flex-end' : 'center', paddingBottom: letter ? space.headerGap : 0, backgroundColor: color.paper,
    marginTop: letter ? space.headerGap * 1.5 : space.sectionTop };
  const body = [
    <Text key="t" numberOfLines={1} style={[textStyle(letter ? type.letterHeader : type.sectionTitle, { bg: 'paper' }), { flex: 1 }]}>{title}</Text>,
    count ? <Text key="c" numberOfLines={1} style={[textStyle(type.meta, { bg: 'paper' }), { marginLeft: space.statusGap }]}>{count}</Text> : null,
    onPress ? <View key="i" style={{ marginLeft: space.statusGap }}><Icon name="chevronRight" size={size.sectionChevron} /></View> : null,
    <RowRule key="r" tone="ruleStrong" />,
  ];
  return onPress ? <Pressable label={title} onPress={onPress} style={style}>{body}</Pressable> : <View style={style}>{body}</View>;
}
