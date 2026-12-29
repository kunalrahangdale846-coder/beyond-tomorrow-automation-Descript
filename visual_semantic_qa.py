"""Semantic and source-diversity gates for delivered visual assets.

This gate uses provider-supplied tags and source identity, not filename variety.
It is deliberately conservative for stock footage: unrelated generic B-roll must
not be allowed through just because the search query that found it was relevant.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

PIXABAY_VIDEO_ID = re.compile(r"/videos/id-(\d+)")
TOKEN = re.compile(r"[a-z0-9]+")

# Terms that identify the actual subject matter for semiconductor/AI-memory
# visuals. Broad production words such as factory, machine, manufacturing,
# worker, metal, or technology are intentionally excluded.
SUBJECT_TERMS = {
    "hbm", "hbm4", "hbm4e", "dram", "memory", "semiconductor", "wafer",
    "silicon", "chip", "microchip", "processor", "cpu", "accelerator",
    "microelectronics", "integrated", "circuit", "circuitry", "motherboard",
    "pcb", "die", "packaging", "package", "transistor", "chipset",
}


def _tokens(value: str) -> set[str]:
    return set(TOKEN.findall(value.lower()))


def _asset_id(source_url: str) -> str | None:
    match = PIXABAY_VIDEO_ID.search(urlparse(source_url).path)
    return match.group(1) if match else None


def validate_visual_semantic_delivery(
    timeline_scenes: list[dict[str, Any]],
    credits: list[dict[str, Any]],
    *,
    max_assets_per_creator: int = 2,
) -> dict[str, Any]:
    """Reject unrelated Pixabay footage, repeated clips, and overused creators."""
    result: dict[str, Any] = {
        "passed": False,
        "checked_pixabay_videos": 0,
        "max_assets_per_creator": max_assets_per_creator,
        "errors": [],
        "asset_results": [],
        "duplicate_source_ids": [],
        "creator_overuse": {},
    }
    credits_by_name = {
        Path(str(item.get("filename", ""))).name: item
        for item in credits
        if item.get("filename")
    }
    source_ids: dict[str, str] = {}
    creators: Counter[str] = Counter()

    for scene in timeline_scenes:
        scene_no = int(scene.get("scene_no", 0))
        for shot_no, shot in enumerate(scene.get("shots", []), 1):
            asset_name = Path(str(shot.get("asset", ""))).name
            credit = credits_by_name.get(asset_name)
            if not credit or credit.get("type") != "Pixabay stock video":
                continue

            result["checked_pixabay_videos"] += 1
            notes = str(credit.get("notes", ""))
            tag_match = re.search(r"Pixabay API tags:\s*(.*?)\s*\. Selected rendition:", notes, re.I)
            tags_text = tag_match.group(1) if tag_match else ""
            query = str(shot.get("search_query", ""))
            query_subject = _tokens(query) & SUBJECT_TERMS
            tag_subject = _tokens(tags_text) & SUBJECT_TERMS
            # Accept a small set of close equivalents (e.g. microchip for chip,
            # integrated-circuit for circuit) without accepting generic factory B-roll.
            aliases = {
                "microchip": "chip", "integrated": "circuit", "circuitry": "circuit",
                "motherboard": "pcb", "hbm4e": "hbm", "hbm4": "hbm",
            }
            query_canonical = {aliases.get(token, token) for token in query_subject}
            tag_canonical = {aliases.get(token, token) for token in tag_subject}
            # Semiconductor contributors frequently describe related chip visuals
            # as CPU, processor, circuit or PCB rather than HBM/DRAM. Accept
            # those subject equivalents, but never generic factory/welder tags.
            semiconductor_visual_terms = {
                "chip", "processor", "cpu", "semiconductor", "silicon", "circuit",
                "pcb", "transistor", "die", "accelerator", "memory", "dram",
                "wafer", "packaging", "package",
            }
            matched = sorted(tag_canonical & semiconductor_visual_terms)
            errors = []
            if not tags_text:
                errors.append("provider tags missing; semantic relevance cannot be verified")
            elif query_subject and not matched:
                errors.append(
                    "provider tags do not identify semiconductor/memory subject matter "
                    f"(query terms={sorted(query_subject)}, provider terms={sorted(tag_subject)})"
                )

            source_url = str(credit.get("source_url", ""))
            video_id = _asset_id(source_url)
            if video_id:
                if video_id in source_ids:
                    result["duplicate_source_ids"].append({
                        "source_id": video_id,
                        "first_asset": source_ids[video_id],
                        "reused_asset": asset_name,
                    })
                    errors.append(f"Pixabay video source ID {video_id} is reused")
                else:
                    source_ids[video_id] = asset_name
            else:
                errors.append("Pixabay video source ID is missing or unrecognized")

            creator = str(credit.get("creator", "")).strip().lower()
            if creator:
                creators[creator] += 1
            else:
                errors.append("Pixabay creator attribution is missing")

            result["asset_results"].append({
                "scene_no": scene_no,
                "shot_no": shot_no,
                "asset": asset_name,
                "creator": creator,
                "source_id": video_id,
                "matched_subject_terms": matched,
                "passed": not errors,
                "errors": errors,
            })
            for error in errors:
                result["errors"].append(f"Scene {scene_no}, shot {shot_no} ({asset_name}): {error}.")

    overused = {
        creator: count for creator, count in creators.items()
        if count > max_assets_per_creator
    }
    result["creator_overuse"] = overused
    for creator, count in overused.items():
        result["errors"].append(
            f"Creator '{creator}' supplies {count} selected clips; maximum is {max_assets_per_creator}."
        )

    result["passed"] = not result["errors"]
    return result


def write_visual_semantic_report(report: dict[str, Any], destination: str | Path) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
