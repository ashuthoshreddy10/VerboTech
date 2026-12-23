"""Back up a SQLite database, and restore it.

    python -m jobs.backup                      # make one now
    python -m jobs.backup --list
    python -m jobs.backup --restore FILE       # stop the server first

The API makes one a day by itself. PostgreSQL is backed up by the ``backup``
service in docker-compose.yml instead.
"""
from __future__ import annotations

import argparse
import datetime
import gzip
import logging
import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from sqlalchemy.engine import make_url

from db import DATABASE_URL, IS_SQLITE

logger = logging.getLogger(__name__)

PREFIX = "confidence-"


def database_file() -> Path | None:
    name = make_url(DATABASE_URL).database if IS_SQLITE else None
    return Path(name) if name and name != ":memory:" else None


def backup_dir() -> Path:
    configured = os.getenv("BACKUP_DIR", "").strip()
    if configured:
        return Path(configured)
    source = database_file()
    return (source.parent if source else Path(".")) / "backups"


def keep_days() -> int:
    return max(1, int(os.getenv("BACKUP_KEEP_DAYS", "14")))


def existing() -> list[Path]:
    """Oldest first."""
    return sorted(backup_dir().glob(f"{PREFIX}*.db.gz"))


def _check(path: Path) -> None:
    with closing(sqlite3.connect(path)) as conn:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        tables = conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    if result != "ok" or not tables:
        raise RuntimeError(f"{path.name} is not a usable database: {result}")


def _snapshot(source: Path, target: Path) -> None:
    """Copy safely while the server is writing."""
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)


def _unpack(archive: Path, target: Path) -> None:
    with gzip.open(archive, "rb") as packed, open(target, "wb") as out:
        shutil.copyfileobj(packed, out)
    _check(target)


def create(source: Path | None = None) -> Path:
    source = source or database_file()
    if source is None or not source.is_file():
        raise FileNotFoundError("There is no SQLite database file to back up")
    folder = backup_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    final = folder / f"{PREFIX}{stamp}.db.gz"
    partial = final.with_suffix(".partial")

    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "copy.db"
        _snapshot(source, copy)
        with open(copy, "rb") as raw, gzip.open(partial, "wb") as packed:
            shutil.copyfileobj(raw, packed)
        # Unpacked again: a backup nobody has opened is only a hope.
        _unpack(partial, Path(tmp) / "verify.db")
    os.replace(partial, final)

    # Only after a good one exists, and never the newest.
    cutoff = time.time() - keep_days() * 86400
    for old in existing()[:-1]:
        if old.stat().st_mtime < cutoff:
            old.unlink()
    logger.info("Database backed up to %s", final)
    return final


def create_if_due(max_age_hours: float = 24) -> Path | None:
    if (source := database_file()) is None or not source.is_file():
        return None
    backups = existing()
    if backups and time.time() - backups[-1].stat().st_mtime < max_age_hours * 3600:
        return None
    return create(source)


def restore(archive: Path) -> Path:
    """Put a backup in place, saving the current database first."""
    target = database_file()
    if target is None:
        raise RuntimeError("DATABASE_URL is not a SQLite file")
    with tempfile.TemporaryDirectory() as tmp:
        incoming = Path(tmp) / "incoming.db"
        _unpack(archive, incoming)
        saved = create(target) if target.is_file() else None
        _snapshot(incoming, target)
    if saved:
        logger.info("The database as it was is saved in %s", saved)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--restore", type=Path, metavar="FILE")
    args = parser.parse_args()
    if args.list:
        for path in existing():
            print(f"{path}  {path.stat().st_size / 1024:.0f} KB")
    elif args.restore:
        print(f"Restored {restore(args.restore)}")
    else:
        print(f"Saved {create()}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
