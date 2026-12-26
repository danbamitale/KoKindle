import os
import signal
import stat
import subprocess
import time
from pathlib import Path

import pytest

DIR = Path(__file__).resolve().parents[2] / 'system' / 'kokindle-boot'
INSTALL = DIR / 'install.sh'
CONF = DIR / 'kokindle-boot.conf'

needs_non_root = pytest.mark.skipif(os.geteuid() == 0, reason="chmod 0o555 does not stop root writing")

STORE_SCRIPT = '/mnt/us/.eink-sdk/usr/lib/kokindle-boot/kokindle-boot.sh'


@pytest.fixture
def box(tmp_path):
    log = tmp_path / 'mounts.log'
    mount = tmp_path / 'mount'
    mount.write_text(f'#!/bin/sh\necho "mount $*" >> {log}\n'
                     '[ "$*" = "-o remount,rw /" ] && exit ${MOUNT_EXIT_REMOUNT_RW:-0}\n'
                     '[ "$*" = "-o remount,ro /" ] && exit ${MOUNT_EXIT_REMOUNT_RO:-0}\nexit 0\n')
    umount = tmp_path / 'umount'
    umount.write_text(f'#!/bin/sh\necho "umount $*" >> {log}\nexit ${{UMOUNT_EXIT:-0}}\n')
    for f in (mount, umount):
        f.chmod(0o755)
    bind = tmp_path / 'root'
    (bind / 'etc' / 'upstart').mkdir(parents=True)
    env = dict(os.environ, KOKINDLE_MOUNT=str(mount), KOKINDLE_UMOUNT=str(umount), KOKINDLE_BIND_DIR=str(bind))

    class Box:
        pass
    b = Box()
    b.env = env
    b.job = bind / 'etc' / 'upstart' / 'kokindle-boot.conf'
    b.upstart = bind / 'etc' / 'upstart'
    b.calls = lambda: log.read_text().splitlines() if log.exists() else []
    b.run = lambda action, **extra: subprocess.run(['sh', str(INSTALL), action], env={**env, **extra},
                                                   capture_output=True, text=True)
    return b


def test_install_writes_job_0644(box):
    r = box.run('install')
    assert r.returncode == 0, r.stderr
    assert box.job.read_bytes() == CONF.read_bytes()
    assert stat.S_IMODE(box.job.stat().st_mode) == 0o644
    calls = box.calls()
    rw = calls.index('mount -o remount,rw /')
    bind = next(i for i, c in enumerate(calls) if '--bind' in c)
    assert rw < bind
    assert calls[-1] == 'mount -o remount,ro /'


def test_remove_deletes_from_bound_root(box):
    box.run('install')
    r = box.run('remove')
    assert r.returncode == 0, r.stderr
    assert not box.job.exists()
    assert box.calls()[-1] == 'mount -o remount,ro /'


def test_remove_when_absent_succeeds(box):
    assert box.run('remove').returncode == 0


def test_install_aborts_when_remount_fails(box):
    r = box.run('install', MOUNT_EXIT_REMOUNT_RW='1')
    assert r.returncode != 0
    assert not box.job.exists()
    assert not any('--bind' in c for c in box.calls())


@needs_non_root
def test_readonly_restored_when_copy_fails(box):
    box.upstart.chmod(0o555)
    try:
        r = box.run('install')
    finally:
        box.upstart.chmod(0o755)
    assert r.returncode != 0
    assert box.calls()[-1] == 'mount -o remount,ro /'


def test_conf_launches_store_script():
    text = CONF.read_text()
    assert 'start on framework_ready' in text
    assert STORE_SCRIPT in text


def test_failed_readonly_remount_reports_failure(box):
    r = box.run('install', MOUNT_EXIT_REMOUNT_RO='1')
    assert r.returncode != 0
    assert 'read-write' in r.stderr


def test_readonly_restored_when_bind_dir_cannot_be_made(box):
    # Without KOKINDLE_BIND_DIR the script makes one under /var/run, which a test user cannot write.
    r = box.run('install', KOKINDLE_BIND_DIR='')
    assert r.returncode != 0
    assert box.calls()[-1] == 'mount -o remount,ro /'


def test_failed_umount_is_reported_and_root_still_readonly(box):
    r = box.run('install', UMOUNT_EXIT='1')
    assert r.returncode == 0
    assert box.job.read_bytes() == CONF.read_bytes()
    assert 'still bound until reboot' in r.stderr
    assert box.calls()[-1] == 'mount -o remount,ro /'


def test_signal_during_install_unbinds_and_restores_readonly(box, tmp_path):
    fifo = tmp_path / 'job.fifo'
    os.mkfifo(fifo)
    p = subprocess.Popen(['sh', str(INSTALL), 'install'], env={**box.env, 'KOKINDLE_JOB_SRC': str(fifo)},
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        for _ in range(100):
            if any('--bind' in c for c in box.calls()):
                break
            time.sleep(0.05)
        else:
            pytest.fail('install never reached the bind mount')
        time.sleep(0.3)  # cp now blocks on the fifo
        os.killpg(p.pid, signal.SIGTERM)
        p.communicate(timeout=10)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
    assert p.returncode != 0
    calls = box.calls()
    assert any(c.startswith('umount') for c in calls)
    assert calls[-1] == 'mount -o remount,ro /'
    assert not box.job.exists()
