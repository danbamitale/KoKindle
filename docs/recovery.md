# Recovery

## After a firmware update

A firmware update replaces the system partition. It can remove the jailbreak, kppmods and the boot hook, so the KoKindle tab disappears. Your books and `/mnt/us/kokindle` are not touched.

The boot hook stores the firmware version (`/etc/prettyversion.txt`) in `/mnt/us/kokindle/firmware.txt`. Its job file, `/etc/upstart/kokindle-boot.conf`, is on the system partition, so an update usually removes it and the hook does not run at all. Then `/mnt/us/kokindle/boot.log` still shows the last boot before the update: if the time on its `kokindle-boot: start` line is older than the update, the boot hook is gone. Follow every step below, including reinstalling the boot hook.

If the job survived the update, the first line of `boot.log` reads `firmware changed: OLD -> NEW`, and the hook still tries to start kppmods. The same line appears on the first boot after you reinstall the boot hook, because `firmware.txt` still holds the old version. If kppmods is gone, the log says `skipped: ... reinstall kppmods from /mnt/us/kokindle/kppmods-current/`. Each boot overwrites the log, so read it before you reboot again.

Reinstall in this order. Skip a step that is not needed, but if the boot hook is gone, do step 3.

1. **Jailbreak.** If `/var/local/kmc` is missing, run the jailbreak hotfix for the new firmware. If `opkg` no longer works, run the public bootstrap `https://katadelos.github.io/eink-opkg-beta/install.sh` again (see [Prepare the Kindle](install.md#1-prepare-the-kindle)).
2. **kppmods.** If `/mnt/us/.eink-sdk/usr/bin/kppmods-start` or `/mnt/us/.eink-sdk/control/run` is missing, or `kppmods-start` fails, reinstall it from the copy on the device:

   ```sh
   . /mnt/us/.eink-sdk/control/env
   opkg install /mnt/us/kokindle/kppmods-current/<file>.ipk
   sh /mnt/us/.eink-sdk/control/run /var/run/eink-sdk/usr/bin/kppmods-start
   ```

   - `opkg install` applies the `/var/run/eink-sdk` links, but they live in `/var/run` and are gone after a reboot, so start kppmods through `control/run` as the boot hook does.
   - Plain `opkg install` is enough when kppmods is gone or an older version is installed. Add `--force-reinstall` only if opkg says the same version is already installed and its files are damaged.
   - If `kppmods-current/` is missing, install kppmods again as in [Install kppmods](install.md#2-install-kppmods).
3. **KoKindle, then the boot hook.** From the computer, as in [Build and install KoKindle](install.md#3-build-and-install-kokindle):

   ```sh
   ./tools/deploy.sh build/kppmods-kokindle_*.ipk
   ./tools/deploy.sh build/kppmods-kokindle-boot_*.ipk
   ```

To stop the hook while you fix things, create `/mnt/us/kokindle/noboot`.

## Where your data lives

Everything KoKindle keeps is in `/mnt/us/kokindle`:

| Path | Content |
|---|---|
| `index.db` | The index: books, folders, per-folder view and sort. Rebuilt by `scan`. |
| `overrides.json` | Your series and author edits. Re-imported when `index.db` is rebuilt. |
| `backup/` | `overrides-YYYYMMDD.json` (one per day, the newest 7) and `kokindle-backup-YYYYMMDD-HHMMSS.json` (from `backup`). |
| `converted/` | Converted EPUB/CBZ copies and their reading positions (`<id>.sdr`). See [Using KoKindle](using.md#the-library). |
| `covers/` | Cover cache. |
| `boot.log`, `firmware.txt`, `noboot` | Boot hook log, last seen firmware version, off switch. |
| `kppmods-current/` | Your copy of the kppmods IPK, used to reinstall kppmods. |

The extension's own settings (the view and sort of every tab except Folders, and whether the swipe hint was dismissed) are in `/mnt/us/.eink-sdk/var/lib/kppmods/data/kokindle.json`.

## Back up and restore

```sh
cd /var/run/eink-sdk/usr/lib/kppmods/extensions/kokindle && . /mnt/us/.eink-sdk/control/env
export PYTHONPATH=indexer
python3 -m kokindle_index backup
python3 -m kokindle_index restore /mnt/us/kokindle/backup/kokindle-backup-20261124-101112.json
```

- `backup` writes `backup/kokindle-backup-YYYYMMDD-HHMMSS.json` and prints its path. A second backup in the same second gets `-1`, `-2` and so on before `.json`. It holds your overrides, the per-folder view and sort, and a copy of the extension settings file if it can be read. Copy it off the Kindle (USB) to keep it safe from a factory reset. These files are never pruned: delete old ones by hand.
- `restore PATH` checks the file first and refuses anything that is not a KoKindle backup of this version. It then replaces your overrides and per-folder view and sort in one step: if anything fails, nothing changes. If only `overrides.json` cannot be rewritten afterwards, the result is still `ok` and has a `warning`. Folders in the backup that are no longer in the index are skipped and counted in `skipped_folders`, so run `scan` first if the index was rebuilt. It does not write the extension settings file; the copy in the backup is for reference. Before it changes anything, it saves the current state as a new `kokindle-backup-*.json` and prints its path as `previous`, so you can undo the restore by restoring that file.
- To go back to a daily `overrides-YYYYMMDD.json` (overrides only), copy it over `/mnt/us/kokindle/overrides.json`, delete `/mnt/us/kokindle/index.db` and run `scan`. This also resets per-folder view and sort, and loses Recent (the books' last-opened times), which is also the order in which the cache limit deletes converted copies. Arrival dates are lost too, so Latest goes back to the files' dates.
