# KoKindle redesign: implementation spec (quiet 4-up revision)

For the KoKindle React Native (react-kindle) app.
The screens were drawn as artboards that are not in this repository. Artboard file names are given per screen.
Values: `tokens.json` in this folder. This file refers to tokens as `color.rule`, `size.cover`, etc. Raw px are device px on a Kindle Scribe 2 (1860 × 2480, 300 ppi) and can be used directly as React Native numbers.

> **Change, 2026-11-25.** `color.paper` is now `#FFFFFF` (the runtime `Image` box is opaque white, so white icons on white blend exactly), and the cover grid is **5 columns x 2 rows = 10 per page**: cover 288 x 430, column gap 81 (space-between), progress bar 288 x 6, folder tile box 288 x 411 with a 108 x 22 tab, series collage 275 x 414 with the outline offset 13. Where this file still says 4 covers, 8 per page, 348 x 520, 130 x 26, 348 x 497 or 332 x 500, the numbers in `theme.mjs` and `tokens.json` win. Paper `#EEEEEE` mentions mean white now.

> **Change, 2026-12-26.** The tab bar has **six tabs**: Recent, Latest, Folders, Series, Authors, Library, then the gear. The top folder is now called `Folders`; `Library` is the tab with every book. Where this file still says four tabs, or uses `Library` for the top folder, this note wins.

**Revision note (2026-11-25).** Feedback on the first version: cover view too busy, 6 per row too many, type too heavy, UI busy overall. This revision changes: 4 covers per row (8 per page, was 18); weights capped at 600; no bordered buttons, count badges or NEW/UP NEXT tags; one hairline rule instead of boxes; progress as a thin bar plus caption.

---

## 0. Rules (apply everywhere)

1. **Owned region only.** Draw nothing in the status bar, the "Search Kindle" bar or the footer. KoKindle's root view: `paddingHorizontal: 48`, top at y 232, bottom at y 2344 (`region`, height 2112).
2. **Quiet by default.** Controls are text or icons with no border or fill. Separate things with whitespace first, then a 3 px `color.rule` hairline. Black fill is reserved for three things: the **one primary button** on a screen, the **Opening/Preparing** status state, and the black tab on folder tiles. The current tab and the selected view toggle use a 6 px black underline.
3. **E-ink.** No animation, transitions, scrolling, opacity fades or shadows. Content is paged: never let a page overflow; compute items per page.
4. **Type weights:** 400, 500 or 600 only (`type.maxWeight`). No bold, no extra-bold, no ALL-CAPS labels (one exception: the small `CONTINUE READING` eyebrow on Recent, letter-spaced 2).
5. **Greys:** only `color.*` tokens (all on the 16-level ramp). State is never shown by a grey tint alone.
6. **Lines:** minimum 3 px. Only inputs (4 px) and generated covers / folder tiles / stepper buttons (3 px) have borders; everything else uses rules.
7. **Corners:** square. The only rounded shape on screen is the native search bar.
8. **Tap targets:** every tappable element has a ≥ 112 × 112 tap area (`size.tap`) even where its glyph is ~40 px. Use `hitSlop` or padding; the layouts already leave room. Known exceptions: see §7.
9. **Dialogs replace the page** (native widgets draw above everything). A dialog hides the tab bar and shows a form bar or dialog bar (§2.4).
10. **Fonts:** the device can't load web fonts. Use the built-in UI sans (likely Amazon Ember) everywhere and the built-in serif (likely Bookerly) only for generated covers. Design for ≥ 5% wider text: tile titles `numberOfLines={2}`, row titles `numberOfLines={1}` with tail ellipsis, never size a box to exactly fit text.
11. **Copy:** sentence case. Captions: `New`, `Read`, `18% read`, `Up next`, `#2.5`.
12. **react-kindle mapping:** use `Text`, `TextInput`, `ActivityIndicator`. Primary button = react-kindle `Button` (black-filled). Everything else (text button, icon button, tab, toggle) is a touchable `View` + `Text`/icon; don't use the outlined Button variant.

---

## 1. Navigation map

```
Tabs (top level, tab bar visible)
├─ Recent ................................ Recent.dc.html
├─ Folders
│   ├─ root "Library" .................... FoldersRoot.dc.html
│   └─ folder (any depth) ................ Main.dc.html (cover) / FolderList.dc.html (list)
│       └─ search results ................ SearchResults.dc.html
├─ Series
│   ├─ list .............................. SeriesList.dc.html
│   └─ series detail ..................... SeriesDetail.dc.html
└─ Authors
    ├─ list (A–Z) ........................ Authors.dc.html
    └─ author detail ..................... AuthorDetail.dc.html (cover) / AuthorDetailList.dc.html (list)

Dialogs (replace page, no tab bar)
├─ Book actions (long-press a book) ...... BookActions.dc.html
│   ├─ Move to… .......................... MovePicker.dc.html
│   ├─ Rename file ....................... RenameFile.dc.html
│   ├─ Set series ........................ SetSeries.dc.html
│   └─ Set authors ....................... SetAuthors.dc.html
├─ Folder actions (long-press a folder) .. BookActions layout without Open/progress: Move to…, Rename
├─ New folder ............................ NewFolder.dc.html
└─ Go to page (tap "Page X of Y") ........ GoToPage.dc.html

Shared components and states .............. Components.dc.html
```

Back/Close/Cancel return to the opening screen with its page number, view mode and sort restored.

---

## 2. Shared components

### 2.1 Tab bar
Full content width, equal text segments (six since 2026-12-26: Recent, Latest, Folders, Series, Authors, Library), each 100 tall, size 34/400, centred. A 3 px `color.rule` line runs under the whole bar. The current tab is 600 weight with a 6 px black underline (in place of the rule under that segment). No boxes, no black fill. Tapping the current tab returns to that tab's root.

### 2.2 Screen header (browse screens)
Row, height 112, `marginTop: 28` below the tab bar, gap 8, no rule beneath. Children in order:
1. **Back** icon (40 px glyph, 112 tap area), drawn 28 px outside the content edge so the glyph aligns with the left margin. Omitted at tab roots.
2. **Title block** (`flex: 1`): optional line above (28, `textSecondary`: breadcrumb such as `Folders`, `Series`, `Authors`, or a count such as `21 authors`) and the title (50/60, 600).
3. **View toggle**: two separate icon buttons, Cover (2 × 2 squares) and List (3 lines). The current one has a 6 px black underline (height 100). Not a segmented box.
4. **Sort** text button: `Title`, `Name`, `Number`, `Series`, `Last name`… (32/400) plus a small down chevron. Opens a native list.
5. **Search** icon button (folders, series, authors).
6. **New folder** icon button (Folders only).
No rule below the header; content starts `marginTop: 40`.

### 2.3 Status line + pager (bottom of every browse screen)
Pinned to the bottom (`marginTop: 'auto'`), with a 3 px `color.rule` line above and 8 px padding:
- **Status row**, height 88: left text 28/400 `textSecondary`; right **Refresh** text button (refresh icon + label, 112 tap height, drawn 20 px outside the edge).
- **Pager row**, height 112: `‹ Previous` (left) | `Page X of Y` (centre, taps open Go to page) | `Next ›` (right). All plain text buttons; disabled = `color.disabled` and not tappable. Swipe left/right in the content area = Next/Prev.
States of the status row are in §2.10.

### 2.4 Form bar and dialog bar
- **Form bar** (Rename, Set series, Set authors, New folder), height 116, 3 px `color.rule` below, padding-bottom 12: `Cancel` text button (left, width 200, 32/400) | title block (44/500 + 28 subtitle, `flex: 1`) | **primary** button right (`Save`, or `Create`), 112 tall, black fill, white 34/500, padding 0 48. Until the form is valid and changed the primary is disabled: no black fill, text in `color.disabled` on paper, not tappable.
- **Dialog bar** (Book actions, Move picker, Go to page): Close (✕ icon, 112 tap) left, title 40/500, context right (28 `textSecondary`), 3 px rule below.

### 2.5 Book tile (cover view)
Column, gap 12, width 288. In order:
1. **Cover** 288 × 430. Real image: `resizeMode="cover"`, no border. No badges or text over it other than what's on the cover art.
2. **Progress bar** (only for in-progress books): 6 px × 288, track `color.progressTrack`, fill black. For New and Read books render an empty 6 px spacer so rows align.
3. **Title** 30/38, 500, max 2 lines.
4. **Caption** 26/34, `textSecondary`, one line: `New` | `Read` | `18% read`. In series and author-detail views it is prefixed by the number: `#2.5 · New`; the first unread book after the last read one in a series shows `#2.5 · Up next` instead of New.
**Generated cover** (no image): `color.fill` background, 3 px black border, content centred: title in the serif (34/42, 500, max 6 lines), author below it (22/400, `textSecondary`). No icon, no uppercase.
**Real/placeholder cover text**: bottom-aligned, title 32/38 500 then author 22/28 400, padding 28/26. (When a real cover image exists, show only the image.)
Tap opens the book; long-press opens Book actions.

### 2.6 Folder tile
Same cell. A black tab 108 × 22 at top-left; below it a 288 × 411 box (3 px black border, `color.fill`, padding 14) holding a 2 × 2 collage (gap 10) of the first four cover thumbnails (empty cells stay `color.fill`). Under it: title (30/500, 2 lines) and caption (`14 books`, `1 folder, 1 book`, `Empty`). No count badge. Tap opens; long-press opens folder actions.

### 2.7 Series tile
As the folder tile but without the tab: a second 3 px outline offset 13 px up-right behind a 275 × 414 collage box. Caption: `<author> · 6 books, 2 read` (single book: `<author> · 1 book`).

### 2.8 List row
Height 140, 3 px `color.rule` bottom line, gap 32, no horizontal padding: thumbnail 84 × 116 (flat `color.fill` if no cover) | text column (`flex: 1`): title 34/42 500 one line with ellipsis, subtitle 28/36 `textSecondary` one line | trailing caption 28 `textSecondary`: `62%`, `Read`, `New`, `Up next`, or `14 books` for folders (folders show a folder icon in place of the thumbnail). Author-detail rows add a leading 84 px column with `#2.5` (28, `textSecondary`). Author rows (Authors list): 36/500 name, chevron at the end. Search rows are 156 tall with the matched text at 600.

### 2.9 Section header (author detail, authors letters)
Row, 80 tall, 3 px `color.ruleStrong` line below, `marginTop: 28`: title 34/600 (`flex: 1`), count 28 `textSecondary`, chevron if it links (series header → Series detail). Authors letter headers: 64 tall, letter 30/600 aligned to the bottom, same line.

### 2.10 Status row states (same 88 px slot)
| State | Look | Text example | Clears |
|---|---|---|---|
| Idle | grey text + Refresh | `26 items · indexed 2 min ago` | – |
| Indexing | ActivityIndicator + text | `Indexing your library… 140 of 512` | when done → message |
| Message | check icon + text | `Moved "All Systems Red" to Martha Wells`, `Up to date: 22 books` | after 5 s → idle |
| Opening | **black fill**, white text + ActivityIndicator; blocks input | `Opening Dream Count…` / `Preparing Dream Count… converting EPUB` (first open) | when the reader opens |

### 2.11 Swipe hint (first use only)
On the first paged screen ever shown (persist `swipeHintSeen`). Drawn **under** the pager, height 112, 3 px rule above: double-arrow icon, `Swipe left or right to turn pages` (30/400), `Got it` text button (600). Tapping anywhere on it, or the first swipe, sets the flag and removes it. No animation.

### 2.12 Form field
Label 30/500 above (`marginTop` 32 from the form bar, 12 between label and box). Box height 120, 4 px black border, white fill, text 38/400, left padding 32. A clear (✕) button at the right (100 wide). The Rename field also has a read-only extension box at the right (170 wide, `color.fill`, text `textSecondary`). Helper/hint text 28/36 `textSecondary` below, no icon.
**Suggestion list** directly under a field: rows 112 tall, paper background, 3 px `color.rule` below each, icon + text (typed part 600) + trailing meta (28, `textSecondary`); the last row is `New <thing> "<typed>"` with a plus icon.

### 2.13 Keyboard zone
On form dialogs the native keyboard covers y ≥ `region.keyboardTop` (1440). Everything the form needs (bar, fields, suggestions, hints) sits above it. Form dialogs have no bottom pager or status row.

### 2.14 Empty state
Centred: folder outline icon (2 px stroke), `This folder is empty` (44/500), `Long-press any book and choose Move to… to put it here.` (30), `Back` text button and `New folder` primary.

---

## 3. Screens

Layout budget per browse page: tab bar 103 + header block 140 (28 + 112) + content + bottom block 211. Cover grid page = 2 rows of tiles, each ≈ 594 tall (430 cover + 12 + 6 + 12 + 76 title + 12 + 34 caption), row gap 56, top margin 40 → 1,464. List page = 10 rows × 140.

### 3.1 Recent: `Recent.dc.html`
- No header row. Under the tab bar (`marginTop: 36`): **Continue reading** block, height 420: cover 300 × 420 | column: eyebrow `CONTINUE READING` (28, letter-spacing 2, `textSecondary`), title 60/70 500, author 32 `textSecondary`, progress line (bar 520 × 6 + `41%` + `Opened today, 01:58`), then `Resume` (primary, 360 wide) and `Book actions` (text button).
- Section row: 3 px rule above, `Recently opened` (40/500) and the cover/list toggle (icons).
- One row of 5 recent books (excluding the one above), newest first. Status/pager standard.
- Empty: hide the block; show `Books you open appear here.`

### 3.2 Folders root: `FoldersRoot.dc.html`
Header: no Back, title `Library`, view toggle, sort `Title`, Search, New folder. Grid: folders first then loose books; 10 per page. Status: `4 folders, 8 books · indexed 2 min ago`.

### 3.3 Folder: `Main.dc.html` (cover) / `FolderList.dc.html` (list)
Header: Back, `Library` above the title, folder name, view toggle, sort (`Title`, `Author`, `Recently added`, `Progress`), Search (this folder and subfolders), New folder. Cover view: 10 per page. List view: 10 rows per page (folders first). Empty folder → §2.14.

### 3.4 Search results: `SearchResults.dc.html`
Back icon, then the query as an underlined text button with a search icon (tap = edit, opens the keyboard), `Clear` text button. Scope row: `In <folder>` (current, 600 + 6 px underline) | `Whole library`, and `6 results` at the right. Rows 156 (§2.8) with the matched text at 600 and the folder path as a third line. No results: `No results for "<q>"` + `Search whole library` when scoped to a folder.

### 3.5 Series list: `SeriesList.dc.html`
Header: no Back, `4 series` above `Series`, view toggle, sort `Name | Author | Progress`, Search. One-book series still shows as a series (tile caption `Brian Herbert · 1 book`). Status: `4 series · 12 books in a series`.

### 3.6 Series detail: `SeriesDetail.dc.html`
Header: Back, `Series` above the series name, view toggle, sort `Number | Title`, Search. Under the header: `Martha Wells · 6 books · 2 read` (30, `textSecondary`, `marginTop: 20`). Grid sorted by number (decimals allowed); captions carry `#n`. Status: `Numbers come from the book's series metadata`.

### 3.7 Authors list: `Authors.dc.html`
Header: no Back, `21 authors` above `Authors`, view toggle (list default), sort `Last name | First name | Books`, Search. Body: list column + **A–Z rail** (112 wide, 3 px rule on its left, 26 letters filling the height, 28/400). Current page's first letter: 600, underlined. Letters with no authors: `#BBBBBB`, disabled. Tap = jump to the page with that letter. List: letter headers (§2.9) + author rows (§2.8, one thumbnail, `Last, First`, `5 books · 1 series`, chevron). Pager label: `Page 1 of 3 · A–H`.

### 3.8 Author detail: `AuthorDetail.dc.html` / `AuthorDetailList.dc.html`
Header: Back, `Authors` above the author name, view toggle, sort `Series | Title`. No Search. Summary line (30, `textSecondary`): `8 books · 1 series · 2 read`. One section per series (§2.9, links to Series detail), books in number order with `#n` captions (Up next where it applies), then `Other books`. **Cover view paginates by rows**: page 1 shows the first series section (6 books = 2 rows), `Other books` goes to page 2 (status line hints `Next page: Other books (2)`). List view fits both sections on one page (10 rows incl. headers); if it overflows, repeat the section header with `(cont.)` on the continued page.

### 3.9 Book actions: `BookActions.dc.html`
Dialog bar: Close, `Book`, context = folder path. Card (`marginTop: 44`): cover 300 × 440 | column: title 56/66 500, author 34 `textSecondary`, detail lines (label 28 `textSecondary` in a 170 px column, value 32): Series, Progress, File; `Open book` primary (360) at the bottom. Action rows (`marginTop: 56`, 3 px rule above the list, each 130 tall with a rule below): icon | label 38/500 + current value 28 `textSecondary` | chevron: `Move to…`, `Rename file`, `Set series`, `Set authors`. No Cancel button (Close is the way out). Folder variant: no Open book/progress; actions `Move to…`, `Rename`.

### 3.10 Move picker: `MovePicker.dc.html`
Dialog bar: Close, `Move "<title>"`, context `Now in <path>`. Location row: Up icon (disabled `#BBBBBB` at root) + `Choose a destination` (28) above the current folder name (50/600). Folder rows (130 tall, rule below): folder icon, name 36/500, `3 subfolders` (28), `Current` caption on the item's present folder, chevron; tap navigates in. Footer (3 px rule, padding-top 28): `New folder here` text button, `Cancel` text button, primary `Move to <current folder>` (460 wide), disabled when the current folder is the item's own. Success → origin screen with status message `Moved "<title>" to <folder>`.

### 3.11 Rename file: `RenameFile.dc.html`
Form bar: Cancel | `Rename file` / `<title> · <author>` | Save. Field `File name` (base name only) with the read-only `.epub` extension box. Hint: `This renames the file on the Kindle, in <path>. The extension stays .<ext>.`; second line `Not allowed: / \ : * ? " < > |`. Validation: not empty, no forbidden characters, no clash in the folder (inline error replaces the hint, 28/600).

### 3.12 Set series: `SetSeries.dc.html`
Form bar: Cancel | `Set series` / `<title> · <author>` | Save. Field `Series` + suggestions (substring match, meta `6 books · next free #5`, last row `New series "<typed>"`). Hint: `Leave empty to take the book out of its series.` `Number in series (optional)`: `−` (112, 3 px border) | value 200 × 112 (44/500, 4 px border) | `+`; helper `Type 0.5 or 2.5 for novellas`. Picking a suggestion pre-fills the next free number.

### 3.13 Set authors: `SetAuthors.dc.html`
Form bar: Cancel | `Set authors` / `<title> · <series #n>` | Save. `Authors`: wrapping chips (112 tall, 3 px border): order number (30, `textSecondary`) + name 34/400 + ✕ (100). Order matters. `Add author` field + suggestions (`Martha Wells` meta `6 books`; `New author "<typed>"`); choosing appends a chip and clears the field. Hint: `Order is kept: author 1 is used for sorting and on covers. Saved as "<A> & <B>".` Valid = at least one author.

### 3.14 New folder: `NewFolder.dc.html`
Form bar: Cancel | `New folder` / `In <parent>` | **Create**. Field `Folder name` + forbidden-characters hint. Location row (3 px rules above and below, 120 tall): folder icon, `Inside` (28) over `Library › Test Library` (36/500), `Change…` text button (opens Move picker in choose-location mode). On create → open the new folder; message `Created "<name>"`.

### 3.15 Go to page: `GoToPage.dc.html`
Dialog bar: Close, `Go to page`, context `<scope> · <n> pages · now on <x>`. Centred column 840 wide: value 110/500 with a 4 px underline (180 tall) + `of <n>` (50); `First page` | `Last page` text buttons; 3 × 4 keypad, keys 150 tall with 3 px `color.rule` borders (digits 52/400): 1–9, ⌫, 0, `Go` (primary). Own keypad, never the native keyboard. Out of range disables Go.

---

## 4. Data and behaviour the redesign needs

| # | Need | Used by |
|---|---|---|
| D1 | Per-book reading percent, including converted EPUBs (fixes "EPUB" badge) | captions, bars |
| D2 | **NEW** `opened` flag (never opened → `New`) | captions |
| D3 | **NEW** last-opened timestamp | Recent block |
| D4 | Cover image or fall back to generated cover | tiles |
| D5 | Folder counts (items, subfolders) and first 4 covers | folder tiles, move picker |
| D6 | **NEW** Series aggregates: book count, read count, next free number, first author | series tile/detail, Set series |
| D7 | **NEW** Up next: first unread book with a number higher than the highest-numbered read book | captions |
| D8 | **NEW** Author sort by last name (`Last, First`; single-word names unchanged) | Authors |
| D9 | **NEW** Letter → page index for the A–Z rail | Authors |
| D10 | **NEW** Search scope toggle (folder vs whole library) | Search results |
| D11 | **NEW** Suggestions for series and authors (case-insensitive substring) | Set series, Set authors |
| D12 | **NEW** File-name validation and clash check | Rename, New folder |
| D13 | **NEW** `swipeHintSeen` flag; swipe gesture → page change | pager |
| D14 | Indexing progress (`n of m`) | status row |
| D15 | Remember view mode, sort and page per tab/screen | all |

---

## 5. Build order (suggested)

1. `theme.ts` exporting `tokens.json`.
2. Shared: TabBar, ScreenHeader, IconButton, TextButton, PrimaryButton, StatusRow (4 states), Pager, FormBar, DialogBar, FormField, SuggestionList, Chip.
3. Tiles/rows: BookTile (+ GeneratedCover), FolderTile, SeriesTile, ListRow, SectionHeader.
4. Paging helper: items per page from available height and item size (grid 8, list 10, sections by rows).
5. Screens: Folders (root, folder, list) → Book actions → Move picker → Rename → New folder → Series → Set series → Authors → Set authors → Recent → Search → Go to page.
6. Swipe hint and gestures last.

---

## 6. Acceptance checklist (per screen)

- [ ] Nothing drawn outside the owned region.
- [ ] No animation or scrolling; the last page renders correctly with partial content.
- [ ] Every tappable element has a ≥ 112 × 112 tap area.
- [ ] No line under 3 px; only `color.*` tokens; no weight above 600.
- [ ] No bordered buttons, count badges or NEW/UP NEXT tags anywhere.
- [ ] Tested with a font 5% wider: titles clamp or ellipsize, nothing clips.
- [ ] Generated cover shown for every book without an image.
- [ ] Back/Close/Cancel return to the previous screen at the same page, view and sort.
- [ ] Form dialogs: primary disabled until valid and changed; all controls above y 1440.
- [ ] Opening/Preparing status shows on every book open; a message shows after every move/rename/edit.

## 7. Open issues

- **Status row height** is 88 px (below 112); its Refresh button has a 112 px tap area, so only the text line is short.
- **Authors A–Z rail:** letters are ~57 px tall (26 in ~1500 px), below the minimum. Options: a two-column rail, letter groups (A–C, D–F…), or accept the exception.
- **Keyboard height** (~928 px from y 1440) is an estimate; measure on the emulator and adjust `region.keyboardTop`.
- **Placeholder data:** City of Bones and Witch King in the author-detail mockups are not from the test library.
- **Cover text** on real cover images is the cover art's own; the bottom-aligned title/author on the mockup covers is a stand-in.
