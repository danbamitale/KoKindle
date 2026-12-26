import pytest

import epub_fixtures


def fake_exe(tmp_path, body):
    exe = tmp_path / "fake-convert"
    exe.write_text(f"#!/bin/sh\n{body}\n")
    exe.chmod(0o755)
    return str(exe)


def test_a_failed_conversion_raises_with_calibres_stderr(tmp_path):
    exe = fake_exe(tmp_path, "echo 'boom: bad input' >&2; exit 3")
    with pytest.raises(RuntimeError, match=r"failed \(3\).*boom: bad input"):
        epub_fixtures.calibre_run(tmp_path / "a", tmp_path / "b", exe=exe)


def test_a_hung_conversion_times_out_with_the_stderr_so_far(tmp_path, monkeypatch):
    monkeypatch.setattr(epub_fixtures, "CALIBRE_TIMEOUT", 1)
    exe = fake_exe(tmp_path, "echo 'still working' >&2; sleep 30")
    with pytest.raises(RuntimeError, match=r"timed out after 1 s.*still working"):
        epub_fixtures.calibre_run(tmp_path / "a", tmp_path / "b", exe=exe)
