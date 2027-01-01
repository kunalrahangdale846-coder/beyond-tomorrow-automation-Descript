"""Export the approved Beyond Tomorrow Canva brand design and extract its logo tile.

All Worker requests are deliberately sequential because each protected Worker
request rotates the user's Canva refresh token. No AI generation is performed.
"""
from __future__ import annotations

import json
import os
import re
import time
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

import requests
from PIL import Image

PROFILE_PATH = Path("branding/canva_brand_reference.json")
DEFAULT_OUTPUT = Path("output")
POLL_INTERVAL_SECONDS = 2
MAX_POLLS = 20
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024


def _safe_json(response: requests.Response) -> dict:
    try:
        value = response.json()
    except ValueError as exc:
        raise RuntimeError(f"Worker returned invalid JSON (HTTP {response.status_code}).") from exc
    if not isinstance(value, dict):
        raise RuntimeError("Worker returned an unexpected JSON response.")
    return value


def _worker_request(session, base_url: str, secret: str, method: str, path: str, *, body=None) -> dict:
    if not path.startswith("/") or path.startswith("//"):
        raise RuntimeError("Refusing an invalid Worker API path.")
    response = session.request(
        method,
        base_url + path,
        headers={"Authorization": f"Bearer {secret}", "Accept": "application/json"},
        json=body,
        timeout=(10, 30),
    )
    payload = _safe_json(response)
    if not response.ok:
        message = str(payload.get("error") or payload.get("message") or "Worker request failed")[:300]
        raise RuntimeError(f"Worker {method} {path} failed (HTTP {response.status_code}): {message}")
    return payload


def _extract_download_url(job: dict) -> str:
    urls = job.get("urls")
    if not isinstance(urls, list) or not urls or not isinstance(urls[0], str):
        raise RuntimeError("Canva export succeeded but did not return a download URL.")
    candidate = urls[0]
    parsed = urlparse(candidate)
    if parsed.scheme != "https" or not (parsed.hostname == "canva.com" or (parsed.hostname or "").endswith(".canva.com")):
        raise RuntimeError("Canva returned a download URL outside the trusted canva.com domain.")
    return candidate


def _download_png(session, url: str) -> bytes:
    response = session.get(url, headers={"Accept": "image/png"}, timeout=(10, 45))
    response.raise_for_status()
    data = response.content
    if not data or len(data) > MAX_DOWNLOAD_BYTES:
        raise RuntimeError("Canva logo source image is empty or larger than the 20 MB safety limit.")
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError("Canva export response was not a PNG image.")
    return data


def export_canva_logo(
    *,
    worker_url: str,
    worker_secret: str,
    output_dir: Path = DEFAULT_OUTPUT,
    session=None,
    sleep=time.sleep,
) -> dict:
    """Export the one-page Canva reference and crop its observed logo tile."""
    base_url = worker_url.strip().rstrip("/")
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::\d+)?", base_url):
        raise RuntimeError("CANVA_WORKER_URL must be a valid HTTPS base URL.")
    if not worker_secret:
        raise RuntimeError("CANVA_WORKER_SHARED_SECRET is missing.")

    profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    design = profile.get("reference_design", {})
    design_id = str(design.get("design_id", ""))
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", design_id):
        raise RuntimeError("The configured Canva reference design ID is invalid.")

    crop = profile.get("logo_crop", {})
    box = crop.get("box_1280x720", [77, 77, 215, 215])
    if not (isinstance(box, list) and len(box) == 4 and all(isinstance(n, int) for n in box)):
        raise RuntimeError("Canva logo crop coordinates are invalid in the brand profile.")
    left, top, right, bottom = box
    if left < 0 or top < 0 or right <= left or bottom <= top or right > 1280 or bottom > 720:
        raise RuntimeError("Canva logo crop coordinates exceed the reference canvas.")

    client = session or requests.Session()
    # Requests must remain sequential: every authenticated Worker call rotates
    # the stored Canva refresh token before calling Canva.
    formats = _worker_request(
        client, base_url, worker_secret, "GET",
        f"/api/design/{design_id}/export-formats",
    )
    if not isinstance(formats, dict):
        raise RuntimeError("Canva export-format discovery returned an invalid response.")
    available_formats = formats.get("formats")
    if not isinstance(available_formats, dict):
        # Accept the original Worker wrapper field while preferring Canva's
        # documented Connect API response shape: {"formats": {"png": ...}}.
        available_formats = formats.get("export_formats")
    png_options = (
        available_formats.get("png")
        if isinstance(available_formats, dict)
        else None
    )
    if png_options is None and isinstance(available_formats, list):
        png_options = next(
            (
                item for item in available_formats
                if isinstance(item, dict) and item.get("type") == "png"
            ),
            None,
        )
    if not isinstance(png_options, dict):
        raise RuntimeError("The approved Canva design does not report PNG export support.")
    page_numbers = png_options.get("page_numbers")
    if isinstance(page_numbers, list) and page_numbers and 1 not in page_numbers:
        raise RuntimeError("Canva does not allow the reference design's first page to be exported as PNG.")

    created = _worker_request(
        client, base_url, worker_secret, "POST", "/api/export",
        body={
            "design_id": design_id,
            "format": {
                "type": "png",
                "width": 1280,
                "height": 720,
                "export_quality": "regular",
                "pages": [1],
            },
        },
    )
    job = created.get("job")
    if not isinstance(job, dict) or not isinstance(job.get("id"), str):
        raise RuntimeError("Canva did not return a valid export job ID.")
    export_id = job["id"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,120}", export_id):
        raise RuntimeError("Canva returned an export job ID with an unexpected format.")

    final_job = job
    for attempt in range(MAX_POLLS):
        status = str(final_job.get("status", ""))
        if status == "success":
            break
        if status == "failed":
            error = final_job.get("error") or {}
            code = str(error.get("code", "unknown")) if isinstance(error, dict) else "unknown"
            detail = str(error.get("message", "Canva export failed")) if isinstance(error, dict) else "Canva export failed"
            raise RuntimeError(f"Canva export failed ({code}): {detail[:250]}")
        if status not in {"", "in_progress"}:
            raise RuntimeError(f"Canva export returned an unknown job status: {status[:80]}")
        if attempt + 1 >= MAX_POLLS:
            break
        sleep(POLL_INTERVAL_SECONDS)
        status_payload = _worker_request(
            client, base_url, worker_secret, "GET", f"/api/export/{export_id}"
        )
        final_job = status_payload.get("job") or {}
        if not isinstance(final_job, dict):
            raise RuntimeError("Canva export status endpoint returned an invalid job.")

    if final_job.get("status") != "success":
        raise RuntimeError(f"Canva export did not complete within {MAX_POLLS * POLL_INTERVAL_SECONDS} seconds.")

    download_url = _extract_download_url(final_job)
    png_bytes = _download_png(client, download_url)
    with Image.open(BytesIO(png_bytes)) as exported:
        exported.load()
        if exported.format != "PNG" or exported.size != (1280, 720):
            raise RuntimeError(
                f"Canva reference export must be a 1280x720 PNG; found {exported.format} {exported.size}."
            )
        logo = exported.convert("RGBA").crop(tuple(box))
        if logo.width < 80 or logo.height < 80:
            raise RuntimeError("Extracted Canva logo tile is unexpectedly small.")

    output_dir.mkdir(parents=True, exist_ok=True)
    logo_path = output_dir / "canva_beyond_tomorrow_logo.png"
    logo.save(logo_path, format="PNG", optimize=True)
    report = {
        "success": True,
        "source": "Canva Connect export API",
        "design_id": design_id,
        "export_job_id": export_id,
        "export_format": "png",
        "export_quality": "regular",
        "export_dimensions": [1280, 720],
        "logo_crop_box": box,
        "logo_dimensions": [logo.width, logo.height],
        "logo_file": logo_path.name,
        "canva_autofill_used": False,
        "note": "The exact logo tile was cropped from the user's approved Canva reference design. The topic-specific thumbnail remains rendered locally with this genuine brand mark.",
    }
    (output_dir / "canva_logo_export_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Canva design export succeeded: {design_id}")
    print(f"Exported Canva logo tile: {logo_path} ({logo.width}x{logo.height})")
    return report


def main() -> None:
    report = export_canva_logo(
        worker_url=os.environ.get("CANVA_WORKER_URL", ""),
        worker_secret=os.environ.get("CANVA_WORKER_SHARED_SECRET", ""),
        output_dir=Path(os.environ.get("CANVA_LOGO_OUTPUT_DIR", "output")),
    )
    print("Canva logo export report: " + json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
