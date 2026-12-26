# Reading positions and sync

What KoKindle relies on, and how it was found out. Tested on the emulator and a Kindle Scribe 2 with firmware 5.19.6, in November and December 2026. None of this is documented by Amazon, and servers can change.

## The stock reader's position

- **Read it:** the reader's `.mbs` or `.azw3f` file, in the book's `.sdr` folder, holds the last position read (`lpr`). For KF8 and MOBI it is an offset into the book's text. Divided by the text length in record 0, it gives the percentage the reader shows.
- **Set it:** with a book open, `lipc-set-prop com.lab126.kppReader gotoPosition <n>` moves the reader to offset `n`, without reopening the book.
- **PDF does not work:** the reader turns a PDF into a KFX container whose positions are not page numbers, and `gotoPosition` does not move it.

## KOSync

- **Document id:** KOReader's partial MD5 of the file. It samples up to 1024 bytes at offsets 0, 1024, 4096 and so on, four times further each time, up to 1 GiB. Two apps sync a book only when their files are identical.
- **Login:** `x-auth-user`, and `x-auth-key` with the MD5 of the password. An unknown document answers `200 {}`, not 404.
- **Position:** KOReader and Readest exchange CRe XPointers, for example `/body/DocFragment[25]/body/section/h2/text().0`.
  - An XPointer to a chapter only (`/body/DocFragment[25]`) is ignored by both, even with a percentage.
  - When the XPointer resolves, both follow it, not the percentage.
- **MOBI:** KOReader treats a MOBI as one document and sends `/html/body/body/p[37]/text().95`. There is no `DocFragment`, and `body` is doubled.
- **So KoKindle keeps a position map.** The converter records, for each block element of the book, its path and its text offset. A position is exact to the paragraph.

### crosspoint-sync

- It returns the newest row across devices, and drops an update that goes backward, although it answers 200.
- `DELETE /api/v1/progress/{document}` removes the whole book for every device: progress, bookmarks and clippings. KoKindle never sends it.

## Highlights on firmware 5.19

- `My Clippings.txt` and `.azw3r` are not used for new highlights.
- They are in SQLite: `/mnt/us/system/ksdk/.annotations/<account>/ksdk_annotation_v1.db`, table `nonsyncable_annotations`, with `dataset = 1`. The folder is named `anonymous` on a Kindle that is not registered.
- `start_position` and `end_position` hold a `shortPosition`, a KF8 text offset. The end is inclusive.
- A row has no text. KoKindle reads the text from its converted copy.
- The offsets count each fragment inside its skeleton's body, so a skeleton's closing tags come after its fragments.

## Readest

The source was read as a protocol reference only. Readest is AGPL-3.0, and none of its code is copied.

- **Device API:** `https://web.readest.com/api/crosspoint/` has KOSync, the book list, download links, clippings and reading sessions.
- **Sign-in:** `POST /api/auth/device/code` returns a code for the user, and `POST /api/auth/device/token` is polled until it is approved. It gives a device key, or with `grant: "session"` a full session.
- **List:** `GET /books` returns only EPUBs that are in the cloud, and one row more than `per_page` when there is another page.
- **Download:** `GET /books/{hash}` returns a signed link that is valid for 30 minutes.
- **Upload** needs the full session: `POST /api/storage/upload` returns a signed link for the file, and `POST /api/sync` adds the book.
- **`GET /api/storage/list`** returns keys that start with the account id: `<account-id>/Readest/Books/<hash>/<hash>.epub`.

## The Kindle's storage

`/mnt/us` refuses links and renames between `kokindle/` and `documents/`. Downloads are therefore staged in a hidden folder inside `documents/`.
