"""Run once on your computer to authorize the Beyond Tomorrow YouTube uploader."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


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
    print(f"Authorized successfully. Token saved to: {output.resolve()}")
    print("Add the FULL contents of this token JSON to GitHub Secret YOUTUBE_TOKEN_JSON.")
    print("Also add the FULL contents of client_secret.json to YOUTUBE_CLIENT_SECRETS_JSON.")
    print("Never commit either JSON file to your repository.")


if __name__ == "__main__":
    main()
