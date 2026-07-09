"""
dashboard.py — AMB ENTERPRISE Pipeline
CustomTkinter GUI — "AMB ENTERPRISE Control Panel"

Features:
  - Dark-themed main window with live terminal log
  - Three primary action buttons: Run Agent, Manual Generation, Manual Upload
  - ADMIN password-gated Settings window with:
      - 3 Groq API key fields (masked)
      - Discord Bot Token field
      - Discord Channel ID field
      - Discord Channel Name field
      - Kokoro model path + voices directory fields
      - Voice Configuration: 20-voice CTkOptionMenu + live audition via sounddevice
      - Footage Resolution: 1080p / 720p / 480p dropdown
      - YouTube OAuth JSON file browser
"""

import os
import sys

# Self-initialize operational directories and database files
try:
    import system_setup
    system_setup.initialize_environment()
except Exception as e:
    print(f"[STARTUP] WARNING: Failed to self-initialize system environment: {e}")

import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Optional

import numpy as np

try:
    import customtkinter as ctk
except ImportError:
    print("CustomTkinter not installed. Run: pip install customtkinter")
    sys.exit(1)

# Global GUI Scaling (magnify the entire interface by 1.2x for optimal layout size across all resolutions)
ctk.set_window_scaling(1.2)
ctk.set_widget_scaling(1.2)

try:
    from kokoro import KPipeline
except ImportError:
    KPipeline = None  # Flagged at runtime if Test Live is clicked without kokoro installed

# Local imports
sys.path.insert(0, os.path.dirname(__file__))
from main import load_config, save_config, run_pipeline_async


# ---------------------------------------------------------------------------
# Theme constants
# ---------------------------------------------------------------------------

ADMIN_PASSWORD = "ADMIN"

COLORS = {
    "bg_dark":       "#0A0A0F",
    "bg_panel":      "#12121A",
    "bg_card":       "#1A1A28",
    "accent_red":    "#C0392B",
    "accent_red_h":  "#E74C3C",
    "accent_gold":   "#D4AC0D",
    "text_primary":  "#EAEAEA",
    "text_dim":      "#6C6C82",
    "text_green":    "#2ECC71",
    "text_yellow":   "#F39C12",
    "text_red":      "#E74C3C",
    "border":        "#2A2A40",
    "sidebar":       "#0E0E18",
}

FONT_TITLE  = ("Segoe UI", 25, "bold")
FONT_SUB    = ("Segoe UI", 13)
FONT_BUTTON = ("Segoe UI", 14, "bold")
FONT_LABEL  = ("Segoe UI", 13)
FONT_MONO   = ("Consolas", 12)
FONT_BADGE  = ("Segoe UI", 11, "bold")

# ---------------------------------------------------------------------------
# Kokoro voice roster (20 voices — horror-weighted toward deep male profiles)
# ---------------------------------------------------------------------------

KOKORO_VOICES = [
    # ── Deep / older American male (horror-priority) ──
    "am_michael",   # Deep, authoritative — default
    "am_onyx",      # Rich, resonant
    "am_echo",      # Measured, eerie
    "am_liam",      # Warm baritone
    "am_fenrir",    # Dark, gritty
    "am_adam",      # Calm, unsettling
    "am_hunter",    # Gruff, weathered
    "am_puck",      # Unpredictable cadence
    "am_santa",     # Jolly-dark contrast
    # ── British male ──
    "bm_george",    # Classical British baritone
    "bm_lewis",     # Deep, deliberate
    "bm_daniel",    # Refined, cold
    # ── American female ──
    "af_bella",     # Breathy, tense
    "af_heart",     # Warm, emotional
    "af_nicole",    # Hushed, intimate
    "af_sky",       # Airy, unsettling
    "af_sarah",     # Clear, serious
    "af_nova",      # Smooth, mysterious
    # ── British female ──
    "bf_emma",      # Crisp, precise
    "bf_isabella",  # Elegant, chilling
]

# Short horror sentence used for live voice auditions
TEST_SENTENCE = (
    "The door at the end of the hallway has never been opened. "
    "Until tonight."
)

# ---------------------------------------------------------------------------
# Footage resolution options
# ---------------------------------------------------------------------------

FOOTAGE_RESOLUTIONS = ["1080p", "720p", "480p"]
DEFAULT_FOOTAGE_RES  = "720p"


# ---------------------------------------------------------------------------
# Appearance setup
# ---------------------------------------------------------------------------

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------

def _tag_for_line(line: str) -> str:
    """Return a colour tag name based on log level prefix."""
    upper = line.upper()
    if "[ERROR]" in upper or "✗" in upper or "ABORT" in upper:
        return "error"
    if "[WARNING]" in upper or "WARN" in upper:
        return "warning"
    if "✓" in upper or "COMPLETE" in upper or "DONE" in upper:
        return "success"
    if "[PIPELINE]" in upper or "[GROQ]" in upper or "[TTS]" in upper \
            or "[FOOTAGE]" in upper or "[ASSEMBLER]" in upper or "[DISCORD]" in upper:
        return "info"
    if "====" in upper or "────" in upper:
        return "divider"
    return "normal"


# ---------------------------------------------------------------------------
# Settings Window
# ---------------------------------------------------------------------------

class SettingsWindow(ctk.CTkToplevel):
    """Password-gated settings window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("AMB ENTERPRISE — Settings")
        self.geometry("640x720")
        self.resizable(True, True)
        self.configure(fg_color=COLORS["bg_panel"])
        self.grab_set()   # Modal
        self.focus_set()

        self._cfg = load_config()
        self._test_running = False   # Guard against double-firing the audition
        self._build_ui()
        self._load_values()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _section_label(self, parent, text: str):
        lbl = ctk.CTkLabel(
            parent,
            text=text,
            font=("Segoe UI", 10, "bold"),
            text_color=COLORS["accent_gold"],
            anchor="w",
        )
        lbl.pack(fill="x", padx=20, pady=(14, 2))

        sep = ctk.CTkFrame(parent, height=1, fg_color=COLORS["border"])
        sep.pack(fill="x", padx=20, pady=(0, 6))

    def _field_row(self, parent, label: str, show: str = "") -> ctk.CTkEntry:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=3)

        ctk.CTkLabel(row, text=label, font=FONT_LABEL,
                     text_color=COLORS["text_primary"],
                     width=180, anchor="w").pack(side="left")

        entry = ctk.CTkEntry(
            row,
            font=FONT_MONO,
            show=show,
            fg_color=COLORS["bg_dark"],
            border_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            height=32,
        )
        entry.pack(side="left", fill="x", expand=True)
        return entry

    def _browse_row(self, parent, label: str, filetypes=None) -> ctk.CTkEntry:
        """Row with entry + browse button for file selection."""
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=3)

        ctk.CTkLabel(row, text=label, font=FONT_LABEL,
                     text_color=COLORS["text_primary"],
                     width=180, anchor="w").pack(side="left")

        entry = ctk.CTkEntry(
            row,
            font=FONT_MONO,
            fg_color=COLORS["bg_dark"],
            border_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            height=32,
        )
        entry.pack(side="left", fill="x", expand=True, padx=(0, 6))

        def browse():
            ft = filetypes or [("All files", "*.*")]
            path = filedialog.askopenfilename(filetypes=ft)
            if path:
                entry.delete(0, "end")
                entry.insert(0, path)

        ctk.CTkButton(
            row,
            text="Browse…",
            width=80,
            height=32,
            font=("Segoe UI", 10),
            fg_color=COLORS["bg_card"],
            hover_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            border_width=1,
            border_color=COLORS["border"],
            command=browse,
        ).pack(side="left")

        return entry

    def _dir_row(self, parent, label: str) -> ctk.CTkEntry:
        """Row with entry + browse button for directory selection."""
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=3)

        ctk.CTkLabel(row, text=label, font=FONT_LABEL,
                     text_color=COLORS["text_primary"],
                     width=180, anchor="w").pack(side="left")

        entry = ctk.CTkEntry(
            row,
            font=FONT_MONO,
            fg_color=COLORS["bg_dark"],
            border_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            height=32,
        )
        entry.pack(side="left", fill="x", expand=True, padx=(0, 6))

        def browse():
            path = filedialog.askdirectory()
            if path:
                entry.delete(0, "end")
                entry.insert(0, path)

        ctk.CTkButton(
            row,
            text="Browse…",
            width=80,
            height=32,
            font=("Segoe UI", 10),
            fg_color=COLORS["bg_card"],
            hover_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            border_width=1,
            border_color=COLORS["border"],
            command=browse,
        ).pack(side="left")

        return entry

    # ------------------------------------------------------------------
    # Voice audition helpers
    # ------------------------------------------------------------------

    def _voice_row(self, parent):
        """
        Build the Voice Configuration rows.
        Returns (CTkOptionMenu, test_button, status_label).
        """
        # ── Row 1: dropdown + button ──
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(3, 0))

        ctk.CTkLabel(
            row, text="Voice Profile:", font=FONT_LABEL,
            text_color=COLORS["text_primary"], width=180, anchor="w",
        ).pack(side="left")

        dropdown = ctk.CTkOptionMenu(
            row,
            values=KOKORO_VOICES,
            width=220,
            height=32,
            font=FONT_MONO,
            fg_color=COLORS["bg_dark"],
            button_color=COLORS["bg_card"],
            button_hover_color=COLORS["accent_red"],
            dropdown_fg_color=COLORS["bg_panel"],
            dropdown_hover_color=COLORS["bg_card"],
            dropdown_text_color=COLORS["text_primary"],
            text_color=COLORS["text_primary"],
        )
        dropdown.set("am_michael")
        dropdown.pack(side="left", padx=(0, 8))

        test_btn = ctk.CTkButton(
            row,
            text="🔊  Test Live",
            width=110,
            height=32,
            font=("Segoe UI", 10, "bold"),
            fg_color=COLORS["bg_card"],
            hover_color=COLORS["accent_red"],
            text_color=COLORS["text_primary"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=6,
            command=self._test_voice,
        )
        test_btn.pack(side="left")

        # ── Row 2: dedicated status label (full width, never clipped) ──
        status_row = ctk.CTkFrame(parent, fg_color="transparent")
        status_row.pack(fill="x", padx=20, pady=(0, 4))

        # Spacer matching the label column width
        ctk.CTkLabel(
            status_row, text="", width=180, fg_color="transparent",
        ).pack(side="left")

        status_lbl = ctk.CTkLabel(
            status_row,
            text="",
            font=("Segoe UI", 9),
            text_color=COLORS["accent_gold"],
            anchor="w",
        )
        status_lbl.pack(side="left", fill="x", expand=True)

        return dropdown, test_btn, status_lbl

    def _test_voice(self):
        """Spawn a background thread to synthesize + play the test sentence via KPipeline."""
        if self._test_running:
            return

        selected_voice = self._voice_dropdown.get()

        self._test_running = True
        self._test_btn.configure(state="disabled", text="⏳  Working…")
        self._test_status.configure(text="Generating…", text_color=COLORS["accent_gold"])

        def _run():
            try:
                import sounddevice as sd

                if KPipeline is None:
                    raise RuntimeError(
                        "kokoro is not installed. Run: pip install kokoro"
                    )

                print(f"[LIVE TEST] Voice: {selected_voice} | Speed: 0.80")

                pipeline  = KPipeline(lang_code='a')
                generator = pipeline(
                    "This is a live test of the AMB Enterprise horror system.",
                    voice=selected_voice,
                    speed=0.80,
                    split_pattern=r'\n+',
                )

                self.after(0, lambda: self._test_status.configure(
                    text="Playing…", text_color=COLORS["accent_gold"],
                ))

                for _, _, audio in generator:
                    sd.play(np.array(audio), 24000)
                    sd.wait()

                print("[LIVE TEST] Playback complete.")

            except Exception as exc:
                print(f"LIVE TEST ERROR: {exc}")
                import traceback
                traceback.print_exc()

                err_short = str(exc)[:55]
                self.after(0, lambda: self._test_status.configure(
                    text=f"⚠ {err_short}",
                    text_color=COLORS["text_red"],
                ))
                self.after(0, lambda: self._test_btn.configure(text="Error"))

            finally:
                def _reset():
                    self._test_running = False
                    self._test_btn.configure(state="normal", text="🔊  Test Live")
                    self.after(4000, lambda: self._test_status.configure(
                        text="",
                        text_color=COLORS["accent_gold"],
                    ))
                self.after(500, _reset)

        threading.Thread(target=_run, daemon=True, name="VoiceAuditionThread").start()


    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        # Header
        header = ctk.CTkFrame(self, fg_color=COLORS["bg_card"], corner_radius=0)
        header.pack(fill="x")
        ctk.CTkLabel(
            header,
            text="⚙  SETTINGS",
            font=("Segoe UI", 16, "bold"),
            text_color=COLORS["accent_gold"],
        ).pack(pady=14)

        # Scrollable content
        scroll = ctk.CTkScrollableFrame(
            self,
            fg_color=COLORS["bg_panel"],
            scrollbar_button_color=COLORS["border"],
        )
        scroll.pack(fill="both", expand=True, padx=0, pady=0)

        # ── Profile Management ──
        self._section_label(scroll, "PROFILE MANAGEMENT")
        self._profiles_frame = ctk.CTkFrame(scroll, fg_color="transparent")
        self._profiles_frame.pack(fill="x", padx=20, pady=5)
        self._rebuild_profiles_bar()

        # ── Settings Tabview ──
        self._tabview = ctk.CTkTabview(
            scroll,
            fg_color="transparent",
            segmented_button_selected_color=COLORS["accent_red"],
            segmented_button_selected_hover_color=COLORS["accent_red_h"],
            segmented_button_unselected_color=COLORS["bg_card"],
            text_color=COLORS["text_primary"],
        )
        self._tabview.pack(fill="both", expand=True, padx=20, pady=10)

        self._tabview.add("General")
        self._tabview.add("API Keys")
        self._tabview.add("Customization")

        tab_general = self._tabview.tab("General")
        tab_api     = self._tabview.tab("API Keys")
        tab_custom  = self._tabview.tab("Customization")

        # ── TAB 1: General Settings ──
        self._section_label(tab_general, "DISCORD CHANNEL")
        self._e_discord_channel = self._field_row(tab_general, "Channel ID")
        self._e_discord_name    = self._field_row(tab_general, "Channel Name")

        self._section_label(tab_general, "AUTOPILOT CONFIGURATION")
        auto_row = ctk.CTkFrame(tab_general, fg_color="transparent")
        auto_row.pack(fill="x", padx=20, pady=3)
        ctk.CTkLabel(
            auto_row,
            text="Enable Auto-Pilot:",
            font=FONT_LABEL,
            text_color=COLORS["text_primary"],
            width=180,
            anchor="w",
        ).pack(side="left")
        self._auto_enabled_var = tk.BooleanVar()
        self._auto_cb = ctk.CTkCheckBox(
            auto_row,
            text="Active",
            variable=self._auto_enabled_var,
            font=FONT_LABEL,
            text_color=COLORS["text_primary"],
            fg_color=COLORS["accent_red"],
            hover_color=COLORS["accent_red_h"],
        )
        self._auto_cb.pack(side="left")

        interval_row = ctk.CTkFrame(tab_general, fg_color="transparent")
        interval_row.pack(fill="x", padx=20, pady=3)
        ctk.CTkLabel(
            interval_row,
            text="Publish Interval (Hours):",
            font=FONT_LABEL,
            text_color=COLORS["text_primary"],
            width=180,
            anchor="w",
        ).pack(side="left")
        self._e_publish_interval = ctk.CTkEntry(
            interval_row,
            width=120,
            height=32,
            font=FONT_MONO,
            fg_color=COLORS["bg_dark"],
            border_color=COLORS["border"],
            text_color=COLORS["text_primary"],
        )
        self._e_publish_interval.pack(side="left")

        # ── TAB 2: API Keys Settings ──
        self._section_label(tab_api, "GROQ API KEYS (ROTATING)")
        self._e_key1 = self._field_row(tab_api, "API Key 1", show="•")
        self._e_key2 = self._field_row(tab_api, "API Key 2", show="•")
        self._e_key3 = self._field_row(tab_api, "API Key 3", show="•")

        self._section_label(tab_api, "DISCORD BOT")
        self._e_discord_token = self._field_row(tab_api, "Bot Token", show="•")

        self._section_label(tab_api, "YOUTUBE OAUTH")
        self._e_oauth = self._browse_row(
            tab_api,
            "OAuth JSON File",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )

        # ── TAB 3: Customization Settings ──
        self._section_label(tab_custom, "VOICE CONFIGURATION")
        self._voice_dropdown, self._test_btn, self._test_status = self._voice_row(tab_custom)

        self._section_label(tab_custom, "FOOTAGE RESOLUTION")
        res_row = ctk.CTkFrame(tab_custom, fg_color="transparent")
        res_row.pack(fill="x", padx=20, pady=3)
        ctk.CTkLabel(
            res_row, text="Resolution Cap:", font=FONT_LABEL,
            text_color=COLORS["text_primary"], width=180, anchor="w",
        ).pack(side="left")
        self._res_dropdown = ctk.CTkOptionMenu(
            res_row,
            values=FOOTAGE_RESOLUTIONS,
            width=120,
            height=32,
            font=FONT_MONO,
            fg_color=COLORS["bg_dark"],
            button_color=COLORS["bg_card"],
            button_hover_color=COLORS["accent_red"],
            dropdown_fg_color=COLORS["bg_panel"],
            dropdown_hover_color=COLORS["bg_card"],
            dropdown_text_color=COLORS["text_primary"],
            text_color=COLORS["text_primary"],
        )
        self._res_dropdown.set(DEFAULT_FOOTAGE_RES)
        self._res_dropdown.pack(side="left")

        self._section_label(tab_custom, "DYNAMIC SUBTITLES")
        sub_row = ctk.CTkFrame(tab_custom, fg_color="transparent")
        sub_row.pack(fill="x", padx=20, pady=3)
        self._subtitles_enabled_var = tk.BooleanVar()
        self._subtitles_switch = ctk.CTkSwitch(
            sub_row,
            text="Enable Dynamic Subtitles",
            variable=self._subtitles_enabled_var,
            command=self._on_subtitle_toggle,
            font=FONT_LABEL,
            text_color=COLORS["text_primary"],
            progress_color=COLORS["accent_red"],
        )
        self._subtitles_switch.pack(side="left")

        color_row = ctk.CTkFrame(tab_custom, fg_color="transparent")
        color_row.pack(fill="x", padx=20, pady=3)
        ctk.CTkLabel(
            color_row,
            text="Subtitle Color:",
            font=FONT_LABEL,
            text_color=COLORS["text_primary"],
            width=180,
            anchor="w",
        ).pack(side="left")
        self._subtitle_color_menu = ctk.CTkOptionMenu(
            color_row,
            values=["White", "Yellow", "Red", "Neon Green"],
            width=150,
            height=32,
            font=FONT_MONO,
            fg_color=COLORS["bg_dark"],
            button_color=COLORS["bg_card"],
            button_hover_color=COLORS["accent_red"],
            dropdown_fg_color=COLORS["bg_panel"],
            dropdown_hover_color=COLORS["bg_card"],
            dropdown_text_color=COLORS["text_primary"],
            text_color=COLORS["text_primary"],
        )
        self._subtitle_color_menu.set("White")
        self._subtitle_color_menu.pack(side="left")

        size_row = ctk.CTkFrame(tab_custom, fg_color="transparent")
        size_row.pack(fill="x", padx=20, pady=3)
        ctk.CTkLabel(
            size_row,
            text="Subtitle Size:",
            font=FONT_LABEL,
            text_color=COLORS["text_primary"],
            width=180,
            anchor="w",
        ).pack(side="left")
        self._subtitle_size_menu = ctk.CTkOptionMenu(
            size_row,
            values=["6", "8", "10", "12", "14", "16", "18", "20", "24", "28", "32", "36", "40", "48", "60", "72", "90", "110"],
            width=200,
            height=32,
            font=FONT_MONO,
            fg_color=COLORS["bg_dark"],
            button_color=COLORS["bg_card"],
            button_hover_color=COLORS["accent_red"],
            dropdown_fg_color=COLORS["bg_panel"],
            dropdown_hover_color=COLORS["bg_card"],
            dropdown_text_color=COLORS["text_primary"],
            text_color=COLORS["text_primary"],
        )
        self._subtitle_size_menu.set("28")
        self._subtitle_size_menu.pack(side="left")

        pos_row = ctk.CTkFrame(tab_custom, fg_color="transparent")
        pos_row.pack(fill="x", padx=20, pady=3)
        ctk.CTkLabel(
            pos_row,
            text="Subtitle Position:",
            font=FONT_LABEL,
            text_color=COLORS["text_primary"],
            width=180,
            anchor="w",
        ).pack(side="left")
        self._subtitle_pos_menu = ctk.CTkOptionMenu(
            pos_row,
            values=["Bottom", "Center", "Top"],
            width=150,
            height=32,
            font=FONT_MONO,
            fg_color=COLORS["bg_dark"],
            button_color=COLORS["bg_card"],
            button_hover_color=COLORS["accent_red"],
            dropdown_fg_color=COLORS["bg_panel"],
            dropdown_hover_color=COLORS["bg_card"],
            dropdown_text_color=COLORS["text_primary"],
            text_color=COLORS["text_primary"],
        )
        self._subtitle_pos_menu.set("Bottom")
        self._subtitle_pos_menu.pack(side="left")

        # ── Save button ──
        btn_row = ctk.CTkFrame(scroll, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=(20, 10))

        self._save_status = ctk.CTkLabel(
            btn_row,
            text="",
            font=("Segoe UI", 10),
            text_color=COLORS["text_green"],
        )
        self._save_status.pack(side="left")

        ctk.CTkButton(
            btn_row,
            text="💾  Save Settings",
            font=FONT_BUTTON,
            height=40,
            fg_color=COLORS["accent_red"],
            hover_color=COLORS["accent_red_h"],
            text_color="white",
            corner_radius=8,
            command=self._save,
        ).pack(side="right")

    def _load_values(self):
        """Populate fields from config and environment."""
        from dotenv import load_dotenv
        load_dotenv()

        # Read rotating API keys from environment
        groq_key1 = os.getenv("GROQ_API_KEY_1", "")
        groq_key2 = os.getenv("GROQ_API_KEY_2", "")
        groq_key3 = os.getenv("GROQ_API_KEY_3", "")
        # Fallback to single GROQ_API_KEY
        if not groq_key1 and not groq_key2 and not groq_key3:
            groq_key1 = os.getenv("GROQ_API_KEY", "")

        discord_token = os.getenv("DISCORD_TOKEN", "")

        self._e_key1.delete(0, "end")
        self._e_key1.insert(0, groq_key1)
        self._e_key2.delete(0, "end")
        self._e_key2.insert(0, groq_key2)
        self._e_key3.delete(0, "end")
        self._e_key3.insert(0, groq_key3)

        def _set(entry, value):
            entry.delete(0, "end")
            entry.insert(0, value or "")

        _set(self._e_discord_token, discord_token)
        _set(self._e_discord_channel, self._cfg.get("discord_channel_id",   ""))
        _set(self._e_discord_name,    self._cfg.get("discord_channel_name", ""))
        _set(self._e_oauth,           self._cfg.get("youtube_oauth_path",   ""))

        # Restore saved voice selection
        saved_voice = self._cfg.get("kokoro_voice", "am_michael")
        if saved_voice in KOKORO_VOICES:
            self._voice_dropdown.set(saved_voice)

        # Restore saved footage resolution
        saved_res = self._cfg.get("footage_resolution", DEFAULT_FOOTAGE_RES)
        if saved_res in FOOTAGE_RESOLUTIONS:
            self._res_dropdown.set(saved_res)

        # Restore saved autopilot configuration
        self._auto_enabled_var.set(self._cfg.get("autopilot_enabled", False))
        self._e_publish_interval.delete(0, "end")
        self._e_publish_interval.insert(0, str(self._cfg.get("publish_interval_hours", 24.0)))

        # Restore subtitles configuration
        self._subtitles_enabled_var.set(self._cfg.get("subtitles_enabled", False))
        self._subtitle_color_menu.set(self._cfg.get("subtitles_color", "White"))
        self._subtitle_size_menu.set(self._cfg.get("subtitles_size", "28"))
        self._subtitle_pos_menu.set(self._cfg.get("subtitles_position", "Bottom"))
        self._on_subtitle_toggle()

    def _on_subtitle_toggle(self):
        state = "normal" if self._subtitles_enabled_var.get() else "disabled"
        self._subtitle_color_menu.configure(state=state)
        self._subtitle_size_menu.configure(state=state)
        self._subtitle_pos_menu.configure(state=state)

    def _save(self):
        """Collect field values and write config/environment."""
        # Gather environment variables
        groq_key1 = self._e_key1.get().strip()
        groq_key2 = self._e_key2.get().strip()
        groq_key3 = self._e_key3.get().strip()
        discord_token = self._e_discord_token.get().strip()

        # Update and save to .env
        env_vars = {}
        if os.path.isfile(".env"):
            with open(".env", "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        env_vars[k.strip()] = v.strip()

        env_vars["GROQ_API_KEY_1"] = groq_key1
        env_vars["GROQ_API_KEY_2"] = groq_key2
        env_vars["GROQ_API_KEY_3"] = groq_key3
        # Backwards compatible mirror of key 1 to primary key
        env_vars["GROQ_API_KEY"] = groq_key1
        env_vars["DISCORD_TOKEN"] = discord_token

        lines = []
        if os.path.isfile(".env"):
            with open(".env", "r", encoding="utf-8") as f:
                lines = f.readlines()

        new_lines = []
        written = set()
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                k, v = stripped.split("=", 1)
                k = k.strip()
                if k in env_vars:
                    new_lines.append(f"{k}={env_vars[k]}\n")
                    written.add(k)
                    continue
            new_lines.append(line)

        for k, v in env_vars.items():
            if k not in written:
                new_lines.append(f"{k}={v}\n")

        with open(".env", "w", encoding="utf-8") as f:
            f.writelines(new_lines)

        self._cfg["discord_channel_id"]   = self._e_discord_channel.get().strip()
        self._cfg["discord_channel_name"] = self._e_discord_name.get().strip()
        self._cfg["kokoro_voice"]         = self._voice_dropdown.get()
        self._cfg["footage_resolution"]   = self._res_dropdown.get()
        self._cfg["youtube_oauth_path"]   = self._e_oauth.get().strip()
        self._cfg["autopilot_enabled"]    = self._auto_enabled_var.get()
        try:
            self._cfg["publish_interval_hours"] = float(self._e_publish_interval.get().strip())
        except ValueError:
            self._cfg["publish_interval_hours"] = 24.0

        self._cfg["subtitles_enabled"]  = self._subtitles_enabled_var.get()
        self._cfg["subtitles_color"]    = self._subtitle_color_menu.get()
        self._cfg["subtitles_size"]     = self._subtitle_size_menu.get()
        self._cfg["subtitles_position"] = self._subtitle_pos_menu.get()

        save_config(self._cfg)
        self._save_status.configure(text="✓ Settings saved!")
        self.after(2500, lambda: self._save_status.configure(text=""))

    def _rebuild_profiles_bar(self):
        """Draws the list of profiles horizontally as pill buttons."""
        for child in self._profiles_frame.winfo_children():
            child.destroy()

        from config_manager import get_all_profiles, get_active_profile_name
        profiles = get_all_profiles()
        active = get_active_profile_name()

        ctk.CTkLabel(
            self._profiles_frame,
            text="Profiles:",
            font=FONT_LABEL,
            text_color=COLORS["text_primary"],
            anchor="w",
        ).pack(side="left", padx=(0, 8))

        for p in profiles:
            is_active = (p == active)
            bg_col = COLORS["accent_red"] if is_active else COLORS["bg_card"]
            hover_col = COLORS["accent_red_h"] if is_active else COLORS["bg_dark"]
            text_col = "white" if is_active else COLORS["text_primary"]

            btn = ctk.CTkButton(
                self._profiles_frame,
                text=p,
                width=65,
                height=28,
                font=FONT_BUTTON,
                fg_color=bg_col,
                hover_color=hover_col,
                text_color=text_col,
                corner_radius=14,
                command=lambda name=p: self._on_switch_profile(name),
            )
            btn.pack(side="left", padx=(0, 6))

        ctk.CTkLabel(self._profiles_frame, text=" | ", text_color=COLORS["text_dim"]).pack(side="left", padx=4)

        # New Profile button
        ctk.CTkButton(
            self._profiles_frame,
            text="➕ New",
            width=55,
            height=28,
            font=FONT_BUTTON,
            fg_color=COLORS["bg_dark"],
            hover_color=COLORS["bg_card"],
            text_color=COLORS["text_primary"],
            command=self._on_new_profile,
        ).pack(side="left", padx=(0, 6))

        # Delete Profile button
        ctk.CTkButton(
            self._profiles_frame,
            text="🗑 Delete",
            width=70,
            height=28,
            font=FONT_BUTTON,
            fg_color=COLORS["bg_dark"],
            hover_color=COLORS["bg_card"],
            text_color=COLORS["text_red"],
            command=self._on_delete_profile,
        ).pack(side="left")

    def _on_switch_profile(self, name: str):
        from config_manager import set_active_profile_name, load_profile
        set_active_profile_name(name)
        self._cfg = load_profile(name)
        self._load_values()

        self._rebuild_profiles_bar()

        if hasattr(self.master, "update_active_profile_display"):
            self.master.update_active_profile_display()

        self._save_status.configure(text=f"✓ Profile '{name}' loaded!")
        self.after(2500, lambda: self._save_status.configure(text=""))

    def _on_new_profile(self):
        from config_manager import create_profile, set_active_profile_name, load_profile
        dialog = ctk.CTkInputDialog(text="Enter new profile name:", title="New Profile")
        name = dialog.get_input()
        if name:
            name = "".join(c for c in name if c.isalnum() or c in "_-").strip()
            if name:
                create_profile(name)
                set_active_profile_name(name)
                self._cfg = load_profile(name)
                self._load_values()

                self._rebuild_profiles_bar()

                if hasattr(self.master, "update_active_profile_display"):
                    self.master.update_active_profile_display()

                self._save_status.configure(text=f"✓ Created and loaded profile '{name}'!")
                self.after(2500, lambda: self._save_status.configure(text=""))

    def _on_delete_profile(self):
        from config_manager import delete_profile, get_all_profiles, get_active_profile_name, load_profile
        active = get_active_profile_name()

        all_p = get_all_profiles()
        if len(all_p) <= 1:
            messagebox.showwarning("Cannot Delete", "Cannot delete the last remaining profile.")
            return

        confirm = messagebox.askyesno(
            "Delete Profile",
            f"Are you sure you want to delete profile '{active}'?\nThis action cannot be undone."
        )
        if confirm:
            if delete_profile(active):
                new_active = get_active_profile_name()
                self._cfg = load_profile(new_active)
                self._load_values()

                self._rebuild_profiles_bar()

                if hasattr(self.master, "update_active_profile_display"):
                    self.master.update_active_profile_display()

                self._save_status.configure(text=f"✓ Profile '{active}' deleted!")
                self.after(2500, lambda: self._save_status.configure(text=""))


# ---------------------------------------------------------------------------
# Password prompt
# ---------------------------------------------------------------------------

class PasswordDialog(ctk.CTkToplevel):
    """Modal password entry dialog."""

    def __init__(self, parent, on_success):
        super().__init__(parent)
        self.title("Authentication Required")
        self.geometry("360x200")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg_panel"])
        self.grab_set()
        self.focus_set()
        self._on_success = on_success
        self._build()

    def _build(self):
        ctk.CTkLabel(
            self,
            text="🔒  Enter Admin Password",
            font=("Segoe UI", 13, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(pady=(24, 6))

        self._entry = ctk.CTkEntry(
            self,
            show="•",
            width=280,
            height=36,
            font=FONT_MONO,
            fg_color=COLORS["bg_dark"],
            border_color=COLORS["border"],
            text_color=COLORS["text_primary"],
        )
        self._entry.pack(pady=6)
        self._entry.bind("<Return>", lambda e: self._check())
        self._entry.focus_set()

        self._err = ctk.CTkLabel(
            self, text="", font=("Segoe UI", 10),
            text_color=COLORS["text_red"],
        )
        self._err.pack(pady=2)

        ctk.CTkButton(
            self,
            text="Unlock",
            width=120,
            height=34,
            font=FONT_BUTTON,
            fg_color=COLORS["accent_red"],
            hover_color=COLORS["accent_red_h"],
            command=self._check,
        ).pack(pady=(6, 0))

    def _check(self):
        if self._entry.get() == ADMIN_PASSWORD:
            self.destroy()
            self._on_success()
        else:
            self._err.configure(text="Incorrect password. Try again.")
            self._entry.delete(0, "end")


# ---------------------------------------------------------------------------
# Manual Generation Dialog
# ---------------------------------------------------------------------------

class ManualGenerationDialog(ctk.CTkToplevel):
    """Dialog to input a custom story title and trigger script+TTS generation."""

    def __init__(self, parent, on_start):
        super().__init__(parent)
        self.title("Manual Generation")
        self.geometry("440x220")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg_panel"])
        self.grab_set()
        self.focus_set()
        self._on_start = on_start
        self._build()

    def _build(self):
        ctk.CTkLabel(
            self,
            text="✍  Manual Script & Audio Generation",
            font=("Segoe UI", 13, "bold"),
            text_color=COLORS["text_primary"],
        ).pack(pady=(20, 6))

        ctk.CTkLabel(
            self, text="Video Title:", font=FONT_LABEL,
            text_color=COLORS["text_dim"],
        ).pack()

        self._title_entry = ctk.CTkEntry(
            self, width=380, height=36, font=FONT_MONO,
            fg_color=COLORS["bg_dark"],
            border_color=COLORS["border"],
            text_color=COLORS["text_primary"],
            placeholder_text="e.g. The House That Whispers Back",
        )
        self._title_entry.pack(pady=8)
        self._title_entry.focus_set()

        ctk.CTkButton(
            self, text="▶  Start Generation",
            width=200, height=36,
            font=FONT_BUTTON,
            fg_color=COLORS["accent_red"],
            hover_color=COLORS["accent_red_h"],
            command=self._start,
        ).pack(pady=8)

    def _start(self):
        title = self._title_entry.get().strip()
        if not title:
            title = "Untitled Horror Story"
        self.destroy()
        self._on_start(title)


# ---------------------------------------------------------------------------
# Main Dashboard
# ---------------------------------------------------------------------------

class Dashboard(ctk.CTk):
    """
    AMB ENTERPRISE Control Panel — main application window.
    """

    def __init__(self):
        super().__init__()
        self.title("AMB ENTERPRISE Control Panel")
        self.geometry("1200x780")
        self.minsize(900, 600)
        self.configure(fg_color=COLORS["bg_dark"])
        self._pipeline_running = False
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Start Autopilot background thread loop on launch
        from main import start_autopilot_loop
        start_autopilot_loop(self.log)

    def update_active_profile_display(self):
        from config_manager import get_active_profile_name
        self._active_profile_label.configure(text=f"Active Profile: {get_active_profile_name()}")

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        # ── Root grid ──
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_main_panel()

    def _build_sidebar(self):
        sidebar = ctk.CTkFrame(
            self, width=240, corner_radius=0,
            fg_color=COLORS["sidebar"],
            border_width=1, border_color=COLORS["border"],
        )
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)

        # Logo area
        logo_frame = ctk.CTkFrame(sidebar, fg_color=COLORS["bg_card"], corner_radius=0)
        logo_frame.pack(fill="x")

        ctk.CTkLabel(
            logo_frame,
            text="☠  AMB",
            font=("Segoe UI", 24, "bold"),
            text_color=COLORS["accent_red"],
        ).pack(pady=(18, 0))
        ctk.CTkLabel(
            logo_frame,
            text="ENTERPRISE",
            font=("Segoe UI", 11, "bold"),
            text_color=COLORS["accent_gold"],
        ).pack(pady=(0, 4))
        ctk.CTkLabel(
            logo_frame,
            text="Horror Video Pipeline",
            font=("Segoe UI", 9),
            text_color=COLORS["text_dim"],
        ).pack(pady=(0, 8))

        from config_manager import get_active_profile_name
        self._active_profile_label = ctk.CTkLabel(
            logo_frame,
            text=f"Active Profile: {get_active_profile_name()}",
            font=("Segoe UI", 11, "bold"),
            text_color=COLORS["text_green"],
        )
        self._active_profile_label.pack(pady=(0, 16))

        # Status badge
        self._status_frame = ctk.CTkFrame(sidebar, fg_color="transparent")
        self._status_frame.pack(fill="x", padx=16, pady=(12, 4))
        self._status_dot = ctk.CTkLabel(
            self._status_frame, text="●",
            font=("Segoe UI", 14),
            text_color=COLORS["text_dim"],
        )
        self._status_dot.pack(side="left")
        self._status_label = ctk.CTkLabel(
            self._status_frame, text="  IDLE",
            font=FONT_BADGE,
            text_color=COLORS["text_dim"],
        )
        self._status_label.pack(side="left")

        sep = ctk.CTkFrame(sidebar, height=1, fg_color=COLORS["border"])
        sep.pack(fill="x", padx=16, pady=12)

        # Primary action buttons
        btn_cfg = dict(
            width=208, height=46,
            corner_radius=8,
            font=FONT_BUTTON,
            fg_color=COLORS["bg_card"],
            hover_color=COLORS["accent_red"],
            text_color=COLORS["text_primary"],
            border_width=1,
            border_color=COLORS["border"],
            anchor="w",
        )

        self._btn_run = ctk.CTkButton(
            sidebar, text="▶  Run Agent",
            command=self._on_run_agent,
            **btn_cfg,
        )
        self._btn_run.pack(padx=16, pady=5)

        self._btn_manual = ctk.CTkButton(
            sidebar, text="✍  Manual Generation",
            command=self._on_manual_generation,
            **btn_cfg,
        )
        self._btn_manual.pack(padx=16, pady=5)

        self._btn_upload = ctk.CTkButton(
            sidebar, text="📤  Manual Upload",
            command=self._on_manual_upload,
            **btn_cfg,
        )
        self._btn_upload.pack(padx=16, pady=5)

        # Spacer
        spacer = ctk.CTkFrame(sidebar, fg_color="transparent")
        spacer.pack(fill="both", expand=True)

        # Settings button (bottom)
        sep2 = ctk.CTkFrame(sidebar, height=1, fg_color=COLORS["border"])
        sep2.pack(fill="x", padx=16, pady=8)

        ctk.CTkButton(
            sidebar,
            text="⚙  Settings",
            width=208, height=38,
            corner_radius=8,
            font=("Segoe UI", 11),
            fg_color="transparent",
            hover_color=COLORS["bg_card"],
            text_color=COLORS["text_dim"],
            border_width=1,
            border_color=COLORS["border"],
            command=self._on_settings,
        ).pack(padx=16, pady=(0, 16))

    def _build_main_panel(self):
        main = ctk.CTkFrame(self, fg_color=COLORS["bg_dark"], corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(1, weight=1)

        # ── Top bar ──
        topbar = ctk.CTkFrame(main, height=52, fg_color=COLORS["bg_panel"],
                              corner_radius=0,
                              border_width=1, border_color=COLORS["border"])
        topbar.grid(row=0, column=0, sticky="ew")
        topbar.grid_propagate(False)

        ctk.CTkLabel(
            topbar,
            text="  SYSTEM TERMINAL",
            font=("Segoe UI", 12, "bold"),
            text_color=COLORS["text_dim"],
        ).pack(side="left", padx=16, pady=14)

        ctk.CTkButton(
            topbar,
            text="🗑  Clear Log",
            width=100, height=28,
            font=("Segoe UI", 10),
            fg_color=COLORS["bg_card"],
            hover_color=COLORS["border"],
            text_color=COLORS["text_dim"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=6,
            command=self._clear_log,
        ).pack(side="right", padx=12, pady=12)

        # ── Terminal log ──
        term_frame = ctk.CTkFrame(
            main, fg_color=COLORS["bg_panel"],
            border_width=1, border_color=COLORS["border"],
            corner_radius=8,
        )
        term_frame.grid(row=1, column=0, sticky="nsew", padx=14, pady=(10, 10))
        term_frame.grid_columnconfigure(0, weight=1)
        term_frame.grid_rowconfigure(0, weight=1)

        self._terminal = tk.Text(
            term_frame,
            bg=COLORS["bg_dark"],
            fg=COLORS["text_primary"],
            font=FONT_MONO,
            wrap="word",
            state="disabled",
            bd=0,
            highlightthickness=0,
            insertbackground=COLORS["text_primary"],
            selectbackground=COLORS["border"],
            padx=12,
            pady=8,
        )
        self._terminal.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)

        scrollbar = ctk.CTkScrollbar(term_frame, command=self._terminal.yview)
        scrollbar.grid(row=0, column=1, sticky="ns", pady=2)
        self._terminal.configure(yscrollcommand=scrollbar.set)

        # Colour tags
        self._terminal.tag_configure("info",    foreground="#7EC8E3")
        self._terminal.tag_configure("success", foreground=COLORS["text_green"])
        self._terminal.tag_configure("warning", foreground=COLORS["text_yellow"])
        self._terminal.tag_configure("error",   foreground=COLORS["text_red"])
        self._terminal.tag_configure("divider", foreground=COLORS["text_dim"])
        self._terminal.tag_configure("normal",  foreground=COLORS["text_primary"])
        self._terminal.tag_configure("ts",      foreground=COLORS["text_dim"])

        # ── Bottom status bar ──
        self._statusbar = ctk.CTkFrame(
            main, height=28, fg_color=COLORS["bg_card"],
            corner_radius=0,
        )
        self._statusbar.grid(row=2, column=0, sticky="ew")
        self._statusbar_label = ctk.CTkLabel(
            self._statusbar,
            text="  AMB ENTERPRISE Control Panel — Ready",
            font=("Segoe UI", 9),
            text_color=COLORS["text_dim"],
        )
        self._statusbar_label.pack(side="left")

        self._log_welcome()

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------

    def _log_welcome(self):
        self.log("=" * 64)
        self.log("  AMB ENTERPRISE Horror Video Pipeline")
        self.log("  Control Panel — v1.0.0")
        self.log("=" * 64)
        self.log("")
        self.log("  System ready. Use the sidebar to begin.")
        self.log("")

    def log(self, message: str):
        """Append a line to the terminal. Thread-safe."""
        import time as _time
        ts = _time.strftime("%H:%M:%S")
        tag = _tag_for_line(message)

        def _append():
            self._terminal.configure(state="normal")
            self._terminal.insert("end", f"[{ts}] ", "ts")
            self._terminal.insert("end", message + "\n", tag)
            self._terminal.see("end")
            self._terminal.configure(state="disabled")

        self.after(0, _append)

    def _clear_log(self):
        self._terminal.configure(state="normal")
        self._terminal.delete("1.0", "end")
        self._terminal.configure(state="disabled")
        self._log_welcome()

    # ------------------------------------------------------------------
    # Status helpers
    # ------------------------------------------------------------------

    def _set_running(self):
        self._pipeline_running = True
        self._status_dot.configure(text_color="#E74C3C")
        self._status_label.configure(text="  RUNNING", text_color="#E74C3C")
        self._btn_run.configure(state="disabled", text="⏳  Running...")
        self._btn_manual.configure(state="disabled")
        self._statusbar_label.configure(text="  Pipeline running — do not close the application.")

    def _set_idle(self, message: str = "  Completed successfully."):
        self._pipeline_running = False
        self._status_dot.configure(text_color=COLORS["text_dim"])
        self._status_label.configure(text="  IDLE", text_color=COLORS["text_dim"])
        self._btn_run.configure(state="normal", text="▶  Run Agent")
        self._btn_manual.configure(state="normal")
        self._statusbar_label.configure(text=f"  AMB ENTERPRISE Control Panel —{message}")

    # ------------------------------------------------------------------
    # Button handlers
    # ------------------------------------------------------------------

    def _on_run_agent(self):
        if self._pipeline_running:
            messagebox.showwarning("Pipeline Running", "A pipeline is already running.")
            return

        self._set_running()
        self.log("[UI] ▶ Run Agent triggered — starting full automated pipeline...")

        def on_complete(path):
            self.log(f"[UI] Pipeline finished. Output: {path}")
            self.after(0, lambda: self._set_idle(f"  Done: {os.path.basename(path)}"))

        run_pipeline_async(log=self.log, on_complete=on_complete)

    def _on_manual_generation(self):
        if self._pipeline_running:
            messagebox.showwarning("Pipeline Running", "A pipeline is already running.")
            return

        def start_with_title(title: str):
            self._set_running()
            self.log(f"[UI] ✍ Manual Generation — title: '{title}'")

            from main import load_config, get_output_paths
            import threading

            def run():
                try:
                    cfg = load_config()
                    paths = get_output_paths(cfg, title)
                    # Load Groq key from environment
                    g_key = os.getenv("GROQ_API_KEY", "").strip()
                    keys = [g_key] if g_key else []
                    if not keys:
                        self.log("[UI] ERROR: No Groq API keys configured.")
                        self.after(0, lambda: self._set_idle("  Aborted (no API keys)."))
                        return
                    result = generate_full_script(title=title, api_keys=keys, log=self.log)
                    os.makedirs(os.path.dirname(paths["script"]), exist_ok=True)
                    with open(paths["script"], "w", encoding="utf-8") as f:
                        f.write(result["full_text"])
                    self.log(f"[UI] Script saved: {paths['script']}")

                    from tts_engine import run_tts
                    kokoro_model  = cfg.get("kokoro_model_path", "")
                    kokoro_voices = cfg.get("kokoro_voices_dir", "")
                    if not kokoro_model or not kokoro_voices:
                        self.log("[UI] ERROR: Kokoro paths not configured.")
                        self.after(0, lambda: self._set_idle("  Aborted (Kokoro not configured)."))
                        return
                    audio_path = run_tts(
                        script_text=result["full_text"],
                        output_path=paths["audio"],
                        model_path=kokoro_model,
                        voices_dir=kokoro_voices,
                        log=self.log,
                    )
                    self.log(f"[UI] Audio saved: {audio_path}")
                    self.after(0, lambda: self._set_idle("  Manual generation complete."))
                except Exception as e:
                    self.log(f"[UI] ERROR: {e}")
                    self.after(0, lambda: self._set_idle("  Error occurred."))

            threading.Thread(target=run, daemon=True).start()

        ManualGenerationDialog(self, on_start=start_with_title)

    def _on_manual_upload(self):
        """Open a file picker to select a pre-rendered video, then trigger Discord upload."""
        path = filedialog.askopenfilename(
            title="Select Video for Upload",
            filetypes=[("MP4 Video", "*.mp4"), ("All files", "*.*")],
        )
        if not path:
            return

        self.log(f"[UI] 📤 Manual Upload — selected: {os.path.basename(path)}")

        title_dialog = ctk.CTkInputDialog(
            text="Enter the video title for Discord:",
            title="Video Title",
        )
        title = title_dialog.get_input()
        if not title:
            self.log("[UI] Manual Upload cancelled (no title provided).")
            return

        self._set_running()

        def send():
            try:
                cfg = load_config()
                token = os.getenv("DISCORD_TOKEN", "").strip()
                channel_id_raw = cfg.get("discord_channel_id", "")
                if not token or not channel_id_raw:
                    self.log("[UI] ERROR: Discord not configured in Settings.")
                    self.after(0, lambda: self._set_idle("  Aborted (Discord not configured)."))
                    return
                channel_id = int(channel_id_raw)
                from discord_bridge import DiscordBridge

                thumbnail_event = threading.Event()

                def on_thumb(thumb_path):
                    self.log(f"[UI] Thumbnail received: {thumb_path}")
                    thumbnail_event.set()

                bridge = DiscordBridge(
                    token=token,
                    channel_id=channel_id,
                    log=self.log,
                )
                bridge.send_title(title=title, on_thumbnail_received=on_thumb)
                self.log("[UI] Waiting for Discord thumbnail (10 min timeout)...")
                thumbnail_event.wait(timeout=600)
                bridge.stop()
                self.after(0, lambda: self._set_idle("  Upload flow complete."))
            except Exception as e:
                self.log(f"[UI] ERROR during upload flow: {e}")
                self.after(0, lambda: self._set_idle("  Error occurred."))

        threading.Thread(target=send, daemon=True).start()

    def _on_settings(self):
        """Open password dialog, then settings window on success."""
        def open_settings():
            SettingsWindow(self)

        PasswordDialog(self, on_success=open_settings)

    # ------------------------------------------------------------------
    # Close handler
    # ------------------------------------------------------------------

    def _on_close(self):
        if self._pipeline_running:
            if not messagebox.askyesno(
                "Pipeline Running",
                "A pipeline is currently running.\nAre you sure you want to quit?",
            ):
                return
        self.destroy()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    app = Dashboard()
    app.mainloop()


if __name__ == "__main__":
    main()
