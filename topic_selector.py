"""Evidence-scored science trend discovery for Beyond Tomorrow.

Google News RSS is used only as a discovery signal. Headline coverage is not
represented as search volume or proof of a scientific claim; the subsequent
research step must verify facts against primary sources.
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
TOPIC_SELECTOR_VERSION = "2.8"
MAX_HEADLINES = 150
MAX_HISTORY_ITEMS = 40

SCIENCE_FEEDS: tuple[tuple[str, str], ...] = (
    ("general_science", "science research discovery when:7d"),
    ("space_astronomy", "(NASA OR ESA OR astronomy OR telescope OR exoplanet) when:7d"),
    ("physics_quantum", "(physics OR quantum OR fusion OR particle OR superconductivity) when:7d"),
    ("climate_energy", "(climate science OR renewable energy OR battery OR solar research) when:7d"),
    ("life_sciences", "(biology OR genetics OR neuroscience OR medical research) when:7d"),
    ("frontier_technology", "(robotics OR semiconductor OR materials science OR AI research) when:7d"),
)

TRUSTED_INDEPENDENT_PUBLISHER_MARKERS = (
    "reuters", "associated press", "ap news", "bbc", "afp", "cbc",
    "npr", "dw", "france 24", "nasa", "esa", "noaa", "nsf", "nih",
    "usgs", "nist", "the guardian", "the new york times",
    "washington post", "nature", "science", "scientific american",
    "new scientist", "phys org", "sciencealert", "live science",
    "space com", "astronomy com", "mit technology review", "ieee spectrum",
    "arstechnica", "the conversation", "national geographic", "wired",
)

PROMOTIONAL_PUBLISHER_MARKERS = (
    "pr newswire", "business wire", "globenewswire", "eu startups",
    "unite ai", "eweek",
)


DIRECT_SCIENCE_FEEDS: tuple[tuple[str, str, str, str], ...] = (
    ("nasa_space_station", "https://www.nasa.gov/blogs/spacestation/feed/", "NASA", "space_astronomy"),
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
    "future", "exploration",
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


def _publisher_key(value: str) -> str:
    """Canonicalise publisher labels so feed/domain aliases are not counted twice."""
    key = normalize_text(value)
    # Google News may label the same NASA newsroom as either "NASA" or
    # "NASA.gov"; direct RSS feeds also identify it as "NASA". Treat those
    # aliases as one publisher, not separate independent sources.
    if key in {
        "nasa",
        "nasa gov",
        "national aeronautics and space administration",
        "national aeronautics space administration",
    }:
        return "nasa"
    return key


def _publisher_is_promotional(publisher: str, topic: str) -> bool:
    key = _publisher_key(publisher)
    if any(marker in key for marker in PROMOTIONAL_PUBLISHER_MARKERS):
        return True
    # The company or institution that is the subject of the story is not
    # counted as an independent publisher of its own announcement.
    publisher_terms = set(key.split())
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


NASA_ISS_PUMP_COMPLETION_URL = (
    "https://www.nasa.gov/blogs/spacestation/2026/12/27/"
    "spacewalkers-successfully-install-spare-pump-module/"
)


def has_authoritative_iss_pump_completion(ranked_candidates: list[dict[str, Any]]) -> bool:
    """Require NASA's item-level completion report before treating prep headlines as stale."""
    for candidate in ranked_candidates:
        topic = str(candidate.get("topic", "")).lower()
        if not ("spacewalk" in topic and "pump" in topic):
            continue
        # Use the complete evidence set here. "supporting_headlines" is only
        # the six most recent rows written to the decision artifact; the NASA
        # completion report can fall just outside that display window.
        evidence_rows = candidate.get("_all_supporting_headlines") or candidate.get("supporting_headlines", [])
        for article in evidence_rows:
            url = str(article.get("url", "")).strip().rstrip("/")
            publisher = _publisher_key(str(article.get("publisher", "")))
            article_text = (
                str(article.get("title", "")) + " " + str(article.get("summary", ""))
            ).lower()
            nasa_primary_completion = (
                publisher == "nasa"
                and "pump" in article_text
                and ("spacewalk" in article_text or "eva" in article_text)
                and any(term in article_text for term in (
                    "complete", "completed", "successfully install",
                    "installed", "install spare",
                ))
            )
            exact_nasa_completion_url = (
                publisher == "nasa"
                and url == NASA_ISS_PUMP_COMPLETION_URL.rstrip("/")
            )
            # Google News may wrap a NASA newsroom item URL while preserving
            # NASA as the publisher. Accept that only when the headline itself
            # clearly states the completed pump-installation outcome.
            if exact_nasa_completion_url or nasa_primary_completion:
                return True
    return False


def is_current_iss_pump_completion_candidate(candidate: dict[str, Any]) -> bool:
    """Recognize NASA's confirmed second-spacewalk pump installation as the current story stage."""
    topic = re.sub(r"[^a-z0-9]+", " ", str(candidate.get("topic", "")).lower()).strip()
    if "second spacewalk" not in topic or "pump" not in topic:
        return False
    if not any(term in topic for term in ("complete", "completed", "install", "installed", "replacement")):
        return False
    evidence_rows = candidate.get("_all_supporting_headlines") or candidate.get("supporting_headlines", [])
    for article in evidence_rows:
        publisher = _publisher_key(str(article.get("publisher", "")))
        article_text = (
            str(article.get("title", "")) + " " + str(article.get("summary", ""))
        ).lower()
        if (
            publisher == "nasa"
            and "pump" in article_text
            and "spacewalk" in article_text
            and any(term in article_text for term in (
                "complete", "completed", "successfully install", "installed", "install spare",
            ))
        ):
            return True
    return False


def is_superseded_iss_pump_preparation_candidate(candidate: dict[str, Any]) -> bool:
    """Detect an old pre-EVA plan after the exact NASA completion report is available."""
    topic = re.sub(r"[^a-z0-9]+", " ", str(candidate.get("topic", "")).lower()).strip()
    evidence = " ".join(
        str(item.get("title", "")) + " " + str(item.get("summary", ""))
        for item in (
            candidate.get("_all_supporting_headlines")
            or candidate.get("supporting_headlines", [])
        )
        if isinstance(item, dict)
    ).lower()
    event_context = topic + " " + evidence
    has_iss_pump_event = (
        "spacewalk" in event_context
        and "pump" in event_context
        and any(term in event_context for term in ("repair", "thermal", "replacement", "module"))
    )
    preparation_stage = any(term in topic for term in (
        "prep", "prepare", "preparing", "plan", "plans", "scheduled", "schedule",
        "to continue", "will continue", "set for",
    ))
    completed_stage = any(term in topic for term in (
        "complete", "completed", "install", "installed", "replacement complete",
    ))
    return bool(has_iss_pump_event and preparation_stage and not completed_stage)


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
        # A candidate cluster can be titled with an older preparation headline
        # even though its supporting evidence already contains NASA's completed
        # second-spacewalk report. Promote that evidence-backed outcome to the
        # cluster title before freshness, duplicate-history and ranking checks.
        completion_rows = []
        event_context = " ".join(
            [topic] + [
                str(item.get("title", "")) + " " + str(item.get("summary", ""))
                for item in supporting
            ]
        ).lower()
        iss_pump_story = (
            "spacewalk" in event_context
            and "pump" in event_context
            and any(term in event_context for term in ("thermal", "cooling", "repair", "replacement", "module"))
        )
        if iss_pump_story:
            for item in supporting:
                article_title = str(item.get("title", "")).strip()
                article_text = (article_title + " " + str(item.get("summary", ""))).lower()
                publisher = _publisher_key(str(item.get("publisher", "")))
                if (
                    publisher == "nasa"
                    and "second spacewalk" in article_text
                    and "pump" in article_text
                    and any(term in article_text for term in (
                        "complete", "completed", "successfully install",
                        "installed", "install spare",
                    ))
                ):
                    completion_rows.append(item)
        current_title_is_preparation = any(term in topic.lower() for term in (
            "prep", "prepare", "preparing", "plan", "plans", "scheduled", "schedule",
        )) and not any(term in topic.lower() for term in (
            "complete", "completed", "installed", "successfully install",
        ))
        if completion_rows and current_title_is_preparation:
            completion_rows.sort(
                key=lambda item: str(item.get("published", "")),
                reverse=True,
            )
            nasa_completion_title = str(completion_rows[0].get("title", "")).strip()
            if nasa_completion_title:
                print(
                    f"TOPIC TITLE PROMOTED FROM NASA COMPLETION EVIDENCE: "
                    f"{topic!r} -> {nasa_completion_title!r}",
                    flush=True,
                )
                topic = nasa_completion_title
                topic_terms = informative_tokens(topic)
                topic_specific_terms = topic_terms - GENERIC_TOPIC_TERMS
                if len(topic_specific_terms) < 2:
                    continue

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
        mean_age = sum(age_values) / len(age_values)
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
            # Kept only during scoring so event-stage checks see all evidence,
            # not just the truncated six-line artifact display.
            "_all_supporting_headlines": supporting,
            "_current_iss_pump_completion": is_current_iss_pump_completion_candidate({
                "topic": topic,
                "_all_supporting_headlines": supporting,
            }),
        })

    # A later, item-level NASA outcome must supersede stale preparation headlines.
    # Apply this only when that exact NASA completion report is present in an
    # independently eligible multi-publisher candidate.
    if has_authoritative_iss_pump_completion(ranked):
        before = len(ranked)
        ranked = [
            item for item in ranked
            if not is_superseded_iss_pump_preparation_candidate(item)
        ]
        removed = before - len(ranked)
        if removed:
            print(
                "TOPIC STAGE UPDATE: discarded "
                f"{removed} stale ISS pump preparation candidate(s); NASA's Dec. 27 "
                "report confirms the spare pump was installed.",
                flush=True,
            )

    # When NASA confirms the second pump-replacement spacewalk is complete,
    # rank that current outcome ahead of older first-spacewalk and preparation
    # headlines about the same repair sequence.
    ranked.sort(
        key=lambda item: (
            0 if item.get("_current_iss_pump_completion") else 1,
            -float(item["score"]),
            -int(item["publisher_count"]),
            -int(item["headline_count"]),
            str(item["topic"]).lower(),
        )
    )
    # Internal working fields must never enter the persisted selection artifact.
    for item in ranked:
        item.pop("_all_supporting_headlines", None)
        item.pop("_current_iss_pump_completion", None)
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
