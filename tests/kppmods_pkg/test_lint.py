import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
KPPMODS = Path(os.environ.get('KPPMODS_ROOT', ROOT.parent / 'kppmods'))
pytestmark = pytest.mark.skipif(not (KPPMODS / 'node_modules/.bin/eslint').exists(), reason='kppmods has no ESLint')


def lint(folder):
    return subprocess.run([ROOT / 'tools' / 'lint-ui.sh', folder], capture_output=True, text=True)


def test_every_extension_is_clean():
    r = lint(ROOT / 'extension')
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize('code,name', [('export const A = () => <Nope />;\n', 'Nope'), ('export const a = () => nope();\n', 'nope')])
def test_an_undefined_component_or_name_fails(tmp_path, code, name):
    (tmp_path / 'x.jsx').write_text(code)
    r = lint(tmp_path)
    assert r.returncode == 1 and f"'{name}' is not defined" in r.stdout
