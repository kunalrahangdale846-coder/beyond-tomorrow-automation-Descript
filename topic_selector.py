"""Evidence-scored science and technology trend discovery for Beyond Tomorrow.

Google News RSS is a discovery signal, not proof of a scientific claim or a
measure of search volume. The subsequent research stage verifies important
claims against primary sources and recent independent reporting.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from html import unescape
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse
import json
import re
import xml.etree.ElementTree as ET

import requests


GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"
LOOKBACK_DAYS = 7
TOPIC_COOLDOWN_DAYS = 21
TOPIC_SELECTOR_VERSION = "3.3"
# Allow up to four days of well-corroborated coverage so low-volume weekends/holidays do not block production.
MAX_SUPPORTING_HEADLINE_AGE_HOURS = 96.0
MAX_HEADLINES = 150
MAX_HISTORY_ITEMS = 40

SCIENCE_FEEDS: tuple[tuple[str, str], ...] = (
    ("general_science", "science research discovery when:7d"),
    ("space_astronomy", "(NASA OR ESA OR astronomy OR telescope OR exoplanet OR space exploration) when:7d"),
    ("physics_quantum", "(physics OR quantum OR fusion OR particle OR superconductivity) when:7d"),
    ("climate_energy", "(climate science OR renewable energy OR battery OR solar research OR grid storage) when:7d"),
    ("life_sciences", "(biology OR genetics OR neuroscience OR medical research OR gene editing) when:7d"),
    ("artificial_intelligence", "(artificial intelligence OR generative AI OR machine learning OR foundation model) when:7d"),
    ("ai_product_privacy", '("Anthropic" OR "Claude Desktop" OR "AI assistant") (privacy OR "data collection" OR telemetry OR "device scanning") when:7d'),
    ("ai_model_security", '("Gemini" OR "AI model" OR "artificial intelligence") (hacker OR stolen OR "code theft" OR "cyber intrusion" OR "security breach") when:7d'),
    # Search the HBM news lane separately and early: a broad semiconductor feed
    # can fill its 14-item quota with unrelated GPU/fab stories before a fresh
    # memory announcement is represented by multiple independent publishers.
    ("ai_memory_hbm", '(HBM4E OR "high-bandwidth memory" OR "high bandwidth memory" OR "HBM memory") when:7d'),
    ("semiconductors_computing", "(semiconductor OR HBM4 OR AI chip OR GPU OR advanced packaging OR chipmaker) when:7d"),
    ("robotics_automation", "(robotics OR humanoid robot OR autonomous vehicle OR industrial automation) when:7d"),
    ("cybersecurity", "(cybersecurity OR cyber attack OR quantum cryptography OR security vulnerability) when:7d"),
    ("consumer_technology", "(smartphone OR wearable technology OR consumer electronics OR electric vehicle battery) when:7d"),
    ("materials_energy", "(battery technology OR fusion energy OR solar cell OR materials science OR energy storage) when:7d"),
    ("frontier_technology", "(robotics OR semiconductor OR materials science OR AI research OR engineering) when:7d"),
)

TRUSTED_INDEPENDENT_PUBLISHER_MARKERS = (
    "reuters", "associated press", "ap news", "bbc", "afp", "cbc",
    "npr", "dw", "france 24", "nasa", "esa", "noaa", "nsf", "nih",
    "usgs", "nist", "the guardian", "the new york times",
    "washington post", "nature", "science", "scientific american",
    "new scientist", "phys org", "sciencealert", "live science",
    "space com", "astronomy com", "mit technology review", "ieee spectrum",
    "arstechnica", "the conversation", "national geographic", "wired",
    "techcrunch", "the verge", "the register", "tom's hardware", "zdnet",
    "engadget", "venturebeat", "bloomberg", "financial times", "techradar",
    "semi analysis", "semi analysis", "semiconductor engineering", "ee times",
    "electronic design", "digitimes", "anandtech", "techspot", "wccftech",
    "the robot report", "robotics 24/7", "interesting engineering",
    "stat news", "stat", "biospace", "fierce biotech", "endpoints news",
    "medical xpress", "nature medicine", "cell press", "gene therapy network",
    "mit news", "mit technology review", "spectrum", "ieee",
    "new atlas", "quanta magazine", "the scientist", "phys.org",
    "south china morning post", "yonhap", "yonhap news agency",
    "korea joongang daily", "korea herald", "seoul economic daily",
    "taipei times", "straits times", "koreajoongangdaily",
    "asia nikkei", "nikkei asia", "the japan times", "ajupress",
)

PROMOTIONAL_PUBLISHER_MARKERS = (
    "pr newswire", "business wire", "globenewswire", "eu startups",
    "unite ai", "eweek",
)


DIRECT_SCIENCE_FEEDS: tuple[tuple[str, str, str, str], ...] = (
    # Technology desks are essential when Google News search RSS is unavailable.
    # Keep direct publisher identity so a single publisher is never counted twice.
    ("bbc_technology", "https://feeds.bbci.co.uk/news/technology/rss.xml", "BBC News", "frontier_technology"),
    ("guardian_technology", "https://www.theguardian.com/technology/rss", "The Guardian", "frontier_technology"),
    ("the_verge_technology", "https://www.theverge.com/rss/index.xml", "The Verge", "frontier_technology"),
    ("ars_technica", "https://feeds.arstechnica.com/arstechnica/index", "Ars Technica", "frontier_technology"),
    ("techcrunch", "https://techcrunch.com/feed/", "TechCrunch", "frontier_technology"),
    ("mit_technology_review", "https://www.technologyreview.com/feed/", "MIT Technology Review", "frontier_technology"),
    ("wired_technology", "https://www.wired.com/feed/rss", "WIRED", "frontier_technology"),
    ("bbc_science", "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "BBC News", "general_science"),
    ("nature_news", "https://www.nature.com/nature.rss", "Nature", "general_science"),
    ("phys_org", "https://phys.org/rss-feed/", "Phys.org", "general_science"),
    ("new_scientist", "https://www.newscientist.com/feed/home/", "New Scientist", "general_science"),
    ("wired_science", "https://www.wired.com/feed/category/science/latest/rss", "WIRED", "frontier_technology"),
    ("sciencedaily_science", "https://www.sciencedaily.com/rss/top/science.xml", "ScienceDaily", "general_science"),
    ("sciencedaily_environment", "https://www.sciencedaily.com/rss/top/environment.xml", "ScienceDaily", "climate_energy"),
    ("nasa_breaking_news", "https://www.nasa.gov/rss/dyn/breaking_news.rss", "NASA", "space_astronomy"),
)

GENERIC_TOPIC_TERMS = {
    "science", "scientific", "research", "study", "studies", "technology",
    "technologies", "latest", "new", "news", "discovery", "discoveries",
    "breakthrough", "breakthroughs", "development", "developments", "advance",
    "advances", "advancement", "advancements", "international", "space",
    "station", "iss", "nasa", "esa", "noaa", "nsf", "nih", "usgs", "nist",
    "webb", "jwst", "telescope", "mars", "moon", "earth", "orbit",
    "operations", "operation", "mission", "missions", "project", "projects",
    "future", "exploration", "artificial", "intelligence", "machine",
    "learning", "semiconductor", "semiconductors", "chip", "chips",
    "robot", "robotics", "battery", "batteries", "energy", "cybersecurity",
    "computing", "computer", "computers", "memory", "gpu", "processor",
    "processors", "autonomous", "vehicle", "vehicles", "software", "hardware",
    "model", "models", "data", "cloud", "internet", "network", "networks",
    "device", "devices", "consumer", "technology", "technologies",
    # Broad marketing/editorial phrases are not story-specific evidence. In
    # particular, "AI", "your" and "ready" must not connect a brain story to
    # unrelated privacy or sleep articles.
    "ai", "your", "ready", "get", "getting", "through", "using",
    # Broad scientific context alone must not connect different dark-matter
    # stories. A light-distortion/lensing report needs its specific terms
    # (e.g. cosmic light, distortion, lensing) independently supported.
    "dark", "matter",
}

STOP_WORDS = {
    "about", "after", "again", "amid", "among", "also", "analysis", "around",
    "because", "been", "before", "being", "between", "breakthrough", "could",
    "discovery", "first", "from", "have", "into", "latest", "more", "most",
    "new", "news", "over", "reveals", "research", "says", "science", "scientists",
    "study", "that", "their", "there", "these", "this", "those", "through",
    "today", "toward", "under", "using", "what", "when", "where", "which",
    "while", "with", "would", "finds", "found", "shows", "could", "unveils",
}


def _utc_now(now: datetime | None = None) -> datetime:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_published(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def clean_feed_summary(value: str) -> str:
    """Strip RSS markup and normalise a short publisher-provided article summary."""
    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", str(value))
    value = re.sub(r"(?s)<[^>]+>", " ", value)
    value = unescape(value)
    return re.sub(r"\s+", " ", value).strip()[:1600]


def normalize_text(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(value).lower()))


def informative_tokens(value: str) -> set[str]:
    lowered = str(value).lower()
    tokens = set(re.findall(r"[a-z0-9]+", lowered))
    tokens = {
        token for token in tokens
        if (len(token) >= 4 or token in {"ai", "rna", "dna", "jwst", "iss", "eva"})
        and token not in STOP_WORDS
    }
    normalised = normalize_text(lowered)

    # Recognise common science/space reporting variants without pretending
    # that otherwise unrelated articles are evidence for the same story.
    if (
        "international space station" in normalised
        or "space station" in normalised
        or "iss" in tokens
    ):
        tokens.update({"international", "space", "station", "iss"})
    if (
        "extravehicular activity" in normalised
        or "extravehicular activities" in normalised
        or "spacewalk" in tokens
        or "spacewalks" in tokens
        or "eva" in tokens
    ):
        tokens.update({"extravehicular", "activity", "activities", "spacewalk", "eva"})
    return tokens


def is_editorial_roundup(value: str) -> bool:
    """Reject listicles and year-in-review packages as single-story documentary topics."""
    text = normalize_text(value)
    if not text:
        return False
    explicit_roundup_phrases = (
        "year in review", "year end roundup", "year end review",
        "roundup of", "look back at", "stories of the year",
        "most significant science stories", "most important science stories",
    )
    if any(phrase in text for phrase in explicit_roundup_phrases):
        return True
    # Require a ranking/collection cue and a plural editorial subject. This
    # avoids rejecting ordinary reports such as "Topological materials..."
    ranking_cue = re.search(
        r"\b(?:top|best|biggest|greatest|ten|five|twenty|most significant|most important|"
        r"most notable|most influential|most exciting)\b",
        text,
    )
    roundup_subject = re.search(
        r"\b(?:stories|discoveries|breakthroughs|advances|innovations|moments|findings|"
        r"developments|inventions)\b",
        text,
    )
    return bool(ranking_cue and roundup_subject)


def classify_topic_area(topic: str, feeds: Iterable[str] = ()) -> str:
    """Map a story to a durable editorial lane so the channel does not become NASA-only."""
    text = normalize_text(topic)
    feed_text = " ".join(normalize_text(item) for item in feeds)
    combined = f" {text} {feed_text} "
    has = lambda *terms: any(f" {term} " in combined for term in terms)

    if has("hbm", "hbm4", "hbm4e", "dram", "semiconductor", "semiconductors",
           "chip", "chips", "gpu", "processor", "processors", "chiplet", "wafer",
           "advanced packaging", "semiconductors computing"):
        return "chips_computing"
    if has("artificial intelligence", "generative ai", "machine learning", "llm",
           "foundation model", "frontier technology", "ai research"):
        return "artificial_intelligence"
    if has("robot", "robotics", "humanoid", "autonomous", "automation"):
        return "robotics_automation"
    if has("cybersecurity", "cyber", "cryptography", "security vulnerability",
           "ransomware", "zero day"):
        return "cybersecurity"
    if has("smartphone", "wearable", "consumer electronics", "electric vehicle",
           "electric vehicles", "device", "devices"):
        return "consumer_technology"
    if has("gene", "genetics", "dna", "rna", "biology", "neuroscience",
           "biotechnology", "biotech", "medical", "vaccine"):
        return "life_sciences"
    if has("climate", "battery", "batteries", "solar", "fusion", "grid storage",
           "energy", "renewable"):
        return "climate_energy"
    if has("space", "astronomy", "nasa", "esa", "telescope", "exoplanet",
           "planet", "galaxy", "spacewalk", "iss", "moon", "mars"):
        return "space_astronomy"
    if has("quantum", "physics", "particle", "superconductivity"):
        return "physics_quantum"
    if has("materials", "material science", "metamaterial", "nanomaterial"):
        return "materials_science"
    return "general_science"


def _publisher_key(value: str) -> str:
    return normalize_text(value)


def _publisher_is_promotional(publisher: str, topic: str) -> bool:
    key = _publisher_key(publisher)
    if any(marker in key for marker in PROMOTIONAL_PUBLISHER_MARKERS):
        return True
    # The company or institution that is the subject of the story is not
    # counted as an independent publisher of its own announcement.
    # Generic publisher words (technology, science, news, review, etc.) do not
    # mean the outlet is the company/institution being covered. Only distinctive
    # name tokens can disqualify a source as its own press release.
    publisher_terms = set(key.split()) - GENERIC_TOPIC_TERMS
    topic_terms = informative_tokens(topic)
    return bool(publisher_terms & topic_terms)


def _publisher_is_trusted_independent(publisher: str, topic: str) -> bool:
    key = _publisher_key(publisher)
    if _publisher_is_promotional(publisher, topic):
        return False
    return any(marker in key for marker in TRUSTED_INDEPENDENT_PUBLISHER_MARKERS)


def fetch_recent_headlines(
    *,
    now: datetime | None = None,
    session: Any = requests,
    per_feed: int = 18,
) -> list[dict[str, Any]]:
    """Fetch and deduplicate recent science headlines from several subject feeds."""
    current = _utc_now(now)
    cutoff = current - timedelta(days=LOOKBACK_DAYS)
    headers = {"User-Agent": "BeyondTomorrowScienceVideo/4.0 (+https://github.com/)"}
    headlines: list[dict[str, Any]] = []
    seen_links: set[str] = set()
    seen_titles: set[str] = set()

    for feed_name, query in SCIENCE_FEEDS:
        try:
            response = session.get(
                GOOGLE_NEWS_RSS,
                params={
                    "q": query,
                    "hl": "en-US",
                    "gl": "US",
                    "ceid": "US:en",
                },
                timeout=(10, 25),
                headers=headers,
            )
            response.raise_for_status()
            root = ET.fromstring(response.content)
        except (requests.RequestException, ET.ParseError) as exc:
            print(f"Trend feed unavailable ({feed_name}): {type(exc).__name__}: {exc}", flush=True)
            continue

        accepted = 0
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            published_dt = _parse_published((item.findtext("pubDate") or "").strip())
            if not title or not link or not published_dt:
                continue
            age_hours = (current - published_dt).total_seconds() / 3600
            if age_hours < -1 or published_dt < cutoff:
                continue

            source_node = item.find("source")
            publisher = (
                (source_node.text or "").strip()
                if source_node is not None else ""
            )
            source_url = (
                source_node.attrib.get("url", "").strip()
                if source_node is not None else ""
            )
            publisher = publisher or urlparse(source_url or link).netloc or "Unknown publisher"
            article_summary = clean_feed_summary(item.findtext("description") or "")

            # Google News titles often append " - Publisher"; remove that tail
            # while keeping the publisher as a separate evidence field.
            suffix = " - " + publisher
            if title.lower().endswith(suffix.lower()):
                title = title[:-len(suffix)].strip()
            title = re.sub(r"\s+", " ", title).strip()
            title_key = normalize_text(title)
            link_key = link.split("?", 1)[0].rstrip("/")
            if not title_key or title_key in seen_titles or link_key in seen_links:
                continue

            seen_titles.add(title_key)
            seen_links.add(link_key)
            headlines.append({
                "id": len(headlines),
                "title": title,
                "url": link,
                "published": published_dt.isoformat(),
                "age_hours": round(max(0.0, age_hours), 1),
                "publisher": publisher,
                "publisher_key": _publisher_key(publisher),
                "feed": feed_name,
                "summary": article_summary,
            })
            accepted += 1
            if accepted >= min(per_feed, 14) or len(headlines) >= MAX_HEADLINES:
                break
        print(
            f"Trend feed {feed_name}: {accepted} unique headlines within {LOOKBACK_DAYS} days.",
            flush=True,
        )
        if len(headlines) >= MAX_HEADLINES:
            break

    # When Google News is unavailable or returns only a thin sample, broaden
    # discovery with direct science desks, journals and agency feeds. These
    # sources are still treated as headlines, never as proof of a claim.
    if len(headlines) < MAX_HEADLINES:
        for feed_name, feed_url, feed_publisher, category in DIRECT_SCIENCE_FEEDS:
            try:
                response = session.get(
                    feed_url,
                    timeout=(10, 25),
                    headers=headers,
                )
                response.raise_for_status()
                root = ET.fromstring(response.content)
            except (requests.RequestException, ET.ParseError) as exc:
                print(
                    f"Direct science feed unavailable ({feed_name}): "
                    f"{type(exc).__name__}: {exc}",
                    flush=True,
                )
                continue

            accepted = 0
            items = root.findall(".//item")
            if not items:
                items = root.findall(".//{*}entry")
            for item in items:
                title = (item.findtext("title") or "").strip()
                link_node = item.find("link")
                link = ""
                if link_node is not None:
                    link = (link_node.text or link_node.attrib.get("href", "")).strip()
                if not link:
                    continue
                date_value = ""
                for child in item:
                    if child.tag.split("}")[-1].lower() in {
                        "pubdate", "date", "published", "updated"
                    }:
                        date_value = (child.text or "").strip()
                        if date_value:
                            break
                published_dt = _parse_published(date_value)
                if not title or not published_dt:
                    continue
                summary_value = ""
                for child in item:
                    if child.tag.split("}")[-1].lower() in {
                        "description", "summary", "content", "encoded"
                    }:
                        summary_value = " ".join(child.itertext()).strip()
                        if summary_value:
                            break
                article_summary = clean_feed_summary(summary_value)
                age_hours = (current - published_dt).total_seconds() / 3600
                if age_hours < -1 or published_dt < cutoff:
                    continue

                title = re.sub(r"\s+", " ", title).strip()
                title_key = normalize_text(title)
                link_key = link.split("?", 1)[0].rstrip("/")
                if not title_key or title_key in seen_titles or link_key in seen_links:
                    continue
                seen_titles.add(title_key)
                seen_links.add(link_key)
                headlines.append({
                    "id": len(headlines),
                    "title": title,
                    "url": link,
                    "published": published_dt.isoformat(),
                    "age_hours": round(max(0.0, age_hours), 1),
                    "publisher": feed_publisher,
                    "publisher_key": _publisher_key(feed_publisher),
                    "feed": category,
                    "summary": article_summary,
                    "discovery_source": "direct_rss",
                })
                accepted += 1
                if accepted >= 8 or len(headlines) >= MAX_HEADLINES:
                    break
            print(
                f"Direct feed {feed_name}: {accepted} unique headlines within "
                f"{LOOKBACK_DAYS} days.",
                flush=True,
            )

    headlines.sort(key=lambda item: item["published"], reverse=True)
    for index, item in enumerate(headlines):
        item["id"] = index
    if len(headlines) < 2:
        raise RuntimeError(
            "Fewer than two recent science headlines were available across the RSS feeds. "
            "A trend-based topic cannot be selected responsibly; try again later or enter a topic manually."
        )
    return headlines


def _topic_similarity(left: str, right: str) -> float:
    left_tokens = informative_tokens(left)
    right_tokens = informative_tokens(right)
    if not left_tokens or not right_tokens:
        return 0.0
    shared = len(left_tokens & right_tokens)
    jaccard = shared / len(left_tokens | right_tokens)
    containment = shared / min(len(left_tokens), len(right_tokens))
    return max(jaccard, 0.75 * containment)


def load_topic_history(path: str | Path) -> list[dict[str, Any]]:
    history_path = Path(path)
    if not history_path.exists():
        return []
    try:
        payload = json.loads(history_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print("Topic history could not be read; starting with an empty history.", flush=True)
        return []
    rows = payload.get("topics", []) if isinstance(payload, dict) else payload
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def record_topic_history(
    path: str | Path,
    topic: str,
    *,
    selected_at: datetime | None = None,
    mode: str = "automatic",
    science_area: str | None = None,
) -> None:
    """Persist the latest completed topic decisions for duplicate avoidance."""
    history_path = Path(path)
    history = load_topic_history(history_path)
    now = _utc_now(selected_at)
    topic_key = normalize_text(topic)
    history = [
        row for row in history
        if normalize_text(str(row.get("topic", ""))) != topic_key
    ]
    history.append({
        "topic": topic,
        "selected_at": now.isoformat(),
        "mode": mode,
        "science_area": science_area or classify_topic_area(topic),
        "selector_version": TOPIC_SELECTOR_VERSION,
    })
    history = history[-MAX_HISTORY_ITEMS:]
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(
        json.dumps({"topics": history}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _recent_duplicate(
    topic: str,
    history: Iterable[dict[str, Any]],
    *,
    now: datetime,
) -> str | None:
    cutoff = now - timedelta(days=TOPIC_COOLDOWN_DAYS)
    for entry in history:
        # Ignore records produced by earlier selector versions. A topic chosen
        # under a weaker source threshold should not block re-evaluation under
        # the current editorial quality rules.
        if str(entry.get("selector_version", "")) != TOPIC_SELECTOR_VERSION:
            continue
        old_topic = str(entry.get("topic", "")).strip()
        selected_at = _parse_published(str(entry.get("selected_at", "")))
        if not old_topic or not selected_at or selected_at < cutoff:
            continue
        similarity = _topic_similarity(topic, old_topic)
        if similarity >= 0.62:
            return old_topic
    return None


def _cluster_similarity(left: dict[str, Any], right: dict[str, Any]) -> float:
    left_tokens = informative_tokens(left.get("title", ""))
    right_tokens = informative_tokens(right.get("title", ""))
    if not left_tokens or not right_tokens:
        return 0.0
    shared = len(left_tokens & right_tokens)
    jaccard = shared / len(left_tokens | right_tokens)
    containment = shared / min(len(left_tokens), len(right_tokens))
    return max(jaccard, 0.72 * containment)


def build_fallback_candidates(headlines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build conservative story clusters when model-assisted clustering is unavailable."""
    candidates: list[dict[str, Any]] = []
    seen_clusters: set[tuple[int, ...]] = set()
    for anchor in headlines:
        cluster = [
            article for article in headlines
            if article["id"] == anchor["id"]
            or _cluster_similarity(anchor, article) >= 0.34
        ]
        cluster = sorted(cluster, key=lambda item: item["published"], reverse=True)
        ids = tuple(sorted({int(item["id"]) for item in cluster}))
        publishers = {
            _publisher_key(str(item.get("publisher", "")))
            for item in cluster
            if _publisher_key(str(item.get("publisher", "")))
            and not _publisher_is_promotional(str(item.get("publisher", "")), anchor["title"])
        }
        trusted = {
            _publisher_key(str(item.get("publisher", "")))
            for item in cluster
            if _publisher_is_trusted_independent(
                str(item.get("publisher", "")), anchor["title"]
            )
        }
        if (
            len(ids) < 2
            or len(publishers) < 2
            or len(trusted) < 2
            or ids in seen_clusters
        ):
            continue
        seen_clusters.add(ids)
        candidates.append({
            "topic": anchor["title"].strip(),
            "reason": "A recurring science story represented by distinct recent headlines.",
            "headline_ids": list(ids),
        })
    return candidates


def score_topic_candidates(
    candidates: list[dict[str, Any]],
    headlines: list[dict[str, Any]],
    history: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Validate candidates and rank by breadth, source diversity and freshness."""
    current = _utc_now(now)
    by_id = {int(item["id"]): item for item in headlines}
    ranked: list[dict[str, Any]] = []
    seen_topics: set[str] = set()

    for candidate in candidates:
        topic = re.sub(r"\s+", " ", str(candidate.get("topic", "")).strip())
        if not topic:
            continue
        if is_editorial_roundup(topic):
            print(
                f"TOPIC CANDIDATE REJECTED: {topic!r} is a roundup/listicle, not one "
                "specific science or technology development.",
                flush=True,
            )
            continue
        ids_raw = candidate.get("headline_ids", [])
        if not isinstance(ids_raw, list):
            continue
        ids: list[int] = []
        for value in ids_raw:
            if isinstance(value, bool):
                continue
            try:
                article_id = int(value)
            except (TypeError, ValueError):
                continue
            if article_id in by_id and article_id not in ids:
                ids.append(article_id)
        raw_supporting = [by_id[item] for item in ids]
        topic_terms = informative_tokens(topic)
        topic_specific_terms = topic_terms - GENERIC_TOPIC_TERMS
        if len(topic_specific_terms) < 2:
            print(
                f"TOPIC CANDIDATE REJECTED: {topic!r} is too broad; "
                "it has fewer than two story-specific terms beyond the named "
                "organisation, mission, place or generic science wording.",
                flush=True,
            )
            continue
        supporting: list[dict[str, Any]] = []
        for article in raw_supporting:
            article_text = (
                str(article.get("title", "")) + " "
                + str(article.get("summary", ""))
            )
            if is_editorial_roundup(str(article.get("title", ""))):
                continue
            article_terms = informative_tokens(article_text)
            shared_terms = sorted(topic_terms & article_terms)
            specific_shared_terms = sorted(topic_specific_terms & article_terms)
            # Count a publisher only when its own headline/short description
            # supports at least two concrete story details. Shared mission,
            # telescope, agency or place names alone are not enough.
            if len(specific_shared_terms) >= 2:
                supporting.append({
                    **article,
                    "topic_match_terms": shared_terms,
                    "story_specific_match_terms": specific_shared_terms,
                })
        all_publishers = {
            _publisher_key(str(item.get("publisher", "")))
            for item in supporting
            if _publisher_key(str(item.get("publisher", "")))
        }
        independent_publishers = {
            _publisher_key(str(item.get("publisher", "")))
            for item in supporting
            if _publisher_key(str(item.get("publisher", "")))
            and not _publisher_is_promotional(str(item.get("publisher", "")), topic)
        }
        trusted_publishers = {
            _publisher_key(str(item.get("publisher", "")))
            for item in supporting
            if _publisher_is_trusted_independent(str(item.get("publisher", "")), topic)
        }
        feeds = {str(item.get("feed", "")) for item in supporting if item.get("feed")}
        science_area = classify_topic_area(topic, feeds)
        # A "trend" must have meaningful cross-publisher depth, not merely
        # one article echoed by a second outlet. Require at least two distinct
        # headlines and two independent recognised science/mainstream publishers.
        print(
            "TOPIC CANDIDATE CHECK: "
            f"{topic!r} | cited headlines={len(ids)} | "
            f"directly matching={len(supporting)} | "
            f"independent publishers={len(independent_publishers)} | "
            f"trusted publishers={len(trusted_publishers)}",
            flush=True,
        )
        print(
            "TOPIC PUBLISHER AUDIT: "
            f"independent={sorted(independent_publishers)} | "
            f"trusted={sorted(trusted_publishers)}",
            flush=True,
        )
        if (
            len(supporting) < 2
            or len(independent_publishers) < 2
            or len(trusted_publishers) < 2
        ):
            print(
                "TOPIC CANDIDATE REJECTED: needs 2 directly matching headlines "
                "from at least 2 independent publishers, both recognised science/"
                "mainstream outlets.",
                flush=True,
            )
            continue

        evidence_terms = set().union(
            *(informative_tokens(str(item.get("title", ""))) for item in supporting)
        )
        grounded_terms = topic_terms & evidence_terms
        required_grounding = min(2, len(topic_terms))
        if not topic_terms or len(grounded_terms) < required_grounding:
            continue

        duplicate = _recent_duplicate(topic, history, now=current)
        if duplicate:
            continue

        age_values = [
            max(0.0, min(168.0, float(item.get("age_hours", 168.0))))
            for item in supporting
        ]
        oldest_supporting_age = max(age_values)
        mean_age = sum(age_values) / len(age_values)
        # A seven-day discovery window is useful for finding candidates, but
        # a daily Short should not label week-old coverage as a current trend.
        if oldest_supporting_age > MAX_SUPPORTING_HEADLINE_AGE_HOURS:
            print(
                f"TOPIC CANDIDATE REJECTED: {topic!r} has supporting coverage "
                f"{oldest_supporting_age:.1f}h old; the maximum allowed age is "
                f"{MAX_SUPPORTING_HEADLINE_AGE_HOURS:.0f}h.",
                flush=True,
            )
            continue
        freshness = max(0.0, 1.0 - mean_age / 168.0)
        source_diversity = min(len(independent_publishers), 4) / 4.0
        trusted_quality = min(len(trusted_publishers), 3) / 3.0
        article_breadth = min(len(supporting), 6) / 6.0
        feed_diversity = min(len(feeds), 4) / 4.0
        promotional_hits = sum(
            1 for item in supporting
            if any(
                term in str(item.get("title", "")).lower()
                for term in ("startup", "funding", "product launch", "new platform", "company announces")
            )
        )
        promotional_penalty = min(0.15, 0.04 * promotional_hits)
        score = max(
            0.0,
            0.32 * source_diversity
            + 0.16 * trusted_quality
            + 0.18 * article_breadth
            + 0.22 * freshness
            + 0.12 * feed_diversity
            - promotional_penalty,
        )
        # Rotate editorial lanes gently without overriding evidence or freshness.
        recent_cutoff = current - timedelta(days=21)
        recent_areas = []
        for entry in history:
            if str(entry.get("selector_version", "")) != TOPIC_SELECTOR_VERSION:
                continue
            selected_at = _parse_published(str(entry.get("selected_at", "")))
            if not selected_at or selected_at < recent_cutoff:
                continue
            previous_area = str(entry.get("science_area", "")).strip()
            if not previous_area:
                previous_area = classify_topic_area(str(entry.get("topic", "")))
            recent_areas.append(previous_area)
        score = max(0.0, score - min(0.18, 0.09 * recent_areas.count(science_area)))
        key = normalize_text(topic)
        if key in seen_topics:
            continue
        seen_topics.add(key)

        selected_headlines = sorted(
            supporting,
            key=lambda item: (
                item.get("published", ""),
                item.get("publisher", ""),
            ),
            reverse=True,
        )
        ranked.append({
            "topic": topic,
            "science_area": science_area,
            "reason": str(candidate.get("reason", "")).strip(),
            "headline_ids": ids,
            "score": round(score, 4),
            "headline_count": len(supporting),
            "publisher_count": len(independent_publishers),
            "all_publisher_count": len(all_publishers),
            "trusted_publisher_count": len(trusted_publishers),
            "independent_publishers": sorted(independent_publishers),
            "trusted_publishers": sorted(trusted_publishers),
            "feed_count": len(feeds),
            "mean_age_hours": round(mean_age, 1),
            "supporting_headlines": selected_headlines[:6],
        })

    ranked.sort(
        key=lambda item: (
            -float(item["score"]),
            -int(item["publisher_count"]),
            -int(item["headline_count"]),
            str(item["topic"]).lower(),
        )
    )
    return ranked


def build_selection_decision(
    selected: dict[str, Any],
    *,
    method: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    current = _utc_now(now)
    publishers = sorted({
        str(item.get("publisher", "Unknown publisher"))
        for item in selected.get("supporting_headlines", [])
    })
    feeds = sorted({
        str(item.get("feed", ""))
        for item in selected.get("supporting_headlines", [])
        if item.get("feed")
    })
    return {
        "topic": str(selected["topic"]),
        "selected_at": current.isoformat(),
        "selection_method": method,
        "trend_score": float(selected["score"]),
        "headline_count": int(selected["headline_count"]),
        "publisher_count": int(selected["publisher_count"]),
        "all_publisher_count": int(selected.get("all_publisher_count", selected["publisher_count"])),
        "trusted_publisher_count": int(selected.get("trusted_publisher_count", 0)),
        "feed_count": int(selected["feed_count"]),
        "mean_headline_age_hours": float(selected["mean_age_hours"]),
        "publishers": publishers,
        "independent_publishers": selected.get("independent_publishers", []),
        "trusted_publishers": selected.get("trusted_publishers", []),
        "science_areas": feeds,
        "science_area": selected.get("science_area", classify_topic_area(selected["topic"], feeds)),
        "reason": (
            f"Supported by {selected['headline_count']} distinct recent headlines "
            f"from {selected['publisher_count']} independent publishers, including "
            f"{selected.get('trusted_publisher_count', 0)} recognised science/mainstream sources, "
            f"across {selected['feed_count']} science-news feeds. The score combines "
            "coverage breadth and freshness; it is not a search-volume or view-count metric."
        ),
        "model_reason": str(selected.get("reason", "")),
        "supporting_headlines": selected.get("supporting_headlines", []),
        "trend_window_days": LOOKBACK_DAYS,
        "duplicate_cooldown_days": TOPIC_COOLDOWN_DAYS,
        "selector_version": TOPIC_SELECTOR_VERSION,
    }
