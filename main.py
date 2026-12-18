
import os
import json
import time
import random
from pathlib import Path

from google import genai
from google.genai import errors

# -----------------------------------------
# CONFIGURATION
# -----------------------------------------

API_KEY = os.environ.get("GEMINI_API_KEY")
TOPIC = os.environ.get("VIDEO_TOPIC", "").strip()

PRIMARY_MODEL = "gemini-3.8-flash"

FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
]

if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY is missing")

if not TOPIC:
    TOPIC = "How quantum computers could change the future"

client = genai.Client(api_key=API_KEY)

# -----------------------------------------
# SCRIPT PROMPT
# -----------------------------------------

prompt = f"""
You are the original science writer for Beyond Tomorrow,
a science and emerging technology YouTube channel.

Create a highly engaging, scientifically responsible
YouTube Short about: {TOPIC}

Audience: General viewers, especially young adults.
Style: Fast-paced science documentary.
Target narration: 120-160 words.
Number of scenes: 6 to 8.

Requirements:
- Begin with a curiosity-driven hook.
- Explain one interesting scientific concept.
- Use accurate, verifiable facts.
- Never invent statistics or scientific discoveries.
- Separate proven facts from predictions.
- Give each scene a distinct visual direction.
- Avoid repeating the same information.
- End with a natural subscribe invitation.
- Do not copy existing videos or scripts.

Return ONLY valid JSON in this exact structure:

{{
  "title": "Video title",
  "hook": "Opening hook",
  "description": "YouTube description",
  "scenes": [
    {{
      "narration": "Words spoken in this scene",
      "caption": "Short on-screen caption",
      "visual_direction": "Specific visual direction",
      "fact_note": "Fact that needs verification"
    }}
  ],
  "sources_to_verify": [
    "Reliable scientific source or reference"
  ]
}}
"""

# -----------------------------------------
# GEMINI RETRY SYSTEM
# -----------------------------------------

def generate_with_retry(model):

    max_attempts = 4

    for attempt in range(max_attempts):

        try:
            print(
                f"Trying model: {model} "
                f"(attempt {attempt + 1}/{max_attempts})"
            )

            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config={
                    "response_mime_type": "application/json",
                    "temperature": 0.7,
                }
            )

            if not response.text:
                raise RuntimeError(
                    "Gemini returned an empty response"
                )

            print(f"SUCCESS: Generated using {model}")
            return response

        except errors.APIError as error:

            code = getattr(error, "code", None)

            print(f"Gemini API error: {code} - {error}")

            retryable = code in [429, 500, 502, 503, 504]

            if not retryable or attempt == max_attempts - 1:
                raise

            wait_time = min(60, 2 ** (attempt + 1))
            wait_time += random.uniform(1, 3)

            print(
                f"Temporary failure. "
                f"Retrying in {wait_time:.1f} seconds..."
            )

            time.sleep(wait_time)

# -----------------------------------------
# MODEL FALLBACK SYSTEM
# -----------------------------------------

def generate_script():

    models = [PRIMARY_MODEL] + FALLBACK_MODELS

    last_error = None

    for model in models:

        try:
            return generate_with_retry(model)

        except Exception as error:

            last_error = error

            print(
                f"Model {model} failed: {error}"
            )

            print("Trying next available model...")

    raise RuntimeError(
        "All Gemini models failed. "
        f"Last error: {last_error}"
    )

# -----------------------------------------
# JSON CLEANING AND VALIDATION
# -----------------------------------------

def clean_json(raw):

    raw = raw.strip()

    if raw.startswith("```"):

        raw = raw.split("\n", 1)[1]

        raw = raw.rsplit("```", 1)[0].strip()

    return raw


def validate_script(data):

    required = [
        "title",
        "hook",
        "description",
        "scenes",
        "sources_to_verify"
    ]

    for field in required:

        if field not in data:
            raise RuntimeError(
                f"Missing required field: {field}"
            )

    scenes = data["scenes"]

    if not isinstance(scenes, list):
        raise RuntimeError("Scenes must be a list")

    if not 6 <= len(scenes) <= 8:
        raise RuntimeError(
            "Script must contain 6 to 8 scenes"
        )

    for index, scene in enumerate(scenes, start=1):

        for field in (
            "narration",
            "caption",
            "visual_direction",
            "fact_note"
        ):

            if not scene.get(field):
                raise RuntimeError(
                    f"Scene {index} is missing {field}"
                )

    return data

# -----------------------------------------
# MAIN EXECUTION
# -----------------------------------------

try:

    print("Beyond Tomorrow Script Generator")
    print("Topic:", TOPIC)

    print("Generating structured science script...")

    response = generate_script()

    raw = clean_json(response.text)

    data = json.loads(raw)

    data = validate_script(data)

    output = Path("output")
    output.mkdir(exist_ok=True)

    script_path = output / "script.json"

    script_path.write_text(
        json.dumps(
            data,
            indent=2,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )

    print("--------------------------------")
    print("SUCCESS: Science script generated")
    print("Model:", getattr(response, "model_version", "Gemini"))
    print("Title:", data["title"])
    print("Scenes:", len(data["scenes"]))
    print("Saved:", script_path)
    print("--------------------------------")

finally:

    client.close()
