"""Kindle power state, so background refreshes never run while the device is asleep."""
import subprocess

LIPC = "/usr/bin/lipc-get-prop"


def _lipc() -> str | None:
    try:
        r = subprocess.run([LIPC, "com.lab126.powerd", "state"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def state() -> str | None:
    """powerd state ('active', 'screenSaver', 'readyToSuspend', 'suspended', ...); None off-device or unreadable."""
    out = _lipc()
    return out.strip() or None if out is not None else None


def awake(s: str | None) -> bool:
    return s is None or s == "active"
