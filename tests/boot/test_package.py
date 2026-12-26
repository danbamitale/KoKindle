import stat
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
STORE = 'mnt/us/.eink-sdk/usr/lib/kokindle-boot'


@pytest.fixture(scope='module')
def pkg(tmp_path_factory):
    out = tmp_path_factory.mktemp('out')
    ipk = subprocess.run(['sh', str(ROOT / 'tools' / 'build-boot-ipk.sh')], env={'KOKINDLE_BUILD_OUT': str(out), 'PATH': '/usr/bin:/bin'},
                         capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1]
    x = tmp_path_factory.mktemp('x')
    with tarfile.open(ipk) as t:
        t.extractall(x, filter='data')
    for inner in ('data', 'control'):
        (x / inner).mkdir()
        with tarfile.open(x / f'{inner}.tar.gz') as t:
            t.extractall(x / inner, filter='tar')
    return Path(ipk), x


def test_ipk_layout(pkg):
    ipk, x = pkg
    assert ipk.name == 'kppmods-kokindle-boot_0.1.3_kindlehf.ipk'
    for f in ('kokindle-boot.sh', 'install.sh', 'kokindle-boot.conf'):
        assert (x / 'data' / STORE / f).is_file(), f
    control = (x / 'control' / 'control').read_text()
    assert 'Package: kppmods-kokindle-boot' in control
    assert 'Version: 0.1.3' in control


def test_ipk_hooks(pkg):
    _, x = pkg
    post, pre = x / 'control' / 'postinst', x / 'control' / 'prerm'
    assert 'install.sh install' in post.read_text()
    assert 'install.sh remove' in pre.read_text()
    for f in (post, pre):
        assert stat.S_IMODE(f.stat().st_mode) == 0o755
