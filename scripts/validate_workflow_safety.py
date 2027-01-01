"""Static production-safety policy check. Does not call providers or render media."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def validate() -> list[str]:
    errors: list[str] = []
    production = (ROOT / ".github/workflows/select_trending_topic.yml").read_text(encoding="utf-8")
    reusable = (ROOT / ".github/workflows/generate_script.yml").read_text(encoding="utf-8")
    ci = (ROOT / ".github/workflows/offline_ci.yml").read_text(encoding="utf-8")
    upload = (ROOT / ".github/workflows/upload_youtube.yml").read_text(encoding="utf-8")
    renderer = (ROOT / "render_video.py").read_text(encoding="utf-8")
    readiness = (ROOT / "youtube_readiness.py").read_text(encoding="utf-8")

    if "workflow_dispatch:" not in production or "approve_production" not in production:
        errors.append("Production must be manual and require approve_production.")
    if "push:" in production or "schedule:" in production:
        errors.append("Production must not start on push or on a schedule.")
    if "production_approved" not in reusable or "inputs.production_approved == true" not in reusable:
        errors.append("Reusable production renderer must enforce a second approval guard.")
    # An approved production run should use the quality tools the user has authorized
    # by default, while each provider remains bounded in generate_script.yml.
    ai_inputs = (
        "allow_gemini_api", "enable_gemini_visual_review", "enable_cloudflare_tts",
        "allow_nano_banana", "enable_cloudflare_flux", "enable_gemini_video",
    )
    import re
    for input_name in ai_inputs:
        block = re.search(
            rf"(?ms)^      {input_name}:\n(.*?)(?=^      [a-z_]+:\n|^\npermissions:)",
            production,
        )
        if not block or not re.search(r"^        default: true$", block.group(1), re.M):
            errors.append(f"Approved production input {input_name} must default to enabled.")
    if "GEMINI_VISION_MAX_PER_RUN: ${{ inputs.enable_gemini_visual_review" not in reusable:
        errors.append("Gemini visual review must remain linked to its bounded production input.")
    if "CLOUDFLARE_TTS_MAX_SCENES_PER_RUN: ${{ inputs.enable_cloudflare_tts && '7' || '0' }}" not in reusable:
        errors.append("Aura-2 narration must retain its seven-scene hard cap.")
    if "ALLOW_MEDIUM_QUALITY_FALLBACK: 'false'" not in reusable:
        errors.append("Approved production must not silently downgrade to the medium visual tier.")
    if '"high_quality_release_tier"' not in readiness or '"complete_scene_voice_track_integrity"' not in readiness:
        errors.append("The independent readiness report must enforce high-tier visuals and verify full-scene audio tracks.")
    if "publish-approved-video:" in reusable:
        errors.append("Rendering must not upload to YouTube automatically.")
    if "push:" not in ci or "pull_request:" not in ci or "GEMINI_API_KEY: ''" not in ci:
        errors.append("Push/PR CI must be offline and explicitly clear AI credentials.")
    if "GEMINI_VISION_MAX_PER_RUN" not in renderer:
        errors.append("Gemini visual review must have a hard per-run budget.")
    if "CLOUDFLARE_TTS_MAX_SCENES_PER_RUN" not in renderer:
        errors.append("Cloudflare TTS must have a hard per-run scene budget.")
    if "def preflight_visuals(" not in renderer or "preflight_visuals(scenes)" not in renderer:
        errors.append("Every storyboard visual must be sourced before voice preparation.")
    if "visual_sourcing_preflight.json" not in upload or "human_review_confirmed" not in upload:
        errors.append("Manual upload must require the sourcing preflight and full human review.")
    if "rights_review_confirmed" not in upload:
        errors.append("Manual upload must require rights-review confirmation.")
    return errors


def main() -> None:
    errors = validate()
    if errors:
        raise SystemExit("Workflow safety validation failed:\n- " + "\n- ".join(errors))
    print("Workflow safety policy: PASS (offline CI only; manually approved production; bounded AI budgets; pre-render sourcing; separate human-reviewed upload).")


if __name__ == "__main__":
    main()
