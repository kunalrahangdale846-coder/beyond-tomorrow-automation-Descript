import asyncio
import html
import json
import math
import os
import random
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
VOICE = os.environ.get("TTS_VOICE", "en-US-AriaNeural")
RATE = os.environ.get("TTS_RATE", "+3%")
TRANSITION = 0.35
OUT = Path("output")
ASSETS = OUT / "assets"
CLIPS = OUT / "clips"
AI_ASSETS = Path("ai_assets")
AUDIO = Path("audio")
for folder in (OUT, ASSETS, CLIPS):
    folder.mkdir(parents=True, exist_ok=True)

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "BeyondTomorrowScienceVideo/3.0 (educational project)"})
CREDITS, SEEN = [], set()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
ENABLE_AI_IMAGES = os.environ.get("ENABLE_AI_IMAGES", "true").lower() == "true"
AI_IMAGE_MODEL = os.environ.get("AI_IMAGE_MODEL", "imagen-4.0-generate-001")
AI_CLIENT = None

def run(cmd):
    subprocess.run([str(x) for x in cmd], check=True)

def dur(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    seconds = float(result.stdout.strip())
    if not math.isfinite(seconds) or seconds <= 0:
        raise RuntimeError(f"Invalid media duration: {path}")
    return seconds

def credit(kind, filename, source, creator, license_name, url, notes=""):
    key = (kind, str(filename))
    if key in SEEN:
        return
    SEEN.add(key)
    CREDITS.append({
        "type": kind, "filename": str(filename), "source": source,
        "creator": creator, "license": license_name,
        "source_url": url, "notes": notes,
    })

def clean(value):
    return re.sub(r"<[^>]+>", "", html.unescape(value or "")).strip()

def download(url, dest, limit=50000000):
    response = SESSION.get(url, stream=True, timeout=(15, 60))
    response.raise_for_status()
    total = 0
    with open(dest, "wb") as file:
        for chunk in response.iter_content(262144):
            if not chunk:
                continue
            total += len(chunk)
            if total > limit:
                raise ValueError("Asset exceeds download size limit")
            file.write(chunk)
    if not dest.exists() or dest.stat().st_size < 1000:
        raise ValueError("Downloaded asset is empty or too small")
    return dest

def font(size, bold=False):
    path = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    )
    return ImageFont.truetype(path, size) if Path(path).exists() else ImageFont.load_default()

def safe_name(value):
    value = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value))
    return value[:70] or "shot"

def nasa_video(query, scene_n, shot_n):
    """Try to find real NASA footage. The item page is retained in credits."""
    try:
        response = SESSION.get(
            "https://images-api.nasa.gov/search",
            params={"q": query, "media_type": "video", "page_size": 10},
            timeout=30,
        )
        response.raise_for_status()
        items = response.json().get("collection", {}).get("items", [])
        for item in items:
            metadata = (item.get("data") or [{}])[0]
            href = item.get("href")
            if not href:
                continue
            listing = SESSION.get(href, timeout=30)
            listing.raise_for_status()
            urls = listing.json()
            candidates = [
                url for url in urls if isinstance(url, str)
                and url.lower().split("?")[0].endswith(".mp4")
                and "orig" not in url.lower()
            ]
            for url in candidates[:3]:
                dest = ASSETS / f"nasa_s{scene_n:02}_sh{shot_n:02}.mp4"
                try:
                    download(url, dest)
                    dur(dest)
                    nasa_id = metadata.get("nasa_id", "unknown")
                    credit(
                        "NASA video", dest.name, "NASA Image and Video Library",
                        metadata.get("center", "NASA"),
                        "NASA media; check item page for third-party restrictions",
                        f"https://images.nasa.gov/details/{nasa_id}",
                    )
                    return dest
                except Exception as exc:
                    print("NASA candidate skipped:", exc)
    except Exception as exc:
        print("NASA search failed:", exc)
    return None

def commons_image(query, scene_n, shot_n):
    """Only accept public-domain, CC0 or suitable CC BY images."""
    try:
        response = SESSION.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query", "format": "json", "generator": "search",
                "gsrnamespace": 6, "gsrsearch": "filetype:bitmap " + query,
                "gsrlimit": 15, "prop": "imageinfo",
                "iiprop": "url|extmetadata", "iiurlwidth": 1600,
            },
            timeout=30,
        )
        response.raise_for_status()
        pages = response.json().get("query", {}).get("pages", {})
        for page in pages.values():
            info = (page.get("imageinfo") or [{}])[0]
            metadata = info.get("extmetadata", {})
            license_name = clean((metadata.get("LicenseShortName") or {}).get("value", ""))
            low = license_name.lower()
            allowed = (
                "public domain" in low or "cc0" in low
                or (low.startswith("cc by") and "nc" not in low and "nd" not in low)
            )
            if not allowed:
                continue
            url = info.get("thumburl") or info.get("url")
            if not url:
                continue
            dest = ASSETS / f"commons_s{scene_n:02}_sh{shot_n:02}.jpg"
            try:
                download(url, dest, 20000000)
                with Image.open(dest) as image:
                    image.verify()
                title = page.get("title", "")
                page_url = "https://commons.wikimedia.org/wiki/" + quote(title.replace(" ", "_"))
                artist = clean((metadata.get("Artist") or {}).get("value", "Unknown"))
                license_url = clean((metadata.get("LicenseUrl") or {}).get("value", ""))
                credit(
                    "Wikimedia Commons image", dest.name, "Wikimedia Commons",
                    artist, f"{license_name}; {license_url}", page_url,
                    "Verify attribution and share-alike terms before publication.",
                )
                return dest
            except Exception as exc:
                print("Commons candidate skipped:", exc)
    except Exception as exc:
        print("Wikimedia search failed:", exc)
    return None

def ai_image(prompt, scene_n, shot_n):
    """Optional Imagen generation. If unavailable, the pipeline continues to real assets."""
    global AI_CLIENT
    if not ENABLE_AI_IMAGES or not GEMINI_KEY:
        return None
    try:
        if AI_CLIENT is None:
            from google import genai
            AI_CLIENT = genai.Client(api_key=GEMINI_KEY)
        full_prompt = (
            "Create a visually compelling, scientifically responsible documentary image. "
            "Portrait 9:16 composition. No text, letters, captions, logos, watermark or UI. "
            "Do not invent scientific instruments or impossible physical details. " + prompt
        )
        response = AI_CLIENT.models.generate_images(
            model=AI_IMAGE_MODEL,
            prompt=full_prompt,
            config={"number_of_images": 1, "aspect_ratio": "9:16"},
        )
        generated = getattr(response, "generated_images", None) or []
        if not generated:
            print("Imagen returned no images.")
            return None
        image_bytes = generated[0].image.image_bytes
        dest = ASSETS / f"ai_s{scene_n:02}_sh{shot_n:02}.png"
        dest.write_bytes(image_bytes)
        with Image.open(dest) as image:
            image.verify()
        credit(
            "AI-generated image", dest.name, f"Google Gemini image generation ({AI_IMAGE_MODEL})",
            "AI-generated", "Check provider terms and disclose synthetic imagery where required",
            "https://ai.google.dev/gemini-api/docs/imagen",
            "Generated illustration; not documentary evidence or actual scientific footage.",
        )
        return dest
    except Exception as exc:
        print(f"AI image generation unavailable for scene {scene_n}, shot {shot_n}: {exc}")
        return None

def original_graphic(scene, scene_n, shot_n):
    """Distinctive fallback graphic, used only after footage/image generation fails."""
    seed = scene_n * 7919 + shot_n * 104729
    random.seed(seed)
    image = Image.new("RGB", (W, H))
    pixels = image.load()
    for y in range(H):
        t = y / H
        shade = (3 + int(4*t), 9 + int(15*t), 24 + int(35*t))
        for x in range(W):
            pixels[x, y] = shade
    draw = ImageDraw.Draw(image)
    cx, cy = W // 2, 650
    for i in range(10):
        radius = 90 + i * 48
        draw.ellipse(
            (cx-radius, cy-radius, cx+radius, cy+radius),
            outline=(18, 75 + i*5, 145 + i*7), width=3,
        )
    for _ in range(230):
        x, y = random.randrange(W), random.randrange(H)
        radius = random.choice((1, 2, 3))
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=(90, 160, 230))
    draw.text((65, 95), "BEYOND TOMORROW", font=font(38, True), fill=(80, 205, 255))
    caption_text = (scene.get("caption") or "SCIENCE EXPLAINED").upper()[:48]
    draw.text((65, 1200), caption_text, font=font(48, True), fill="white")
    draw.text((65, 1280), "ILLUSTRATIVE SCIENCE GRAPHIC", font=font(25, True), fill=(100, 190, 255))
    path = ASSETS / f"fallback_s{scene_n:02}_sh{shot_n:02}.jpg"
    image.save(path, quality=94)
    credit(
        "Original programmatic fallback graphic", path.name, "Beyond Tomorrow renderer",
        "Beyond Tomorrow", "Original generated graphic", "Not applicable",
    )
    return path

def get_visual(shot, scene, scene_n, shot_n):
    """Hybrid order: real NASA footage, AI illustration, licensed Commons image, fallback."""
    prompt = shot.get("visual_prompt", scene.get("visual_direction", "science documentary visual"))
    query = " ".join(
        re.sub(r"[^A-Za-z0-9 ]", " ", shot.get("search_query", prompt)).split()[:12]
    )
    print(f"Finding visual for scene {scene_n}, shot {shot_n}: {query}")
    visual = nasa_video(query, scene_n, shot_n)
    if visual:
        return visual, "video"
    visual = ai_image(prompt, scene_n, shot_n)
    if visual:
        return visual, "image"
    visual = commons_image(query, scene_n, shot_n)
    if visual:
        return visual, "image"
    return original_graphic(scene, scene_n, shot_n), "image"

def create_caption(scene, scene_n, total):
    image = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((48, 55, 620, 150), radius=24, fill=(2, 10, 28, 205))
    draw.text((75, 82), "BEYOND TOMORROW", font=font(32, True), fill=(75, 205, 255, 255))
    draw.text(
        (70, 175), f"SCIENCE EXPLAINED  |  {scene_n:02}/{total:02}",
        font=font(23, True), fill=(230, 240, 255, 255),
    )
    draw.rounded_rectangle(
        (42, 1300, 1038, 1705), radius=38,
        fill=(2, 8, 24, 222), outline=(45, 155, 245, 235), width=4,
    )
    text = (scene.get("caption") or "DISCOVER THE FUTURE").strip().upper()
    face = font(64, True)
    lines, current = [], ""
    for word in text.split():
        candidate = (current + " " + word).strip()
        if draw.textbbox((0, 0), candidate, font=face)[2] <= 875:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    y = 1380
    for line in lines[:3]:
        box = draw.textbbox((0, 0), line, font=face)
        width = box[2] - box[0]
        draw.text(
            ((W-width)/2, y), line, font=face, fill=(255,255,255,255),
            stroke_width=2, stroke_fill=(0,0,0,255),
        )
        y += 86
    path = ASSETS / f"caption_{scene_n:02}.png"
    image.save(path)
    return path

async def create_voice(scene, scene_n):
    path = ASSETS / f"voice_{scene_n:02}.mp3"
    await edge_tts.Communicate(
        scene["narration"], voice=VOICE, rate=RATE
    ).save(str(path))
    if not path.exists() or path.stat().st_size < 1000:
        raise RuntimeError(f"Edge TTS failed for scene {scene_n}")
    return path

def render_shot(visual, kind, destination, seconds, shot_index):
    if kind == "video":
        source = ["-stream_loop", "-1", "-i", str(visual)]
    else:
        source = ["-loop", "1", "-framerate", str(FPS), "-i", str(visual)]
    # Slightly vary the direction/speed so adjacent shots do not feel identical.
    zoom = "min(zoom+0.00065,1.12)" if shot_index % 2 else "min(zoom+0.00048,1.10)"
    filter_graph = (
        f"[0:v]fps={FPS},scale=1200:2134:force_original_aspect_ratio=increase,"
        f"crop={W}:{H},zoompan=z='{zoom}':d=1:s={W}x{H}:fps={FPS},"
        "setsar=1,eq=contrast=1.07:saturation=1.13,"
        "drawbox=x='mod(t*190,1250)-120':y=440:w=170:h=3:"
        "color=0x35BFFF@0.28:t=fill,format=yuv420p[v]"
    )
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        *source, "-filter_complex", filter_graph, "-map", "[v]",
        "-t", f"{seconds:.3f}", "-an", "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-pix_fmt", "yuv420p", str(destination),
    ])
    return destination

async def render_scene(scene, scene_n, total):
    narration = await create_voice(scene, scene_n)
    narration_seconds = dur(narration)
    scene_seconds = narration_seconds + 0.35
    shots = scene.get("shots") or [{
        "visual_prompt": scene.get("visual_direction", "science documentary"),
        "search_query": scene.get("visual_direction", "science documentary"),
    }]
    # 2-3 distinct shots per scene; shot lengths are equal within a scene.
    shot_seconds = scene_seconds / len(shots)
    shot_clips = []
    for shot_n, shot in enumerate(shots, 1):
        visual, kind = get_visual(shot, scene, scene_n, shot_n)
        shot_path = CLIPS / f"shot_s{scene_n:02}_sh{shot_n:02}.mp4"
        render_shot(visual, kind, shot_path, shot_seconds, shot_n)
        shot_clips.append(shot_path)

    concat_list = CLIPS / f"concat_s{scene_n:02}.txt"
    concat_list.write_text(
        "".join(f"file '{p.resolve().as_posix()}'\n" for p in shot_clips),
        encoding="utf-8",
    )
    silent_scene = CLIPS / f"silent_scene_{scene_n:02}.mp4"
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c", "copy", str(silent_scene),
    ])

    caption = create_caption(scene, scene_n, total)
    output = CLIPS / f"scene_{scene_n:02}.mp4"
    sound_effect = AUDIO / "sfx" / f"scene_{scene_n:02}.mp3"
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(silent_scene), "-i", str(narration),
        "-loop", "1", "-framerate", str(FPS), "-i", str(caption),
    ]
    if sound_effect.exists() and sound_effect.stat().st_size > 1000:
        command += ["-i", str(sound_effect)]
        audio_filter = (
            "[1:a]aresample=48000,volume=1.0[voice];"
            "[3:a]aresample=48000,volume=0.16[sfx];"
            "[voice][sfx]amix=inputs=2:duration=first:dropout_transition=1,"
            "alimiter=limit=0.95[a]"
        )
        audio_map = "[a]"
        credit(
            "User-provided scene sound effect", sound_effect.name,
            "Repository audio/sfx folder", "User supplied",
            "Verify licence and YouTube monetization rights", "User-provided source",
        )
    else:
        audio_filter = "[1:a]aresample=48000,alimiter=limit=0.95[a]"
        audio_map = "[a]"
    filter_graph = (
        "[0:v]fps=30,format=yuv420p[base];"
        "[2:v]format=rgba,fade=t=in:st=0:d=0.35:alpha=1[cap];"
        "[base][cap]overlay=0:0:shortest=1[v];" + audio_filter
    )
    command += [
        "-filter_complex", filter_graph, "-map", "[v]", "-map", audio_map,
        "-t", f"{scene_seconds:.3f}", "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", str(output),
    ]
    run(command)
    return output

def assemble(clips):
    if not clips:
        raise RuntimeError("No scene clips were rendered")
    final = OUT / "beyond_tomorrow_short.mp4"
    durations = [dur(path) for path in clips]
    transition = min(TRANSITION, min(durations) * 0.15)
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for path in clips:
        command += ["-i", str(path)]
    music = AUDIO / "background_music.mp3"
    has_music = music.exists() and music.stat().st_size > 1000
    if has_music:
        music_index = len(clips)
        command += ["-stream_loop", "-1", "-i", str(music)]
        credit(
            "User-provided background music", music.name, "Repository audio folder",
            "User supplied", "Verify licence and YouTube monetization rights",
            "User-provided source",
        )

    graph = []
    for index in range(len(clips)):
        graph.append(
            f"[{index}:v]settb=AVTB,setpts=PTS-STARTPTS,fps=30,"
            f"format=yuv420p[v{index}]"
        )
        graph.append(
            f"[{index}:a]aresample=48000,"
            f"aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"asetpts=PTS-STARTPTS[a{index}]"
        )
    video_label = "v0"
    offset = durations[0] - transition
    for index in range(1, len(clips)):
        next_label = f"vx{index}"
        graph.append(
            f"[{video_label}][v{index}]xfade=transition=fade:"
            f"duration={transition:.3f}:offset={offset:.3f}[{next_label}]"
        )
        video_label = next_label
        if index < len(clips) - 1:
            offset += durations[index] - transition

    audio_label = "a0"
    for index in range(1, len(clips)):
        next_label = f"ax{index}"
        graph.append(
            f"[{audio_label}][a{index}]acrossfade=d={transition:.3f}:"
            f"c1=tri:c2=tri[{next_label}]"
        )
        audio_label = next_label
    if has_music:
        graph.append(f"[{music_index}:a]aresample=48000,volume=0.085[music]")
        graph.append(
            f"[{audio_label}][music]amix=inputs=2:duration=first:"
            f"dropout_transition=2,alimiter=limit=0.95[finala]"
        )
        audio_label = "finala"

    command += [
        "-filter_complex", ";".join(graph),
        "-map", f"[{video_label}]", "-map", f"[{audio_label}]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", str(final),
    ]
    run(command)
    return final


def write_credits():
    credits_json = OUT / "asset_credits.json"

    credits_json.write_text(
        json.dumps(CREDITS, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    lines = [
        "BEYOND TOMORROW — ASSET CREDITS",
        "=" * 55,
        "Check every source page and licence before publication.",
        "",
    ]

    if not CREDITS:
        lines.append("No external or supplied media assets were used.")

    for item in CREDITS:
        lines.extend([
            f"Type: {item['type']}",
            f"File: {item['filename']}",
            f"Source: {item['source']}",
            f"Creator: {item['creator']}",
            f"Licence: {item['license']}",
            f"Source URL: {item['source_url']}",
            f"Notes: {item['notes']}",
            "-" * 55,
        ])

    credits_text = OUT / "asset_credits.txt"

    credits_text.write_text(
        "\n".join(lines),
        encoding="utf-8"
    )

    print("Asset credits successfully generated.")
