import { View } from 'react-native';
import { Text } from 'react-kindle';
import { Btn, DialogBar } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { space, type } from './theme.mjs';
import { askBackText, askLabels } from './logic.mjs';

// Shown before a book opens when another device is further back, or when the place here is not known: jump or Stay
// (closing the dialog is Stay).
export function AskBackDialog({ pull, onAnswer }) {
  const labels = askLabels(pull);
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <DialogBar kind="action" title={labels.title} onClose={() => onAnswer(false)} />
      <View style={{ marginTop: space.afterBar }}>
        <Text numberOfLines={3} style={textStyle(type.actionLabel, { bg: 'paper' })}>{askBackText(pull)}</Text>
      </View>
      <View style={{ marginTop: space.afterBar, flexDirection: 'row', alignItems: 'center' }}>
        <Btn variant="primary" onPress={() => onAnswer(true)}>{labels.yes}</Btn>
        <View style={{ marginLeft: space.hintGap * 2 }}><Btn onPress={() => onAnswer(false)}>Stay</Btn></View>
      </View>
    </View>
  );
}
