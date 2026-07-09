"""
system_setup.py — AMB ENTERPRISE Startup Sequence
Self-initializes operational directories and database schemas on fresh environments.
"""

import os
import sqlite3

def initialize_environment():
    """
    Creates required folders and SQLite databases/tables for cold startups.
    """
    base_dir = os.path.dirname(os.path.abspath(__file__))

    # 1. Operational Directories to create
    directories = [
        os.path.join(base_dir, "config"),
        os.path.join(base_dir, "config", "profiles"),
        os.path.join(base_dir, "profiles"),
        os.path.join(base_dir, "output"),
        os.path.join(base_dir, "output", "scripts"),
        os.path.join(base_dir, "output", "audio"),
        os.path.join(base_dir, "output", "footage"),
        os.path.join(base_dir, "output", "thumbnails"),
        os.path.join(base_dir, "output", "final"),
    ]

    for path in directories:
        os.makedirs(path, exist_ok=True)

    # 2. Database schemas to forge
    CREATE_CLIPS_TABLE = """
    CREATE TABLE IF NOT EXISTS clips (
        video_id  TEXT PRIMARY KEY,
        filename  TEXT NOT NULL,
        filepath  TEXT NOT NULL,
        duration  REAL NOT NULL DEFAULT 0.0,
        is_used   INTEGER NOT NULL DEFAULT 0,
        height    INTEGER DEFAULT 0
    );
    """

    CREATE_QUEUE_TABLE = """
    CREATE TABLE IF NOT EXISTS upload_queue (
        video_id            TEXT PRIMARY KEY,
        video_path          TEXT NOT NULL,
        metadata_path       TEXT NOT NULL,
        thumbnail_status    TEXT NOT NULL DEFAULT 'pending',
        timestamp_finished  TEXT NOT NULL,
        timestamp_uploaded  TEXT
    );
    """

    # We forge the shared footage database and the default profile database
    db_files = [
        os.path.join(base_dir, "config", "footage_registry.db"),
        os.path.join(base_dir, "config", "default_footage_registry.db"),
    ]

    for db_path in db_files:
        try:
            conn = sqlite3.connect(db_path)
            conn.execute(CREATE_CLIPS_TABLE)
            conn.execute(CREATE_QUEUE_TABLE)
            # Ensure height column exists if database was created by older version
            try:
                conn.execute("ALTER TABLE clips ADD COLUMN height INTEGER DEFAULT 0")
            except sqlite3.OperationalError:
                pass
            conn.commit()
            conn.close()
        except Exception as e:
            print(f"[STARTUP] Warning: Could not initialize database {os.path.basename(db_path)}: {e}")
