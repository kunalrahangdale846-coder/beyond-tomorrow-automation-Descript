"""Create a cinematic 9:16 science short with real footage, AI images and Edge TTS."""
from __future__ import annotations

import asyncio
import base64
import html
import json
import math
import os
import random
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import quote

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

W, H, FPS = 1080, 1920, 30
OUT = Path("output")
ASSETS = OUT / "assets"
CLIPS = OUT / "clips"
AI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
IMAGE_MODEL = os.environ.get("AI_IMAGE_MODEL", "gemini-nano-banana-3").strip()
ENABLE_AI_IMAGES = os.environ.get("ENABLE_AI_IMAGES", "true").lower() == "true"
VOICE = os.environ.get("TTS_VOICE", "en-US-AriaNeural")
VOICE_RATE = os.environ.get("TTS_RATE", "-2%")
SHOT_TRANSITION = 0.30
SCENE_TRANSITION = 0.35
CREDITS: list[dict[str, str]] = []
_CREDITED: set[tuple[str, str]] = set()
_SESSION = requests.Session()
_RETRY = Retry(total=3, backoff_factor=1.0, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=("GET",))
_SESSION.mount("https://", HTTPAdapter(max_retries=_RETRY))
_SESSION.headers.update({"User-Agent": "BeyondTomorrowScienceVideo/3.0 educational video project"})
_AI_CLIENT = None
_AI_DISABLED_REASON = ""


def run(command: list[str]) -> None:
    print("RUN:", " ".join(str(part) for part in command[:7]), "...", flush=True)
    subprocess.run([str(part) for part in command], check=True)


def media_duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, capture_output=True, text=True,
    )
    value = float(result.stdout.strip())
    if not math.isfinite(value) or value <= 0:
        raise RuntimeError(f"Invalid media duration: {path}")
    return value


def add_credit(kind: str, filename: str, source: str, creator: str, license_text: str, url: str, notes: str = "") -> None:
    key = (kind, filename)
    if key in _CREDITED:
        return
    _CREDITED.add(key)
    CREDITS.append({
        "type": kind, "filename": filename, "source": source,
        "creator": creator, "license": license_text,
        "source_url": url, "notes": notes,
    })


def clean_html(value: str) -> str:
    return re.sub(r"<[^>]+>", "", html.unescape(value or "")).strip()


def safe_download(url: str, target: Path, max_bytes: int = 120_000_000) -> Path:
    response = _SESSION.get(url, stream=True, timeout=(20, 60))
    response.raise_for_status()
    written = 0
    with target.open("wb") as stream:
        for chunk in response.iter_content(256 * 1024):
            if not chunk:
                continue
            written += len(chunk)
            if written > max_bytes:
                raise ValueError(f"Asset exceeds {max_bytes:,} byte download limit")
            stream.write(chunk)
    if not target.exists() or target.stat().st_size < 1500:
        raise ValueError("Downloaded media file is empty or too small")
    return target


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def nasa_video(query: str, scene_no: int, shot_no: int) -> Path | None:
    """Find NASA public-library video; item page and NASA centre are recorded for review."""
    try:
        response = _SESSION.get(
            "https://images-api.nasa.gov/search",
            params={"q": query, "media_type": "video", "page_size": 8}, timeout=35,
        )
        response.raise_for_status()
        items = response.json().get("collection", {}).get("items", [])
        for item in items:
            metadata = (item.get("data") or [{}])[0]
            listing_url = item.get("href")
            if not listing_url:
                continue
            listing = _SESSION.get(listing_url, timeout=30)
            listing.raise_for_status()
            urls = listing.json()
            candidates = [
                url for url in urls if isinstance(url, str)
                and url.lower().split("?")[0].endswith(".mp4")
                and "~orig" not in url.lower()
            ]
            for url in candidates[:3]:
                path = ASSETS / f"nasa_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
                try:
                    safe_download(url, path)
                    media_duration(path)
                    nasa_id = metadata.get("nasa_id", "unknown")
                    add_credit(
                        "NASA video", path.name, "NASA Image and Video Library",
                        metadata.get("center", "NASA"),
                        "NASA media; check the item page for any third-party restrictions",
                        f"https://images.nasa.gov/details/{nasa_id}",
                        "Confirm media item terms and third-party credits before public release.",
                    )
                    print(f"NASA VIDEO READY: {path}", flush=True)
                    return path
                except Exception as exc:
                    print(f"NASA candidate skipped: {exc}", flush=True)
    except Exception as exc:
        print(f"NASA search unavailable for '{query}': {exc}", flush=True)
    return None


def commons_image(query: str, scene_no: int, shot_no: int) -> Path | None:
    """Download public-domain, CC0, CC BY or CC BY-SA images with attribution data."""
    try:
        response = _SESSION.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query", "format": "json", "generator": "search",
                "gsrnamespace": 6, "gsrsearch": "filetype:bitmap " + query,
                "gsrlimit": 18, "prop": "imageinfo", "iiprop": "url|extmetadata",
                "iiurlwidth": 1600,
            }, timeout=35,
        )
        response.raise_for_status()
        pages = response.json().get("query", {}).get("pages", {})
        for page in pages.values():
            info = (page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata", {})
            license_name = clean_html((meta.get("LicenseShortName") or {}).get("value", ""))
            low = license_name.lower()
            allowed = (
                "public domain" in low or "cc0" in low or low.startswith("cc by")
            ) and "nc" not in low and "nd" not in low
            if not allowed:
                continue
            url = info.get("thumburl") or info.get("url")
            if not url:
                continue
            path = ASSETS / f"commons_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
            try:
                safe_download(url, path, max_bytes=30_000_000)
                with Image.open(path) as image:
                    image.verify()
                title = page.get("title", "Unknown file")
                page_url = "https://commons.wikimedia.org/wiki/" + quote(title.replace(" ", "_"))
                creator = clean_html((meta.get("Artist") or {}).get("value", "Unknown"))
                license_url = clean_html((meta.get("LicenseUrl") or {}).get("value", ""))
                add_credit(
                    "Wikimedia Commons image", path.name, "Wikimedia Commons",
                    creator, f"{license_name}; {license_url}", page_url,
                    "Attribution captured from file metadata; comply with the stated licence.",
                )
                print(f"COMMONS IMAGE READY: {path}", flush=True)
                return path
            except Exception as exc:
                print(f"Commons candidate skipped: {exc}", flush=True)
    except Exception as exc:
        print(f"Wikimedia search unavailable for '{query}': {exc}", flush=True)
    return None


def gemini_image(prompt: str, scene_no: int, shot_no: int) -> Path | None:
    """Generate an image with current Gemini Interactions API (Nano Banana 3)."""
    global _AI_CLIENT, _AI_DISABLED_REASON
    if not ENABLE_AI_IMAGES or not AI_KEY or _AI_DISABLED_REASON:
        if _AI_DISABLED_REASON and scene_no == 1 and shot_no == 1:
            print(f"Gemini image generation skipped for this run: {_AI_DISABLED_REASON}", flush=True)
        return None
    try:
        if _AI_CLIENT is None:
            from google import genai
            _AI_CLIENT = genai.Client(api_key=AI_KEY)
        detailed_prompt = (
            "Create a premium cinematic science-documentary still image in portrait 9:16. "
            "Photorealistic documentary cinematography, clear single focal subject, "
            "credible physical details, rich natural textures, atmospheric depth, "
            "professional lighting, strong composition that remains clear on a phone. "
            "No text, letters, captions, subtitles, labels, logos, watermarks or UI. "
            "Do not depict speculation as real documentary evidence. " + prompt
        )
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                interaction = _AI_CLIENT.interactions.create(
                    model=IMAGE_MODEL,
                    input=detailed_prompt,
                    response_format={
                        "type": "image",
                        "mime_type": "image/jpeg",
                        "aspect_ratio": "9:16",
                        "image_size": "1K",
                    },
                )
                output_image = getattr(interaction, "output_image", None)
                encoded = getattr(output_image, "data", None) if output_image else None
                if not encoded:
                    raise RuntimeError("Gemini image response did not contain output_image.data")
                image_bytes = base64.b64decode(encoded)
                path = ASSETS / f"ai_scene_{scene_no:02}_shot_{shot_no:02}.png"
                with Image.open(__import__("io").BytesIO(image_bytes)) as image:
                    image.convert("RGB").save(path, "PNG")
                with Image.open(path) as image:
                    image.verify()
                add_credit(
                    "AI-generated image", path.name,
                    f"Google Gemini image generation ({IMAGE_MODEL})", "AI-generated",
                    "Check Google AI terms and disclose synthetic imagery where applicable",
                    "https://aistudio.google.com/docs/image-generation",
                    "Illustrative AI-generated visual; not a real photograph or scientific observation.",
                )
                print(f"AI IMAGE READY: {path}", flush=True)
                return path
            except Exception as exc:
                last_error = exc
                message = str(exc)
                print(f"Gemini image attempt {attempt}/3 failed: {message}", flush=True)
                lowered = message.lower()
                if any(token in lowered for token in ("401", "403", "404", "permission_denied", "billing", "quota exceeded", "resource_exhausted", "rate limit", "model not found", "not supported")):
                    _AI_DISABLED_REASON = message[:240]
                    print("Disabling further Gemini image requests in this run; licensed source searches will continue.", flush=True)
                    break
                if attempt < 3:
                    time.sleep(min(16, 2 ** attempt))
        print(f"Gemini image generation failed for scene {scene_no}, shot {shot_no}: {last_error}", flush=True)
    except Exception as exc:
        print(f"Gemini image client could not start: {exc}", flush=True)
    return None


def get_visual(shot: dict, scene_no: int, shot_no: int) -> tuple[Path, str]:
    query = " ".join(re.sub(r"[^A-Za-z0-9 ]", " ", shot.get("search_query", "science")).split()[:12])
    prompt = shot.get("visual_prompt", query)
    print(f"Visual search scene {scene_no}, shot {shot_no}: {query}", flush=True)

    # First shot prioritizes real footage. The AI image is the next preference,
    # creating a hybrid documentary when the NASA library has a suitable clip.
    if shot_no == 1:
        path = nasa_video(query, scene_no, shot_no)
        if path:
            return path, "video"
    path = gemini_image(prompt, scene_no, shot_no)
    if path:
        return path, "image"
    path = commons_image(query, scene_no, shot_no)
    if path:
        return path, "image"
    # Try NASA as a final source for shot 2 as well.
    if shot_no != 1:
        path = nasa_video(query, scene_no, shot_no)
        if path:
            return path, "video"
    raise RuntimeError(
        f"No usable visual found for scene {scene_no}, shot {shot_no}. "
        "NASA, Gemini image generation and Wikimedia searches all failed. "
        "Check GEMINI_API_KEY, Nano Banana model access, and network availability. "
        "The renderer stops here rather than silently substituting a poor generic graphic."
    )


async def create_voice(scene: dict, scene_no: int) -> Path:
    path = ASSETS / f"voice_{scene_no:02}.mp3"
    communicator = edge_tts.Communicate(scene["narration"], voice=VOICE, rate=VOICE_RATE)
    await communicator.save(str(path))
    if not path.exists() or path.stat().st_size < 1000:
        raise RuntimeError(f"Edge TTS did not produce a usable file for scene {scene_no}")
    return path


def create_caption_overlay(scene: dict, scene_no: int, total: int) -> Path:
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    # Brand strip
    draw.rounded_rectangle((48, 54, 590, 145), radius=24, fill=(3, 12, 30, 198), outline=(68, 189, 255, 175), width=2)
    draw.text((76, 78), "BEYOND TOMORROW", font=font(32, True), fill=(95, 210, 255, 255))
    draw.text((75, 168), f"SCIENCE DOCUMENTARY • {scene_no:02}/{total:02}", font=font(22, True), fill=(240, 246, 255, 245))

    # High-contrast bottom caption, sized for mobile readability.
    draw.rounded_rectangle((48, 1325, 1032, 1715), radius=42, fill=(2, 8, 23, 220), outline=(55, 172, 245, 235), width=4)
    caption = re.sub(r"\s+", " ", scene.get("caption", "SCIENCE EXPLAINED")).strip().upper()
    face = font(66, True)
    lines: list[str] = []
    current = ""
    for word in caption.split():
        candidate = (current + " " + word).strip()
        if draw.textbbox((0, 0), candidate, font=face)[2] <= 850:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    y = 1430 if len(lines) <= 2 else 1370
    for line in lines[:3]:
        box = draw.textbbox((0, 0), line, font=face)
        line_width = box[2] - box[0]
        draw.text(((W - line_width) / 2, y), line, font=face, fill=(255, 255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255))
        y += 92
    path = ASSETS / f"caption_{scene_no:02}.png"
    canvas.save(path)
    return path


def render_shot(visual: Path, kind: str, seconds: float, destination: Path, shot_no: int) -> None:
    if kind == "video":
        source = ["-stream_loop", "-1", "-i", str(visual)]
    else:
        source = ["-loop", "1", "-framerate", str(FPS), "-i", str(visual)]
    # Alternating subtle camera motion keeps the adjacent shots visually distinct.
    if shot_no % 2:
        zoom = "min(zoom+0.00065,1.12)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    else:
        zoom = "min(zoom+0.00048,1.10)"
        x_expr = "iw/2-(iw/zoom/2)+10*sin(on/40)"
        y_expr = "ih/2-(ih/zoom/2)-8*sin(on/55)"
    vf = (
        f"fps={FPS},scale=1200:2134:force_original_aspect_ratio=increase,"
        f"crop={W}:{H},zoompan=z='{zoom}':x='{x_expr}':y='{y_expr}':"
        f"d=1:s={W}x{H}:fps={FPS},eq=contrast=1.07:saturation=1.14:gamma=1.01,"
        "unsharp=5:5:0.35:5:5:0.0,format=yuv420p"
    )
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *source,
        "-vf", vf, "-t", f"{seconds:.3f}", "-an", "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(destination),
    ])
    media_duration(destination)


async def render_scene(scene: dict, scene_no: int, total: int) -> Path:
    voice = await create_voice(scene, scene_no)
    voice_seconds = media_duration(voice)
    # Two equal-length shots with a short visual crossfade; total is voice duration.
    shot_seconds = (voice_seconds + SHOT_TRANSITION) / 2
    shot_files: list[Path] = []
    for shot_no, shot in enumerate(scene["shots"], 1):
        visual, kind = get_visual(shot, scene_no, shot_no)
        shot_path = CLIPS / f"shot_{scene_no:02}_{shot_no:02}.mp4"
        render_shot(visual, kind, shot_seconds, shot_path, shot_no)
        shot_files.append(shot_path)

    stitched = CLIPS / f"scene_visual_{scene_no:02}.mp4"
    offset = shot_seconds - SHOT_TRANSITION
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(shot_files[0]), "-i", str(shot_files[1]),
        "-filter_complex",
        f"[0:v][1:v]xfade=transition=fade:duration={SHOT_TRANSITION}:offset={offset:.3f},format=yuv420p[v]",
        "-map", "[v]", "-t", f"{voice_seconds:.3f}",
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p", str(stitched),
    ])

    overlay = create_caption_overlay(scene, scene_no, total)
    result = CLIPS / f"scene_{scene_no:02}.mp4"
    filter_graph = (
        "[0:v]format=yuv420p[base];"
        "[2:v]format=rgba,fade=t=in:st=0:d=0.45:alpha=1[cap];"
        "[base][cap]overlay=0:0:shortest=1[v]"
    )
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(stitched), "-i", str(voice),
        "-loop", "1", "-framerate", str(FPS), "-i", str(overlay),
        "-filter_complex", filter_graph, "-map", "[v]", "-map", "1:a",
        "-t", f"{voice_seconds:.3f}", "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(result),
    ])
    return result


def make_ambient_bed(duration: float) -> Path:
    music_folder = Path("audio/music")
    supplied = music_folder / "background_music.mp3"
    if supplied.exists() and supplied.stat().st_size > 1000:
        add_credit(
            "User-provided background music", supplied.name, "Repository audio/music folder",
            "User supplied", "User must verify commercial-use and YouTube monetization rights",
            "User-provided source", "The music file was supplied by the repository owner.",
        )
        return supplied
    target = OUT / "generated_ambient_bed.mp3"
    # A restrained original tonal bed; not an external copyrighted music track.
    source = (
        "aevalsrc=0.030*sin(2*PI*55*t)+0.019*sin(2*PI*82.41*t)+"
        "0.010*sin(2*PI*110*t)+0.006*sin(2*PI*164.82*t):s=48000:d="
        + f"{duration + 5:.3f}"
    )
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", source,
        "-af", "lowpass=f=650,afade=t=in:st=0:d=2,"
        f"afade=t=out:st={max(0, duration - 3):.3f}:d=3,volume=0.55",
        "-c:a", "libmp3lame", "-b:a", "160k", str(target),
    ])
    add_credit(
        "Procedurally generated ambient audio", target.name, "Beyond Tomorrow renderer",
        "Beyond Tomorrow", "Original generated audio; generated by FFmpeg oscillator synthesis",
        "Not applicable", "Low-level ambient bed;
