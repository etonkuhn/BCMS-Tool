"""Copy bcm_tool.db to a location outside the OneDrive-synced project folder.

Run manually with `python backup_db.py`, or via the scheduled task set up
alongside this script (see README.md's Backups section). Uses sqlite3's
online backup API rather than a plain file copy, so it is safe to run while
the Flask app is running and the database is open.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "bcm_tool.db"
# NOTE: deliberately NOT under %LOCALAPPDATA% - the Microsoft Store-packaged
# Python interpreter used to run this app has its filesystem access to
# %LOCALAPPDATA% silently redirected by Windows to a per-package virtualized
# folder (AppData\Local\Packages\<PackageFamilyName>\LocalCache\Local\...).
# A plain folder under the user profile root is not subject to that
# redirection and is still outside this OneDrive-synced project folder.
BACKUP_DIR = Path(os.environ["USERPROFILE"]) / "BCM_Tool_Backups"
RETENTION_COUNT = 30  # keep the most recent 30 backups (~1 month at 1/day)
LOG_PATH = BACKUP_DIR / "backup.log"


def log(message: str) -> None:
    line = f"{datetime.now().isoformat(timespec='seconds')} {message}"
    print(line)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def backup() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    if not DB_PATH.exists():
        raise FileNotFoundError(f"source database not found: {DB_PATH}")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = BACKUP_DIR / f"bcm_tool_{stamp}.db"

    src_conn = sqlite3.connect(str(DB_PATH))
    dest_conn = sqlite3.connect(str(dest))
    try:
        with dest_conn:
            src_conn.backup(dest_conn)
    finally:
        dest_conn.close()
        src_conn.close()

    return dest


def prune() -> int:
    backups = sorted(BACKUP_DIR.glob("bcm_tool_*.db"), key=lambda p: p.name)
    to_remove = backups[:-RETENTION_COUNT] if len(backups) > RETENTION_COUNT else []
    for old in to_remove:
        old.unlink()
    return len(to_remove)


def main() -> int:
    try:
        dest = backup()
        removed = prune()
        log(f"OK backed up {DB_PATH} -> {dest} (pruned {removed} old backup(s))")
        return 0
    except Exception as exc:  # noqa: BLE001 - top-level script, log and exit non-zero
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        log(f"FAILED: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
