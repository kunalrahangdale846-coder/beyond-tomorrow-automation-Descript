"""Run once on your computer to authorize the Beyond Tomorrow YouTube uploader."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# Upload + confirm the connected channel + read non-monetary analytics
# for the channel's performance-improvement feedback loop.
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Authorize YouTube upload access for your own channel")
    parser.add_argument("--client-secrets", default="client_secret.json", help="OAuth Desktop app JSON downloaded from Google Cloud")
    parser.add_argument("--output", default="youtube_token.json", help="Where to save the OAuth token JSON")
    args = parser.parse_args()

    client_file = Path(args.client_secrets)
    if not client_file.is_file():
        raise SystemExit(
            f"OAuth client JSON not found: {client_file}. Download an OAuth 2.0 Desktop app client JSON from Google Cloud Console."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(client_file), SCOPES)
    credentials = flow.run_local_server(
        host="localhost",
        port=0,
        access_type="offline",
        prompt="consent",
        open_browser=True,
    )
    output = Path(args.output)
    output.write_text(credentials.to_json(), encoding="utf-8")
    # Verify which channel(s) this Google account can access before the token
    # is copied into GitHub. Never print OAuth tokens or client credentials.
    youtube = build("youtube", "v3", credentials=credentials, cache_discovery=False)
    channel_response = youtube.channels().list(part="snippet", mine=True, maxResults=50).execute()
    channels = channel_response.get("items", [])
    if not channels:
        raise SystemExit(
            "OAuth succeeded, but YouTube returned no channel for this Google account. "
            "Check that this account owns or manages the intended Beyond Tomorrow channel."
        )

    print(f"Authorized successfully. Token saved to: {output.resolve()}")
    print("YouTube channels available to this Google account:")
    for channel in channels:
        channel_id = channel.get("id", "")
        channel_title = channel.get("snippet", {}).get("title", "(untitled channel)")
        print(f"  - {channel_title} | {channel_id}")
    print("Confirm that the intended Beyond Tomorrow channel appears above.")
    print("Add the FULL contents of this token JSON to GitHub Secret YOUTUBE_TOKEN_JSON.")
    print("Also add the FULL contents of client_secret.json to YOUTUBE_CLIENT_SECRETS_JSON.")
    print("Never commit either JSON file to your repository.")


if __name__ == "__main__":
    main()
