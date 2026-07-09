"""
config_manager.py — AMB ENTERPRISE Pipeline
Manages configuration profiles for multiple channels.
Profiles are stored in the config/profiles/ directory.
"""

import os
import json
from typing import Dict, List
from dotenv import load_dotenv

# Load environment variables on boot
load_dotenv()

CONFIG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config")
PROFILES_DIR = os.path.join(CONFIG_DIR, "profiles")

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

ACTIVE_PROFILE_FILE = os.path.join(CONFIG_DIR, "active_profile.json")


def get_active_profile_name() -> str:
    """Get the name of the currently active profile."""
    if os.path.isfile(ACTIVE_PROFILE_FILE):
        try:
            with open(ACTIVE_PROFILE_FILE, "r", encoding="utf-8") as f:
                return json.load(f).get("active_profile", "default")
        except Exception:
            pass
    return "default"


def set_active_profile_name(name: str):
    """Set the name of the currently active profile."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(ACTIVE_PROFILE_FILE, "w", encoding="utf-8") as f:
        json.dump({"active_profile": name}, f, indent=4)


def get_all_profiles() -> List[str]:
    """Get sorted list of all profile names."""
    os.makedirs(PROFILES_DIR, exist_ok=True)
    files = [f for f in os.listdir(PROFILES_DIR) if f.endswith(".json")]
    if not files:
        create_profile("default")
        files = ["default.json"]
    profiles = []
    for f in files:
        profiles.append(os.path.splitext(f)[0])
    return sorted(profiles)


def load_profile(name: str) -> Dict:
    """Load configuration dictionary for a given profile."""
    os.makedirs(PROFILES_DIR, exist_ok=True)
    path = os.path.join(PROFILES_DIR, f"{name}.json")
    if not os.path.isfile(path):
        create_profile(name)
    
    with open(path, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
        except Exception:
            data = {}

    # Fill in defaults
    for k, v in DEFAULT_CONFIG.items():
        data.setdefault(k, v)
    return data


def save_profile(name: str, data: Dict):
    """Save configuration dictionary for a given profile."""
    os.makedirs(PROFILES_DIR, exist_ok=True)
    path = os.path.join(PROFILES_DIR, f"{name}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)


def create_profile(name: str):
    """Create a new profile with default configuration values."""
    os.makedirs(PROFILES_DIR, exist_ok=True)
    path = os.path.join(PROFILES_DIR, f"{name}.json")
    if not os.path.isfile(path):
        # Migrate old settings.json if it exists and we are creating default profile
        old_settings_path = os.path.join(CONFIG_DIR, "settings.json")
        if name == "default" and os.path.isfile(old_settings_path):
            try:
                with open(old_settings_path, "r", encoding="utf-8") as f:
                    old_data = json.load(f)
                # Ensure all default keys are present
                for k, v in DEFAULT_CONFIG.items():
                    old_data.setdefault(k, v)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(old_data, f, indent=4)
                return
            except Exception:
                pass

        with open(path, "w", encoding="utf-8") as f:
            json.dump(dict(DEFAULT_CONFIG), f, indent=4)


def delete_profile(name: str) -> bool:
    """Delete a profile. Returns True if deleted, False otherwise."""
    all_p = get_all_profiles()
    if len(all_p) <= 1:
        return False
    path = os.path.join(PROFILES_DIR, f"{name}.json")
    if os.path.isfile(path):
        os.remove(path)
        # If deleted active profile, switch active profile
        if get_active_profile_name() == name:
            new_active = [p for p in all_p if p != name][0]
            set_active_profile_name(new_active)
        return True
    return False
