# KoKindle architecture

KoKindle is a library app inside the Kindle's own home screen. It is a kppmods extension:
- a React UI that runs in the stock `KPPMainApp`;
- a stdlib-only Python indexer that does all file, database and network work.

Books open in the stock Kindle reader.

The diagrams use Mermaid, which GitHub renders.

## Components

```mermaid
flowchart LR
  subgraph Kindle["Kindle (firmware 5.18+, jailbroken, kppmods)"]
    subgraph KPP["KPPMainApp (stock home)"]
      UI["KoKindle UI<br/>React on Hermes<br/>ui/*.jsx, logic.mjs, openflow.mjs"]
    end
    Client["data/client.mjs<br/>exec bridge: argv only"]
    Indexer["Python indexer<br/>python3 -m kokindle_index &lt;command&gt;<br/>one JSON line out"]
    IndexDB[("/mnt/us/kokindle/index.db<br/>books, folders, overrides,<br/>kosync_state")]
    CCDB[("/var/local/cc.db<br/>stock catalog, read-only")]
    Docs[["/mnt/us/documents<br/>your books"]]
    Converted[["/mnt/us/kokindle/converted<br/>KF8 copies, posmaps, .sdr"]]
    Settings[["/mnt/us/kokindle<br/>kosync.json, kosync-custom.json,<br/>readest.json"]]
    Reader["Stock reader<br/>com.lab126.kppReader"]
  end

  subgraph Cloud["Network (HTTPS)"]
    Crosspoint["KOSync server<br/>sync.crosspointreader.com<br/>(or any KOSync server)"]
    Readest["Readest<br/>web.readest.com/api/crosspoint<br/>device API: KOSync, books"]
    R2["Readest storage<br/>signed download URLs"]
  end

  UI --> Client
  Client -- "sqlite3 -json, mode=ro" --> IndexDB
  Client -- "cat (sync on/off, Readest status)" --> Settings
  Client -- "lipc-set-prop: open, gotoPosition" --> Reader
  Client -- "exec" --> Indexer
  Indexer -- "only writer" --> IndexDB
  Indexer -- "read-only" --> CCDB
  Indexer -- "scan, move, rename, download" --> Docs
  Indexer -- "EPUB to KF8 + posmap" --> Converted
  Indexer --> Settings
  Reader -- "position (.mbs / .sdr)" --> Converted
  Indexer -- "KOSync pull/push" --> Crosspoint
  Indexer -- "KOSync pull/push,<br/>list, download link, sign-in" --> Readest
  Indexer -- "book bytes" --> R2
```

Rules the design keeps:
- **One process per open.** The indexer is the only writer of `index.db`, and each UI call starts one short-lived Python process. Python start-up costs 1.5–2 s of CPU on the Kindle, so an open uses a single `open-prep` call.
- **The UI reads, the indexer writes.** The UI reads `index.db` and the small settings files directly. It does not start Python just to show state.
- **Stock state is never written.** `cc.db` and the reader's own `.mbs`/`.sdr` are never written. The reader is moved only with `lipc-set-prop com.lab126.kppReader gotoPosition`.
- **Quiet while asleep.** No network while asleep (`power.awake`), and no timers, except the Readest sign-in poll while its screen is open.

## Opening and closing a book with progress sync

```mermaid
sequenceDiagram
  actor You
  participant UI as KoKindle UI
  participant Py as indexer (open-prep)
  participant Srv as KOSync server<br/>(crosspoint or Readest)
  participant R as Stock reader

  You->>UI: tap book
  UI->>UI: cat kosync.json (sync on?)
  UI->>Py: open-prep (convert + pull, one process)
  par network, at most 7 s
    Py->>Srv: GET /syncs/progress/{document}
    Srv-->>Py: XPointer, percentage, device
  and conversion
    Py->>Py: EPUB to KF8 + posmap (first open only)
  end
  Py-->>UI: converted path, remote position (mapped to a KF8 offset)
  alt other device is ahead
    UI->>R: open book
    UI->>R: gotoPosition(offset)
  else other device is behind
    UI->>You: "Readest is at 15%. You are at 84%." Jump back / Stay
  end
  You->>R: read, then leave the reader
  R-->>UI: reader closed (watcher)
  UI->>Py: kosync-push
  Py->>Srv: PUT /syncs/progress {document, progress XPointer, percentage[, metadata]}
```

`document` is KOReader's partial MD5 of the book file, so KoKindle, KOReader and Readest agree on it. Positions travel as CRe XPointers, at paragraph level. `posmap` translates between XPointers and the stock reader's KF8 offsets.

## Which server progress goes to

```mermaid
stateDiagram-v2
  [*] --> Off
  Off --> Custom: Log in (Settings, Progress sync)
  Custom --> Readest: Readest sign-in, then "Use Readest"<br/>(custom login parked in kosync-custom.json)
  Readest --> Custom: Sign out of Readest, key revoked (401),<br/>or "Use crosspoint instead"
  Readest --> Off: same, with no custom login saved
  Custom --> Off: Progress sync Off
```

A switch clears the old server's remembered positions in `kosync_state`, because timestamps from one server mean nothing on the other. Links between copies and "Never" answers stay. When Readest is the server:
- pushes carry `metadata {title, authors}`, so Readest links a Kindle copy, such as a MOBI, to the library book;
- KoKindle's own link prompt is skipped.

## Readest library: sign-in and download

```mermaid
sequenceDiagram
  actor You
  participant UI as KoKindle UI
  participant Py as indexer (readest-*)
  participant RD as web.readest.com
  participant R2 as Readest storage
  participant Web as readest.com in a browser

  You->>UI: Settings, Readest, Sign in
  UI->>Py: readest-signin-start
  Py->>RD: POST /api/auth/device/code
  RD-->>UI: user code + link (web.readest.com/link)
  You->>Web: enter the code while signed in
  loop every 5 s, only while the screen is open, max 10 min
    UI->>Py: readest-signin-poll
    Py->>RD: POST /api/auth/device/token
  end
  RD-->>Py: device key (stored in readest.json, never shown)
  UI->>You: "Use Readest for progress sync?"

  You->>UI: Browse library
  UI->>Py: readest-books --page --q
  Py->>RD: GET /api/crosspoint/books (Bearer key)
  RD-->>UI: EPUBs, marked "On Kindle" when the hash is already here
  You->>UI: tap a book
  UI->>Py: readest-download
  Py->>RD: GET /api/crosspoint/books/{hash}
  RD-->>Py: signed URL (30 min)
  Py->>R2: GET book (no key sent)
  Py->>Py: documents/.kokindle-downloads/{hash}.part, then .ready, then link into documents/Readest/
  Py->>Py: refresh (incremental scan)
  Py-->>UI: path, row turns "On Kindle"
```

The download work area sits inside `documents/` because the Kindle's `/mnt/us` (`fuse.fsp`) refuses links and renames between `kokindle/` and `documents/`. The folder is hidden, and the scan skips it. Upload to Readest is a separate sign-in (`readest-uploads-start`), because the device key cannot upload.

## Where the details are

- The app: [using.md](using.md). Indexer commands: [development.md](development.md).
- How positions, sync and highlights work: [positions-and-sync.md](findings/positions-and-sync.md).
