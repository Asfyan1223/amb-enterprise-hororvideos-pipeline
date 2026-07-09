"""
main.py — AMB ENTERPRISE Pipeline
Orchestrator: wires all modules together into a single automated pipeline run.
Also provides helper utilities shared across modules (config loading, path helpers).

Smart Resume: each stage checks for existing output before running.
If a stage's artifact already exists on disk the stage is skipped and
its output is loaded directly, allowing crash recovery mid-pipeline.
"""

import glob
import json
import os
import threading
import time
from typing import Callable, Dict, Optional
from dotenv import load_dotenv

# Load environment variables on boot
load_dotenv()


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config", "settings.json")

DEFAULT_CONFIG = {
    "discord_channel_id": "",
    "discord_channel_name": "",
    "kokoro_voice": "am_michael",
    "footage_resolution": "720p",
    "youtube_oauth_path": "",
    "output_dir": "output",
    "target_duration_seconds": 1500,
    "autopilot_enabled": False,
    "publish_interval_hours": 24.0,
    "subtitles_enabled": False,
    "subtitles_color": "White",
    "subtitles_size": "28",
    "subtitles_position": "Bottom",
}


from config_manager import get_active_profile_name, load_profile, save_profile

def load_config() -> Dict:
    """Load configuration for the currently active profile."""
    return load_profile(get_active_profile_name())


def save_config(cfg: Dict):
    """Save configuration for the currently active profile."""
    save_profile(get_active_profile_name(), cfg)


# ---------------------------------------------------------------------------
# Output path helpers
# ---------------------------------------------------------------------------

def _safe_title(title: str) -> str:
    """Strip special characters for use in filenames."""
    return "".join(c for c in title if c.isalnum() or c in " _-").strip()[:40]


def get_output_paths(cfg: Dict, title: str) -> Dict[str, str]:
    """
    Generate deterministic (title-based, not timestamp-based) output paths
    so Smart Resume can find existing artifacts reliably across runs.
    """
    base  = cfg.get("output_dir", "output")
    tag   = _safe_title(title).replace(" ", "_")

    return {
        "script":   os.path.join(base, "scripts",  f"{tag}.txt"),
        "metadata": os.path.join(base, "metadata", f"{tag}_metadata.json"),
        "audio":    os.path.join(base, "audio",    f"{tag}.wav"),
        "footage":  os.path.join(base, "footage"),
        "final":    os.path.join(base, "final",    f"{tag}.mp4"),
    }


# ---------------------------------------------------------------------------
# Smart Resume helpers
# ---------------------------------------------------------------------------

def _find_existing_script(scripts_dir: str, title: str) -> Optional[str]:
    """
    Look for any .txt file in scripts_dir whose name contains the sanitised
    title slug.  Returns the path of the most-recently-modified match, or None.
    """
    slug = _safe_title(title).replace(" ", "_").lower()
    candidates = [
        p for p in glob.glob(os.path.join(scripts_dir, "*.txt"))
        if slug in os.path.basename(p).lower()
    ]
    if not candidates:
        return None
    return max(candidates, key=os.path.getmtime)


def _find_existing_audio(audio_dir: str, title: str) -> Optional[str]:
    """
    Look for any .wav file in audio_dir whose name contains the sanitised
    title slug.  Returns the most-recently-modified match, or None.
    """
    slug = _safe_title(title).replace(" ", "_").lower()
    candidates = [
        p for p in glob.glob(os.path.join(audio_dir, "*.wav"))
        if slug in os.path.basename(p).lower()
    ]
    if not candidates:
        return None
    return max(candidates, key=os.path.getmtime)


def _find_existing_thumbnail(thumbnails_dir: str, title: str) -> Optional[str]:
    """
    Look for any image file in thumbnails_dir whose name contains the sanitised
    title slug. Returns the path of the most-recently-modified match, or None.
    """
    slug = _safe_title(title).replace(" ", "_").lower()
    candidates = []
    import glob
    for ext in ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.bmp"):
        candidates.extend(glob.glob(os.path.join(thumbnails_dir, ext)))
    
    matched = [p for p in candidates if slug in os.path.basename(p).lower()]
    if not matched:
        return None
    return max(matched, key=os.path.getmtime)


# Thread-safe pipeline run state
_pipeline_running = False
_pipeline_lock = threading.Lock()
_autopilot_thread = None

def get_db_path(profile_name: Optional[str] = None) -> str:
    """Get profile-specific database file path."""
    from config_manager import get_active_profile_name, CONFIG_DIR
    p_name = profile_name or get_active_profile_name()
    return os.path.join(CONFIG_DIR, f"{p_name}_footage_registry.db")


def run_pipeline(
    title: Optional[str] = None,
    log: Optional[Callable[[str], None]] = None,
    on_complete: Optional[Callable[[str], None]] = None,
    profile_name: Optional[str] = None,
):
    """
    Execute the full automated pipeline with Smart Resume checkpoints:
      1. Check dependencies
      2. Generate script (Groq)          ← skipped if .txt already exists
      3. Synthesize audio (KPipeline)    ← skipped if .wav already exists
      4. Scrape CC footage (yt-dlp)
      5. Send title to Discord + await thumbnail
      6. Assemble final video (MoviePy)

    Args:
        title:       Video title. If None, a default is used.
        log:         Logging callback (GUI terminal or print).
        on_complete: Called with the final video path on success.
        profile_name: Name of the configuration profile to run.
    """
    global _pipeline_running
    if log is None:
        log = print

    log(f"[PIPELINE] Waiting to acquire pipeline lock for profile: '{profile_name or 'active'}'...")
    with _pipeline_lock:
        log(f"[PIPELINE] Pipeline lock acquired. Running...")
        _pipeline_running = True
        try:
            _run_pipeline_core(title=title, log=log, on_complete=on_complete, profile_name=profile_name)
        finally:
            _pipeline_running = False
            log(f"[PIPELINE] Pipeline lock released.")


def _run_pipeline_core(
    title: Optional[str] = None,
    log: Optional[Callable[[str], None]] = None,
    on_complete: Optional[Callable[[str], None]] = None,
    profile_name: Optional[str] = None,
):
    """
    Execute the full automated pipeline with Smart Resume checkpoints.
    """
    if log is None:
        log = print

    log("=" * 60)
    log("[PIPELINE] AMB ENTERPRISE Pipeline — Starting...")
    log("=" * 60)

    # ── 0. Load config & environment secrets ──
    from config_manager import load_profile
    cfg = load_profile(profile_name) if profile_name else load_config()
    
    # Load rotating API keys/secrets from environment variables (.env)
    groq_api_key1       = os.getenv("GROQ_API_KEY_1", "").strip()
    groq_api_key2       = os.getenv("GROQ_API_KEY_2", "").strip()
    groq_api_key3       = os.getenv("GROQ_API_KEY_3", "").strip()
    if not groq_api_key1 and not groq_api_key2 and not groq_api_key3:
        groq_api_key1 = os.getenv("GROQ_API_KEY", "").strip()
        
    discord_token       = os.getenv("DISCORD_TOKEN", "").strip()
    api_keys            = [k for k in [groq_api_key1, groq_api_key2, groq_api_key3] if k]
    
    discord_channel_raw = cfg.get("discord_channel_id", "")
    kokoro_voice        = cfg.get("kokoro_voice",        "am_michael")
    footage_resolution  = cfg.get("footage_resolution",  "720p")
    oauth_path          = cfg.get("youtube_oauth_path",  "")
    target_dur          = cfg.get("target_duration_seconds", 1500)
    base_dir            = cfg.get("output_dir", "output")

    if title is None:
        log("[PIPELINE] Title is None — Asking Groq to generate a unique horror story title...")
        try:
            from script_generator import StoryGenerator
            if api_keys:
                gen = StoryGenerator(api_keys)
                prompt = "Generate a short, unique, highly creative and spooky horror story title (3-5 words). Return ONLY the title, no quotes, no introduction, no concluding text."
                suggested = gen.rotator.complete(
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=20,
                    log=log
                ).strip().strip('"').strip("'").strip()
                if suggested and len(suggested) > 3 and "\n" not in suggested:
                    title = suggested
                    log(f"[PIPELINE] Generated unique title: '{title}'")
        except Exception as e:
            log(f"[PIPELINE] Title generation failed: {e}")

        if not title:
            import time
            title = f"The Midnight Terror {int(time.time())}"
            log(f"[PIPELINE] Fallback title: '{title}'")

    log(f"[PIPELINE] Video title: '{title}'")
    paths = get_output_paths(cfg, title)

    # ------------------------------------------------------------------
    # 1. Dependencies
    # ------------------------------------------------------------------
    log("\n[PIPELINE] ── Stage 1: Dependencies ──")
    from dependencies import check_and_install
    check_and_install(log=log)

    # ------------------------------------------------------------------
    # 2. Script generation  (Smart Resume: skip if .txt found)
    # ------------------------------------------------------------------
    log("\n[PIPELINE] ── Stage 2: Script Generation ──")

    scripts_dir = os.path.join(base_dir, "scripts")
    existing_script = _find_existing_script(scripts_dir, title)

    if existing_script:
        log(f"[RESUME] Existing script found. Skipping generation.")
        log(f"[RESUME]   → {existing_script}")
        with open(existing_script, "r", encoding="utf-8") as f:
            script_text = f.read()
        paths["script"] = existing_script

        # Load existing metadata if available
        if os.path.isfile(paths["metadata"]):
            try:
                with open(paths["metadata"], "r", encoding="utf-8") as f:
                    log(f"[RESUME] Existing metadata found: {paths['metadata']}")
            except Exception:
                pass
    else:
        valid_keys = [k for k in api_keys if k.strip()]
        if not valid_keys:
            log("[PIPELINE] ERROR: No Groq API keys configured. Aborting.")
            return

        from script_generator import generate_full_script
        script_result = generate_full_script(title=title, api_keys=valid_keys, log=log)
        script_text   = script_result["full_text"]

        os.makedirs(scripts_dir, exist_ok=True)
        with open(paths["script"], "w", encoding="utf-8") as f:
            f.write(script_text)
        log(f"[PIPELINE] Script saved: {paths['script']}")

        # Save Groq-generated YouTube metadata
        meta_data = {
            "yt_title": script_result.get("yt_title", title),
            "yt_description": script_result.get("yt_description", ""),
        }
        os.makedirs(os.path.dirname(paths["metadata"]), exist_ok=True)
        with open(paths["metadata"], "w", encoding="utf-8") as f:
            json.dump(meta_data, f, indent=4)
        log(f"[PIPELINE] Metadata saved: {paths['metadata']}")

    # ------------------------------------------------------------------
    # 3. TTS synthesis  (Smart Resume: skip if .wav found)
    # ------------------------------------------------------------------
    log("\n[PIPELINE] ── Stage 3: TTS Synthesis (KPipeline) ──")

    audio_dir      = os.path.join(base_dir, "audio")
    existing_audio = _find_existing_audio(audio_dir, title)

    if existing_audio:
        log(f"[RESUME] Existing audio found. Skipping TTS.")
        log(f"[RESUME]   → {existing_audio}")
        audio_path = existing_audio
        paths["audio"] = existing_audio
    else:
        from tts_engine import run_tts
        audio_path = run_tts(
            script_text=script_text,
            output_path=paths["audio"],
            voice=kokoro_voice,
            log=log,
        )

    # ── Stage 4: CC Footage Scraping ──
    log("\n[PIPELINE] ── Stage 4: CC Footage Scraping ──")
    from footage_scraper import scrape_footage
    footage_files = scrape_footage(
        output_dir=paths["footage"],
        resolution=footage_resolution,
        oauth_path=oauth_path if oauth_path else None,
        db_path=get_db_path(profile_name),
        log=log,
    )

    if not footage_files:
        log("[PIPELINE] ERROR: No footage downloaded. Aborting.")
        return

    # ── Stage 5: Discord Thumbnail Request ──
    log("\n[PIPELINE] ── Stage 5: Discord Thumbnail Request ──")
    thumbnail_path: Optional[str] = None
    thumbnail_event = threading.Event()

    def on_thumbnail(path: str):
        nonlocal thumbnail_path
        thumbnail_path = path
        log(f"[PIPELINE] Thumbnail received: {path}")
        thumbnail_event.set()

    # Check locally first!
    thumbnails_dir = os.path.join(base_dir, "thumbnails")
    existing_thumb = _find_existing_thumbnail(thumbnails_dir, title)

    if existing_thumb:
        log(f"[RESUME] Existing thumbnail found locally. Skipping Discord request.")
        log(f"[RESUME]   → {existing_thumb}")
        thumbnail_path = existing_thumb
    elif discord_token and discord_channel_raw:
        try:
            channel_id = int(discord_channel_raw)
            from discord_bridge import send_title_and_wait
            bridge = send_title_and_wait(
                title=title,
                token=discord_token,
                channel_id=channel_id,
                on_thumbnail_received=on_thumbnail,
                output_dir=thumbnails_dir,
                log=log,
            )
            log("[PIPELINE] Waiting for Discord thumbnail reply (timeout: 10 minutes)...")
            thumbnail_event.wait(timeout=600)
            bridge.stop()
        except Exception as e:
            log(f"[PIPELINE] Discord bridge error: {e}")
            log("[PIPELINE] Continuing without thumbnail...")
    else:
        log("[PIPELINE] Discord not configured — skipping thumbnail step.")

    # ── Stage 6: Video Assembly ──
    log("\n[PIPELINE] ── Stage 6: Video Assembly ──")
    subtitles_enabled  = cfg.get("subtitles_enabled", False)
    subtitles_color    = cfg.get("subtitles_color", "White")
    subtitles_size     = cfg.get("subtitles_size", "Large (90px)")
    subtitles_position = cfg.get("subtitles_position", "Bottom")

    from assembler import assemble_video
    final_path, used_video_ids = assemble_video(
        footage_paths=footage_files,
        audio_path=audio_path,
        thumbnail_path=thumbnail_path,
        output_path=paths["final"],
        target_duration=target_dur,
        script_path=paths["script"] if subtitles_enabled else None,
        subtitles_enabled=subtitles_enabled,
        subtitles_color=subtitles_color,
        subtitles_size=subtitles_size,
        subtitles_position=subtitles_position,
        log=log,
    )

    # Mark consumed clips in the registry so they aren't reused next run
    if used_video_ids:
        from footage_registry import open_registry
        reg = open_registry(db_path=get_db_path(profile_name))
        reg.mark_used(used_video_ids)
        reg.close()
        log(f"[DATABASE] Marked {len(used_video_ids)} clip(s) as used in registry.")

    # Add finished video to the upload_queue for Staging
    from datetime import datetime
    from footage_registry import open_registry
    timestamp_finished = datetime.now().isoformat()
    reg = open_registry(db_path=get_db_path(profile_name))
    reg.add_to_queue(
        video_id=os.path.splitext(os.path.basename(final_path))[0],
        video_path=final_path,
        metadata_path=paths["metadata"],
        timestamp_finished=timestamp_finished,
    )
    reg.close()
    log(f"[DATABASE] Video staged in upload queue: {os.path.basename(final_path)}")

    log("\n" + "=" * 60)
    log(f"[PIPELINE] ✓ COMPLETE — Final video: {final_path}")
    log("=" * 60)

    if on_complete:
        on_complete(final_path)


# ---------------------------------------------------------------------------
# Background runner (used by the GUI)
# ---------------------------------------------------------------------------

def run_pipeline_async(
    title: Optional[str] = None,
    log: Optional[Callable[[str], None]] = None,
    on_complete: Optional[Callable[[str], None]] = None,
    profile_name: Optional[str] = None,
) -> threading.Thread:
    """
    Run the pipeline in a daemon thread so it doesn't block the GUI.
    Returns the thread handle.
    """
    thread = threading.Thread(
        target=run_pipeline,
        kwargs={"title": title, "log": log, "on_complete": on_complete, "profile_name": profile_name},
        daemon=True,
        name="PipelineThread",
    )
    thread.start()
    return thread


# ---------------------------------------------------------------------------
# Autopilot Loop
# ---------------------------------------------------------------------------

def start_autopilot_loop(log_func: Optional[Callable[[str], None]] = None):
    """Start the autopilot loop in a background daemon thread."""
    global _autopilot_thread
    if _autopilot_thread is not None and _autopilot_thread.is_alive():
        return
    _autopilot_thread = threading.Thread(
        target=_autopilot_worker,
        args=(log_func,),
        daemon=True,
        name="AutopilotThread",
    )
    _autopilot_thread.start()


def _autopilot_worker(log_func: Optional[Callable[[str], None]]):
    log = log_func or print
    log("[AUTOPILOT] Sequential Autopilot worker thread initialized.")

    from datetime import datetime
    import youtube_uploader
    from config_manager import get_all_profiles, load_profile
    from footage_registry import open_registry

    while True:
        try:
            # 1. Iterate through all config profiles in the profiles/ directory
            profiles = get_all_profiles()

            for p_name in profiles:
                cfg = load_profile(p_name)
                enabled = cfg.get("autopilot_enabled", False)
                if not enabled:
                    continue

                interval_hours = float(cfg.get("publish_interval_hours", 24.0))
                db_path = get_db_path(p_name)

                # Open profile-specific registry database
                reg = open_registry(db_path=db_path)

                # ── TASK A: Interval-based Auto-Generation ─────────────────────────
                last_upload_str = reg.get_last_upload_time()
                trigger_new_video = False

                if not last_upload_str:
                    log(f"[AUTOPILOT] [{p_name}] No upload history found. Triggering first video generation.")
                    trigger_new_video = True
                else:
                    last_upload = datetime.fromisoformat(last_upload_str)
                    elapsed_hours = (datetime.now() - last_upload).total_seconds() / 3600.0
                    if elapsed_hours >= interval_hours:
                        log(
                            f"[AUTOPILOT] [{p_name}] Time since last upload ({elapsed_hours:.1f}h) "
                            f"exceeds interval ({interval_hours:.1f}h). Triggering video generation."
                        )
                        trigger_new_video = True

                if trigger_new_video:
                    log(f"[AUTOPILOT] [{p_name}] Trigger time hit. Waiting for pipeline lock...")
                    # Sequential lock prevents multiple profiles running pipelines concurrently
                    with _pipeline_lock:
                        log(f"[AUTOPILOT] [{p_name}] Lock acquired. Running pipeline...")
                        new_title = f"The Horror at Midnight {int(time.time())}"
                        try:
                            # Run synchronously on this background thread to block other profiles
                            _run_pipeline_core(title=new_title, log=log, profile_name=p_name)
                        except Exception as pe:
                            log(f"[AUTOPILOT] [{p_name}] Pipeline execution failed: {pe}")

                # ── TASK B: Queue-based Staging Uploads (>24 Hours Old) ────────────
                pending_queue = reg.get_pending_queue()
                for item in pending_queue:
                    video_id           = item["video_id"]
                    video_path         = item["video_path"]
                    metadata_path      = item["metadata_path"]
                    finished_str       = item["timestamp_finished"]

                    finished_time = datetime.fromisoformat(finished_str)
                    age_hours = (datetime.now() - finished_time).total_seconds() / 3600.0

                    if age_hours >= 24.0:
                        log(f"[AUTOPILOT] [{p_name}] Staged video {video_id} is {age_hours:.1f}h old. Checking thumbnail...")

                        thumbnails_dir = os.path.join(cfg.get("output_dir", "output"), "thumbnails")
                        thumbnail_path = _find_existing_thumbnail(thumbnails_dir, video_id)

                        if thumbnail_path:
                            log(f"[AUTOPILOT] [{p_name}] Found thumbnail: {thumbnail_path}")
                        else:
                            log(f"[AUTOPILOT] [{p_name}] WARNING: No thumbnail found for {video_id}. Uploading without thumbnail.")

                        log(f"[AUTOPILOT] [{p_name}] Executing YouTube Upload API for staged video {video_id}...")

                        # Perform YouTube Upload using profile-specific settings
                        oauth_path = cfg.get("youtube_oauth_path", "")
                        try:
                            yt_id = youtube_uploader.upload_to_youtube(
                                video_path=video_path,
                                metadata_path=metadata_path,
                                oauth_path=oauth_path if oauth_path else None,
                                log=log,
                            )
                            now_str = datetime.now().isoformat()
                            reg.mark_uploaded(video_id, now_str)
                            log(f"[AUTOPILOT] [{p_name}] Video {video_id} successfully uploaded! YouTube ID: {yt_id}")
                        except Exception as upload_exc:
                            log(f"[AUTOPILOT] [{p_name}] ERROR: Upload failed for {video_id}: {upload_exc}")

                reg.close()

        except Exception as err:
            log(f"[AUTOPILOT] Error in autopilot loop: {err}")

        # Check queue / uploads every hour
        time.sleep(3600)


if __name__ == "__main__":
    run_pipeline()
