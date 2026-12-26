# Page-turn and background cost

## Kindle Scribe (about 400 books)

- **sqlite3 page query:** 0.04–0.2 s per exec. Merging prefetch queries would save at most ~0.1–0.3 s per turn; not done.
- **Indexer start-up:** Python imports took ~1 s. Lazy imports cut that to ~0.8 s.
  - Quick launch refresh: 1.7–2.3 s, against 3.0–3.9 s for a full scan.
- **Covers:** typically 1414 × 2200 px, ~490 KB, shown at 288 × 430.
  - Stored covers are now reduced by a power of two (≥ 480 px tall) with the firmware's djpeg/cjpeg.
  - Decoding 10 covers took 0.84 s before and 0.10 s after.
  - `covers/` shrank from 172 MB to 18 MB. The one-off migration scan took ~30 s.

## Emulator, Recent tab (5 covers + hero per page), Next/Prev × 3

| Build | e-ink updates per turn | Area | Time to update | KPPMainApp CPU per turn |
|---|---|---|---|---|
| before | 1 (one run had 2) | 0.85 screen | 1.06–1.71 s | 112–130 jiffies (avg 123) |
| after | 1 | 0.85 screen | 0.94–1.06 s | 91–122 jiffies (avg 107) |

- Idle KPPMainApp CPU over the same 8 s window is 0 jiffies, so all of it is turn work.
- Each page turn is already a single partial update, so "fewer redraws" has nothing left to win.
- Method: `qom-get` on `/machine/soc/hwtcon` counts `pipeline-triggers` and reads `last-update-*`. CPU is `/proc/<KPPMainApp>/stat` utime+stime, measured before the tap and 8 s after it.
