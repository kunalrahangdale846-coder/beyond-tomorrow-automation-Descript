"""Independent, machine-readable release preflight for Beyond Tomorrow videos.

This report records technical/editorial evidence and explicitly leaves human
review and YouTube Partner Program suitability undecided. A passing report is
not a promise of audience performance, copyright clearance, or monetization.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from PIL import Image, ImageFilter, ImageStat

ROOT = Path("output")


def renderer_visual_limit(total_visual_beats: int) -> int:
    """Round the 45% emergency renderer-illustration budget up to a whole shot.

    Renderer-made explanatory art remains a fallback, not the preferred source.
    This threshold must match render_video.local_renderer_visual_limit so a
    permitted emergency fallback is not rejected by the independent readiness gate.
    """
    return max(1, math.ceil(max(0, int(total_visual_beats)) * 0.45))


def _load_json(path: Path, errors: list[str]) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("expected a JSON object")
        return value
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        errors.append(f"{path}: {exc}")
        return {}


def _probe_mp4(path: Path) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    if not path.is_file() or path.stat().st_size < 100_000:
        return {}, [f"Missing or undersized MP4: {path}"]
    try:
        raw = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,duration,avg_frame_rate,pix_fmt,sample_rate,channels",
                "-of", "json", str(path),
            ],
            capture_output=True, text=True, check=True, timeout=30,
        )
        payload = json.loads(raw.stdout)
        streams = payload.get("streams", [])
        video = next((item for item in streams if item.get("codec_type") == "video"), {})
        audio = next((item for item in streams if item.get("codec_type") == "audio"), {})
        duration = float(payload.get("format", {}).get("duration", 0) or 0)
        video_duration = float(video.get("duration", duration) or 0)
        audio_duration = float(audio.get("duration", 0) or 0)
        try:
            fps = float(Fraction(video.get("avg_frame_rate", "0/1")))
        except (ValueError, ZeroDivisionError):
            fps = 0.0
        details = {
            "duration_seconds": round(duration, 2),
            "file_size_bytes": int(payload.get("format", {}).get("size", path.stat().st_size)),
            "bit_rate_bps": int(payload.get("format", {}).get("bit_rate", 0) or 0),
            "video": {
                "codec": video.get("codec_name"),
                "width": video.get("width"),
                "height": video.get("height"),
                "fps": round(fps, 3),
                "pixel_format": video.get("pix_fmt"),
                "duration_seconds": round(video_duration, 2),
            },
            "audio": {
                "codec": audio.get("codec_name"),
                "sample_rate_hz": int(audio.get("sample_rate", 0) or 0),
                "channels": int(audio.get("channels", 0) or 0),
                "duration_seconds": round(audio_duration, 2),
            },
        }
        if not video or not audio or duration <= 0:
            errors.append("MP4 must contain valid video and audio streams.")
        if abs(video_duration - audio_duration) > 0.5:
            errors.append("Video and audio stream durations differ by more than 0.5 seconds.")
        return details, errors
    except (subprocess.SubprocessError, OSError, ValueError, json.JSONDecodeError) as exc:
        return {}, [f"ffprobe could not inspect the MP4: {exc}"]


def _measure_loudness(path: Path) -> tuple[dict[str, float], str | None]:
    try:
        result = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-i", str(path), "-map", "0:a:0",
                "-af", "ebur128=peak=true", "-f", "null", "-",
            ],
            capture_output=True, text=True, check=True, timeout=90,
        )
        integrated = re.findall(r"I:\s*(-?\d+(?:\.\d+)?) LUFS", result.stderr)
        true_peak = re.findall(r"Peak:\s*(-?\d+(?:\.\d+)?) dBFS", result.stderr)
        if not integrated or not true_peak:
            return {}, "FFmpeg did not return integrated loudness and true-peak measurements."
        return {
            "integrated_lufs": round(float(integrated[-1]), 1),
            "true_peak_dbfs": round(float(true_peak[-1]), 1),
        }, None
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        return {}, f"Audio loudness analysis failed: {exc}"


def _probe_audio_duration(path: Path) -> float:
    """Read the real encoded voice-track duration without calling an AI service."""
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True, text=True, check=True, timeout=20,
    )
    duration = float(result.stdout.strip())
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("audio duration is not finite and positive")
    return duration


def assess_narration_track_integrity(
    scenes: list[dict[str, Any]],
    timeline_scenes: list[dict[str, Any]],
    output_dir: Path,
) -> tuple[bool, dict[str, Any]]:
    """Check every complete-scene voice file exists and is not implausibly short for its script."""
    errors: list[str] = []
    checked: list[dict[str, Any]] = []
    if not scenes or len(scenes) != len(timeline_scenes):
        return False, {
            "passed": False,
            "checked_tracks": 0,
            "errors": [f"Scene/voice timeline mismatch: {len(scenes)} script scenes, "
                       f"{len(timeline_scenes)} rendered scenes."],
            "detail": "Every narration scene must have one corresponding voice track.",
        }

    for index, (scene, timeline_scene) in enumerate(zip(scenes, timeline_scenes), start=1):
        voice_ref = str(timeline_scene.get("voice") or f"assets/voice_{index:02}.mp3").strip()
        relative = Path(voice_ref)
        if relative.is_absolute() or ".." in relative.parts:
            errors.append(f"Scene {index}: unsafe voice-track path {voice_ref!r}.")
            continue
        path = output_dir / relative
        if not path.is_file() or path.stat().st_size < 1000:
            errors.append(f"Scene {index}: missing or undersized complete-scene narration file {voice_ref}.")
            continue

        narration = str(scene.get("narration", "")).strip()
        words = len(re.findall(r"\b[\w’'-]+\b", narration))
        if words < 1:
            errors.append(f"Scene {index}: narration text is empty.")
            continue
        try:
            duration = _probe_audio_duration(path)
        except (subprocess.SubprocessError, OSError, ValueError) as exc:
            errors.append(f"Scene {index}: ffprobe could not verify narration duration ({exc}).")
            continue

        words_per_second = words / duration
        # A generous 0.35–4.0 words/second range avoids false failures for
        # expressive pauses while catching the old short-fragment/truncated-track bug.
        plausible = 0.35 <= words_per_second <= 4.0
        checked.append({
            "scene": index,
            "file": voice_ref,
            "script_words": words,
            "duration_seconds": round(duration, 2),
            "script_words_per_second": round(words_per_second, 2),
            "passed": plausible,
        })
        if not plausible:
            errors.append(
                f"Scene {index}: {words} narration words in {duration:.2f}s "
                f"({words_per_second:.2f} words/second); expected 0.35–4.0. "
                "Possible truncated or unusably paced narration."
            )

    return not errors, {
        "passed": not errors,
        "checked_tracks": len(checked),
        "tracks": checked,
        "errors": errors,
        "detail": (
            f"{len(checked)}/{len(scenes)} complete-scene narration tracks verified against script length."
            if not errors else "; ".join(errors)
        ),
    }


def validate_script_structure(script: dict[str, Any]) -> tuple[bool, str]:
    scenes = script.get("scenes")
    if not isinstance(scenes, list) or len(scenes) not in {2, 4, 7}:
        return False, "Storyboard must contain 2, 4, or 7 complete scenes."
    all_queries: list[str] = []
    for index, scene in enumerate(scenes, start=1):
        narration = str(scene.get("narration", "")).strip()
        caption = str(scene.get("caption", "")).strip()
        shots = scene.get("shots")
        if not narration or not caption or not isinstance(shots, list) or len(shots) != 2:
            return False, f"Scene {index} is missing narration/caption or its two planned visual beats."
        queries = [str(shot.get("search_query", "")).strip().lower() for shot in shots]
        if not all(queries) or queries[0] == queries[1]:
            return False, f"Scene {index} needs two different, specific visual searches."
        all_queries.extend(queries)
    captions = [str(scene.get("caption", "")).strip().lower() for scene in scenes]
    if len(set(captions)) != len(captions):
        return False, "Scene headings repeat; the story needs distinct chapter beats."
    words = len(re.findall(r"\b[\w’'-]+\b", " ".join(
        str(scene.get("narration", "")) for scene in scenes
    )))
    if words < 60:
        return False, f"Narration is too short to support a developed explainer ({words} words)."
    return True, f"{len(scenes)} scenes, {words} narration words and two distinct visual briefs per scene."


def assess_visual_mix(
    timeline_scenes: list[dict[str, Any]],
    credits: list[dict[str, Any]],
    quality_tier: str = "high",
) -> tuple[bool, dict[str, Any]]:
    """Count traceable source/AI visuals and enforce a distinct quota-aware release tier."""
    quality_tier = quality_tier if quality_tier in {"high", "medium"} else "high"
    credit_by_name = {
        Path(str(item.get("filename", ""))).name.lower(): item
        for item in credits if isinstance(item, dict) and item.get("filename")
    }
    premium_files: list[str] = []
    premium_scenes: set[int] = set()
    premium_motion_files: list[str] = []
    premium_motion_scenes: set[int] = set()
    categories: dict[str, int] = {}
    renderer_files: list[str] = []
    missing_provenance: list[str] = []

    def classify(credit: dict[str, Any], filename: str) -> str | None:
        kind = str(credit.get("type", "")).strip().lower()
        source = str(credit.get("source", "")).strip().lower()
        license_text = str(credit.get("license", "")).strip()
        source_url = str(credit.get("source_url", "")).strip()
        combined = f"{kind} {source}".lower()
        is_motion = Path(filename).suffix.lower() in {".mp4", ".mov", ".m4v", ".webm"}

        if (
            source == "beyond tomorrow renderer"
            or "original semiconductor explanatory motion graphic" in combined
            or "programmatic illustration" in combined
            or "programmatic infographic" in combined
        ):
            return "renderer_motion" if is_motion else "renderer_still"

        try:
            parsed = urlparse(source_url)
            host = (parsed.hostname or "").lower()
        except ValueError:
            host = ""

        if any(term in combined for term in (
            "ai-generated image", "ai-generated video", "gemini",
            "nano banana", "cloudflare workers ai", "flux",
        )):
            return "ai_motion" if is_motion else "ai_still"

        nasa_url = host == "nasa.gov" or host.endswith(".nasa.gov")
        pixabay_url = host == "pixabay.com" or host.endswith(".pixabay.com")
        commons_url = host == "commons.wikimedia.org"
        openverse_marked = "openverse" in combined

        if nasa_url and ("nasa" in combined or "nasa" in source_url.lower()) and license_text:
            return "source_motion" if is_motion else "source_still"
        if pixabay_url and "pixabay" in combined and license_text:
            return "source_motion" if is_motion else "source_still"
        if commons_url and "wikimedia" in combined and license_text:
            return "source_motion" if is_motion else "source_still"
        if openverse_marked and source_url.startswith("https://") and license_text:
            return "source_motion" if is_motion else "source_still"
        return None

    for scene_index, scene in enumerate(timeline_scenes, start=1):
        for shot in scene.get("shots", []):
            name = Path(str(shot.get("asset", ""))).name
            credit = credit_by_name.get(name.lower())
            if not credit:
                missing_provenance.append(name or f"scene-{scene_index}-unknown")
                continue
            category = classify(credit, name)
            if category is None:
                continue
            categories[category] = categories.get(category, 0) + 1
            if category.startswith("renderer_"):
                renderer_files.append(name)
                continue
            premium_files.append(name)
            premium_scenes.add(scene_index)
            if category.endswith("_motion"):
                premium_motion_files.append(name)
                premium_motion_scenes.add(scene_index)

    scene_count = len(timeline_scenes)
    if quality_tier == "medium":
        required_assets, required_scenes = {2: (2, 2), 4: (6, 3), 7: (10, 5)}.get(
            scene_count, (10, 5)
        )
        required_motion_beats, required_motion_scenes = {2: (1, 1), 4: (1, 1), 7: (2, 2)}.get(
            scene_count, (2, 2)
        )
    else:
        required_assets, required_scenes = {2: (1, 1), 4: (3, 3), 7: (4, 4)}.get(
            scene_count, (4, 4)
        )
        required_motion_beats, required_motion_scenes = {2: (1, 1), 4: (3, 3), 7: (4, 4)}.get(
            scene_count, (4, 4)
        )

    enough_visuals = len(premium_files) >= required_assets and len(premium_scenes) >= required_scenes
    enough_motion = (
        len(premium_motion_files) >= required_motion_beats
        and len(premium_motion_scenes) >= required_motion_scenes
    )
    total_visuals = sum(len(scene.get("shots", [])) for scene in timeline_scenes)
    renderer_limit = renderer_visual_limit(total_visuals)
    renderer_dominance_ok = total_visuals == 0 or len(renderer_files) <= renderer_limit
    passed = enough_visuals and enough_motion and renderer_dominance_ok
    detail = (
        f"{quality_tier.title()}-tier mix: {len(premium_files)} traceable external/AI visual beats across "
        f"{len(premium_scenes)} scenes; {len(premium_motion_files)} source/AI motion clips across "
        f"{len(premium_motion_scenes)} scenes; {len(renderer_files)}/{total_visuals} renderer illustrations; "
        f"categories={categories}. Renderer limit: {renderer_limit}/{total_visuals} shots (45%, rounded up). "
        f"Required: {required_assets} beats across {required_scenes} scenes "
        f"and {required_motion_beats} real moving clip(s) across {required_motion_scenes} scene(s)."
    )
    if not renderer_dominance_ok:
        detail += f" Renderer illustrations exceed the rounded 45% emergency whole-shot maximum ({renderer_limit})."
    if missing_provenance:
        detail += f" Missing item-level provenance for {len(missing_provenance)} selected assets."
    return passed, {
        "passed": passed, "quality_tier": quality_tier,
        "premium_visual_count": len(premium_files),
        "premium_scene_count": len(premium_scenes),
        "premium_motion_count": len(premium_motion_files),
        "premium_motion_scene_count": len(premium_motion_scenes),
        "premium_visual_files": premium_files,
        "premium_motion_files": premium_motion_files,
        "renderer_visual_count": len(renderer_files),
        "visual_categories": categories,
        "missing_provenance_files": missing_provenance,
        "required_visual_count": required_assets,
        "required_scene_count": required_scenes,
        "required_motion_count": required_motion_beats,
        "required_motion_scenes": required_motion_scenes,
        "detail": detail,
    }


def assess_still_asset_quality(
    timeline_scenes: list[dict[str, Any]],
    credits: list[dict[str, Any]],
    output_dir: Path,
    quality_tier: str = "high",
) -> tuple[bool, dict[str, Any]]:
    """Reject soft AI stills and enforce a practical clarity floor in medium mode."""
    credit_by_name = {
        Path(str(item.get("filename", ""))).name.lower(): item
        for item in credits if isinstance(item, dict) and item.get("filename")
    }
    checked: list[dict[str, Any]] = []
    errors: list[str] = []
    for scene_index, scene in enumerate(timeline_scenes, start=1):
        for shot in scene.get("shots", []):
            name = Path(str(shot.get("asset", ""))).name
            path = output_dir / str(shot.get("asset", ""))
            credit = credit_by_name.get(name.lower(), {})
            kind = str(credit.get("type", "")).lower()
            source = str(credit.get("source", "")).lower()
            combined = f"{kind} {source}"
            is_ai = any(term in combined for term in (
                "ai-generated", "gemini", "nano banana", "cloudflare workers ai", "flux"
            ))
            is_source = any(term in combined for term in (
                "nasa", "pixabay", "wikimedia", "openverse"
            ))
            is_still = path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
            if not is_still or not (is_ai or (quality_tier == "medium" and is_source)):
                continue
            try:
                with Image.open(path) as image:
                    image.verify()
                with Image.open(path) as image:
                    rgb = image.convert("RGB")
                    width, height = rgb.size
                    gray = rgb.convert("L")
                    contrast = ImageStat.Stat(gray).stddev[0]
                    edge_mean = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).mean[0]
                if is_ai:
                    passed = width >= 1000 and height >= 1500 and contrast >= 12 and edge_mean >= 0.7
                    floor = "AI still threshold: 1000x1500, contrast 12, edge detail 0.7"
                else:
                    passed = width >= 1000 and height >= 700 and contrast >= 10 and edge_mean >= 0.45
                    floor = "medium-tier source still threshold: 1000x700, contrast 10, edge detail 0.45"
                checked.append({
                    "asset": name, "scene": scene_index, "width": width, "height": height,
                    "contrast_stddev": round(contrast, 2), "edge_mean": round(edge_mean, 2),
                    "passed": passed, "visual_origin": "AI" if is_ai else "licensed source",
                })
                if not passed:
                    errors.append(
                        f"{name}: {floor} not met "
                        f"({width}x{height}, contrast={contrast:.1f}, edge={edge_mean:.2f})."
                    )
            except (OSError, ValueError) as exc:
                errors.append(f"{name}: still image is unreadable ({exc}).")
    return not errors, {
        "passed": not errors, "checked_stills": len(checked),
        "checked_ai_stills": sum(item.get("visual_origin") == "AI" for item in checked),
        "checked_source_stills": sum(item.get("visual_origin") == "licensed source" for item in checked),
        "checked": checked, "errors": errors,
        "detail": f"{len(checked)} still(s) checked for resolution, contrast and sharpness at {quality_tier} tier.",
    }


def assess_thumbnail_quality(path: Path) -> tuple[bool, str]:
    """Check that a thumbnail is not blank, muddy or edge-free."""
    try:
        with Image.open(path) as source:
            image = source.convert("RGB")
            if image.size != (1280, 720):
                return False, f"Thumbnail dimensions are {image.width}x{image.height}; expected 1280x720."
            gray = image.convert("L")
            contrast = ImageStat.Stat(gray).stddev[0]
            edge_mean = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).mean[0]
            color_spread = sum(ImageStat.Stat(image).stddev) / 3
        passed = contrast >= 14 and edge_mean >= 0.65 and color_spread >= 12
        return passed, (
            f"1280x720; luminance contrast={contrast:.1f}; edge detail={edge_mean:.2f}; "
            f"colour spread={color_spread:.1f}."
        )
    except (OSError, ValueError) as exc:
        return False, f"Thumbnail is unreadable: {exc}."


def build_readiness_report(output_dir: Path = ROOT) -> dict[str, Any]:
    errors: list[str] = []
    checks: list[dict[str, Any]] = []

    def record(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": str(detail)})

    required = [
        "beyond_tomorrow_short.mp4", "script.json", "video_metadata.json",
        "asset_credits.json", "asset_credits.txt", "thumbnail.jpg",
        "canva_beyond_tomorrow_logo.png", "canva_logo_export_report.json",
        "visual_contact_sheet.jpg", "visual_coverage_report.json", "visual_sourcing_preflight.json",
        "visual_diversity_report.json", "visual_semantic_qa_report.json",
        "remotion_timeline.json",
    ]
    missing = [name for name in required if not (output_dir / name).is_file()
               or (output_dir / name).stat().st_size == 0]
    record("required_review_package", not missing, "All required files are present." if not missing
           else "Missing: " + ", ".join(missing))

    script = _load_json(output_dir / "script.json", errors)
    metadata = _load_json(output_dir / "video_metadata.json", errors)
    diversity = _load_json(output_dir / "visual_diversity_report.json", errors)
    semantic = _load_json(output_dir / "visual_semantic_qa_report.json", errors)
    visual_preflight = _load_json(output_dir / "visual_sourcing_preflight.json", errors)
    coverage = _load_json(output_dir / "visual_coverage_report.json", errors)
    quality_tier = coverage.get("quality_tier", "high")
    if quality_tier not in {"high", "medium"}:
        quality_tier = "high"
    timeline = _load_json(output_dir / "remotion_timeline.json", errors)

    script_ok, script_detail = validate_script_structure(script)
    record("editorial_story_structure", script_ok, script_detail)
    expected_preflight_visuals = len(script.get("scenes", [])) * 2
    preflight_ok = (
        visual_preflight.get("passed") is True
        and visual_preflight.get("selected_visual_count") == expected_preflight_visuals
    )
    record(
        "visual_sourcing_before_narration",
        preflight_ok,
        f"{visual_preflight.get('selected_visual_count', 0)}/{expected_preflight_visuals} item-credited visuals locked before narration."
        if preflight_ok else "Visual sourcing preflight is missing, incomplete or failed.",
    )

    sources = script.get("research_sources", [])
    try:
        from research_evidence import approve_research_package
        source_urls, research_mode = approve_research_package(sources)
    except Exception as exc:
        source_urls, research_mode = [], f"Research validation error: {exc}"
    record("source_evidence", bool(source_urls),
           f"{len(source_urls)} approved source links; mode={research_mode}." if source_urls
           else "No approved evidence package; check primary and independent sources.")

    mp4 = output_dir / "beyond_tomorrow_short.mp4"
    media, media_errors = _probe_mp4(mp4)
    errors.extend(media_errors)
    video = media.get("video", {})
    audio = media.get("audio", {})
    format_ok = (
        video.get("codec") == "h264" and video.get("width") == 1080
        and video.get("height") == 1920 and abs(float(video.get("fps", 0)) - 30) < 0.01
        and video.get("pixel_format") == "yuv420p"
        and audio.get("codec") == "aac" and audio.get("sample_rate_hz") == 48000
        and audio.get("channels") == 2
    )
    duration_ok = 12 <= float(media.get("duration_seconds", 0)) <= 75
    record("video_format_and_duration", format_ok and duration_ok,
           f"{media.get('duration_seconds', 0)}s; {video.get('width')}x{video.get('height')} "
           f"at {video.get('fps')} fps; {video.get('codec')}; audio {audio.get('codec')} "
           f"{audio.get('sample_rate_hz')} Hz/{audio.get('channels')}ch.")
    
    loudness, loudness_error = _measure_loudness(mp4) if mp4.is_file() else ({}, "Video is missing.")
    loudness_ok = (
        not loudness_error and -19.5 <= loudness.get("integrated_lufs", -99) <= -16.5
        and loudness.get("true_peak_dbfs", 99) <= -1.0
    )
    record("audio_loudness", loudness_ok,
           f"{loudness}" if not loudness_error else loudness_error)
    if loudness_error:
        errors.append(loudness_error)

    thumbnail_ok = False
    thumbnail_detail = "Thumbnail is missing or unreadable."
    try:
        with Image.open(output_dir / "thumbnail.jpg") as image:
            image.verify()
        with Image.open(output_dir / "thumbnail.jpg") as image:
            thumbnail_ok = image.size == (1280, 720)
            thumbnail_detail = f"{image.width}x{image.height}; expected 1280x720."
    except (OSError, ValueError) as exc:
        thumbnail_detail = str(exc)
    record("thumbnail_file", thumbnail_ok, thumbnail_detail)

    timeline_scenes = timeline.get("scenes", [])
    visual_names = [
        str(shot.get("asset", "")) for scene in timeline_scenes
        for shot in scene.get("shots", []) if isinstance(shot, dict)
    ]
    visual_paths_ok = (
        len(visual_names) > 0 and len(set(visual_names)) == len(visual_names)
        and all(name.startswith("assets/") and (output_dir / name).is_file() for name in visual_names)
        and len(timeline_scenes) == len(script.get("scenes", []))
    )
    record("visual_inventory", visual_paths_ok,
           f"{len(visual_names)} unique files in {len(timeline_scenes)} timeline scenes.")

    credits = []
    try:
        raw_credits = json.loads((output_dir / "asset_credits.json").read_text(encoding="utf-8"))
        credits = raw_credits if isinstance(raw_credits, list) else []
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"Asset credits could not be read: {exc}")
    credit_names = [str(item.get("filename", "")) for item in credits if isinstance(item, dict)]
    credits_ok = bool(visual_names) and all(credit_names.count(Path(name).name) == 1 for name in visual_names)
    record("item_level_asset_credits", credits_ok,
           f"{len(visual_names)} selected visuals; {len(credits)} credit records.")

    visual_mix_ok, visual_mix = assess_visual_mix(timeline_scenes, credits, quality_tier=quality_tier)
    record("cinematic_visual_mix", visual_mix_ok, visual_mix["detail"])

    still_quality_ok, still_quality = assess_still_asset_quality(
        timeline_scenes, credits, output_dir, quality_tier=quality_tier
    )
    record("ai_still_resolution_and_sharpness", still_quality_ok, still_quality["detail"]
           if still_quality_ok else "; ".join(still_quality["errors"]))

    thumbnail_quality_ok, thumbnail_quality_detail = assess_thumbnail_quality(output_dir / "thumbnail.jpg")
    record("thumbnail_composition_quality", thumbnail_quality_ok, thumbnail_quality_detail)

    diversity_ok = diversity.get("passed") is True
    semantic_ok = semantic.get("passed") is True
    record("visual_diversity_report", diversity_ok, "Passed." if diversity_ok else "Missing or failed.")
    record("visual_semantic_source_report", semantic_ok, "Passed." if semantic_ok else "Missing or failed.")

    scenes = script.get("scenes", [])
    assets_dir = output_dir / "assets"
    expected_srt = [f"subtitles_{index:02}.srt" for index in range(1, len(scenes) + 1)]
    actual_srt = sorted(path.name for path in assets_dir.glob("subtitles_*.srt"))
    captions_ok = expected_srt == actual_srt
    subtitle_errors: list[str] = []
    if captions_ok:
        try:
            from render_video import validate_subtitle_content
            for index, name in enumerate(expected_srt):
                text = (assets_dir / name).read_text(encoding="utf-8")
                error = validate_subtitle_content(text, str(scenes[index].get("narration", "")))
                if error:
                    subtitle_errors.append(f"{name}: {error}")
        except Exception as exc:
            subtitle_errors.append(str(exc))
    captions_ok = captions_ok and not subtitle_errors
    record("timed_narration_captions", captions_ok,
           f"{len(actual_srt)} subtitle tracks." if captions_ok else
           "; ".join(subtitle_errors) or f"Expected {expected_srt}; found {actual_srt}.")

    voice_sources = [
        str(item.get("source", "")) for item in credits
        if item.get("type") in {"AI-generated human-style narration", "AI text-to-speech narration"}
    ]
    voice_provider = (
        "Deepgram Aura-2 via Cloudflare Workers AI"
        if voice_sources and all("Deepgram Aura-2" in item for item in voice_sources)
        else "Microsoft Edge TTS fallback"
        if voice_sources and all("Microsoft Edge TTS" in item for item in voice_sources)
        else "Piper TTS offline Amy medium"
        if voice_sources and all("Piper TTS offline" in item for item in voice_sources)
        else "unknown or mixed"
    )
    narration_ok = len(voice_sources) == len(scenes) and voice_provider != "unknown or mixed"
    record("consistent_narration_provider", narration_ok,
           f"{len(voice_sources)} tracks; {voice_provider}.")

    voice_integrity_ok, voice_integrity = assess_narration_track_integrity(
        scenes, timeline_scenes, output_dir
    )
    record("complete_scene_voice_track_integrity", voice_integrity_ok, voice_integrity["detail"])

    high_quality_release = quality_tier == "high"
    record(
        "high_quality_release_tier",
        high_quality_release,
        "High visual quality tier confirmed."
        if high_quality_release else
        "Medium-tier quota fallback is not publishable; obtain the required source/AI motion and still quality before release.",
    )

    brand_profile = {}
    try:
        brand_profile = json.loads(Path("branding/canva_brand_reference.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        pass
    logo_export_report = _load_json(output_dir / "canva_logo_export_report.json", errors)
    canva_logo_path = output_dir / "canva_beyond_tomorrow_logo.png"
    canva_logo_image_ok = False
    try:
        with Image.open(canva_logo_path) as logo_image:
            logo_image.verify()
        with Image.open(canva_logo_path) as logo_image:
            canva_logo_image_ok = (
                logo_image.format == "PNG"
                and logo_image.width >= 80
                and logo_image.height >= 80
            )
    except (OSError, ValueError):
        canva_logo_image_ok = False
    canva_logo_export_ok = (
        logo_export_report.get("success") is True
        and logo_export_report.get("design_id") == brand_profile.get("reference_design", {}).get("design_id")
        and canva_logo_image_ok
    )
    record(
        "canva_logo_export_from_approved_brand_design",
        canva_logo_export_ok,
        "The exact logo tile was exported from the configured Canva design and is available to the thumbnail renderer."
        if canva_logo_export_ok else
        "The Canva export report or extracted logo image is missing or invalid.",
    )
    canva_config = {
        "brand_kit_id": brand_profile.get("brand_kit_id"),
        "thumbnail_renderer": "local Pillow renderer using the Canva palette and logo exported on this run",
        "canva_export_api_used_for_logo": canva_logo_export_ok,
        "canva_dynamic_design_or_autofill_integrated": False,
        "exact_logo_bundled_in_repository": bool(brand_profile.get("logo_available_in_repository", False)),
        "logo_export_report": logo_export_report,
        "note": "The workflow exports the user's exact logo tile from the approved Canva reference design. GitHub creates the topic-specific thumbnail locally; it does not change the fixed Canva reference design or use Autofill.",
    }

    failed = [item["name"] for item in checks if not item["passed"]]
    if errors:
        failed.extend(f"diagnostic: {item}" for item in errors)
    passed = not failed
    narration_words = len(re.findall(r"\b[\w’'-]+\b", " ".join(
        str(scene.get("narration", "")) for scene in scenes
    )))
    report = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "channel": "Beyond Tomorrow",
        "quality_tier": quality_tier,
        "video_title": metadata.get("title", script.get("title", "")),
        "topic": script.get("selected_topic", metadata.get("selected_topic", "")),
        "automated_checks_passed": passed,
        "release_state": "ready_for_human_review" if passed else "blocked",
        "machine_checks": checks,
        "machine_check_failures": failed,
        "production_summary": {
            "duration_seconds": media.get("duration_seconds"),
            "scene_count": len(scenes),
            "narration_word_count": narration_words,
            "research_source_count": len(source_urls),
            "visual_clip_count": sum(Path(name).suffix.lower() in {".mp4", ".mov", ".m4v"} for name in visual_names),
            "still_count": sum(Path(name).suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"} for name in visual_names),
            "unique_visual_count": len(set(visual_names)),
            "asset_credit_count": len(credits),
            "visual_mix": visual_mix,
            "narration_provider": voice_provider,
            "audio_loudness": loudness,
            "video_streams": media,
        },
        "canva": canva_config,
        "human_review": {
            "required": True,
            "status": "not_reviewed",
            "checklist": [
                "Watch the complete MP4, not only the contact sheet.",
                "Confirm every shot accurately illustrates its narration and no AI or stock scene is misleading.",
                "Verify every factual claim, publication date, caveat and source link.",
                "Inspect mobile readability, captions, transitions, voice quality and music balance.",
                "Check every asset's commercial-use licence and any attribution obligations, including AI voice and music terms.",
                "Confirm title, description, thumbnail and synthetic-media disclosure are accurate.",
                "Confirm this episode contributes distinct educational value and is not a repetitive, interchangeable template.",
            ],
        },
        "youtube_partner_program": {
            "assessment": "not_assessed",
            "reason": "YouTube reviews channel-level eligibility and originality. Automated render checks cannot predict or guarantee YPP approval or earnings.",
        },
    }
    return report


def main() -> None:
    report = build_readiness_report()
    ROOT.mkdir(parents=True, exist_ok=True)
    target = ROOT / "youtube_readiness_report.json"
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Automated readiness report: {report['release_state']}")
    print(f"Machine checks: {sum(item['passed'] for item in report['machine_checks'])}/{len(report['machine_checks'])} passed.")
    print(f"Human review: {report['human_review']['status']} (mandatory before YouTube upload).")
    print("YouTube Partner Program suitability: not assessed.")
    if not report["automated_checks_passed"]:
        raise SystemExit("Automated YouTube package preflight failed: " + "; ".join(report["machine_check_failures"]))


if __name__ == "__main__":
    main()
