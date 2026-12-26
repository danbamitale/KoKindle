#!/usr/bin/env python3
"""Pack a kppmods CMake install tree (CI artifact from the danbamitale/kppmods fork) as an IPK.

Upstream's packager needs the private eink-sdk, so this mirrors the feed package instead:
same file list, modes, maintainer scripts and links manifest as REFERENCE_IPK; only the
payload bytes and the version change. Files the reference lacks are skipped (and reported).

Usage: build-kppmods-ipk.py DIST REFERENCE_IPK --version V [--out DIR]
"""
import argparse
import io
import re
import sys
import tarfile
from pathlib import Path

STORE = './mnt/us/.eink-sdk/'
KEEP = ('manifests/',)  # taken from the reference as is


def _inner(outer, name):
    return tarfile.open(fileobj=io.BytesIO(outer.extractfile(name).read()))


def _add(tar, info, data):
    info.uid = info.gid = 0
    info.uname = info.gname = ''
    info.size = len(data) if data is not None else 0
    tar.addfile(info, io.BytesIO(data) if data is not None else None)


def _gz(build):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz', format=tarfile.GNU_FORMAT) as t:
        build(t)
    return buf.getvalue()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('dist', type=Path)
    ap.add_argument('reference', type=Path)
    ap.add_argument('--version', required=True)
    ap.add_argument('--out', type=Path, default=Path(__file__).resolve().parents[1] / 'build')
    a = ap.parse_args(argv)

    outer = tarfile.open(a.reference)
    ref_control = _inner(outer, './control.tar.gz')
    ref_data = _inner(outer, './data.tar.gz')

    missing, payload = [], {}
    for m in ref_data.getmembers():
        if not m.isfile():
            continue
        rel = m.name[len(STORE):]
        if rel.startswith(KEEP):
            payload[m.name] = ref_data.extractfile(m).read()
            continue
        src = a.dist / rel
        if src.is_file():
            payload[m.name] = src.read_bytes()
        else:
            missing.append(rel)
    if missing:
        sys.exit('missing from dist: ' + ', '.join(missing))
    wanted = {m.name[len(STORE):] for m in ref_data.getmembers() if m.isfile()}
    for extra in sorted(str(p.relative_to(a.dist)) for p in a.dist.rglob('*') if p.is_file()):
        if extra not in wanted:
            print(f'skipped (not in reference): {extra}', file=sys.stderr)

    def data(t):
        for m in ref_data.getmembers():
            info = tarfile.TarInfo(m.name)
            info.mode, info.type, info.mtime = m.mode, m.type, m.mtime
            _add(t, info, payload.get(m.name) if m.isfile() else None)

    size = sum(len(v) for v in payload.values())
    control_text = ref_control.extractfile('./control').read().decode()
    control_text = re.sub(r'(?m)^Version: .*$', f'Version: {a.version}', control_text)
    control_text = re.sub(r'(?m)^Installed-Size: .*$', f'Installed-Size: {size}', control_text)

    def control(t):
        for m in ref_control.getmembers():
            info = tarfile.TarInfo(m.name)
            info.mode, info.type, info.mtime = m.mode, m.type, m.mtime
            body = control_text.encode() if m.name == './control' else (
                ref_control.extractfile(m).read() if m.isfile() else None)
            _add(t, info, body)

    a.out.mkdir(parents=True, exist_ok=True)
    path = a.out / f'kppmods_{a.version}_kindlehf.ipk'
    parts = {'./debian-binary': b'2.0\n', './data.tar.gz': _gz(data), './control.tar.gz': _gz(control)}
    with tarfile.open(path, 'w:gz', format=tarfile.GNU_FORMAT) as t:
        for name, body in parts.items():
            info = tarfile.TarInfo(name)
            info.mode = 0o644
            _add(t, info, body)
    print(path)


if __name__ == '__main__':
    main()
