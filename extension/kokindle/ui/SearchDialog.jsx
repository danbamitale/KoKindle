import { useContext, useState } from 'react';
import { View } from 'react-native';
import { DialogContext } from './common.jsx';
import { DialogBar, Field } from './kit/index.js';
import { space } from './theme.mjs';

// Search entry (Batch A form bar and field): Cancel | Search | primary Search. The primary is off for a blank query.
function SearchDialog({ initial, subtitle, onSearch, onCancel }) {
  const [text, setText] = useState(initial || '');
  const q = text.trim();
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <DialogBar kind="form" title="Search" subtitle={subtitle} onCancel={onCancel} primary={{ label: 'Search', disabled: !q, onPress: () => { if (q) onSearch(q); } }} />
      <View style={{ height: space.afterBar }} />
      <Field label="Search" value={text} onChangeText={setText} />
    </View>
  );
}

// open() shows the search form in the dialog layer; onSearch gets the trimmed, non-blank query.
export function useSearchDialog(onSearch, initial = '', subtitle) {
  const dialog = useContext(DialogContext);
  return () => dialog.show(<SearchDialog initial={initial} subtitle={subtitle} onCancel={dialog.hide}
    onSearch={(q) => { dialog.hide(); onSearch(q); }} />);
}
