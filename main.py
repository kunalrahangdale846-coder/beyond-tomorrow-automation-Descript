"""Research-backed science-short script and storyboard generator for Beyond Tomorrow."""
from __future__ import annotations

import json
import os
import random
import re
import sys
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from google import genai
from google.genai import errors, types

from topic_selector import (
    build_fallback_candidates,
    build_selection_decision,
    fetch_recent_headlines,
    load_topic_history,
    record_topic_history,
    score_topic_candidates,
)

OUT = Path("output")
REQUESTED_TOPIC = os.environ.get("VIDEO_TOPIC", "").strip()
API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
SCRIPT_MODELS = [
    os.environ.get("SCRIPT_MODEL", "").strip(),
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
]
SCRIPT_MODELS = list(dict.fromkeys(model for model in SCRIPT_MODELS if model))


def is_gemini_quota_or_rate_limit_error(error: Exception) -> bool:
    """Detect project/model throttles that make more Gemini model attempts wasteful."""
    code = getattr(error, "code", None)
    detail = str(error).lower()
    return code == 429 or any(term in detail for term in (
        "resource_exhausted", "quota exceeded", "daily quota", "daily limit",
        "requests per day", "rate limit", "too many requests",
        "used up your daily free allocation", "check your plan and billing",
    ))
def is_gemini_timeout_error(error: Exception) -> bool:
    """Recognize request deadlines so later models are not tried after a stalled call."""
    code = getattr(error, "code", None)
    detail = str(error).lower()
    return code == 504 or any(term in detail for term in (
        "timed out", "timeout", "deadline exceeded", "deadline has expired",
        "request deadline", "read operation timed out", "connection timed out",
    ))


def is_gemini_authentication_error(error: Exception) -> bool:
    """Recognize invalid credentials/permissions that model switching cannot repair."""
    code = getattr(error, "code", None)
    detail = str(error).lower().replace("_", " ").replace("-", " ")
    return code in (401, 403) or any(term in detail for term in (
        "api key not valid", "invalid api key", "unauthorized",
        "permission denied", "authentication failed", "forbidden",
    ))


MIN_WORDS, MAX_WORDS = 125, 155


def make_genai_client() -> genai.Client:
    """Use a hard HTTP deadline so a stalled Gemini request cannot stall Actions."""
    return genai.Client(api_key=API_KEY, http_options=types.HttpOptions(timeout=35_000))


TOPIC_HISTORY_FILE = Path(
    os.environ.get("TOPIC_HISTORY_FILE", ".cache/topic_history.json")
)


def discover_trending_topic(
    client: genai.Client | None,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Select a fresh, evidence-backed topic from multiple independent science feeds."""
    headlines = fetch_recent_headlines()
    history = load_topic_history(TOPIC_HISTORY_FILE)
    candidates: list[dict[str, Any]] = []
    selection_method = "deterministic multi-feed RSS clustering"

    if client is not None:
        compact_headlines = [
            {
                "id": item["id"],
                "title": item["title"],
                "publisher": item["publisher"],
                "published": item["published"],
                "science_feed": item["feed"],
            }
            for item in headlines[:48]
        ]
        prompt = (
            "You are a science-news editor choosing candidate stories for an accurate 60-second "
            "documentary. The records below are Google News RSS discovery signals, not scientific "
            "proof and not search-volume statistics.\n"
            "Return JSON only in this schema: "
            '{"candidates":[{"topic":"specific, neutral topic","reason":"one sentence",'
            '"headline_ids":[0,3,8]}]}.\n'
            "Return up to five candidates. Each candidate MUST cite at least two different "
            "headline IDs from at least two different publishers, both from recognised science "
            "or mainstream news sources. Use only IDs present below. "
            "The topic must be directly grounded in those headlines and name at least two "
            "concrete event/discovery details beyond shared organisation, mission, place or "
            "instrument names. Avoid generic umbrella topics such as 'research on the ISS'. "
            "Make every cited headline directly relevant to those specific details. It must be "
            "suitable for a general-audience science documentary. Avoid celebrity, politics, "
            "product promotion, unverified health advice, predictions presented as results, and "
            "sensational claims. Prefer a substantive discovery or development with a clear "
            "scientific question. Do not invent facts, metrics, or supporting headlines.\n\n"
            + json.dumps(compact_headlines, ensure_ascii=False, indent=2)
        )
        for model in SCRIPT_MODELS[:2]:
            try:
                result = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config={"response_mime_type": "application/json"},
                )
                payload = json.loads(result.text or "{}")
                proposed = payload.get("candidates", [])
                if isinstance(proposed, list):
                    candidates = [item for item in proposed if isinstance(item, dict)]
                if candidates:
                    selection_method = f"Gemini-assisted clustering and evidence scoring ({model})"
                    print(
                        f"Topic editor proposed {len(candidates)} candidates using {model}.",
                        flush=True,
                    )
                    break
            except Exception as exc:
                print(
                    f"Trend-topic clustering unavailable with {model}: "
                    f"{type(exc).__name__}: {str(exc)[:240]}",
                    flush=True,
                )
                quota_error = is_gemini_quota_or_rate_limit_error(exc)
                timeout_error = is_gemini_timeout_error(exc)
                authentication_error = is_gemini_authentication_error(exc)
                if quota_error or timeout_error or authentication_error:
                    if quota_error:
                        reason = "quota/rate limit"
                    elif timeout_error:
                        reason = "request timeout"
                    else:
                        reason = "authentication/permission failure"
                    print(
                        f"Gemini {reason} detected; stopping further Gemini topic calls and "
                        "continuing with deterministic multi-publisher topic selection.",
                        flush=True,
                    )
                    break

    ranked = score_topic_candidates(candidates, headlines, history)
    if not ranked:
        fallback_candidates = build_fallback_candidates(headlines)
        ranked = score_topic_candidates(fallback_candidates, headlines, history)
        selection_method = "deterministic headline clustering and evidence scoring"
    if not ranked:
        raise RuntimeError(
            "No recent science topic met the selection rules: at least two independent "
            "publishers, both recognised science/mainstream sources, at least two headlines "
            "each directly matching the topic, current coverage, and no near-duplicate topic "
            "in the last 21 days. Enter a topic manually or retry later."
        )

    selected = ranked[0]
    decision = build_selection_decision(selected, method=selection_method)
    decision["alternatives"] = [
        {
            "topic": item["topic"],
            "trend_score": item["score"],
            "publisher_count": item["publisher_count"],
            "headline_count": item["headline_count"],
        }
        for item in ranked[1:4]
    ]
    topic = str(decision["topic"])
    print(
        "AUTO TOPIC SELECTED: "
        f"{topic} | score={decision['trend_score']:.3f} | "
        f"publishers={decision['publisher_count']} | "
        f"headlines={decision['headline_count']} | "
        f"mean age={decision['mean_headline_age_hours']:.1f}h",
        flush=True,
    )
    print(f"Selection basis: {decision['reason']}", flush=True)
    return topic, headlines, decision




def load_upstream_topic_selection(topic: str, report_path: str | Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Load and validate the exact evidence package emitted by the parent workflow."""
    path = Path(report_path)
    if not path.is_file():
        raise RuntimeError(
            f"Topic evidence handoff is missing: {path}. "
            "The unified workflow must download the selector artifact before script generation."
        )
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or str(report.get("selected_topic", "")).strip() != topic:
        raise RuntimeError("The downloaded topic-evidence artifact does not match the requested video topic.")
    decision = report.get("decision")
    if not isinstance(decision, dict):
        raise RuntimeError("The downloaded topic-evidence artifact has no validated selection decision.")
    supporting = decision.get("supporting_headlines")
    if not isinstance(supporting, list):
        raise RuntimeError("The downloaded topic-evidence artifact has no supporting-headline list.")
    valid = [
        item for item in supporting
        if isinstance(item, dict)
        and str(item.get("title", "")).strip()
        and str(item.get("url", "")).startswith("https://")
        and str(item.get("publisher", "")).strip()
    ]
    publishers = {str(item["publisher"]).strip().lower() for item in valid}
    if len(valid) < 2 or len(publishers) < 2:
        raise RuntimeError(
            "The selected-topic handoff must contain at least two linked headlines "
            "from two independent publishers."
        )
    return decision, valid


def is_iss_spacewalk_thermal_topic(topic: str) -> bool:
    """Recognize both detailed thermal-repair headlines and broader ISS spacewalk labels."""
    value = re.sub(r"[^a-z0-9]+", " ", str(topic).lower()).strip()
    is_spacewalk = "spacewalk" in value or re.search(r"\beva\b", value) is not None
    is_station = (
        "iss" in value
        or "international space station" in value
        or "space station" in value
    )
    is_repair_context = any(term in value for term in (
        "thermal", "pump", "cooling", "repair", "repairs", "maintenance"
    ))
    return bool(is_spacewalk and (is_station or is_repair_context))


def _build_iss_spacewalk_thermal_fallback(topic: str) -> dict[str, Any]:
    """NASA-sourced storyboard for the Dec. 24, 2026 ISS external cooling-loop repair EVA."""
    sources = [
        {
            "title": "NASA — Astronauts Complete First Spacewalk for Thermal Repairs",
            "year": "2026",
            "authors": "Mark A. Garcia / NASA",
            "type": "NASA primary-source mission report",
            "url": "https://www.nasa.gov/blogs/spacestation/2026/12/24/astronauts-complete-first-spacewalk-for-thermal-repairs/",
            "abstract": (
                "NASA reports that Anil Menon and Joshua Kutryk completed a 6-hour-20-minute spacewalk. "
                "They removed two of four quick-disconnect fluid lines from a failed pump module, encountered "
                "a stuck spool-positioning device, disconnected three of five electrical connectors, loosened "
                "bolts on the failed and spare pump modules, and moved an adjustable grapple bar. The spare "
                "pump was not installed during this EVA."
            ),
        },
        {
            "title": "NASA — Spacewalkers Exit Station to Replace Faulty Pump with Spare",
            "year": "2026",
            "authors": "Mark A. Garcia / NASA",
            "type": "NASA primary-source mission report",
            "url": "https://www.nasa.gov/blogs/spacestation/2026/12/24/spacewalkers-exit-station-to-replace-faulty-pump-with-spare/",
            "abstract": (
                "NASA states the EVA began at 7:22 a.m. EST. Anil Menon wore the red-striped suit and "
                "Joshua Kutryk the unmarked suit. The task concerned a failed pump module on an external "
                "cooling loop that circulates ammonia to cool station systems."
            ),
        },
        {
            "title": "NASA — Spacewalkers Prepare to Fix Thermal Issue, Replace Pump Module",
            "year": "2026",
            "authors": "Mark A. Garcia / NASA",
            "type": "NASA primary-source mission report",
            "url": "https://www.nasa.gov/blogs/spacestation/2026/12/24/spacewalkers-prepare-to-fix-thermal-issue-replace-pump-module/",
            "abstract": (
                "NASA explains that one of the station's two external cooling loops shut down on Dec. 21. "
                "The failed loop circulates ammonia to help regulate temperatures. The planned repair involved "
                "disconnecting fluid lines and electrical cables before a later pump replacement."
            ),
        },
        {
            "title": "NASA — NASA Updates Spacewalk Dates to Replace Space Station Pump Module",
            "year": "2026",
            "authors": "Joshua A. Finch / NASA",
            "type": "NASA primary-source mission update",
            "url": "https://www.nasa.gov/blogs/general-blog/2026/12/24/nasa-updates-spacewalk-dates-to-replace-space-station-pump-module/",
            "abstract": (
                "NASA's Dec. 24 update says the second spacewalk was being re-planned after the stuck "
                "alignment device prevented removal of the remaining quick-disconnect lines. NASA stated "
                "the crew and station remained in a stable configuration with the other cooling loop operating."
            ),
        },
        {
            "title": "NASA — Spacewalk 103 no earlier than Dec. 27 after pump-module repair planning update",
            "year": "2026",
            "authors": "NASA International Space Station Blog",
            "type": "NASA primary-source mission status update",
            "url": "https://www.nasa.gov/blogs/spacestation/2026/12/",
            "abstract": (
                "NASA's Dec. 24 evening station-blog update states that coverage of the second spacewalk "
                "will continue no earlier than Sunday, Dec. 27, and identifies the next excursion as U.S. "
                "spacewalk 103. This is a planning window, not confirmation that the repair has been completed."
            ),
        },
    ]
    narrations = [
        "On Christmas Eve, two astronauts worked outside the International Space Station on a repair vital to its cooling system.",
        "NASA astronaut Anil Menon and Canadian astronaut Joshua Kutryk spent six hours and twenty minutes in the vacuum of space.",
        "Their target was a failed pump module in an external loop that circulates ammonia to carry heat away from station systems.",
        "They removed two of four fluid-line connections, but a stubborn positioning clamp blocked the next step, leaving another line attached.",
        "The crew switched tasks, disconnected three electrical connectors, loosened bolts on both pump modules, and moved an adjustable grapple bar.",
        "Engineers will study the astronauts’ photos and plan another attempt; the spare pump has not been installed yet.",
        "NASA says the next spacewalk is no earlier than December twenty-seventh. The station's other cooling loop remains operating, but the pump swap is unfinished.",
    ]
    captions = [
        "A REPAIR IN ORBIT", "TWO ASTRONAUTS OUTSIDE", "THE COOLING LOOP",
        "A STUCK CONNECTOR", "PLAN B IN SPACE", "THE REPAIR IS NOT DONE",
        "THE NEXT SPACEWALK",
    ]
    deliveries = ["urgent", "wonder", "explanatory", "urgent", "emphatic", "reflective", "warm"]
    visual_directions = [
        "Open with a dramatic, authentic exterior view of the ISS and an astronaut working above Earth's horizon.",
        "Introduce Menon and Kutryk using NASA crew and EVA imagery; clearly distinguish training portraits from actual EVA footage.",
        "Show the external ammonia cooling loop and pump module on the station truss with a restrained technical cutaway.",
        "Show the real pump-module quick-disconnect hardware and the stuck spool-positioning clamp; use an explicitly illustrative close-up if no archival match exists.",
        "Show the electrical connectors, pump fasteners and adjustable grapple bar as a sequence of real EVA hardware details.",
        "Cut to NASA flight controllers and engineering teams reviewing spacewalk photos and procedures on the ground.",
        "Pull back to the ISS above Earth and finish on a real spacewalk image, making clear the pump swap still needs follow-up work.",
    ]
    shot_queries = [
        ["Anil Menon ISS spacewalk handrail Earth horizon NASA", "International Space Station astronaut EVA truss exterior"],
        ["Anil Menon Joshua Kutryk NASA spacesuit portraits", "NASA Quest airlock astronauts preparing EVA tools"],
        ["ISS external ammonia cooling loop pump module truss", "International Space Station radiator cooling system hardware"],
        ["ISS pump module ammonia quick disconnect fluid lines", "NASA space station spool positioning device connector close up"],
        ["ISS pump module electrical connectors bolts grapple bar", "NASA astronaut EVA maintenance tools station truss"],
        ["NASA Johnson Space Center mission control flight controllers", "NASA engineers reviewing ISS spacewalk photos thermal repair"],
        ["International Space Station astronaut spacewalk blue Earth NASA", "ISS solar arrays truss astronaut EVA wide view"],
    ]
    scenes: list[dict[str, Any]] = []
    for index, narration in enumerate(narrations):
        shots = []
        for shot_index, query in enumerate(shot_queries[index]):
            shots.append({
                "search_query": query,
                "visual_prompt": (
                    f"Authentic NASA documentary visual of {query}; "
                    f"{'wide establishing shot with Earth and the station clearly visible' if shot_index == 0 else 'distinct close-up or process detail with a clear focal subject'}. "
                    "Portrait 9:16 composition, rich but natural orbital lighting, crisp hardware detail, "
                    "slow cinematic camera movement, no text, labels, logos or watermarks. "
                    "Do not portray a training photograph or illustrative cutaway as footage from the Dec. 24 EVA."
                ),
            })
        source = sources[min(index, len(sources) - 1)]
        scenes.append({
            "narration": narration,
            "delivery": deliveries[index],
            "caption": captions[index],
            "visual_direction": visual_directions[index],
            "fact_note": (
                f"{source['abstract']} Source: {source['url']} "
                "This fallback uses NASA mission reporting because Gemini Google Search grounding "
                "was over quota; no claim is added beyond the linked NASA reports."
            ),
            "shots": shots,
        })
    data = {
        "title": "ISS Spacewalk Hit a Stuck Connector — Here's What Happened",
        "hook": "A six-hour repair in orbit hit one stubborn connector.",
        "description": (
            "NASA astronauts Anil Menon and Joshua Kutryk worked outside the International Space Station "
            "to prepare a failed ammonia cooling-loop pump for replacement. A stuck connector changed the "
            "plan, so the crew completed other work while engineers prepare the next spacewalk."
        ),
        "tags": [
            "NASA", "ISS", "spacewalk", "EVA", "Anil Menon", "Joshua Kutryk",
            "space station repair", "cooling loop", "ammonia pump", "space science",
        ],
        "scenes": scenes,
        "generation_model": "NASA-source-specific ISS spacewalk editorial fallback",
        "research_sources": [{key: value for key, value in item.items() if key != "abstract"} for item in sources],
    }
    count = validate_script(data)
    data["narration_word_count"] = count
    print(
        f"NASA ISS spacewalk fallback validated: {count} words, "
        f"{len(sources)} NASA primary sources, 14 scene-specific visual searches.",
        flush=True,
    )
    return data


def research_with_google_search(client: genai.Client, topic: str) -> dict[str, Any]:
    """Build a current, source-linked research brief using Gemini's Google Search grounding."""
    prompt = (
        "Prepare a fact-checked research brief for a short public science documentary about: "
        + topic
        + ". Search the web and prioritize primary/authoritative sources: mission agencies "
        "(NASA, ESA, NOAA), peer-reviewed papers, universities, and official observatories. "
        "Cross-check the current mission status, dates, numerical claims, and scientific mechanism. "
        "Clearly distinguish measured results from forecasts, interpretations, and artist concepts. "
        "Do not treat a news headline as proof. Return a concise brief with 6-10 numbered factual "
        "points, uncertainty/caveats, and source titles/URLs. If sources disagree, say so. Do not "
        "invent a fact or source."
    )
    model = os.environ.get("RESEARCH_GROUNDING_MODEL", "gemini-3.8-flash").strip()
    interaction = client.interactions.create(
        model=model,
        input=prompt,
        tools=[{"type": "google_search"}],
    )
    summary = str(getattr(interaction, "output_text", "") or "").strip()
    citations: list[dict[str, str]] = []
    for step in (getattr(interaction, "steps", None) or []):
        for block in (getattr(step, "content", None) or []):
            for annotation in (getattr(block, "annotations", None) or []):
                url = str(getattr(annotation, "url", "") or "").strip()
                title = str(getattr(annotation, "title", "") or "Primary source").strip()
                if url.startswith("https://") and url not in {item["url"] for item in citations}:
                    citations.append({"title": title, "url": url})
    if len(summary) < 300 or len(citations) < 3:
        raise RuntimeError(
            "Grounded primary-source research did not return a sufficiently detailed brief "
            "with at least three source citations; refusing to create an unverified science script."
        )
    print(f"Grounded research brief ready: {len(citations)} cited web sources via {model}.", flush=True)
    return {"summary": summary, "sources": citations, "model": model}


def abstract_from_inverted_index(index: dict[str, list[int]] | None) -> str:
    if not index:
        return ""
    words: list[str] = []
    for word, positions in index.items():
        for position in positions:
            if position >= len(words):
                words.extend([""] * (position + 1 - len(words)))
            words[position] = word
    return " ".join(word for word in words if word).strip()


def research_topic(topic: str) -> list[dict[str, str]]:
    """Fetch recent scholarly records and abstracts from the OpenAlex public API."""
    url = "https://api.openalex.org/works"
    params = {
        "search": topic,
        "per-page": 8,
        "sort": "relevance_score:desc",
        "select": "id,doi,title,publication_year,type,authorships,primary_location,abstract_inverted_index,open_access",
    }
    headers = {
        "User-Agent": "BeyondTomorrowScienceVideo/3.1 (science education project; contact: github.com/kunalrahangdale846-coder)"
    }
    works: list[dict[str, Any]] = []
    last_error: requests.RequestException | None = None
    for attempt in range(4):
        try:
            response = requests.get(url, params=params, headers=headers, timeout=(10, 35))
            if response.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                retry_after = response.headers.get("Retry-After", "").strip()
                try:
                    delay = min(30.0, max(2.0, float(retry_after)))
                except (TypeError, ValueError):
                    delay = (3.0, 7.0, 15.0)[attempt]
                print(
                    f"OpenAlex temporary HTTP {response.status_code}; retry {attempt + 1}/3 in {delay:.0f}s.",
                    flush=True,
                )
                time.sleep(delay)
                continue
            response.raise_for_status()
            works = response.json().get("results", [])
            last_error = None
            break
        except requests.RequestException as exc:
            last_error = exc
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if attempt < 3 and (status is None or status in (429, 500, 502, 503, 504)):
                delay = (3.0, 7.0, 15.0)[attempt]
                print(
                    f"OpenAlex request unavailable ({type(exc).__name__}); retry {attempt + 1}/3 in {delay:.0f}s.",
                    flush=True,
                )
                time.sleep(delay)
                continue
            break
    if last_error is not None:
        raise RuntimeError(
            "OpenAlex scholarly lookup remained unavailable after bounded retries; "
            "the research stage will try Google Search grounding instead. "
            f"Underlying error: {last_error}"
        ) from last_error

    sources: list[dict[str, str]] = []
    for work in works:
        title = (work.get("title") or "").strip()
        abstract = abstract_from_inverted_index(work.get("abstract_inverted_index"))
        if not title or len(abstract) < 120:
            continue
        authorships = work.get("authorships") or []
        author_names = [
            (item.get("author") or {}).get("display_name", "")
            for item in authorships[:3]
        ]
        author_names = [name for name in author_names if name]
        year = str(work.get("publication_year") or "")
        doi = work.get("doi") or ""
        location = work.get("primary_location") or {}
        landing = location.get("landing_page_url") or ""
        source_url = doi if doi.startswith("http") else (f"https://doi.org/{doi}" if doi else landing)
        if not source_url:
            source_url = work.get("id", "")
        sources.append({
            "title": title,
            "year": year,
            "authors": ", ".join(author_names),
            "type": work.get("type") or "research work",
            "url": source_url,
            "abstract": abstract[:1800],
        })
        if len(sources) >= 5:
            break

    if not sources:
        raise RuntimeError(
            f"OpenAlex returned no usable abstracts for '{topic}'. Try a more specific or broader science topic."
        )
    return sources


def extract_json(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Gemini did not return valid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("Gemini response must be a JSON object")
    return value


def word_count(scenes: list[dict[str, Any]]) -> int:
    return sum(len(re.findall(r"\b[\w’'-]+\b", scene.get("narration", ""))) for scene in scenes)


def validate_script(data: dict[str, Any]) -> int:
    for key in ("title", "hook", "description", "scenes", "tags"):
        if key not in data:
            raise ValueError(f"Script is missing required field: {key}")
    scenes = data["scenes"]
    if not isinstance(scenes, list) or len(scenes) != 7:
        raise ValueError("The storyboard must contain exactly 7 scenes")
    for scene_no, scene in enumerate(scenes, 1):
        for key in ("narration", "caption", "visual_direction", "fact_note"):
            if not isinstance(scene.get(key), str) or not scene[key].strip():
                raise ValueError(f"Scene {scene_no} is missing {key}")
        delivery = scene.get("delivery")
        allowed_delivery = {"curious", "urgent", "wonder", "explanatory", "reflective", "emphatic", "warm"}
        if delivery not in allowed_delivery:
            raise ValueError(f"Scene {scene_no} delivery must be one of {sorted(allowed_delivery)}")
        shots = scene.get("shots")
        if not isinstance(shots, list) or len(shots) != 2:
            raise ValueError(f"Scene {scene_no} must contain exactly 2 shots")
        for shot_no, shot in enumerate(shots, 1):
            for key in ("visual_prompt", "search_query"):
                if not isinstance(shot.get(key), str) or not shot[key].strip():
                    raise ValueError(f"Scene {scene_no}, shot {shot_no} is missing {key}")
    count = word_count(scenes)
    if not MIN_WORDS <= count <= MAX_WORDS:
        raise ValueError(f"Narration word count is {count}; target is {MIN_WORDS}-{MAX_WORDS}")
    if not isinstance(data["tags"], list):
        raise ValueError("tags must be a JSON array")
    data["tags"] = [str(tag).strip() for tag in data["tags"] if str(tag).strip()][:15]
    return count


def _build_hubble_supernova_fallback(topic: str) -> dict[str, Any]:
    """A researched, topic-specific storyboard for the Hubble Type Ia supernova story."""
    narrations = [
        "Look closely: Hubble’s new image places a tiny blue supernova beside the spiral galaxy ESO 480-G11, almost lost in the galaxy’s glow.",
        "That point of light is supernova 2023ONO, a Type Ia explosion from a binary system containing a white dwarf.",
        "Hubble is observing around one hundred Type Ia supernovae in ultraviolet, visible, and infrared light to compare their colors across wavelengths.",
        "Why three kinds of light? Dust in a distant galaxy can dim and redden a supernova, hiding its true brightness.",
        "Astronomers compare observations before and after the supernova fades, subtracting the galaxy’s glow to isolate the explosion’s light more accurately.",
        "Once its true brightness is known, a Type Ia supernova becomes a standard candle: a tool for estimating cosmic distance.",
        "Those distances help measure the Hubble constant, revealing how quickly the universe expands—and why every new measurement matters.",
    ]
    captions = [
        "THE BLUE DOT", "A TYPE IA SUPERNOVA", "THREE LIGHT BANDS",
        "COSMIC DUST", "ISOLATING THE LIGHT", "STANDARD CANDLES",
        "MEASURING EXPANSION",
    ]
    deliveries = ["curious", "urgent", "wonder", "explanatory", "emphatic", "reflective", "warm"]
    directions = [
        "Reveal the faint supernova beside its edge-on host galaxy, then move into a rich star field.",
        "Explain the binary white-dwarf system and the thermonuclear stellar explosion with clearly illustrative moving space animation.",
        "Show a space telescope and distinct ultraviolet, visible-light, and infrared observations.",
        "Show spiral-galaxy dust lanes and how dust changes the light reaching a telescope.",
        "Show astronomers examining telescope observations and comparing the galaxy before and after the supernova faded.",
        "Visualize a bright supernova as a calibrated distance marker against a field of galaxies.",
        "Pull back through deep-space galaxies to illustrate cosmic expansion.",
    ]
    queries = [
        [
            "Hubble space telescope orbit", "spiral galaxy deep space",
            "blue supernova star space", "edge on galaxy star field",
        ],
        [
            "binary white dwarf stars orbit", "white dwarf star animation",
            "Type Ia supernova explosion", "supernova expanding nebula",
        ],
        [
            "Hubble space telescope observatory", "space telescope ultraviolet imaging",
            "infrared telescope space observation", "NASA telescope instruments",
        ],
        [
            "spiral galaxy dust lanes", "interstellar dust nebula space",
            "galaxy infrared astronomy", "ultraviolet star field astronomy",
        ],
        [
            "spiral galaxy telescope observation", "Hubble deep space galaxy",
            "astronomer analyzing telescope image", "space telescope star field imaging",
        ],
        [
            "supernova bright star explosion", "distant galaxy astronomy telescope",
            "astronomical distance space visualization", "supernova standard candle animation",
        ],
        [
            "expanding universe galaxies animation", "galaxy redshift deep space animation",
            "cosmic expansion space visualization", "deep space galaxies telescope field",
        ],
    ]
    visual_styles = [
        "wide cinematic establishing footage with a slow forward camera move",
        "moving scientific visualization with a clear focal subject and realistic orbital motion",
        "close documentary visual of telescope hardware and observations",
        "slow tracking view through luminous interstellar dust and galaxy structure",
    ]
    scenes: list[dict[str, Any]] = []
    nasa_source = {
        "title": "NASA’s Hubble Catches an Exploding Star",
        "year": "2026",
        "type": "NASA mission article",
        "url": "https://science.nasa.gov/missions/hubble/nasas-hubble-catches-an-exploding-star/",
    }
    for index, narration in enumerate(narrations):
        shots = []
        for shot_index, query in enumerate(queries[index][:2]):
            shots.append({
                "visual_prompt": (
                    f"Create a scientifically grounded moving documentary shot of {query}; "
                    f"{visual_styles[shot_index]}; portrait 9:16 framing, natural cinematic lighting, "
                    "realistic astronomical colour, no text, labels, logos or watermarks. "
                    "Any simulation must be understood as an illustration, not archival footage."
                ),
                "search_query": query,
            })
        scenes.append({
            "narration": narration,
            "delivery": deliveries[index],
            "caption": captions[index],
            "visual_direction": directions[index],
            "fact_note": (
                "NASA Hubble mission article, published December 16, 2026. The image identifies "
                "Type Ia supernova 2023ONO in galaxy ESO 480-G11. Hubble observing program 17410 "
                "uses ultraviolet, visible and infrared observations of about 100 Type Ia "
                "supernovae to improve brightness measurements and their use as standard candles."
            ),
            "shots": shots,
        })
    data: dict[str, Any] = {
        "title": "Hubble’s Supernova Clue: Measuring the Expanding Universe",
        "hook": "Look closely: a tiny blue point beside a galaxy could help measure the universe.",
        "description": (
            "A one-minute science documentary about Hubble’s observation of Type Ia supernova "
            "2023ONO and how multiwavelength measurements help astronomers refine cosmic distances."
        ),
        "tags": [
            "Hubble", "NASA", "supernova", "Type Ia", "white dwarf",
            "Hubble constant", "astronomy", "space science", "Beyond Tomorrow",
        ],
        "scenes": scenes,
        "generation_model": "researched-topic-fallback",
        "research_sources": [nasa_source],
    }
    count = validate_script(data)
    data["narration_word_count"] = count
    print(
        f"Gemini text generation unavailable; using researched Hubble supernova storyboard: {count} words.",
        flush=True,
    )
    return data


def _build_roman_first_images_fallback(topic: str) -> dict[str, Any]:
    """Specific, NASA-sourced fallback storyboard for Roman's December 2026 first images."""
    narrations = [
        "Seven first images from NASA’s Roman telescope reveal a new kind of cosmic survey: enormous sky views packed with detail.",
        "Its Carina Nebula mosaic contains about a billion pixels, captured in just nine hours across a region rich with newborn stars.",
        "Roman also sees distant galaxy clusters, where hundreds of galaxies trace the universe’s vast cosmic web and its hidden dark matter.",
        "The secret is its field of view: Roman sees at least a hundred times more sky than Hubble at comparable sharpness.",
        "A mosaic of the Milky Way’s core contains roughly three hundred million stars, creating a time-lapse laboratory for changing objects.",
        "One coronagraph test even suppresses a bright star’s glare, demonstrating technology designed to help reveal much fainter orbiting worlds.",
        "These are commissioning images, not the full survey. Roman’s coming observations could transform how we study dark energy and distant planets.",
    ]
    captions = [
        "SEVEN FIRST VIEWS", "A BILLION PIXELS", "THE COSMIC WEB",
        "A WIDER WINDOW", "300 MILLION STARS", "HIDING STARLIGHT",
        "THE SURVEY BEGINS",
    ]
    directions = [
        "Open on the Roman observatory, then reveal the seven first-image targets as a sweeping gallery.",
        "Push into the Carina Nebula and Gum 31 bubble, then show the scale of its billion-pixel mosaic.",
        "Reveal Abell 3128 and Fornax A, then pull back to show a web of galaxy clusters.",
        "Compare Roman's wide-field view with a smaller Hubble-like field, clearly labelled as a field-of-view comparison.",
        "Pan across the Milky Way core and highlight the dense field of individual stars.",
        "Show the Beta Carinae coronagraph demonstration: central starlight suppressed, faint surrounding space visible.",
        "End with a forward-looking survey map linking galaxies, dark energy and exoplanet searches.",
    ]
    shot_queries = [
        ["Nancy Grace Roman telescope first images", "Roman Carina Nebula complex infrared mosaic"],
        ["Roman Carina Nebula Gum 31 billion pixels", "Roman infrared star formation Carina mosaic"],
        ["Roman Abell 3128 galaxy cluster", "Roman Fornax A galaxy merger shells"],
        ["Roman wide field instrument Hubble comparison", "Roman 288 megapixel infrared camera"],
        ["Roman Milky Way core 300 million stars", "Roman Galactic Bulge Survey variable stars"],
        ["Roman coronagraph Beta Carinae starlight suppression", "Roman coronagraph dark hole demonstration"],
        ["Roman dark energy galaxy survey cosmic web", "Roman exoplanet microlensing planet survey"],
    ]
    source_urls = [
        "https://science.nasa.gov/mission/roman-space-telescope/first-images/",
        "https://www.nasa.gov/news-release/nasa-releases-first-images-from-nancy-grace-roman-space-telescope/",
        "https://science.nasa.gov/mission/roman-space-telescope/frequently-asked-questions/",
    ]
    source_titles = [
        "NASA Science — Roman's First Images (December 2026)",
        "NASA — Roman First Images Release (December 7, 2026)",
        "NASA Science — Roman Space Telescope Frequently Asked Questions",
    ]
    scenes = []
    for index, narration in enumerate(narrations):
        shots = []
        for shot_index, query in enumerate(shot_queries[index]):
            shots.append({
                "search_query": query,
                "visual_prompt": (
                    f"Scientifically accurate documentary visual of {query}; "
                    f"{'wide establishing view' if shot_index == 0 else 'distinct explanatory close-up or data detail'}; "
                    "vertical 9:16, rich but natural astronomical colour, slow camera movement, no text, "
                    "labels, logos or watermarks. Use genuine NASA imagery when available; otherwise "
                    "make a clearly illustrative scientific visualization, never archival-looking fake footage."
                ),
            })
        scenes.append({
            "narration": narration,
            "delivery": ["curious", "wonder", "explanatory", "emphatic", "wonder", "urgent", "reflective"][index],
            "caption": captions[index],
            "visual_direction": directions[index],
            "fact_note": (
                "NASA primary source: " + source_titles[0] + " — " + source_urls[0]
                + ". Check instrument details and commissioning status against the NASA FAQ."
            ),
            "shots": shots,
        })
    data = {
        "title": "NASA’s Roman Telescope Just Revealed the Universe in a New Way",
        "hook": "Seven first images reveal why NASA’s Roman telescope could change how we map the universe.",
        "description": (
            "NASA’s Nancy Grace Roman Space Telescope has released seven first images, previewing its wide-field "
            "infrared surveys and coronagraph technology demonstration. This explainer distinguishes commissioning "
            "results from the science surveys still to come."
        ),
        "tags": ["NASA", "Roman Space Telescope", "first images", "Carina Nebula", "galaxies", "dark energy", "exoplanets", "astronomy", "Beyond Tomorrow"],
        "scenes": scenes,
        "generation_model": "NASA-source-specific editorial fallback",
        "research_sources": [
            {"title": title, "year": "2026", "type": "NASA primary source", "url": url}
            for title, url in zip(source_titles, source_urls)
        ],
    }
    count = validate_script(data)
    data["narration_word_count"] = count
    print(f"NASA Roman first-images fallback validated: {count} words, 3 NASA sources.", flush=True)
    return data



def _build_little_red_dots_fallback(topic: str) -> dict[str, Any]:
    """NASA-primary-source editorial storyboard about Webb's QSO1 Little Red Dot result."""
    narrations = [
        "Webb’s images are full of tiny red lights from the early universe. Astronomers call many of them Little Red Dots.",
        "They are compact, unusually red objects seen when the cosmos was young. Their true nature has been a puzzle.",
        "One example, QSO1, sits behind the galaxy cluster Abell 2744. The cluster’s gravity magnifies it and makes three images.",
        "Webb’s NIRSpec instrument mapped gas moving around QSO1. Blue and orange regions show gas moving toward us and away.",
        "The pattern reveals orderly, Keplerian rotation around a central point: evidence for a black hole weighing about fifty million Suns.",
        "That black hole makes up at least two-thirds of QSO1’s measured mass, an astonishing proportion compared with nearby galaxies.",
        "One object cannot explain every red dot. Webb’s next observations will test how these strange early black holes and galaxies formed.",
    ]
    captions = [
        "THE LITTLE RED DOTS", "A COSMIC MYSTERY", "ONE DOT, THREE IMAGES",
        "MAPPING THE MOTION", "FIFTY MILLION SUNS", "A BLACK HOLE TOO BIG?",
        "THE MYSTERY CONTINUES",
    ]
    deliveries = ["curious", "wonder", "explanatory", "urgent", "emphatic", "reflective", "warm"]
    directions = [
        "Open on a real Webb deep-field observation and identify tiny red sources against a crowded galaxy field.",
        "Show the six-object Webb Little Red Dots sample and move into one unusually compact red source.",
        "Explain QSO1 behind Abell 2744: foreground cluster lensing creates three observed images of one background source.",
        "Show the actual NIRSpec integral-field velocity map and a short turntable animation of the NIRSpec instrument.",
        "Focus on the measured blue/red velocity pattern and a clearly labelled illustrative black-hole model.",
        "Return to the actual QSO1 velocity map and show the scale of the inferred central black hole.",
        "Pull back to the Webb sample and end on the telescope that will keep studying the early universe.",
    ]
    shot_queries = [
        ["Webb NIRCam Abell 2744 QSO1 deep field", "James Webb Space Telescope segmented gold mirror illustration"],
        ["Webb six Little Red Dots NIRCam image", "QSO1A Little Red Dot red source Webb NIRCam"],
        ["Abell 2744 QSO1A QSO1B QSO1C lensed images", "QSO1A gravitational lens galaxy cluster Webb close view"],
        ["NASA NIRSpec instrument turntable animation", "QSO1 NIRSpec IFU gas velocity map blue orange"],
        ["QSO1 gas Keplerian rotation velocity map", "black hole accretion disk central mass scientific illustration"],
        ["QSO1 50 million solar mass black hole velocity map", "James Webb QSO1 red source NIRCam image"],
        ["Webb Little Red Dots six object NIRCam sample", "James Webb telescope mirror deep space illustration"],
    ]
    source_records = [
        {
            "title": "NASA — Little Red Dot Abell2744-QSO1 (NIRCam Image)",
            "year": "2026", "type": "NASA primary-source image and science description",
            "url": "https://science.nasa.gov/asset/webb/little-red-dot-abell2744-qso1-nircam-image/",
        },
        {
            "title": "NASA — Little Red Dot Abell2744-QSO1a (NIRCam Image with NIRSpec IFU Velocity Map)",
            "year": "2026", "type": "NASA primary-source data visualization",
            "url": "https://science.nasa.gov/asset/webb/little-red-dot-abell2744-qso1a-nircam-image-with-nirspec-ifu-velocity-map/",
        },
        {
            "title": "NASA — Little Red Dots (NIRCam Image)",
            "year": "2025", "type": "NASA primary-source survey image",
            "url": "https://science.nasa.gov/asset/webb/little-red-dots-nircam-image/",
        },
    ]
    facts = [
        "NASA describes QSO1 as a prototypical Little Red Dot in the early universe. The category includes multiple objects; do not imply every red dot is identical.",
        "NASA's sample page says spectroscopic data for some Little Red Dots suggests many are accreting black holes, while further study is required.",
        "NASA identifies QSO1 as magnified and triply imaged by the foreground galaxy cluster Abell 2744.",
        "NASA explains that NIRSpec's integral-field unit measured hydrogen-gas velocities using Doppler shifts; blue and orange show motion toward and away.",
        "NASA reports Keplerian rotation around a central point and calculates a black-hole mass of roughly 50 million solar masses for QSO1.",
        "NASA states the black hole is at least two-thirds of the total mass of QSO1. This result is for one object, not all Little Red Dots.",
        "NASA's Little Red Dots sample notes that more study is required. Keep possible explanations separate from established measurements.",
    ]
    scenes = []
    for index, narration in enumerate(narrations):
        shots = []
        for shot_index, query in enumerate(shot_queries[index]):
            shots.append({
                "search_query": query,
                "visual_prompt": (
                    f"Use genuine NASA/Webb imagery or the named NASA instrument animation for {query}. "
                    f"{'Wide establishing composition' if shot_index == 0 else 'Different close-up or explanatory angle'}. "
                    "Portrait 9:16 edit, preserve scientific image detail, slow deliberate camera move, "
                    "no fake archival footage. Any model illustration must be labelled illustrative."
                ),
            })
        scenes.append({
            "narration": narration,
            "delivery": deliveries[index],
            "caption": captions[index],
            "visual_direction": directions[index],
            "fact_note": facts[index] + " Source: " + source_records[min(index, 2)]["url"],
            "shots": shots,
        })
    data = {
        "title": "Webb Found a 50-Million-Solar-Mass Black Hole in a Little Red Dot",
        "hook": "A tiny red dot may hide a black hole weighing fifty million Suns.",
        "description": (
            "NASA's James Webb Space Telescope has revealed a remarkable black hole inside the early-universe object "
            "Abell2744-QSO1, one of the mysterious Little Red Dots. We follow the real Webb images and gas-velocity "
            "measurements, while keeping this result distinct from what is still unknown about the wider population."
        ),
        "tags": [
            "James Webb Space Telescope", "NASA Webb", "Little Red Dots", "QSO1",
            "black hole", "early universe", "NIRSpec", "astronomy", "science documentary",
        ],
        "scenes": scenes,
        "generation_model": "NASA-source-specific Little Red Dot editorial fallback",
        "research_sources": source_records,
    }
    count = validate_script(data)
    data["narration_word_count"] = count
    print(
        f"NASA Little Red Dot / QSO1 editorial fallback validated: {count} words, "
        f"{len(source_records)} NASA primary sources.",
        flush=True,
    )
    return data


def _fallback_topic_terms(topic: str, sources: list[dict[str, str]]) -> list[str]:
    """Extract meaningful subject words; discard headline glue and generic shot directions."""
    stop = {
        "about", "after", "against", "among", "and", "are", "around", "catches",
        "could", "from", "have", "how", "into", "more", "new", "over", "study",
        "that", "the", "their", "this", "through", "using", "what", "when",
        "where", "with", "without", "your", "nasa", "science", "scientists",
    }
    words = re.findall(r"[a-z0-9]+", topic.lower())
    useful = [word for word in words if len(word) > 2 and word not in stop]
    for source in sources[:3]:
        title_words = re.findall(r"[a-z0-9]+", str(source.get("title", "")).lower())
        useful.extend(word for word in title_words if len(word) > 3 and word not in stop)
    unique: list[str] = []
    for word in useful:
        if word not in unique:
            unique.append(word)
    return unique[:4] or ["science", "research"]


def build_fallback_script(topic: str, sources: list[dict[str, str]]) -> dict[str, Any]:
    """Create a subject-aware, cinematic storyboard when Gemini text generation is unavailable."""
    searchable_topic = (topic + " " + " ".join(
        str(source.get("title", "")) + " " + str(source.get("abstract", "")[:500])
        for source in sources[:3]
    )).lower()
    if "little red dot" in searchable_topic or "qso1" in searchable_topic:
        return _build_little_red_dots_fallback(topic)
    if "hubble" in searchable_topic and any(
        term in searchable_topic for term in ("supernova", "exploding star", "exploding")
    ):
        return _build_hubble_supernova_fallback(topic)
    if "roman" in searchable_topic and any(
        term in searchable_topic for term in ("first image", "first light", "telescope")
    ):
        return _build_roman_first_images_fallback(topic)

    topic_terms = _fallback_topic_terms(topic, sources)
    topic_phrase = " ".join(topic.split()[:7]) or "this scientific development"
    topic_core = " ".join(topic_terms[:3])
    source_records = sources or []
    narrations = [
        f"Here is the surprising question behind {topic_phrase}: what does the new evidence actually show, and what is still unknown?",
        f"Researchers are examining {topic_core} with measurements that can be checked, compared, and repeated.",
        f"The key is watching the real process: how {topic_core} behaves, changes, or interacts under measurable conditions.",
        "Different instruments reveal different parts of the same process, so one image or measurement is never the whole story.",
        "When independent observations agree, confidence improves. When they differ, scientists test the assumptions and improve the experiment.",
        "There are still limits: instruments have uncertainty, samples can be incomplete, and a promising result needs careful testing.",
        f"The next breakthrough will come from better evidence about {topic_core}, not from the loudest headline. Follow Beyond Tomorrow.",
    ]
    captions = [
        "THE BIG QUESTION", "WHAT RESEARCH SHOWS", "WATCH THE PROCESS",
        "ANOTHER ANGLE", "CHECK THE EVIDENCE", "WHAT REMAINS UNKNOWN",
        "WHAT COMES NEXT",
    ]
    deliveries = ["curious", "explanatory", "urgent", "wonder", "emphatic", "reflective", "warm"]
    directions = [
        f"A clear, dramatic establishing view of {topic_core}.",
        f"A close moving view of the actual subject: {topic_core}.",
        f"Show {topic_core} in a real process, experiment or observable change.",
        f"Show a different instrument or environment directly connected to {topic_core}.",
        f"Show researchers comparing real measurements of {topic_core}.",
        f"Reveal a limitation or small detail in the study of {topic_core}.",
        f"End with a wide, memorable view of {topic_core} and its wider context.",
    ]
    if any(term in searchable_topic for term in ("telescope", "galaxy", "star", "planet", "space", "astronomy")):
        query_templates = [
            f"{topic_core} space telescope", f"{topic_core} galaxy stars",
            f"{topic_core} observatory astronomy", f"{topic_core} space animation",
        ]
    elif any(term in searchable_topic for term in ("climate", "ocean", "ice", "weather", "earth", "environment")):
        query_templates = [
            f"{topic_core} earth satellite", f"{topic_core} ocean climate",
            f"{topic_core} field research", f"{topic_core} weather satellite",
        ]
    elif any(term in searchable_topic for term in ("cell", "gene", "dna", "virus", "biology", "medical", "health")):
        query_templates = [
            f"{topic_core} microscope cells", f"{topic_core} DNA biology",
            f"{topic_core} laboratory experiment", f"{topic_core} medical research",
        ]
    elif any(term in searchable_topic for term in ("robot", "artificial intelligence", " AI ", "computer", "chip", "quantum")):
        query_templates = [
            f"{topic_core} robotics technology", f"{topic_core} computer chip",
            f"{topic_core} laboratory technology", f"{topic_core} engineering robot",
        ]
    else:
        query_templates = [
            f"{topic_core} experiment", f"{topic_core} scientific instrument",
            f"{topic_core} laboratory research", f"{topic_core} research demonstration",
        ]

    scenes: list[dict[str, Any]] = []
    for index, narration in enumerate(narrations):
        source = source_records[min(index, len(source_records) - 1)] if source_records else {}
        source_note = (
            f"Research context: {source.get('title', 'OpenAlex research records')} "
            f"({source.get('year', 'year not specified')}); {source.get('url', 'source URL unavailable')}. "
            "This is a cautious synthesis, not a claim that one paper proves the entire topic."
        )
        scenes.append({
            "narration": narration,
            "delivery": deliveries[index],
            "caption": captions[index],
            "visual_direction": directions[index],
            "fact_note": source_note,
            "shots": [
                {
                    "visual_prompt": (
                        f"Cinematic documentary visual of {query_templates[shot_index]}; "
                        "clear real subject, distinct framing, physical motion, portrait 9:16, "
                        "natural lighting, no text or logos."
                    ),
                    "search_query": query_templates[shot_index],
                }
                for shot_index in range(2)
            ],
        })

    data = {
        "title": f"{topic_phrase[:50]}: What the Evidence Shows",
        "hook": narrations[0].split("?")[0] + "?",
        "description": (
            f"A research-led one-minute explainer about {topic_phrase}. "
            "This subject-aware backup storyboard was used because Gemini text generation was unavailable."
        ),
        "tags": ["science", "research", "technology", "discovery", *topic_terms, "Beyond Tomorrow"],
        "scenes": scenes,
        "generation_model": "research-template-fallback",
        "research_sources": [
            {key: value for key, value in source.items() if key != "abstract"}
            for source in source_records
        ],
    }
    count = validate_script(data)
    data["narration_word_count"] = count
    print(
        f"Gemini text generation unavailable; subject-aware fallback storyboard: {count} words.",
        flush=True,
    )
    return data

def make_prompt(topic: str, sources: list[dict[str, str]]) -> str:
    source_text = json.dumps(sources, ensure_ascii=False, indent=2)
    return f"""
You are the science documentary writer and storyboard director for Beyond Tomorrow.
Create one original, accurate, highly engaging vertical science documentary short.

TOPIC: {topic}
TARGET LENGTH: 125-155 spoken words, approximately one minute.
STRUCTURE: exactly 7 scenes, exactly 2 distinct shots in every scene.
AUDIENCE: curious general viewers. Language: clear, vivid, intelligent, never childish.

RESEARCH PACK (use this as the factual basis; do not invent papers or findings):
{source_text}

STORY RULES:
- The first sentence must create curiosity in the first 1-2 seconds, without false clickbait.
- Create a story arc: hook, central question, mechanism, evidence/example, consequence,
  caveat or uncertainty, memorable takeaway and subtle follow invitation.
- Distinguish established evidence from theory, speculation and future possibility.
- Do not state a paper proves more than its abstract supports.
- Each factual scene must include a fact_note and the relevant source title/URL.
- Do not invent statistics, dates, scientists, experiments or quotations.
- Total spoken narration must be 130-150 words.
- Each of the 7 scenes must contain approximately 19-22 spoken words.
- Count narration words carefully before returning JSON.
- Never return a short or incomplete narration.
- Captions must be 2-5 short words, not full sentences.
- Make both shots in each scene visually different: change framing, subject, setting,
  camera angle, scale or visual event. Do not repeat the same prompt with synonyms.
- CRITICAL VISUAL MATCH: every shot must illustrate the exact spoken sentence or a specific
  concrete noun/action in that scene's narration. Do not use generic space, laboratory,
  scientist, rocket or telescope footage unless that exact subject is being discussed.
- For each scene, identify its key visual subject and action from the narration first.
  Both search queries must stay tightly tied to that scene-specific subject/action;
  do not pad every query with the overall video topic.
- Visual prompts must be detailed, cinematic, vertical 9:16, physically plausible,
  documentary-quality, with subject, environment, lighting and camera framing.
- Each search_query must contain 3-6 concrete, filmable nouns or actions that are directly
  supported by the narration, not abstract terms such as "future", "evidence" or "uncertainty".
- Avoid abstract-only searches and avoid requesting labelled diagrams, screenshots, charts,
  timelines or text-heavy infographics as archival-footage targets.
- Use two complementary visual types around the SAME relevant subject: one establishing view
  and one explanatory close-up or process view. Keep both directly relevant.
- Add a scene-level delivery field chosen from: curious, urgent, wonder, explanatory,
  reflective, emphatic, warm. Choose it to match the emotional purpose of that narration.
- Narration must sound spoken, not written: use contractions where natural, varied sentence
  lengths, short punchy lines for reveals, and punctuation that supports natural pauses.
- Do not put all facts in the same flat cadence. Give the most important discovery its own
  short sentence and make the contrast or surprise clear without adding unsupported claims.
- AI image prompts must not request text, labels, logos, watermarks or subtitles.
- For a real scientific process, avoid presenting a purely artistic visualization as real footage.
- Write a short YouTube description and 8-12 useful search tags.

Return ONLY valid JSON with this exact shape:
{{
  "title": "Concise curiosity-driven title, under 80 characters",
  "hook": "Opening line",
  "description": "Two or three accurate sentences for YouTube",
  "tags": ["science", "space", "..."],
  "scenes": [
    {{
      "narration": "Spoken words for this scene.",
      "delivery": "curious",
      "caption": "SHORT CAPTION",
      "visual_direction": "Overall visual plan for this scene",
      "fact_note": "Specific claim and source title/URL; note uncertainty where relevant",
      "shots": [
        {{"visual_prompt": "Wide cinematic establishing visual, vertical 9:16, no text", "search_query": "Concrete subject and environment"}},
        {{"visual_prompt": "Distinct explanatory close-up or process view, vertical 9:16, no text", "search_query": "Specific detail or action"}}
      ]
    }}
  ]
}}
""".strip()



def generate_script(topic: str, sources: list[dict[str, str]]) -> tuple[dict[str, Any], str]:
    if not API_KEY:
        raise RuntimeError(
            "GEMINI_API_KEY is unavailable; continuing with linked-source research and "
            "the deterministic editorial fallback where sufficient evidence exists."
        )

    client = make_genai_client()
    base_prompt = make_prompt(topic, sources)
    last_error = None

    try:
        for model in SCRIPT_MODELS:
            for attempt in range(1, 3):
                try:
                    print(
                        f"Generating with {model}, attempt {attempt}/2",
                        flush=True
                    )

                    response = client.models.generate_content(
                        model=model,
                        contents=base_prompt,
                        config={"response_mime_type": "application/json"}
                    )

                    if not response or not response.text:
                        raise RuntimeError("Gemini returned an empty response.")

                    data = extract_json(response.text)

                    try:
                        count = validate_script(data)
                    except ValueError as validation_error:
                        print(
                            f"Repairing invalid script: {validation_error}",
                            flush=True
                        )

                        repair_prompt = f"""
Rewrite the following science documentary script.

TOPIC: {topic}

STRICT REQUIREMENTS:
- Exactly 7 scenes.
- Exactly 2 distinct shots per scene.
- Total narration: 130-150 words.
- Each scene: approximately 19-22 spoken words.
- Preserve the required JSON schema.
- Every scene needs narration, delivery, caption, visual_direction,
  fact_note and two shots.
- delivery must be one of curious, urgent, wonder, explanatory, reflective, emphatic, warm.
- Each shot must directly illustrate the exact narration in its own scene. Do not use
  generic footage that is only loosely related to the overall topic.
- Each of the two shots needs a distinct visual_prompt and search_query with 3-6
  concrete filmable nouns/actions that are directly supported by that scene's narration.
- Preserve scientific accuracy and uncertainty.
- Do not invent research findings.
- Return ONLY valid JSON.

RESEARCH:
{json.dumps(sources, ensure_ascii=False)}

INVALID DRAFT:
{json.dumps(data, ensure_ascii=False)}

VALIDATION PROBLEM:
{validation_error}
"""

                        repaired = client.models.generate_content(
                            model=model,
                            contents=repair_prompt,
                            config={"response_mime_type": "application/json"}
                        )

                        if not repaired or not repaired.text:
                            raise RuntimeError("Gemini returned an empty repair.")

                        data = extract_json(repaired.text)
                        count = validate_script(data)

                    data["generation_model"] = model
                    data["narration_word_count"] = count
                    data["research_sources"] = [
                        {k: v for k, v in source.items()
                         if k != "abstract"}
                        for source in sources
                    ]

                    print(
                        f"Script validated successfully: {count} words",
                        flush=True
                    )
                    return data, model

                except errors.APIError as exc:
                    last_error = exc
                    code = getattr(exc, "code", None)

                    print(f"Gemini API error {code}: {exc}", flush=True)

                    if code == 404:
                        break

                    if is_gemini_quota_or_rate_limit_error(exc):
                        raise RuntimeError(
                            "Gemini quota/rate limit reached; stopped further model attempts "
                            "to avoid repeating a project-level failure. Use the linked-research "
                            "storyboard fallback for this run."
                        ) from exc

                    if is_gemini_timeout_error(exc):
                        raise RuntimeError(
                            "Gemini request timed out; stopped further model attempts and will "
                            "use the linked-research storyboard fallback for this run."
                        ) from exc

                    if is_gemini_authentication_error(exc):
                        raise RuntimeError(
                            "Gemini authentication/permission failed; stopped further model "
                            "attempts because switching models cannot repair project credentials. "
                            "Use the linked-research storyboard fallback for this run."
                        ) from exc

                    if code not in (500, 502, 503):
                        break

                    if attempt < 2:
                        delay = 1.0
                        print(
                            f"Temporary Gemini server error. One short retry in {delay:.0f}s.",
                            flush=True
                        )
                        time.sleep(delay)

                except (ValueError, RuntimeError) as exc:
                    last_error = exc
                    print(f"Script validation issue: {exc}", flush=True)

                    if attempt < 2:
                        time.sleep(3)

        raise RuntimeError(
            "All Gemini models failed after retry and repair attempts. "
            f"Last error: {last_error}"
        )

    finally:
        client.close()



def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    # Gemini is an enhancement, not a hard dependency. Without a key (or when
    # the project quota is exhausted), discovery can still use deterministic RSS
    # ranking and research/script generation can continue only from linked sources.
    client = make_genai_client() if API_KEY else None
    if client is None:
        print(
            "GEMINI_API_KEY is unavailable; using deterministic topic selection "
            "and evidence-backed editorial fallbacks.",
            flush=True,
        )
    try:
        trend_headlines: list[dict[str, Any]] = []
        if REQUESTED_TOPIC:
            topic = REQUESTED_TOPIC
            upstream_selection_file = os.environ.get("TOPIC_SELECTION_FILE", "").strip()
            if upstream_selection_file:
                topic_selection, trend_headlines = load_upstream_topic_selection(
                    topic, upstream_selection_file
                )
                print(
                    f"Loaded upstream trend evidence: {len(trend_headlines)} headlines "
                    f"from {len({str(item['publisher']).lower() for item in trend_headlines})} publishers.",
                    flush=True,
                )
            else:
                topic_selection = {
                    "topic": topic,
                    "selected_at": datetime.now(timezone.utc).isoformat(),
                    "selection_method": "user-supplied workflow input",
                    "trend_score": None,
                    "headline_count": 0,
                    "publisher_count": 0,
                    "reason": "A topic was explicitly supplied; automatic trend scoring was bypassed.",
                    "supporting_headlines": [],
                }
            print(f"Using supplied topic: {topic}", flush=True)
        else:
            print(
                "No topic supplied: scanning six recent science-news feeds, "
                "scoring independent coverage and freshness, and avoiding recent repeats.",
                flush=True,
            )
            topic, trend_headlines, topic_selection = discover_trending_topic(client)
    finally:
        if client is not None:
            client.close()

    if "little red dot" in topic.lower() or "qso1" in topic.lower():
        print(f"Using NASA primary-source QSO1 editorial storyboard: {topic}", flush=True)
        data = _build_little_red_dots_fallback(topic)
        model = data["generation_model"]
    elif is_iss_spacewalk_thermal_topic(topic):
        print(
            "Using NASA primary-source spacewalk storyboard; Google grounding is not required "
            "for this current mission report.",
            flush=True,
        )
        data = _build_iss_spacewalk_thermal_fallback(topic)
        model = data["generation_model"]
    else:
        print(f"Researching topic with OpenAlex: {topic}", flush=True)
        grounded = None
        try:
            sources = research_topic(topic)
            print(f"Research sources with abstracts: {len(sources)}", flush=True)
        except Exception as openalex_exc:
            print(
                f"OpenAlex unavailable after retries ({str(openalex_exc)[:220]}). "
                "Switching to source-linked Google Search research.",
                flush=True,
            )
            if not API_KEY:
                raise RuntimeError(
                    "OpenAlex research was unavailable and Gemini Google Search grounding "
                    "cannot run because GEMINI_API_KEY is not configured. No unsourced script "
                    "was generated; retry when scholarly research or Gemini access is available."
                ) from openalex_exc
            research_client = make_genai_client()
            try:
                grounded = research_with_google_search(research_client, topic)
            except Exception as grounding_exc:
                raise RuntimeError(
                    "Both scholarly lookup and Google Search grounding were unavailable. "
                    "No unsourced script was generated. Retry after the provider limits recover. "
                    f"OpenAlex: {str(openalex_exc)[:180]}; Google Search: {str(grounding_exc)[:180]}"
                ) from grounding_exc
            finally:
                research_client.close()
            if len(grounded.get("sources", [])) < 3:
                raise RuntimeError(
                    "OpenAlex was unavailable and Google Search returned fewer than three "
                    "independent source citations; refusing to generate an inadequately sourced script."
                )
            sources = [
                {
                    "title": item["title"],
                    "year": str(datetime.now(timezone.utc).year),
                    "authors": "Google Search-grounded source",
                    "type": "primary source / authoritative reference",
                    "url": item["url"],
                    "abstract": grounded["summary"][:1800],
                }
                for item in grounded["sources"]
            ]
            research_label = "Google Search-grounded primary-source research brief (OpenAlex fallback)"
            research_type = "primary-source research synthesis"
            print(
                f"Research fallback ready: {len(sources)} cited sources via Google Search grounding.",
                flush=True,
            )
        if grounded is None:
            try:
                if not API_KEY:
                    raise RuntimeError(
                        "Gemini Google Search grounding skipped because GEMINI_API_KEY is unavailable."
                    )
                research_client = make_genai_client()
                try:
                    grounded = research_with_google_search(research_client, topic)
                finally:
                    research_client.close()
                research_label = "Google Search-grounded primary-source research brief"
                research_type = "primary-source research synthesis"
                print("Using Gemini Google Search-grounded research.", flush=True)
            except Exception as exc:
                # Gemini quota/availability must not block a sourced documentary draft.
                # OpenAlex records remain linked to their DOI/landing pages and are explicitly labelled.
                scholarly = [
                    {"title": item["title"], "url": item["url"]}
                    for item in sources
                    if str(item.get("url", "")).startswith("https://")
                ]
                if len(scholarly) < 3:
                    raise RuntimeError(
                        "Gemini grounding failed and fewer than three linked scholarly records "
                        "were available; refusing to generate an unsupported science script."
                    ) from exc
                grounded = {
                    "summary": (
                        "Gemini Google Search grounding was unavailable for this run. This brief uses "
                        "the linked OpenAlex scholarly records and their abstracts as a limited research "
                        "basis. Treat claims as a cautious synthesis of those papers; verify current "
                        "mission/status facts against the original agency sources before publication. "
                        "A news headline is used only for topic discovery, never as scientific proof."
                    ),
                    "sources": scholarly,
                    "model": "OpenAlex scholarly-record fallback",
                }
                research_label = "OpenAlex scholarly research fallback (Google Search grounding unavailable)"
                research_type = "scholarly-record synthesis; human fact-check required"
                print(
                    f"Gemini research unavailable ({str(exc)[:220]}). "
                    f"Continuing with {len(scholarly)} linked scholarly records.",
                    flush=True,
                )
        citation_lines = "\n".join(
            f"- {item['title']}: {item['url']}" for item in grounded["sources"]
        )
        sources.append({
            "title": research_label,
            "year": str(datetime.now(timezone.utc).year),
            "authors": f"Research synthesis ({grounded['model']})",
            "type": research_type,
            "url": "; ".join(item["url"] for item in grounded["sources"]),
            "abstract": grounded["summary"] + "\n\nCited sources:\n" + citation_lines,
        })
        try:
            data, model = generate_script(topic, sources)
        except Exception as exc:
            if "roman" in topic.lower() and any(
                term in topic.lower() for term in ("first image", "first light", "telescope")
            ):
                print(
                    f"Gemini script generation failed ({str(exc)[:220]}); "
                    "using the NASA-source-specific Roman first-images storyboard.",
                    flush=True,
                )
                data = _build_roman_first_images_fallback(topic)
                model = data["generation_model"]
            elif "hubble" in topic.lower() and any(
                term in topic.lower() for term in ("supernova", "exploding star", "exploding")
            ):
                print(
                    f"Gemini script generation failed ({str(exc)[:220]}); using the narrow, researched Hubble fallback.",
                    flush=True,
                )
                data = _build_hubble_supernova_fallback(topic)
                model = data["generation_model"]
            else:
                print(
                    f"Gemini script generation unavailable ({str(exc)[:220]}). "
                    "Building the cautious research-template fallback from linked scholarly records.",
                    flush=True,
                )
                data = build_fallback_script(topic, sources)
                model = data["generation_model"]
    data["selected_topic"] = topic
    data["trend_headlines"] = trend_headlines
    data["topic_selection"] = topic_selection
    script_path = OUT / "script.json"
    script_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT / "topic_selection.json").write_text(
        json.dumps(topic_selection, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    reference_lines = [f"- {s['title']} ({s['year']}) — {s['url']}" for s in data["research_sources"]]
    if trend_headlines:
        reference_lines += ["Recent topic-discovery headlines (not used as scientific proof):"]
        reference_lines += [f"- {item['title']} — {item['url']} ({item['published']})" for item in trend_headlines[:5]]
    metadata = {
        "title": data["title"],
        "description": data["description"] + "\n\nResearch references:\n" + "\n".join(reference_lines) + "\n\n#Science #BeyondTomorrow #Shorts",
        "tags": data["tags"],
        "category_id": "28",
        "made_for_kids": False,
        "selected_topic": topic,
        "topic_selection": topic_selection,
    }
    (OUT / "video_metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    record_topic_history(
        TOPIC_HISTORY_FILE,
        topic,
        selected_at=datetime.fromisoformat(str(topic_selection["selected_at"]).replace("Z", "+00:00")),
        mode="automatic" if not REQUESTED_TOPIC else "manual",
    )
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        summary = [
            "## Beyond Tomorrow topic decision",
            "",
            f"**Selected topic:** {topic}",
            "",
            str(topic_selection.get("reason", "")),
            "",
            f"- Selection method: {topic_selection.get('selection_method', 'unknown')}",
            f"- Trend score: {topic_selection.get('trend_score', 'not applicable')}",
            f"- Supporting headlines: {topic_selection.get('headline_count', 0)}",
            f"- Independent publishers: {topic_selection.get('publisher_count', 0)}",
            "",
            "Headlines are discovery signals only; scientific claims are verified separately against research and primary sources.",
        ]
        with open(summary_path, "a", encoding="utf-8") as summary_file:
            summary_file.write("\n".join(summary) + "\n")
    print(
        f"SUCCESS: topic={topic!r}; {len(data['scenes'])} scenes, "
        f"{data['narration_word_count']} words, model={model}; "
        f"topic decision saved to output/topic_selection.json; "
        f"script saved to {script_path} and output/video_metadata.json",
        flush=True,
    )


if __name__ == "__main__":
    main()
