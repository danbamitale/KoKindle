# Using KoKindle

## The library

Open the **KoKindle** tab in the footer. The app opens straight from the saved index. It checks for changes only if the last scan was more than 10 minutes ago, and **Refresh** always checks.

The look is quiet and white: text buttons and icons without borders, thin grey rules, and black only for the one primary button on a screen, the Opening status and the folder tabs. The current tab and the selected view toggle are underlined. Nothing scrolls or animates, because the e-ink panel redraws whole pages.

- **Tabs:** Recent, Latest, Folders, Series, Authors and Library sit under the Kindle's own search bar. Tap the current tab to go back to its root.
- **Recent:** a "Continue reading" block for the book you opened last (**Resume** and **Book actions**), then the nine before it. KoKindle opens here, or on Folders if nothing has been opened yet. Books opened from KoKindle show up straight away; books opened from the stock Library show up after the next scan.
- **Latest:** the 50 books added most recently, newest first, in cover or list view. If the index is rebuilt from scratch, arrival dates are lost and the files' dates are used instead.
- **Folders:** your `/mnt/us/documents` tree, with a cover or list view and sorting set per folder. Store purchases are under **Kindle Store**.
- **Series** and **Authors:** grouped from book metadata, plus your edits. In a series, captions carry the number (`#2.5 · New`), and the first unread book after the last one you finished shows **Up next**. Authors are sorted by last name, with an A–Z rail in list view.
- **Library:** every book in one list, Kindle Store items included, with its author and folder. Sort by title, author, recently added or progress, or switch to cover view.
- **Pages:** cover view is 5 covers across and 2 rows, 10 per page. List view is 10 rows. The bottom of every browse screen has **Previous**, **Page X of Y** and **Next**. Swipe left or right on the content to turn pages too. Tap **Page X of Y** for **Go to page**, a number pad with First page and Last page. A one-line hint about swiping shows until you tap **Got it** or swipe once.
- **Status line:** the row above the pager shows when the index was last updated, and **Refresh**. After every edit it says what happened (`Moved "…" to …`). While a book opens it turns black: `Opening …`, or `Preparing …` for the first open of a book that needs converting.
- Every screen has **List view / Cover view**, and all but Recent and Latest have **Sort**. Folders remember these per folder. The other tabs and the books of a series or author remember one choice per screen. An author's books show series headers in a list sorted by series.
- Books without a cover image get a generated cover with the title and author.
- In cover view, folder, series and author tiles show up to 4 book covers. A folder's covers include books in its subfolders.
- **Search** (Folders, Series, Authors and Library): in a folder it finds books in that folder and its subfolders by title, author or file name, so from the top it searches everything. On Series and Authors it filters by name. In Library it finds any book. Case and Latin accents are ignored ("emile" finds "Émile"). **Clear** or **Back** returns to where you were.
- **Tap** a book to open it in the stock reader.
- **EPUB** books convert on the first tap ("Preparing …" in the status line, usually seconds) and open in the stock reader, at the cover. The converted copy is cached in `/mnt/us/kokindle/converted/`, so later opens are instant, and reading position is kept even if you move or rename the `.epub`. DRM-protected EPUBs are refused.
  - EPUBs convert to KF8 (`.azw3`): the book's CSS, images and links are kept, the cover comes first, and the reader's **Go To** lists the chapters.
  - The format follows the reader's saved state for the book, in `<id>.sdr`; the newest state file wins (`.azw3f` is KF8, `.mbs` is the older MOBI6 format). A book with no saved state gets KF8. A book last read as MOBI6 stays on MOBI6, so its place is kept: there is no automatic upgrade. The same holds for a book that has a MOBI6 copy and an `<id>.sdr` with no saved state in it, but no KF8 copy. A book last read as KF8 gets KF8 even if only a MOBI6 copy is left, because the MOBI6 copy would open at the start. A book last read as KF8 stays on KF8 and is rebuilt when its `.epub` changes or a new KoKindle version changes the KF8 version.
  - Files in `/mnt/us/kokindle/converted/` are named by the book's `<id>`, a hash of its content, not by its title. To find a book's `<id>`, open it and look for the newest files in that folder.
  - The folder is capped at 2 GiB. `KOKINDLE_CACHE_MAX_MB` sets another limit in MB (set it the same way as `KOKINDLE_KF8`, below). After each scan, KoKindle deletes all converted files of books that are no longer in your library: a removed book loses its saved reading position (`<id>.sdr`) at the next scan. After each scan and each open, while the folder is over the cap, it deletes the copies of the least recently opened books. Books opened or converted in the last 24 hours are kept. Each book's `<id>.sdr` is kept, so its reading position survives; the book is converted again on its next open.
  - To move a book read as MOBI6 to KF8, delete its `<id>.sdr`, and `<id>.mobi` too if you want the space back. **This loses the book's reading position.** KF8 is built on the next open.
  - If one book renders badly as KF8, keep it on the older format: delete its `<id>.azw3` and `<id>.sdr` (**this loses the reading position**) and write `fail-8-kf8` into its `<id>.kf8.version`. Without the marker, the next open builds KF8 again. The marker stops KF8 retries only until the `.epub` file is replaced or changed (newer than the marker), or a KoKindle version changes the KF8 version (the `8-kf8` in the marker). After that the format follows the saved state again: a book you read as MOBI6 while the marker held has MOBI6 state, so it stays on MOBI6; a book with no saved state gets KF8.
  - If KF8 conversion fails or is cut off (for example, a very large book times out), the book gets the older format on its next open, and KF8 is not retried until the `.epub`'s modified time or the KF8 version changes. A book last read as KF8 keeps being served its previous KF8 copy instead, so its position stays valid. A full disk or a read error is different: the previous copy opens if there is one, and the next open tries the conversion again.
  - `KOKINDLE_KF8=0` is an environment variable of the indexer. It makes EPUBs convert to the older format. Toggling it can reset the reading position of books already read in the other format, because both formats share the same `<id>.sdr`. Turning it back on serves a still-valid KF8 copy even if the newest state is MOBI6.
  - There is no setting for `KOKINDLE_KF8` or `KOKINDLE_CACHE_MAX_MB` in the app or its manifest, and the app does not pass them on. Over SSH or telnet, set them for one command, after the `cd` and `PYTHONPATH` lines in [Back up and restore](recovery.md#back-up-and-restore): `KOKINDLE_KF8=0 python3 -m kokindle_index convert <path.epub>`. This reaches only commands you run yourself, and scan and the cache cleanup read the variable too, so a convert run alone leaves the app's scans on the default. Every command the app starts first runs `. /mnt/us/.eink-sdk/control/env` (`extension/kokindle/data/commands.mjs`), so an `export KOKINDLE_KF8=0` line in that file would reach them. The file belongs to the eink-sdk and may be rewritten when the SDK is reinstalled: back it up first, add only that line, and remove it to go back. This route was not tested on a device.
  - Embedded fonts are kept in the file, but the 5.19 reader offers no "Publisher Font" for sideloaded KF8 (calibre's output behaves the same), so the reader's own fonts are used.
  - Very large EPUBs can take over a minute on first open: a 716 MB book took 91 s.
- **CBZ** comics work the same way: each image becomes one page, in natural file order (`p2` before `p10`).
- **Long-press** a book or folder for **Move to…**, **Rename**, **Set series** and **Set authors**. Store items allow only series and authors. Each edit is a form above the keyboard (the native one), with **Save** off until the input is valid and changed. **Cancel**, **Close** and **Back** return to the screen you came from, at the same page, view and sort.

## Progress sync (KOSync)

KoKindle can sync your place in EPUB and MOBI books with KOReader, Readest and other KOSync apps, through a KOSync server. How the pieces fit is shown in [architecture.md](architecture.md).

- **Set up:** tap the gear at the right end of the tab bar, then **Progress sync**. Enter the server address (default `https://sync.crosspointreader.com`), your username and password, and tap **Log in**. Only the md5 of the password is sent and stored.
  - **Test connection** checks the server and the login.
  - **Progress sync On/Off** turns sync on or off, and shows the last push or pull while on.
  - **Settings > Sync options > Sync automatically** turns the pull on open and the push on close on or off, whichever server syncs.
  - With sync not set up, opening a book starts no sync work at all.
- **What syncs:**
  - EPUBs read in KoKindle's KF8 format.
  - Sideloaded MOBI books, read from the MOBI's own text.
  - MOBI6 copies of EPUBs, CBZ, AZW3 and PDF do not sync. KOReader does not open AZW3, and the stock reader's PDF positions cannot be mapped.
- **Another copy of the same book:** when the server knows nothing about this file but has a book with the same title from another device, KoKindle offers once to link the two: **Link**, **Not now** or **Never**. **Book actions → Sync copy** shows or changes the link.
- **On open:**
  - KoKindle asks the server, in one indexer process together with the conversion check.
  - If another device is more than about a screen ahead, the book opens and jumps there ("Jumped to KOReader's position (19%)").
  - If the other device is behind, or this book's place on the Kindle is not known, a question comes first: **Jump back** (or **Jump there**) or **Stay**. It never moves backward by itself.
  - A slow or unreachable server never holds the book up for more than about 7 seconds.
- **On close:** when you leave the reader, KoKindle sends your position.
  - If the server is unreachable, the push is queued and retried at the next refresh.
  - **Stay** sends your position even when it is behind.
- **Book actions:** **Push progress** and **Pull progress** when sync is on. A pull says "Pulling progress…" and opens the book only when there is a position to jump to.
- **Paragraph level:** positions are exchanged as the start of a paragraph, so another device that echoes your position back does not count as a change.
- **crosspoint drops backward updates:** the crosspoint server keeps only the newest forward position and ignores a push that goes backward, so **Stay** does not lower the stored position there. Servers that keep every update do.
- **Readest as the server:** after signing in to Readest (below), KoKindle asks "Use Readest for progress sync?". The **Server: Readest** On/Off row (on the Readest page and on Progress sync) switches it later.
  - **Use Readest** (or **Server: Readest** On) sends progress to Readest's own KOSync endpoint, and keeps your other login to switch back to.
  - Signing out of Readest, or revoking the Kindle on readest.com, switches back to it.
  - With Readest as the server, pushes carry the book's title and author, so Readest links a Kindle copy to the book in your Readest library.
  - A book that is not in your Readest library has no progress there.
- **Credentials:** the server address, username and password key are stored in `/mnt/us/kokindle/kosync.json` on the Kindle's storage, readable over USB. The file is created with mode 0600, but the Kindle's FUSE storage does not enforce it.
- **Indexer commands:**
  - `kosync-login`, `kosync-push`, `kosync-pull`, `kosync-enable`, `kosync-status [--test]`, `kosync-candidates`, `kosync-link` and `kosync-source readest|custom`;
  - `open-prep` runs the open's conversion and pull in one process;
  - a push or pull never sends a DELETE.

## Readest

KoKindle can browse and download your Readest cloud library, and send books, highlights and reading time to it.

- **Sign in:** gear → **Readest** → **Sign in**. The Kindle shows a code. Open the link shown (`web.readest.com/link`) on any device while signed in to the Readest account you want, and enter the code.
  - No password is typed on the Kindle. The Kindle gets its own device key, stored in `/mnt/us/kokindle/readest.json`.
  - The code is good for 10 minutes. After that the screen asks you to sign in again.
- **Browse library:** your EPUBs in Readest's cloud, most recently read first, 10 rows a page, with search and Previous/Next. A book not on the Kindle ends with a **+**; one already there ends with a check. A book counts as on the Kindle when it has the same file hash.
- **Download:** tap the **+** or the row. The book goes to `documents/Readest/` and appears in KoKindle at once. Tap the check or the row of a book on the Kindle to open it.
  - Downloads are staged in the hidden `documents/.kokindle-downloads/` folder.
  - A name that is already taken gets ` (2)`.
  - Nothing on the Kindle is ever overwritten.
- **Sign out:** revokes the Kindle's key on Readest. If Readest was the progress-sync server, sync goes back to your other login.
- **Upload:** **Book actions > Upload to Readest** sends an EPUB to your Readest library. The first time, turn on **Allow uploads** on the Readest page: it is a second sign-in with a code, because Readest's device key cannot upload.
- **Highlights:** **Book actions > Send highlights** sends the highlights of a converted EPUB. **Send highlights when closing a book** does it by itself.
- **Reading time:** **Send reading time** sends how long you read when you close a book.
- Both switches are on the Readest page and are **on** until you turn them off.
- **Not supported:** MOBI and PDF, because Readest's device API lists EPUBs only.
- KoKindle uses the same web calls as Readest's own apps. They are not a public, stable API, so a change at Readest can break this.
- **Indexer commands:** `readest-signin-start`, `readest-signin-poll`, `readest-signout`, `readest-status`, `readest-books [--page=N] [--q=TEXT]` and `readest-download <id>`.
