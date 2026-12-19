import os
import json
import time
import random
from pathlib import Path

from google import genai
from google.genai import errors

API_KEY = os.environ.get("GEMINI_API_KEY")
TOPIC = os.environ.get("VIDEO_TOPIC", "").strip() or "How quantum computers could change the future"

# Keep the model configurable because model availability can vary by API project.
PRIMARY_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
FALLBACK_MODELS = ["gemini-2.0-flash", "gemini-2.5-flash-lite"]

if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY is missing from GitHub repository secrets.")

client = genai.Client(api_key=API_KEY)

PROMPT = f""" You are the science writer for Beyond Tomorrow, a science and emerging technology YouTube Shorts channel. Write an original, engaging, scientifically responsible vertical-video script about: {TOPIC} Return JSON only, with exactly this structure: {{ "title": "Short title", "hook": "Opening hook", "description": "YouTube description", "scenes": [ {{ "narration": "One short spoken passage", "caption": "Short on-screen caption, ideally 3-8 words", "visual_direction": "Concrete visual description suitable for footage or an image", "fact_note": "Claim that should be checked" }} ], "sources_to_verify": ["Reliable source or reference"] }} Requirements: - 6 to 8 scenes; total narration about 120-160 words. - A strong curiosity-driven opening and natural closing invitation. - Every scene must have a distinct visual direction. - Explain proven facts accurately and clearly distinguish predictions. - Do not invent statistics, citations, discoveries, or experimental results. - Do not claim a speculative technology already works. - Avoid unsupported superlatives and misleading clickbait. """

def generate(model):
    for attempt in range(4):
        try:
            print(f"Gemini model {model}, attempt {attempt + 1}/4")
            response = client.models.generate_content(
                model=model,
                contents=PROMPT,
                config={
                    "response_mime_type": "application/json",
                    "temperature": 0.65,
                },
            )
            if not response.text:
                raise RuntimeError("Gemini returned an empty response.")
            return response.text
        except errors.APIError as exc:
            code = getattr(exc, "code", None)
            print(f"Gemini API error {code}: {exc}")
            if code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
            delay = min(45, 2 ** (attempt + 1)) + random.uniform(0.5, 2.0)
            print(f"Temporary API failure; waiting {delay:.1f}s.")
            time.sleep(delay)

def parse_json(raw):
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1]
        raw = raw.rsplit("```", 1)[0].strip()
    return json.loads(raw)

def validate(data):
    for key in ("title", "hook", "description", "scenes", "sources_to_verify"):
        if key not in data:
            raise ValueError(f"Gemini response is missing '{key}'.")
    scenes = data["scenes"]
    if not isinstance(scenes, list) or not 6 <= len(scenes) <= 8:
        raise ValueError("Gemini must return 6 to 8 scenes.")
    for i, scene in enumerate(scenes, 1):
        for key in ("narration", "caption", "visual_direction", "fact_note"):
            if not isinstance(scene.get(key), str) or not scene[key].strip():
                raise ValueError(f"Scene {i} has missing/invalid '{key}'.")
    return data

def main():
    print("Beyond Tomorrow script generation")
    print("Topic:", TOPIC)
    models = [PRIMARY_MODEL] + [m for m in FALLBACK_MODELS if m != PRIMARY_MODEL]
    last_error = None
    raw = None
    for model in models:
        try:
            raw = generate(model)
            print("Script generated with:", model)
            break
        except Exception as exc:
            last_error = exc
            print(f"Model {model} failed: {exc}")
    if raw is None:
        raise RuntimeError(f"All Gemini models failed. Last error: {last_error}")
    data = validate(parse_json(raw))
    out = Path("output")
    out.mkdir(exist_ok=True)
    (out / "script.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"SUCCESS: saved {out / 'script.json'} with {len(data['scenes'])} scenes")

if __name__ == "__main__":
    try:
        main()
    finally:
        client.close()
