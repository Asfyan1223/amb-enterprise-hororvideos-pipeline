"""
tts_engine.py — AMB ENTERPRISE Pipeline
Chunk-Based Smart Resume TTS engine using KPipeline (kokoro package).

Architecture:
  1. Split script text into paragraph chunks.
  2. For each chunk, derive a deterministic part filename
     (e.g. output/audio/My_Title_part_001.wav).
  3. If the part file already exists on disk → skip (Smart Resume).
  4. Otherwise → synthesize via KPipeline and save immediately with soundfile.
  5. After all chunks are processed, load every part WAV and concatenate
     them (with 1.5 s silence gaps) into the final master audio file.
  6. Delete the temporary part WAVs to free disk space.

KPipeline manages all model weights automatically — no local paths needed.
"""

import os
from dotenv import load_dotenv

# Load environment variables on boot
load_dotenv()

# Configure espeak path for phonemizer on Windows
espeak_path = os.getenv("ESPEAK_PATH", r"C:\Program Files\eSpeak NG\espeak-ng.exe")
if espeak_path:
    os.environ["PHONEMIZER_ESPEAK_PATH"] = os.path.dirname(espeak_path)

from typing import Callable, List, Optional

import numpy as np
import soundfile as sf


SAMPLE_RATE      = 24000   # Kokoro-82M native sample rate
SILENCE_GAP_SECS = 1.5    # Seconds of silence injected between parts
DEFAULT_VOICE    = "am_michael"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _part_path(output_path: str, part_index: int) -> str:
    """
    Derive the filename for a numbered audio chunk from the master output path.

    Example:
        output_path = "output/audio/My_Title.wav"
        part_index  = 3
        → "output/audio/My_Title_part_003.wav"
    """
    base_dir  = os.path.dirname(os.path.abspath(output_path))
    stem      = os.path.splitext(os.path.basename(output_path))[0]
    return os.path.join(base_dir, f"{stem}_part_{part_index:03d}.wav")


def _chunk_script(text: str) -> List[str]:
    """Split on double newlines, strip whitespace, drop empty chunks."""
    return [c.strip() for c in text.split("\n\n") if c.strip()]


def _silence_array(seconds: float = SILENCE_GAP_SECS) -> np.ndarray:
    return np.zeros(int(SAMPLE_RATE * seconds), dtype=np.float32)


# ---------------------------------------------------------------------------
# KPipeline TTS Engine
# ---------------------------------------------------------------------------

class KokoroTTSEngine:
    """
    Chunk-Based Smart Resume TTS engine.
    Each paragraph chunk is synthesised and saved as an individual .wav
    before the next chunk begins. Re-running after a crash will skip any
    part files that are already on disk.
    """

    def __init__(self, voice: str = DEFAULT_VOICE):
        self.voice = voice
        self._pipeline = None   # Lazy-loaded on first use

    # ------------------------------------------------------------------
    # KPipeline loader
    # ------------------------------------------------------------------

    def _ensure_loaded(self, log: Callable[[str], None]):
        if self._pipeline is not None:
            return
        try:
            from kokoro import KPipeline
        except ImportError:
            raise RuntimeError(
                "kokoro is not installed. Run: pip install kokoro"
            )
        lang_code = self.voice[0] if self.voice else "a"
        log(f"[TTS] Initialising KPipeline (lang_code='{lang_code}', voice='{self.voice}')...")
        self._pipeline = KPipeline(lang_code=lang_code)
        log("[TTS] KPipeline ready.")

    # ------------------------------------------------------------------
    # Single-chunk synthesis (returns float32 ndarray, does NOT save)
    # ------------------------------------------------------------------

    def _synthesize_chunk(
        self,
        text: str,
        log: Callable[[str], None],
    ) -> np.ndarray:
        """
        Run KPipeline on a single text chunk.
        Yields (graphemes, phonemes, audio) tuples — we collect and concatenate.
        Returns a float32 NumPy array at SAMPLE_RATE.
        """
        sub_chunks: List[np.ndarray] = []
        for _, _, audio in self._pipeline(
            text,
            voice=self.voice,
            speed=1.0,
            split_pattern=r"\n+",
        ):
            sub_chunks.append(np.array(audio, dtype=np.float32))

        if not sub_chunks:
            log("[TTS] WARNING: KPipeline returned no audio for this chunk — inserting silence.")
            return _silence_array(0.5)

        return np.concatenate(sub_chunks) if len(sub_chunks) > 1 else sub_chunks[0]

    # ------------------------------------------------------------------
    # Core run() — chunk-based generation with Smart Resume
    # ------------------------------------------------------------------

    def run(
        self,
        script_text: str,
        output_path: str,
        log: Optional[Callable[[str], None]] = None,
    ) -> str:
        """
        Full pipeline:
          chunk → (resume check) → synthesize → save part WAV
          → stitch all parts → export master WAV → delete parts.

        Args:
            script_text: Full horror story text.
            output_path: Destination master .wav path
                         (e.g. output/audio/My_Title.wav).
            log:         Logging callback.

        Returns:
            Absolute path to the final stitched .wav file.
        """
        if log is None:
            log = print

        abs_output = os.path.abspath(output_path)
        os.makedirs(os.path.dirname(abs_output), exist_ok=True)

        # ── Step 1: Split script into paragraph chunks ──────────────────
        chunks = _chunk_script(script_text)
        total  = len(chunks)
        log(f"[TTS] Script split into {total} paragraph chunks.")

        # ── Step 2: Load pipeline once ──────────────────────────────────
        self._ensure_loaded(log)

        # ── Step 3: Per-chunk synthesis with Smart Resume ───────────────
        part_paths: List[str] = []

        for i, chunk in enumerate(chunks):
            part_file = _part_path(abs_output, i + 1)
            part_paths.append(part_file)

            if os.path.isfile(part_file):
                log(f"[RESUME] Audio part {i + 1}/{total} already exists. Skipping...")
                continue

            preview = chunk[:70].replace("\n", " ")
            log(f"[TTS] Synthesizing part {i + 1}/{total}: '{preview}...'")

            audio = self._synthesize_chunk(chunk, log)

            # Save immediately with soundfile so progress is never lost
            sf.write(part_file, audio, SAMPLE_RATE, subtype="PCM_16")
            log(f"[TTS] Part {i + 1}/{total} saved → {os.path.basename(part_file)}")

        # ── Step 4: Stitch all parts into master WAV ────────────────────
        log(f"[TTS] Stitching {total} part(s) into master audio file...")

        silence   = _silence_array(SILENCE_GAP_SECS)
        segments: List[np.ndarray] = []

        for idx, part_file in enumerate(part_paths):
            data, sr = sf.read(part_file, dtype="float32")
            if data.ndim > 1:
                data = data.mean(axis=1)        # collapse stereo → mono
            segments.append(data)
            if idx < len(part_paths) - 1:
                segments.append(silence)

        master = np.concatenate(segments).astype(np.float32)

        log(f"[TTS] Exporting master WAV → {abs_output}")
        sf.write(abs_output, master, SAMPLE_RATE, subtype="FLOAT")

        duration_min = len(master) / SAMPLE_RATE / 60
        log(f"[TTS] Master audio duration: {duration_min:.1f} minutes.")

        # ── Step 5: Clean up temporary part files ───────────────────────
        log(f"[TTS] Cleaning up {total} temporary part file(s)...")
        deleted = 0
        for part_file in part_paths:
            try:
                os.remove(part_file)
                deleted += 1
            except OSError as e:
                log(f"[TTS] WARNING: Could not delete {os.path.basename(part_file)}: {e}")
        log(f"[TTS] Cleanup complete. {deleted}/{total} part files removed.")

        return abs_output


# ---------------------------------------------------------------------------
# Convenience wrapper (called by main.py)
# ---------------------------------------------------------------------------

def run_tts(
    script_text: str,
    output_path: str,
    voice: str = DEFAULT_VOICE,
    log: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Module-level convenience — creates a KokoroTTSEngine and runs the
    full chunk-based pipeline with Smart Resume.
    """
    engine = KokoroTTSEngine(voice=voice)
    return engine.run(script_text=script_text, output_path=output_path, log=log)


# ---------------------------------------------------------------------------
# Standalone test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    sample = (
        "The door creaked open at midnight.\n\n"
        "No one was supposed to be home. Yet there it was — a sound from upstairs.\n\n"
        "She climbed the stairs one step at a time, heart hammering in her chest.\n\n"
        "At the top of the landing a single light was on — the one in the room "
        "they had sealed shut three years ago."
    )
    out = run_tts(
        script_text=sample,
        output_path="output/audio/test_smart_resume.wav",
    )
    print(f"Output: {out}")
