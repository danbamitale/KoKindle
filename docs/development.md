# Development

## Emulator setup

The target is a Kindle Scribe 2 on firmware 5.19.6, built with the `kindlehf` profile. All development runs against [eink-emulator](https://github.com/katadelos/eink-emulator) first, and nothing reaches a physical device until the emulator checks pass.

### 1. Install Nix (macOS)

```sh
curl -fsSL https://install.determinate.systems/nix | sh -s -- install
```

Open a new shell afterwards. In a non-interactive shell, run `. /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh` first.

### 2. Clone the emulator and patch its flake

```sh
# next to this repository; or anywhere, with EINK_EMULATOR set
git clone https://github.com/katadelos/eink-emulator
cd eink-emulator
```

The upstream `flake.nix` does not build on macOS with current nixpkgs. Apply two local edits:

```diff
-            pkgs.e2fsprogs
+            pkgs.e2fsprogs.bin
 ...
-            pkgs.darwin.apple_sdk.frameworks.Cocoa
```

- `apple_sdk.frameworks` was removed from nixpkgs. The default apple-sdk (14.4) already provides Cocoa.
- The `e2fsprogs` dev output's `uuid/uuid.h` shadows Apple's copy, so `ui/cocoa.m` fails with `unknown type name 'uuid_string_t'`.
- Do not pin nixpkgs to `nixos-24.11` as a workaround. Its macOS 11 SDK lacks `IOMainPort` and QEMU fails to compile.

Undo the edits with `git checkout flake.nix` before pulling upstream.

### 3. Build QEMU and create the instance

The flake's shellHook sets `gcc-nm`/`gcc-ar`, but the compiler is clang, so override them:

```sh
nix --extra-experimental-features 'nix-command flakes' develop --command sh -c '
  export NM=nm AR=ar RANLIB=ranlib
  ./eink build
  ./eink create kokindle-s2 --model kindle-scribe-2 --profile production --firmware 5.19.6 --jbsh
'
```

The QEMU build is slow and the firmware download is several GB. If a build fails part-way, run `rm -rf qemu/build` before retrying.

### 4. Boot and wait for first-boot setup

```sh
nix --extra-experimental-features 'nix-command flakes' develop --command ./eink run kokindle-s2
```

Once setup is done, `tools/emulator.sh start` boots the instance in the background with the QMP socket. It waits for the home screen and starts kppmods. `tools/emulator.sh status` shows whether it is running, and `tools/emulator.sh ssh <cmd>` runs a command in the guest. To stop the emulator, run `sync; poweroff` in the guest. Don't kill QEMU: that can corrupt `/var/local`.

First boot runs the pinned `jb.sh` jailbreak, then installs opkg from the public feed `https://katadelos.github.io/eink-opkg-beta`. Setup is done when `/var/local/eink-addons/opkg-installed` exists.

SSH into the instance:

```sh
ssh -i ../eink-emulator/build/ssh/id_ed25519 -p 2222 root@127.0.0.1
```

The guest has no sftp-server. Copy files with `scp -O` or `ssh ... 'cat > /path' < file`.

### 5. Install and start kppmods

On the instance:

```sh
. /mnt/us/.eink-sdk/control/env
opkg update
opkg install kppmods sqlite
/var/run/eink-sdk/usr/bin/kppmods-start   # broker does not start on install
kppmod status                             # expect "errors":0
kppmod list
```

If `kppmod status` prints `LIPC error 3`, the broker is not running. Run `kppmods-start`, or open the **KPP Mods** scriptlet from the library. Without the [boot hook](install.md#start-kppmods-at-boot), kppmods has to be started again after every reboot.

## Useful commands

Read the library catalog without writing to it:

```sh
sqlite3 "file:/var/local/cc.db?mode=ro" \
  "select p_uuid, p_location, p_titles_0_nominal, p_cdeType from Entries where p_location like '/mnt/us/documents/%';"
```

Rescan documents after sideloading:

```sh
lipc-set-prop com.lab126.scanner doFullScan 1
```

Open a book in the stock reader:

```sh
lipc-set-prop com.lab126.appmgrd start "app://com.lab126.booklet.reader/mnt/us/documents/<file>"
```

## Indexer (`kokindle_index`)

The `kokindle` package ships a stdlib-only Python indexer. It is the only writer of `/mnt/us/kokindle/index.db`. The UI reads the views (`v_books`, `v_folder_items`, `v_series`, `v_authors`) with `sqlite3 -json` in `mode=ro`. `opkg` installs `python3` and `sqlite` as dependencies.

On the target:

```sh
cd /var/run/eink-sdk/usr/lib/kppmods/extensions/kokindle && . /mnt/us/.eink-sdk/control/env
export PYTHONPATH=indexer
python3 -m kokindle_index scan
python3 -m kokindle_index mkdir "" "Sci-Fi"
python3 -m kokindle_index move "Algebraist, The - Iain M. Banks.epub" "Sci-Fi"
python3 -m kokindle_index rename "Sci-Fi/Algebraist, The - Iain M. Banks.epub" "The Algebraist"
python3 -m kokindle_index move-folder <path> <dest_parent>    # rename-folder <path> <new_name>
python3 -m kokindle_index set-series <path> "Culture" 4       # "-" clears
python3 -m kokindle_index set-authors <path> '["Iain M. Banks"]'   # "-" clears
python3 -m kokindle_index set-view <folder> mosaic|list       # set-sort <folder> title|author|recent|added
python3 -m kokindle_index touch <path>                        # mark a book as opened now (Recent tab)
python3 -m kokindle_index convert <path.epub>                 # EPUB/CBZ -> cached KF8 (EPUB) or MOBI (CBZ) for the stock reader; prints {"out": ...}
```

Each command prints one JSON line (`{"ok": true, ...}` or `{"ok": false, "error": "..."}`, exit 1). Paths are relative to `/mnt/us/documents`, and `""` is the root. Books under `Downloads/` are never moved. Overrides are also saved to `/mnt/us/kokindle/overrides.json` and re-imported if the index is rebuilt. `backup` and `restore` are described in [Recovery](recovery.md#back-up-and-restore).

## Tests

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest tests/indexer -q
node --test 'tests/ui/*.test.mjs'     # UI logic and data layer (Node 22+); sql_integration needs .venv and sqlite3
```

To write another extension, see [building-apps.md](building-apps.md). How the parts fit together is in [architecture.md](architecture.md).
