"""One call at the close of a book: the progress push, the highlights and the reading session, in one Python start.
Each step stands alone: a failure in one is its answer, never a reason to skip the next."""
import time

from . import db, kosync, readest
from .config import Config

MIN_SESSION_S = 60
MAX_SESSION_S = 12 * 3600


def _now() -> int:
    return int(time.time())


def _uptime(cfg: Config) -> float | None:
    try:
        return float(cfg.uptime_path.read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def _step(fn, *args, **kwargs) -> dict:
    try:
        return fn(*args, **kwargs)
    except Exception as e:  # noqa: BLE001  (a step's failure is its answer)
        return {"error": str(e) or type(e).__name__}


def _mark(cfg: Config, path: str):
    """(percentage now, the bp where the last session of this book ended); the mark then moves to the percentage."""
    with db.lock(cfg):
        conn = db.open_db(cfg)
        try:
            pct = kosync.percentage(cfg, conn, path)
            row = conn.execute("select bp from reading_marks where path = ?", (path,)).fetchone()
            if pct is not None:
                conn.execute("insert or replace into reading_marks(path, bp, at) values (?, ?, ?)",
                             (path, round(pct * 10000), _now()))
                conn.commit()
            return pct, None if row is None else row[0]
        finally:
            conn.close()


def _session(cfg: Config, path: str, opened_at: int, opened_uptime: float | None, closed_at: int | None = None,
             closed_uptime: float | None = None) -> dict:
    pct, mark = _mark(cfg, path)  # whatever the duration, the next session starts where this one ended
    # Awake time: the uptime counter stops while the device is suspended. The clocks of the pause itself, when the UI took them.
    # The pause's two clocks go together: one without the other would mix two moments.
    paused = closed_uptime is not None and closed_at is not None
    up = closed_uptime if paused else _uptime(cfg)
    now = closed_at if paused else _now()
    if opened_uptime is None or up is None:
        return {"skipped": "no-uptime"}
    if up < opened_uptime:
        return {"skipped": "reboot"}
    duration = int(min(now - opened_at, up - opened_uptime, MAX_SESSION_S))
    if duration < MIN_SESSION_S:
        return {"skipped": "short"}
    if pct is None:
        return {"skipped": "no-position"}
    end_bp = round(pct * 10000)
    return readest.send_session(cfg, path, opened_at, duration, end_bp if mark is None else mark, end_bp)


def close(cfg: Config, path: str, opened_at: int, opened_uptime: float | None, force: bool = False,
          jumped_to: int | None = None, push_progress: bool = True, closed_at: int | None = None,
          closed_uptime: float | None = None) -> dict:
    """{push, highlights, session}: each a result, {"error": text}, or None when its switch or sign-in is off.
    push_progress False: the UI's jump did not happen, so the local position must not overwrite the server's."""
    push = highlights = session = None
    if push_progress and kosync._active(cfg) is not None and kosync.auto_on(cfg):
        push = _step(kosync.push, cfg, path, force, jumped_to)
    if readest._settings(cfg) is not None:
        if readest.option_on(cfg, "highlights") and path.lower().endswith(".epub"):
            highlights = _step(readest.send_highlights, cfg, path)
        if readest.option_on(cfg, "sessions"):
            session = _step(_session, cfg, path, opened_at, opened_uptime, closed_at, closed_uptime)
    return {"push": push, "highlights": highlights, "session": session}
