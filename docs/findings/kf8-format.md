# KF8 format notes (writer specification)

Sources: the public MobileRead format notes, and black-box inspection of `.azw3` files made by calibre 9.19.0 (`ebook-convert in.epub out.azw3 --no-inline-toc --dont-compress`) from synthetic EPUBs (`tests/indexer/test_kf8_reader.py` builds them). No calibre source was read. All integers are big-endian. "Record N" is a PalmDB record index. Offsets in record 0 are from the start of record 0.

The test reader `tests/indexer/kf8_reader.py` decodes everything below and asserts the internal consistency rules marked **(checked)**.

## File layout (calibre's record order)

| # | Record | Notes |
|---|---|---|
| 0 | record 0 | PalmDOC header, MOBI header (264 bytes), EXTH, full name, 8192 NUL bytes |
| 1..T | text | all flows concatenated, 4096 bytes of text per record, plus trailing entries |
| T+1 | padding | 1 to 3 NUL bytes, only when needed: it makes the first INDX record start at a file offset that is a multiple of 4. Absent when already aligned (seen with text totals 672, 1004, 2672, 4672). `first_nonbook` points past it |
| | fragment INDX | header record, data record(s), CNCX record(s) |
| | skeleton INDX | header record, data record(s); no CNCX |
| | guide INDX | only when the OPF has a `<guide>`; header, data, CNCX |
| | NCX INDX | header, data, CNCX |
| | resources | images in `kindle:embed` order (first-reference order, plus the cover and a generated thumbnail), then `FONT` records |
| | FDST | |
| | FLIS, FCIS | |
| | EOF | `e9 8e 0d 0a` |

No `RESC`, `DATP` or `SRCS` record was produced in any variant tried (cover, guide, nested TOC, fonts, `page-progression-direction="rtl"`). Recommendation: write no RESC.

The header fields point at each INDX, so their order is probably free; copy calibre's order anyway.

## PalmDB header (78 bytes, then 8 bytes per record)

Same as MOBI6 (`mobi.py`): name (NUL-padded to 32), attributes 0, version 0, creation and modification time, type `BOOK`, creator `MOBI`. calibre writes the unique-ID seed as `2*N - 1` (N = record count) and next-record-list 0.

## Record 0

### PalmDOC header (0x00-0x0F)

| Off | Size | Value |
|---|---|---|
| 0x00 | 2 | compression: 1 none (`--dont-compress`), 2 PalmDOC (default). Reader handles both |
| 0x02 | 2 | 0 |
| 0x04 | 4 | text length: total uncompressed length of **all flows** |
| 0x08 | 2 | text record count |
| 0x0A | 2 | 4096 |
| 0x0C | 2 | encryption 0 |
| 0x0E | 2 | 0 |

### MOBI header (0x10-0x117, header length 264)

| Off | Size | calibre value | Meaning |
|---|---|---|---|
| 0x10 | 4 | `MOBI` | |
| 0x14 | 4 | 0x108 (264) | header length |
| 0x18 | 4 | 2 | MOBI type (book) |
| 0x1C | 4 | 65001 | UTF-8 |
| 0x20 | 4 | random | unique ID |
| 0x24 | 4 | **8** | file version |
| 0x28-0x4F | 4 each | 0xFFFFFFFF | orthographic, inflection, names, keys, extra 0-5 indexes |
| 0x50 | 4 | first INDX record | first non-book record (after the padding record) |
| 0x54 | 4 | offset | full name offset (in record 0) |
| 0x58 | 4 | length | full name length |
| 0x5C | 4 | 9 | locale (English) |
| 0x60 | 4 | 0 | input language |
| 0x64 | 4 | 0 | output language |
| 0x68 | 4 | **8** | min reader version |
| 0x6C | 4 | first resource record, 0xFFFFFFFF if none | `kindle:embed:0001` is this record |
| 0x70-0x7F | 16 | 0 | Huffman fields |
| 0x80 | 4 | 0x50, or 0x1050 when fonts are embedded | EXTH flags (0x40 = EXTH present). The 0x1000 bit's meaning is unknown. KoKindle copies calibre's values: 0x1050 when the book has fonts, else 0x50 (`kf8.py` `_record0`; `test_kf8_fonts.py` asserts 0x1050). Both values open on the emulator: 0x1050 from our writer and calibre, 0x50 in the acceptance runs |
| 0x84-0xA3 | 32 | 0 | |
| 0xA4 | 4 | 0xFFFFFFFF | |
| 0xA8 | 4 | 0xFFFFFFFF | DRM offset |
| 0xAC-0xBF | 20 | 0 | DRM count, size, flags; 8 unknown |
| 0xC0 | 4 | FDST record | **KF8.** MOBI6 (`mobi.py`) has first/last content record (2+2) here |
| 0xC4 | 4 | flow count | **KF8.** FDST entry count. `mobi.py` writes 1 here |
| 0xC8 | 4 | FCIS record | |
| 0xCC | 4 | 1 | FCIS count |
| 0xD0 | 4 | FLIS record | |
| 0xD4 | 4 | 1 | FLIS count |
| 0xD8-0xDF | 8 | 0 | |
| 0xE0 | 4 | 0xFFFFFFFF | SRCS record |
| 0xE4 | 4 | 0 | SRCS count |
| 0xE8 | 8 | 0xFFFFFFFF ×2 | |
| 0xF0 | 4 | 3 with an NCX, 1 without | extra data flags: bit 0 multibyte, bit 1 TBS (see Text records). calibre writes no TBS for a book with no NCX |
| 0xF4 | 4 | NCX INDX header record | 0xFFFFFFFF if no NCX |
| 0xF8 | 4 | fragment INDX header record | MobileRead: "chunk" index |
| 0xFC | 4 | skeleton INDX header record | |
| 0x100 | 4 | 0xFFFFFFFF | DATP record |
| 0x104 | 4 | guide INDX header record, or 0xFFFFFFFF | |
| 0x108 | 4 | 0xFFFFFFFF | |
| 0x10C | 4 | 0 | |
| 0x110 | 4 | 0xFFFFFFFF | |
| 0x114 | 4 | 0 | |

### EXTH (at 0x118)

`EXTH`, uint32 length (= 12 + records, **unpadded**), uint32 count, then records (uint32 type, uint32 length including these 8 bytes, data). calibre then pads with NULs to a multiple of 4, adding 4 when already aligned (seen: 4 after length 348, 3 after 421). `mobi.py` pads 0 to 3, which MOBI6 readers accept. Then the full name, then exactly 8192 NUL bytes to the end of record 0.

Types calibre writes, in its order:

| Type | Value | Notes |
|---|---|---|
| 524 | `en` | language |
| 503 | title | |
| 100 | author | one per creator |
| 108 | `calibre (9.19.0) [...]` | contributor |
| 113 | UUID | ASIN-like identifier |
| 112 | `calibre:<uuid>` | source |
| 501 | `EBOK` | cdetype |
| 106 | ISO date | |
| 204, 205, 206, 207 | uint32 202, 2, 9, 0 | creator software and version |
| 535 | `0730-890adc2` | creator build |
| 201 | uint32 0 | cover offset (resource index, 0-based). Only with a cover |
| 203 | uint32 0 | has fake cover = no. Only with a cover |
| 202 | uint32 1 | thumbnail offset. calibre generates a thumbnail image as resource 2. KoKindle generates none: it writes the cover's index (same as 201) |
| 129 | `kindle:embed:0001` | **KF8 cover URI**. Only with a cover |
| 116 | uint32 | start reading: absolute offset into the rebuilt text (the `<body` tag of the guide `text` file). Only when the OPF guide has `type="text"` |
| 125 | uint32 | resource count: images (with thumbnail) plus fonts |
| 131 | uint32 0 | written only when there is at least one resource (image or font). Meaning unknown. KoKindle writes it under the same condition and with the same value (`kf8.py` `_metadata`; `test_kf8.py`); the 5.19.6 reader opens such books without complaint |
| 528 | `true` | always written |
| 525 | `horizontal-rl` | only for an rtl spine |
| 527 | `rtl` | page progression; only for an rtl spine |

Not written: **121** (KF8 boundary; only joint MOBI6+KF8 files need it). A standalone KF8 needs no 121.

## Text records

- The uncompressed text is all flows concatenated (flow 0 HTML, then CSS flows). Record 0 text length covers all of it.
- Each record holds 4096 text bytes, then trailing entries, innermost first:
  1. multibyte entry (flag bit 0), the same as `mobi.py`: continuation bytes of a split character, then 1 byte with their count;
  2. TBS entry (flag bit 1): bytes ending in a size byte, read as a backward varint (bit 7 marks the leftmost byte; the size includes itself).
- Readers strip entries for flag bits 15..1 by their backward-varint size, then the multibyte entry by `(last & 3) + 1`.
- Observed TBS bytes: `86 88 02 84` (one record, two files); `82 88 a0 84`, `82 88 a1 80 85` ×8, `83 88 80 a4 02 86`, `82 88 b0 a8 85` (11 records). These encode which NCX/fragment index entries a record touches. Their semantics were not decoded.
- **Writer:** flags = 1 (multibyte only, no TBS), as MOBI6 does. Unproven against the format, proven against the device: firmware 5.19.6 (emulator) accepts it, both without an NCX and with one (see NCX index. With an NCX it lists and jumps in Go To and pages normally; the only extra log noise (`Could not create TOC iterator from position`) also appears for calibre's flags 3 output. No code writes TBS, and no device other than the 5.19.6 Scribe emulator has been tried.
- **Emulator result (no NCX):** flags = 1 renders and pages through both chapters of a two-file book (start_pos/end_pos advance 276-1758 ... 11645-13123, Chapter Two shown at 51%).

## FDST

```
'FDST' | uint32 12 (offset of the range table) | uint32 flow count | count × (uint32 start, uint32 end)
```

- Ranges are offsets into the uncompressed text; they tile it exactly (flow k end = flow k+1 start, last end = text length).
- Example: `FDST 0000000c 00000003 | 0 0x4bf | 0x4bf 0x640 | 0x640 0x6c0`.
- Flow 0 is the HTML. Flows 1.. are CSS, referenced from the HTML `<head>` as `<link rel="stylesheet" type="text/css" href="kindle:flow:0001?mime=text/css"/>`. calibre puts each file's `@page` and `@font-face` rules in their own small flow.

## FLIS and FCIS

FLIS is byte-identical to `mobi.py`'s `_flis()`.

FCIS differs from `mobi.py` (52 bytes, `L` = text length):

```
46 43 49 53 00 00 00 14 00 00 00 10 00 00 00 02 00 00 00 00 [L:4]
00 00 00 00 00 00 00 28 00 00 00 00 00 00 00 28 00 00 00 08 00 01 00 01 00 00 00 00
```

## File name (emulator, firmware 5.19.6)

The same KoKindle-written KF8 bytes were opened by path under two names:

- `kf8-step1.azw3`: renders; log `book_format value mobi8`, `Received position update ... {"end_pos":"1758","start_pos":"276"}`.
- `kf8-step1.mobi`: fails with "Unable to Open Item"; log `book_format value mobi7`, then `InvalidBookException: BookNotSupported` at `MobiFileHeaderSecure`.

The reader picks the parser from the extension, not the header. **The output must be named `.azw3`.**

## Content (emulator, `kf8_html` output of 4 EPUBs)

- Publisher CSS as flows renders: drop caps, small caps, indents, centred headings. One file with 60 inline-`<style>` flows also works.
- `kindle:pos` links work across files and back, including jumps into a 224 KB file held as a single fragment.
- A cover skeleton with `<img src="kindle:embed:0001…">` shows first, so EXTH 201/202/129 pointing at the cover is fine.
- **An `<svg><image xlink:href=…/></svg>` page is skipped.** The reader would not page back before the next file (start_pos 1758 = file 1). calibre drops such a cover page. `kf8_html` rewrites an SVG that only wraps one `<image>` into an `<img>`, and then the page shows.

## Variable-width integers

- **Forward varint** (INDX tag values, CNCX lengths): 7 bits per byte, most significant first; the **last** byte has bit 7 set. 0 is `80`, 408 is `03 98`.
- **Backward varint** (trailing entries): read the last up to 4 bytes; a byte with bit 7 set starts the value.

## Base-32

Digits `0-9A-V` (value 0-31), most significant first, zero-padded:

| Use | Width | Meaning |
|---|---|---|
| `kindle:pos:fid:XXXX:off:YYYYYYYYYY` | 4 / 10 | fragment index / byte offset (see Positions) |
| `kindle:embed:XXXX?mime=image/jpeg` | 4 | 1-based resource number: record `first_resource + n - 1` |
| `kindle:flow:XXXX?mime=text/css` | 4 | FDST flow index |
| `aid="…"` | unpadded | element ID, unique in the book |

calibre's `aid` values are `file_index * 1_000_000 + n` in base-32 (`0`..`4` in file 0, `UGI0` = 1000000 in file 1, `1T140` = 2000000 in file 2). Only uniqueness matters to the tables: fragment selectors reference the parent's aid. calibre puts `aid` on `<body>` and on every element in the body, including `<a>` and `<p>`.

## INDX (generic)

An index is one header record, then `n` data records, then `c` CNCX records.

### INDX record header (192 bytes, both kinds)

| Off | Header record | Data record |
|---|---|---|
| 0x00 | `INDX` | `INDX` |
| 0x04 | 0xC0 (header length) | 0xC0 |
| 0x08 | 0 | 0 |
| 0x0C | 0 | **1** |
| 0x10 | **2** | 0 |
| 0x14 | offset of this record's IDXT | offset of this record's IDXT |
| 0x18 | number of data records | number of entries in this record |
| 0x1C | 65001 | 0xFFFFFFFF |
| 0x20 | 0xFFFFFFFF | 0xFFFFFFFF |
| 0x24 | total entries (all data records) | 0 |
| 0x28-0x33 | 0 | 0 |
| 0x34 | number of CNCX records | 0 |
| 0x38-0xB3 | 0 | 0 |
| 0xB4 | 0xC0 (TAGX offset) | 0 |
| 0xB8-0xBF | 0 | 0 |

### Header record body

1. **TAGX** at 0xC0: `TAGX`, uint32 length (= 12 + 4 × rows), uint32 control-byte count (always 1 here), then 4-byte rows `(tag, values per entry, bit mask, end flag)`. The last row is `(0, 0, 0, 1)`: the end of the tags for control byte 0.
2. **Geometry**, one item per data record, back to back: the record's **last** entry name (1 length byte + bytes), then uint16 entry count in that record. One NUL pad to a multiple of 4 after the last item, not after each.
3. **IDXT**: `IDXT`, then a uint16 offset per geometry item (the offset of the item in this header record). Pad to a multiple of 4.

Two data records (skeleton index, 2500 entries), header record body from 0xD8:

```
0e SKEL0000002144 08 61  0e SKEL0000002499 01 63  00 00  IDXT 00 d8 00 e9
```

Header 0x18 = 2 (data records), 0x24 = 2500 (total entries), 0x14 = 0xFC (IDXT offset).

### Data record body

1. Entries from 0xC0. Each entry: 1 byte name length, name (ASCII), the control byte(s), then tag values as forward varints, in TAGX row order.
2. Pad with NULs to a multiple of 4.
3. `IDXT`, then a uint16 offset per entry. Pad to a multiple of 4.

### Control byte

For each TAGX row, `v = control_byte & mask`:

- `v == 0`: tag absent;
- otherwise, if `v == mask` and the mask has more than one bit set: a forward varint follows giving the byte length of the tag's values (not used by calibre here);
- otherwise: `v >> (lowest set bit of mask)` is the number of value groups; read `groups × values per entry` varints.

### CNCX

String records. Each string: forward varint byte length, then UTF-8 bytes. A tag value pointing into CNCX is `(cncx record number << 16) | byte offset in that record`. A string never crosses a record. Header 0x34 = number of CNCX records; they follow the last data record. calibre pads a CNCX record with NULs to a multiple of 4 (seen 1 byte). Example: `8b "Chapter One" 8b "Chapter Two"` gives offsets 0 and 12.

## Large books: splitting records

Observed with synthetic EPUBs of 300, 1200 and 2500 one-paragraph chapters, each with a flat NCX entry (the 2500-entry run used 70-byte labels):

| Index | 300 | 1200 | 2500 |
|---|---|---|---|
| fragment data | 1 record, 6536 B | 1, 26752 B | 1, 59152 B |
| skeleton data | 1, 9128 B | 1, 36128 B | **2**: 64488 B (2145 entries) + 10848 B (355) |
| NCX data | 1, 5428 B | 1, 21960 B | 1, 47304 B |
| NCX CNCX | 1, 5592 B | 1, 22892 B | **3**: 64500 + 64496 + 49896 B |

- IDXT offsets are uint16, so every INDX data record must stay under 64 KB. calibre fills a record until the next entry would not fit, then starts a new one. The largest records seen are 64488 B (INDX data) and 64500 B (CNCX). Their next items (32 B and about 72 B) would have made 64520 B and about 64572 B. Both results are consistent with a cap of 0xFC00 = 64512 bytes per record. The exact rule was not determined.
- **Writer recommendation:** split INDX data and CNCX records so each stays at or below 64512 bytes (record header and IDXT included). An entry or string never crosses records.
- Each data record has its own 192-byte header, entries, and IDXT. Its 0x18 holds its own entry count. The header record lists one geometry item per data record (see INDX).
- Committed oracle: `test_large_book_splits_index_records` (2200 chapters) exercises the multi-data-record and multi-CNCX paths.

## Skeleton index (header 0xFC)

TAGX: `(1, 1, 0x03, 0) (6, 2, 0x0C, 0) (0, 0, 0, 1)`. Control byte **0x0A**: each tag is written **twice**.

| Field | Value |
|---|---|
| name | `SKEL` + 10-digit decimal skeleton index (`SKEL0000000000`) |
| tag 1 | fragment count, written twice: `[n, n]` |
| tag 6 | (start, length) written twice: `[start, len, start, len]` |

- One skeleton per spine file.
- `start` is the byte offset in **raw** flow 0. Raw flow 0 is, per skeleton, the skeleton bytes followed by its fragments' bytes, so `skel[k+1].start = skel[k].start + skel[k].length + sum(its fragment lengths)` **(checked)**.
- The skeleton is the whole document with the body content removed. calibre writes an XML declaration, `<html xmlns=…>`, `<head>` with `<title>`, a `Content-Type` meta and the `kindle:flow` links, and `<body class=… aid="X"></body>`.

## Fragment index (header 0xF8)

TAGX: `(2, 1, 0x01, 0) (3, 1, 0x02, 0) (4, 1, 0x04, 0) (6, 2, 0x08, 0) (0, 0, 0, 1)`. Control byte **0x0F**.

| Field | Value |
|---|---|
| name | insert position, 10-digit decimal (`0000000392`) |
| tag 2 | CNCX offset of the selector `P-//*[@aid='X']`, X = aid of the parent element the fragment goes into |
| tag 3 | file number = skeleton index |
| tag 4 | sequence number = global fragment index (0, 1, 2, …) |
| tag 6 | (start, length): start is relative to the **end of the fragment's own skeleton** in raw flow 0, so it restarts at 0 for each file **(checked)** |

- **Insert position** is an absolute byte offset in the **rebuilt** text. The rebuilt skeleton k starts at the same offset as in raw flow 0, because the lengths are equal. calibre inserts just after the `<body …>` start tag.
- The reader inserts fragment bytes at `insert_pos - skeleton_start` and asserts that the result is in range **(checked)**.
- Long bodies are split into fragments of about 8 KB at element boundaries: 8102, 8181, 8100, 8100, 7651 bytes for a 40 KB chapter. All of them use the same parent selector, and `insert_pos[k+1] = insert_pos[k] + length[k]`.
- Entries are in global order; skeleton k owns the next `frag_count` entries.

## Positions and links

- All positions are byte offsets into the **rebuilt** flow 0 (UTF-8), the reader's `text`.
- `kindle:pos:fid:F:off:O` means `fragments[F].insert_pos + O`, with F the global fragment index (the same as tag 4) and O in bytes. **Confirms the controller's ruling**, with this precision: off is measured from the fragment's insert position.
- calibre picks the fragment that contains the target and points `off` at the `<` of the target element. Examples:
  - `#b` in file 1 gives `fid:0001:off:000000002V` (fragment 1 plus 95), which is `<p id="b" …>`.
  - `ch1.xhtml#sb` 7500 bytes into fragment 5 gives `fid:0005:off:00000007AC`.
  - A link to a whole file (no `#`) gives `off:0000000000` of the file's first fragment: its first body child, not `<body>`.
- Both fields are fixed-width (4 + 10 base-32 digits), so a link has the same length whatever its target. This allows the planned placeholder patching.

## NCX index (header 0xF4)

TAGX: `(1,1,0x01,0) (2,1,0x02,0) (3,1,0x04,0) (4,1,0x08,0) (21,1,0x10,0) (22,1,0x20,0) (23,1,0x40,0) (6,2,0x80,0) (0,0,0,1)`.

| Field | Meaning |
|---|---|
| name | entry index as uppercase hex, zero-padded to one width for the whole index: the hex digits of the largest index (entry count - 1), at least 2. By entry count: 20 entries: `00`…`13`; 256: `00`…`FF` (largest index 255); 257: `000`…`100`; 300: `000`…`12B`; 2500: `000`…`9C3`; 4096: `000`…`FFF` (largest index 4095); 4097: `0000`…`1000`. KoKindle: `kf8.py` `width = max(2, len(f"{len(entries) - 1:X}"))`. `test_kf8_ncx.py` pins 16, 256 and 257 entries and a 5000-entry index; the 4096/4097 boundary follows from the rule and has no test of its own |
| tag 1 | absolute position in the rebuilt text. For a whole-file entry this is the `<body` tag in the skeleton; for an anchor, the target element |
| tag 2 | length: up to the next entry with the same or smaller depth, in reading order, or to the end of flow 0 |
| tag 3 | CNCX offset of the label |
| tag 4 | depth, 0 = top level |
| tag 21 | parent entry index (children only) |
| tag 22 | first child entry index (parents only) |
| tag 23 | last child entry index (parents only) |
| tag 6 | (fid, off), as in `kindle:pos`. A whole-file entry is (first fragment of the file, 0) |

- Control bytes seen: 0x8F (no parent or children), 0xEF (parent: adds 22 and 23), 0x9F (child: adds 21).
- **Entry order is breadth-first.** All depth-0 entries come first in reading order, then the depth-1 entries, and so on. For `Part I {Sec A, Sec B}, Part II` the order is `00 Part I`, `01 Part II`, `02 Sec A`, `03 Sec B`. Part I has tags 22=2 and 23=3; the Secs have tag 21=0.
- Example lengths: Part I 877+40545 = Part II at 41422; Sec A ends at Sec B; Sec B ends at Part II.

### KoKindle's NCX

- `Kf8Book.ncx` is in reading order with TOC depths. The writer reorders it breadth-first and closes depth gaps: an entry's depth is its ancestor count, its parent the nearest earlier entry with a smaller TOC depth.
- Tag 2 (length) runs to the nearest later entry of the same or smaller depth whose position is greater than its own, else to the end of flow 0. For a TOC in reading order this is calibre's rule. Two cases from real books:
  - an out-of-order TOC still gets positive lengths, and an entry can then cover one listed before it (only later entries count);
  - duplicate targets (two TOC lines for one position, common when a dropped anchor maps to the file start) overlap with equal full length, which matches calibre (checked with its binary: A and B both at c1 get the same length, C follows).
- Labels are one line of at most 255 characters (longer TOC titles and fallback headings are cut); the writer rejects a CNCX string that cannot fit a record.
- An EPUB TOC entry whose file is not in the spine is dropped and takes no depth: its children rise to its level, not under an earlier unrelated entry.
- When the EPUB has no TOC, or every entry points outside the spine, `kf8_html` writes one depth-0 entry per spine file. The label is the text of the file's first non-empty `h1`-`h6`, else `Chapter N` (N = spine position, 1-based). The generated cover skeleton gets no entry.
- Emulator (firmware 5.19.6), extra data flags 1 (no TBS):
  - A 479-entry, 4-level TOC (40 files) lists in Go To with working expanders at each level.
  - Tapping a depth-2 entry ("Authorization", listed at location 883) opens the book at that heading, at Loc 883.
  - Page turns go forward and back after the jump (start_pos 132389, 134442, 136230, 138087, then back to 136230).
  - The reader reads the NCX for chapter progress: the log shows `NextTOCEntryPosition`, `NextTOCEntryLength`, `NextTOCEntryLevel` and "1 min left in chapter".
  - A fallback NCX (6 files, labels `Chapter 1`…, `Contents`, `About the Author`) lists and jumps the same way.
- **TBS is not needed for Go To or paging.** Opening the reader toolbar logs `[DocumentContextLegacy:ERROR] Could not create TOC iterator from position` three times. calibre's output of the same EPUB (flags 3, with TBS) logs the same three lines, so the error is not caused by the missing TBS.

## Guide index (header 0x104, optional)

TAGX: `(1, 1, 0x01, 0) (6, 2, 0x02, 0) (0, 0, 0, 1)`.

- name = guide type (`text`);
- tag 1 = CNCX offset of the title (`Start`);
- tag 6 = (fid, off).

calibre also writes EXTH 116 for a `text` reference. The spec skips the guide and EXTH 116; the new book opens at the top anyway.

## Resources

- Records from `first_resource`, contiguous, ending before FDST. Resource n (1-based) is record `first_resource + n - 1`, whatever it holds. The reader counts every record in that range, placeholders, empty records and RESC included, so `resources[n-1]` is `kindle:embed:n` by construction (tests pin this).
- Images are stored as JPEG, PNG or GIF bytes (calibre re-encoded the test JPEG). Fonts use `FONT` records.
- Order is first reference, not cover first. When `img.jpg` is referenced in chapter 1 and the cover image only by the OPF, the cover is resource 2; EXTH 129 says `kindle:embed:0002` and 201 says 1.
- With a cover, calibre adds a thumbnail resource. EXTH 201 and 202 are 0-based resource indexes.
- **KoKindle differs from calibre here.** The cover is always image 1 (`kf8_html` adds it before the spine, even when the first page already shows it), so EXTH 129 is `kindle:embed:0001` and 201 is 0. There is no thumbnail resource, so 202 equals 201 (`test_kf8.py::test_metadata_and_cover_exth`). The first-reference example above applies to calibre's output only. The 15 + 3 books of the acceptance runs used this layout.

### FONT record

```
'FONT' | uint32 decoded size | uint32 flags | uint32 data offset | uint32 XOR key length | uint32 XOR key offset | [key] | data
```

- flags: bit 0 = data is zlib-compressed (RFC 1950 with header, `78 da`); bit 1 = XOR-obfuscated.
- Without XOR, calibre writes `flags 1, data offset 24, key length 0, key offset 24`. This held for every synthetic font (104, 1028 and 4100 bytes, including non-font bytes).
- With XOR (seen only for a real macOS font, Geneva.ttf), calibre writes flags 3, key length 20 at offset 24, and data offset 44.
  - The first 1040 bytes of the stored (compressed) data are XORed with the key, repeating. Decoding: XOR, then inflate.
  - The trigger was not determined. It is not the embedding permissions: Chalkduster.ttf (OS/2 fsType 0, installable) was XORed too.
  - The reader's output was byte-identical to Geneva.ttf.
- **Uncompressed fonts (flags 0) were never observed.** calibre compresses even 104-byte fonts. **Recommendation:** write flags 1 (zlib, stdlib) and no XOR.
- calibre accepts arbitrary bytes as a font. It does not validate them and stores them unchanged.
- KoKindle embeds only TrueType/OpenType (`00 01 00 00`, `OTTO`, `true`); `ttcf` collections are skipped (never tried on the device), as are WOFF and unreadable zip members (encrypted, deflate64). An obfuscated font is accepted only when the deobfuscated bytes carry one of those signatures; the key is tried from the OPF unique identifier, then every other `dc:identifier`.
- CSS refers to fonts as `src: url(kindle:embed:0002)`, with no `?mime=`. Images in HTML get `kindle:embed:0001?mime=image/jpeg`.
- KoKindle writes flags 1 (level 9 zlib, `78 da`), no XOR, and numbers fonts after all images, as calibre does.

### Embedded fonts on the emulator (firmware 5.19.6)

- Books with FONT records open and page normally, from our writer and from calibre (exth flags 0x1050).
- **The embedded font is never applied.** The same text looks identical with and without the font, in calibre's output too, opened by path and from the library (cdetype EBOK and PDOC).
- The Aa > Font family list has no "Publisher Font" entry for either file. Public reports say Kindle firmware 5.13.5 made this option depend on KF8 metadata; which metadata was not found.
- So the font itself is checked by the test reader only (decoded bytes equal the deobfuscated font). Check on a physical Kindle before relying on it.

## What the test reader checks and skips

- Checked: the tables tile flow 0 (fragment starts, skeleton starts, total length), insert positions fall inside their skeleton, all fragments are consumed, and the FONT decoded size.
- Not decoded: TBS trailing-entry semantics; multi-byte control bytes (TAGX control count > 1); RESC.

## Results on real books

Fifteen EPUBs were converted and opened on the emulator and on a Kindle Scribe 2 (firmware 5.19.6), plus three larger books on the Kindle only.

- **All of them rendered as KF8**, with the cover first. Go To listed the EPUB's table of contents, nested where the EPUB nests it.
- **Link taps** were tested on the emulator only. A tap near the left edge of a link turns the page: that is the reader's tap zone.
- **Convert time on the Kindle**, including Python's start-up: 2-6 s for the fifteen books, 10 s for an 8.7 MB book with 18 embedded fonts, and 91 s for a 716 MB comic. A plain `cp` of that comic took 80 s.
- **Embedded fonts** are in the file, but the 5.19 reader offers no "Publisher Font" for sideloaded KF8. calibre's output behaves the same.

### KF8 compared with MOBI6

Core conversion only, without Python's start-up. The emulator figures are the best of 5 runs, the Kindle's are single runs.

| Fifteen EPUBs | MOBI6 | KF8 |
|---|---|---|
| Kindle, total | 16.9 s | 23.0 s |
| Kindle, median | 1.04 s | 1.14 s |
| Emulator, total | 23.3 s | 31.6 s |
| Emulator, median | 1.37 s | 1.76 s |
| Output size, total | 30.4 MB | 34.5 MB |
| Peak memory | 18-25 MB | 18-26 MB |

- The median of the per-book ratios is about 1.2x, and the total 1.36x, on both machines.
- One run of the indexer costs about 1.7 s on the Kindle before it converts anything, so the choice of format changes little on a first open.
