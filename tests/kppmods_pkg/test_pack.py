import io
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / 'tools' / 'build-kppmods-ipk.py'
STORE = './mnt/us/.eink-sdk/'


def _tar(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        for name, data, mode in members:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@pytest.fixture
def ref(tmp_path):
    control = b'Package: kppmods\nVersion: 2.0.0+git.r32.172e9a9-r1\nArchitecture: kindlehf\nDepends: toolchain-libstdcpp\nInstalled-Size: 1\nDescription: x\n'
    scripts = [(f'./{n}', f'#!/bin/sh\n# {n}\n'.encode(), 0o755) for n in ('preinst', 'postinst', 'prerm', 'postrm')]
    data = [
        (STORE + 'usr/bin/kppmod', b'OLD', 0o755),
        (STORE + 'usr/share/kppmods/kppmods.sh', b'old sh', 0o644),
        (STORE + 'manifests/kppmods.links', b'file\tx\ty\n', 0o644),
    ]
    ipk = tmp_path / 'ref.ipk'
    ipk.write_bytes(_tar([('./debian-binary', b'2.0\n', 0o644),
                          ('./control.tar.gz', _tar([('./control', control, 0o644)] + scripts), 0o644),
                          ('./data.tar.gz', _tar(data), 0o644)]))
    dist = tmp_path / 'dist'
    (dist / 'usr/bin').mkdir(parents=True)
    (dist / 'usr/bin/kppmod').write_bytes(b'NEW')
    (dist / 'usr/share/kppmods').mkdir(parents=True)
    (dist / 'usr/share/kppmods/kppmods.sh').write_bytes(b'new sh')
    (dist / 'usr/lib/extra').mkdir(parents=True)
    (dist / 'usr/lib/extra/x.so').write_bytes(b'extra')
    return ipk, dist, tmp_path / 'out'


def _pack(ipk, dist, out, version='2.0.0+git.r34.fbe4cb4-kk1'):
    return subprocess.run([sys.executable, str(PACK), str(dist), str(ipk), '--version', version, '--out', str(out)],
                          capture_output=True, text=True)


def _open(path):
    outer = tarfile.open(path)
    inner = {m.name: tarfile.open(fileobj=io.BytesIO(outer.extractfile(m).read())) for m in outer if m.name.endswith('.tar.gz')}
    return outer, inner['./control.tar.gz'], inner['./data.tar.gz']


def test_pack_mirrors_reference(ref):
    ipk, dist, out = ref
    r = _pack(ipk, dist, out)
    assert r.returncode == 0, r.stderr
    path = Path(r.stdout.strip().splitlines()[-1])
    assert path.name == 'kppmods_2.0.0+git.r34.fbe4cb4-kk1_kindlehf.ipk'
    _, control, data = _open(path)
    names = sorted(m.name for m in data if m.isfile())
    assert names == sorted([STORE + 'usr/bin/kppmod', STORE + 'usr/share/kppmods/kppmods.sh', STORE + 'manifests/kppmods.links'])
    assert data.extractfile(STORE + 'usr/bin/kppmod').read() == b'NEW'
    assert data.getmember(STORE + 'usr/bin/kppmod').mode & 0o777 == 0o755
    assert data.extractfile(STORE + 'manifests/kppmods.links').read() == b'file\tx\ty\n'
    assert 'usr/lib/extra/x.so' in r.stderr  # skipped extras are reported


def test_control_version_and_scripts(ref):
    ipk, dist, out = ref
    path = Path(_pack(ipk, dist, out).stdout.strip().splitlines()[-1])
    _, control, _ = _open(path)
    text = control.extractfile('./control').read().decode()
    assert 'Version: 2.0.0+git.r34.fbe4cb4-kk1\n' in text
    assert 'Depends: toolchain-libstdcpp\n' in text
    for n in ('preinst', 'postinst', 'prerm', 'postrm'):
        m = control.getmember(f'./{n}')
        assert control.extractfile(m).read() == f'#!/bin/sh\n# {n}\n'.encode()
        assert m.mode & 0o777 == 0o755


def test_missing_file_fails(ref):
    ipk, dist, out = ref
    (dist / 'usr/bin/kppmod').unlink()
    r = _pack(ipk, dist, out)
    assert r.returncode != 0
    assert 'usr/bin/kppmod' in r.stderr
