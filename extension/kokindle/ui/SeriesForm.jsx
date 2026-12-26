import { useState } from 'react';
import { View } from 'react-native';
import { Text } from 'react-kindle';
import { seriesSuggest } from '../data/sql.mjs';
import { errorText, useMounted, useSuggest } from './common.jsx';
import { DialogBar, Field, Hint, Stepper, SuggestionRow } from './kit/index.js';
import { textStyle } from './kit/style.mjs';
import { space, type } from './theme.mjs';
import { editCommand, formSubtitle, parseIndex, pickSeries, seriesForm, seriesSuggestRows, stepIndex } from './logic.mjs';

// SPEC §3.12. Save stays off until the series and number are valid and changed. Suggestions follow the typed text
// (matched part at 600); picking one fills the series and its next free number. The number is free text (2.5 works).
export function SeriesForm({ ctx, item }) {
  const mounted = useMounted();
  const [text, setText] = useState(item.series || '');
  const [index, setIndex] = useState(item.series_index != null ? String(item.series_index) : '');
  // The text a suggestion was picked for (or the book's own series): no list for it until the field changes.
  const [settled, setSettled] = useState(item.series || '');
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState(null);
  const form = seriesForm({ text, index, item });
  const open = text.trim() !== '' && text !== settled;
  const rows = useSuggest(ctx.client, seriesSuggest, text, open, ctx.setError);
  const suggestions = open ? seriesSuggestRows(rows, text) : [];
  const typed = text.trim();

  const pick = (row) => {
    const next = pickSeries(row, index);
    setText(next.text);
    setIndex(next.index);
    setSettled(next.text);
  };
  const step = (delta) => {
    const n = parseIndex(index);
    setIndex(String(stepIndex(Number.isNaN(n) ? null : n, delta)));
  };

  function save() {
    if (!form.canSave || saving) return;
    setSaving(true);
    ctx.client.run(...editCommand('series', item, { text, index })).then(() => {
      if (!mounted.current) return;
      ctx.setStatus('Saved');
      ctx.bump();
      ctx.dispatch({ type: 'back' });
    }, (e) => { if (mounted.current) { setSaving(false); setFailure({ text, index, message: errorText(e) }); } });
  }

  const failed = failure && failure.text === text && failure.index === index ? failure.message : null;
  const shown = form.error || failed;
  return (
    <View style={{ alignSelf: 'stretch' }}>
      <DialogBar kind="form" title="Set series" subtitle={formSubtitle('series', item)} onCancel={() => ctx.dispatch({ type: 'back' })}
        primary={{ label: 'Save', disabled: !form.canSave || saving, onPress: save }} />
      <View style={{ height: space.afterBar }} />
      <Field label="Series" value={text} onChangeText={setText} />
      <View style={{ alignSelf: 'stretch' }}>
        {suggestions.map((r) => (
          <SuggestionRow key={r.key} icon="series" text={r.text} query={typed} label={r.label} meta={r.meta} onPress={() => pick(r)} />
        ))}
      </View>
      <Hint error={Boolean(shown)}>{shown || 'Leave empty to take the book out of its series.'}</Hint>
      <View style={{ flexDirection: 'row', alignItems: 'center', marginTop: space.numberTop }}>
        <Text numberOfLines={1} style={textStyle(type.fieldLabel, { bg: 'paper' })}>Number in series </Text>
        <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>(optional)</Text>
      </View>
      <View style={{ flexDirection: 'row', alignItems: 'center', marginTop: space.fieldLabelGap }}>
        <Stepper value={index} onChangeText={(t) => setIndex(t.replace(/[^0-9.]/g, ''))} onStep={step}
          canDecrease={!(parseIndex(index) <= 0)} />
        <View style={{ flex: 1, marginLeft: space.stepperGap }}>
          <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>Type 0.5 or 2.5 for novellas</Text>
        </View>
      </View>
    </View>
  );
}
