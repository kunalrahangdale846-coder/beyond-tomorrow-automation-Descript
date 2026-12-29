"""Per-scene visual distinctness checks for Beyond Tomorrow Shorts.

Unique filenames and moving containers are not enough. This compares sampled
frames so two shots in the same scene cannot pass when they are effectively
the same composition with tiny animation changes.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageFilter, ImageStat


def _load_signature(path: Path) -> tuple[Image.Image, Image.Image]:
    with Image.open(path) as source:
        base = source.convert("RGB").resize((48, 85), Image.Resampling.LANCZOS)
    gray = base.convert("L")
    edges = gray.filter(ImageFilter.FIND_EDGES)
    # Keep colour as part of the signature. Grayscale/edge-only comparison
    # incorrectly labels different scene-specific graphics as duplicates when
    # they share a similar silhouette but use clearly different palettes.
    color = base.resize((24, 42), Image.Resampling.BILINEAR)
    return gray, edges, color


def _distance(
    left: tuple[Image.Image, Image.Image],
    right: tuple[Image.Image, Image.Image, Image.Image],
) -> float:
    gray_diff = ImageStat.Stat(ImageChops.difference(left[0], right[0])).mean[0] / 255.0
    edge_diff = ImageStat.Stat(ImageChops.difference(left[1], right[1])).mean[0] / 255.0
    color_diff = sum(ImageStat.Stat(ImageChops.difference(left[2], right[2])).mean) / 3 / 255.0
    return max(gray_diff, edge_diff, color_diff)


def validate_visual_diversity(
    assets_dir: str | Path,
    scene_count: int,
    *,
    min_within_scene_distance: float = 0.035,
    duplicate_distance: float = 0.008,
) -> dict[str, Any]:
    """Check timeline preview frames for scene-level variety and repeated images."""
    root = Path(assets_dir)
    result: dict[str, Any] = {
        "passed": False,
        "scene_count": int(scene_count),
        "min_within_scene_distance": float(min_within_scene_distance),
        "duplicate_distance": float(duplicate_distance),
        "scene_results": [],
        "near_duplicate_pairs": [],
        "errors": [],
    }
    if scene_count not in {2, 4, 7}:
        result["errors"].append(f"Unsupported scene count: {scene_count}.")
        return result

    signatures: dict[str, tuple[Image.Image, Image.Image, Image.Image]] = {}
    for scene_no in range(1, scene_count + 1):
        scene_signatures = []
        for shot_no in (1, 2):
            name = f"preview_frame_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
            path = root / name
            if not path.is_file():
                result["errors"].append(f"Missing preview frame: {path}.")
                continue
            try:
                signatures[name] = _load_signature(path)
                scene_signatures.append((name, signatures[name]))
            except Exception as exc:
                result["errors"].append(
                    f"Unreadable preview frame {path}: {str(exc)[:160]}."
                )
        if len(scene_signatures) == 2:
            distance = _distance(scene_signatures[0][1], scene_signatures[1][1])
            passed = distance >= min_within_scene_distance
            result["scene_results"].append({
                "scene_no": scene_no,
                "shot_1": scene_signatures[0][0],
                "shot_2": scene_signatures[1][0],
                "composition_distance": round(distance, 5),
                "passed": passed,
            })
            if not passed:
                result["errors"].append(
                    f"Scene {scene_no} shots are too visually similar "
                    f"(distance {distance:.4f}; required {min_within_scene_distance:.4f})."
                )

    names = list(signatures)
    for index, left_name in enumerate(names):
        for right_name in names[index + 1:]:
            if left_name.split("_shot_")[0] == right_name.split("_shot_")[0]:
                continue
            distance = _distance(signatures[left_name], signatures[right_name])
            if distance < duplicate_distance:
                result["near_duplicate_pairs"].append({
                    "left": left_name,
                    "right": right_name,
                    "distance": round(distance, 5),
                })
    if result["near_duplicate_pairs"]:
        result["errors"].append(
            f"Found {len(result['near_duplicate_pairs'])} near-duplicate visual pairs across scenes."
        )

    result["unique_preview_count"] = len(signatures)
    result["passed"] = (
        not result["errors"]
        and len(result["scene_results"]) == scene_count
        and len(signatures) == scene_count * 2
    )
    return result


def write_visual_diversity_report(
    report: dict[str, Any],
    destination: str | Path,
) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path
