"""Semantic and source-diversity gates for delivered visual assets.

HBM stories require explicit memory-family evidence in provider tags. Generic
processor, PCB, factory or electronics footage is not treated as HBM footage.
For still images, the descriptive item-page URL is cross-checked as a second
independent signal because stock tags can be noisy or contradictory.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

PIXABAY_VIDEO_ID = re.compile(r"/videos/id-(\d+)")
PIXABAY_IMAGE_ID = re.compile(r"/photos/[^?#]*?-(\d+)(?:/|$)")
TOKEN = re.compile(r"[a-z0-9]+")
HBM_MEMORY_TERMS = {"hbm", "hbm4", "hbm4e", "dram", "memory"}
HBM_SPECIFIC_TERMS = {"hbm", "hbm4", "hbm4e", "dram", "stacked", "high", "bandwidth"}
HBM_BAD_IMAGE_SLUG_TERMS = {
    "gift", "gifts", "present", "presents", "christmas", "holiday", "ornament",
    "celebration", "wedding", "cake", "food", "fruit", "flower", "flowers",
    "telescope", "observatory", "astronomy", "spacesuit", "galaxy", "nebula",
    "gyroscope", "gimbal", "rotor", "aircraft", "car", "vehicle", "portrait",
}
SEMICONDUCTOR_TERMS = {
    "chip", "microchip", "processor", "cpu", "semiconductor", "silicon",
    "circuit", "circuitry", "pcb", "transistor", "die", "accelerator",
    "memory", "dram", "wafer", "package", "packaging", "ram", "dimm", "hbm",
}
GENERIC_VISUAL_STOP_TERMS = {
    "video", "footage", "science", "shot", "view", "wide", "close", "camera",
    "documentary", "cinematic", "scene", "visual", "image", "photo", "the",
    "and", "with", "from", "into", "over", "under", "for", "near", "show",
}

# Canonicalize common stock-provider synonyms before the final relevance gate.
# Each match is a distinct concept, so "turnstile" can match "badge reader"
# and "coding" can match "source code" without broad groups counting one idea twice.
SEMANTIC_CONCEPT_ALIASES = {
    "servers": "server", "racks": "rack",
    "cloud": "network", "infrastructure": "network", "ethernet": "network",
    "cable": "network", "wiring": "network", "lan": "network",
    "rj45": "network", "connector": "network", "patch": "network", "switch": "network",
    "employee": "person", "staff": "person", "worker": "person",
    "analyst": "person", "programmer": "person", "developer": "person",
    "guard": "person", "officer": "person",
    "badge": "credential", "keycard": "credential", "card": "credential",
    "reader": "credential", "turnstile": "credential", "access": "credential",
    "entry": "credential", "credential": "credential", "authentication": "credential",
    "login": "credential", "multifactor": "credential",
    "computer": "computing_device", "pc": "computing_device",
    "desktop": "computing_device", "workstation": "computing_device",
    "terminal": "computing_device", "monitor": "computing_device",
    "screen": "computing_device", "screens": "computing_device", "keyboard": "computing_device", "laptop": "computing_device",
    "coding": "code", "programming": "code", "script": "code", "source": "code",
    "secure": "security", "cyber": "cybersecurity", "monitoring": "monitoring",
    "breach": "incident", "intrusion": "incident",
    "forensics": "investigation", "logs": "investigation",
}

SERVER_ROOM_QUERY_TERMS = {
    "server", "servers", "rack", "racks", "datacenter", "data", "center",
}
SERVER_ROOM_CONTRADICTORY_TAGS = {
    "tower", "towers", "antenna", "antennas", "broadcasting", "radio",
    "transmission", "telecommunication", "telecommunications", "cityscape",
    "skyline", "urban", "city", "cellular",
}


def _canonical_semantic_concepts(value: str) -> set[str]:
    terms = _tokens(value) - GENERIC_VISUAL_STOP_TERMS
    return {SEMANTIC_CONCEPT_ALIASES.get(term, term) for term in terms}


def _matched_semantic_groups(query: str, tags: str) -> list[str]:
    return sorted(
        _canonical_semantic_concepts(query)
        & _canonical_semantic_concepts(tags)
    )


def pixabay_query_tags_contradict(query: str, tags: str) -> bool:
    """Reject generic cloud/bridge results for a physical server-room search.

    Broad tags such as "cloud", "infrastructure" or "data transmission" are not
    enough to establish that a clip depicts a data centre. Require explicit
    server hardware evidence first; then tolerate broad networking vocabulary
    while continuing to reject unmistakable towers, antennas and city scenes.
    """
    query_terms = _tokens(query)
    tag_terms = _tokens(tags)
    normalized_query = " ".join(re.findall(r"[a-z0-9]+", str(query).lower()))
    # Do not confuse a "server network" or "network security" search with
    # footage of a physical server room. This strict source-tag requirement is
    # only for explicit physical data-centre/rack searches.
    server_room_intent = bool(
        re.search(r"\bserver (?:room|rooms|rack|racks|aisle|aisles)\b", normalized_query)
        or re.search(r"\bdata cent(?:er|re)\b", normalized_query)
        or re.search(r"\bdatacent(?:er|re)\b", normalized_query)
    )
    if not server_room_intent:
        return False

    has_server = bool(tag_terms & {"server", "servers"})
    has_rack = bool(tag_terms & {"rack", "racks"})
    has_data_centre = (
        "datacenter" in tag_terms
        or {"data", "center"}.issubset(tag_terms)
    )
    # A bridge tagged "cloud" and "infrastructure" must never pass as a
    # server room. The physical subject must be explicit in provider metadata.
    if not (has_server and (has_rack or has_data_centre)):
        return True

    hard_contradictions = {
        "tower", "towers", "antenna", "antennas", "broadcasting", "radio",
        "cityscape", "skyline", "urban", "city", "cellular",
    }
    return bool((tag_terms & hard_contradictions) - query_terms)


def _tokens(value: str) -> set[str]:
    return set(TOKEN.findall(value.lower()))


def _slug_tokens(source_url: str) -> set[str]:
    parts = [part for part in urlparse(source_url).path.split("/") if part]
    slug = parts[1] if len(parts) >= 2 and parts[0] in {"photos", "videos"} else (parts[-1] if parts else "")
    slug = unquote(slug).lower()
    slug = re.sub(r"-?\d+$", "", slug)
    return _tokens(slug.replace("-", " "))


def pixabay_asset_metadata_contradicts(
    query: str, tags: str, source_url: str = "", *, kind: str = "video"
) -> bool:
    """Reject stock assets whose metadata exposes an obvious production mismatch.

    Green-screen/chroma-key clips are not finished documentary footage. For
    cybersecurity response searches, smart-home/residential stills are not
    acceptable substitutes for an enterprise security operations scene.
    """
    query_terms = _tokens(query)
    normalized_tags = re.sub(r"[_-]+", " ", str(tags).lower())
    asks_for_keying = bool(re.search(r"\b(?:green\s+screen|chroma\s+key|chromakey)\b", query.lower()))
    if kind == "video" and not asks_for_keying and re.search(
        r"\b(?:green\s+screen|chroma\s+key|chromakey)\b", normalized_tags
    ):
        return True

    security_intent = bool(query_terms.intersection({
        "cybersecurity", "cyber", "incident", "forensics", "monitoring",
        "response", "network", "security", "soc",
    }))
    explicit_residential_intent = bool(query_terms.intersection({
        "home", "house", "residential", "smart",
    }))
    if kind == "image" and security_intent and not explicit_residential_intent:
        slug_terms = _slug_tokens(source_url)
        tag_terms = _tokens(tags)
        residential_terms = {
            "home", "house", "residential", "smart", "smart-home",
            "home-security", "door-lock", "smart-lock", "keyless",
        }
        if slug_terms.intersection(residential_terms) or tag_terms.intersection(residential_terms):
            return True
    return False


def pixabay_semiconductor_context_candidate_allowed(
    query: str, tags: str, source_url: str = ""
) -> bool:
    """Allow clearly labelled semiconductor assembly/manufacturing B-roll.

    Exact HBM imagery still has to pass pixabay_hbm_candidate_allowed.
    Contextual clips require at least two semiconductor subjects plus a
    manufacturing, packaging, or hardware-assembly process. Generic
    electronics without process evidence remain rejected.
    """
    query_terms = _tokens(query)
    tag_terms = _tokens(tags)
    title_terms = _slug_tokens(source_url) if source_url else set()
    if title_terms.intersection(HBM_BAD_IMAGE_SLUG_TERMS):
        return False
    semantic_subject_terms = tag_terms.intersection(SEMICONDUCTOR_TERMS)
    manufacturing_terms = {
        "wafer", "cleanroom", "fabrication", "manufacturing", "assembly",
        "production", "packaging", "inspection", "processing", "installation",
        "building",
    }
    matched_process_terms = tag_terms.intersection(manufacturing_terms)
    # Storyboard context can describe the subject rather than repeat provider
    # process vocabulary. Require semiconductor terms in the brief and a
    # genuine assembly/manufacturing process in provider tags.
    query_is_contextual = bool(query_terms.intersection(SEMICONDUCTOR_TERMS))
    return (
        query_is_contextual
        and len(semantic_subject_terms) >= 2
        and bool(matched_process_terms)
    )


def pixabay_hbm_candidate_allowed(
    query: str,
    tags: str,
    source_url: str,
    *,
    kind: str,
    hbm_topic: bool,
) -> bool:
    """Fail closed on HBM stock assets without memory-specific provider evidence."""
    if not hbm_topic:
        return True

    tag_terms = _tokens(tags)
    matched_memory_terms = tag_terms.intersection(HBM_MEMORY_TERMS)
    if kind == "video":
        # Video item URLs expose only a numeric ID, so require multiple explicit
        # memory-family tags and at least one high-bandwidth/DRAM-specific term.
        return (
            len(matched_memory_terms) >= 2
            and bool(tag_terms.intersection(HBM_SPECIFIC_TERMS))
        )

    if kind == "image":
        title_terms = _slug_tokens(source_url)
        # Still images need both provider memory tags and a descriptive title
        # that explicitly identifies stacked memory or DRAM/HBM. Plain RAM
        # modules and generic chip macros are not treated as HBM visuals.
        if title_terms.intersection(HBM_BAD_IMAGE_SLUG_TERMS):
            return False
        return (
            len(matched_memory_terms) >= 2
            and bool(title_terms.intersection(HBM_SPECIFIC_TERMS))
        )
    return True


def commons_hbm_metadata_allowed(query: str, metadata: str) -> bool:
    """Require item-page evidence for HBM-specific Commons images.

    Generic SIMM/DDR2/RAM cards are not evidence of HBM4E. Accept only source
    metadata that explicitly identifies HBM/HBM4/HBM4E, High Bandwidth Memory,
    or stacked DRAM.
    """
    query_terms = _tokens(query)
    if not query_terms.intersection({"hbm", "hbm4", "hbm4e", "dram", "stacked", "bandwidth"}):
        return True
    metadata_terms = _tokens(metadata)
    explicit_hbm = bool(metadata_terms.intersection({"hbm", "hbm4", "hbm4e"}))
    high_bandwidth = {"high", "bandwidth"}.issubset(metadata_terms)
    stacked_dram = {"stacked", "dram"}.issubset(metadata_terms)
    return explicit_hbm or high_bandwidth or stacked_dram


def _asset_id(source_url: str, kind: str) -> str | None:
    path = urlparse(source_url).path
    match = PIXABAY_VIDEO_ID.search(path) if kind == "video" else PIXABAY_IMAGE_ID.search(path)
    return match.group(1) if match else None


def validate_visual_semantic_delivery(
    timeline_scenes: list[dict[str, Any]],
    credits: list[dict[str, Any]],
    *,
    topic: str = "",
    max_assets_per_creator: int = 2,
) -> dict[str, Any]:
    """Reject irrelevant stock, repeated provider IDs and contributor overuse."""
    result: dict[str, Any] = {
        "passed": False,
        "topic": topic,
        "checked_pixabay_videos": 0,
        "checked_pixabay_images": 0,
        "checked_pixabay_assets": 0,
        "checked_commons_images": 0,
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
    topic_tokens = _tokens(topic)
    hbm_topic = bool(topic_tokens.intersection({"hbm", "hbm4", "hbm4e", "dram", "memory"}))

    for scene in timeline_scenes:
        scene_no = int(scene.get("scene_no", 0))
        for shot_no, shot in enumerate(scene.get("shots", []), 1):
            asset_name = Path(str(shot.get("asset", ""))).name
            credit = credits_by_name.get(asset_name)
            if not credit:
                continue

            if credit.get("type") == "Wikimedia Commons image":
                result["checked_commons_images"] += 1
                if hbm_topic:
                    query = str(shot.get("search_query", ""))
                    metadata = " ".join([
                        str(credit.get("source_url", "")),
                        str(credit.get("notes", "")),
                    ])
                    passed = commons_hbm_metadata_allowed(query, metadata)
                    asset_errors = [] if passed else [
                        "Wikimedia Commons item metadata does not identify HBM, High Bandwidth Memory, or stacked DRAM; generic legacy RAM imagery is not accepted for an HBM story"
                    ]
                    result["asset_results"].append({
                        "scene_no": scene_no,
                        "shot_no": shot_no,
                        "asset": asset_name,
                        "asset_kind": "commons_image",
                        "creator": str(credit.get("creator", "")).strip().lower(),
                        "source_id": str(credit.get("source_url", "")),
                        "passed": passed,
                        "errors": asset_errors,
                    })
                    for error in asset_errors:
                        result["errors"].append(f"Scene {scene_no}, shot {shot_no} ({asset_name}): {error}.")
                continue

            if credit.get("type") not in {"Pixabay stock video", "Pixabay stock image"}:
                continue

            asset_kind = "video" if credit.get("type") == "Pixabay stock video" else "image"
            result["checked_pixabay_assets"] += 1
            if asset_kind == "video":
                result["checked_pixabay_videos"] += 1
            else:
                result["checked_pixabay_images"] += 1

            notes = str(credit.get("notes", ""))
            tag_match = re.search(r"Pixabay API tags:\s*(.*?)\s*\. (?:Selected rendition|Image dimensions):", notes, re.I)
            tags_text = tag_match.group(1) if tag_match else ""
            query = str(shot.get("search_query", ""))
            query_terms = _tokens(query)
            tag_terms = _tokens(tags_text)
            matched = sorted((query_terms - GENERIC_VISUAL_STOP_TERMS) & tag_terms)
            matched_groups = _matched_semantic_groups(query, tags_text)
            errors = []
            if pixabay_asset_metadata_contradicts(
                query, tags_text, str(credit.get("source_url", "")), kind=asset_kind
            ):
                errors.append(
                    "provider metadata identifies green-screen/chroma-key footage or an unrelated residential image"
                )
            if pixabay_query_tags_contradict(query, tags_text):
                contradictions = sorted(_tokens(tags_text) & SERVER_ROOM_CONTRADICTORY_TAGS)
                errors.append(
                    "Pixabay tags contradict the requested server-room/data-centre subject "
                    f"(contradictory tags={contradictions})"
                )

            if not tags_text:
                errors.append("provider tags missing; semantic relevance cannot be verified")
            elif hbm_topic and (
                not pixabay_semiconductor_context_candidate_allowed(query, tags_text, str(credit.get('source_url', '')))
                if shot.get("visual_role") == "contextual_semiconductor_broll"
                else not pixabay_hbm_candidate_allowed(
                    query, tags_text, str(credit.get("source_url", "")),
                    kind=asset_kind, hbm_topic=True,
                )
            ):
                if shot.get("visual_role") == "contextual_semiconductor_broll":
                    errors.append(
                        "Contextual semiconductor B-roll lacks two semiconductor subject tags and a manufacturing/wafer-process tag"
                    )
                elif asset_kind == "image" and _slug_tokens(str(credit.get("source_url", ""))).intersection(HBM_BAD_IMAGE_SLUG_TERMS):
                    errors.append("Pixabay image title contradicts the HBM story subject")
                elif asset_kind == "image":
                    errors.append(
                        "Pixabay still lacks memory-specific evidence in both provider tags and item-page title"
                    )
                else:
                    errors.append(
                        "Pixabay video lacks explicit HBM/DRAM/memory/RAM/DIMM tags; "
                        "generic processor/PCB footage is not accepted for this story"
                    )
            elif not hbm_topic and len(matched_groups) < 2:
                errors.append(
                    "provider tags do not sufficiently match this scene's search intent "
                    f"(matched semantic concepts={matched_groups}; at least two are required)"
                )
            # The contextual route already validates two semiconductor subject
            # tags plus a real manufacturing/assembly process. Do not then
            # require generic provider tags to repeat two exact words from the
            # query: legitimate CPU-socket/package footage uses different
            # vocabulary (e.g. "processor", "microchip", "installation").
            source_url = str(credit.get("source_url", ""))
            source_id = _asset_id(source_url, asset_kind)
            source_key = f"{asset_kind}:{source_id}" if source_id else ""
            if source_id:
                if source_key in source_ids:
                    result["duplicate_source_ids"].append({
                        "source_id": source_id,
                        "asset_kind": asset_kind,
                        "first_asset": source_ids[source_key],
                        "reused_asset": asset_name,
                    })
                    errors.append(f"Pixabay {asset_kind} source ID {source_id} is reused")
                else:
                    source_ids[source_key] = asset_name
            else:
                errors.append(f"Pixabay {asset_kind} source ID is missing or unrecognized")

            creator = str(credit.get("creator", "")).strip().lower()
            if creator:
                creators[creator] += 1
            else:
                errors.append("Pixabay creator attribution is missing")

            result["asset_results"].append({
                "scene_no": scene_no,
                "shot_no": shot_no,
                "asset": asset_name,
                "asset_kind": asset_kind,
                "creator": creator,
                "source_id": source_id,
                "matched_subject_terms": matched,
                "matched_semantic_groups": matched_groups,
                "matched_memory_terms": sorted(tag_terms & HBM_MEMORY_TERMS),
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
            f"Creator '{creator}' supplies {count} selected clips/images; maximum is {max_assets_per_creator}."
        )

    result["passed"] = not result["errors"]
    return result


def write_visual_semantic_report(report: dict[str, Any], destination: str | Path) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
