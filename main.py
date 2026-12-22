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

OUT = Path("output")
REQUESTED_TOPIC = os.environ.get("VIDEO_TOPIC", "").strip()
API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
SCRIPT_MODELS = [
    os.environ.get("SCRIPT_MODEL", "").strip(),
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
]
SCRIPT_MODELS = list(dict.fromkeys(model for model in SCRIPT_MODELS if model))
MIN_WORDS, MAX_WORDS = 125, 155


def make_genai_client() -> genai.Client:
    """Use a hard HTTP deadline so a stalled Gemini request cannot stall Actions."""
    return genai.Client(api_key=API_KEY, http_options=types.HttpOptions(timeout=60_000))


def discover_trending_topic(client: genai.Client) -> tuple[str, list[dict[str, str]]]:
    """Pick a science topic from recent Google News headlines (not fabricated trend metrics)."""
    url = "https://news.google.com/rss/search"
    params = {"q": "science OR space OR physics OR astronomy OR technology OR climate when:7d", "hl": "en-US", "gl": "US", "ceid": "US:en"}
    response = requests.get(url, params=params, timeout=30, headers={"User-Agent": "BeyondTomorrowScienceVideo/3.0"})
    response.raise_for_status()
    root = ET.fromstring(response.content)
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    headlines: list[dict[str, str]] = []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        published = (item.findtext("pubDate") or "").strip()
        source_node = item.find("source")
        source_name = (source_node.text or "").strip() if source_node is not None else "News source"
        try:
            published_dt = parsedate_to_datetime(published).astimezone(timezone.utc)
        except Exception:
            published_dt = None
        if title and link and published_dt and published_dt >= cutoff:
            headlines.append({"title": title, "url": link, "published": published_dt.isoformat(), "publisher": source_name})
        if len(headlines) >= 20:
            break
    if not headlines:
        raise RuntimeError("No recent science headlines were returned by Google News RSS. Enter a topic manually in the workflow input.")

    compact = json.dumps(headlines, ensure_ascii=False, indent=2)
    prompt = """Choose ONE strong, responsible science-video topic for a general-audience 60-second documentary from the recent headlines below. Prefer a genuinely interesting recent development, avoid sensational or unsupported claims, and do not invent trend metrics or facts. Return JSON only: {"topic":"specific topic","reason":"one sentence"}. Headlines are discovery signals, not proof of claims:
""" + compact
    last_error: Exception | None = None
    for model in SCRIPT_MODELS[:2]:
        try:
            result = client.models.generate_content(
                model=model, contents=prompt,
                config={"response_mime_type": "application/json"},
            )
            selected = json.loads(result.text or "{}")
            topic = str(selected.get("topic", "")).strip()
            if topic:
                print(f"Auto-selected recent science topic: {topic}", flush=True)
                return topic, headlines
        except Exception as exc:
            last_error = exc
            print(f"Trend-topic selection failed with {model}: {exc}", flush=True)
    fallback_topic = headlines[0]["title"].strip()
    fallback_topic = re.sub(r"\s+-\s+[^-]+$", "", fallback_topic).strip() or headlines[0]["title"].strip()
    print(
        "Gemini topic selection was unavailable; using the first recent science headline "
        "without inventing trend metrics.",
        flush=True,
    )
    return fallback_topic, headlines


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
    headers = {"User-Agent": "BeyondTomorrowScienceVideo/3.0 (science education project)"}
    try:
        response = requests.get(url, params=params, headers=headers, timeout=35)
        response.raise_for_status()
        works = response.json().get("results", [])
    except requests.RequestException as exc:
        raise RuntimeError(
            "Research lookup failed. GitHub Actions needs outbound HTTPS access to api.openalex.org. "
            f"Underlying error: {exc}"
        ) from exc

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
        if not isinstance(shots, list) or len(shots) != 4:
            raise ValueError(f"Scene {scene_no} must contain exactly 4 shots")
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


def build_fallback_script(topic: str, sources: list[dict[str, str]]) -> dict[str, Any]:
    """Create a cautious research-led storyboard if Gemini text generation is unavailable."""
    topic_phrase = " ".join(topic.split()[:5]) or "this scientific development"
    source_records = sources or []
    narrations = [
        f"What if {topic_phrase} changes more than we expect? The real story begins with a question scientists are still testing. Not every possibility is proven.",
        "Recent research gives us evidence to examine, not a final answer. That distinction matters when a new idea makes headlines.",
        f"To understand {topic_phrase}, researchers measure what happens, compare observations with predictions, and check whether results repeat. That is how evidence advances.",
        "A second study adds another perspective. Different methods can reveal different parts of the same scientific puzzle.",
        "When independent measurements agree, confidence grows. When they disagree, scientists investigate the assumptions behind each result. Careful replication makes the difference.",
        "Important uncertainties remain: instruments have limits, samples may be incomplete, and correlation alone does not prove cause.",
        "The future is still open, but the evidence is building. Follow Beyond Tomorrow for science without the hype.",
    ]
    if source_records:
        primary = source_records[0]
        source_title = " ".join(primary.get("title", "recent research").split()[:4])
        summary_words = primary.get("abstract", "").split()[:8]
        if summary_words:
            summary = " ".join(summary_words).rstrip(".,;:")
            narrations[1] = (
                f"A recent paper, {source_title}, notes: “{summary}…” "
                "Treat it as evidence, not a final answer."
            )

    captions = [
        "THE BIG QUESTION", "WHAT RESEARCH SAYS", "TEST THE EVIDENCE",
        "ANOTHER PERSPECTIVE", "CHECK THE RESULTS", "WHERE UNCERTAINTY REMAINS",
        "WHAT COMES NEXT",
    ]
    deliveries = ["curious", "explanatory", "urgent", "wonder", "emphatic", "reflective", "warm"]
    visual_directions = [
        "A dramatic wide establishing view that introduces the scientific topic.",
        "A close-up of the research subject, instrument or physical system.",
        "A clear visual metaphor for measurement and scientific testing.",
        "A contrasting laboratory or observational setting.",
        "A cinematic comparison of independent measurements and evidence.",
        "A restrained visual showing uncertainty, limitations and open questions.",
        "A memorable wide finale that returns to the central scientific question.",
    ]
    scenes: list[dict[str, Any]] = []
    for index, narration in enumerate(narrations):
        source = source_records[min(index, len(source_records) - 1)] if source_records else {}
        source_note = (
            f"Research context: {source.get('title', 'OpenAlex research records')} "
            f"({source.get('year', 'year not specified')}); {source.get('url', 'source URL unavailable')}. "
            "This narration is a cautious synthesis, not a claim that one paper proves the entire topic."
        )
        search_base = " ".join(topic_phrase.split()[:5])
        shot_one = (
            f"Premium science documentary establishing shot about {search_base}; "
            f"{visual_directions[index]} Photorealistic but scientifically plausible, "
            "natural cinematic lighting, vertical 9:16 composition, no text or logos."
        )
        shot_two = (
            f"A distinctly different close-up or conceptual angle about {search_base}; "
            "layered depth, strong focal subject, refined documentary colour grading, "
            "vertical 9:16 composition, no text, labels or watermarks."
        )
        shot_three = (
            f"An active documentary moment showing {search_base} in motion; "
            "natural environmental movement, real-world camera perspective, "
            "handheld or tracking camera, vertical 9:16, no text or logos."
        )
        shot_four = (
            f"An extreme close-up or dramatic reveal of a different detail of {search_base}; "
            "macro lens, tactile texture, shallow depth of field, cinematic movement, "
            "vertical 9:16, no text or watermarks."
        )
        scene_queries = [
            f"{search_base} {['observatory','research instrument','scientific measurement','laboratory','data analysis','scientific uncertainty','space science'][index]}",
            f"{search_base} {['wide documentary view','technical close up','scientist at work','research facility','evidence comparison','instrument detail','future science concept'][index]}",
            f"{search_base} {['spacecraft moving in orbit','scientist operating equipment','laboratory experiment in progress','field research footage','telescope night sky tracking','scientist examining samples','rocket or satellite in motion'][index]}",
            f"{search_base} {['macro mechanical detail','close-up instrument movement','hands adjusting scientific controls','scientific sample macro','lens mirror reflection','researcher close-up','dramatic cinematic reveal'][index]}",
        ]
        scenes.append({
            "narration": narration,
            "delivery": deliveries[index],
            "caption": captions[index],
            "visual_direction": visual_directions[index],
            "fact_note": source_note,
            "shots": [
                {"visual_prompt": shot_one, "search_query": scene_queries[0]},
                {"visual_prompt": shot_two, "search_query": scene_queries[1]},
                {"visual_prompt": shot_three, "search_query": scene_queries[2]},
                {"visual_prompt": shot_four, "search_query": scene_queries[3]},
            ],
        })

    data: dict[str, Any] = {
        "title": f"{topic_phrase[:50]}: What the Evidence Says",
        "hook": narrations[0].split("?")[0] + "?",
        "description": (
            f"A research-led one-minute explainer about {topic_phrase}. "
            "This backup storyboard was assembled from the cited research records because Gemini text generation was temporarily unavailable. "
            "It separates evidence from uncertainty and avoids presenting predictions as established facts."
        ),
        "tags": ["science", "research", "technology", "space", "discovery", "Beyond Tomorrow", "science explained"],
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
        f"Gemini text generation unavailable; validated research-template fallback: {count} words.",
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
STRUCTURE: exactly 7 scenes, exactly 4 distinct shots in every scene.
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
- Make all four shots in each scene visually different: change framing, subject, setting,
  camera angle, scale or visual event. Do not repeat the same prompt with synonyms.
- CRITICAL VISUAL MATCH: every shot must illustrate the exact spoken sentence or a specific
  concrete noun/action in that scene's narration. Do not use generic space, laboratory,
  scientist, rocket or telescope footage unless that exact subject is being discussed.
- For each scene, identify its key visual subject and action from the narration first.
  All four search queries must stay tightly tied to that scene-specific subject/action;
  do not pad every query with the overall video topic.
- Visual prompts must be detailed, cinematic, vertical 9:16, physically plausible,
  documentary-quality, with subject, environment, lighting and camera framing.
- Each search_query must contain 3-6 concrete, filmable nouns or actions that are directly
  supported by the narration, not abstract terms such as "future", "evidence" or "uncertainty".
- Avoid abstract-only searches and avoid requesting labelled diagrams, screenshots, charts,
  timelines or text-heavy infographics as archival-footage targets.
- Use four distinct shot types around the SAME relevant subject: wide establishing footage,
  moving medium shot, close-up detail, and a dynamic reveal or reaction. Variety must not
  change the subject into something unrelated.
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
        {{"visual_prompt": "Wide cinematic establishing footage, vertical 9:16, no text", "search_query": "Concrete real footage search"}},
        {{"visual_prompt": "Distinct moving medium shot, vertical 9:16, no text", "search_query": "Different concrete footage search"}},
        {{"visual_prompt": "Active close-up or experiment in motion, vertical 9:16, no text", "search_query": "Different real footage search"}},
        {{"visual_prompt": "Extreme macro detail or dramatic reveal, vertical 9:16, no text", "search_query": "Different real footage search"}}
      ]
    }}
  ]
}}
""".strip()



def generate_script(topic: str, sources: list[dict[str, str]]) -> tuple[dict[str, Any], str]:
    if not API_KEY:
        raise SystemExit("GEMINI_API_KEY is missing.")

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
- Exactly 4 distinct shots per scene.
- Total narration: 130-150 words.
- Each scene: approximately 19-22 spoken words.
- Preserve the required JSON schema.
- Every scene needs narration, delivery, caption, visual_direction,
  fact_note and four shots.
- delivery must be one of curious, urgent, wonder, explanatory, reflective, emphatic, warm.
- Each shot must directly illustrate the exact narration in its own scene. Do not use
  generic footage that is only loosely related to the overall topic.
- Each of the four shots needs a distinct visual_prompt and search_query with 3-6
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

                    if code not in (429, 500, 502, 503, 504):
                        break

                    if attempt < 2:
                        delay = [4, 8][attempt - 1]
                        delay += random.uniform(1, 4)
                        print(
                            f"Temporary API failure. Waiting {delay:.1f}s.",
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
    if not API_KEY:
        raise SystemExit("GEMINI_API_KEY is missing. Add it under Settings > Secrets and variables > Actions.")

    client = make_genai_client()
    try:
        trend_headlines: list[dict[str, str]] = []
        if REQUESTED_TOPIC:
            topic = REQUESTED_TOPIC
            print(f"Using supplied topic: {topic}", flush=True)
        else:
            print("No topic supplied: discovering a recent science topic from Google News RSS", flush=True)
            topic, trend_headlines = discover_trending_topic(client)
    finally:
        client.close()

    print(f"Researching topic with OpenAlex: {topic}", flush=True)
    sources = research_topic(topic)
    print(f"Research sources with abstracts: {len(sources)}", flush=True)
    try:
        data, model = generate_script(topic, sources)
    except Exception as exc:
        print(
            f"WARNING: Gemini script generation failed ({exc}). "
            "Building a cautious storyboard from the retrieved research records.",
            flush=True,
        )
        data = build_fallback_script(topic, sources)
        model = data["generation_model"]
    data["selected_topic"] = topic
    data["trend_headlines"] = trend_headlines
    script_path = OUT / "script.json"
    script_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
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
    }
    (OUT / "video_metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(
        f"SUCCESS: topic={topic!r}; {len(data['scenes'])} scenes, "
        f"{data['narration_word_count']} words, model={model}; "
        f"saved {script_path} and output/video_metadata.json",
        flush=True,
    )


if __name__ == "__main__":
    main()
