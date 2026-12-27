"""Validate the Cloudflare-backed Canva OAuth connection without exposing credentials."""
from __future__ import annotations

import os
import sys
from urllib.parse import urlparse

import requests


API_ROOT = "https://api.canva.com/rest/v1"


def required_https_url(value: str) -> str:
    value = value.strip().rstrip("/")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("CANVA_WORKER_URL must be a valid HTTPS URL.")
    return value


def request_json(method: str, url: str, token: str | None = None, **kwargs):
    headers = dict(kwargs.pop("headers", {}))
    if token:
        headers["Authorization"] = f"Bearer {token}"
    response = requests.request(
        method, url, headers=headers, timeout=(10, 25), **kwargs
    )
    if not response.ok:
        # Do not print response bodies: providers can include request metadata.
        raise RuntimeError(f"Canva API request failed ({response.status_code}) for {url.split('?')[0]}.")
    try:
        return response.json()
    except ValueError as exc:
        raise RuntimeError("Canva returned a non-JSON response.") from exc


def main() -> int:
    worker_url = required_https_url(os.environ.get("CANVA_WORKER_URL", ""))
    shared_secret = os.environ.get("CANVA_WORKER_SHARED_SECRET", "").strip()
    if not shared_secret:
        raise ValueError("CANVA_WORKER_SHARED_SECRET is missing.")

    # The Worker owns refresh-token storage and rotation. GitHub Actions only
    # receives a short-lived access token for this run.
    token_payload = request_json(
        "POST",
        worker_url + "/token",
        headers={"Authorization": f"Bearer {shared_secret}"},
    )
    access_token = str(token_payload.get("access_token", "")).strip()
    if not access_token:
        raise RuntimeError("Cloudflare Worker responded but did not return an access token.")
    print(f"::add-mask::{access_token}")

    identity = request_json("GET", API_ROOT + "/users/me", token=access_token)
    team_user = identity.get("team_user") or {}
    if not team_user.get("user_id") or not team_user.get("team_id"):
        raise RuntimeError("Canva authenticated, but the current-user identity response was incomplete.")

    # Exercise the exact read scopes needed for project-library discovery.
    profile = request_json("GET", API_ROOT + "/users/me/profile", token=access_token)
    display_name = str((profile.get("profile") or {}).get("display_name", "")).strip()
    root = request_json(
        "GET",
        API_ROOT + "/folders/root/items",
        token=access_token,
        params={"limit": 100, "item_types": "image,folder,design"},
    )
    uploads = request_json(
        "GET",
        API_ROOT + "/folders/uploads/items",
        token=access_token,
        params={"limit": 100, "item_types": "image"},
    )

    root_items = root.get("items") or []
    upload_items = uploads.get("items") or []
    logo_candidates = []
    for item in root_items + upload_items:
        image = item.get("image") or {}
        name = str(image.get("name", "")).lower()
        tags = " ".join(str(tag).lower() for tag in image.get("tags", []))
        if "logo" in name or "beyond tomorrow" in name or "logo" in tags:
            logo_candidates.append(image.get("id"))

    print("Canva OAuth connection: PASS")
    print("Cloudflare refresh-token service: PASS")
    print("Canva current-user/profile scopes: PASS")
    print(f"Canva library read access: PASS (root={len(root_items)}, uploads={len(upload_items)} items)")
    if display_name:
        print("Canva profile identity: available (name withheld from logs).")
    if logo_candidates:
        print(f"Potential user-library logo asset(s) found: {len(logo_candidates)}.")
    else:
        print("No logo-named asset found in ordinary Projects/Uploads folders.")
        print("Brand Kit logo files are not exposed by the Canva REST Brand Kit API; brand colours/fonts remain applied in the Remotion brand system.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"::error title=Canva connection preflight failed::{exc}", file=sys.stderr)
        raise SystemExit(1)
