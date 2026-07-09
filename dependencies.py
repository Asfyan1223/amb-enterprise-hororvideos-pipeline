"""
dependencies.py — AMB ENTERPRISE Pipeline
Checks and installs all required Python packages for the pipeline.
Call check_and_install() at startup from main.py.
"""

import subprocess
import sys
import importlib
from typing import Callable, Optional

# Package map: import_name -> pip install name
REQUIRED_PACKAGES = {
    "yt_dlp":        "yt-dlp",
    "groq":          "groq",
    "discord":       "discord.py",
    "numpy":         "numpy",
    "scipy":         "scipy",
    "moviepy":       "moviepy",
    "customtkinter": "customtkinter",
    "soundfile":     "soundfile",
    "onnxruntime":   "onnxruntime",
    "sounddevice":   "sounddevice",
    "dotenv":        "python-dotenv",
}


def _install_package(pip_name: str, log: Callable[[str], None]) -> bool:
    """Run pip install for a single package. Returns True on success."""
    log(f"[DEPS] Installing {pip_name}...")
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", pip_name, "--quiet", "--upgrade"],
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        log(f"[DEPS] ✓ {pip_name} installed successfully.")
        return True
    else:
        log(f"[DEPS] ✗ Failed to install {pip_name}: {result.stderr.strip()}")
        return False


def check_and_install(log: Optional[Callable[[str], None]] = None) -> bool:
    """
    Check all required packages. Install any that are missing.
    Returns True if all packages are available after the check.

    Args:
        log: Optional logging callback. Defaults to print().
    """
    if log is None:
        log = print

    log("[DEPS] Checking dependencies...")
    all_ok = True

    for import_name, pip_name in REQUIRED_PACKAGES.items():
        try:
            importlib.import_module(import_name)
            log(f"[DEPS] ✓ {pip_name} already installed.")
        except ImportError:
            success = _install_package(pip_name, log)
            if not success:
                all_ok = False

    if all_ok:
        log("[DEPS] All dependencies satisfied.")
    else:
        log("[DEPS] WARNING: Some dependencies failed to install. Pipeline may not function correctly.")

    return all_ok


if __name__ == "__main__":
    check_and_install()
