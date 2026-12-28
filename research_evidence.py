"""Source-evidence acceptance policy for Beyond Tomorrow production packages.

A current science/technology news topic is not required to have a matching
academic abstract in OpenAlex. The production gate accepts either a linked
research brief, a NASA primary-source package, or an official primary source
cross-checked by two independent reports from distinct publisher domains.
"""
from __future__ import annotations

from urllib.parse import urlparse
from typing import Any


def _https_url(value: Any) -> str:
    url = str(value or "").strip()
    if not url.startswith("https://"):
        return ""
    parsed = urlparse(url)
    if not parsed.netloc or parsed.username or parsed.password:
        return ""
    return url


def _distinct_domains(urls: list[str]) -> set[str]:
    return {urlparse(url).hostname.lower().removeprefix("www.") for url in urls if _https_url(url)}


def approve_research_package(
    research_sources: list[dict[str, Any]] | None,
) -> tuple[list[str], str]:
    """Return approved source URLs and the evidence mode; otherwise return empty tuple content."""
    items = research_sources if isinstance(research_sources, list) else []

    briefs = [
        item for item in items
        if isinstance(item, dict) and (
            "Google Search-grounded" in str(item.get("title", ""))
            or "OpenAlex scholarly research fallback" in str(item.get("title", ""))
        )
    ]
    if briefs:
        urls = []
        for candidate in str(briefs[0].get("url", "")).split(";"):
            url = _https_url(candidate)
            if url and url not in urls:
                urls.append(url)
        if len(urls) >= 3:
            mode = (
                "scholarly fallback; human fact-check required before upload"
                if "fallback" in str(briefs[0].get("title", "")).lower()
                else "Google Search-grounded primary-source research brief"
            )
            return urls, mode
        return [], ""

    nasa_sources = [
        item for item in items if isinstance(item, dict)
        and "NASA primary-source" in str(item.get("type", ""))
    ]
    nasa_urls = list(dict.fromkeys(
        url for item in nasa_sources if (url := _https_url(item.get("url")))
    ))
    if len(nasa_urls) >= 3:
        return nasa_urls, "topic-specific NASA primary-source editorial package"

    official_primary = [
        item for item in items if isinstance(item, dict)
        and "primary-source" in str(item.get("type", "")).lower()
        and (url := _https_url(item.get("url")))
        and url
    ]
    independent_reports = [
        item for item in items if isinstance(item, dict)
        and "independent" in str(item.get("type", "")).lower()
        and _https_url(item.get("url"))
    ]
    primary_urls = list(dict.fromkeys(_https_url(item.get("url")) for item in official_primary))
    independent_urls = list(dict.fromkeys(_https_url(item.get("url")) for item in independent_reports))
    independent_urls = [url for url in independent_urls if url]
    all_urls = list(dict.fromkeys(primary_urls + independent_urls))
    publisher_domains = _distinct_domains(independent_urls)
    all_domains = _distinct_domains(all_urls)

    if (
        len(primary_urls) >= 1
        and len(independent_urls) >= 2
        and len(publisher_domains) >= 2
        and len(all_domains) >= 3
    ):
        return all_urls, "one official primary source cross-checked by two independent publishers"

    return [], ""
