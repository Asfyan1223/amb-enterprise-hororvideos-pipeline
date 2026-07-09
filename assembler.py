"""
assembler.py — AMB ENTERPRISE Pipeline
Combines CC gameplay footage, Kokoro audio track, and Discord thumbnail
into the final 25-minute horror video using MoviePy.

Footage behaviour:
  - If total footage < target_duration: clips are tiled/looped until long enough.
  - If total footage > target_duration: the concatenated clip is trimmed.
  - Final video duration is determined by the audio track length
    (if audio < 25 min the video is trimmed to match audio length).
"""

import os
import sys

# Force MoviePy to find ImageMagick on Windows
try:
    # Check .env first, then fallback dynamically or statically
    imagemagick_path = os.getenv("IMAGEMAGICK_PATH", "").strip()
    if not imagemagick_path:
        import glob
        # Search dynamically under Program Files
        candidates = glob.glob(r"C:\Program Files\ImageMagick-*\magick.exe")
        if candidates:
            imagemagick_path = candidates[0]
        else:
            imagemagick_path = r"C:\Program Files\ImageMagick-7.1.1-Q16-HDRI\magick.exe"
            
    from moviepy.config import change_settings
    change_settings({"IMAGEMAGICK_BINARY": imagemagick_path})
except Exception:
    pass

from typing import Callable, List, Optional, Tuple
from proglog import ProgressBarLogger

import PIL.Image
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS

from moviepy.editor import (
    VideoFileClip,
    AudioFileClip,
    ImageClip,
    concatenate_videoclips,
    CompositeVideoClip,
    TextClip,
)
from moviepy.video.fx.all import fadein, fadeout

TARGET_DURATION = 1500          # seconds (25 minutes)
THUMBNAIL_DISPLAY_SECONDS = 5   # How long the thumbnail intro card shows
THUMBNAIL_FADE_DURATION = 1.0   # Fade-in/out duration for the thumbnail overlay
OUTPUT_FPS = 30
OUTPUT_VIDEO_CODEC = "libx264"
OUTPUT_AUDIO_CODEC = "aac"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _tile_clips(clips: List["VideoFileClip"], target_duration: float) -> "VideoFileClip":
    """
    Concatenate clips repeatedly until total duration >= target_duration,
    then trim to exactly target_duration.
    """
    total = sum(c.duration for c in clips)
    if total == 0:
        raise ValueError("All footage clips have zero duration.")

    tiled = list(clips)
    while sum(c.duration for c in tiled) < target_duration:
        # Add clips from the original list again (loop)
        tiled.extend(clips)

    merged = concatenate_videoclips(tiled, method="compose")
    return merged.subclip(0, target_duration)


def _load_footage(
    footage_paths: List[str],
    target_duration: float,
    log: Callable[[str], None],
) -> "VideoFileClip":
    """
    Load all footage files, loop if necessary, return a single clip.
    """
    log(f"[ASSEMBLER] Loading {len(footage_paths)} footage clip(s)...")
    loaded: List[VideoFileClip] = []

    for path in footage_paths:
        try:
            clip = VideoFileClip(path, audio=False)  # Explicitly discard any audio
            loaded.append(clip)
            log(f"[ASSEMBLER]   ✓ {os.path.basename(path)} ({clip.duration:.1f}s)")
        except Exception as e:
            log(f"[ASSEMBLER]   ✗ Failed to load {os.path.basename(path)}: {e}")

    if not loaded:
        raise RuntimeError("No footage clips could be loaded.")

    total_duration = sum(c.duration for c in loaded)
    log(f"[ASSEMBLER] Total raw footage: {total_duration:.1f}s — target: {target_duration}s")

    if total_duration < target_duration:
        log(f"[ASSEMBLER] Footage shorter than target — looping clips...")
        return _tile_clips(loaded, target_duration)
    else:
        log(f"[ASSEMBLER] Footage longer than target — trimming...")
        merged = concatenate_videoclips(loaded, method="compose")
        return merged.subclip(0, target_duration)


# ---------------------------------------------------------------------------
# Custom Progress Bar Logger
# ---------------------------------------------------------------------------

class CleanProgressBar(ProgressBarLogger):
    def bars_callback(self, bar, attr, value, old_value=None):
        total = self.bars[bar]['total']
        if total > 0:
            percent = (value / total) * 100
            # Use carriage return \r to overwrite the same line in the UI terminal
            sys.stdout.write(f"\r[ASSEMBLER] Rendering Video: {percent:.1f}%")
            sys.stdout.flush()


# ---------------------------------------------------------------------------
# Assembler
# ---------------------------------------------------------------------------

def assemble_video(
    footage_paths: List[str],
    audio_path: str,
    thumbnail_path: Optional[str],
    output_path: str,
    target_duration: int = TARGET_DURATION,
    script_path: Optional[str] = None,
    subtitles_enabled: bool = False,
    subtitles_color: str = "White",
    subtitles_size: str = "Large (90px)",
    subtitles_position: str = "Bottom",
    log: Optional[Callable[[str], None]] = None,
) -> Tuple[str, List[str]]:
    """
    Combine footage, audio, and optional thumbnail into the final video.

    Args:
        footage_paths:      List of CC gameplay video file paths.
        audio_path:         Path to the Kokoro-generated .wav file.
        thumbnail_path:     Path to the Discord thumbnail image.
        output_path:        Destination .mp4 file path.
        target_duration:    Target video length in seconds (default 1500 = 25 min).
        script_path:        Path to the script .txt file to generate subtitles.
        subtitles_enabled:  Whether to overlay dynamic subtitles.
        subtitles_color:    Subtitle font color.
        subtitles_size:     Subtitle font size descriptor.
        subtitles_position: Subtitle layout position.
        log:                Logging callback.

    Returns:
        Tuple of (absolute_output_path, used_video_ids).
        used_video_ids — list of yt-dlp video IDs (filename stems) of every
        clip that was part of the final edit, so the registry can mark them.
    """

    if log is None:
        log = print

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    # ------------------------------------------------------------------
    # Step 1 — Load and prepare audio
    # ------------------------------------------------------------------
    log(f"[ASSEMBLER] Loading audio: {audio_path}")
    audio_clip = AudioFileClip(audio_path)
    audio_duration = audio_clip.duration
    log(f"[ASSEMBLER] Audio duration: {audio_duration:.1f}s ({audio_duration / 60:.1f} min)")

    # Final video duration = min(audio duration, target_duration)
    final_duration = min(audio_duration, target_duration)
    log(f"[ASSEMBLER] Final video duration will be: {final_duration:.1f}s")

    # ------------------------------------------------------------------
    # Step 2 — Load and loop/trim footage to match final_duration
    # ------------------------------------------------------------------
    video_base = _load_footage(footage_paths, final_duration, log)

    # Standardize frame size from the base footage
    base_size = video_base.size  # (width, height)
    log(f"[ASSEMBLER] Base video resolution: {base_size[0]}x{base_size[1]}")

    # ------------------------------------------------------------------
    # Step 3 — Thumbnail intro card overlay
    # ------------------------------------------------------------------
    layers = [video_base]

    if thumbnail_path and os.path.isfile(thumbnail_path):
        log(f"[ASSEMBLER] Adding thumbnail intro card: {thumbnail_path}")
        thumb = (
            ImageClip(thumbnail_path)
            .set_duration(THUMBNAIL_DISPLAY_SECONDS)
            .resize(base_size)
        )
        # Fade in + fade out
        thumb = fadein(thumb, THUMBNAIL_FADE_DURATION)
        thumb = fadeout(thumb, THUMBNAIL_FADE_DURATION)
        thumb = thumb.set_start(0).set_position("center")
        layers.append(thumb)
        log(f"[ASSEMBLER] Thumbnail will display for {THUMBNAIL_DISPLAY_SECONDS}s with fade.")
    else:
        log("[ASSEMBLER] No thumbnail — skipping intro card overlay.")

    # ── Dynamic Subtitles ──
    if subtitles_enabled and script_path and os.path.isfile(script_path):
        log(f"[ASSEMBLER] Generating dynamic subtitles from: {script_path}")
        try:
            with open(script_path, "r", encoding="utf-8") as f:
                script_text = f.read()

            def _chunk_script_text(text: str) -> List[str]:
                words = text.strip().split()
                chunks = []
                for i in range(0, len(words), 6):
                    chunk = words[i : i + 6]
                    chunks.append(" ".join(chunk))
                return chunks

            chunks = _chunk_script_text(script_text)
            num_chunks = len(chunks)

            if num_chunks > 0:
                chunk_dur = final_duration / num_chunks
                log(f"[ASSEMBLER] Split script into {num_chunks} chunks ({chunk_dur:.2f}s each)")

                # Color mapping
                color_map = {
                    "White": "white",
                    "Yellow": "yellow",
                    "Red": "red",
                    "Neon Green": "#39FF14",
                }
                color_val = color_map.get(subtitles_color, "white")

                # Size mapping (extracts digits from string, e.g. "28px" or "28")
                try:
                    import re
                    clean_str = re.sub(r"[^\d]", "", str(subtitles_size))
                    size_val = int(clean_str)
                except (ValueError, TypeError):
                    size_val = 28  # Fallback default

                # Y Position mapping
                height = base_size[1]
                if subtitles_position == "Top":
                    mapped_y = int(height * 0.15)
                elif subtitles_position == "Center":
                    mapped_y = int(height * 0.5 - size_val / 2)
                else:  # "Bottom"
                    mapped_y = int(height * 0.80)

                for idx, chunk_text in enumerate(chunks):
                    start_t = idx * chunk_dur
                    txt_clip = (
                        TextClip(
                            chunk_text,
                            fontsize=size_val,
                            color=color_val,
                            font="Arial-Bold",
                        )
                        .set_start(start_t)
                        .set_duration(chunk_dur)
                        .set_position(("center", mapped_y))
                    )
                    layers.append(txt_clip)
                log(f"[ASSEMBLER] ✓ Added {num_chunks} subtitle layers successfully.")
        except Exception as e:
            log(f"[ASSEMBLER] WARNING: Subtitle generation failed: {e}")

    # ------------------------------------------------------------------
    # Step 4 — Composite + attach audio
    # ------------------------------------------------------------------
    log("[ASSEMBLER] Compositing layers...")
    final_video = CompositeVideoClip(layers, size=base_size)
    final_video = final_video.set_duration(final_duration)
    final_video = final_video.set_audio(audio_clip.subclip(0, final_duration))

    # ------------------------------------------------------------------
    # Step 5 — Export
    # ------------------------------------------------------------------
    abs_output = os.path.abspath(output_path)
    log(f"[ASSEMBLER] Rendering final video → {abs_output}")
    log(f"[ASSEMBLER] Codec: {OUTPUT_VIDEO_CODEC} / {OUTPUT_AUDIO_CODEC} @ {OUTPUT_FPS}fps")
    log("[ASSEMBLER] This may take several minutes...")

    max_threads = os.cpu_count() or 4
    log(f"[ASSEMBLER] Dynamic Hardware Detection: Using {max_threads} CPU thread(s)")

    clean_logger = CleanProgressBar()
    final_video.write_videofile(
        abs_output,
        fps=OUTPUT_FPS,
        codec=OUTPUT_VIDEO_CODEC,
        audio_codec=OUTPUT_AUDIO_CODEC,
        threads=max_threads,
        preset="ultrafast",
        logger=clean_logger
    )
    print("\n[ASSEMBLER] Rendering complete.")

    # Cleanup
    audio_clip.close()
    video_base.close()
    final_video.close()

    # Derive the yt-dlp video IDs from the footage filenames.
    # yt-dlp names files as <video_id>.<ext>, so the stem IS the video_id.
    used_video_ids = [
        os.path.splitext(os.path.basename(p))[0] for p in footage_paths
    ]

    log(f"[ASSEMBLER] ✓ Final video exported: {abs_output}")
    log(f"[ASSEMBLER] Clips used in edit: {used_video_ids}")
    return abs_output, used_video_ids


if __name__ == "__main__":
    import json, glob

    settings_path = os.path.join(os.path.dirname(__file__), "config", "settings.json")
    with open(settings_path) as f:
        cfg = json.load(f)

    footage = glob.glob("output/footage/*.mp4")
    assemble_video(
        footage_paths=footage,
        audio_path="output/audio/narration.wav",
        thumbnail_path="output/thumbnails/thumb.jpg",
        output_path="output/final/horror_video.mp4",
        target_duration=cfg.get("target_duration_seconds", TARGET_DURATION),
    )
