import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Btn, DialogBar } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { space, type } from './theme.mjs';
import { LINK_BUTTONS, linkPromptText } from './logic.mjs';

// Shown while a book opens, when the server holds one other copy of it under another document id. onAnswer: 'link' | 'later' |
// 'never'; closing the dialog is Not now.
export function LinkDialog({ candidate, onAnswer }) {
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <DialogBar kind="action" title="Link this book?" onClose={() => onAnswer('later')} />
      <View style={{ marginTop: space.afterBar }}>
        <Text numberOfLines={3} style={textStyle(type.actionLabel, { bg: 'paper' })}>{linkPromptText(candidate)}</Text>
        <Text numberOfLines={2} style={[textStyle(type.meta, { bg: 'paper' }), { marginTop: space.hintGap }]}>
          Both copies then share one reading position.
        </Text>
      </View>
      <View style={{ marginTop: space.afterBar, flexDirection: 'row', alignItems: 'center' }}>
        <Btn variant="primary" onPress={() => onAnswer('link')}>{LINK_BUTTONS.link}</Btn>
        <View style={{ marginLeft: space.hintGap * 2 }}><Btn onPress={() => onAnswer('later')}>{LINK_BUTTONS.later}</Btn></View>
        <View style={{ marginLeft: space.hintGap * 2 }}><Btn onPress={() => onAnswer('never')}>{LINK_BUTTONS.never}</Btn></View>
      </View>
    </View>
  );
}
