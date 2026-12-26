# Building kppmods for the Kindle

You normally do not need this: the opkg feed has a good build, `2.0.0+git.r35.d14913f` (13 December 2026). Build your own only to use a kppmods change that is not in the feed yet.

This was written for the older feed build, `git.r32.172e9a9`. It stopped the Kindle home screen (KPP) with SIGTERM, and KPP crashed while shutting down. If `/PRE_GM_DEBUGGING_FEATURES_ENABLED__REMOVE_AT_GMC` exists, which some jailbreaks create, each crash also wrote a 4.5 MB dump into `documents`. Upstream fixed this in `c8bfe6c` and `fbe4cb4`, and the r35 build includes both.

The kppmods repository has no licence file. Do not publish your build.

## Build

1. Fork [kppmods](https://github.com/katadelos/kppmods) and add a GitHub Actions workflow that builds the `kindlehf` preset. [This one](https://github.com/danbamitale/kppmods/blob/kokindle/.github/workflows/kindlehf.yml) was used here. It strips the binaries and sets their RUNPATH to `/var/run/eink-sdk/usr/lib:/var/run/eink-sdk/lib`.
2. Run the workflow and download its artifact:

   ```sh
   gh run download <run-id> -R <you>/kppmods -n kppmods-kindlehf -D build/art
   ```

3. Download the feed's IPK from `https://katadelos.github.io/eink-opkg-beta/kindlehf/`. The packer uses its layout and scripts as the reference.
4. Pack it:

   ```sh
   ./tools/build-kppmods-ipk.py build/art <feed.ipk> --version 2.0.0+git.r<commits>.<commit>-local1
   ```

5. Install the result with `opkg install`, then run `kppmods-start`.

To go back, run `opkg install --force-downgrade` with the feed's IPK.

## Checked

With a build of `fbe4cb4`, on the emulator and on a Scribe 2 with firmware 5.19.6: KPP is stopped with SIGKILL, there is no crash or dump after a reboot, and `kppmod status` reports `"errors":0`. Apart from the five binaries, every file was identical to the r32 feed build's.
