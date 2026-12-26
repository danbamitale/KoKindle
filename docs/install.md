# Install KoKindle on a Kindle

You need a jailbroken Kindle and a computer. The build was only tested on macOS. Read [the risks](../readme.md#risks) first.

## 1. Prepare the Kindle

Install opkg with the public bootstrap, `https://katadelos.github.io/eink-opkg-beta/install.sh`, from the jailbreak's telnet shell. Read the script before you run it as root. Then enable key-only SSH:

```sh
# On the computer
ssh-keygen -t ed25519 -f ~/.ssh/kokindle_ed25519
# On the Kindle (telnet), with the public key copied to /tmp/kokindle.pub
. /mnt/us/.eink-sdk/control/env && opkg install dropbear
sh /mnt/us/.eink-sdk/control/ssh-server authorize /tmp/kokindle.pub
sh /mnt/us/.eink-sdk/control/ssh-server start
```

SSH does not start at boot. Run `ssh-server start` again after a reboot, or install the **SSH** app (`./tools/build-ipk.sh kokindle-ssh`) and use its Start/Stop buttons from Apps.

## 2. Install kppmods

KoKindle runs inside [kppmods](https://github.com/katadelos/kppmods). Install it from the opkg feed:

```sh
. /mnt/us/.eink-sdk/control/env
opkg update
opkg install kppmods sqlite
opkg list-installed | grep '^kppmods '   # expect git.r35 or newer
```

Use `2.0.0+git.r35.d14913f` (13 December 2026) or newer. With the older `git.r32.172e9a9`, the Kindle home screen (KPP) crashes each time kppmods restarts it, and can leave a dump in `documents`. If you have it, run `opkg update && opkg upgrade kppmods`.

Start it, and check it:

```sh
. /mnt/us/.eink-sdk/control/env
/var/run/eink-sdk/usr/bin/kppmods-start
kppmod status      # expect "errors":0
```

Keep a copy of the kppmods IPK you installed in `/mnt/us/kokindle/kppmods-current/`. [Recovery](recovery.md) uses it after a firmware update.

## 3. Build and install KoKindle

### Build the packages

```sh
git clone https://github.com/katadelos/kppmods ../kppmods   # once, next to this repository; or set KPPMODS_ROOT
(cd ../kppmods && npm ci)                                   # once
./tools/build-ipk.sh          # build/kppmods-kokindle_<version>_kindlehf.ipk (version from extension/kokindle/manifest.json)
./tools/build-boot-ipk.sh     # build/kppmods-kokindle-boot_<version>_kindlehf.ipk (version from system/kokindle-boot/VERSION)
```

`build-ipk.sh` needs no private eink-sdk. It compiles `main.jsx` with the kppmods packager. It also adds `python3` and `sqlite` as opkg dependencies.

### Install over SSH

`deploy.sh` copies the IPK to `/mnt/us`, runs `opkg install --force-reinstall`, then runs `kppmod reload` and `kppmod list`.

```sh
export KOKINDLE_SSH_HOST=<kindle-ip> KOKINDLE_SSH_PORT=22 KOKINDLE_SSH_KEY=~/.ssh/kokindle_ed25519
./tools/deploy.sh build/kppmods-kokindle_*.ipk
./tools/deploy.sh build/kppmods-kokindle-boot_*.ipk
```

Installing by hand works too. The Kindle's SSH server needs `scp -O`:

```sh
scp -O -i ~/.ssh/kokindle_ed25519 build/kppmods-kokindle_*.ipk root@<kindle-ip>:/mnt/us/
ssh -i ~/.ssh/kokindle_ed25519 root@<kindle-ip>
# on the Kindle:
. /mnt/us/.eink-sdk/control/env
opkg install --force-reinstall /mnt/us/kppmods-kokindle_<version>_kindlehf.ipk
rm /mnt/us/kppmods-kokindle_<version>_kindlehf.ipk
kppmod reload
```

You can also copy the IPK over USB into the Kindle's root folder, which is `/mnt/us`. Then run the same `opkg install` over telnet or SSH.

### Install over telnet

Use this when SSH is not running. It works with the jailbreak's root telnet shell, which asks for no login. Telnet is unencrypted and unauthenticated, so use it only on a network you trust.

```sh
KOKINDLE_TRANSPORT=telnet KOKINDLE_TELNET_HOST=<kindle-ip> ./tools/deploy.sh build/kppmods-kokindle_*.ipk
```

- The computer serves the IPK over HTTP on a random port for the length of the install, and the Kindle downloads it with `wget`. Allow incoming connections if the macOS firewall asks.
- `tools/telnet-run.exp`, which needs `expect`, runs the command and returns its exit status.
- `KOKINDLE_TELNET_PORT` defaults to 23.
- `KOKINDLE_HTTP_HOST` overrides the address the Kindle downloads from. The default is the computer's address on the route to the Kindle.

### Check it

- `kppmod list` shows `kokindle`, and `kppmod status` shows `"errors":0`.
- The **KoKindle** tab appears in the footer. Tap it, then tap Refresh to index the library.
- After a reboot, the boot hook should have started kppmods by itself. If it did not, read `/mnt/us/kokindle/boot.log`.

### Update

Build again and install again. opkg replaces the files in place. Your folders, series and authors edits are kept in `/mnt/us/kokindle/index.db`, which the IPK never contains.

### Uninstall

On the Kindle:

```sh
opkg remove kppmods-kokindle && kppmod reload
opkg remove kppmods-kokindle-boot
```

Removing the packages does not delete `/mnt/us/kokindle/`. See [Where your data lives](recovery.md#where-your-data-lives).

## Start kppmods at boot

The `kppmods-kokindle-boot` package starts kppmods at every boot (`framework_ready`), so the KoKindle footer tab is there without the scriptlet.

```sh
./tools/build-boot-ipk.sh
./tools/deploy.sh build/kppmods-kokindle-boot_*.ipk   # same KOKINDLE_SSH_* variables for a device
```

- Installing adds one file to the system partition, `/etc/upstart/kokindle-boot.conf`. It is written through a bind mount of `/`, and `/` is read-only again afterwards. `opkg remove kppmods-kokindle-boot` deletes it. If that fails because `/` cannot be remounted read-write (the package's `prerm` step exits with an error), run `opkg remove --force-remove kppmods-kokindle-boot`. The package is then gone and nothing starts at boot, but `/etc/upstart/kokindle-boot.conf` stays. It is inert: the job exits at once when the removed script is missing. Reinstall the package and remove it again later to delete the file.
- Off switch: **Settings > Start at boot** in KoKindle, or create `/mnt/us/kokindle/noboot` yourself (over USB is fine). It applies from the next restart, to every kppmods extension. While it is off, open **KPP Mods** in the Kindle library to start them by hand; KoKindle's automatic progress sync does not run until you do. Each boot writes `/mnt/us/kokindle/boot.log`.
- It waits 5 s after `framework_ready`, then runs `kppmods-start`. If that fails (`initctl` can time out right after boot), it retries up to 3 more times, after 5, 10 and 20 s.
- Boot shows a longer blank screen than stock: kppmods restarts KPP once to load the extensions. On the emulator, home appeared about 38 s after the splash, against 24 s stock. On a Scribe 2, one timed restart each way took 131 s with the hook on and 111 s with it off; starting **KPP Mods** by hand then took 24 s.
- A firmware update usually replaces the system partition, which removes `/etc/upstart/kokindle-boot.conf`: the hook then does not run at all, so reinstall the package afterwards. The hook logs `firmware changed: OLD -> NEW` as the first line of `boot.log` only when it runs after an update: when the job survived it, or on the first boot after you reinstall the package. See [Recovery](recovery.md).
