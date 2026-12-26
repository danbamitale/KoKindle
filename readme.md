# KoKindle

KoKindle adds a library tab to the Kindle's own home screen. You browse your books by folder, series or author, and they open in the stock Kindle reader. It also opens EPUB and CBZ files, and syncs your place with KOReader and Readest.

- **Library:** Recent, Latest, Folders, Series, Authors and Library tabs, with covers or lists, sorting and search.
- **Organise:** move and rename books and folders, and set series and authors.
- **EPUB and CBZ:** converted on the first open, so the stock reader can show them. Your files are not changed.
- **Progress sync:** with any KOSync server, KOReader and Readest, to the paragraph.
- **Readest:** browse, download and upload books, and send highlights and reading time.

It is a [kppmods](https://github.com/katadelos/kppmods) extension: a React interface, and an indexer in Python that uses only the standard library.

## What you need

- A **jailbroken** Kindle with a `kindlehf` firmware. KoKindle does not jailbreak it.
- The opkg feed and kppmods. The [install guide](docs/install.md) covers both.
- A computer to build the packages. There are no ready-made downloads.

**Tested on one device only:** a Kindle Scribe 2 on firmware 5.19.6. The layout is made for its screen (1860 x 2480). On other Kindles expect layout problems, or that it does not work.

## Risks

- It runs on a jailbroken device, partly as root. You can lose data or need to reset the Kindle. Back up your books first.
- Moving and renaming in KoKindle changes the real files in `documents`.
- The optional boot package adds one file to the system partition.
- A firmware update can remove the jailbreak, kppmods and KoKindle. See [Recovery](docs/recovery.md).
- Sync logins are stored on the Kindle's USB storage, where anyone with the device can read them.
- DRM-protected EPUBs are refused. KoKindle does not remove DRM.

## Install

Follow [docs/install.md](docs/install.md). In short, once kppmods runs on the Kindle:

```sh
git clone https://github.com/katadelos/kppmods ../kppmods && (cd ../kppmods && npm ci)
./tools/build-ipk.sh
KOKINDLE_SSH_HOST=<kindle-ip> KOKINDLE_SSH_PORT=22 KOKINDLE_SSH_KEY=<your-key> \
  ./tools/deploy.sh build/kppmods-kokindle_*.ipk
```

Then open the **KoKindle** tab at the bottom of the home screen and tap **Refresh**.

## Documentation

| Guide | What it covers |
|---|---|
| [Install](docs/install.md) | Preparing the Kindle, building, installing, starting at boot, removing |
| [Using KoKindle](docs/using.md) | The tabs, opening books, progress sync, Readest |
| [Recovery](docs/recovery.md) | After a firmware update, where data lives, backup and restore |
| [Development](docs/development.md) | Emulator setup, indexer commands, tests |
| [Architecture](docs/architecture.md) | How the parts fit together |
| [Building apps](docs/building-apps.md) | Writing your own kppmods extension |

Technical notes: [the KF8 book format](docs/findings/kf8-format.md), [reading positions and sync](docs/findings/positions-and-sync.md), [page-turn cost](docs/findings/perf-page-turn.md), [building kppmods](docs/findings/kppmods-build.md), and the [interface design](design/redesign/SPEC.md).

## Credits

- [kppmods](https://github.com/katadelos/kppmods), [react-kindle](https://github.com/katadelos/react-kindle) and [eink-emulator](https://github.com/katadelos/eink-emulator) by katadelos make this possible.
- ZenOS for KOReader inspired the folder library. No code was copied from it.
- Readest, KOReader and calibre were used as references for formats and protocols. No code was copied from them.

## Licence

[MIT](LICENSE). KoKindle is not affiliated with or endorsed by Amazon, Readest, KOReader or CrossPoint. Kindle is a trademark of Amazon.
