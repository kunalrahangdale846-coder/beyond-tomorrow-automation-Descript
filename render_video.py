
import asyncio
import json
import random
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

import requests
import edge_tts
from PIL import Image, ImageDraw, ImageFont

# ============================================================
# BEYOND TOMORROW - CINEMATIC SCIENCE SHORTS RENDERER
# ============================================================

W, H = 1080, 1920
FPS = 30
VOICE = "en-US-AriaNeural"
VOICE_RATE = "+8%"
TRANSITION = 0.45

OUT = Path("output")
ASSETS = OUT / "assets"
CLIPS = OUT / "clips"
AI_ASSETS = Path("ai_assets")
AUDIO_DIR = Path("audio")
SFX_DIR = AUDIO_DIR / "sfx"

for folder in [OUT, ASSETS, CLIPS]:
    folder.mkdir(parents=True, exist_ok=True)

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "BeyondTomorrowVideoBot/1.0 (educational project)"
})

CREDITS = []


# ============================================================
# UTILITIES
# ============================================================

def run(cmd):
    subprocess.run(cmd, check=True)


def add_credit(kind, filename, source, license_info,
               creator="Unknown", source_url="Not supplied"):
    CREDITS.append({
        "type": kind,
        "filename": str(filename),
        "source": source,
        "creator": creator,
        "license": license_info,
        "source_url": source_url
    })


def write_credits():
    lines = [
        "BEYOND TOMORROW - MEDIA ASSET CREDITS",
        "=" * 55,
        "",
        "Review all third-party licence conditions before publishing.",
        "NASA assets may contain third-party material.",
        "AI-generated and original graphics are identified separately.",
        ""
    ]

    for item in CREDITS:
        lines.extend([
            f"Type: {item['type']}",
            f"File: {item['filename']}",
            f"Source: {item['source']}",
            f"Creator: {item['creator']}",
            f"Licence: {item['license']}",
            f"Source URL: {item['source_url']}",
            "-" * 55
        ])

    if not CREDITS:
        lines.append("No media assets were registered.")

    (OUT / "asset_credits.txt").write_text(
        "\n".join(lines),
        encoding="utf-8"
    )

    (OUT / "asset_credits.json").write_text(
        json.dumps(CREDITS, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )


def font(size, bold=False):
    path = (
        "/usr/share/fonts/truetype/dejavu/"
        "DejaVuSans-Bold.ttf"
        if bold else
        "/usr/share/fonts/truetype/dejavu/"
        "DejaVuSans.ttf"
    )
    return ImageFont.truetype(path, size)


def duration(path):
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path)
        ],
        capture_output=True,
        text=True,
        check=True
    )
    return float(result.stdout.strip())


def clean_query(text):
    words = re.findall(r"[A-Za-z0-9]+", text)
    return " ".join(words[:10])


def download(url, destination, max_bytes=40_000_000):
    response = SESSION.get(url, stream=True, timeout=40)
    response.raise_for_status()

    total = 0

    with open(destination, "wb") as file:
        for chunk in response.iter_content(1024 * 256):
            if not chunk:
                continue

            total += len(chunk)

            if total > max_bytes:
                raise ValueError("Asset exceeds download limit")

            file.write(chunk)

    return destination


# ============================================================
# NASA VIDEO SOURCING
# ============================================================

def nasa_video(query, number):
    try:
        response = SESSION.get(
            "https://images-api.nasa.gov/search",
            params={
                "q": query,
                "media_type": "video",
                "page_size": 8
            },
            timeout=25
        )

        response.raise_for_status()

        items = response.json().get(
            "collection", {}
        ).get("items", [])

        for item in items:
            metadata = item.get("data", [{}])[0]
            asset_url = item.get("href")

            if not asset_url:
                continue

            asset_response = SESSION.get(
                asset_url, timeout=25
            )
            asset_response.raise_for_status()

            urls = asset_response.json()

            mp4s = [
                url for url in urls
                if isinstance(url, str)
                and url.lower().split("?")[0].endswith(".mp4")
                and "orig" not in url.lower()
            ]

            if not mp4s:
                continue

            path = ASSETS / f"nasa_{number:02}.mp4"

            try:
                download(mp4s[0], path)
            except Exception:
                continue

            nasa_id = metadata.get("nasa_id", "Unknown")

            add_credit(
                "NASA video",
                path.name,
                "NASA Image and Video Library",
                "NASA media - verify third-party restrictions",
                metadata.get("center", "NASA"),
                f"https://images.nasa.gov/details/{nasa_id}"
            )

            return path

    except Exception as error:
        print("NASA search unavailable:", error)

    return None


# ============================================================
# WIKIMEDIA COMMONS IMAGE SOURCING
# ============================================================

def commons_image(query, number):
    try:
        response = SESSION.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrnamespace": 6,
                "gsrsearch": "filetype:bitmap " + query,
                "gsrlimit": 10,
                "prop": "imageinfo",
                "iiprop": "url|extmetadata",
                "iiurlwidth": 1080
            },
            timeout=25
        )

        response.raise_for_status()

        pages = response.json().get(
            "query", {}
        ).get("pages", {})

        for page in pages.values():
            info = page.get("imageinfo", [{}])[0]
            metadata = info.get("extmetadata", {})

            license_name = metadata.get(
                "LicenseShortName", {}
            ).get("value", "")

            normalized = license_name.lower()

            allowed = (
                "cc0" in normalized
                or "public domain" in normalized
                or (
                    normalized.startswith("cc by")
                    and "nc" not in normalized
                    and "nd" not in normalized
                )
            )

            if not allowed:
                continue

            url = info.get("thumburl") or info.get("url")

            if not url:
                continue

            path = ASSETS / f"commons_{number:02}.jpg"

            try:
                download(url, path, max_bytes=15_000_000)

                with Image.open(path) as image:
                    image.verify()

            except Exception:
                continue

            artist = metadata.get(
                "Artist", {}
            ).get("value", "Unknown")

            license_url = metadata.get(
                "LicenseUrl", {}
            ).get("value", "")

            page_title = page.get("title", "")

            page_url = (
                "https://commons.wikimedia.org/wiki/"
                + quote(page_title.replace(" ", "_"))
            )

            add_credit(
                "Wikimedia image",
                path.name,
                "Wikimedia Commons",
                f"{license_name} - {license_url}",
                artist,
                page_url
            )

            return path

    except Exception as error:
        print("Wikimedia search unavailable:", error)

    return None


# ============================================================
# ORIGINAL SCIENCE VISUALS
# ============================================================

def make_fallback_image(scene, number):
    random.seed(number)

    image = Image.new("RGB", (W, H))
    pixels = image.load()

    # Smooth vertical background gradient.
    for y in range(H):
        ratio = y / H

        color = (
            int(3 + ratio * 5),
            int(9 + ratio * 12),
            int(28 + ratio * 30)
        )

        for x in range(W):
            pixels[x, y] = color

    draw = ImageDraw.Draw(image)

    # Stars.
    for _ in range(160):
        x = random.randint(0, W - 1)
        y = random.randint(0, H - 1)
        r = random.choice([1, 2, 3])

        draw.ellipse(
            (x-r, y-r, x+r, y+r),
            fill=(95, 165, 240)
        )

    # Scientific orbital rings.
    for index in range(9):
        radius = 100 + index * 55

        draw.ellipse(
            (
                W // 2 - radius,
                480 - radius,
                W // 2 + radius,
                480 + radius
            ),
            outline=(20, 100, 190),
            width=3
        )

    # Glowing central object.
    for radius in range(140, 15, -8):
        color = (
            5,
            35 + radius // 5,
            100 + radius // 3
        )

        draw.ellipse(
            (
                W // 2 - radius,
                480 - radius,
                W // 2 + radius,
                480 + radius
            ),
            fill=color
        )

    draw.text(
        (65, 100),
        "BEYOND TOMORROW",
        font=font(39, True),
        fill=(75, 200, 255)
    )

    caption = scene.get("caption", "SCIENCE EXPLAINED")

    draw.text(
        (65, 1120),
        caption[:45],
        font=font(48, True),
        fill="white"
    )

    draw.text(
        (65, 1210),
        "SCIENTIFIC VISUALIZATION",
        font=font(25, True),
        fill=(90, 190, 255)
    )

    path = ASSETS / f"original_graphic_{number:02}.jpg"
    image.save(path, quality=94)

    add_credit(
        "Original programmatic graphic",
        path.name,
        "Beyond Tomorrow video generator",
        "Original generated graphic",
        "Beyond Tomorrow",
        "Not applicable"
    )

    return path


# ============================================================
# VISUAL SELECTION
# ============================================================

def get_visual(scene, number):
    ai_path = AI_ASSETS / f"scene_{number:02}.png"

    if ai_path.exists():
        print("Using AI image:", ai_path)

        add_credit(
            "User-supplied AI image",
            ai_path.name,
            "Local ai_assets folder",
            "Verify image provider terms",
            "AI-generated / user supplied",
            "Not supplied"
        )

        return ai_path, "image"

    query = clean_query(
        scene.get("visual_direction", "")
        + " "
        + scene.get("caption", "")
    )

    print("Searching NASA:", query)

    video = nasa_video(query, number)

    if video:
        return video, "video"

    print("Searching Wikimedia:", query)

    image = commons_image(query, number)

    if image:
        return image, "image"

    print("Creating original science visualization")

    return make_fallback_image(scene, number), "image"


# ============================================================
# ANIMATED CAPTION DESIGN
# ============================================================

def wrap_text(draw, text, selected_font, max_width):
    words = text.split()
    lines = []
    current = ""

    for word in words:
        test = (current + " " + word).strip()

        width = draw.textbbox(
            (0, 0), test, font=selected_font
        )[2]

        if width <= max_width:
            current = test
        else:
            if current:
                lines.append(current)

            current = word

    if current:
        lines.append(current)

    return lines


def make_caption(scene, number, total):
    image = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # Header.
    draw.rounded_rectangle(
        (45, 65, 510, 155),
        radius=25,
        fill=(2, 10, 28, 210)
    )

    draw.text(
        (70, 85),
        "BEYOND TOMORROW",
        font=font(32, True),
        fill=(75, 205, 255, 255)
    )

    draw.text(
        (70, 170),
        f"SCIENCE EXPLAINED  |  {number:02}/{total:02}",
        font=font(22, True),
        fill=(235, 245, 255, 255)
    )

    # Main caption panel.
    draw.rounded_rectangle(
        (45, 1250, 1035, 1690),
        radius=38,
        fill=(2, 8, 24, 220),
        outline=(35, 150, 245, 230),
        width=4
    )

    caption = scene.get("caption", "DISCOVER THE FUTURE")
    selected_font = font(63, True)

    lines = wrap_text(
        draw, caption, selected_font, 860
    )

    y = 1325

    for line in lines[:3]:
        bbox = draw.textbbox(
            (0, 0), line, font=selected_font
        )

        width = bbox[2] - bbox[0]

        draw.text(
            ((W - width) / 2, y),
            line,
            font=selected_font,
            fill=(255, 255, 255, 255),
            stroke_width=2,
            stroke_fill=(0, 0, 0, 255)
        )

        y += 90

    # Highlighted key idea.
    words = re.findall(r"[A-Za-z0-9]+", caption)

    stopwords = {
        "THE", "AND", "FOR", "ARE", "HOW",
        "WHAT", "THIS", "THAT", "WITH"
    }

    important = [
        word.upper() for word in words
        if len(word) >= 4 and word.upper() not in stopwords
    ]

    if important:
        keyword = important[0]

        draw.rounded_rectangle(
            (65, 1740, 500, 1820),
            radius=22,
            fill=(0, 85, 155, 230)
        )

        draw.text(
            (90, 1758),
            keyword,
            font=font(31, True),
            fill=(255, 220, 80, 255)
        )

    path = ASSETS / f"caption_{number:02}.png"
    image.save(path)

    return path


# ============================================================
# EDGE TTS
# ============================================================

async def make_voice(scene, number):
    path = ASSETS / f"voice_{number:02}.mp3"

    tts = edge_tts.Communicate(
        text=scene["narration"],
        voice=VOICE,
        rate=VOICE_RATE
    )

    await tts.save(str(path))

    return path


# ============================================================
# CINEMATIC SCENE RENDERING
# ============================================================

def render_scene(visual, visual_type, audio, caption, number):
    output = CLIPS / f"clip_{number:02}.mp4"

    seconds = duration(audio) + 0.15

    if visual_type == "video":
        visual_input = [
            "-stream_loop", "-1",
            "-i", str(visual)
        ]
    else:
        visual_input = [
            "-loop", "1",
            "-framerate", str(FPS),
            "-i", str(visual)
        ]

    sfx = SFX_DIR / f"scene_{number:02}.mp3"

    cmd = [
        "ffmpeg", "-y",
        *visual_input,
        "-i", str(audio),
        "-loop", "1",
        "-framerate", str(FPS),
        "-i", str(caption)
    ]

    if sfx.exists():
        cmd.extend(["-i", str(sfx)])

        add_credit(
            "User-provided sound effect",
            sfx.name,
            "Local audio/sfx folder",
            "Verify provider licence and attribution",
            "User supplied",
            "See accompanying licence information"
        )

    # Motion graphics:
    # Moving scientific scanning line and orbit-like visual accent.
    visual_filter = (
        "[0:v]"
        "scale=1200:2134:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        "zoompan="
        "z='min(zoom+0.00045,1.12)':"
        "d=1:s=1080x1920:fps=30,"
        "setsar=1,"
        "drawbox="
        "x='mod(t*180,1250)-100':"
        "y=390:w=180:h=3:"
        "color=0x32BFFF@0.55:t=fill,"
        "drawbox="
        "x=0:y='mod(t*250,1920)':"
        "w=1080:h=2:"
        "color=0x218BFF@0.15:t=fill"
        "[bg];"
        "[2:v]"
        "format=rgba,"
        "fade=t=in:st=0:d=0.4:alpha=1"
        "[cap];"
        "[bg][cap]"
        "overlay=0:0:shortest=1"
        "[v]"
    )

    if sfx.exists():
        visual_filter += (
            ";[1:a][3:a]"
            "amix=inputs=2:duration=first:"
            "weights=1 0.18[a]"
        )
        audio_map = ["-map", "[a]"]
    else:
        audio_map = ["-map", "1:a"]

    cmd.extend([
        "-filter_complex", visual_filter,
        "-map", "[v]",
        *audio_map,
        "-t", str(seconds),
        "-r", str(FPS),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "21",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "160k",
        "-shortest",
        "-movflags", "+faststart",
        str(output)
    ])

    run(cmd)

    return output


# ============================================================
# FINAL VIDEO WITH CROSSFADE TRANSITIONS
# ============================================================

def assemble_video(clips):
    final_video = OUT / "beyond_tomorrow_short.mp4"

    if not clips:
        raise ValueError("No rendered clips found")

    if len(clips) == 1:
        run([
            "ffmpeg", "-y",
            "-i", str(clips[0]),
            "-c", "copy",
            str(final_video)
        ])
        return final_video

    durations = [duration(clip) for clip in clips]

    transition = min(
        TRANSITION,
        min(durations) / 4
    )

    cmd = ["ffmpeg", "-y"]

    for clip in clips:
        cmd.extend(["-i", str(clip)])

    music = AUDIO_DIR / "background_music.mp3"
    has_music = music.exists()

    if has_music:
        cmd.extend([
            "-stream_loop", "-1",
            "-i", str(music)
        ])

        add_credit(
            "User-provided background music",
            music.name,
            "Local audio folder",
            "Verify licence and commercial YouTube permission",
            "User supplied",
            "See accompanying licence information"
        )

    filters = []

    # Normalize every scene.
    for index in range(len(clips)):
        filters.append(
            f"[{index}:v]"
            "settb=AVTB,"
            "setpts=PTS-STARTPTS,"
            "fps=30,"
            "format=yuv420p"
            f"[v{index}]"
        )

        filters.append(
            f"[{index}:a]"
            "asetpts=PTS-STARTPTS"
            f"[a{index}]"
        )

    # Chain video crossfades.
    previous = "v0"
    cumulative = durations[0] - transition

    for index in range(1, len(clips)):
        output_label = f"vx{index}"

        filters.append(
            f"[{previous}][v{index}]"
            f"xfade=transition=fade:"
            f"duration={transition}:"
            f"offset={cumulative}"
            f"[{output_label}]"
        )

        previous = output_label

        if index < len(clips) - 1:
            cumulative += durations[index] - transition

    # Chain audio crossfades.
    previous_audio = "a0"

    for index in range(1, len(clips)):
        output_label = f"ax{index}"

        filters.append(
            f"[{previous_audio}][a{index}]"
            f"acrossfade=d={transition}:"
            "c1=tri:c2=tri"
            f"[{output_label}]"
        )

        previous_audio = output_label

    if has_music:
        music_index = len(clips)

        filters.append(
            f"[{music_index}:a]"
            "volume=0.12[music]"
        )

        filters.append(
            f"[{previous_audio}][music]"
            "amix=inputs=2:duration=first:"
            "weights=1 0.12,"
            "alimiter=limit=0.95"
            "[finalaudio]"
        )

        audio_output = "[finalaudio]"

    else:
        audio_output = f"[{previous_audio}]"

    graph = ";"
