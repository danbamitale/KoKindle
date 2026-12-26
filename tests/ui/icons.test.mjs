import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DISABLED_ICONS, ICONS, VARIANTS, iconFile, iconSvg, nominalSize, panelHex } from '../../extension/kokindle/ui/kit/icons.mjs';
import { generate } from '../../tools/gen-icons.mjs';
import { color } from '../../extension/kokindle/ui/theme.mjs';

const ASSETS = new URL('../../extension/kokindle/assets/icons/', import.meta.url).pathname;

const NAMES = ['chevronLeft', 'chevronRight', 'chevronDown', 'close', 'search', 'newFolder', 'coverView', 'listView',
  'refresh', 'check', 'warning', 'folder', 'move', 'rename', 'series', 'authors', 'plus', 'minus',
  'backspace', 'up', 'swipe', 'settings', 'power'];

test('icon set covers the list', () => {
  assert.deepEqual(Object.keys(ICONS).sort(), [...NAMES].sort());
});

test('variants use theme colours only', () => {
  const palette = new Set(Object.values(color));
  for (const [stroke, bg] of VARIANTS) {
    assert.ok(palette.has(stroke), stroke);
    assert.ok(palette.has(bg), bg);
  }
});

test('iconFile picks the baked variant', () => {
  assert.deepEqual(iconFile('search', color.ink, color.paper), { file: 'assets/icons/search_000000_FFFFFF.svg', dark: false });
  assert.equal(iconFile('check', color.ink, color.fill), null, 'ink on grey fill is not baked');
  assert.deepEqual(iconFile('up', color.disabled, color.paper), { file: 'assets/icons/up_888888_FFFFFF.svg', dark: false });
  assert.equal(iconFile('search', color.ink, '#EEEEEE'), null);
  assert.equal(iconFile('search', color.disabled, color.fill), null);
  assert.equal(iconFile('search', color.disabled, color.paper), null, 'search is never drawn disabled');
});

test('white on ink inverts the ink-on-white file', () => {
  assert.deepEqual(iconFile('listView', color.onInk, color.ink), { file: 'assets/icons/listView_000000_FFFFFF.svg', dark: true });
});

test('unknown icon or pair gives null', () => {
  assert.equal(iconFile('nope', color.ink, color.paper), null);
  assert.equal(iconFile('search', color.rule, color.paper), null);
  assert.equal(iconFile('search', color.textSecondary, color.paper), null);
});

test('panelHex: greys map to the value the image path draws as one solid level', () => {
  // A View fill of #DDDDDD is level 13 (v / 17); an image reaches the panel at v / 16, so level 13 is baked as 0xD0.
  assert.equal(panelHex('#DDDDDD'), '#D0D0D0');
  assert.equal(panelHex('#999999'), '#909090');
  assert.equal(panelHex('#666666'), '#606060');
  assert.equal(panelHex('#333333'), '#303030');
  assert.equal(panelHex('#000000'), '#000000');
  assert.equal(panelHex('#FFFFFF'), '#FFFFFF');
});

test('svg is square, bakes the background, strokes in the given colour', () => {
  const svg = iconSvg('folder', '#888888', '#DDDDDD');
  assert.match(svg, /viewBox="0 0 50 50"/);
  assert.match(svg, /<rect width="50" height="50" fill="#D0D0D0"\/>/);
  assert.match(svg, /stroke="#808080"/);
  assert.doesNotMatch(svg, /#000/);
});

test('stroke is 3 px at the nominal display size', () => {
  assert.equal(nominalSize('search'), 40);
  assert.equal(nominalSize('folder'), 46);
  // search: 40 box shown at 40 -> 3.
  assert.match(iconSvg('search', '#000000', '#FFFFFF'), /stroke-width="3"/);
  // chevron: 44 box shown at 40 -> 3.3 in the box, 3 on screen.
  assert.match(iconSvg('chevronLeft', '#000000', '#FFFFFF'), /stroke-width="3.3"/);
  // folder: 50 box shown at 46 -> 3.26.
  assert.match(iconSvg('folder', '#000000', '#FFFFFF'), /stroke-width="3.26"/);
  for (const name of Object.keys(ICONS)) {
    const [w, h] = ICONS[name];
    const sw = Number(/stroke-width="([\d.]+)"/.exec(iconSvg(name, '#000000', '#FFFFFF'))?.[1] ?? 3);
    assert.ok(Math.abs(sw * nominalSize(name) / Math.max(w, h) - 3) < 0.02, `${name} draws 3 px at its nominal size`);
  }
});

test('generated icons are up to date', () => {
  const dir = mkdtempSync(join(tmpdir(), 'kk-icons-'));
  try {
    generate(dir);
    const want = readdirSync(dir).sort();
    assert.deepEqual(readdirSync(ASSETS).sort(), want, 'run: node tools/gen-icons.mjs');
    for (const f of want) assert.equal(readFileSync(join(ASSETS, f), 'utf8'), readFileSync(join(dir, f), 'utf8'), f);
    assert.equal(want.length, NAMES.length + DISABLED_ICONS.length, 'ink for every icon, grey only for the disabled set');
    assert.ok(want.every((f) => !f.includes('EEEEEE')), 'no paper-grey variants');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
