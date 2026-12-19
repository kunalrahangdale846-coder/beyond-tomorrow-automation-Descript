import json
import os
import random
import re
import time
from pathlib import Path

from google import genai
from google.genai import errors

API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
TOPIC = os.environ.get("VIDEO_TOPIC", "").strip() or "How quantum computers could change the future"
MODELS = [
    os.environ.get("SCRIPT_MODEL", "").strip(),
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
]
MODELS = list(dict.fromkeys(m for m in MODELS if m))
TARGET_WORDS = (120, 150)

if not API_KEY:
    raise SystemExit("GEMINI_API_KEY is missing. Add it in GitHub Settings > Secrets and variables > Actions.")

PROMPT = f"""
You are the lead science writer and storyboard director for Beyond Tomorrow,
a high-quality hybrid science documentary channel.

Create an original YouTube Short about this topic:
{TOPIC}

FORMAT AND STORY:
- Target total spoken narration: 120-150 words (approximately 55-65 seconds).
- Create exactly 7 scenes.
- Start with a compelling curiosity hook in the first sentence.
- Build a clear story: hook, question, explanation, evidence/example, implication, takeaway.
- Use accurate, accessible language. Do not invent discoveries, statistics, quotes, or research.
- Clearly distinguish established science from hypotheses or future predictions.
- Each scene must have 2 or 3 distinct visual shots.
- Every shot must describe a different camera composition or moment, not just a synonym.
- Visuals should be cinematic, photorealistic or scientifically clear, vertical 9:16.
- Do not ask image models to render text, labels, logos, watermarks, subtitles, or UI.
- Prefer actual scientific subjects and plausible environments over generic abstract backgrounds.
- Include a source URL or a precise source name for every important factual claim.
- Captions should be short (2-6 words), readable, and not repeat the entire narration.
- Avoid clickbait that makes a false promise.
- End with a natural, brief invitation to follow Beyond Tomorrow.

Return ONLY valid JSON with this exact shape:
{{
  "title": "Short, compelling title",
  "hook": "Opening hook",
  "description": "Two or three sentence description",
  "scenes": [
    {{
      "narration": "Spoken narration for this scene.",
      "caption": "SHORT ON-SCREEN CAPTION",
      "visual_direction": "Overall visual direction for this scene.",
      "fact_note": "Factual claim and what needs verification.",
      "shots": [
        {{
          "visual_prompt": "Detailed, self-contained image/video prompt, vertical 9:16, no text",
          "search_query": "Short search query for real footage or a licensed image",
          "shot_type": "real_footage or ai_illustration"
        }},
        {{
          "visual_prompt": "A clearly different visual prompt",
          "search_query": "Different short search query",
          "shot_type": "real_footage or ai_illustration"
        }}
      ]
    }}
  ],
  "sources_to_verify": [
    "Source name and URL where possible"
  ]
}}

Make shot prompts concrete: identify the subject, setting, lighting, camera framing, movement potential,
and scientific details. For real-world science, do not depict impossible or misleading details as fact.
"""

def parse_json(raw: str) -> dict:
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    return json.loads(raw)

def validate_script(data: dict) -> int:
    required = ("title", "hook", "description", "scenes", "sources_to_verify")
    for key in required:
        if key not in data:
            raise ValueError(f"Generated script missing {key}")

    scenes = data["scenes"]
    if not isinstance(scenes, list) or len(scenes) != 7:
        raise ValueError("Gemini must return exactly 7 scenes")

    words = 0
    for i, scene in enumerate(scenes, 1):
        for key in ("narration", "caption", "visual_direction", "fact_note"):
            if not isinstance(scene.get(key), str) or not scene[key].strip():
                raise ValueError(f"Scene {i} missing {key}")
        words += len(re.findall(r"\b[\w’'-]+\b", scene["narration"]))
        shots = scene.get("shots")
        if not isinstance(shots, list) or not 2 <= len(shots) <= 3:
            raise ValueError(f"Scene {i} must contain 2-3 visual shots")
        for j, shot in enumerate(shots, 1):
            for key in ("visual_prompt", "search_query"):
                if not isinstance(shot.get(key), str) or not shot[key].strip():
                    raise ValueError(f"Scene {i}, shot {j} missing {key}")
    if not TARGET_WORDS[0] <= words <= TARGET_WORDS[1]:
        raise ValueError(f"Narration has {words} words; target is {TARGET_WORDS[0]}-{TARGET_WORDS[1]}")
    if not isinstance(data["sources_to_verify"], list) or not data["sources_to_verify"]:
        raise ValueError("At least one source_to_verify entry is required")
    return words

def generate():
    client = genai.Client(api_key=API_KEY)
    last_error = None
    try:
        for model in MODELS:
            for attempt in range(1, 4):
                print(f"Trying script model {model}, attempt {attempt}/3")
                try:
                    response = client.models.generate_content(
                        model=model,
                        contents=PROMPT,
                        config={"response_mime_type": "application/json"},
                    )
                    if not response or not response.text:
                        raise RuntimeError("Gemini returned an empty response.")
                    data = parse_json(response.text)
                    word_count = validate_script(data)
                    data["generation_model"] = model
                    data["narration_word_count"] = word_count
                    return data
                except errors.APIError as exc:
                    last_error = exc
                    code = getattr(exc, "code", None)
                    print(f"Gemini API error {code}: {exc}")
                    if code == 404:
                        break
                    if code not in (429, 500, 502, 503, 504):
                        raise
                    if attempt < 3:
                        delay = min(30, 2 ** attempt) + random.uniform(.5, 2)
                        print(f"Temporary failure; retrying in {delay:.1f}s")
                        time.sleep(delay)
                except (json.JSONDecodeError, ValueError) as exc:
                    last_error = exc
                    print(f"Generated script failed validation: {exc}")
                    if attempt < 3:
                        time.sleep(2)
        raise RuntimeError(
            "All configured Gemini script attempts failed validation or API access. "
            f"Last error: {last_error}"
        )
    finally:
        client.close()

def main():
    data = generate()
    out = Path("output")
    out.mkdir(exist_ok=True)
    path = out / "script.json"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"SUCCESS: {len(data['scenes'])} scenes, "
        f"{data['narration_word_count']} narration words saved to {path}"
    )

if __name__ == "__main__":
    main()
