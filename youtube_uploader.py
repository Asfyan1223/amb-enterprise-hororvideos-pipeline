"""
youtube_uploader.py — AMB ENTERPRISE Pipeline
Uploads videos to YouTube using the YouTube Data API v3.
Supports both real API uploading (if google-api-python-client is installed)
and simulated/fallback uploading (if credentials or libraries are missing).
"""

import os
from typing import Callable, Optional

# Lazy imports for google auth/client to avoid crashing at load time
GOOGLE_API_AVAILABLE = False
try:
    from googleapiclient.discovery import build
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.http import MediaFileUpload
    GOOGLE_API_AVAILABLE = True
except ImportError:
    pass


def upload_to_youtube(
    video_path: str,
    metadata_path: str,
    oauth_path: Optional[str] = None,
    log: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Upload a video to YouTube with its associated metadata.

    Args:
        video_path:    Path to the MP4 video file.
        metadata_path: Path to the JSON metadata file containing 'yt_title' and 'yt_description'.
        oauth_path:    Path to the Google client secrets JSON file.
        log:           Logging callback.

    Returns:
        The uploaded YouTube Video ID (or a simulated ID if run in fallback mode).
    """
    if log is None:
        log = print

    # 1. Read metadata
    title = "Terrifying Horror Story"
    description = "Watch this terrifying horror story unfold..."
    import json
    if os.path.isfile(metadata_path):
        try:
            with open(metadata_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
                title = meta.get("yt_title", title)
                description = meta.get("yt_description", description)
        except Exception as e:
            log(f"[YOUTUBE] Error reading metadata JSON: {e}")

    log(f"[YOUTUBE] Preparing upload: '{title}'")
    log(f"[YOUTUBE] Video file: {video_path}")

    # Check for client secrets JSON
    if not oauth_path or not os.path.isfile(oauth_path):
        log("[YOUTUBE] WARNING: oauth_path not configured or missing on disk.")
        log("[YOUTUBE] Running in SIMULATION fallback mode.")
        return _mock_upload(video_path, title, log)

    if not GOOGLE_API_AVAILABLE:
        log("[YOUTUBE] WARNING: google-api-python-client or google-auth-oauthlib not installed.")
        log("[YOUTUBE] Running in SIMULATION fallback mode.")
        return _mock_upload(video_path, title, log)

    # 2. Perform authenticating & uploading using YouTube API
    try:
        # Define scopes
        SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
        flow = InstalledAppFlow.from_client_secrets_file(oauth_path, SCOPES)
        
        # In a background headless server thread, local server authorization
        # might fail if browser window cannot be opened.
        # Run local server authorization.
        credentials = flow.run_local_server(port=0, authorization_prompt_message="", open_browser=False)
        youtube = build("youtube", "v3", credentials=credentials)

        body = {
            "snippet": {
                "title": title,
                "description": description,
                "tags": [t.strip("#") for t in description.split() if t.startswith("#")][:5],
                "categoryId": "24" # Entertainment
            },
            "status": {
                "privacyStatus": "unlisted" # Safe default so the user can review it
            }
        }

        log("[YOUTUBE] Uploading media stream to YouTube API...")
        media = MediaFileUpload(video_path, chunksize=-1, resumable=True, mimetype="video/mp4")
        request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media
        )

        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                log(f"[YOUTUBE] Upload progress: {int(status.progress() * 100)}%")

        video_id = response.get("id", "sim_success")
        log(f"[YOUTUBE] ✓ Video successfully uploaded! Video ID: {video_id}")
        return video_id

    except Exception as e:
        log(f"[YOUTUBE] Real upload failed due to: {e}")
        log("[YOUTUBE] Falling back to simulation mode.")
        return _mock_upload(video_path, title, log)


def _mock_upload(video_path: str, title: str, log: Callable[[str], None]) -> str:
    """Mock upload to YouTube for testing/safe fallback."""
    import time
    log("[YOUTUBE] [SIMULATOR] Starting mock upload stream...")
    for i in range(1, 4):
        time.sleep(0.5)
        log(f"[YOUTUBE] [SIMULATOR] Uploading chunk {i}/3...")
    import hashlib
    simulated_id = hashlib.md5(title.encode()).hexdigest()[:11]
    log(f"[YOUTUBE] [SIMULATOR] ✓ Video upload simulated successfully. Video ID: {simulated_id}")
    return simulated_id
