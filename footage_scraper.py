"""
footage_scraper.py — AMB ENTERPRISE Pipeline
Downloads horror gameplay footage from YouTube using yt-dlp.

Smart download strategy (database-first):
  1. Open footage_registry.db and reset pool if all clips are used.
  2. Query unused clips — if they cover the threshold, skip downloads.
  3. Otherwise download only enough new clips to fill the gap.
  4. Register every successful download in the database.
"""

import os
import sys
import json
from typing import Callable, Dict, List, Optional

try:
    import yt_dlp
except ImportError:
    yt_dlp = None  # Will be caught at runtime

from footage_registry import open_registry

RESOLUTION_OPTIONS        = ["1080p", "720p", "480p"]
DEFAULT_RESOLUTION        = "720p"
FOOTAGE_THRESHOLD_MINUTES = 30    # Target total unused footage (minutes)
VIDEO_EXTENSIONS          = (".mp4", ".mkv", ".webm", ".m4v", ".avi")


# ---------------------------------------------------------------------------
# Progress hook — clean \r-based output, no spam
# ---------------------------------------------------------------------------

def _make_progress_hook(log: Callable[[str], None]):
    """
    Returns a yt-dlp progress hook that:
      - Uses \\r overwrite on stdout for download progress (no spam in GUI).
      - Calls log() for finished / error events (single clean lines).
    noprogress=True in ydl_opts disables yt-dlp's own built-in bar.
    """
    def clean_progress_hook(d):
        status = d.get("status", "")
        if status == "downloading":
            percent  = d.get("_percent_str", "0.0%").strip()
            speed    = d.get("_speed_str",   "?/s").strip()
            filename = os.path.basename(d.get("filename", ""))
            sys.stdout.write(f"\r[FOOTAGE] Downloading {filename}: {percent} @ {speed}   ")
            sys.stdout.flush()
        elif status == "finished":
            sys.stdout.write("\n")
            sys.stdout.flush()
            filename = os.path.basename(d.get("filename", ""))
            log(f"[FOOTAGE] ✓ Finished: {filename}")
        elif status == "error":
            sys.stdout.write("\n")
            sys.stdout.flush()
            filename = os.path.basename(d.get("filename", ""))
            log(f"[FOOTAGE] ✗ Error on: {filename}")
    return clean_progress_hook


# ---------------------------------------------------------------------------
# Duration probe (moviepy)
# ---------------------------------------------------------------------------

def _probe_duration(filepath: str) -> float:
    """
    Return the duration in seconds of *filepath* using moviepy.
    Returns 0.0 on any error.
    """
    try:
        from moviepy.editor import VideoFileClip
        clip = VideoFileClip(filepath)
        dur  = clip.duration or 0.0
        clip.close()
        return dur
    except Exception:
        return 0.0


# ---------------------------------------------------------------------------
# Scraper
# ---------------------------------------------------------------------------

def scrape_footage(
    output_dir: str = "output/footage",
    max_clips: int = 10,
    resolution: str = DEFAULT_RESOLUTION,
    oauth_path: Optional[str] = None,
    db_path: Optional[str] = None,
    log: Optional[Callable[[str], None]] = None,
) -> List[str]:
    """
    Database-aware footage provider.

    Decision flow:
      1. Open registry → reset pool if all clips used.
      2. If unused clips on disk already meet threshold → return them.
      3. Otherwise download up to `max_clips` new videos to fill the gap.
      4. Register every new download; return final list of unused clip paths.

    Args:
        output_dir:  Directory where footage files live.
        max_clips:   Max yt-dlp search results to attempt.
        resolution:  Resolution cap string, e.g. '720p'.
        oauth_path:  Optional path to a Netscape cookies file.
        log:         Logging callback.

    Returns:
        List of absolute paths to available (unused) clip files.
    """
    if log is None:
        log = print

    if yt_dlp is None:
        raise RuntimeError("yt_dlp is not installed. Run dependencies.py first.")

    # Parse resolution → int height
    try:
        target_res = int(resolution.lower().replace("p", ""))
    except (ValueError, AttributeError):
        log(f"[FOOTAGE] WARNING: Cannot parse resolution '{resolution}', defaulting to 720.")
        target_res = 720

    os.makedirs(output_dir, exist_ok=True)
    threshold_secs = FOOTAGE_THRESHOLD_MINUTES * 60

    # ── Step 1: Open registry, sync existing files, recycle if exhausted ────────
    registry = open_registry(db_path=db_path) if db_path else open_registry()

    # Reconcile DB against whatever is already sitting in output_dir on disk.
    log(f"[DATABASE] Syncing directory with registry: {os.path.abspath(output_dir)}")
    found, registered = registry.sync_directory(output_dir, log=log)
    log(f"[DATABASE] Sync complete — {found} file(s) found, {registered} newly registered.")

    registry.reset_if_all_used(log=log, target_res=target_res)

    # ── Step 2: Check unused clips already in the database (matching target resolution) ──
    unused_clips = registry.get_unused_clips()
    
    # Filter unused clips to ensure they meet our resolution target
    matching_clips = []
    for c in unused_clips:
        filepath = c["filepath"]
        h = 0
        try:
            from moviepy.editor import VideoFileClip
            clip = VideoFileClip(filepath)
            h = clip.size[1]
            clip.close()
        except Exception:
            continue
        
        if h >= target_res:
            matching_clips.append(c)
        else:
            log(f"[DATABASE] Local clip {os.path.basename(filepath)} is {h}p (target is {target_res}p) — forcing new download.")

    unused_secs = sum(c["duration"] for c in matching_clips)
    unused_mins = unused_secs / 60

    log(f"[DATABASE] Total matching unused footage available: {unused_mins:.1f} mins")

    if len(matching_clips) > 0:
        log(f"[DATABASE] Found suitable unused local clips ({unused_mins:.1f} mins). Skipping downloads.")
        registry.close()
        return [c["filepath"] for c in matching_clips]

    gap_secs = threshold_secs - unused_secs
    log(f"[FOOTAGE] Need {gap_secs / 60:.1f} more min of footage. Starting download...")

    # ── Step 3: Fetch search metadata (no download) ───────────────────────────
    search_query = f"ytsearch{max_clips}:no commentary horror gameplay"
    log(f"[FOOTAGE] Fetching search results for: {search_query}")
    log(f"[FOOTAGE] Resolution target: {target_res}p")
    log(f"[FOOTAGE] Output directory: {os.path.abspath(output_dir)}")

    search_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "playlistend": max_clips,
    }
    if oauth_path and os.path.isfile(oauth_path):
        search_opts["cookiefile"] = oauth_path

    info = None
    with yt_dlp.YoutubeDL(search_opts) as ydl:
        try:
            info = ydl.extract_info(search_query, download=False)
        except Exception as e:
            log(f"[FOOTAGE] Search failed: {e}")

    # ── Step 4: Download and register clips one by one ────────────────────────
    ydl_opts = {
        "format": f"bestvideo[height<={target_res}]+bestaudio/best[height<={target_res}]/best",
        "outtmpl": os.path.join(output_dir, "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "extract_flat": False,
        "ignoreerrors": True,
        "noprogress": True,
        "max_downloads": 1,
        "progress_hooks": [_make_progress_hook(log)],
    }
    if oauth_path and os.path.isfile(oauth_path):
        ydl_opts["cookiefile"] = oauth_path

    new_count = 0
    if info and "entries" in info:
        for entry in info.get("entries") or []:
            if entry is None:
                continue

            video_id = entry.get("id") or entry.get("url")
            if not video_id:
                continue

            # Ensure we have a clean alphanumeric/standard YouTube ID
            if "youtube.com" in video_id or "youtu.be" in video_id:
                continue

            # Skip clips already in the registry
            if registry.clip_exists(video_id):
                log(f"[DATABASE] Clip {video_id} already registered — skipping.")
                continue

            # Construct webpage URL safely
            webpage_url = entry.get("webpage_url") or entry.get("url") or f"https://www.youtube.com/watch?v={video_id}"
            if not webpage_url.startswith("http"):
                webpage_url = f"https://www.youtube.com/watch?v={video_id}"

            log(f"[FOOTAGE] Downloading new clip: {video_id} ({webpage_url})")
            
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                try:
                    ydl.download([webpage_url])
                except Exception as e:
                    log(f"[FOOTAGE] Download failed for {video_id}: {e}")
                    continue

            # Find the downloaded file on disk
            filepath = None
            for ext in ("mp4", "mkv", "webm", "m4v"):
                candidate = os.path.join(output_dir, f"{video_id}.{ext}")
                if os.path.isfile(candidate):
                    filepath = os.path.abspath(candidate)
                    break

            if not filepath:
                log(f"[FOOTAGE] Could not locate downloaded file for {video_id}")
                continue

            duration = _probe_duration(filepath)
            if duration <= 0:
                log(f"[DATABASE] Skipping corrupted/unreadable file: {os.path.basename(filepath)}")
                continue

            # Probe height
            h_val = 0
            try:
                from moviepy.editor import VideoFileClip
                clip = VideoFileClip(filepath)
                h_val = clip.size[1] if clip.size else 0
                clip.close()
            except Exception:
                pass

            filename = os.path.basename(filepath)
            registry.insert_clip(
                video_id=video_id,
                filename=filename,
                filepath=filepath,
                duration=duration,
                height=h_val,
            )
            log(f"[DATABASE] Registered: {filename} ({duration / 60:.1f} min, {h_val}p) → is_used=0")
            new_count += 1

            # Check if we now have enough footage to meet threshold
            current_unused_secs = registry.total_unused_duration()
            current_unused_mins = current_unused_secs / 60
            log(f"[DATABASE] Total unused footage available: {current_unused_mins:.1f} mins")
            if current_unused_secs >= threshold_secs:
                log(f"[DATABASE] Found sufficient unused local footage ({current_unused_mins:.1f} mins). Breaking download loop.")
                break

    log(f"[DATABASE] {new_count} new clip(s) added to registry.")

    # ── Step 5: Return the full unused pool (old + newly downloaded) ──────────
    final_unused = registry.get_unused_clips()
    registry.close()

    log(f"[FOOTAGE] Scrape complete. "
        f"{len(final_unused)} clip(s) available for assembly.")
    return [c["filepath"] for c in final_unused]


if __name__ == "__main__":
    settings_path = os.path.join(os.path.dirname(__file__), "config", "settings.json")
    with open(settings_path) as f:
        cfg = json.load(f)

    files = scrape_footage(
        output_dir="output/footage",
        resolution=cfg.get("footage_resolution", DEFAULT_RESOLUTION),
        oauth_path=cfg.get("youtube_oauth_path"),
    )
    print(f"\n{len(files)} clip(s) available:")
    for p in files:
        print(f"  {p}")
