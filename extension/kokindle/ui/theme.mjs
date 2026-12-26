// Design tokens: pure data + functions, no React.
// Source: design/redesign/tokens.json, corrected by what was measured on the runtime (paper white, 5 columns).
// Raw values below are device px (Scribe 2, 1860x2480); exports are style units via px().

// Root view is 1035.4 units wide and draws 1860 px. Not PixelRatio, not Dimensions.
export const UNIT_PX = 1860 / 1035.4;

// No rounding here: the renderer rounds each edge to the nearest pixel, so exact values keep rows on 1764 px.
export const px = (devicePx) => devicePx / UNIT_PX;

const conv = (v) => {
  if (typeof v === 'number') return px(v);
  return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, conv(x)]));
};

export const color = {
  ink: '#000000',
  textSecondary: '#333333',
  rule: '#BBBBBB',
  ruleStrong: '#888888',
  disabled: '#888888',
  progressTrack: '#BBBBBB',
  fill: '#DDDDDD',
  paper: '#FFFFFF',
  input: '#FFFFFF',
  onInk: '#FFFFFF',
};

// Weight 500 is selected by family name. No Bold anywhere: 500 and 600 both use Medium.
export const font = {
  ui: 'Amazon Ember',
  uiMedium: 'Amazon Ember Medium',
  cover: 'Bookerly',
};

// Measured one-line pitch (device px) by size, per face. The runtime ignores lineHeight.
// Sizes 60, 50, 38, 32, 22 were not measured: they are interpolated between neighbours, rounded up (kit screen to confirm).
const PITCH = {
  regular: { 64: 82, 60: 77, 52: 66, 50: 64, 44: 56, 40: 52, 38: 50, 36: 47, 34: 44, 32: 42, 30: 39, 28: 36, 26: 34, 22: 29, 21: 27, 18: 24 },
  medium: { 64: 78, 60: 73, 52: 63, 50: 60, 44: 53, 40: 49, 38: 47, 36: 45, 34: 42, 32: 40, 30: 37, 28: 35, 26: 32, 22: 28, 21: 26, 18: 23 },
  bookerly: { 64: 85, 52: 70, 44: 59, 40: 54, 36: 49, 34: 46, 30: 40, 28: 38, 26: 35, 21: 29, 18: 25 },
};

// Sizes outside the table fall back to ~1.3 em. Extrapolated, not measured.
const pitchPx = (face, size) => PITCH[face][size] ?? Math.round(size * 1.3);

// weight 400 -> Ember; 500 and 600 -> Ember Medium. `cover`: Bookerly Regular (500 has no face of its own).
function t(sizePx, weight, opts = {}) {
  const { cover, ...rest } = opts;
  let face;
  let fontFamily;
  if (cover) [face, fontFamily] = ['bookerly', font.cover];
  else if (weight >= 500) [face, fontFamily] = ['medium', font.uiMedium];
  else [face, fontFamily] = ['regular', font.ui];
  return { fontSize: px(sizePx), fontWeight: '400', fontFamily, pitch: px(pitchPx(face, sizePx)), ...rest };
}

export const type = {
  hero: t(60, 500),
  screenTitle: t(50, 600),
  formTitle: t(44, 500),
  dialogTitle: t(40, 500),
  actionLabel: t(38, 500),
  input: t(38, 400),
  rowTitle: t(34, 500, { maxLines: 1 }),
  authorRowTitle: t(36, 500, { maxLines: 1 }),
  tab: t(34, 400),
  tabCurrent: t(34, 600),
  button: t(34, 500),
  textButton: t(32, 400),
  textButtonCurrent: t(32, 600),
  tileTitle: t(30, 500, { maxLines: 2 }),
  caption: t(26, 400, { color: 'textSecondary' }),
  meta: t(28, 400, { color: 'textSecondary' }),
  coverAuthor: t(22, 400, { color: 'textSecondary' }),
  generatedCoverTitle: t(34, 500, { cover: true, maxLines: 6 }),
  sectionTitle: t(34, 600),
  letterHeader: t(30, 600),
  cardTitle: t(56, 500),
  cardAuthor: t(34, 400, { color: 'textSecondary' }),
  detailValue: t(32, 400),
  fieldLabel: t(30, 500),
  metaStrong: t(28, 600),
  emptyBody: t(30, 400),
  lead: t(30, 400, { color: 'textSecondary' }),
  railLetter: t(28, 400),
  railCurrent: t(28, 600),
  chipName: t(34, 400),
  chipIndex: t(30, 400, { color: 'textSecondary' }),
  suggestion: t(34, 400),
  suggestionMatch: t(34, 600),
  stepperValue: t(44, 500),
  heroAuthor: t(32, 400, { color: 'textSecondary' }),
  heroPercent: t(30, 400),
  queryText: t(40, 500),
  resultCount: t(30, 400, { color: 'textSecondary' }),
  pageValue: t(110, 500),
  pageOf: t(50, 400),
  keypadDigit: t(52, 400),
  keypadGo: t(44, 500),
  hintText: t(30, 400),
  hintAction: t(32, 600),
  searchTitle: t(34, 400, { maxLines: 1 }),
  searchTitleMatch: t(34, 600, { maxLines: 1 }),
  readestCode: t(170, 600),
};

export const border = conv({
  rule: 3,
  tabUnderline: 6,
  selectedUnderline: 6,
  field: 4,
  generatedCover: 3,
  folderTile: 3,
  stepperButton: 3,
  minimum: 3,
});

export const size = conv({
  tap: 112,
  tabHeight: 100,
  headerRow: 112,
  icon: 40,
  iconButton: 112,
  selectedIconButtonHeight: 100,
  textButton: 112,
  cover: { width: 288, height: 430 },
  listThumb: { width: 84, height: 116 },
  folderTab: { width: 108, height: 22 },
  folderBox: { width: 288, height: 411, top: 19 },
  seriesBox: { width: 275, height: 414, backLeft: 13, frontTop: 16 },
  progressBar: { width: 288, height: 6 },
  listRow: 140,
  authorRow: 140,
  searchRow: 156,
  sectionHeader: 80,
  letterHeader: 64,
  statusLine: 88,
  pager: 112,
  formBar: 116,
  cancelWidth: 200,
  numberColumn: 84,
  rowGap: 32,
  collagePad: 14,
  collageGap: 10,
  statusIcon: 40,
  rowChevron: 40,
  sectionChevron: 36,
  actionRow: 130,
  moveRow: 130,
  field: 120,
  fieldClear: 112,
  extensionBox: 170,
  locationRow: 120,
  coverDialog: { width: 300, height: 440 },
  openButton: 360,
  moveButton: 460,
  detailLabel: 170,
  emptyIcon: 70,
  rail: 112,
  suggestionRow: 112,
  chip: 112,
  chipRemove: 112,
  stepperValue: 200,
  recentCover: { width: 300, height: 420 },
  recentBlock: 420,
  recentBar: { width: 520, height: 6 },
  bookActionsButton: 260,
  recentSectionRow: 96,
  scopeRow: 100,
  hint: 112,
  goColumn: 840,
  pageValueBox: 180,
  pageOfWidth: 200,
  keypadKey: 150,
  toggleRow: 140,
  readestHeader: 124,
  statementWidth: 1200,
  signInButton: 360,
  useButton: 400,
  notNowButton: 240,
  browseButton: 440,
  searchButton: 240,
});

export const space = conv({
  headerTop: 28,
  headerGap: 8,
  contentTop: 40,
  sectionTop: 28,
  bottomPad: 8,
  iconGap: 14,
  textButtonPadX: 20,
  primaryPadX: 48,
  backShift: 28,
  refreshShift: 20,
  formBarPadBottom: 12,
  afterBar: 32,
  statusGap: 20,
  cardTop: 44,
  cardGap: 56,
  actionsTop: 56,
  pickerTop: 28,
  pickerListTop: 24,
  footerTop: 28,
  hintTop: 20,
  hintGap: 12,
  detailRowGap: 14,
  detailTop: 28,
  fieldLabelGap: 12,
  locationTop: 40,
  footerGap: 16,
  fieldPad: 32,
  emptyTitleTop: 28,
  cardAuthorTop: 4,
  leadTop: 20,
  leadGap: 32,
  railGap: 24,
  chipGap: 16,
  chipPadLeft: 28,
  chipIndexGap: 8,
  chipNameGap: 12,
  suggestionPad: 32,
  suggestionGap: 24,
  stepperGap: 16,
  numberTop: 36,
  underlineGap: 4,
  recentTop: 36,
  recentGap: 56,
  recentTitleTop: 10,
  recentBarTop: 32,
  recentBarGap: 24,
  recentActionGap: 16,
  recentSectionTop: 44,
  recentSectionPad: 16,
  recentGridTop: 24,
  scopeTop: 20,
  scopeListTop: 12,
  queryPadX: 8,
  queryGap: 24,
  goTop: 72,
  goKeysTop: 28,
  goOfBottom: 30,
  goOfGap: 28,
  keypadGap: 16,
  swipeHintGap: 24,
  statementTop: 56,
  buttonTop: 40,
  codeTop: 28,
  waitTop: 48,
  browseTop: 36,
  toggleLabelPad: 18,
  toggleGap: 24,
  noteTop: 24,
  menuTop: 12,
  searchGap: 16,
  listTop: 20,
  codeSpacing: 14,
});

// Five covers a row: (1764 - 5 x 288) / 4 = 81 between columns.
export const grid = {
  columns: 5,
  rows: 2,
  itemsPerPage: 10,
  columnGap: px((1764 - 5 * 288) / 4),
  rowGap: px(56),
  tileGap: px(12),
};

export const list = { rowsPerPage: 10 };

// The root view spans screen y 216-2364; the owned region 232-2344 is that minus root padding.
export const region = {
  screenTop: px(232),
  screenBottom: px(2344),
  height: px(2112),
  paddingX: px(48),
  contentWidth: px(1764),
  rootPaddingTop: px(16),
  rootPaddingBottom: px(21),
};

// Native keyboard top measured at screen y 1665 (not the 1440 estimate); the view is not resized.
export const keyboard = {
  screenTopPx: 1665,
  regionTop: px(1665 - 232),
};

// Content budget inside the region. Header block 283 = tab bar 100 + rule 3, header 28 + 112, content margin 40.
// Bottom block 211 = rule 3, padding 8, status 88, pager 112.
const HEADER_PX = 100 + 3 + 28 + 112 + 40;
const BOTTOM_PX = 3 + 8 + 88 + 112;
export const budget = {
  header: px(HEADER_PX),
  bottom: px(BOTTOM_PX),
  content: px(2112 - HEADER_PX - BOTTOM_PX),
};

// Tile: cover, 6 px bar or spacer, 2 title lines, one caption line, 12 px between the four parts.
// A series caption (`Author · 6 books, 2 read`) does not always fit 288 px, so series tiles reserve a second line.
export const tile = {
  gap: grid.tileGap,
  height: size.cover.height + size.progressBar.height + 2 * type.tileTitle.pitch + type.caption.pitch + 3 * grid.tileGap,
  seriesHeight: size.cover.height + size.progressBar.height + 2 * type.tileTitle.pitch + 2 * type.caption.pitch + 3 * grid.tileGap,
};
