// Writes extension/kokindle/assets/icons/ from ui/kit/icons.mjs: one SVG per icon and baked (stroke, background) pair (see VARIANTS).
// Usage: node tools/gen-icons.mjs [outDir]. tests/ui/icons.test.mjs fails when the committed files are stale.
import { mkdirSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { ICONS, fileName, iconSvg, variantsOf } from '../extension/kokindle/ui/kit/icons.mjs';

export const DEFAULT_OUT = fileURLToPath(new URL('../extension/kokindle/assets/icons/', import.meta.url));

export function generate(outDir = DEFAULT_OUT) {
  mkdirSync(outDir, { recursive: true });
  // Stale files from renamed icons must not linger.
  for (const f of readdirSync(outDir)) if (f.endsWith('.svg')) rmSync(join(outDir, f));
  for (const name of Object.keys(ICONS)) {
    for (const [stroke, bg] of variantsOf(name)) writeFileSync(join(outDir, fileName(name, stroke, bg)), iconSvg(name, stroke, bg));
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) generate(process.argv[2] || DEFAULT_OUT);
