import { useContext } from 'react';
import { View } from 'react-native';
import { DialogContext } from '../common.jsx';
import { GoToPage } from '../GoToPage.jsx';
import { size, space } from '../theme.mjs';
import { Btn } from './Btn.jsx';

// SPEC §2.3: `‹ Previous` | `Page X of Y[ · label]` (opens Go to page) | `Next ›`, plain text buttons, 112 tall;
// disabled = grey and not tappable. The outer two are drawn 20 px outside the edge so their text aligns with the margins.
// scope: the screen's name for the Go to page bar.
export function Pager({ info, setPage, label, scope }) {
  const dialog = useContext(DialogContext);
  const openGoTo = () => {
    if (info.pages < 2) return;
    dialog.show(<GoToPage pages={info.pages} page={info.page} scope={scope} onClose={dialog.hide}
      onGo={(p) => { dialog.hide(); setPage(p); }} />);
  };
  const text = `Page ${info.page + 1} of ${info.pages}${label ? ` · ${label}` : ''}`;
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', alignSelf: 'stretch', height: size.pager }}>
      <View style={{ marginLeft: -space.textButtonPadX }}>
        <Btn disabled={!info.hasPrev} onPress={() => setPage(info.page - 1)}>{'‹ Previous'}</Btn>
      </View>
      <Btn label="Go to page" onPress={openGoTo}>{text}</Btn>
      <View style={{ marginRight: -space.textButtonPadX }}>
        <Btn disabled={!info.hasNext} onPress={() => setPage(info.page + 1)}>{'Next ›'}</Btn>
      </View>
    </View>
  );
}
