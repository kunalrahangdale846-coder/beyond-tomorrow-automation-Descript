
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

W, H = 1080, 1920
VOICE = "en-US-AriaNeural"

OUT = Path("output")
ASSETS = OUT / "assets"
CLIPS = OUT / "clips"
AI_ASSETS = Path("ai_assets")

for folder in [OUT, ASSETS, CLIPS]:
    folder.mkdir(parents=True, exist_ok=True)

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "BeyondTomorrowVideoBot/1.0 (educational video project)"
})

CREDITS = []


def run(cmd):
    subprocess.run(cmd, check=True)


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
    return " ".join(words[:9])


def download(url, destination, max_bytes=40_000_000):
    response = SESSION.get(url, stream=True, timeout=40)
    response.raise_for_status()

    total = 0
    with open(destination, "wb") as f:
        for chunk in response.iter_content(1024 * 256):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise ValueError("Asset exceeds download limit")
            f.write(chunk)

    return destination


def nasa_video(query, number):
    """Try to find a relevant NASA video."""

    try:
        response = SESSION.get(
            "https://images-api.nasa.gov/search",
            params={
                "q": query,
                "media_type": "video",
                "page_size": 5
            },
            timeout=25
        )
        response.raise_for_status()

        items = response.json().get(
            "collection", {}
        ).get("items", [])

        for item in items:
            data = item.get("data", [{}])[0]
            asset_url = item.get("href")

            if not asset_url:
                continue

            asset_response = SESSION.get(
                asset_url, timeout=25
            )
            asset_response.raise_for_status()

            urls = asset_response.json()

            mp4s = [
                u for u in urls
                if isinstance(u, str)
                and u.lower().split("?")[0].endswith(".mp4")
                and "orig" not in u.lower()
            ]

            if not mp4s:
                continue

            # Prefer a smaller, web-friendly file.
            video_url = mp4s[0]
            path = ASSETS / f"nasa_{number:02}.mp4"

            try:
                download(video_url, path)
            except Exception:
                continue

            CREDITS.append(
                "NASA video: "
                + data.get("title", "Untitled")
                + " | NASA ID: "
                + data.get("nasa_id", "Unknown")
                + " | https://images.nasa.gov/"
            )

            return path

    except Exception as error:
        print("NASA search unavailable:", error)

    return None


def commons_image(query, number):
    """Find a reusable Wikimedia Commons image."""

    try:
        response = SESSION.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrnamespace": 6,
                "gsrsearch": "filetype:bitmap " + query,
                "gsrlimit": 8,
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
            ).get("value", "").lower()

            allowed = (
    "cc0" in license_name
    or "public domain" in license_name
    or (
        license_name.startswith("cc by")
        and "nc" not in license_name
        and "nd" not in license_name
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

                # Verify the downloaded file is a valid image.
                with Image.open(path) as img:
                    img.verify()

            except Exception:
                continue

            artist = metadata.get(
                "Artist", {}
            ).get("value", "Unknown")

            license_url = metadata.get(
                "LicenseUrl", {}
            ).get("value", "")

            CREDITS.append(
                f"Image: {page.get('title')} | "
                f"Author: {artist} | "
                f"License: {license_name} | "
                f"{license_url} | "
                f"https://commons.wikimedia.org/wiki/"
                + quote(page.get("title", "").replace(" ", "_"))
            )

            return path

    except Exception as error:
        print("Commons search unavailable:", error)

    return None


def make_fallback_image(scene, number):
    """Create an original science graphic if no asset is found."""

    image = Image.new("RGB", (W, H), (5, 10, 32))
    draw = ImageDraw.Draw(image)

    random.seed(number)

    # Abstract orbital and scientific patterns.
    for _ in range(14):
        x = random.randint(-200, W)
        y = random.randint(100, 1250)
        r = random.randint(70, 280)

        draw.ellipse(
            (x-r, y-r, x+r, y+r),
            outline=(20, 75, 145),
            width=3
        )

    for _ in range(60):
        x = random.randint(0, W)
        y = random.randint(0, H)
        draw.ellipse(
            (x, y, x+4, y+4),
            fill=(80, 150, 230)
        )

    draw.text(
        (65, 100),
        "SCIENCE VISUALIZATION",
        font=font(34, True),
        fill=(90, 195, 255)
    )

    draw.text(
        (65, 190),
        scene.get("caption", ""),
        font=font(48, True),
        fill="white"
    )

    path = ASSETS / f"fallback_{number:02}.jpg"
    image.save(path)
    return path


def get_visual(scene, number):
    """AI illustration first, then real footage, then real image."""

    ai_path = AI_ASSETS / f"scene_{number:02}.png"

    if ai_path.exists():
        print("Using supplied AI image:", ai_path)
        return ai_path, "image"

    query = clean_query(
        scene.get("visual_direction", "")
        + " "
        + scene.get("caption", "")
    )

    print("Searching real footage:", query)

    video = nasa_video(query, number)

    if video:
        return video, "video"

    print("Searching Wikimedia image:", query)

    image = commons_image(query, number)

    if image:
        return image, "image"

    print("Using original fallback graphic")

    return make_fallback_image(scene, number), "image"


def make_caption(scene, number, total):
    image = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # Channel header.
    draw.text(
        (65, 75),
        "BEYOND TOMORROW",
        font=font(37, True),
        fill=(90, 205, 255, 255)
    )

    draw.text(
        (68, 130),
        f"SCIENCE EXPLAINED  |  {number:02}/{total:02}",
        font=font(23),
        fill=(230, 240, 255, 255)
    )

    # Caption background.
    draw.rounded_rectangle(
        (45, 1240, 1035, 1690),
        radius=35,
        fill=(2, 9, 25, 205),
        outline=(60, 170, 255, 230),
        width=4
    )

    caption = scene.get("caption", "")
    selected_font = font(66, True)

    words = caption.split()
    lines = []
    current = ""

    for word in words:
        test = (current + " " + word).strip()

        if draw.textbbox(
            (0, 0), test, font=selected_font
        )[2] < 860:
            current = test
        else:
            if current:
                lines.append(current)
            current = word

    if current:
        lines.append(current)

    y = 1330

    for line in lines[:3]:
        bbox = draw.textbbox(
            (0, 0), line, font=selected_font
        )
        width = bbox[2] - bbox[0]

        draw.text(
            ((W-width)/2, y),
            line,
            font=selected_font,
            fill=(255, 255, 255, 255),
            stroke_width=2,
            stroke_fill=(0, 0, 0, 255)
        )

        y += 95

    path = ASSETS / f"caption_{number:02}.png"
    image.save(path)
    return path


async def make_voice(scene, number):
    path = ASSETS / f"voice_{number:02}.mp3"

    tts = edge_tts.Communicate(
        text=scene["narration"],
        voice=VOICE,
        rate="+8%"
    )

    await tts.save(str(path))
    return path


def render_scene(visual, visual_type, audio, caption, number):
    output = CLIPS / f"clip_{number:02}.mp4"
    seconds = duration(audio) + 0.15

    if visual_type == "video":
        video_input = [
            "-stream_loop", "-1", "-i", str(visual)
        ]
    else:
        video_input = [
            "-loop", "1", "-framerate", "30",
            "-i", str(visual)
        ]

    cmd = [
        "ffmpeg", "-y",
        *video_input,
        "-i", str(audio),
        "-loop", "1",
        "-i", str(caption),
        "-filter_complex",
        (
            "[0:v]"
            "scale=1200:2134:force_original_aspect_ratio=increase,"
            "crop=1080:1920,"
            "zoompan=z='min(zoom+0.00035,1.10)':"
            "d=1:s=1080x1920:fps=30,"
            "setsar=1[bg];"
            "[bg][2:v]overlay=0:0:shortest=1[v]"
        ),
        "-map", "[v]",
        "-map", "1:a",
        "-t", str(seconds),
        "-r", "30",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "24",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        "-movflags", "+faststart",
        str(output)
    ]

    run(cmd)
    return output


async def main():
    script_path = OUT / "script.json"

    if not script_path.exists():
        raise FileNotFoundError(
            "script.json missing. Run main.py first."
        )

    data = json.loads(
        script_path.read_text(encoding="utf-8")
    )

    scenes = data.get("scenes", [])

    if not scenes:
        raise ValueError("No scenes in script.")

    clips = []

    for index, scene in enumerate(scenes, start=1):
        print(f"\nProducing scene {index}/{len(scenes)}")

        audio = await make_voice(scene, index)

        visual, visual_type = get_visual(scene, index)

        caption = make_caption(
            scene, index, len(scenes)
        )

        clip = render_scene(
            visual, visual_type, audio, caption, index
        )

        clips.append(clip)

    concat_file = OUT / "clips.txt"

    concat_file.write_text(
        "".join(
            f"file '{clip.resolve()}'\n"
            for clip in clips
        ),
        encoding="utf-8"
    )

    final_video = OUT / "beyond_tomorrow_short.mp4"

    run([
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_file),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "128k",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(final_video)
    ])

    (OUT / "asset_credits.txt").write_text(
        "\n".join(CREDITS)
        if CREDITS else
        "No external media assets used.",
        encoding="utf-8"
    )

    print("\nVIDEO SUCCESSFULLY CREATED")
    print("Video:", final_video)
    print("Credits:", OUT / "asset_credits.txt")


if __name__ == "__main__":
    asyncio.run(main())
