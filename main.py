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
    "gemini-2.5-flash",
    "gemini-2.0-flash",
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
