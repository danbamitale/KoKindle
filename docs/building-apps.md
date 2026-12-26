# Building a KoKindle app

A KoKindle "app" is a UI-only [kppmods](https://github.com/katadelos/kppmods) extension. It shows up as a tile in **Apps** and opens a full-screen page inside the stock Kindle UI (`KPPMainApp`). The stock Library and the other tabs stay as they are.

Working examples:

- `extension/kokindle`: the library. It reads `cc.db` and opens books.
- `extension/kokindle-ssh`: SSH start and stop. It runs commands as root.

This guide assumes the emulator and device setup in [development.md](development.md) and [install.md](install.md) is done.

## 1. Layout

```text
extension/<id>/
  manifest.json      # package metadata, Apps tile, actions
  main.jsx           # React UI; exports activate(extension)
  assets/<icon>.svg  # tile icon (SVG, PNG, JPEG or GIF)
```

`<id>` is lowercase with hyphens. It becomes:

| Thing | Value |
|---|---|
| opkg package | `kppmods-<id>` |
| Install path | `/mnt/us/.eink-sdk/usr/lib/kppmods/extensions/<id>/` |
| Page route | `app://com.lab126.KPPMainApp/?view=KPP_MOD_<ID>_<TAB>` |

To build the route, take the qualified tab ID `<id>:<tab-id>`, uppercase it, and replace punctuation with `_`. For example, `kokindle-ssh:control` becomes `KPP_MOD_KOKINDLE_SSH_CONTROL`.

## 2. Manifest

```json
{
  "schema_version": 2,
  "id": "my-app",
  "version": "0.0.1",
  "title": "My App",
  "description": "One line; also used as the opkg Description.",
  "needs": ["ui-host"],
  "ui": ["main.jsx"],
  "actions": {
    "open": {
      "argv": ["/usr/bin/lipc-set-prop", "com.lab126.appmgrd", "start",
               "app://com.lab126.KPPMainApp/?view=KPP_MOD_MY_APP_MAIN"],
      "user": "framework"
    }
  },
  "apps": [
    { "id": "main", "title": "My App", "icon": "assets/my-app.svg", "action": "open" }
  ]
}
```

- `apps` adds the tile to Apps. Its `action` must name an entry in `actions`.
- The `open` action route must match the tab registered in `main.jsx`. A mismatch gives a tile that does nothing.
- Optional `requiresExecutables`: `{ "/abs/path": "message" }` marks the app unavailable when a dependency is missing.
- Bump `version` on every change. The IPK file name and the opkg version come from it.

## 3. UI (`main.jsx`)

Minimal page:

```jsx
import { useEffect, useRef, useState } from 'react';
import { ScrollView, View } from 'react-native';
import { KindleProvider, Text } from 'react-kindle';
import { useExtension } from '@kppmods/react';

// Stock KPP registers this native host; do not register it again.
const NativeButton = 'KPPUnifiedButton';

function Main() {
  const extension = useExtension();
  const mounted = useRef(false);
  const [output, setOutput] = useState('');

  useEffect(() => {
    mounted.current = true;
    extension.exec(['/bin/uname', '-r'], { timeout: 10 }).then(
      (result) => mounted.current && setOutput(result.stdout.trim()),
      (error) => mounted.current && setOutput(String(error.message || error))
    );
    return () => { mounted.current = false; };
  }, []);

  return (
    <KindleProvider firmware={extension.firmware} presentation="unified" fontScale={1}>
      <ScrollView style={{ flex: 1, backgroundColor: '#FFFFFF' }} contentContainerStyle={{ padding: 24 }}>
        <Text variant="title" size={32}>My App</Text>
        <Text size={20}>{output}</Text>
      </ScrollView>
    </KindleProvider>
  );
}

export function activate(extension) {
  // footer: false = route only, no bottom-bar button. The Apps tile opens it.
  extension.tabs.add({ id: 'main', title: 'My App', component: Main, footer: false });
}
```

Rules:

- **Only toolkit components.** Use `react-native` (`View`, `ScrollView`) and `react-kindle` (`Text`, `Image`, `KindleProvider`). Browser elements (`div`, `button`) do not render.
- **Buttons** are the native host `'KPPUnifiedButton'` with `type={0}`, `active={false}` and `onClicked`. See `Button` in `extension/kokindle-ssh/main.jsx`.
- **Do not use `replace: 'KPP_LIBRARY'`.** The stock Library stays.
- **Do not put children in a `Dialog`.** On 5.19.6, a `Dialog` with custom content (for example a `TextInput`) shows no confirm or cancel buttons. Build edit forms as full pages from `TextInput` and `Button` (see `extension/kokindle/ui/EditForm.jsx`). `Dialog` is for text-only confirmations.
- **Stretch the root view.** The host centres children, so give the root `View` `width: '100%'` and `alignSelf: 'stretch'`.
- **Tappable images.** `Button` accepts only a text label. To make a tile with an image tappable, use the `KPPUnifiedButton` host directly, with `onClicked` and `onLongPress` (see `Pressable` in `extension/kokindle/ui/common.jsx`). `onLongPress` works on 5.19.6.
- **Size pages from a stable measurement.** Measure an empty absolute layer that fills the page area, not the content itself, and don't query until it is measured. Otherwise the page size and the content feed back into each other and items flicker between pages (see `PageArea` and `usePaged`).
- **Guard async state** with a `mounted` ref. The page unmounts when the user leaves.

### Several modules

`main.jsx` can import relative modules. kppmods bundles them into `main.js` with esbuild. Put logic that needs no device in `.mjs` files and test it on the host with Node's built-in runner:

```sh
node --test 'tests/ui/*.test.mjs'
```

## 4. Running commands (`extension.exec`)

```js
const result = await extension.exec(argvOrString, { user: 'framework' | 'root', timeout: 1..3600 });
// result: { stdout, stderr, exitCode, truncated, timedOut, cancelled, ... }
```

- **Argv vs string.** An argv array needs an absolute executable path. A string runs through `/bin/sh -c`.
- **Non-zero exits resolve.** Check `exitCode`. Only transport errors reject.
- **64 KiB cap per stream.** Page large queries (`LIMIT/OFFSET`) and check `truncated`.
- **At most 8 concurrent commands.**
- **Children are killed when the command exits.** To start a daemon, detach it with `setsid ... </dev/null >/dev/null 2>&1`, as in the SSH app.
- **opkg tools** (`sqlite3`, etc.) live in the SDK store. Source the env first: `. /mnt/us/.eink-sdk/control/env && sqlite3 ...`.
- **Use `user: 'root'` only when needed.** Extensions are not sandboxed. Anything run as root can change the device.

Commands proven on 5.19.6:

| Purpose | Command |
|---|---|
| Read the library | `sqlite3 -json 'file:/var/local/cc.db?mode=ro' "select ..."` |
| Open a book | `lipc-set-prop com.lab126.appmgrd start "app://com.lab126.booklet.reader<absolute path>"` |
| Open a KPP view | `lipc-set-prop com.lab126.appmgrd start "app://com.lab126.KPPMainApp/?view=<VIEW>"` |
| Rescan documents | `lipc-set-prop com.lab126.scanner doFullScan 1` |

Never write to `cc.db`. Open it read-only (`mode=ro`).

## 5. Build

```sh
(cd ../kppmods && npm ci)   # once
./tools/build-ipk.sh my-app             # -> build/kppmods-my-app_<version>_kindlehf.ipk
```

`build-ipk.sh` stages the extension with kppmods' `tools/packaging/package.py`, which compiles `main.jsx` to `main.js`. It then wraps the result in an IPK without the private SDK. The IPK contains the payload, a `.links` manifest, and `postinst`/`prerm` hooks that run `eink-sdk-links`.

Check the package contents:

```sh
tar xzOf build/kppmods-my-app_*.ipk ./data.tar.gz | tar tzf -
```

## 6. Deploy and verify

Emulator first:

```sh
./tools/deploy.sh build/kppmods-my-app_0.0.1_kindlehf.ipk
```

Then the device:

```sh
KOKINDLE_SSH_HOST=<kindle-ip> KOKINDLE_SSH_PORT=22 KOKINDLE_SSH_KEY=~/.ssh/kokindle_ed25519 \
  ./tools/deploy.sh build/kppmods-my-app_0.0.1_kindlehf.ipk
```

On the target:

```sh
. /mnt/us/.eink-sdk/control/env
kppmod list     # expect "id":"my-app", "enabled":true, "available":true
kppmod status   # expect "<id>","message":"script evaluated" and "errors":0
lipc-set-prop com.lab126.appmgrd start "app://com.lab126.KPPMainApp/?view=KPP_MOD_MY_APP_MAIN"
```

Take an emulator screenshot. Start the instance with `--qmp-socket`:

```sh
cd ../eink-emulator
python3 scripts/eink-qmp.py --machine kokindle-s2 qmp screendump \
  --arguments '{"filename":"/abs/path/shot.ppm","format":"ppm"}'
sips -s format png /abs/path/shot.ppm --out /abs/path/shot.png
```

Scripted `eink-qmp.py tap` does not reach the Scribe 2 UI. Click in the emulator window instead.

Take a device screenshot (no `fbgrab` on the device; the Scribe 2 framebuffer is 8 bpp, 1872 wide, 2480 visible rows):

```sh
ssh -i ~/.ssh/kokindle_ed25519 root@<kindle-ip> 'dd if=/dev/fb0 bs=1872 count=2480 2>/dev/null' > fb.raw
python3 -c "open('fb.pgm','wb').write(b'P5\\n1872 2480\\n255\\n' + open('fb.raw','rb').read())"
sips -s format png fb.pgm --out fb.png
```

## 7. Remove

```sh
opkg remove kppmods-my-app && kppmod reload
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `kppmod: LIPC error 3` | kppmods is not running. It does not start at boot without the [boot package](install.md#start-kppmods-at-boot). Run `/var/run/eink-sdk/usr/bin/kppmods-start`. |
| Tile missing from Apps | The app is not `available` (check `requiresExecutables`), or `kppmod reload` was not run. |
| Tile does nothing | The `open` action route does not match `KPP_MOD_<ID>_<TAB>`. |
| `errors` > 0 in `kppmod status` | Read the `native[].entries` messages for the failing module. |
| Blank or partial command output | The 64 KiB limit was hit (`truncated: true`). Page the query. |
| Daemon dies right after start | It was not detached. Wrap it in `setsid`. |
