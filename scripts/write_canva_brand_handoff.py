"""Attach the actual Canva brand/design source to each Beyond Tomorrow review package.

The film is rendered by Remotion/FFmpeg in GitHub Actions. Canva supplies the
brand system and thumbnail reference; this script does not call Canva AI and
does not claim that the original Canva source design was modified.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

PROFILE = Path("branding/canva_brand_reference.json")
OUTPUT = Path("output/canva_branding_handoff.json")
METADATA = Path("output/video_metadata.json")


def main() -> None:
    profile = json.loads(PROFILE.read_text(encoding="utf-8"))
    metadata = json.loads(METADATA.read_text(encoding="utf-8")) if METADATA.is_file() else {}
    logo_report_path = Path("output/canva_logo_export_report.json")
    logo_report = json.loads(logo_report_path.read_text(encoding="utf-8")) if logo_report_path.is_file() else {}
    handoff = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "video_title": metadata.get("title", ""),
        "selected_topic": metadata.get("selected_topic", ""),
        "brand": profile["brand"],
        "brand_kit_id": profile["brand_kit_id"],
        "canva_reference_design": profile["reference_design"],
        "palette": profile["palette"],
        "thumbnail_layout": profile["thumbnail_layout"],
        "workflow_thumbnail": {
            "file": "thumbnail.jpg",
            "canvas": "1280x720",
            "rendered_by": "Beyond Tomorrow GitHub workflow (Pillow)",
            "follows_canva_reference": True,
            "uses_canva_exported_logo": logo_report.get("success") is True,
            "logo_file": "canva_beyond_tomorrow_logo.png" if logo_report.get("success") is True else None,
        },
        "canva_api_autofill_export": profile["automation"],
        "canva_logo_export_report": logo_report,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(handoff, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    summary = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary:
        lines = [
            "## Canva brand handoff",
            "",
            "The MP4 is rendered by the GitHub video pipeline. Its 16:9 thumbnail follows the existing Canva Brand Kit and reference layout.",
            "",
            "- Brand Kit: " + profile["brand"] + " (Canva Brand Kit ID " + profile["brand_kit_id"] + ")",
            "- Reference thumbnail: " + profile["reference_design"]["view_url"],
            "- Edit reference: " + profile["reference_design"]["edit_url"],
            "- Palette: navy " + profile["palette"]["navy"] + ", purple " + profile["palette"]["purple"] + ", blue " + profile["palette"]["blue"] + ", white " + profile["palette"]["white"],
            "- Exact logo: exported from the approved Canva reference design via Canva Connect API and used by the local topic-specific thumbnail renderer: " + ("PASS" if logo_report.get("success") is True else "MISSING"),
            "- Current workflow thumbnail: output/thumbnail.jpg (unique topic hero and headline rendered locally with the genuine Canva logo and brand palette).",
            "- Canva Autofill is not used; the source design has no Autofill data fields."
            "",
        ]
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines))


if __name__ == "__main__":
    main()
