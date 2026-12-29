"""Topic-alignment gates for scholarly evidence used by Beyond Tomorrow.

Headline discovery is not scientific evidence. When Gemini Search grounding is
unavailable, this module prevents unrelated OpenAlex abstracts from being
promoted into the research basis simply because they share generic terms.
"""
from __future__ import annotations

import re
from typing import Any


_GENERIC = {
    "the", "and", "for", "with", "from", "into", "about", "using", "your",
    "new", "latest", "research", "study", "studies", "science", "scientific",
    "technology", "technologies", "development", "developments", "how", "what",
    "when", "where", "ready", "get", "getting", "ai", "artificial", "intelligence",
}


def _tokens(value: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-z0-9]+", str(value).lower())
        if len(token) > 2 and token not in _GENERIC
    }


def _is_brain_interface_topic(topic: str) -> bool:
    value = str(topic).lower()
    return (
        any(term in value for term in ("brain", "cerebral", "cortex", "neural", "neuro"))
        and any(term in value for term in (
            "ai", "interface", "computer", "electrode", "implant", "neural",
            "brain-machine", "brain machine", "neurotechnology",
        ))
    )


def scholarly_topic_match_score(topic: str, source: dict[str, Any]) -> int:
    """Score a paper against a topic using substantive concepts, not publisher names."""
    title = str(source.get("title", ""))
    abstract = str(source.get("abstract", ""))
    text = f"{title} {abstract}".lower()
    tokens = _tokens(text)

    if _is_brain_interface_topic(topic):
        anatomy = {
            "brain", "cerebral", "cortex", "cortical", "neural", "neuron",
            "neurons", "neuro", "intracortical", "nervous",
        }
        interface = {
            "interface", "computer", "electrode", "electrodes", "microelectrode",
            "microelectrodes", "implant", "implants", "probe", "probes", "array",
            "arrays", "decoding", "neuroprosthetic", "neuroprosthetics",
            "electrophysiology", "electroencephalography", "bci",
        }
        anatomy_matches = tokens & anatomy
        interface_matches = tokens & interface
        # Require both the biological target and an actual interface/recording
        # technology. A general brain/sleep paper is not BCI research.
        if not anatomy_matches or not interface_matches:
            return 0
        return len(anatomy_matches) + len(interface_matches)

    topic_tokens = _tokens(topic)
    topic_tokens -= {
        "nasa", "esa", "webb", "jwst", "space", "station", "iss", "telescope",
        "science", "scientific", "research", "study", "studies",
    }
    if not topic_tokens:
        return 0
    overlap = topic_tokens & tokens
    minimum_matches = min(2, len(topic_tokens))
    return len(overlap) if minimum_matches and len(overlap) >= minimum_matches else 0


def filter_relevant_scholarly_records(
    topic: str, sources: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Keep only abstracts that substantively match the selected science topic."""
    accepted: list[dict[str, Any]] = []
    rejected: list[str] = []
    topic_tokens = _tokens(topic)
    topic_tokens -= {
        "nasa", "esa", "webb", "jwst", "space", "station", "iss", "telescope",
        "science", "scientific", "research", "study", "studies",
    }
    minimum_score = 2 if _is_brain_interface_topic(topic) or len(topic_tokens) > 1 else 1
    for source in sources:
        score = scholarly_topic_match_score(topic, source)
        if score >= minimum_score:
            accepted.append(source)
        else:
            rejected.append(str(source.get("title", "Untitled scholarly record")))
    return accepted, rejected
