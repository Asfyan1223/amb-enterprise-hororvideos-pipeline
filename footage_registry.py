"""
footage_registry.py — AMB ENTERPRISE Pipeline
SQLite-backed registry for downloaded footage clips.

Database: config/footage_registry.db
Table   : clips
Columns : video_id  TEXT PRIMARY KEY
          filename  TEXT
          filepath  TEXT
          duration  REAL        (seconds)
          is_used   INTEGER     (0 = available, 1 = used in a video)

API
---
    registry = FootageRegistry()              # opens / creates DB
    registry.get_unused_clips()               # → List[dict]
    registry.total_unused_duration()          # → float (seconds)
    registry.insert_clip(video_id, ...)       # register new download
    registry.mark_used(video_ids)             # mark clips consumed
    registry.reset_if_all_used()              # recycle pool when exhausted
    registry.all_clips()                      # → List[dict]
    registry.close()
"""

import os
import sqlite3
from typing import Callable, Dict, List, Optional


DB_PATH = os.path.join(
    os.path.dirname(__file__), "config", "footage_registry.db"
)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS clips (
    video_id  TEXT PRIMARY KEY,
    filename  TEXT NOT NULL,
    filepath  TEXT NOT NULL,
    duration  REAL NOT NULL DEFAULT 0.0,
    is_used   INTEGER NOT NULL DEFAULT 0
);
"""

CREATE_QUEUE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS upload_queue (
    video_id            TEXT PRIMARY KEY,
    video_path          TEXT NOT NULL,
    metadata_path       TEXT NOT NULL,
    thumbnail_status    TEXT NOT NULL DEFAULT 'pending',
    timestamp_finished  TEXT NOT NULL,
    timestamp_uploaded  TEXT
);
"""


# ---------------------------------------------------------------------------
# Registry class
# ---------------------------------------------------------------------------

class FootageRegistry:
    """
    Thin wrapper around the footage SQLite database.
    Thread-safe for single-writer / single-reader use inside the pipeline.
    """

    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row   # rows behave like dicts
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute(CREATE_TABLE_SQL)
        self._conn.execute(CREATE_QUEUE_TABLE_SQL)
        self._conn.commit()

    # ------------------------------------------------------------------
    # Read helpers
    # ------------------------------------------------------------------

    def all_clips(self) -> List[Dict]:
        """Return every row in the clips table as a list of dicts."""
        cur = self._conn.execute("SELECT * FROM clips")
        return [dict(row) for row in cur.fetchall()]

    def get_unused_clips(self) -> List[Dict]:
        """Return all clips with is_used = 0 whose filepath still exists."""
        cur = self._conn.execute(
            "SELECT * FROM clips WHERE is_used = 0 ORDER BY rowid"
        )
        rows = [dict(row) for row in cur.fetchall()]
        # Filter out rows whose file has been deleted from disk
        return [r for r in rows if os.path.isfile(r["filepath"])]

    def total_unused_duration(self) -> float:
        """Sum of duration (seconds) for all unused clips still on disk."""
        return sum(r["duration"] for r in self.get_unused_clips())

    def clip_exists(self, video_id: str) -> bool:
        cur = self._conn.execute(
            "SELECT 1 FROM clips WHERE video_id = ?", (video_id,)
        )
        return cur.fetchone() is not None

    # ------------------------------------------------------------------
    # Write helpers
    # ------------------------------------------------------------------

    def insert_clip(
        self,
        video_id: str,
        filename: str,
        filepath: str,
        duration: float,
        height: int = 0,
    ):
        """
        Insert a new clip record.
        Silently ignores duplicate video_id (INSERT OR IGNORE).
        """
        self._conn.execute(
            """
            INSERT OR IGNORE INTO clips (video_id, filename, filepath, duration, is_used, height)
            VALUES (?, ?, ?, ?, 0, ?)
            """,
            (video_id, filename, os.path.abspath(filepath), duration, height),
        )
        self._conn.commit()

    def sync_directory(
        self,
        directory: str,
        log: Optional[Callable[[str], None]] = None,
    ) -> tuple:
        """
        Reconcile the database against video files already on disk.

        Rules:
          - Only inspect .mp4 and .mkv files (stable, finished downloads).
          - Skip any filename that looks like a yt-dlp temp fragment:
              • Contains '.f<digits>.' (e.g. video.f397.mp4)
              • Ends in .part
              • Ends in .webm  (often left as intermediate stream)
          - Derive video_id from the filename stem.
          - If already in DB → skip.
          - If new → probe duration with moviepy, INSERT with is_used = 0.

        Returns:
            (found, registered) integer counts.
        """
        import re
        # Regex: detects yt-dlp partial-stream filenames like video.f397.mp4
        _TEMP_PATTERN = re.compile(r'\.f\d+\.')

        if log is None:
            log = lambda _: None

        if not os.path.isdir(directory):
            log(f"[DATABASE] Sync skipped — directory not found: {directory}")
            return 0, 0

        found      = 0
        registered = 0

        for name in sorted(os.listdir(directory)):
            lower = name.lower()

            # ── Only accept finished video files (.mp4, .mkv, .webm, .m4v, .avi) ─────
            if not (lower.endswith(".mp4") or lower.endswith(".mkv") or lower.endswith(".webm") or lower.endswith(".m4v") or lower.endswith(".avi")):
                continue

            # ── Skip yt-dlp temp / partial files ────────────────────────────────────
            if lower.endswith(".part"):
                continue
            if _TEMP_PATTERN.search(lower):   # e.g. .f397.mp4
                continue

            found += 1
            filepath = os.path.abspath(os.path.join(directory, name))
            video_id = os.path.splitext(name)[0]   # stem IS the yt-dlp video_id

            if self.clip_exists(video_id):
                # Self-healing: if height is missing or zero, query and cache it
                cur = self._conn.execute("SELECT height FROM clips WHERE video_id = ?", (video_id,))
                row = cur.fetchone()
                if row and (row[0] is None or row[0] == 0):
                    try:
                        from moviepy.editor import VideoFileClip
                        clip = VideoFileClip(filepath)
                        h = clip.size[1] if clip.size else 0
                        clip.close()
                        if h > 0:
                            self._conn.execute("UPDATE clips SET height = ? WHERE video_id = ?", (h, video_id))
                            self._conn.commit()
                            log(f"[DATABASE] Self-healed height for existing clip {name} to {h}p")
                    except Exception:
                        pass
                continue  # already in DB

            # ── Probe duration & height ───────────────────────────────────────────────
            duration = 0.0
            height   = 0
            try:
                from moviepy.editor import VideoFileClip
                clip     = VideoFileClip(filepath)
                duration = clip.duration or 0.0
                height   = clip.size[1] if clip.size else 0
                clip.close()
            except Exception as e:
                log(f"[DATABASE] Skipping corrupted/unreadable file: {name}")
                continue

            if duration <= 0:
                log(f"[DATABASE] Skipping corrupted/unreadable file: {name}")
                continue

            self.insert_clip(
                video_id=video_id,
                filename=name,
                filepath=filepath,
                duration=duration,
                height=height,
            )
            log(
                f"[DATABASE] Registered existing local clip: "
                f"{name} ({duration / 60:.1f} mins, {height}p)"
            )
            registered += 1

        return found, registered

    def mark_used(self, video_ids: List[str]):
        """Mark specific clips as used (is_used = 1)."""
        if not video_ids:
            return
        placeholders = ",".join("?" * len(video_ids))
        self._conn.execute(
            f"UPDATE clips SET is_used = 1 WHERE video_id IN ({placeholders})",
            video_ids,
        )
        self._conn.commit()

    def reset_all(self):
        """
        Reset the entire pool (set is_used = 0 for all clips).
        Called automatically when every clip has been used at least once.
        """
        self._conn.execute("UPDATE clips SET is_used = 0")
        self._conn.commit()

    def reset_if_all_used(self, log: Optional[Callable[[str], None]] = None, target_res: int = 0):
        """
        If every clip matching target_res is marked is_used = 1, reset the
        pool so clips can be recycled. Returns True if a reset occurred.
        """
        if target_res > 0:
            cur = self._conn.execute("SELECT COUNT(*) FROM clips WHERE height >= ?", (target_res,))
            total = cur.fetchone()[0]
            if total == 0:
                return False
            cur = self._conn.execute("SELECT COUNT(*) FROM clips WHERE is_used = 0 AND height >= ?", (target_res,))
            unused = cur.fetchone()[0]
        else:
            cur = self._conn.execute("SELECT COUNT(*) FROM clips")
            total = cur.fetchone()[0]
            if total == 0:
                return False
            cur = self._conn.execute("SELECT COUNT(*) FROM clips WHERE is_used = 0")
            unused = cur.fetchone()[0]

        if unused == 0:
            if log:
                log(f"[DATABASE] All {total} suitable clip(s) are marked used — resetting pool for recycling.")
            if target_res > 0:
                self._conn.execute("UPDATE clips SET is_used = 0 WHERE height >= ?", (target_res,))
            else:
                self._conn.execute("UPDATE clips SET is_used = 0")
            self._conn.commit()
            return True
        return False

    # ------------------------------------------------------------------
    # Queue helpers
    # ------------------------------------------------------------------

    def add_to_queue(
        self,
        video_id: str,
        video_path: str,
        metadata_path: str,
        timestamp_finished: str,
    ):
        """Add or replace a video entry in the upload queue."""
        self._conn.execute(
            """
            INSERT OR REPLACE INTO upload_queue (video_id, video_path, metadata_path, thumbnail_status, timestamp_finished)
            VALUES (?, ?, ?, 'pending', ?)
            """,
            (video_id, os.path.abspath(video_path), os.path.abspath(metadata_path), timestamp_finished),
        )
        self._conn.commit()

    def get_pending_queue(self) -> List[Dict]:
        """Get all items in the queue that have not been uploaded yet."""
        cur = self._conn.execute(
            "SELECT * FROM upload_queue WHERE thumbnail_status != 'uploaded' ORDER BY timestamp_finished"
        )
        return [dict(row) for row in cur.fetchall()]

    def mark_uploaded(self, video_id: str, timestamp_uploaded: str):
        """Mark video as uploaded and record the timestamp."""
        self._conn.execute(
            """
            UPDATE upload_queue
            SET thumbnail_status = 'uploaded', timestamp_uploaded = ?
            WHERE video_id = ?
            """,
            (timestamp_uploaded, video_id),
        )
        self._conn.commit()

    def get_last_upload_time(self) -> Optional[str]:
        """Get the ISO timestamp of the last uploaded video."""
        cur = self._conn.execute(
            "SELECT MAX(timestamp_uploaded) FROM upload_queue WHERE thumbnail_status = 'uploaded'"
        )
        val = cur.fetchone()[0]
        return val

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


# ---------------------------------------------------------------------------
# Convenience accessor (returns a new open connection each call)
# ---------------------------------------------------------------------------

def open_registry(db_path: str = DB_PATH) -> FootageRegistry:
    """Open (or create) the footage registry and return a FootageRegistry instance."""
    return FootageRegistry(db_path=db_path)


# ---------------------------------------------------------------------------
# Standalone diagnostic
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    reg = open_registry()
    clips = reg.all_clips()
    print(f"Footage registry — {len(clips)} clip(s) in database:")
    for c in clips:
        status = "used" if c["is_used"] else "available"
        print(f"  [{status}] {c['filename']}  ({c['duration'] / 60:.1f} min)  id={c['video_id']}")
    unused_min = reg.total_unused_duration() / 60
    print(f"\nTotal unused duration: {unused_min:.1f} min")
    reg.close()
