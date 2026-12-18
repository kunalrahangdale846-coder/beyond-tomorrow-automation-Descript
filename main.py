
import os
import json
from pathlib import Path
from google import genai

API_KEY = os.environ.get("GEMINI_API_KEY")
TOPIC = os.environ.get("VIDEO_TOPIC", "").strip()

if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY is missing")

if not TOPIC:
    TOPIC = "How quantum computers could change the future"

client = genai.Client(api_key=API_KEY)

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

print("Generating structured science script...")

response = client.models.generate_content(
    model="gemini-3.8-flash",
    contents=prompt
)

raw = response.text.strip()

if raw.startswith("```"):
    raw = raw.split("\n", 1)[1]
    raw = raw.rsplit("```", 1)[0].strip()

data = json.loads(raw)

if not isinstance(data.get("scenes"), list) or len(data["scenes"]) < 4:
    raise RuntimeError("Invalid script: insufficient scenes")

for scene in data["scenes"]:
    for field in ("narration", "caption", "visual_direction"):
        if not scene.get(field):
            raise RuntimeError(f"Missing scene field: {field}")

output = Path("output")
output.mkdir(exist_ok=True)

(output / "script.json").write_text(
    json.dumps(data, indent=2, ensure_ascii=False),
    encoding="utf-8"
)

print("SUCCESS: Structured script generated.")
print("Title:", data.get("title"))
print("Scenes:", len(data["scenes"]))
print("Saved to output/script.json")

client.close()
