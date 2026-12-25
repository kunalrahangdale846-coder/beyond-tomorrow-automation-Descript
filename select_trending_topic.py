"""Run the lightweight, reviewable science-topic selection stage without rendering video."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
import json
import os

from main import API_KEY, discover_trending_topic, make_genai_client
from topic_selector import record_topic_history


OUT = Path("output")
TOPIC_HISTORY_FILE = Path(
    os.environ.get("TOPIC_HISTORY_FILE", ".cache/topic_history.json")
)


def _write_github_outputs(topic: str, decision: dict[str, Any]) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT", "").strip()
    if output_path:
        delimiter = "BT_TOPIC_SELECTION_OUTPUT"
        with open(output_path, "a", encoding="utf-8") as handle:
            handle.write(f"topic<<{delimiter}\n{topic}\n{delimiter}\n")
            handle.write(f"trend_score={decision['trend_score']}\n")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path:
        return
    lines = [
        "# Beyond Tomorrow — Trending science topic",
        "",
        f"## {topic}",
        "",
        str(decision.get("reason", "")),
        "",
        f"- Selection method: {decision.get('selection_method', 'unknown')}",
        f"- Trend score: {decision.get('trend_score', 0):.3f}",
        f"- Independent publishers: {decision.get('publisher_count', 0)}",
        f"- Recognised science/mainstream publishers: {decision.get('trusted_publisher_count', 0)}",
        f"- Supporting headlines: {decision.get('headline_count', 0)}",
        f"- Mean headline age: {decision.get('mean_headline_age_hours', 0):.1f} hours",
        "",
        "## Supporting headlines",
        "",
    ]
    for item in decision.get("supporting_headlines", []):
        lines.append(
            f"- [{item['title']}]({item['url']}) — {item['publisher']} "
            f"({item['published']})"
        )
    alternatives = decision.get("alternatives", [])
    if alternatives:
        lines.extend(["", "## Other qualified topics", ""])
        for item in alternatives:
            lines.append(
                f"- **{item['topic']}** — score {item['trend_score']:.3f}; "
                f"{item['publisher_count']} independent publishers, "
                f"{item.get('trusted_publisher_count', 0)} trusted, "
                f"{item['headline_count']} headlines"
            )
    lines.extend([
        "",
        "> This ranking uses recent cross-publisher headline coverage and freshness. "
        "It is not a search-volume, view-count or scientific-evidence metric. "
        "Scientific claims must be verified against primary sources before scripting.",
    ])
    with open(summary_path, "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    client = make_genai_client() if API_KEY else None
    try:
        topic, headlines, decision = discover_trending_topic(client)
    finally:
        if client is not None:
            client.close()

    record_topic_history(
        TOPIC_HISTORY_FILE,
        topic,
        selected_at=datetime.fromisoformat(
            str(decision["selected_at"]).replace("Z", "+00:00")
        ),
        mode="automatic",
    )

    report = {
        "selected_topic": topic,
        "decision": decision,
        "scanned_headline_count": len(headlines),
        "headline_discovery_only": True,
        "scientific_claims_verified": False,
    }
    (OUT / "topic_selection.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (OUT / "selected_topic.txt").write_text(topic + "\n", encoding="utf-8")
    _write_github_outputs(topic, decision)
    print(
        f"TOPIC SELECTION COMPLETE: {topic} | "
        f"{decision['publisher_count']} publishers | "
        f"score {decision['trend_score']:.3f} | "
        f"scanned {len(headlines)} headlines.",
        flush=True,
    )
    print("No video render, TTS request or YouTube upload was started.", flush=True)


if __name__ == "__main__":
    main()
