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
from research_relevance import filter_relevant_scholarly_records

OUT = Path("output")
REQUESTED_TOPIC = os.environ.get("VIDEO_TOPIC", "").strip()
API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_QUOTA_EXHAUSTED = os.environ.get("AI_QUOTA_EXHAUSTED", "false").strip().lower() == "true"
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


SCRIPT_PROFILE = os.environ.get("SCRIPT_PROFILE", "standard").strip().lower()
if SCRIPT_PROFILE == "ultra_short":
    MIN_WORDS, MAX_WORDS, EXPECTED_SCENES = 20, 40, 2
    SCENE_MIN_WORDS, SCENE_MAX_WORDS = 9, 20
elif SCRIPT_PROFILE == "compact":
    MIN_WORDS, MAX_WORDS, EXPECTED_SCENES = 42, 72, 4
    SCENE_MIN_WORDS, SCENE_MAX_WORDS = 9, 18
else:
    MIN_WORDS, MAX_WORDS, EXPECTED_SCENES = 95, 110, 7
    SCENE_MIN_WORDS, SCENE_MAX_WORDS = 12, 17


def make_genai_client() -> genai.Client:
    """Use a hard HTTP deadline so a stalled Gemini request cannot stall Actions."""
    return genai.Client(api_key=API_KEY, http_options=types.HttpOptions(timeout=35_000))


TOPIC_HISTORY_FILE = Path(
    os.environ.get("TOPIC_HISTORY_FILE", ".cache/topic_history.json")
)


def discover_trending_topic(
    client: genai.Client | None,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    global GEMINI_QUOTA_EXHAUSTED
    """Select a fresh, evidence-backed topic from multiple independent science feeds."""
    headlines = fetch_recent_headlines()
    history = load_topic_history(TOPIC_HISTORY_FILE)
    candidates: list[dict[str, Any]] = []
    selection_method = "deterministic multi-feed RSS clustering"

    topic_call_budget = max(0, min(1, int(os.environ.get("GEMINI_TOPIC_MAX_CALLS", "0"))))
    if client is not None and topic_call_budget > 0 and not GEMINI_QUOTA_EXHAUSTED:
        # The RSS collector sorts all subject areas together by publication
        # time. A 48-item prefix can hide later AI/chips/robotics feeds behind
        # a burst of space or general-science headlines, so give the editor a
        # broad evidence window while preserving the original IDs.
        compact_headlines = [
            {
                "id": item["id"],
                "title": item["title"],
                "publisher": item["publisher"],
                "published": item["published"],
                "science_feed": item["feed"],
            }
            for item in headlines[:120]
        ]
        prompt = (
            "You are a science-news editor choosing candidate stories for an accurate 60-second "
            "documentary. The records below are Google News RSS discovery signals, not scientific "
            "proof and not search-volume statistics.\n"
            "Return JSON only in this schema: "
            '{"candidates":[{"topic":"specific, neutral topic","reason":"one sentence",'
            '"headline_ids":[0,3,8]}]}.\n'
            "Return up to eight candidates. Look across ALL provided feeds, not only the "
            "first headlines. Deliberately consider multiple editorial areas: space/astronomy, "
            "AI and software, chips/computing, robotics, cybersecurity, biotech/medicine, "
            "climate/energy, quantum/physics and consumer technology. Do not force a space topic. "
            "Each candidate MUST cite at least two different headline IDs from at least two "
            "different publishers, both from recognised science, technology or mainstream "
            "news sources. Use only IDs present below. "
            "The topic must be directly grounded in those headlines and name at least two "
            "concrete event/discovery details beyond shared organisation, mission, place or "
            "instrument names. Avoid generic umbrella topics. Make every cited headline directly "
            "relevant to those specific details. It must be suitable for a general-audience "
            "science/technology documentary. Avoid celebrity, politics, product promotion, "
            "unverified health advice, predictions presented as results, and sensational claims. "
            "Prefer a substantive discovery or development with a clear scientific question. "
            "Do not invent facts, metrics, or supporting headlines.\n\n"
            + json.dumps(compact_headlines, ensure_ascii=False, indent=2)
        )
        for model in SCRIPT_MODELS[:1]:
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
                        GEMINI_QUOTA_EXHAUSTED = True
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
    decision["gemini_quota_exhausted"] = bool(GEMINI_QUOTA_EXHAUSTED)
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
        "On Christmas Eve, two astronauts worked outside the station to prepare a vital cooling-system repair.",
        "Anil Menon and Joshua Kutryk spent six hours and twenty minutes in space.",
        "They targeted a failed pump in an ammonia loop that carries heat away.",
        "Two of four fluid lines came free, but a stuck clamp blocked another connection.",
        "The crew disconnected three cables, loosened pump bolts, and moved a grapple bar.",
        "Engineers will review the photos; the spare pump has not been installed.",
        "NASA plans another spacewalk no earlier than December twenty-seventh; the station's other cooling loop still operates.",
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

    # OpenAlex ranks general semantic similarity; a result can still be a
    # false positive for a very specific story. Only retain abstracts that
    # substantively match the selected topic before using them as evidence.
    sources, rejected_titles = filter_relevant_scholarly_records(topic, sources)
    for rejected_title in rejected_titles:
        print(
            f"OPENALEX TOPIC-RELEVANCE REJECT: {rejected_title[:150]}",
            flush=True,
        )
    print(
        f"OpenAlex topic relevance: {len(sources)} accepted, "
        f"{len(rejected_titles)} rejected for {topic!r}.",
        flush=True,
    )

    if not sources:
        raise RuntimeError(
            f"OpenAlex returned no topic-relevant abstracts for '{topic}'. "
            "The workflow must use primary-source Google Search grounding or stop; "
            "unrelated papers are not a fallback."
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


def is_factory_robotics_topic(topic: str) -> bool:
    """Identify factory-focused robotics stories that must not drift into generic AI scenes."""
    text = str(topic or "").lower()
    return "robot" in text and any(
        term in text for term in ("factory", "manufactur", "industrial", "schaeffler", "humanoid", "europe")
    )


def validate_factory_robotics_alignment(data: dict[str, Any]) -> None:
    """Every scene and shot in a factory-robotics story must stay visibly about robots at work."""
    scene_terms = (
        "robot", "robotic", "humanoid", "actuator", "factory", "manufactur",
        "assembly", "industrial automation", "production line",
    )
    shot_terms = (
        "robot", "robotic", "humanoid", "actuator", "machine tending",
        "assembly line", "production line", "factory automation",
    )
    for scene_no, scene in enumerate(data.get("scenes", []), 1):
        scene_text = " ".join(str(scene.get(key, "")) for key in (
            "narration", "visual_direction", "fact_note"
        )).lower()
        if not any(term in scene_text for term in scene_terms):
            raise ValueError(
                f"Scene {scene_no} drifts away from the selected factory-robotics story."
            )
        for shot_no, shot in enumerate(scene.get("shots", []), 1):
            # Validate the actual search query independently. A relevant visual_prompt
            # must not be allowed to hide an unrelated search query (for example,
            # cloud-computing footage inserted into a factory-robotics storyboard).
            for field in ("search_query", "visual_prompt"):
                shot_text = str(shot.get(field, "")).lower()
                if not any(term in shot_text for term in shot_terms):
                    raise ValueError(
                        f"Scene {scene_no}, shot {shot_no} is off-topic: {field} must "
                        "show a robot, actuator, machine-tending task, factory automation "
                        "or a robotic production line."
                    )


def validate_script(data: dict[str, Any], topic: str = "", *, max_words: int | None = None) -> int:
    for key in ("title", "hook", "description", "scenes", "tags"):
        if key not in data:
            raise ValueError(f"Script is missing required field: {key}")
    scenes = data["scenes"]
    if not isinstance(scenes, list) or len(scenes) != EXPECTED_SCENES:
        raise ValueError(f"The {SCRIPT_PROFILE} storyboard must contain exactly {EXPECTED_SCENES} scenes")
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
    effective_max_words = MAX_WORDS if max_words is None else max_words
    if effective_max_words < MIN_WORDS:
        raise ValueError(f"max_words must be at least {MIN_WORDS}")
    if not MIN_WORDS <= count <= effective_max_words:
        raise ValueError(f"Narration word count is {count}; target is {MIN_WORDS}-{effective_max_words}")
    if not isinstance(data["tags"], list):
        raise ValueError("tags must be a JSON array")
    data["tags"] = [str(tag).strip() for tag in data["tags"] if str(tag).strip()][:15]
    if topic and is_factory_robotics_topic(topic):
        validate_factory_robotics_alignment(data)
    return count


def _build_hubble_supernova_fallback(topic: str) -> dict[str, Any]:
    """A researched, topic-specific storyboard for the Hubble Type Ia supernova story."""
    narrations = [
        "Hubble spotted a faint blue supernova beside the distant spiral galaxy ESO 480-G11.",
        "It is 2023ONO, a Type Ia explosion involving a compact binary white dwarf system.",
        "Hubble is studying about one hundred such supernovae in ultraviolet, visible, and infrared light.",
        "The goal is comparing their colours and brightness consistently across different wavelengths of light.",
        "Cosmic dust can dim and redden distant light, hiding a supernova's true measured brightness.",
        "Astronomers compare images before and after the explosion fades, isolating the supernova's light.",
        "That calibrated brightness makes Type Ia supernovae standard candles for measuring cosmic distances across the universe.",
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
        "NASA's Roman telescope has released seven first images, previewing a powerful cosmic survey.",
        "Its Carina Nebula mosaic packs about a billion pixels into just nine hours.",
        "Roman also reveals distant galaxy clusters tracing the cosmic web and dark matter.",
        "Its wide field captures at least a hundred times more sky than Hubble at similar sharpness.",
        "A Milky Way core mosaic contains roughly three hundred million stars to track changing objects.",
        "A coronagraph test suppressed a bright star's glare to reveal faint surrounding light.",
        "These commissioning images preview surveys of dark energy, galaxies, and distant planets.",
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
        "Webb sees tiny red lights in the early universe, nicknamed Little Red Dots by astronomers.",
        "These compact, unusually red objects remain a fascinating puzzle to astronomers studying the young cosmos.",
        "One, QSO1, lies behind Abell 2744, whose gravity creates three magnified images.",
        "Webb mapped hydrogen gas moving around it, revealing motion toward and away from us.",
        "That pattern shows orderly rotation around a central black hole of fifty million Suns.",
        "The black hole holds at least two-thirds of QSO1's measured mass, an unusually large share.",
        "One object cannot explain every red dot; more Webb observations must test this emerging idea.",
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


def is_gemini_model_code_theft_topic(topic: str) -> bool:
    """Recognize this Google/Gemini model-code intrusion across headline wordings.

    Trend selection may return a publisher headline that says "Google's AI code"
    without repeating the Gemini product name. Route that clearly criminal/code-
    theft wording to the already verified Google + Reuters + AP storyboard rather
    than sending it into quota-dependent general research.
    """
    value = re.sub(r"[^a-z0-9]+", " ", str(topic).lower()).strip()
    words = set(value.split())
    has_google_ai = bool(words & {"google", "gemini"}) and bool(words & {"ai", "artificial"})
    has_model_name = "gemini" in words
    has_code = bool(words & {"code", "codes", "model", "models", "source"})
    has_incident = bool(words & {
        "theft", "steal", "steals", "stealing", "stole", "stolen",
        "hacker", "hackers", "hacked", "hacking", "attacker", "attackers",
        "intrusion", "breach", "exfiltration", "cyberattack",
    })
    return (has_model_name or has_google_ai) and has_code and has_incident


def _build_gemini_model_code_theft_fallback(topic: str) -> dict[str, Any]:
    """Google-primary-source storyboard; keep reported facts separate from unknown scope."""
    sources = [
        {
            "title": "Google — Unauthorized exfiltration from a testing environment",
            "year": "2026-12-29",
            "authors": "Heather Adkins, VP Security Engineering; Chris Betz, CISO Google Cloud",
            "type": "Google primary-source security disclosure",
            "url": "https://blog.google/innovation-and-ai/technology/safety-security/unauthorized-exfiltration-testing-environment/",
        },
        {
            "title": "Reuters — What we know about the hack that hit Google's AI models",
            "year": "2026-12-30",
            "authors": "Reuters",
            "type": "Independent reporting",
            "url": "https://www.reuters.com/business/what-we-know-about-hack-that-hit-googles-ai-models-2026-12-30/",
        },
        {
            "title": "Associated Press — Hacker stole Gemini 4 AI code in Christmas intrusion, Google says",
            "year": "2026-12-30",
            "authors": "The Associated Press",
            "type": "Independent reporting",
            "url": "https://apnews.com/article/a51f30e04f8287febea1b03cefcbf938",
        },
    ]
    narrations = [
        "Google says an intruder copied code from two Gemini 4 models over Christmas.",
        "The intrusion happened December twenty-fourth and twenty-fifth in a cloud testing environment.",
        "Google says a weakness involving an employee credential enabled access to that environment.",
        "The copied code came from Gemini 4 Hydrogen and Gemini 4 Carbon, both publicly available.",
        "Google says it blocked access and found no signs of tampering, insider involvement or user-data access.",
        "It says unreleased models were not accessed, but has not detailed the full scope of stolen code.",
        "The investigation continues; the breach highlights why credentials, model code and isolated test systems need layered protection.",
    ]
    captions = [
        "TWO GEMINI MODELS", "A HOLIDAY INTRUSION", "THE CREDENTIAL WEAKNESS",
        "WHAT CODE WAS COPIED", "WHAT GOOGLE SAYS WAS SAFE",
        "WHAT REMAINS UNKNOWN", "SECURING AI'S CORE",
    ]
    deliveries = ["urgent", "curious", "explanatory", "emphatic", "reflective", "reflective", "warm"]
    directions = [
        "Establish a real data-centre environment as illustrative context; do not suggest it is Google's actual facility or the incident location.",
        "Show a secure cloud testing environment as general B-roll, with clear server-room depth and no company logos.",
        "Show an employee using a second-factor login or security key at a workstation; do not display real credentials or a real account.",
        "Show a software developer workstation with abstract, unreadable source code; it is illustrative, not Google's source code.",
        "Show cybersecurity analysts monitoring multiple network-security dashboards; do not imply the footage depicts Google's response.",
        "Show a digital-forensics analyst reviewing generic system logs and evidence panels; keep the exact scope of copied material explicitly unknown.",
        "Show a physical keycard reader at a secure server-room entrance, then a generic biometric identity-verification scan as a separate security layer; these are illustrative contexts only, not Google's actual controls.",
    ]
    queries = [
        ["data center server racks", "cloud computing data center aisle"],
        ["cloud testing environment server room", "secure cloud infrastructure data center"],
        ["employee access badge reader office security", "employee types secure login with multifactor authentication"],
        ["software developer source code terminal", "computer programmer typing code close up"],
        ["cybersecurity analysts monitoring network security dashboard computers", "security analyst monitoring server network"],
        ["digital forensics analyst reviewing computer system logs", "incident response team monitoring network security screens"],
        ["employee keycard entry secure server room", "biometric identity verification facial recognition security"],
    ]
    sources_by_scene = [
        [sources[0], sources[2]], [sources[0], sources[1]], [sources[0], sources[1]],
        [sources[0], sources[2]], [sources[0], sources[1]], [sources[1], sources[2]],
        [sources[0], sources[1]],
    ]
    facts = [
        "Google's security post dated 29 December 2026 says code from two Gemini 4 model versions was copied during a cyber intrusion. This scene uses generic data-centre B-roll, not footage of the incident.",
        "Google says the intrusion occurred on 24 and 25 December 2026 in a standalone cloud testing environment hosting Gemini models.",
        "Google says the attacker exploited a vulnerability involving an employee credential. The company has not described the exact flaw or a detailed attack path.",
        "Google identifies the affected versions as Gemini 4 Hydrogen and Gemini 4 Carbon, which it describes as widely available models.",
        "Google says its teams blocked access and found no signs of model tampering, insider involvement, or unauthorised access to customer, user or training data. Attribute these findings to Google.",
        "Google says it saw no indication that unreleased models were accessed. Reuters reports that the company did not detail the full scope of copied material; do not claim model weights were stolen.",
        "Google says it is working with law enforcement. The security lesson is general; these visuals do not represent Google's actual systems or response.",
    ]
    scenes: list[dict[str, Any]] = []
    for index, narration in enumerate(narrations):
        shots = []
        for shot_index, query in enumerate(queries[index]):
            shots.append({
                "search_query": query,
                "visual_prompt": (
                    f"Premium documentary B-roll of {query}; portrait 9:16, moving camera, real physical subject, "
                    "strong depth and crisp detail. This is generic illustrative context only, not footage of "
                    "Google's actual facility, systems, employees, attacker or the reported incident. "
                    "No readable code, personal data, logos, text overlays or watermarks."
                ),
                "visual_role": "contextual_ai_security_broll",
            })
        scenes.append({
            "narration": narration,
            "delivery": deliveries[index],
            "caption": captions[index],
            "visual_direction": directions[index],
            "fact_note": facts[index] + " Sources: " + " ; ".join(item["url"] for item in sources_by_scene[index]),
            "shots": shots,
        })

    data = {
        "title": "A Hacker Stole Code From Two Gemini Models — What We Know",
        "hook": "Google says code from two Gemini 4 models was copied during a Christmas-period intrusion.",
        "description": (
            "Google disclosed on 29 December 2026 that an attacker copied code from versions of Gemini 4 Hydrogen "
            "and Gemini 4 Carbon after accessing a standalone cloud testing environment on 24–25 December. "
            "Google says access was blocked and it found no evidence of model tampering or unauthorised access "
            "to customer, user or training data. The full scope of copied material remains undisclosed."
        ),
        "tags": [
            "Google Gemini", "Gemini 4", "AI security", "cybersecurity",
            "source code theft", "cloud security", "data protection",
            "technology news", "Beyond Tomorrow",
        ],
        "scenes": scenes,
        "generation_model": "Google-primary-source Gemini code-theft editorial fallback",
        "research_sources": sources,
    }
    count = validate_script(data, topic=topic)
    data["narration_word_count"] = count
    print(
        f"Gemini code-theft fallback validated: {count} words, Google primary disclosure + "
        "Reuters and AP reporting; scope limitations retained.",
        flush=True,
    )
    return data


def _build_europe_factory_robotics_fallback(
    topic: str,
    sources: list[dict[str, str]],
) -> dict[str, Any]:
    """A source-linked, tightly on-topic storyboard for Europe's industrial humanoid-robot strategy."""
    reuters_url = (
        "https://www.reuters.com/world/china/europe-bets-factory-know-how-ai-robot-race-against-us-china-2026-12-23/"
    )
    schaeffler_url = (
        "https://www.schaeffler.com/en/investor-relations/events-publications/"
        "ir-releases/ir_releases_detail.jsp?id=88159810"
    )
    humanoid_url = (
        "https://thehumanoid.ai/humanoid-secures-landmark-deal-with-schaeffler-to-deploy-thousands-of-humanoid-robots/"
    )
    first_party_sources = [
        {
            "title": "Reuters — Europe bets on factory know-how in AI robot race against US, China",
            "year": "2026",
            "authors": "Supantha Mukherjee, Paul Sandle and Toby Sterling",
            "type": "recent independent news reporting; updated deployment status and funding comparison",
            "url": reuters_url,
        },
        {
            "title": "Schaeffler and Humanoid enter strategic technology partnership",
            "year": "2026",
            "authors": "Schaeffler Group",
            "type": "first-party company announcement; actuator supply and factory integration",
            "url": schaeffler_url,
        },
        {
            "title": "Humanoid secures deployment and supply agreement with Schaeffler",
            "year": "2026",
            "authors": "Humanoid",
            "type": "first-party company announcement; phased industrial deployment programme",
            "url": humanoid_url,
        },
    ]
    source_records = [dict(item) for item in sources if isinstance(item, dict)]
    existing_urls = {
        str(item.get("url", "")).strip()
        for item in source_records
        if str(item.get("url", "")).strip()
    }
    for item in first_party_sources:
        if item["url"] not in existing_urls:
            source_records.append(item)

    narrations = [
        "Forget robot backflips. Europe's bet is whether these machines can work on real factory floors.",
        "At Humanoid's London centre, a wheeled robot picks up metal cylinders and places them on a tray.",
        "Reuters reports trials at two Schaeffler sites in Germany are planned for January 2027.",
        "The target is reliable work for sixteen hours each day, tested over three to six months.",
        "Schaeffler supplies actuators, the joint-moving parts; Bosch handles contract manufacturing.",
        "Factory data, customers and suppliers give Europe a practical route from prototypes to production.",
        "Europe's eight-month robotics funding was three billion dollars—seven in America, eleven in China.",
    ]
    captions = [
        "NOT JUST SHOWS", "PICK AND PLACE", "JANUARY 2027 TRIALS",
        "THE 16-HOUR TEST", "THE MOVING JOINTS", "FACTORY KNOW-HOW",
        "THE FUNDING GAP",
    ]
    deliveries = [
        "curious", "wonder", "explanatory", "emphatic",
        "explanatory", "reflective", "urgent",
    ]
    directions = [
        "Establish a modern production floor where industrial robots repeatedly handle real components; avoid robot dance or showreel footage.",
        "Illustrate a wheeled industrial robot performing a metal-part pick-and-place task; do not imply stock footage is the specific Humanoid prototype.",
        "Show automotive supplier production cells and industrial robots working inside a real manufacturing facility.",
        "Show a robot repeating a precise pick-and-place or machine-tending task, emphasising consistent operation rather than speed.",
        "Show a close mechanical view of a robot actuator, rotary joint or gearbox being assembled or tested.",
        "Show robots, component handling and automated stations integrated into a working factory production line.",
        "Close on a wide manufacturing line with industrial robots working; the funding comparison is a reported 2026 snapshot, not a prediction.",
    ]
    queries = [
        [
            "industrial humanoid robot factory assembly line",
            "robotic arm handling metal parts manufacturing plant",
        ],
        [
            "industrial robot picking metal cylinders placing tray",
            "wheeled industrial robot handling metal parts factory",
        ],
        [
            "German automotive supplier factory industrial robots",
            "automotive parts manufacturing robotic production cell",
        ],
        [
            "industrial robot repeated pick and place factory",
            "factory robot machine tending metal components",
        ],
        [
            "robot actuator rotary joint gearbox close up",
            "robotics actuator servo motor component manufacturing",
        ],
        [
            "factory automation robots automotive assembly line",
            "industrial robots handling parts production station",
        ],
        [
            "humanoid industrial robots working factory production",
            "industrial robot arms manufacturing production line",
        ],
    ]
    fact_notes = [
        f"Reuters, published 23 December 2026: European companies are betting on factory expertise and industrial partnerships, but this is a strategy under test, not proof that Europe has won. Source: {reuters_url}",
        f"Reuters describes a wheeled robot at Humanoid's London training centre picking up metal cylinders and placing them on a tray. Stock visuals are illustrative, not verified footage of that exact prototype. Source: {reuters_url}",
        f"Status as reported by Reuters on 23 December 2026: deployments at two Schaeffler sites in Germany were planned to begin in January 2027. This is a future plan as of the report date, not a completed deployment. Source: {reuters_url}",
        f"Reuters reports the planned programme is intended to test reliable operation for 16 hours per day over three to six months. This is a target/test period, not a proven performance result. Source: {reuters_url}",
        f"Reuters reports Bosch provides contract manufacturing and Schaeffler supplies actuators. Schaeffler's 13 January 2026 announcement confirms its actuator partnership with Humanoid. Sources: {reuters_url} ; {schaeffler_url}",
        f"Reuters describes Europe's existing factories, suppliers, customers and production data as a practical advantage for training and testing industrial robots. Schaeffler also describes integrating humanoids into production environments. Sources: {reuters_url} ; {schaeffler_url}",
        f"Reuters cites about $3 billion in European robotics funding in the first eight months of 2026, versus $7 billion in the US and $11 billion in China. These are reported period totals, not full-year figures. Source: {reuters_url}",
    ]

    scenes: list[dict[str, Any]] = []
    for index, narration in enumerate(narrations):
        shot_list = []
        for query in queries[index]:
            shot_list.append({
                "visual_prompt": (
                    f"Illustrative documentary stock footage of {query}; "
                    "show the actual robot, actuator or factory process named in the query; "
                    "cinematic natural industrial lighting, vertical 9:16 composition, "
                    "clear moving subject, sharp detail, no text, logos or watermarks. "
                    "Do not present this as footage of a named company's exact prototype."
                ),
                "search_query": query,
            })
        scenes.append({
            "narration": narration,
            "delivery": deliveries[index],
            "caption": captions[index],
            "visual_direction": directions[index],
            "fact_note": fact_notes[index],
            "shots": shot_list,
        })

    data = {
        "title": "Europe's Robot Bet: Can They Work the Factory Floor?",
        "hook": narrations[0],
        "description": (
            "Europe is betting its industrial know-how can help make AI-powered robots useful in real factories. "
            "The reported Schaeffler trials were planned for January 2027; illustrative stock visuals are not "
            "actual footage of Humanoid's prototype or those planned deployments."
        ),
        "tags": [
            "industrial robotics", "humanoid robots", "factory automation",
            "Schaeffler", "Humanoid", "robot actuators", "AI robotics",
            "manufacturing", "Beyond Tomorrow",
        ],
        "scenes": scenes,
        "generation_model": "Reuters-and-company-source robotics fallback",
        "research_sources": [
            {key: value for key, value in item.items() if key != "abstract"}
            for item in source_records
        ],
    }
    count = validate_script(data, topic=topic)
    data["narration_word_count"] = count
    print(
        f"Using topic-specific Europe factory-robotics storyboard: {count} words; "
        "Reuters status and first-party company claims are explicitly distinguished.",
        flush=True,
    )
    return data



def is_hbm4e_topic(topic: str) -> bool:
    """Recognize the current HBM4E mass-production story without matching generic AI topics."""
    value = re.sub(r"[^a-z0-9]+", " ", str(topic).lower()).strip()
    has_hbm4e = "hbm4e" in value
    has_mass_production = "mass production" in value or "mass producing" in value
    has_high_bandwidth_memory = "high bandwidth memory" in value
    return has_hbm4e or (has_mass_production and has_high_bandwidth_memory)


def _build_hbm4e_fallback(topic: str) -> dict[str, Any]:
    """Source-specific HBM4E fallback; clearly separate company claims from shipment status."""
    sources = [
        {
            "title": "SK hynix — Completes Development and Begins Mass Production of HBM4E",
            "year": "2026",
            "authors": "SK hynix",
            "type": "Company primary-source announcement",
            "url": "https://news.skhynix.com/en/mass-production-hbm4e/",
            "abstract": (
                "SK hynix announced on December 27, 2026 that it had begun mass production of its "
                "eight-high HBM4E product with 32 gigabytes of capacity. The configuration vertically "
                "stacks eight 32-gigabit DRAM dies and uses a 12-nanometre base die and Advanced MR-MUF "
                "packaging. SK hynix reports data rates above 16 gigabits per second per pin and more "
                "than 20 percent better power efficiency than HBM4. These performance figures are "
                "company-reported claims."
            ),
        },
        {
            "title": "Reuters — SK Hynix starts HBM4E chip production as Samsung rivalry intensifies",
            "year": "2026",
            "authors": "Hyunjoo Jin and Cynthia Kim / Reuters",
            "type": "Independent news report",
            "url": "https://www.reuters.com/world/asia-pacific/sk-hynix-starts-hbm4e-chip-production-samsung-rivalry-intensifies-2026-12-27/",
            "abstract": (
                "Reuters reported on December 27, 2026 that SK hynix had begun production of its "
                "eight-layer HBM4E chips. The company did not specify when customer supply would begin. "
                "Reuters cited analyst commentary that early output was likely intended for customer "
                "qualification rather than immediate large-volume shipments."
            ),
        },
        {
            "title": "Yonhap — SK hynix begins mass production of HBM4E",
            "year": "2026",
            "authors": "Kim Eun-jung / Yonhap News Agency",
            "type": "Independent news report",
            "url": "https://en.yna.co.kr/view/AEN20261227000500320",
            "abstract": (
                "Yonhap reported on December 27, 2026 that SK hynix had begun mass producing an "
                "eight-layer HBM4E chip with 32 gigabytes of capacity and data rates of at least "
                "16 gigabits per second per pin. The company said it expected early production to "
                "accelerate qualification with global customers."
            ),
        },
    ]
    narrations = [
        "Fast AI chips still wait for data. High-bandwidth memory helps keep processors supplied.",
        "HBM stacks DRAM dies vertically beside a processor, creating a wide, fast data path.",
        "On December twenty-seventh, SK hynix said HBM4E had entered mass production. That is not a customer shipment.",
        "Its eight-high version holds thirty-two gigabytes, with a twelve-nanometre base die beneath the stack.",
        "SK hynix reports over sixteen gigabits per second per pin and over twenty percent better power efficiency. These are company-reported figures.",
        "Reuters noted that SK hynix had not announced a customer shipment timetable. Qualification comes next.",
        "AI is also a memory race: move data faster while using less power. Follow Beyond Tomorrow.",
    ]
    captions = [
        "AI'S MEMORY RACE", "STACKED FOR SPEED", "HBM4E IS HERE",
        "EIGHT LAYERS", "SPEED AND EFFICIENCY", "PRODUCTION ISN'T SHIPMENTS",
        "THE MEMORY CHALLENGE",
    ]
    deliveries = ["curious", "explanatory", "urgent", "wonder", "emphatic", "reflective", "warm"]
    visual_specs = [
        (
            "Open on a clearly visible physical HBM memory package beside an AI accelerator package; macro camera move reveals the two distinct components.",
            [
                ("HBM memory stack beside AI accelerator chip package macro", "Photorealistic macro documentary reconstruction of a high-bandwidth memory stack mounted beside an AI accelerator package; show distinct physical silicon packages, substrate and fine connections, with one clear focal object and dramatic cleanroom lighting."),
                ("High bandwidth memory semiconductor package close up", "Tight macro view of a real-looking stacked memory package beside an accelerator die; sharply defined silicon layers and believable scale, no server racks or generic CPU pins."),
            ],
            sources[0]["url"],
        ),
        (
            "Show the physical HBM construction: several thin rectangular DRAM dies stacked vertically above a base die, with a precise lateral move across the layers.",
            [
                ("Vertically stacked DRAM dies high bandwidth memory package", "Photorealistic microscope-level reconstruction of multiple thin rectangular DRAM silicon dies stacked vertically into one HBM package; each layer visibly distinct, precise alignment, realistic semiconductor materials."),
                ("HBM stacked memory die bonding cleanroom", "A precision semiconductor packaging workstation bonding stacked DRAM dies; macro lens, real tools secondary, the vertical memory stack remains unmistakable."),
            ],
            sources[0]["url"],
        ),
        (
            "Move from a real reflective semiconductor wafer to a close shot of rectangular memory dies arranged across its surface.",
            [
                ("DRAM memory wafer inspection semiconductor cleanroom", "A real circular reflective silicon memory wafer with a precise grid of rectangular DRAM dies under a cleanroom inspection light; detailed wafer surface, documentary optics."),
                ("Semiconductor memory die wafer macro inspection", "Extreme close-up of individual rectangular memory dies on a reflective silicon wafer, technician and inspection equipment only as secondary context."),
            ],
            sources[0]["url"],
        ),
        (
            "Reveal the eight-layer package as a physical stack, then show the larger base die and substrate beneath it.",
            [
                ("Eight layer stacked DRAM memory chip package macro", "A physically plausible eight-layer high-bandwidth memory stack: eight ultra-thin rectangular silicon DRAM dies vertically stacked above a visibly separate base die and package substrate; no labels or numbers."),
                ("3D stacked memory base die interposer packaging", "Macro documentary reconstruction of vertically stacked DRAM silicon dies joined to a base die and interposer, showing fine-pitch connections and realistic package scale."),
            ],
            sources[0]["url"],
        ),
        (
            "Show the fine-pitch connections and a memory test station to make the speed and power-efficiency claims tangible without inventing numerical graphics.",
            [
                ("HBM memory package fine pitch micro bump connections macro", "Extreme macro of fine-pitch micro-bump connections between stacked DRAM dies and a silicon base die; realistic metallurgy, crisp focus and restrained highlights."),
                ("Semiconductor memory chip validation probe station", "A real semiconductor memory package being electrically tested on precision probe equipment in a cleanroom; documentary close-up, no readable screens or company logos."),
            ],
            sources[0]["url"],
        ),
        (
            "Show qualification testing: one package is placed into a precision test fixture while equipment verifies its operation.",
            [
                ("HBM memory chip customer qualification test fixture", "A high-bandwidth memory package mounted in a precise semiconductor qualification test fixture, cleanroom setting and real physical connections, no readable labels."),
                ("DRAM package electrical validation semiconductor test bench", "Close documentary view of semiconductor engineers testing a memory package with an automated test station; memory chip remains the focal subject."),
            ],
            sources[1]["url"],
        ),
        (
            "End on a premium hero macro of an assembled HBM stack beside the accelerator package; a gentle camera pull-back communicates the system-level role.",
            [
                ("HBM stacked DRAM memory package integrated AI accelerator hero", "Premium hero macro reconstruction of a high-bandwidth memory stack integrated beside an AI accelerator die on a silicon interposer; realistic physical package with sharply visible layers."),
                ("AI accelerator HBM memory stack assembled semiconductor package", "Cinematic product-style documentary close-up of an assembled accelerator and HBM memory package, clear silicon stack, natural reflections, no logos or fantasy circuitry."),
            ],
            sources[0]["url"],
        ),
    ]
    scenes: list[dict[str, Any]] = []
    for index, narration in enumerate(narrations):
        direction, shots_spec, _source_url = visual_specs[index]
        source = sources[0] if index not in (5,) else sources[1]
        shots = [
            {
                "search_query": query,
                "visual_prompt": prompt + (
                    " Portrait 9:16, cinematic macro science documentary, sharp real-world materials, "
                    "clear focal subject, physically plausible, no text, labels, logos or watermark. "
                    "Conceptual reconstruction, not a photograph of the exact commercial HBM4E product."
                ),
            }
            for query, prompt in shots_spec
        ]
        note = (
            f"Source: {source['title']} — {source['url']}. "
            f"{source['abstract']} "
            "The HBM4E performance figures are attributed to SK hynix; no customer shipment date is inferred."
        )
        scenes.append({
            "narration": narration,
            "delivery": deliveries[index],
            "caption": captions[index],
            "visual_direction": direction,
            "fact_note": note,
            "shots": shots,
        })

    data = {
        "title": "HBM4E: The Memory Powering the AI Race",
        "hook": "An AI chip can be incredibly fast and still waste time waiting for data.",
        "description": (
            "SK hynix announced on December 27, 2026 that it had begun mass production of its "
            "eight-layer HBM4E high-bandwidth memory. The company reports improvements in speed and "
            "power efficiency, while Reuters notes that a customer shipment timetable was not announced. "
            "Performance figures are attributed to the company, not presented as independently measured."
        ),
        "tags": [
            "HBM4E", "high bandwidth memory", "SK hynix", "AI chips",
            "semiconductors", "DRAM", "chip packaging", "AI accelerators",
            "computer hardware", "Beyond Tomorrow",
        ],
        "scenes": scenes,
        "generation_model": "SK hynix and Reuters HBM4E source-specific editorial fallback",
        "research_sources": [
            {key: value for key, value in source.items() if key != "abstract"}
            for source in sources
        ],
    }
    # Keep the source caveat (mass production is not customer shipment) while
    # staying inside the same 95–110 word Short budget as other daily videos.
    # This avoids forcing Edge TTS above the renderer's safe 1.25x tempo ceiling.
    count = validate_script(data)
    data["narration_word_count"] = count
    print(
        f"HBM4E source-specific fallback validated: {count} words, "
        f"{len(sources)} linked sources and 14 package-specific visual searches.",
        flush=True,
    )
    return data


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
    if is_hbm4e_topic(topic):
        return _build_hbm4e_fallback(topic)
    if is_factory_robotics_topic(topic):
        return _build_europe_factory_robotics_fallback(topic, sources)

    topic_terms = _fallback_topic_terms(topic, sources)
    topic_phrase = " ".join(topic.split()[:7]) or "this scientific development"
    topic_core = " ".join(topic_terms[:3])
    source_records = sources or []
    narrations = [
        f"Here is the question behind {topic_phrase}: what does the evidence show, and what remains unknown?",
        f"Researchers examine {topic_core} through measurements that can be checked and repeated.",
        f"The key is observing how {topic_core} behaves, changes, or interacts under measurable conditions.",
        "Different instruments reveal different parts of the process; no single image tells the whole story.",
        "When observations agree, confidence grows; when they differ, scientists test their assumptions.",
        "Every result has limits: instruments have uncertainty, samples can be incomplete, and findings need testing.",
        f"The next breakthrough depends on better evidence about {topic_core}, not the loudest headline. Follow Beyond Tomorrow.",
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
    topic_guardrail = ""
    if is_hbm4e_topic(topic):
        topic_guardrail = """
HBM4E / HIGH-BANDWIDTH MEMORY STORY LOCK:
- Keep every scene specifically about stacked DRAM dies, HBM packages, silicon base dies,
  interposers, wafer fabrication, memory packaging, electrical qualification or AI accelerators.
- When describing HBM4E, state that SK hynix announced mass production on December 27, 2026.
- Attribute the >16 Gbps-per-pin and >20% power-efficiency figures to SK hynix.
- Distinguish mass production from customer qualification and broad shipment timing; do not invent
  customer names, delivery dates, yields, market share or performance tests.
- Do not substitute generic server racks, generic CPUs, graphics cards, green PCBs or robot footage.
"""
    elif is_factory_robotics_topic(topic):
        topic_guardrail = """
FACTORY-ROBOTICS STORY LOCK:
- Every scene must remain specifically about industrial robots, humanoid robots,
  factory production, robotic actuators, machine tending, assembly lines or robot testing.
- Every one of the 14 search queries must name a visible robot, robotic arm, actuator,
  machine-tending task, factory automation process or robotic production line.
- Do not introduce cloud computing, server rooms, generic software engineers, office
  corridors, abstract data networks, computer chips or unrelated AI scenes.
- A factory exterior may be used only as one establishing shot; it cannot replace robot footage.
- Clearly distinguish illustrative stock footage from the actual named prototype or trial.
"""
    return f"""
You are the science AND technology documentary writer and storyboard director for Beyond Tomorrow.
The channel covers the full world of current science and technology: artificial intelligence,
semiconductors and computing, robotics, cybersecurity, consumer technology, biotechnology,
medicine, quantum science, physics, energy, climate, astronomy, space exploration and other
important discoveries. Do not default to NASA or space unless that is the selected story.
Create one original, accurate, visually specific, highly engaging vertical documentary short.

TOPIC: {topic}
{topic_guardrail}
TARGET LENGTH: {MIN_WORDS}-{MAX_WORDS} spoken words.
STRUCTURE: exactly {EXPECTED_SCENES} scenes, exactly 2 distinct shots in every scene.
AUDIENCE: curious general viewers. Language: clear, vivid, intelligent, never childish.

RESEARCH PACK (use this as the factual basis; do not invent papers or findings):
{source_text}

STORY RULES:
- The first sentence must create curiosity in the first 1-2 seconds, without false clickbait.
- Create a story arc: hook, central question, mechanism, evidence/example, consequence,
  caveat or uncertainty, memorable takeaway and subtle follow invitation.
- Distinguish established evidence from theory, speculation and future possibility.
- Do not state a paper proves more than its abstract supports.
- When the selected topic is current news, use the newest independently reported event status in
  the research pack. Compare the article publication date with the date the event happened.
  Never reuse an older mission or product-status fallback for a newer headline.
- Do not say a device, chip, mission, result or product has shipped, launched, been installed,
  or entered mass production unless the research pack directly supports that exact status.
- Each factual scene must include a fact_note and the relevant source title/URL.
- Do not invent statistics, dates, scientists, experiments or quotations.
- Total spoken narration must be {MIN_WORDS}-{MAX_WORDS} words.
- Each of the {EXPECTED_SCENES} scenes must contain approximately {SCENE_MIN_WORDS}-{SCENE_MAX_WORDS} spoken words.
- Count narration words carefully before returning JSON.
- Never pad the narration to reach an arbitrary length; every sentence must advance the story.
- Captions must be 2-5 short words, not full sentences.
- Make both shots in each scene visually different: change framing, subject, setting,
  camera angle, scale or visual event. Do not repeat the same prompt with synonyms.
- CRITICAL VISUAL MATCH: every shot must illustrate the exact spoken sentence or a specific
  concrete noun/action in that scene's narration. The viewer must be able to see the thing being
  described while hearing that line. Do not use generic space, laboratory, scientist, rocket,
  telescope, circuit-board, computer or robot footage unless that exact subject is being discussed.
- For technology: show the named class of chip, device, robot, interface, material or process;
  do not replace a specific HBM stack with a generic gaming GPU, or a specific robot with a
  random factory arm. Use a clearly identified conceptual reconstruction only when a real image
  cannot show the mechanism, and never present that reconstruction as real footage.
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
    global GEMINI_QUOTA_EXHAUSTED
    if not API_KEY:
        raise RuntimeError(
            "GEMINI_API_KEY is unavailable; continuing with linked-source research and "
            "the deterministic editorial fallback where sufficient evidence exists."
        )
    if GEMINI_QUOTA_EXHAUSTED:
        raise RuntimeError("Gemini quota was exhausted earlier in this production run; no more Gemini requests will be made.")
    max_calls = max(0, min(2, int(os.environ.get("GEMINI_SCRIPT_MAX_CALLS", "0"))))
    if max_calls <= 0:
        raise RuntimeError("Gemini script generation is disabled by the explicit per-run AI budget.")
    calls_made = 0
        raise RuntimeError(
            "GEMINI_API_KEY is unavailable; continuing with linked-source research and "
            "the deterministic editorial fallback where sufficient evidence exists."
        )

    client = make_genai_client()
    base_prompt = make_prompt(topic, sources)
    last_error = None

    try:
        for model in SCRIPT_MODELS[:1]:
            for attempt in range(1, 3):
                if calls_made >= max_calls:
                    raise RuntimeError(f"Gemini script-generation budget exhausted ({calls_made}/{max_calls} calls).")
                try:
                    print(
                        f"Generating with {model}, attempt {attempt}/2",
                        flush=True
                    )

                    calls_made += 1
                    response = client.models.generate_content(
                        model=model,
                        contents=base_prompt,
                        config={"response_mime_type": "application/json"}
                    )

                    if not response or not response.text:
                        raise RuntimeError("Gemini returned an empty response.")

                    data = extract_json(response.text)

                    try:
                        count = validate_script(data, topic=topic)
                    except ValueError as validation_error:
                        print(
                            f"Repairing invalid script: {validation_error}",
                            flush=True
                        )

                        repair_prompt = f"""
Rewrite the following science documentary script.

TOPIC: {topic}

STRICT REQUIREMENTS:
- Exactly {EXPECTED_SCENES} scenes.
- Exactly 2 distinct shots per scene.
- Total narration: {MIN_WORDS}-{MAX_WORDS} words.
- Each scene: concise spoken narration matched to the selected duration profile.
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
{("- Keep every scene and both shots tightly on industrial robots, factory production, actuators or robotic manufacturing; reject any cloud/server/office/network filler. Every search query must name a robot, robotic arm, actuator or factory automation process. " if is_factory_robotics_topic(topic) else "")}
- Return ONLY valid JSON.

RESEARCH:
{json.dumps(sources, ensure_ascii=False)}

INVALID DRAFT:
{json.dumps(data, ensure_ascii=False)}

VALIDATION PROBLEM:
{validation_error}
"""

                        if calls_made >= max_calls:
                            raise RuntimeError("Gemini script repair skipped: per-run call budget exhausted.")
                        calls_made += 1
                        repaired = client.models.generate_content(
                            model=model,
                            contents=repair_prompt,
                            config={"response_mime_type": "application/json"}
                        )

                        if not repaired or not repaired.text:
                            raise RuntimeError("Gemini returned an empty repair.")

                        data = extract_json(repaired.text)
                        count = validate_script(data, topic=topic)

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
                        GEMINI_QUOTA_EXHAUSTED = True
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


def select_compact_story_scenes(
    script: dict[str, Any],
    coverage: dict[str, Any],
) -> list[dict[str, Any]]:
    """Choose a compact story around scenes where reviewed live footage actually survived QA."""
    original_scenes = script.get("scenes", [])
    coverage_scenes = {
        int(item.get("scene_no", 0)): item
        for item in coverage.get("scenes", [])
        if isinstance(item, dict)
    }
    ranked_motion = sorted(
        (
            (int(item.get("scene_no", 0)), item)
            for item in coverage_scenes.values()
            if int(item.get("video_beats", 0)) > 0
        ),
        key=lambda pair: (
            int(pair[1].get("video_beats", 0)),
            int(pair[1].get("still_beats", 0)),
        ),
        reverse=True,
    )
    if int(coverage.get("motion_beats", 0)) < 3 or len(ranked_motion) < 3:
        raise RuntimeError(
            "Not enough relevant live-action footage for a safe compact cut: "
            "at least 3 accepted video beats across 3 different scenes are required."
        )

    chosen = [scene_no for scene_no, _ in ranked_motion[:3]]
    closing_scene = len(original_scenes)
    if closing_scene not in chosen:
        chosen.append(closing_scene)
    if len(chosen) < 4:
        for index in range(1, len(original_scenes) + 1):
            if index not in chosen:
                chosen.append(index)
                if len(chosen) == 4:
                    break
    chosen = sorted(chosen[:4])
    if len(chosen) != 4:
        raise RuntimeError("Could not build a four-scene compact story from the reviewed footage.")

    selected: list[dict[str, Any]] = []
    for scene_no in chosen:
        if not 1 <= scene_no <= len(original_scenes):
            raise RuntimeError(f"Visual coverage report references missing scene {scene_no}.")
        scene = dict(original_scenes[scene_no - 1])
        if len(scene.get("shots", [])) != 2:
            raise RuntimeError(f"Selected scene {scene_no} does not contain two reviewed visual beats.")
        coverage_item = coverage_scenes.get(scene_no, {})
        scene["_coverage_video_beats"] = int(coverage_item.get("video_beats", 0))
        scene["_source_scene_no"] = scene_no
        selected.append(scene)
    if sum(int(item.get("_coverage_video_beats", 0)) for item in selected) < 3:
        raise RuntimeError("Selected compact scenes do not retain three accepted moving-video beats.")
    return selected

def is_independent_source_image(shot: dict[str, Any]) -> bool:
    """Return true only for a real image with an item-level third-party/NASA source record."""
    if str(shot.get("kind", "")).lower() != "image":
        return False
    credit = shot.get("credit", {})
    if not isinstance(credit, dict):
        return False
    kind = str(credit.get("type", "")).lower()
    source = str(credit.get("source", "")).lower()
    creator = str(credit.get("creator", "")).strip()
    license_text = str(credit.get("license", "")).strip()
    url = str(credit.get("source_url", "")).strip().lower()
    if not (creator and license_text and url.startswith("https://")):
        return False
    if any(token in " ".join((kind, source)) for token in (
        "ai-generated", "generated image", "original explanatory",
        "original renderer", "illustrative reconstruction",
    )):
        return False
    if "nasa image" in kind and source == "nasa image and video library":
        return url.startswith("https://images.nasa.gov/details/")
    if "wikimedia commons" in kind and source == "wikimedia commons":
        return url.startswith("https://commons.wikimedia.org/wiki/file:")
    if "openverse" in kind or "openverse" in source:
        return url.startswith("https://")
    if "pixabay" in kind or "pixabay" in source:
        return (
            "pixabay.com/" in url
            and any(token in url for token in ("/photos/", "/images/"))
            and creator.lower() not in {"unknown", "pixabay contributor"}
        )
    return False


def select_ultra_short_story_scenes(
    script: dict[str, Any],
    coverage: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build a 2-scene mini story from one reviewed video + three real, credited stills."""
    original_scenes = script.get("scenes", [])
    coverage_scenes = {
        int(item.get("scene_no", 0)): item
        for item in coverage.get("scenes", [])
        if isinstance(item, dict)
    }
    video_scene_candidates = []
    still_scene_candidates = []
    for source_scene_no, item in coverage_scenes.items():
        shots = item.get("shots", [])
        if len(shots) != 2:
            continue
        video_shots = [shot for shot in shots if str(shot.get("kind", "")).lower() == "video"]
        still_shots = [shot for shot in shots if is_independent_source_image(shot)]
        if len(video_shots) >= 1 and len(still_shots) >= 1:
            video_scene_candidates.append((source_scene_no, item))
        if len(still_shots) == 2:
            still_scene_candidates.append((source_scene_no, item))

    selected_pair = None
    for video_scene_no, video_item in sorted(video_scene_candidates):
        for still_scene_no, still_item in sorted(still_scene_candidates):
            if still_scene_no == video_scene_no:
                continue
            if video_scene_no > len(original_scenes) or still_scene_no > len(original_scenes):
                continue
            video_script_scene = original_scenes[video_scene_no - 1]
            still_script_scene = original_scenes[still_scene_no - 1]
            if len(video_script_scene.get("shots", [])) != 2 or len(still_script_scene.get("shots", [])) != 2:
                continue
            selected_pair = (
                (video_scene_no, video_script_scene, video_item),
                (still_scene_no, still_script_scene, still_item),
            )
            break
        if selected_pair:
            break

    if selected_pair is None:
        raise RuntimeError(
            "Not enough reviewed source imagery for an ultra-short cut. It requires one scene "
            "with an accepted live-action clip plus one independently credited still, and a "
            "second scene with two independently credited stills."
        )

    selected: list[dict[str, Any]] = []
    for source_scene_no, source_scene, coverage_item in selected_pair:
        scene = dict(source_scene)
        if len(scene.get("shots", [])) != 2:
            raise RuntimeError(f"Ultra-short source scene {source_scene_no} has no two-shot storyboard.")
        # The visual report is authoritative: retain only the two reviewed exact source shots.
        scene["_source_scene_no"] = source_scene_no
        scene["_coverage_video_beats"] = int(coverage_item.get("video_beats", 0))
        selected.append(scene)

    video_total = sum(int(scene.get("_coverage_video_beats", 0)) for scene in selected)
    still_total = sum(
        1
        for scene in selected
        for shot in coverage_scenes[int(scene["_source_scene_no"])].get("shots", [])
        if is_independent_source_image(shot)
    )
    if video_total < 1 or still_total < 3:
        raise RuntimeError(
            f"Ultra-short visual evidence is insufficient: {video_total} approved video beats "
            f"and {still_total} independent source images; required 1 and 3."
        )
    return selected


def concise_source_narration(scene: dict[str, Any], maximum_words: int = 20) -> str:
    """Keep complete source-grounded sentences, using the original narration where it fits."""
    narration = re.sub(r"\s+", " ", str(scene.get("narration", "")).strip())
    if len(narration.split()) <= maximum_words:
        return narration
    sentences = [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?])\s+", narration)
        if sentence.strip()
    ]
    selected: list[str] = []
    remaining = maximum_words
    for sentence in sorted(sentences, key=lambda value: len(value.split()), reverse=True):
        count = len(sentence.split())
        if count <= remaining:
            selected.append(sentence)
            remaining -= count
    if selected:
        # Put selected sentences back in their original order for clear spoken narration.
        return " ".join(
            sentence for sentence in sentences if sentence in set(selected)
        )
    first = sentences[0] if sentences else narration
    clauses = [
        part.strip()
        for part in re.split(r"[,;:]\s*", first)
        if part.strip()
    ]
    for clause in clauses:
        if 8 <= len(clause.split()) <= maximum_words:
            return clause.rstrip(".!?") + "."
    raise RuntimeError(
        "Could not retain a complete, concise source sentence for the mini Short."
    )



def adapt_script_for_visual_coverage() -> None:
    """Rewrite the seven-scene draft as a four-scene Short after motion coverage is measured."""
    script_path = OUT / "script.json"
    report_path = OUT / "visual_coverage_report.json"
    if not script_path.is_file() or not report_path.is_file():
        raise RuntimeError("Adaptive cut requires both output/script.json and the visual coverage report.")
    original = json.loads(script_path.read_text(encoding="utf-8"))
    coverage = json.loads(report_path.read_text(encoding="utf-8"))
    if coverage.get("reason") != "insufficient_standard_motion_coverage":
        raise RuntimeError("Adaptive cut was not requested for a standard motion-coverage shortfall.")
    if SCRIPT_PROFILE == "ultra_short":
        selected = select_ultra_short_story_scenes(original, coverage)
    else:
        selected = select_compact_story_scenes(original, coverage)
    scene_brief = [
        {
            "source_scene": scene.get("_source_scene_no"),
            "narration": scene.get("narration", ""),
            "caption": scene.get("caption", ""),
            "visual_direction": scene.get("visual_direction", ""),
            "fact_note": scene.get("fact_note", ""),
            "shots": scene.get("shots", []),
            "accepted_video_beats": scene.get("_coverage_video_beats", 0),
        }
        for scene in selected
    ]

    data: dict[str, Any] | None = None
    if API_KEY:
        client = make_genai_client()
        try:
            prompt = f"""
You are editing an already researched science documentary because the full-length cut did not have enough
verified relevant moving footage. Create a genuinely shorter, coherent version instead of padding it with
unrelated footage or making a slideshow.

TOPIC: {original.get("selected_topic", "")}
TARGET: {MIN_WORDS}-{MAX_WORDS} spoken words, exactly {EXPECTED_SCENES} scenes.
Approximate runtime: 15-25 seconds for ultra_short; 30-45 seconds for compact.
VISUAL EVIDENCE: The source scenes below are the only visual beats approved by the initial strict review.
Use exactly the same two shot objects from each corresponding source scene. Do not invent new footage,
new visual searches, or unsupported actions. Preserve their shot prompts and search queries exactly.
Motion requirement: ultra_short retains at least one accepted live-action clip in one scene and
three source-credited still images; compact retains at least three live-action beats spread across
three scenes. Never invent new footage, sources, search queries or factual claims.
STORY: Keep a sharp hook, explain the central event/mechanism, retain the most important evidence or
consequence, and finish with a meaningful takeaway. Remove details that do not fit the shorter cut.
FACTS: Use only the source narration and fact notes below. Do not add dates, names, measurements, or claims.
Write natural, expressive spoken sentences with varied rhythm. Keep each scene concise and directly matched
to its two supplied visuals.

Return JSON only:
{{
  "title": "Short curiosity-driven title under 80 characters",
  "hook": "One short opening hook",
  "description": "Accurate two-sentence description",
  "tags": ["science"],
  "scenes": [
    {{
      "narration": "Concise spoken narration",
      "delivery": "curious",
      "caption": "TWO TO FIVE WORDS",
      "visual_direction": "What the supplied visuals show",
      "fact_note": "Preserved source-linked factual claim",
      "shots": [{{"visual_prompt":"unchanged supplied prompt","search_query":"unchanged supplied query"}}, {{"visual_prompt":"unchanged supplied prompt","search_query":"unchanged supplied query"}}]
    }}
  ]
}}

RESEARCH SOURCE TITLES AND URLS:
{json.dumps(original.get("research_sources", []), ensure_ascii=False)}

APPROVED SOURCE SCENES:
{json.dumps(scene_brief, ensure_ascii=False)}
"""
            for model in SCRIPT_MODELS[:2]:
                try:
                    response = client.models.generate_content(
                        model=model,
                        contents=prompt,
                        config={"response_mime_type": "application/json"},
                    )
                    if not response or not response.text:
                        continue
                    candidate = extract_json(response.text)
                    candidate_scenes = candidate.get("scenes", [])
                    if not isinstance(candidate_scenes, list) or len(candidate_scenes) != EXPECTED_SCENES:
                        continue
                    rewritten: list[dict[str, Any]] = []
                    for index, item in enumerate(candidate_scenes):
                        source_scene = selected[index]
                        revised_scene = dict(item)
                        revised_scene["shots"] = source_scene["shots"]
                        # Keep the already researched claim/source note unchanged;
                        # the shorter narration must not introduce a new factual basis.
                        revised_scene["fact_note"] = str(source_scene.get("fact_note", "")).strip()
                        rewritten.append(revised_scene)
                    data = {
                        **original,
                        "title": str(candidate.get("title", original.get("title", "")))[:79],
                        "hook": str(candidate.get("hook", original.get("hook", ""))),
                        "description": str(candidate.get("description", original.get("description", ""))),
                        "tags": candidate.get("tags", original.get("tags", [])),
                        "scenes": rewritten,
                        "generation_model": f"{model} (visual-coverage adaptive edit)",
                    }
                    validate_script(data)
                    print(f"Compact script rewritten with {model}.", flush=True)
                    break
                except Exception as exc:
                    print(
                        f"Adaptive script rewrite unavailable with {model}: {type(exc).__name__}: {str(exc)[:180]}",
                        flush=True,
                    )
        finally:
            client.close()

    if data is None:
        # Deterministic fallback for ultra_short selects a concise complete source sentence.
        # The original fact note and exact two reviewed source visual prompts are retained.
        fallback_scenes = []
        for scene in selected:
            compact_scene = {
                key: value for key, value in scene.items()
                if not key.startswith("_coverage_") and key != "_source_scene_no"
            }
            if SCRIPT_PROFILE == "ultra_short":
                compact_scene["narration"] = concise_source_narration(scene)
            fallback_scenes.append(compact_scene)
        data = {
            **original,
            "scenes": fallback_scenes,
            "generation_model": (
                "deterministic visual-coverage ultra-short edit"
                if SCRIPT_PROFILE == "ultra_short"
                else "deterministic visual-coverage compact edit"
            ),
        }
        validate_script(data)

    ultra_short = SCRIPT_PROFILE == "ultra_short"
    data["duration_profile"] = "ultra_short" if ultra_short else "adaptive_short"
    data["target_duration_seconds"] = 22 if ultra_short else 40
    data["adaptation_reason"] = (
        f"Standard cut had {coverage.get('motion_beats', 0)} accepted moving beats across "
        f"{coverage.get('motion_scenes', 0)} scenes; "
        + (
            "ultra-short cut retains 1+ live-action beat and 3+ independent source images."
            if ultra_short
            else "compact cut retains 3+ live-action beats across 3+ scenes."
        )
    )
    data["adapted_from_scenes"] = [int(scene.get("_source_scene_no", 0)) for scene in selected]
    data["narration_word_count"] = validate_script(data)
    script_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    metadata_path = OUT / "video_metadata.json"
    if metadata_path.is_file():
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        old_description = str(metadata.get("description", ""))
        reference_suffix = ""
        reference_marker = "\n\nResearch references:"
        if reference_marker in old_description:
            reference_suffix = reference_marker + old_description.split(reference_marker, 1)[1]
        metadata.update({
            "title": data["title"],
            "description": data["description"] + reference_suffix,
            "tags": data["tags"],
            "target_duration_seconds": 22 if ultra_short else 40,
            "duration_profile": "ultra_short" if ultra_short else "adaptive_short",
            "adapted_from_scenes": data["adapted_from_scenes"],
        })
        metadata_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"ADAPTIVE SCRIPT READY: 4 scenes, {data['narration_word_count']} words, "
        "target 30-45 seconds; narration and storyboard rewritten for accepted visual coverage.",
        flush=True,
    )



def main() -> None:
    global GEMINI_QUOTA_EXHAUSTED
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
                GEMINI_QUOTA_EXHAUSTED = GEMINI_QUOTA_EXHAUSTED or topic_selection.get("gemini_quota_exhausted") is True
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
                "No topic supplied: scanning multiple current science and technology feeds, "
                "scoring independent coverage and freshness, and rotating editorial areas.",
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
    elif is_gemini_model_code_theft_topic(topic):
        print(f"Using Google-primary-source Gemini code-theft storyboard: {topic}", flush=True)
        data = _build_gemini_model_code_theft_fallback(topic)
        model = data["generation_model"]
    elif is_hbm4e_topic(topic):
        # This current product announcement has authoritative primary and independent
        # reporting links in the topic-specific editorial fallback. OpenAlex is a
        # scholarly-paper index and often has no abstracts for just-announced products;
        # do not make an unavailable academic abstract endpoint block a fully sourced news short.
        print(f"Using SK hynix primary-source and Reuters HBM4E editorial storyboard: {topic}", flush=True)
        data = _build_hbm4e_fallback(topic)
        model = data["generation_model"]
    else:
        print(f"Researching current science/technology topic with OpenAlex: {topic}", flush=True)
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
            if (not API_KEY or GEMINI_QUOTA_EXHAUSTED
                or os.environ.get("ENABLE_GEMINI_RESEARCH", "false").strip().lower() != "true"):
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
                if (not API_KEY or GEMINI_QUOTA_EXHAUSTED
                    or os.environ.get("ENABLE_GEMINI_RESEARCH", "false").strip().lower() != "true"):
                    raise RuntimeError("Gemini Google Search grounding is disabled by the explicit AI budget or an earlier quota failure.")
                research_client = make_genai_client()
                try:
                    grounded = research_with_google_search(research_client, topic)
                finally:
                    research_client.close()
                research_label = "Google Search-grounded primary-source research brief"
                research_type = "primary-source research synthesis"
                print("Using Gemini Google Search-grounded research.", flush=True)
            except Exception as exc:
                if is_gemini_quota_or_rate_limit_error(exc):
                    GEMINI_QUOTA_EXHAUSTED = True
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
        current_reporting_sources = []
        for item in trend_headlines[:6]:
            summary = re.sub(r"\s+", " ", str(item.get("summary", "")).strip())
            title = str(item.get("title", "")).strip()
            url = str(item.get("url", "")).strip()
            publisher = str(item.get("publisher", "")).strip()
            published = str(item.get("published", "")).strip()
            if not (summary and title and publisher and url.startswith("https://")):
                continue
            current_reporting_sources.append({
                "title": f"{publisher} — {title}",
                "year": published[:4] if len(published) >= 4 else str(datetime.now(timezone.utc).year),
                "authors": publisher,
                "type": "recent independent news reporting (headline discovery plus publisher summary; verify primary claims)",
                "url": url,
                "abstract": (
                    f"Publisher: {publisher}. Published: {published}. "
                    "This is recent reporting supplied to help align the script with the selected "
                    "current story; it is not a substitute for the linked primary source. "
                    + summary[:1600]
                ),
            })
        if current_reporting_sources:
            sources = current_reporting_sources + sources
            print(
                f"Added {len(current_reporting_sources)} dated independent reports to the script evidence pack.",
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
    if len(sys.argv) > 1 and sys.argv[1] == "--adapt-to-visual-coverage":
        adapt_script_for_visual_coverage()
    else:
        main()
