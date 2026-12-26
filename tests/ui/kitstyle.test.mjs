import test from 'node:test';
import assert from 'node:assert/strict';
import { atLeastTouch, textStyle, tint } from '../../extension/kokindle/ui/kit/style.mjs';
import { color, px, size, type } from '../../extension/kokindle/ui/theme.mjs';

const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);

test('tint resolves token names and passes theme hex through', () => {
  assert.equal(tint('paper'), color.paper);
  assert.equal(tint('#000000'), color.ink);
  assert.equal(tint('#BBBBBB'), color.rule);
  assert.throws(() => tint('nope'));
  assert.throws(() => tint('#123456'));
});

test('textStyle: style keys only, explicit background, token colour', () => {
  const s = textStyle(type.meta, { bg: 'paper' });
  assert.deepEqual(s, { fontSize: type.meta.fontSize, fontFamily: type.meta.fontFamily, fontWeight: type.meta.fontWeight,
    color: color.textSecondary, backgroundColor: color.paper });
  const t = textStyle({ ...type.button, letterSpacing: 2 }, { color: 'onInk', bg: 'ink' });
  // letterSpacing is dropped: the runtime measures the text without it, so spaced text wraps and clips.
  assert.equal('letterSpacing' in t, false);
  assert.equal(t.color, color.onInk);
  assert.equal(t.backgroundColor, color.ink);
  assert.equal(textStyle(type.button, { bg: 'paper' }).color, color.ink);
  assert.throws(() => textStyle(type.button, {}));
});

test('atLeastTouch: missing or small sizes become the 112 px target, larger ones stay', () => {
  assert.equal(atLeastTouch(undefined), size.tap);
  assert.equal(atLeastTouch(px(104)), size.tap);
  assert.equal(atLeastTouch(px(320)), px(320));
  near(size.tap * 1860 / 1035.4, 112);
});

test('size.icon is the 40 px icon', () => {
  near(size.icon * 1860 / 1035.4, 40);
});

test('tint ignores inherited keys', () => {
  assert.throws(() => tint('toString'));
  assert.throws(() => tint('constructor'));
});
