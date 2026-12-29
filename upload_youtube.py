"""Upload an approved Beyond Tomorrow video to the owner's YouTube channel."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


def credentials_from_environment() -> Credentials:
    token_json = os.environ.get("YOUTUBE_TOKEN_JSON", "").strip()
    client_json = os.environ.get("YOUTUBE_CLIENT_SECRETS_JSON", "").strip()
    if not token_json or not client_json:
        raise SystemExit(
            "Missing YOUTUBE_TOKEN_JSON or YOUTUBE_CLIENT_SECRETS_JSON GitHub Secret. "
            "See README.md > YouTube OAuth setup."
        )
    try:
        token_info = json.loads(token_json)
        client_info = json.loads(client_json)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"A YouTube OAuth secret is not valid JSON: {exc}") from exc

    # Installed-app token JSON already contains the client id/secret; fill from the
    # client-secret secret if an SDK version omitted either field.
    installed = client_info.get("installed") or client_info.get("web") or {}
    token_info.setdefault("client_id", installed.get("client_id"))
    token_info.setdefault("client_secret", installed.get("client_secret"))
    token_info.setdefault("token_uri", "https://oauth2.googleapis.com/token")
    token_info.setdefault("scopes", SCOPES)
    credentials = Credentials.from_authorized_user_info(token_info, scopes=SCOPES)
    if not credentials.valid:
        if credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
        else:
            raise SystemExit(
                "YouTube OAuth token is invalid or has no refresh token. Re-run authorize_youtube.py "
                "and replace YOUTUBE_TOKEN_JSON in GitHub Secrets."
            )
    return credentials


def verify_target_channel(youtube: Any) -> None:
    """Fail closed unless OAuth resolves to the exact channel saved in GitHub."""
    expected_id = os.environ.get("YOUTUBE_CHANNEL_ID", "").strip()
    if not expected_id:
        raise SystemExit(
            "Missing YOUTUBE_CHANNEL_ID GitHub Secret. Copy the intended channel ID "
            "printed by authorize_youtube.py and add it before enabling uploads."
        )
    response = youtube.channels().list(
        part="id,snippet", mine=True, maxResults=50
    ).execute()
    available = response.get("items", [])
    match = next((item for item in available if item.get("id") == expected_id), None)
    if match is None:
        visible = [
            f"{item.get('snippet', {}).get('title', '(untitled)')} ({item.get('id', '')})"
            for item in available
        ]
        raise SystemExit(
            "Authenticated Google account does not expose the configured YOUTUBE_CHANNEL_ID. "
            "No upload was attempted. Channels visible to this account: "
            + (", ".join(visible) or "none")
        )
    title = match.get("snippet", {}).get("title", "(untitled channel)")
    print(f"Target YouTube channel verified: {title} ({expected_id})", flush=True)


def load_metadata(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SystemExit(f"Video metadata file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("title") or not data.get("description"):
        raise SystemExit("video_metadata.json must contain title and description")
    return data


def wait_for_video_processing(youtube: Any, video_id: str, timeout_seconds: int = 1200) -> bool:
    """Wait for YouTube processing before setting the custom thumbnail.

    YouTube Shorts custom-thumbnail uploads are supported after processing
    completes, so the thumbnail stage must not race the video transcoder.
    """
    deadline = time.monotonic() + timeout_seconds
    last_status = "unknown"
    while time.monotonic() < deadline:
        response = youtube.videos().list(
            part="processingDetails,status", id=video_id
        ).execute()
        items = response.get("items", [])
        if not items:
            last_status = "video not visible yet"
        else:
            item = items[0]
            processing_status = item.get("processingDetails", {}).get("processingStatus", "")
            upload_status = item.get("status", {}).get("uploadStatus", "")
            last_status = processing_status or upload_status or "processing"
            if processing_status == "succeeded" or upload_status == "processed":
                print("YouTube processing complete; custom thumbnail can now be set.", flush=True)
                return True
            if processing_status in {"failed", "terminated"} or upload_status in {"failed", "rejected", "deleted"}:
                raise RuntimeError(
                    f"YouTube video processing failed for {video_id}: "
                    f"processing={processing_status}, upload={upload_status}"
                )
        print(f"Waiting for YouTube video processing: {last_status}", flush=True)
        time.sleep(15)
    print(
        f"WARNING: YouTube video {video_id} is still processing ({last_status}); "
        "the custom thumbnail was not attempted yet.",
        flush=True,
    )
    return False


def upload_video(video_path: Path, metadata: dict[str, Any], privacy: str, made_for_kids: bool, contains_synthetic_media: bool) -> str:
    if not video_path.is_file() or video_path.stat().st_size < 100_000:
        raise SystemExit(f"Video file is missing or too small: {video_path}")
    if privacy not in {"private", "unlisted", "public"}:
        raise SystemExit("Privacy must be private, unlisted or public")

    youtube = build("youtube", "v3", credentials=credentials_from_environment(), cache_discovery=False)
    verify_target_channel(youtube)
    body = {
        "snippet": {
            "title": str(metadata["title"])[:100],
            "description": str(metadata["description"])[:5000],
            "tags": [str(tag)[:100] for tag in metadata.get("tags", [])][:15],
            "categoryId": str(metadata.get("category_id", "28")),
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": bool(made_for_kids),
            "containsSyntheticMedia": bool(contains_synthetic_media),
        },
    }
    media = MediaFileUpload(str(video_path), chunksize=8 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    attempts = 0
    while response is None:
        try:
            status, response = request.next_chunk(num_retries=3)
            if status:
                print(f"Upload progress: {int(status.progress() * 100)}%", flush=True)
        except HttpError as exc:
            attempts += 1
            if attempts >= 4 or exc.resp.status not in (500, 502, 503, 504, 429):
                raise
            wait = min(45, 2 ** attempts * 3)
            print(f"Temporary YouTube API error {exc.resp.status}; retrying in {wait}s", flush=True)
            time.sleep(wait)

    video_id = response.get("id")
    if not video_id:
        raise RuntimeError(f"YouTube API returned no video id: {response}")

    thumbnail = Path("output/thumbnail.jpg")
    if thumbnail.is_file():
        try:
            if wait_for_video_processing(youtube, video_id):
                youtube.thumbnails().set(
                    videoId=video_id,
                    media_body=MediaFileUpload(str(thumbnail), mimetype="image/jpeg"),
                ).execute()
                print("Custom thumbnail uploaded.", flush=True)
        except Exception as exc:
            print(f"WARNING: Video uploaded, but thumbnail upload failed: {exc}", flush=True)

    print(f"YOUTUBE_VIDEO_ID={video_id}")
    print(f"YOUTUBE_URL=https://www.youtube.com/watch?v={video_id}")
    print(f"YOUTUBE_PRIVACY={privacy}")
    return video_id


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", default="output/beyond_tomorrow_short.mp4")
    parser.add_argument("--metadata", default="output/video_metadata.json")
    parser.add_argument("--privacy", choices=("private", "unlisted", "public"), default=os.environ.get("YOUTUBE_PRIVACY_STATUS", "unlisted"))
    parser.add_argument("--made-for-kids", choices=("true", "false"), default=os.environ.get("YOUTUBE_MADE_FOR_KIDS", "false"))
    parser.add_argument("--contains-synthetic-media", choices=("true", "false"), default=os.environ.get("YOUTUBE_CONTAINS_SYNTHETIC_MEDIA", "true"))
    args = parser.parse_args()
    metadata = load_metadata(Path(args.metadata))
    upload_video(
        Path(args.video), metadata, args.privacy,
        args.made_for_kids.lower() == "true",
        args.contains_synthetic_media.lower() == "true",
    )


if __name__ == "__main__":
    main()
