
import os
from pathlib import Path
from google import genai

API_KEY = os.environ.get("GEMINI_API_KEY")
TOPIC = os.environ.get("VIDEO_TOPIC", "").strip()

if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY is missing.")

if not TOPIC:
    TOPIC = "How quantum computers could change the future"

client = genai.Client(api_key=API_KEY)

prompt = f"""
You are the science and technology scriptwriter
for a YouTube channel named Beyond Tomorrow.

Create an original, engaging YouTube Shorts script
about: {TOPIC}

Requirements:
1. Target length: 60-90 seconds.
2. Start with a powerful curiosity-driven hook.
3. Explain the science in simple English.
4. Include accurate and carefully qualified facts.
5. Do not invent statistics, discoveries or quotations.
6. Distinguish established facts from predictions.
7. Include scene-by-scene visual suggestions.
8. Finish with a natural call to subscribe.

Return:
- Video title
- Opening hook
- Complete narration
- Scene-by-scene visual instructions
- Suggested on-screen captions
- Three alternative titles
- Sources or references to verify independently

Do not copy existing YouTube scripts.
"""

print("Connecting to Gemini...")

response = client.models.generate_content(
    model="gemini-3.8-flash",
    contents=prompt
)

if not response.text:
    raise RuntimeError("Gemini returned an empty response.")

output_dir = Path("output")
output_dir.mkdir(exist_ok=True)

output_file = output_dir / "video_script.md"
output_file.write_text(response.text, encoding="utf-8")

print("SUCCESS: Script generated!")
print(f"Saved to: {output_file}")
print(response.text)

client.close()
