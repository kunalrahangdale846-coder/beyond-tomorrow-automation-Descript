"""Run the lightweight, reviewable science-topic selection stage without rendering video."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import json
import os

import main as main_module
from main import API_KEY, discover_trending_topic, make_genai_client
from topic_selector import TOPIC_SELECTOR_VERSION, record_topic_history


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
            exhausted = bool(decision.get("gemini_quota_exhausted", main_module.GEMINI_QUOTA_EXHAUSTED))
            handle.write(f"gemini_quota_exhausted={str(exhausted).lower()}\n")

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


def _write_no_selection_report(reason: str) -> None:
    """A scheduled scan with no defensible story is a valid outcome, not a broken job."""
    TOPIC_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not TOPIC_HISTORY_FILE.exists():
        TOPIC_HISTORY_FILE.write_text(
            json.dumps({"topics": []}, indent=2),
            encoding="utf-8",
        )
    report = {
        "selected_topic": None,
        "selection_status": "no_qualified_topic",
        "reason": reason,
        "headline_discovery_only": True,
        "scientific_claims_verified": False,
    }
    (OUT / "topic_selection.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (OUT / "selected_topic.txt").write_text(
        "NO QUALIFIED TOPIC — do not start video generation." + chr(10),
        encoding="utf-8",
    )
    output_path = os.environ.get("GITHUB_OUTPUT", "").strip()
    if output_path:
        with open(output_path, "a", encoding="utf-8") as handle:
            # Write a truly empty output value. Escaped backslash-n text would be
            # parsed as part of the topic and could incorrectly trigger video generation.
            handle.write("topic=" + chr(10))
            handle.write("selection_status=no_qualified_topic" + chr(10))
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(
                "# Beyond Tomorrow — No topic selected" + chr(10) + chr(10)
                + "No current science or technology story met the independent-source and freshness requirements. "
                + "No video, TTS or YouTube upload was started." + chr(10) + chr(10)
                + f"Reason: {reason}" + chr(10)
            )
    print(
        "NO QUALIFIED TOPIC TODAY: " + reason
        + " The scheduled selector completed safely without video generation.",
        flush=True,
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    topic_override = os.environ.get("BT_TOPIC_OVERRIDE", "").strip()
    topic_budget = max(0, min(1, int(os.environ.get("GEMINI_TOPIC_MAX_CALLS", "0"))))
    client = make_genai_client() if API_KEY and topic_budget > 0 and not topic_override else None
    try:
        if topic_override:
            # This override is for an explicitly requested rerender or manual
            # workflow_dispatch input. It bypasses trend selection and does not
            # write cooldown history; the generation job records it only after
            # successful final video QA.
            topic = topic_override
            headlines: list[dict[str, Any]] = []
            decision = {
                "topic": topic,
                "selected_at": datetime.now(timezone.utc).isoformat(),
                "selection_method": "explicit owner-requested topic override",
                "trend_score": 0.0,
                "headline_count": 0,
                "publisher_count": 0,
                "all_publisher_count": 0,
                "trusted_publisher_count": 0,
                "feed_count": 0,
                "mean_headline_age_hours": 0.0,
                "publishers": [],
                "independent_publishers": [],
                "trusted_publishers": [],
                "science_areas": ["ai_model_security"],
                "science_area": "ai_model_security",
                "reason": (
                    "Explicit rerender of a current technology story after earlier outputs "
                    "failed final QA. The topic-specific storyboard supplies primary and "
                    "independent sources; normal research, visual and final readiness gates "
                    "remain mandatory. Trend score is not calculated for a manual override."
                ),
                "model_reason": "Owner-requested rerender; not trend-ranked.",
                "supporting_headlines": [],
                "alternatives": [],
                "trend_window_days": 7,
                "duplicate_cooldown_days": 21,
                "selector_version": TOPIC_SELECTOR_VERSION,
            }
            print(
                f"OWNER-REQUESTED TOPIC OVERRIDE: {topic}. "
                "Trend history is not changed unless final video QA succeeds.",
                flush=True,
            )
        else:
            try:
                topic, headlines, decision = discover_trending_topic(client)
            except RuntimeError as exc:
                reason = str(exc)
                expected_no_selection = (
                    reason.startswith("No recent science topic met the selection rules")
                    or reason.startswith("Fewer than two recent science headlines were available")
                )
                if not expected_no_selection:
                    raise
                _write_no_selection_report(reason)
                return
    finally:
        if client is not None:
            client.close()

    if not topic_override:
        record_topic_history(
            TOPIC_HISTORY_FILE,
            topic,
            selected_at=datetime.fromisoformat(
                str(decision["selected_at"]).replace("Z", "+00:00")
            ),
            mode="automatic",
            science_area=decision.get("science_area"),
        )

    decision["gemini_quota_exhausted"] = bool(decision.get("gemini_quota_exhausted", main_module.GEMINI_QUOTA_EXHAUSTED))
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
