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
    remotion = (ROOT / "remotion/BeyondTomorrow.jsx").read_text(encoding="utf-8")
    remotion_root = (ROOT / "remotion/Root.jsx").read_text(encoding="utf-8")
    readiness = (ROOT / "youtube_readiness.py").read_text(encoding="utf-8")
    canva_smoke = (ROOT / ".github/workflows/canva_export_check.yml").read_text(encoding="utf-8")

    if "workflow_dispatch:" not in production or "approve_production" not in production:
        errors.append("Production must be manual and require approve_production.")
    if "push:" in production or "schedule:" in production:
        errors.append("Production must not start on push or on a schedule.")
    if "production_approved" not in reusable or "inputs.production_approved == true" not in reusable:
        errors.append("Reusable production renderer must enforce a second approval guard.")
    remotion_check = reusable.find("Verify Remotion project bundle and composition before production")
    research_script = reusable.find("Research topic and generate script/storyboard")
    if remotion_check < 0 or research_script < 0 or remotion_check > research_script:
        errors.append("The Remotion bundle/composition must be checked before production research and API calls.")
    elif "if: github.event_name == 'pull_request'" in reusable[remotion_check:research_script]:
        errors.append("The Remotion composition preflight must also run for manual production runs.")
    canva_job = production.split("  canva-worker-probe:", 1)[1].split("  select-topic:", 1)[0] if "  canva-worker-probe:" in production and "  select-topic:" in production else ""
    if "needs:" in canva_job:
        errors.append("Canva export preflight must run before topic selection and without a dependency on Gemini.")
    topic_job = production.split("  select-topic:", 1)[1].split("  generate-video:", 1)[0] if "  select-topic:" in production and "  generate-video:" in production else ""
    if "needs: canva-worker-probe" not in topic_job or "needs.canva-worker-probe.result == 'success'" not in topic_job:
        errors.append("Gemini topic selection must wait until the live Canva export preflight succeeds.")
    if "continue-on-error: true" in canva_job:
        errors.append("Canva logo export is a required production preflight and must fail the workflow if unavailable.")
    if "scripts/export_canva_brand_logo.py" not in canva_job:
        errors.append("The parent workflow must perform the real Canva export before production research.")
    if "beyond-tomorrow-canva-logo-${{ github.run_id }}" not in canva_job:
        errors.append("The preflight job must upload the verified Canva logo artifact for the renderer.")
    generate_job = production.split("  generate-video:", 1)[1] if "  generate-video:" in production else ""
    if "needs: [select-topic, canva-worker-probe]" not in generate_job:
        errors.append("Video generation must depend on both topic selection and successful Canva export preflight.")
    if "needs.canva-worker-probe.result == 'success'" not in generate_job:
        errors.append("Video generation must fail closed when Canva export preflight did not pass.")
    if "exit 1" not in production.split("Report when no qualifying topic is available", 1)[-1].split("  generate-video:", 1)[0]:
        errors.append("A missing qualifying topic must end the production workflow with a visible failure.")
    canva_download = reusable.find("Download Canva logo verified before production research")
    research_step = reusable.find("Research topic and generate script/storyboard")
    old_export_step = reusable.find("Export the approved Beyond Tomorrow logo from Canva")
    if canva_download < 0 or research_step < 0 or canva_download > research_step:
        errors.append("The verified Canva logo artifact must be downloaded before Gemini research/script generation.")
    if old_export_step >= 0:
        errors.append("The reusable render job must not rotate Canva tokens a second time; export belongs in the parent preflight job.")
    # An approved production run should use the quality tools the user has authorized
    # by default, while each provider remains bounded in generate_script.yml.
    ai_default_policy = {
        "allow_gemini_api": True,
        "enable_gemini_visual_review": True,
        "enable_cloudflare_tts": True,
        "allow_nano_banana": False,
        "enable_cloudflare_flux": True,
        "enable_gemini_video": False,
    }
    import re
    for input_name, expected_default in ai_default_policy.items():
        block = re.search(
            rf"(?ms)^      {input_name}:\n(.*?)(?=^      [a-z_]+:\n|^\npermissions:)",
            production,
        )
        expected_line = f"        default: {str(expected_default).lower()}"
        if not block or expected_line not in block.group(1).splitlines():
            errors.append(
                f"Production input {input_name} must default to {str(expected_default).lower()} "
                "under the free-first budget policy."
            )
    if "GEMINI_VISION_MAX_PER_RUN: ${{ inputs.enable_gemini_visual_review" not in reusable:
        errors.append("Gemini visual review must remain linked to its bounded production input.")
    if "CLOUDFLARE_TTS_MAX_SCENES_PER_RUN: ${{ inputs.enable_cloudflare_tts && '7' || '0' }}" not in reusable:
        errors.append("Aura-2 narration must retain its seven-scene hard cap.")
    if "ALLOW_MEDIUM_QUALITY_FALLBACK: 'false'" not in reusable:
        errors.append("Approved production must not silently downgrade to the medium visual tier.")
    if '"high_quality_release_tier"' not in readiness or '"complete_scene_voice_track_integrity"' not in readiness:
        errors.append("The independent readiness report must enforce high-tier visuals and verify full-scene audio tracks.")
    if "canva_beyond_tomorrow_logo.png" not in reusable or "canva_logo_export_report.json" not in reusable:
        errors.append("The reusable renderer must validate and consume the Canva preflight logo artifact.")
    if 'brand_logo = OUT / "canva_beyond_tomorrow_logo.png"' not in renderer or '"brandLogo": "assets/canva_beyond_tomorrow_logo.png"' not in renderer:
        errors.append("The renderer must copy the authenticated Canva logo into the final Remotion composition.")
    if "brandLogo" not in remotion or "staticFile(brandLogo)" not in remotion or "brandLogo" not in remotion_root:
        errors.append("The Remotion opening header must render the approved Canva logo asset.")
    if "canva_beyond_tomorrow_logo.png" not in readiness or "canva_logo_export_report.json" not in readiness:
        errors.append("YouTube readiness must require the exported Canva logo and its export report.")
    if "workflow_dispatch:" not in canva_smoke or "scripts/export_canva_brand_logo.py" not in canva_smoke:
        errors.append("A manual Canva export smoke workflow must exist without triggering a production render.")
    if "push:" in canva_smoke or "schedule:" in canva_smoke:
        errors.append("Canva export smoke checks must be manual and must not run on every push or schedule.")
    shared_canva_lock = "beyond-tomorrow-approved-production-${{ github.repository }}"
    if shared_canva_lock not in canva_smoke or shared_canva_lock not in production:
        errors.append("Canva export and production must share one concurrency lock to protect rotating refresh tokens.")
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
