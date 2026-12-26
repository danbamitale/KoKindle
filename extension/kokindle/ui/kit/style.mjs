// Style helpers for kit parts. Pure, no React.
import { color, size } from '../theme.mjs';

const HEX = new Set(Object.values(color));

// Token name ('paper') or a theme hex; anything outside the palette is a bug.
export function tint(c) {
  // Own keys only ('toString' is not a colour). Hermes on 5.19.6 has no Object.hasOwn.
  if (Object.prototype.hasOwnProperty.call(color, c)) return color[c];
  const h = String(c).toUpperCase();
  if (HEX.has(h)) return h;
  throw new Error(`Not a theme colour: ${c}`);
}

// RN style from a theme.type token. Text paints its own opaque box, so the fill it sits on is required.
// letterSpacing is left out: the box is measured without it, so spaced text wraps and clips (kit screen, 5.19.6).
export function textStyle(token, { color: c, bg }) {
  if (!bg) throw new Error('textStyle needs bg');
  const s = { fontSize: token.fontSize, fontFamily: token.fontFamily, fontWeight: token.fontWeight };
  s.color = tint(c || token.color || 'ink');
  s.backgroundColor = tint(bg);
  return s;
}

// Tap targets are never under 112 px; undefined means the minimum.
export const atLeastTouch = (v) => Math.max(v ?? size.tap, size.tap);
