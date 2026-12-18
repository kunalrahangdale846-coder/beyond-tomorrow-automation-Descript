
import asyncio
import json
import subprocess
import textwrap
from pathlib import Path

import edge_tts
from PIL import Image, ImageDraw, ImageFont

WIDTH = 1080
HEIGHT = 1920

VOICE = "en-US-AriaNeural"
OUTPUT = Path("output")
ASSETS = OUTPUT / "assets"
CLIPS = OUTPUT / "clips"

OUTPUT.mkdir(exist_ok=True)
ASSETS.mkdir(exist_ok=True)
CLIPS.mkdir(exist_ok=True)


def run(command):
    subprocess.run(command, check=True)


def font(size, bold=False):
    name = (
        "/usr/share/fonts/truetype/dejavu/"
        "DejaVuSans-Bold.ttf"
        if bold else
        "/usr/share/fonts/truetype/dejavu/"
        "DejaVuSans.ttf"
    )
    return ImageFont.truetype(name, size)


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


def create_scene_image(scene, number, total):
    image = Image.new(
        "RGB", (WIDTH, HEIGHT), (4, 9, 27)
    )

    draw = ImageDraw.Draw(image)

    # Futuristic gradient background
    for y in range(HEIGHT):
        ratio = y / HEIGHT
        color = (
            int(5 + 10 * ratio),
            int(12 + 8 * ratio),
            int(35 + 35 * ratio)
        )
        draw.line((0, y, WIDTH, y), fill=color)

    # Decorative science-inspired orbital rings
    draw.ellipse(
        (620, 220, 1200, 800),
        outline=(20, 65, 125),
        width=5
    )
    draw.ellipse(
        (700, 300, 1120, 720),
        outline=(25, 45, 100),
        width=3
    )

    # Header
    draw.text(
        (70, 90),
        "BEYOND TOMORROW",
        font=font(42, True),
        fill=(80, 195, 255)
    )

    draw.text(
        (75, 170),
        f"SCIENCE EXPLAINED  |  {number:02}/{total:02}",
        font=font(25),
        fill=(160, 180, 210)
    )

    # Caption panel
    draw.rounded_rectangle(
        (55, 530, 1025, 1120),
        radius=35,
        fill=(9, 23, 55),
        outline=(40, 125, 210),
        width=4
    )

    caption = scene["caption"]
    caption_font = font(76, True)

    lines = wrap_text(
        draw, caption, caption_font, 830
    )

    y = 650

    for line in lines[:4]:
        box = draw.textbbox(
            (0, 0), line, font=caption_font
        )
        line_width = box[2] - box[0]

        draw.text(
            ((WIDTH - line_width) / 2, y),
            line,
            font=caption_font,
            fill=(255, 255, 255)
        )
        y += 105

    # Visual direction
    direction = scene.get("visual_direction", "")
    small_font = font(30)

    visual_lines = wrap_text(
        draw, direction, small_font, 850
    )

    y = 1210

    draw.text(
        (85, y),
        "VISUAL STORY",
        font=font(27, True),
        fill=(80, 195, 255)
    )

    y += 65

    for line in visual_lines[:4]:
        draw.text(
            (85, y),
            line,
            font=small_font,
            fill=(190, 205, 225)
        )
        y += 48

    # Footer
    draw.line(
        (75, 1690, 1005, 1690),
        fill=(35, 75, 125),
        width=3
    )

    draw.text(
        (75, 1740),
        "DISCOVER WHAT LIES BEYOND",
        font=font(27, True),
        fill=(100, 185, 255)
    )

    path = ASSETS / f"scene_{number:02}.png"
    image.save(path)

    return path


async def generate_voice(text, number):
    audio_path = ASSETS / f"voice_{number:02}.mp3"

    communicate = edge_tts.Communicate(
        text=text,
        voice=VOICE,
        rate="+8%",
        volume="+0%"
    )

    await communicate.save(str(audio_path))

    return audio_path


def make_video(image_path, audio_path, number):
    clip_path = CLIPS / f"clip_{number:02}.mp4"

    run([
        "ffmpeg",
        "-y",
        "-loop", "1",
        "-framerate", "30",
        "-i", str(image_path),
        "-i", str(audio_path),
        "-vf",
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,format=yuv420p",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-tune", "stillimage",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        "-movflags", "+faststart",
        str(clip_path)
    ])

    return clip_path


async def main():
    script_path = OUTPUT / "script.json"

    if not script_path.exists():
        raise FileNotFoundError("Generate script.json first")

    data = json.loads(
        script_path.read_text(encoding="utf-8")
    )

    scenes = data["scenes"]

    if not scenes:
        raise ValueError("No scenes found")

    clips = []

    for index, scene in enumerate(scenes, start=1):
        print(f"Creating scene {index}/{len(scenes)}")

        narration = scene["narration"]

        audio = await generate_voice(
            narration, index
        )

        image = create_scene_image(
            scene, index, len(scenes)
        )

        clip = make_video(image, audio, index)

        clips.append(clip)

    concat_file = OUTPUT / "clips.txt"

    concat_file.write_text(
        "".join(
            f"file '{clip.resolve()}'\n"
            for clip in clips
        ),
        encoding="utf-8"
    )

    final_video = OUTPUT / "beyond_tomorrow_short.mp4"

    run([
        "ffmpeg",
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_file),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-c:a", "aac",
        "-b:a", "128k",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        "-metadata", f"title={data['title']}",
        str(final_video)
    ])

    print("VIDEO GENERATED SUCCESSFULLY")
    print(f"Output: {final_video}")


if __name__ == "__main__":
    asyncio.run(main())
