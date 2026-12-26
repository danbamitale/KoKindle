import { useEffect, useRef, useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { errorText, useMounted } from './common.jsx';
import { Btn, DialogBar, Field, Hint, Icon } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { border, color, size, space, type } from './theme.mjs';
import { FORBIDDEN_LINE, checkNameCommand, createdMessage, editCommand, formSpec, locationText, nameForm, renamedMessage }
  from './logic.mjs';

const CHECK_MS = 700;

// Rename file / Rename folder / New folder (SPEC §2.4, §3.11, §3.14). Save is off until the name is valid (rules run on
// every keystroke) and changed; the clash check runs in the indexer (check-name, D12) once typing pauses, not per key.
// The entry keeps `text` and `folder`, so the location picker (Change…) can come back to what was typed.
export function NameForm({ ctx, kind, item, folder = '', fromPicker, text: kept }) {
  const mounted = useMounted();
  const spec = formSpec(kind, item, folder);
  const [text, setText] = useState(kept != null ? kept : spec.initial);
  const [remote, setRemote] = useState(null);
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState(null);
  const form = nameForm({ text, initial: spec.initial, whole: spec.whole, remote });
  const seq = useRef(0);

  useEffect(() => {
    const mine = ++seq.current;
    if (!form.canSave || (remote && remote.text === form.value)) return undefined;
    const timer = setTimeout(() => {
      const command = checkNameCommand(kind, item, { text: form.value, folder });
      ctx.client.run(...command).then(
        () => mounted.current && mine === seq.current && setRemote({ text: form.value, message: null }),
        (e) => {
          if (!mounted.current || mine !== seq.current) return;
          // Only the indexer's own refusal is a name error; a crash or exec failure goes to the normal error status.
          if (e.rejected) setRemote({ text: form.value, message: errorText(e) });
          else ctx.setError(e);
        });
    }, CHECK_MS);
    return () => clearTimeout(timer);
  }, [form.value, form.canSave, folder]);

  function save() {
    if (!form.canSave || saving) return;
    setSaving(true);
    ctx.client.run(...editCommand(kind, item, { text, folder })).then((r) => {
      if (!mounted.current) return;
      ctx.setStatus(kind === 'mkdir' ? createdMessage(form.value) : renamedMessage(form.value));
      ctx.bump();
      if (kind !== 'mkdir') ctx.dispatch({ type: 'back' });
      // From the move picker the picker reopens inside the new folder; otherwise the new folder opens.
      else if (fromPicker) ctx.dispatch({ type: 'backWith', patch: { at: r.path } });
      else ctx.dispatch({ type: 'replace', screen: { name: 'folder', path: r.path } });
    }, (e) => { if (mounted.current) { setSaving(false); setFailure({ text: form.value, message: errorText(e) }); } });
  }

  // A failed Save (e.g. busy indexing) shows like a name error but does not block another try.
  const shown = form.error || (failure && failure.text === form.value ? failure.message : null) || null;
  const change = () => ctx.dispatch({ type: 'push', save: { text }, screen: { name: 'move', choose: true, at: folder } });
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <DialogBar kind="form" title={spec.title} subtitle={spec.subtitle} onCancel={() => ctx.dispatch({ type: 'back' })}
        primary={{ label: spec.primary, disabled: !form.canSave || saving, onPress: save }} />
      <View style={{ height: space.afterBar }} />
      <Field label={spec.label} value={text} onChangeText={setText} ext={spec.ext} />
      <Hint error={Boolean(shown)}>{shown || spec.hint}</Hint>
      <View style={{ marginTop: shown || spec.hint ? space.hintGap : space.hintTop }}>
        <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{FORBIDDEN_LINE}</Text>
      </View>
      {kind === 'mkdir' ? (
        <View style={{ marginTop: space.locationTop, height: size.locationRow, flexDirection: 'row', alignItems: 'center', alignSelf: 'stretch',
          borderTopWidth: border.rule, borderBottomWidth: border.rule, borderColor: color.rule }}>
          <Icon name="folder" />
          <View style={{ flex: 1, marginLeft: size.rowGap }}>
            <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>Inside</Text>
            <Text numberOfLines={1} style={textStyle(type.authorRowTitle, { bg: 'paper' })}>{locationText(folder)}</Text>
          </View>
          <View style={{ marginRight: -space.textButtonPadX }}><Btn onPress={change}>Change…</Btn></View>
        </View>
      ) : null}
    </View>
  );
}
