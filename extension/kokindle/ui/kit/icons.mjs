// Icon source: one stroke drawing per icon, taken from the redesign artboards (viewBox and stroke widths as drawn).
// tools/gen-icons.mjs bakes each (stroke, background) pair below into its own SVG, because the native Image
// paints an opaque white box and ignores backgroundColor. Pure data, no React.
import { color } from '../theme.mjs';

// [width, height, body, nominalSize?]. {c} is the stroke colour, {sw} the stroke width: baked so the line is 3 px at the
// nominal display size (default 40), see iconSvg. Shapes follow the quiet artboards.
const p = (d) => `<path d="${d}" fill="none" stroke="{c}" stroke-width="{sw}"/>`;
const folder = p('M3 6h16l5 6h23v28H3z');
const rect = (x, y, w, h) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="none" stroke="{c}" stroke-width="{sw}"/>`;

export const ICONS = {
  chevronLeft: [44, 44, p('M28 6 12 22l16 16')],
  chevronRight: [44, 44, p('M16 6l16 16-16 16')],
  chevronDown: [26, 18, p('M2 3l11 12L24 3'), 22],
  up: [44, 44, p('M6 28 22 12l16 16')],
  close: [40, 40, p('M6 6l28 28M34 6 6 34')],
  search: [40, 40, '<circle cx="16" cy="16" r="12" fill="none" stroke="{c}" stroke-width="{sw}"/>'
    + '<line x1="25" y1="25" x2="37" y2="37" stroke="{c}" stroke-width="{sw}"/>'],
  folder: [50, 44, folder, 46],
  newFolder: [50, 44, folder + p('M25 18v16M17 26h16'), 46],
  move: [50, 44, folder + p('M16 26h18M27 19l7 7-7 7'), 46],
  coverView: [44, 44, [[4, 4], [25, 4], [4, 25], [25, 25]].map(([x, y]) => rect(x, y, 15, 15)).join('')],
  listView: [44, 44, p('M4 9h36M4 22h36M4 35h36')],
  refresh: [34, 34, p('M29 17a12 12 0 1 1-4-9') + p('M27 2v8h-8'), 34],
  check: [40, 40, p('M5 21l10 10L35 9'), 36],
  // Artboard shape (RenameFile inline error): circle with a dot and a bar.
  warning: [36, 36, '<circle cx="18" cy="18" r="15" fill="none" stroke="{c}" stroke-width="{sw}"/>' + p('M18 16v10M18 9v3'), 36],
  rename: [52, 46, p('M8 40 38 10l6 6-30 30H8z'), 46],
  series: [52, 46, rect(4, 6, 12, 36) + rect(20, 6, 12, 36) + '<rect x="36" y="6" width="12" height="36" fill="{c}"/>', 46],
  authors: [52, 46, '<circle cx="26" cy="14" r="10" fill="none" stroke="{c}" stroke-width="{sw}"/>' + p('M6 44c2-12 10-17 20-17s18 5 20 17'), 46],
  plus: [44, 44, p('M22 6v32M6 22h32')],
  minus: [36, 36, p('M4 18h28'), 36],
  swipe: [56, 36, p('M14 6 4 18l10 12M42 6l10 12-10 12M4 18h48'), 52],
  settings: [44, 44, '<circle cx="22" cy="22" r="7" fill="none" stroke="{c}" stroke-width="{sw}"/>'
    + '<circle cx="22" cy="22" r="13" fill="none" stroke="{c}" stroke-width="{sw}"/>' + p('M35.0 22.0L41.5 22.0M31.2 31.2L35.8 35.8M22.0 35.0L22.0 41.5M12.8 31.2L8.2 35.8M9.0 22.0L2.5 22.0M12.8 12.8L8.2 8.2M22.0 9.0L22.0 2.5M31.2 12.8L35.8 8.2')],
  power: [44, 44, p('M14 10a15 15 0 1 0 16 0') + p('M22 4v16')],
  backspace: [64, 44, p('M20 4h40v36H20L4 22z') + p('M30 14l16 16M46 14 30 30'), 56],
};

// Baked variants: ink on paper for every icon, grey (disabled) on paper only for the icons a disabled control draws:
// action rows (move, rename, series, authors, chevronRight), Refresh, the picker's Up and the stepper's plus/minus.
// A disabled icon outside this list needs adding here. White on ink is the ink-on-white file inverted (colorScheme="dark").
export const DISABLED_ICONS = ['move', 'rename', 'series', 'authors', 'chevronRight', 'refresh', 'up', 'plus', 'minus'];
export const VARIANTS = [
  [color.ink, color.paper],
  [color.disabled, color.paper],
];
export const variantsOf = (name) => VARIANTS.filter(([stroke]) => stroke !== color.disabled || DISABLED_ICONS.includes(name));

// Display size (device px) at which the baked stroke is 3 px.
export const nominalSize = (name) => ICONS[name]?.[3] ?? 40;

const hex = (c) => c.slice(1).toUpperCase();
export const fileName = (name, stroke, bg) => `${name}_${hex(stroke)}_${hex(bg)}.svg`;

// A View draws grey v as panel level round(v / 17); an image reaches the panel at v / 16, so a grey baked as v dithers
// against the View fill. Bake level x 16 instead (#DDDDDD is level 13: #D0D0D0 draws as one solid level 13).
// Black and white are already exact, which is why icons on the white paper need no tuning.
export function panelHex(c) {
  const v = parseInt(c.slice(1, 3), 16);
  if (v === 0 || v === 255) return c.toUpperCase();
  const g = (Math.round(v / 17) * 16).toString(16).toUpperCase().padStart(2, '0');
  return `#${g}${g}${g}`;
}

// Square viewBox, icon centred, so every icon lays out as size x size. Colours are theme hex (see panelHex).
export function iconSvg(name, stroke, bg) {
  const [w, h, body] = ICONS[name];
  const s = Math.max(w, h);
  const sw = Number((3 * s / nominalSize(name)).toFixed(2));
  const g = w === h ? body : `<g transform="translate(${(s - w) / 2} ${(s - h) / 2})">${body}</g>`;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${s}" height="${s}" viewBox="0 0 ${s} ${s}">`
    + `<rect width="${s}" height="${s}" fill="${panelHex(bg)}"/>${g.replaceAll('{c}', panelHex(stroke)).replaceAll('{sw}', sw)}</svg>\n`;
}

const has = (name, stroke, bg) => variantsOf(name).some(([s, b]) => s === stroke && b === bg);

// Package path of the file to show and whether to invert it; null when no baked file matches.
export function iconFile(name, stroke, bg) {
  if (!ICONS[name]) return null;
  const s = stroke.toUpperCase();
  const b = bg.toUpperCase();
  if (s === color.onInk && b === color.ink) return { file: `assets/icons/${fileName(name, color.ink, color.paper)}`, dark: true };
  return has(name, s, b) ? { file: `assets/icons/${fileName(name, s, b)}`, dark: false } : null;
}
