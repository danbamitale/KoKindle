import os
from dataclasses import dataclass
from pathlib import Path

READABLE_EXTS = frozenset({"pdf", "kfx", "azw", "azw3", "mobi", "prc", "txt"})
BOOK_EXTS = READABLE_EXTS | {"epub", "cbz"}
STORE_ROOT = "Downloads"
COVER_MAX_BYTES = 2 * 1024 * 1024
ORPHAN_TTL_S = 30 * 86400
SETTINGS_PATH = "/mnt/us/.eink-sdk/var/lib/kppmods/data/kokindle.json"
ANNOTATIONS_ROOT = "/mnt/us/system/ksdk/.annotations"
UPTIME_PATH = "/proc/uptime"


class IndexerError(Exception):
    pass


def utf8_name(name: str) -> bool:
    try:
        name.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def is_store(rel: str) -> bool:
    return rel == STORE_ROOT or rel.startswith(STORE_ROOT + "/")


@dataclass(frozen=True)
class Config:
    documents: Path
    state: Path
    cc_db: Path
    settings: Path = Path(SETTINGS_PATH)
    annotations_root: Path = Path(ANNOTATIONS_ROOT)
    uptime_path: Path = Path(UPTIME_PATH)

    @property
    def db_path(self) -> Path:
        return self.state / "index.db"

    @property
    def kosync_path(self) -> Path:
        return self.state / "kosync.json"

    @property
    def kosync_custom_path(self) -> Path:
        return self.state / "kosync-custom.json"

    @property
    def kosync_prefs_path(self) -> Path:
        """Sync automatically, kept while no login exists (kosync.json's presence means a login)."""
        return self.state / "kosync-prefs.json"

    @property
    def readest_path(self) -> Path:
        return self.state / "readest.json"

    @property
    def readest_signin_path(self) -> Path:
        return self.state / "readest-signin.json"

    @property
    def readest_uploads_signin_path(self) -> Path:
        return self.state / "readest-uploads-signin.json"

    @property
    def readest_uploads_pending_path(self) -> Path:
        """Book records whose file is uploaded but whose /api/sync is not yet confirmed. No secrets."""
        return self.state / "readest-uploads-pending.json"

    @property
    def readest_lock_path(self) -> Path:
        return self.state / "readest.lock"

    @property
    def tmp(self) -> Path:
        """Where 7b.1 first kept partial downloads. Only the cleanup of leftovers still reads it."""
        return self.state / "tmp"

    @property
    def downloads(self) -> Path:
        """Partial and finished-but-unplaced downloads. Inside documents/ because /mnt/us is FUSE and refuses
        a rename or link from <state> into documents/; the scan skips dot-names."""
        return self.documents / ".kokindle-downloads"

    @property
    def covers(self) -> Path:
        return self.state / "covers"

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ.get
        return cls(
            documents=Path(env("KOKINDLE_DOCUMENTS", "/mnt/us/documents")),
            state=Path(env("KOKINDLE_STATE", "/mnt/us/kokindle")),
            cc_db=Path(env("KOKINDLE_CC_DB", "/var/local/cc.db")),
            settings=Path(env("KOKINDLE_SETTINGS", SETTINGS_PATH)),
            annotations_root=Path(env("KOKINDLE_ANNOTATIONS", ANNOTATIONS_ROOT)),
            uptime_path=Path(env("KOKINDLE_UPTIME", UPTIME_PATH)),
        )
