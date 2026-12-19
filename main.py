import json, os, random, re, time
from pathlib import Path
from google import genai
from google.genai import errors

API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
TOPIC = os.environ.get("VIDEO_TOPIC", "").strip() or "How quantum computers could change the future"
MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]

if not API_KEY:
    raise SystemExit("GEMINI_API_KEY is missing. Add it in GitHub Settings > Secrets and variables > Actions.")

PROMPT = f"""
You are the science writer for Beyond Tomorrow, a science documentary channel.
Create an original, scientifically responsible YouTube Short about: {TOPIC}
Audience: general viewers. Write 120-160 total narration words in 6-8 scenes.
Start with a curiosity hook, explain one clear concept, distinguish facts from predictions,
avoid invented statistics or discoveries, give each scene a distinct visual direction,
use short captions, and end with a natural subscribe invitation.
Return ONLY JSON:
{{
 "title":"Title","hook":"Hook","description":"Description",
 "scenes":[{{"narration":"Spoken words","caption":"Short caption",
 "visual_direction":"Concrete visual idea","fact_note":"Claim to verify"}}],
 "sources_to_verify":["Reliable source"]
}}
"""

def generate():
    client = genai.Client(api_key=API_KEY)
    last_error = None
    try:
        for model in MODELS:
            for attempt in range(1, 4):
                print(f"Trying Gemini model {model}, attempt {attempt}/3")
                try:
                    response = client.models.generate_content(
                        model=model, contents=PROMPT,
                        config={"response_mime_type": "application/json"}
                    )
                    if not response or not response.text:
                        raise RuntimeError("Gemini returned an empty response.")
                    print("Generated with", model)
                    return response.text, model
                except errors.APIError as exc:
                    last_error = exc
                    code = getattr(exc, "code", None)
                    print(f"Gemini API error {code}: {exc}")
                    if code == 404:  # model unavailable for this key/project: try next model
                        break
                    if code not in (429, 500, 502, 503, 504):
                        raise
                    if attempt < 3:
                        delay = min(30, 2 ** attempt) + random.uniform(.5, 2)
                        print(f"Temporary failure; retrying in {delay:.1f}s")
                        time.sleep(delay)
        raise RuntimeError(
            "All configured Gemini models failed. Confirm this API key's project has Gemini API access. "
            f"Last error: {last_error}"
        )
    finally:
        client.close()

def main():
    raw, model = generate()
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    data = json.loads(raw)
    for key in ("title", "hook", "description", "scenes", "sources_to_verify"):
        if key not in data:
            raise ValueError(f"Generated script missing {key}")
    if not isinstance(data["scenes"], list) or not 6 <= len(data["scenes"]) <= 8:
        raise ValueError("Gemini must return 6-8 scenes")
    for i, scene in enumerate(data["scenes"], 1):
        for key in ("narration", "caption", "visual_direction"):
            if not isinstance(scene.get(key), str) or not scene[key].strip():
                raise ValueError(f"Scene {i} missing {key}")
    data["generation_model"] = model
    out = Path("output")
    out.mkdir(exist_ok=True)
    (out / "script.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"SUCCESS: {len(data['scenes'])} scenes saved to output/script.json")

if __name__ == "__main__":
    main()
