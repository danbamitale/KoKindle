import { useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { authorSuggest } from '../data/sql.mjs';
import { errorText, useMounted, useSuggest } from './common.jsx';
import { Chip, DialogBar, Field, Hint, SuggestionRow } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { space, type } from './theme.mjs';
import { addAuthors, authorSuggestRows, authorsCommand, authorsForm, formSubtitle, parseAuthors, removeAuthor } from './logic.mjs';

// Matches kept above the on-screen keyboard (SPEC §2.13): the chips can take two lines, five matches would not fit.
const SHOWN = 3;

// SPEC §3.13. Ordered chips (remove with the x); the Add field's suggestions append a chip and clear the field.
// Order is kept: author 1 is used for sorting and on covers. Save needs at least one author, and a change.
export function AuthorsForm({ ctx, item }) {
  const mounted = useMounted();
  const [list, setList] = useState(() => parseAuthors(item.authors) || []);
  const [text, setText] = useState('');
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState(null);
  const form = authorsForm(list, item);
  const typed = text.trim();
  const rows = useSuggest(ctx.client, authorSuggest, text, typed !== '', ctx.setError);
  const all = typed ? authorSuggestRows(rows, text, list) : [];
  const suggestions = [...all.filter((r) => r.kind === 'item').slice(0, SHOWN), ...all.filter((r) => r.kind === 'new')];

  const add = (row) => {
    setList(addAuthors(list, row.text, { exact: row.kind === 'item' }));
    setText('');
  };

  function save() {
    if (!form.canSave || saving) return;
    setSaving(true);
    ctx.client.run(...authorsCommand(item, list)).then(() => {
      if (!mounted.current) return;
      ctx.setStatus('Saved');
      ctx.bump();
      ctx.dispatch({ type: 'back' });
    }, (e) => { if (mounted.current) { setSaving(false); setFailure({ saved: form.saved, message: errorText(e) }); } });
  }

  const failed = failure && failure.saved === form.saved ? failure.message : null;
  const hint = failed || (form.valid ? `Order is kept: author 1 is used for sorting and on covers. Saved as “${form.saved}”.` : 'Add at least one author.');
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <DialogBar kind="form" title="Set authors" subtitle={formSubtitle('authors', item)} onCancel={() => ctx.dispatch({ type: 'back' })}
        primary={{ label: 'Save', disabled: !form.canSave || saving, onPress: save }} />
      <View style={{ height: space.afterBar }} />
      <Text numberOfLines={1} style={textStyle(type.fieldLabel, { bg: 'paper' })}>Authors</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', marginTop: space.fieldLabelGap }}>
        {list.map((name, i) => <Chip key={`${i}:${name}`} index={i + 1} name={name} onRemove={() => setList(removeAuthor(list, i))} />)}
      </View>
      <View style={{ marginTop: space.numberTop - space.chipGap }}>
        <Field label="Add author" value={text} onChangeText={setText} />
      </View>
      <View style={{ alignSelf: 'stretch' }}>
        {suggestions.map((r) => (
          <SuggestionRow key={r.key} icon="authors" text={r.text} query={typed} label={r.label} meta={r.meta} onPress={() => add(r)} />
        ))}
      </View>
      <Hint error={Boolean(failed)}>{hint}</Hint>
    </View>
  );
}
