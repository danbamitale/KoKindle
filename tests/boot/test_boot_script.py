import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / 'system' / 'kokindle-boot' / 'kokindle-boot.sh'

needs_non_root = pytest.mark.skipif(os.geteuid() == 0, reason="chmod 0o555 does not stop root writing")


@pytest.fixture
def box(tmp_path):
    us = tmp_path / 'us'
    (us / '.eink-sdk' / 'control').mkdir(parents=True)
    (us / '.eink-sdk' / 'control' / 'run').write_text('')
    (us / '.eink-sdk' / 'usr' / 'bin').mkdir(parents=True)
    (us / '.eink-sdk' / 'usr' / 'bin' / 'kppmods-start').write_text('')
    (us / 'kokindle').mkdir()
    mounts = tmp_path / 'mounts'
    mounts.write_text(f'/dev/loop0 {us} vfat rw 0 0\n')
    stub = tmp_path / 'start.sh'
    stub.write_text(f'#!/bin/sh\necho started\necho x >> {tmp_path}/called.txt\n'
                    f'[ "$(wc -l < {tmp_path}/called.txt)" -le "${{STUB_FAILS:-0}}" ] && exit 9\n'
                    'exit ${STUB_EXIT:-0}\n')
    stub.chmod(0o755)
    env = dict(os.environ, KOKINDLE_US=str(us), KOKINDLE_MOUNTS=str(mounts),
               KOKINDLE_PRETTYVERSION=str(tmp_path / 'prettyversion.txt'), KOKINDLE_BOOT_DELAY='0', KOKINDLE_RETRY_DELAY='0', KOKINDLE_MARKER=str(tmp_path / 'done'), KOKINDLE_START=str(stub))

    class Box:
        pass
    b = Box()
    b.tmp, b.us, b.mounts, b.env = tmp_path, us, mounts, env
    b.log = us / 'kokindle' / 'boot.log'
    b.pretty = tmp_path / 'prettyversion.txt'
    b.fw = us / 'kokindle' / 'firmware.txt'
    b.called = tmp_path / 'called.txt'
    b.run = lambda **extra: subprocess.run(['sh', str(SCRIPT)], env={**env, **extra}, capture_output=True, text=True)
    return b


def test_runs_start_and_logs_success(box):
    r = box.run()
    assert r.returncode == 0
    assert box.called.exists()
    assert 'exit=0' in box.log.read_text()


def test_noboot_skips_start(box):
    (box.us / 'kokindle' / 'noboot').write_text('')
    box.run()
    assert not box.called.exists()
    assert 'noboot' in box.log.read_text()


def test_skips_when_userstore_unmounted(box):
    box.mounts.write_text('/dev/root / ext3 ro 0 0\n')
    r = box.run()
    assert r.returncode == 0
    assert not box.called.exists()
    assert not box.log.exists()


def test_skips_when_sdk_missing(box):
    (box.us / '.eink-sdk' / 'control' / 'run').unlink()
    box.run()
    assert not box.called.exists()
    assert 'SDK' in box.log.read_text()


def test_logs_failure_and_exits_zero(box):
    r = box.run(STUB_EXIT='3')
    assert r.returncode == 0
    assert 'exit=3' in box.log.read_text()
    assert box.called.read_text().count('x') == 4


def test_retries_transient_failure(box):
    box.run(STUB_FAILS='1')
    log = box.log.read_text()
    assert box.called.read_text().count('x') == 2
    assert 'exit=9' in log and log.rstrip().endswith('exit=0')


def test_log_is_overwritten(box):
    box.run()
    (box.tmp / 'done').unlink()
    box.run()
    assert box.log.read_text().count('kokindle-boot: start') == 1


def test_runs_once_per_boot(box):
    box.run()
    box.run()
    assert box.called.read_text().count('x') == 1
    log = box.log.read_text()
    assert 'exit=0' in log and 'already ran this boot' in log


@pytest.fixture
def sleeps(box):
    log = box.tmp / 'sleeps.txt'
    stub = box.tmp / 'sleep.sh'
    stub.write_text(f'#!/bin/sh\necho "$1" >> {log}\n')
    stub.chmod(0o755)
    env = {k: v for k, v in box.env.items() if k not in ('KOKINDLE_BOOT_DELAY', 'KOKINDLE_RETRY_DELAY')}
    env['KOKINDLE_SLEEP'] = str(stub)
    run = lambda **extra: subprocess.run(['sh', str(SCRIPT)], env={**env, **extra}, capture_output=True, text=True)
    return run, lambda: log.read_text().split() if log.exists() else []


def test_waits_5s_before_first_attempt(box, sleeps):
    run, slept = sleeps
    run()
    assert box.called.read_text().count('x') == 1
    assert slept() == ['5']


def test_backs_off_between_attempts(box, sleeps):
    run, slept = sleeps
    run(STUB_FAILS='9')
    assert box.called.read_text().count('x') == 4
    assert slept() == ['5', '5', '10', '20']


def test_hung_start_is_killed_and_retried(box):
    hang = box.tmp / 'hang.sh'
    hang.write_text(f'#!/bin/sh\necho x >> {box.called}\nexec sleep 30\n')
    hang.chmod(0o755)
    r = box.run(KOKINDLE_START=str(hang), KOKINDLE_START_TIMEOUT='1')
    assert r.returncode == 0
    assert box.called.read_text().count('x') == 4
    log = box.log.read_text()
    assert log.count('timed out after 1s') == 4
    assert 'attempt 4' in log


def test_start_finishing_in_time_is_not_timed_out(box):
    box.run(KOKINDLE_START_TIMEOUT='5')
    assert 'timed out' not in box.log.read_text()
    assert 'exit=0' in box.log.read_text()


@needs_non_root
def test_logs_to_var_run_when_userstore_read_only(box):
    fallback = box.tmp / 'var-run.log'
    (box.us / 'kokindle').chmod(0o555)
    try:
        r = box.run(KOKINDLE_FALLBACK_LOG=str(fallback))
    finally:
        (box.us / 'kokindle').chmod(0o755)
    assert r.returncode == 0
    assert box.called.exists()
    assert not box.log.exists()
    text = fallback.read_text()
    assert 'exit=0' in text and str(box.log) in text


def test_userstore_writable_does_not_use_fallback(box):
    fallback = box.tmp / 'var-run.log'
    box.run(KOKINDLE_FALLBACK_LOG=str(fallback))
    assert not fallback.exists()


@needs_non_root
def test_unwritable_logs_everywhere_still_starts(box):
    (box.us / 'kokindle').chmod(0o555)
    try:
        r = box.run(KOKINDLE_FALLBACK_LOG=str(box.tmp / 'no' / 'such' / 'dir.log'))
    finally:
        (box.us / 'kokindle').chmod(0o755)
    assert r.returncode == 0
    assert box.called.exists()


def test_first_run_records_firmware_without_change_line(box):
    box.pretty.write_text('Kindle 5.19.6 (1234567890)\n')
    box.run()
    assert box.fw.read_text().strip() == 'Kindle 5.19.6 (1234567890)'
    assert box.log.read_text().splitlines()[0].startswith('kokindle-boot: start')
    assert 'firmware changed' not in box.log.read_text()
    assert box.called.exists()


def test_firmware_change_is_first_log_line_and_start_still_runs(box):
    box.fw.write_text('Kindle 5.19.6\n')
    box.pretty.write_text('Kindle 5.20.1\n')
    box.run()
    lines = box.log.read_text().splitlines()
    assert lines[0] == 'firmware changed: Kindle 5.19.6 -> Kindle 5.20.1'
    assert lines[1].startswith('kokindle-boot: start')
    assert box.fw.read_text().strip() == 'Kindle 5.20.1'
    assert box.called.exists() and 'exit=0' in lines


def test_same_firmware_logs_no_change(box):
    box.fw.write_text('Kindle 5.19.6\n')
    box.pretty.write_text('Kindle 5.19.6\n')
    box.run()
    assert 'firmware changed' not in box.log.read_text()
    assert box.fw.read_text().strip() == 'Kindle 5.19.6'


def test_firmware_change_logged_even_when_start_is_skipped(box):
    box.fw.write_text('old\n')
    box.pretty.write_text('new\n')
    (box.us / 'kokindle' / 'noboot').write_text('')
    box.run()
    lines = box.log.read_text().splitlines()
    assert lines[0] == 'firmware changed: old -> new' and 'noboot' in box.log.read_text()
    assert box.fw.read_text().strip() == 'new'


def test_missing_prettyversion_changes_nothing(box):
    box.fw.write_text('old\n')
    box.run()
    assert box.fw.read_text() == 'old\n'
    assert box.log.read_text().splitlines()[0].startswith('kokindle-boot: start')
    assert 'firmware changed' not in box.log.read_text() and box.called.exists()


@needs_non_root
def test_unwritable_firmware_file_does_not_stop_start(box):
    box.fw.write_text('old\n')
    box.fw.chmod(0o444)
    box.pretty.write_text('new\n')
    try:
        r = box.run()
    finally:
        box.fw.chmod(0o644)
    assert r.returncode == 0 and box.called.exists()
    assert box.log.read_text().startswith('firmware changed: old -> new')


def test_already_ran_does_not_repeat_firmware_check(box):
    box.pretty.write_text('one\n')
    box.run()
    box.fw.write_text('zero\n')
    box.run()
    assert box.fw.read_text() == 'zero\n'


def test_missing_control_run_names_recovery(box):
    (box.us / '.eink-sdk' / 'control' / 'run').unlink()
    box.run()
    line = [l for l in box.log.read_text().splitlines() if l.startswith('skipped')][0]
    assert 'control/run missing' in line and 'see the readme, Recovery' in line
    assert 'kppmods-rollback' not in line
    assert f'reinstall kppmods from {box.us}/kokindle/kppmods-current/' in line
    assert not box.called.exists()


def test_missing_kppmods_start_names_recovery(box):
    (box.us / '.eink-sdk' / 'usr' / 'bin' / 'kppmods-start').unlink()
    box.run()
    line = [l for l in box.log.read_text().splitlines() if l.startswith('skipped')][0]
    assert 'kppmods-start missing' in line
    assert f'reinstall kppmods from {box.us}/kokindle/kppmods-current/' in line
    assert not box.called.exists()


def test_paths_are_overridable(box):
    r = box.run(KOKINDLE_CONTROL_RUN=str(box.tmp / 'none'))
    assert 'control/run missing' in box.log.read_text() and r.returncode == 0
    box.run(KOKINDLE_KPPMODS_START=str(box.tmp / 'none'))
    assert 'kppmods-start missing' in box.log.read_text()


def test_normal_run_leaves_no_watchdog_sleep(box):
    r = box.run(KOKINDLE_START_TIMEOUT='7919')
    assert r.returncode == 0 and 'exit=0' in box.log.read_text()
    left = subprocess.run(['pgrep', '-f', 'sleep 7919'], capture_output=True, text=True)
    assert left.stdout.strip() == ''


def test_failed_attempts_leave_no_watchdog_sleep(box):
    box.run(KOKINDLE_START_TIMEOUT='7918', STUB_EXIT='3')
    left = subprocess.run(['pgrep', '-f', 'sleep 7918'], capture_output=True, text=True)
    assert left.stdout.strip() == ''
