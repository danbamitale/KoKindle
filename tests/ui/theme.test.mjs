import test from 'node:test';
import assert from 'node:assert/strict';
import * as T from '../../extension/kokindle/ui/theme.mjs';

const { UNIT_PX, px, color, type, size, border, space, grid, list, region, font, keyboard, tile } = T;
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test('UNIT_PX is a constant', () => {
  assert.equal(UNIT_PX, 1860 / 1035.4);
});

test('px is exact, no rounding', () => {
  assert.equal(px(0), 0);
  assert.equal(px(112), 112 / UNIT_PX);
  near(px(UNIT_PX), 1);
});

test('five-tile row spans exactly 1764 px', () => {
  near((5 * px(288) + 4 * grid.columnGap) * UNIT_PX, 1764);
  near(grid.columnGap * UNIT_PX, 81);
  near(region.contentWidth * UNIT_PX, 1764);
});

test('every color is on the 16-level grey ramp', () => {
  assert.deepEqual(Object.keys(color).sort(), [
    'disabled', 'fill', 'ink', 'input', 'onInk', 'paper', 'progressTrack', 'rule', 'ruleStrong', 'textSecondary',
  ]);
  for (const [name, v] of Object.entries(color)) {
    const m = /^#([0-9A-F]{2})([0-9A-F]{2})([0-9A-F]{2})$/.exec(v);
    assert.ok(m, `${name} format`);
    assert.equal(m[1], m[2], name);
    assert.equal(m[2], m[3], name);
    assert.equal(parseInt(m[1], 16) % 0x11, 0, name);
  }
  assert.deepEqual([color.rule, color.ruleStrong, color.disabled, color.fill], ['#BBBBBB', '#888888', '#888888', '#DDDDDD']);
  assert.equal(color.paper, '#FFFFFF');
  assert.equal(color.input, '#FFFFFF');
  assert.equal(color.onInk, '#FFFFFF');
});

test('borders are at least 3 px', () => {
  for (const [name, v] of Object.entries(border)) {
    assert.equal(typeof v, 'number', name);
    assert.ok(v >= px(3) - 1e-12, name);
  }
  near(border.rule * UNIT_PX, 3);
  near(border.tabUnderline * UNIT_PX, 6);
  near(border.selectedUnderline * UNIT_PX, 6);
  near(border.field * UNIT_PX, 4);
  near(border.generatedCover * UNIT_PX, 3);
  near(border.folderTile * UNIT_PX, 3);
});

test('fonts', () => {
  assert.equal(font.ui, 'Amazon Ember');
  assert.equal(font.uiMedium, 'Amazon Ember Medium');
  assert.equal(font.cover, 'Bookerly');
});

test('type tokens: weights 400/500/600 only, 500 and 600 on the Medium face, measured pitch', () => {
  const names = ['hero', 'screenTitle', 'formTitle', 'dialogTitle', 'actionLabel', 'input', 'rowTitle', 'authorRowTitle', 'tab',
    'tabCurrent', 'button', 'textButton', 'tileTitle', 'caption', 'meta', 'coverAuthor', 'generatedCoverTitle',
    'sectionTitle', 'letterHeader'];
  for (const n of names) {
    assert.ok(type[n], n);
    assert.equal(typeof type[n].fontSize, 'number', n);
    assert.equal(typeof type[n].pitch, 'number', n);
    assert.ok(type[n].pitch > type[n].fontSize, n);
    assert.equal(type[n].lineHeight, undefined, `${n}: runtime ignores lineHeight`);
    assert.equal(type[n].fontWeight, '400', `${n}: weight is chosen by family, never Bold`);
    assert.ok([font.ui, font.uiMedium, font.cover].includes(type[n].fontFamily), n);
  }
  for (const gone of ['tabSelected', 'buttonPrimary', 'tag', 'seriesBadge', 'countBadge', 'tileMeta', 'statusText']) {
    assert.equal(type[gone], undefined, gone);
  }
  const size = (n) => type[n].fontSize * UNIT_PX;
  const family = (n) => type[n].fontFamily;
  near(size('hero'), 60);
  assert.equal(family('hero'), font.uiMedium);
  near(size('screenTitle'), 50);
  assert.equal(family('screenTitle'), font.uiMedium);
  near(size('formTitle'), 44);
  near(size('dialogTitle'), 40);
  near(size('actionLabel'), 38);
  near(size('input'), 38);
  assert.equal(family('input'), font.ui);
  near(size('rowTitle'), 34);
  assert.equal(family('rowTitle'), font.uiMedium);
  assert.equal(type.rowTitle.maxLines, 1);
  near(size('authorRowTitle'), 36);
  near(size('tab'), 34);
  assert.equal(family('tab'), font.ui);
  assert.equal(family('tabCurrent'), font.uiMedium);
  near(size('button'), 34);
  assert.equal(family('button'), font.uiMedium);
  near(size('textButton'), 32);
  assert.equal(family('textButton'), font.ui);
  near(size('tileTitle'), 30);
  assert.equal(family('tileTitle'), font.uiMedium);
  assert.equal(type.tileTitle.maxLines, 2);
  near(size('caption'), 26);
  assert.equal(type.caption.color, 'textSecondary');
  near(size('meta'), 28);
  assert.equal(type.meta.color, 'textSecondary');
  near(size('coverAuthor'), 22);
  assert.equal(family('coverAuthor'), font.ui);
  assert.equal(type.coverAuthor.color, 'textSecondary');
  near(size('generatedCoverTitle'), 34);
  assert.equal(family('generatedCoverTitle'), font.cover);
  assert.equal(type.generatedCoverTitle.maxLines, 6);
  near(size('sectionTitle'), 34);
  near(size('letterHeader'), 30);
  // Measured pitches: Ember 34/28/26 and Medium 34/30.
  near(type.tab.pitch * UNIT_PX, 44);
  near(type.meta.pitch * UNIT_PX, 36);
  near(type.caption.pitch * UNIT_PX, 34);
  near(type.tileTitle.pitch * UNIT_PX, 37);
  near(type.button.pitch * UNIT_PX, 42);
  assert.equal(type.meta.letterSpacing, undefined);
});

test('size, space, list, grid', () => {
  const chk = (v, want) => near(v * UNIT_PX, want);
  chk(size.tap, 112);
  chk(size.tabHeight, 100);
  chk(size.headerRow, 112);
  chk(size.icon, 40);
  chk(size.iconButton, 112);
  chk(size.selectedIconButtonHeight, 100);
  chk(size.textButton, 112);
  chk(size.cover.width, 288);
  chk(size.cover.height, 430);
  chk(size.progressBar.width, 288);
  chk(size.progressBar.height, 6);
  chk(size.listThumb.width, 84);
  chk(size.listThumb.height, 116);
  chk(size.folderTab.width, 108);
  chk(size.folderTab.height, 22);
  chk(size.listRow, 140);
  chk(size.searchRow, 156);
  chk(size.sectionHeader, 80);
  chk(size.letterHeader, 64);
  chk(size.statusLine, 88);
  chk(size.pager, 112);
  chk(size.formBar, 116);
  chk(space.contentTop, 40);
  chk(space.headerTop, 28);
  assert.equal(grid.columns, 5);
  assert.equal(grid.rows, 2);
  assert.equal(grid.itemsPerPage, 10);
  assert.equal(grid.columns * grid.rows, grid.itemsPerPage);
  chk(grid.rowGap, 56);
  chk(grid.tileGap, 12);
  assert.equal(list.rowsPerPage, 10);
});

test('region and keyboard', () => {
  near(region.height * UNIT_PX, 2112);
  near((region.screenBottom - region.screenTop) * UNIT_PX, 2112);
  near(region.rootPaddingTop * UNIT_PX, 16);
  near(region.rootPaddingBottom * UNIT_PX, 21);
  assert.equal(keyboard.screenTopPx, 1665);
  near(keyboard.regionTop * UNIT_PX, 1665 - 232);
});

test('tile height: cover, progress bar or spacer, 2 title lines, caption, 12 px gaps', () => {
  near(tile.gap * UNIT_PX, 12);
  near(tile.height, size.cover.height + size.progressBar.height + 2 * type.tileTitle.pitch + type.caption.pitch + 3 * tile.gap);
  near(tile.height * UNIT_PX, 430 + 6 + 74 + 34 + 36);
  // Series tiles reserve a second caption line.
  near(tile.seriesHeight - tile.height, type.caption.pitch);
});

test('page budget from the real blocks: 5 x 2 grid and 10 list rows fit', () => {
  const b = T.budget;
  // Header block: tabs 100 + rule 3, header row 28 + 112, content margin 40. Bottom: rule 3, pad 8, status 88, pager 112.
  near(b.header * UNIT_PX, 103 + 140 + 40);
  near(b.bottom * UNIT_PX, 3 + 8 + 88 + 112);
  near(b.content, region.height - b.header - b.bottom);
  near(b.content * UNIT_PX, 1618);
  for (const h of [tile.height, tile.seriesHeight]) {
    const gridH = grid.rows * h + (grid.rows - 1) * grid.rowGap;
    assert.ok(gridH <= b.content);
    assert.ok((b.content - gridH) * UNIT_PX >= 20, 'keep slack for edge rounding');
  }
  // The swipe hint (112 + its 3 px rule) is always reserved: two rows still fit the content left with it drawn.
  const left = b.content - (size.hint + border.rule);
  for (const h of [tile.height, tile.seriesHeight]) {
    assert.ok(grid.rows * h + (grid.rows - 1) * grid.rowGap <= left);
    assert.ok((left - (grid.rows * h + (grid.rows - 1) * grid.rowGap)) * UNIT_PX >= 20);
  }
  assert.ok(list.rowsPerPage * size.listRow <= b.content);
  assert.ok((b.content - list.rowsPerPage * size.listRow) * UNIT_PX >= 20);
  assert.ok(10 * size.searchRow <= b.content);
});

test('Batch B tokens: rail, suggestions, chips and the stepper keep the 112 px targets', () => {
  const chk = (v, want) => near(v * UNIT_PX, want);
  for (const n of ['rail', 'suggestionRow', 'chip', 'chipRemove']) chk(size[n], 112);
  chk(size.stepperValue, 200);
  chk(space.leadTop, 20);
  chk(space.railGap, 24);
  chk(space.chipGap, 16);
  near(type.railLetter.fontSize * UNIT_PX, 28);
  assert.equal(type.railLetter.fontFamily, font.ui);
  assert.equal(type.railCurrent.fontFamily, font.uiMedium);
  near(type.suggestionMatch.fontSize * UNIT_PX, 34);
  assert.equal(type.suggestionMatch.fontFamily, font.uiMedium);
  near(type.stepperValue.fontSize * UNIT_PX, 44);
  assert.equal(type.lead.color, 'textSecondary');
});

test('field Clear is a full 112 px target', () => {
  assert.ok(Math.abs(size.fieldClear * UNIT_PX - 112) < 1e-9);
});

test('folder and series tile geometry fills the 288 x 430 cell', () => {
  const chk = (v, want) => near(v * UNIT_PX, want);
  const { folderBox: f, folderTab: t, seriesBox: r, cover: c } = size;
  chk(f.width, 288);
  chk(f.height, 411);
  chk(f.top + f.height, 430);
  chk(f.top, 19);
  chk(t.height - f.top, 3);
  chk(r.width, 275);
  chk(r.height, 414);
  chk(r.backLeft, 13);
  chk(r.backLeft + r.width, 288);
  chk(r.frontTop + r.height, 430);
});

test('Readest screens tokens: toggle row, header, buttons, selected text button, code', () => {
  const chk = (v, want) => near(v * UNIT_PX, want);
  chk(size.toggleRow, 140);
  chk(size.readestHeader, 124);
  chk(size.statementWidth, 1200);
  chk(size.signInButton, 360);
  chk(size.useButton, 400);
  chk(size.notNowButton, 240);
  chk(size.browseButton, 440);
  chk(size.searchButton, 240);
  chk(space.codeSpacing, 14);
  near(type.textButtonCurrent.fontSize * UNIT_PX, 32);
  assert.equal(type.textButtonCurrent.fontFamily, font.uiMedium);
  near(type.readestCode.fontSize * UNIT_PX, 170);
  assert.equal(type.readestCode.fontFamily, font.uiMedium);
  assert.equal(type.readestCode.letterSpacing, undefined);
  // Ten library rows, the field and the pinned bottom fit under the 124 px header (boards: 10 rows, 1980 of 2112).
  const used = space.headerTop + size.readestHeader + space.sectionTop + type.fieldLabel.pitch + space.fieldLabelGap + size.field + space.listTop
    + list.rowsPerPage * size.listRow + border.rule + space.bottomPad + size.statusLine + size.pager;
  assert.ok(used < region.height);
});
