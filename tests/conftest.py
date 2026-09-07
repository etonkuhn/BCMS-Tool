import sqlite3
from pathlib import Path

import pytest

import db

SCHEMA_PATH = Path(__file__).parent.parent / "schema.sql"


@pytest.fixture
def conn():
    """A disposable in-memory database, never bcm_tool.db, built the same way db.init_db() builds
    the real one (schema.sql, then db._migrate() for columns like site_threats.actions that were
    added after schema.sql existed and aren't in it)."""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    db._migrate(c)
    yield c
    c.close()
