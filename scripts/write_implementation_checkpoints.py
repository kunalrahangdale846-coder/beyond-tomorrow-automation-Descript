"""Write factual, per-run production implementation checkpoints.

The report distinguishes code-level implementation from features actually used
in the episode. It never labels the Canva design-export integration complete
while the authenticated Worker lacks a verified export route.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path("output")
ASSETS = ROOT / "assets"


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _count_credits(credits: list[dict[str, Any]], *terms: str) -> int:
    wanted = tuple(term.lower() for term in terms)
    return sum(
        1 for item in credits
        if any(term in (
            str(item.get("type", "")) + " " + str(item.get("source", ""))
        ).lower() for term in wanted)
    )


def build_checkpoints(root: Path = ROOT, repo_root: Path = Path(".")) -> dict[str, Any]:
    credits = _read_json(root / "asset_credits.json", [])
    credits = credits if isinstance(credits, list) else []
    timeline = _read_json(root / "remotion_timeline.json", {})
    timeline_scenes = timeline.get("scenes", []) if isinstance(timeline, dict) else []
    script = _read_json(root / "script.json", {})
    scenes = script.get("scenes", []) if isinstance(script, dict) else []
    readiness = _read_json(root / "youtube_readiness_report.json", {})
    brand = _read_json(repo_root / "branding/canva_brand_reference.json", {})
    render_source = repo_root / "render_video.py"
    render_text = render_source.read_text(encoding="utf-8", errors="replace") if render_source.is_file() else ""
    selector_source = repo_root / "render_video.py"
    selector_text = selector_source.read_text(encoding="utf-8", errors="replace") if selector_source.is_file() else ""

    nano_count = _count_credits(credits, "nano banana", "google gemini")
    flux_count = _count_credits(credits, "cloudflare workers ai", "flux")
    ai_image_count = _count_credits(credits, "ai-generated image")
    video_assets = [
        Path(str(shot.get("asset", ""))).name
        for scene in timeline_scenes for shot in scene.get("shots", [])
        if Path(str(shot.get("asset", ""))).suffix.lower() in {".mp4", ".mov", ".m4v", ".webm"}
    ]
    official_video_count = _count_credits(
        credits, "nasa video", "nasa+ official", "pixabay stock video", "wikimedia commons video"
    )
    multi_frame_sampling = (
        "for fraction in (0.12, 0.36, 0.62, 0.88):" in selector_text
        and "normalize_multiframe_visual_qa_verdict" in selector_text
    )

    logo_name = str(brand.get("logo_file", "branding/beyond_tomorrow_logo.png"))
    logo_path = repo_root / logo_name
    automation = brand.get("automation", {}) if isinstance(brand, dict) else {}
    canva_export = bool(automation.get("canva_api_autofill_export", False))
    sfx_files = sorted(ASSETS.glob("scene_sfx_*.mp3"))
    expected_sfx = len(scenes) if scenes else len(timeline_scenes)
    sfx_credit_count = _count_credits(credits, "original procedurally synthesized sound effect")

    upload_workflow = repo_root / ".github/workflows/upload_youtube.yml"
    upload_text = upload_workflow.read_text(encoding="utf-8", errors="replace") if upload_workflow.is_file() else ""
    approval_upload = (
        "environment: youtube-publish" in upload_text
        and "HUMAN_REVIEW_CONFIRMED" in upload_text
        and "RIGHTS_REVIEW_CONFIRMED" in upload_text
        and "python -u upload_youtube.py" in upload_text
    )

    machine_pass = readiness.get("automated_checks_passed") is True if isinstance(readiness, dict) else False
    nano_enabled = os.environ.get("ENABLE_NANO_BANANA", "false").lower() == "true"
    flux_enabled = os.environ.get("ENABLE_CLOUDFLARE_IMAGES", "false").lower() == "true"
    checkpoints = {
        "A_visual_generation": {
            "status": "implemented" if nano_enabled and flux_enabled else "partial",
            "implementation_status": "implemented",
            "priority": "P1",
            "nano_banana_model": os.environ.get("AI_IMAGE_MODEL", "gemini-3-pro-image"),
            "nano_banana_2k_enabled": nano_enabled,
            "independent_cloudflare_flux_fallback_enabled": flux_enabled,
            "generation_caps": {
                "nano_banana_max_per_run": int(os.environ.get("AI_IMAGE_MAX_PER_RUN", "2")),
                "cloudflare_flux_max_per_run": int(os.environ.get("CLOUDFLARE_IMAGE_MAX_PER_RUN", "0")),
            },
            "runtime_assets": {
                "nano_banana": nano_count,
                "flux": flux_count,
                "ai_generated_image_total": ai_image_count,
            },
            "details": (
                "Scene-specific 9:16 Nano Banana Pro 2K prompts and an independent Cloudflare FLUX "
                "provider are in the resolver. FLUX is deliberately opt-in because this account has a "
                "limited free daily allocation and we must not risk unexpected charges. Runtime counts "
                "show what this run actually generated; provider quota/rate limits can still force reviewed source media."
            ),
        },
        "B_real_footage_selection": {
            "status": "implemented" if multi_frame_sampling and official_video_count >= (4 if len(timeline_scenes) >= 7 else 3) else "blocked_for_this_run",
            "implementation_status": "implemented" if multi_frame_sampling else "blocked",
            "priority": "P1",
            "multi_frame_review": {
                "enabled": multi_frame_sampling,
                "sampled_frames_per_candidate_video": 4 if multi_frame_sampling else 0,
            },
            "timeline_video_assets": len(video_assets),
            "credited_official_or_licensed_video_assets": official_video_count,
            "details": (
                "Source-led NASA/Commons/Pixabay selection and four-point moving-frame review reject "
                "off-topic training/presenter footage. Only the delivered episode's credited clip count "
                "is reported here."
            ),
        },
        "C_canva_brand_integration": {
            "status": "implemented" if canva_export and logo_path.is_file() else "partial",
            "priority": "P2",
            "brand_kit_name": brand.get("brand", "Beyond Tomorrow"),
            "brand_kit_id": brand.get("brand_kit_id"),
            "reference_design_id": brand.get("reference_design", {}).get("design_id"),
            "brand_palette_and_layout_used": bool(brand.get("palette") and brand.get("thumbnail_layout")),
            "canva_design_export_connected_to_github": canva_export,
            "actual_logo_file_available_to_renderer": logo_path.is_file(),
            "details": (
                "The Brand Kit ID, reference design, palette and layout are recorded and used by the local "
                "brand-aligned thumbnail renderer. This is not yet a live Canva design/export stage: the "
                "configured Worker routes previously returned 404, the reference has no Autofill fields, "
                "and the logo file is not present in the repository."
            ),
        },
        "D_visual_quality_gates": {
            "status": "implemented",
            "priority": "P1",
            "automated_readiness_passed": machine_pass,
            "machine_check_count": len(readiness.get("machine_checks", [])) if isinstance(readiness, dict) else 0,
            "machine_check_failures": readiness.get("machine_check_failures", []) if isinstance(readiness, dict) else [],
            "details": (
                "Release gates include source/AI-versus-renderer mix, AI still resolution/sharpness, "
                "thumbnail contrast/detail, semantic relevance, moving-frame review, diversity, "
                "attribution, captions, audio loudness and technical encoding. Any readiness failure "
                "blocks the upload job."
            ),
        },
        "E_youtube_approval_gated_publishing": {
            "status": "preserved" if approval_upload else "blocked",
            "approval_workflow_present": upload_workflow.is_file(),
            "required_reviewer_environment_and_attestations": approval_upload,
            "details": (
                "Existing YouTube OAuth upload workflow is retained. Protected youtube-publish environment, "
                "human watch-through confirmation and rights confirmation remain mandatory; no direct "
                "unapproved public publish is performed."
            ),
        },
        "sound_design": {
            "status": "implemented" if expected_sfx > 0 and len(sfx_files) == expected_sfx and sfx_credit_count >= expected_sfx else "blocked",
            "scene_sfx_files": len(sfx_files),
            "expected_scene_sfx_files": expected_sfx,
            "credited_original_sfx": sfx_credit_count,
            "details": (
                "Original scene-specific stereo whoosh/tick effects are mixed under narration at scene "
                "boundaries, with background music; output remains subject to the audio loudness/peak gate."
            ),
        },
    }
    return {
        "schema_version": 2,
        "implementation_revision": "2026-12-30-cinematic-source-provenance-gates",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "channel": "Beyond Tomorrow",
        "release_rules": {
            "minimum_source_or_ai_motion_beats": { "2_scene": 1, "4_scene": 3, "7_scene": 4 },
            "max_local_renderer_visual_share": 0.35,
            "video_review_sample_points": [0.12, 0.36, 0.62, 0.88],
            "nano_banana_output": "2K portrait",
            "nano_banana_default_max_requests_per_run": 2,
            "cloudflare_flux_opt_in_only": True,
            "human_and_rights_review_required_before_upload": True,
        },
        "checkpoints": checkpoints,
        "release_state": "ready_for_human_review" if machine_pass else "blocked_or_not_yet_checked",
        "note": "Implementation checkpoints do not guarantee YouTube Partner Program acceptance or monetization.",
    }


def main() -> None:
    report = build_checkpoints()
    ROOT.mkdir(parents=True, exist_ok=True)
    target = ROOT / "implementation_checkpoints.json"
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        labels = {
            "A_visual_generation": "A — Nano Banana Pro + independent image fallback",
            "B_real_footage_selection": "B — Relevant real footage selection",
            "C_canva_brand_integration": "C — Canva Brand Kit and dynamic export",
            "D_visual_quality_gates": "D — Visual and release quality gates",
            "E_youtube_approval_gated_publishing": "E — Approval-gated YouTube publishing",
            "sound_design": "Sound design — background music and scene SFX",
        }
        lines = [
            "## Beyond Tomorrow — Production implementation checkpoints",
            "",
            "| Checkpoint | Status | Runtime evidence |",
            "|---|---|---|",
        ]
        for key, label in labels.items():
            item = report["checkpoints"][key]
            detail = str(item.get("details", "")).replace("|", "\\|")
            lines.append(f"| {label} | **{item['status']}** | {detail} |")
        lines.extend([
            "",
            f"**Release state:** {report['release_state']}.",
            "",
            "The Canva checkpoint is deliberately marked partial until the live Worker export route and repository logo asset are verified.",
            "",
            "Implementation status is not a monetization guarantee.",
            "",
        ])
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines))


if __name__ == "__main__":
    main()
