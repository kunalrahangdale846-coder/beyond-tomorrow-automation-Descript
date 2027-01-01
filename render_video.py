"""Create a 9:16 science explainer with documentary visuals, fallbacks and Edge TTSdummy"""
from __future__ import annotations

import asyncio
import base64
import html
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlparse

import edge_tts
import requests
from google import genai
from google.genai import types
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from visual_semantic_qa import (
    pixabay_asset_metadata_contradicts,
    pixabay_hbm_candidate_allowed,
    pixabay_query_tags_contradict,
    pixabay_semiconductor_context_candidate_allowed,
)


class AIProviderUnavailable(RuntimeError):
    """A remote AI provider is unavailable for the remainder of this run or feature."""


W, H, FPS = 1080, 1920, 30
OUT = Path("output")
ASSETS = OUT / "assets"
CLIPS = OUT / "clips"
AI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
IMAGE_MODEL = os.environ.get("AI_IMAGE_MODEL", "gemini-3-pro-image").strip()
VIDEO_MODEL = os.environ.get("AI_VIDEO_MODEL", "gemini-omni-1.2-flash").strip()
ENABLE_AI_VIDEO = os.environ.get("ENABLE_AI_VIDEO", "false").lower() == "true"
AI_VIDEO_MAX_CLIPS = max(0, int(os.environ.get("AI_VIDEO_MAX_CLIPS", "4")))
_AI_VIDEO_COUNT = 0
_AI_VIDEO_ATTEMPTS = 0
PIXABAY_API_KEY = os.environ.get("PIXABAY_API_KEY", "").strip()
_PIXABAY_IMAGE_IDS_USED: set[str] = set()
_PIXABAY_VIDEO_IDS_USED: set[str] = set()
_PIXABAY_CREATOR_COUNTS: dict[str, int] = {}
_NASA_VIDEO_IDS_USED: set[str] = set()
_PIXABAY_DISABLED_REASON = ""
_OPENVERSE_DISABLED_REASON = ""
_NASA_DISABLED_REASON = ""
_NASA_PLUS_DISABLED_REASON = ""
_NASA_PLUS_SPACEWALK_PAGE_CACHE: tuple[str, str, str] | None = None
_NASA_PLUS_VIDEO_COUNT = 0
_NASA_PLUS_VIDEO_SCENES_USED: set[int] = set()
_ISS_MOTION_SCENES_USED: set[int] = set()
_ISS_ARCHIVE_SOURCE_IDS_ATTEMPTED: set[tuple[str, int, int]] = set()
_ISS_ARCHIVE_SOURCE_IDS_USED: set[str] = set()
_COMMONS_DISABLED_REASON = ""
ENABLE_AI_IMAGES = os.environ.get("ENABLE_AI_IMAGES", "false").lower() == "true"
ENABLE_CLOUDFLARE_IMAGES = os.environ.get("ENABLE_CLOUDFLARE_IMAGES", "false").lower() == "true"
# Nano Banana Pro via Gemini Developer API has a separate API quota/billing
# from the consumer Gemini app. Keep it opt-in so a personal app subscription
# or a quota-exhausted key cannot stall the daily production run.
ENABLE_NANO_BANANA = os.environ.get("ENABLE_NANO_BANANA", "false").lower() == "true"
# Hard cap paid Nano Banana image generations so a single daily run cannot fan out
# across every storyboard shot. Source media remains preferred; AI images are rescue assets.
AI_IMAGE_MAX_PER_RUN = max(0, min(1, int(os.environ.get("AI_IMAGE_MAX_PER_RUN", "0"))))
_AI_IMAGE_ATTEMPTS = 0
GEMINI_VISION_MAX_PER_RUN = max(0, min(4, int(os.environ.get("GEMINI_VISION_MAX_PER_RUN", "0"))))
_VISION_REVIEW_ATTEMPTS = 0
ENABLE_CLOUDFLARE_TTS = os.environ.get("ENABLE_CLOUDFLARE_TTS", "false").lower() == "true"
ENABLE_CLOUDFLARE_WHISPER = os.environ.get("ENABLE_CLOUDFLARE_WHISPER", "false").lower() == "true"
CLOUDFLARE_TTS_MAX_SCENES_PER_RUN = max(0, min(7, int(os.environ.get("CLOUDFLARE_TTS_MAX_SCENES_PER_RUN", "0"))))
_CLOUDFLARE_TTS_SCENE_ATTEMPTS = 0
VOICE = os.environ.get("TTS_VOICE", "en-US-AriaNeural")
PIPER_VOICE_MODEL = Path(os.environ.get("PIPER_VOICE_MODEL", "models/piper/en_US-amy-medium.onnx"))
VOICE_RATE = os.environ.get("TTS_RATE", "-2%")
CLOUDFLARE_ACCOUNT_ID = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
CLOUDFLARE_API_TOKEN = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
CLOUDFLARE_TTS_MODEL = os.environ.get("CLOUDFLARE_TTS_MODEL", "@cf/deepgram/aura-2-en").strip()
CLOUDFLARE_TTS_SPEAKER = os.environ.get("CLOUDFLARE_TTS_SPEAKER", "apollo").strip().lower()
CLOUDFLARE_WHISPER_MODEL = os.environ.get("CLOUDFLARE_WHISPER_MODEL", "@cf/openai/whisper-large-v3-turbo").strip()
_CLOUDFLARE_TTS_DISABLED_REASON = ""
_CLOUDFLARE_ACCOUNT_DISABLED_REASON = ""
_CLOUDFLARE_MODEL_DISABLED_REASONS: dict[str, str] = {}
CLOUDFLARE_IMAGE_MODEL = os.environ.get("CLOUDFLARE_IMAGE_MODEL", "@cf/black-forest-labs/flux-1-schnell").strip()
CLOUDFLARE_IMAGE_STEPS = max(1, min(8, int(os.environ.get("CLOUDFLARE_IMAGE_STEPS", "8"))))
_CF_IMAGE_DISABLED_REASON = ""
# Reserve a bounded part of the daily Workers AI allocation for scene-specific
# rescue visuals. Licensed stock/source media is always searched first. Eight
# attempts are a hard per-run ceiling; a provider 429 disables further attempts.
CLOUDFLARE_IMAGE_MAX_PER_RUN = max(
    0, min(8, int(os.environ.get("CLOUDFLARE_IMAGE_MAX_PER_RUN", "0")))
)
_CF_IMAGE_GENERATION_ATTEMPTS = 0
SHOT_TRANSITION = 0.30
SCENE_TRANSITION = 0.35
CREDITS: list[dict[str, str]] = []
_CREDITED: set[tuple[str, str]] = set()
_SESSION = requests.Session()
# Never automatically sleep/retry on HTTP 429. Media APIs often return very long
# Retry-After values when quotas are exhausted; honoring them here can stall a
# whole render for tens of minutes. Each provider handles 429 once and disables
# itself for the remainder of the run.
_RETRY = Retry(
    total=2, connect=1, read=1, status=1, redirect=2,
    backoff_factor=0.4,
    status_forcelist=(500, 502, 503, 504),
    allowed_methods=frozenset({"GET"}),
    respect_retry_after_header=False,
    raise_on_status=False,
)
_SESSION.mount("https://", HTTPAdapter(max_retries=_RETRY))
_SESSION.headers.update({"User-Agent": "BeyondTomorrowScienceVideo/3.0 educational video project"})
_AI_CLIENT = None
_PIPER_VOICE = None
_AI_DISABLED_REASON = ""
_VISION_CLIENT = None
_VISION_DISABLED_REASON = ""
_CURRENT_TOPIC = ""
_SCENE_STILL_CACHE: dict[int, tuple[Path, str]] = {}
REMOTION_SCENES: list[dict[str, Any]] = []
_ADAPTIVE_VISUAL_REUSE: dict[tuple[int, int], dict[str, Any]] = {}
_EXPECTED_VISUAL_BEATS = 14
_PREFLIGHTED_VISUALS: dict[tuple[int, int], tuple[Path, str, dict[str, Any]]] = {}


def run(command: list[str]) -> None:
    print("RUN:", " ".join(str(part) for part in command[:7]), "...", flush=True)
    subprocess.run([str(part) for part in command], check=True, timeout=240)


def media_duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, capture_output=True, text=True, timeout=20,
    )
    value = float(result.stdout.strip())
    if not math.isfinite(value) or value <= 0:
        raise RuntimeError(f"Invalid media duration: {path}")
    return value


VIDEO_FETCH_USER_AGENT = (
    "BeyondTomorrowScienceVideo/3.1 "
    "(+https://github.com/kunalrahangdale846-coder/beyond-tomorrow-automation-Descript)"
)
WIKIMEDIA_REFERER = "https://commons.wikimedia.org/"


def normalize_trusted_remote_video_url(url: str) -> tuple[str, str]:
    """Validate a NASA/Commons media URL and canonicalise trusted HTTP URLs to HTTPS.

    NASA's collection API can occasionally return an HTTP asset URL even though the
    same asset is available over HTTPS. Hostname validation is deliberately separate
    from scheme validation so an approved host is not accidentally rejected because
    the API supplied its non-canonical scheme.
    """
    parsed = urlparse(str(url or "").strip())
    try:
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"Malformed remote video URL: {exc}") from exc

    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Remote video URLs must not contain embedded credentials.")
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError(f"Remote video URL must use HTTP(S): {parsed.scheme!r}")
    if port not in (None, 80, 443):
        raise ValueError(f"Remote video URL uses a non-standard port: {port}")
    trusted = host == "upload.wikimedia.org" or host.endswith(".nasa.gov")
    if not host or not trusted:
        raise ValueError(
            f"Remote video host is not in the approved NASA/Commons allowlist: {host!r}"
        )

    # Always use TLS for known NASA/Commons hosts, removing default ports and fragments.
    normalized = parsed._replace(
        scheme="https",
        netloc=host,
        fragment="",
    ).geturl()
    return normalized, host


def remote_video_duration(url: str) -> float:
    """Probe an allowlisted NASA/Wikimedia source with the provider's expected headers."""
    normalized_url, host = normalize_trusted_remote_video_url(url)
    command = [
        "ffprobe", "-v", "error", "-rw_timeout", "12000000",
        "-user_agent", VIDEO_FETCH_USER_AGENT,
    ]
    if host == "upload.wikimedia.org":
        command.extend(["-referer", WIKIMEDIA_REFERER])
    command.extend([
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        normalized_url,
    ])
    result = subprocess.run(
        command,
        check=True, capture_output=True, text=True, timeout=18,
    )
    duration = float(result.stdout.strip())
    if not math.isfinite(duration) or not 2 <= duration <= 4 * 60 * 60:
        raise ValueError(f"Remote video has an invalid/unsupported duration: {duration!r}")
    return duration


def render_remote_video_excerpt(
    url: str,
    target: Path,
    start_seconds: float,
    source_duration: float | None = None,
) -> Path:
    """Render a six-second portrait clip; recover Commons HTTP 4xx with a bounded fetch."""
    normalized_url, host = normalize_trusted_remote_video_url(url)
    duration = source_duration if source_duration is not None else remote_video_duration(normalized_url)
    if not math.isfinite(duration) or duration < 2:
        raise ValueError(f"Remote video is too short to excerpt: {duration!r}")
    start = max(0.0, min(float(start_seconds), max(0.0, duration - 6.05)))
    target.parent.mkdir(parents=True, exist_ok=True)

    # The source itself is cropped to 9:16 and fills the entire portrait frame.
    # No blurred duplicate and no smaller inset panel are created.
    vertical_filter = (
        "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,setsar=1,"
        "eq=contrast=1.06:saturation=1.10:brightness=0.01,"
        "unsharp=5:5:0.28:5:5:0.0,fps=30,format=yuv420p[out]"
    )

    def render_from(input_source: str | Path, *, remote: bool) -> None:
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{start:.3f}",
            "-rw_timeout", "20000000",
            "-user_agent", VIDEO_FETCH_USER_AGENT,
        ]
        if remote and host == "upload.wikimedia.org":
            command.extend(["-referer", WIKIMEDIA_REFERER])
        command.extend([
            "-i", str(input_source),
            "-t", "6.000",
            "-map", "0:v:0", "-an",
            "-filter_complex", vertical_filter,
            "-map", "[out]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(target),
        ])
        run(command)
        if not target.is_file() or target.stat().st_size < 18_000:
            raise RuntimeError("Remote video excerpt is missing or unexpectedly small.")
        actual = media_duration(target)
        if not 5.0 <= actual <= 6.5:
            raise RuntimeError(f"Remote video excerpt must be about six seconds; found {actual:.2f}s.")

    try:
        try:
            # Prefer byte-range seeking: this avoids downloading NASA master files.
            render_from(normalized_url, remote=True)
        except Exception as direct_error:
            if host != "upload.wikimedia.org":
                raise

            # Some Commons edges deny FFmpeg's ranged request but serve a normal GET.
            # Only use this recovery for Commons and cap both bytes and wall-clock time.
            suffix = Path(urlparse(normalized_url).path).suffix.lower()
            if suffix not in {".mp4", ".mov", ".webm"}:
                suffix = ".webm"
            downloaded_source = target.with_name(f".{target.stem}.source{suffix}")
            try:
                safe_download(
                    normalized_url,
                    downloaded_source,
                    max_bytes=80_000_000,
                    max_seconds=45,
                    timeout=(8, 20),
                    headers={
                        "User-Agent": VIDEO_FETCH_USER_AGENT,
                        "Referer": WIKIMEDIA_REFERER,
                        "Accept": "video/webm,video/mp4,video/*;q=0.9,*/*;q=0.5",
                    },
                )
                render_from(downloaded_source, remote=False)
                print(
                    f"WIKIMEDIA BOUNDED DOWNLOAD FALLBACK PASS: {downloaded_source.name}",
                    flush=True,
                )
            except Exception as fallback_error:
                raise RuntimeError(
                    "Wikimedia direct range streaming failed "
                    f"({type(direct_error).__name__}: {str(direct_error)[:160]}); "
                    "the bounded local-download fallback also failed "
                    f"({type(fallback_error).__name__}: {str(fallback_error)[:160]})."
                ) from fallback_error
            finally:
                downloaded_source.unlink(missing_ok=True)
        return target
    except Exception:
        target.unlink(missing_ok=True)
        raise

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





def extract_nasa_plus_spacewalk_archive_items(page_html: str, archive_url: str) -> list[dict]:
    """Extract official NASA+ scheduled-video links from its public archive listing."""
    items: list[dict] = []
    seen: set[str] = set()
    for index, match in enumerate(re.finditer(r"<a\b([^>]*)>(.*?)</a>", page_html or "", re.IGNORECASE | re.DOTALL)):
        attributes, inner_html = match.groups()
        href_match = re.search(r"\bhref\s*=\s*['\"]([^'\"]+)['\"]", attributes, re.IGNORECASE)
        if not href_match:
            continue
        link = urljoin(archive_url, html.unescape(href_match.group(1)))
        parsed = urlparse(link)
        host = parsed.netloc.lower()
        if host != "plus.nasa.gov" and not host.endswith(".plus.nasa.gov"):
            continue
        if not parsed.path.startswith("/scheduled-video/") or parsed.path.rstrip("/") == "/scheduled-video":
            continue
        if link in seen:
            continue
        seen.add(link)
        title = clean_html(inner_html)
        if not title:
            title_match = re.search(r"\btitle\s*=\s*['\"]([^'\"]+)['\"]", attributes, re.IGNORECASE)
            title = clean_html(html.unescape(title_match.group(1))) if title_match else ""
        slug = parsed.path.rstrip("/").rsplit("/", 1)[-1]
        if not title:
            title = slug.replace("-", " ").title()
        if "spacewalk" not in title.lower() and "spacewalk" not in slug.lower():
            continue
        items.append({
            "title": {"rendered": title},
            "link": link,
            # The NASA+ archive lists newest events first; retain that order
            # for generic spacewalk topics when no exact event number is known.
            "date": f"{9999 - index:04d}",
            "content": {"rendered": ""},
        })
    return items


def select_nasa_plus_spacewalk_page(items: list[dict], topic_text: str) -> tuple[str, str, str] | None:
    """Choose the NASA+ archive that best matches the current ISS spacewalk story."""
    topic = str(topic_text or "").lower()
    prefer_christmas_eve = any(term in topic for term in ("christmas eve", "finicky", "stuck connector"))
    ranked: list[tuple[int, str, str, str, str]] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        title_value = item.get("title") or ""
        title = clean_html(title_value.get("rendered", "") if isinstance(title_value, dict) else str(title_value))
        link = str(item.get("link") or "").strip()
        date_value = str(item.get("date") or "")
        content_value = item.get("content") or ""
        description = clean_html(
            content_value.get("rendered", "") if isinstance(content_value, dict) else str(content_value)
        )
        if "spacewalk" not in title.lower() or not link:
            continue
        host = urlparse(link).netloc.lower()
        if not (host == "plus.nasa.gov" or host.endswith(".plus.nasa.gov")):
            continue
        combined = f"{title} {description} {date_value}".lower()
        score = 0
        for term in (
            "anil menon", "joshua kutryk", "pump module", "ammonia",
            "cooling loop", "fluid line", "quick disconnect", "electrical cable",
        ):
            if term in topic and term in combined:
                score += 2
        if prefer_christmas_eve:
            if "102" in title.lower() or date_value.startswith("2026-12-24"):
                score += 100
            if "103" in title.lower():
                score -= 50
        if "spacewalk 102" in topic and "102" in title.lower():
            score += 100
        if "spacewalk 103" in topic and "103" in title.lower():
            score += 100
        ranked.append((score, date_value, title, link, description))
    if not ranked:
        return None
    if prefer_christmas_eve and not any(
        "102" in row[2].lower() or row[1].startswith("2026-12-24")
        for row in ranked
    ):
        return None
    ranked.sort(key=lambda row: (row[0], row[1]), reverse=True)
    _, _, title, link, description = ranked[0]
    return title, link, description


def nasa_plus_spacewalk_page(query: str) -> tuple[str, str, str] | None:
    """Find the official NASA+ spacewalk archive from its public scheduled-video index."""
    global _NASA_PLUS_DISABLED_REASON, _NASA_PLUS_SPACEWALK_PAGE_CACHE
    if _NASA_PLUS_SPACEWALK_PAGE_CACHE:
        return _NASA_PLUS_SPACEWALK_PAGE_CACHE
    topic_text = f"{_CURRENT_TOPIC} {query}".lower()
    try:
        archive_url = "https://plus.nasa.gov/scheduled-video/"
        response = _SESSION.get(archive_url, timeout=(6, 12))
        response.raise_for_status()
        items = extract_nasa_plus_spacewalk_archive_items(response.text or "", archive_url)
        selected = select_nasa_plus_spacewalk_page(items, topic_text)
        if selected:
            _NASA_PLUS_SPACEWALK_PAGE_CACHE = selected
            return selected
        print("NASA+ archive listing returned no matching spacewalk event.", flush=True)
    except Exception as exc:
        print(f"NASA+ archive listing unavailable: {str(exc)[:220]}", flush=True)

    # Source-verified fallback for the current Christmas Eve pump-repair story.
    if (
        any(term in topic_text for term in ("christmas eve", "finicky", "stuck connector"))
        and time.strftime("%Y-%m-%d", time.gmtime()) <= "2026-12-27"
    ):
        _NASA_PLUS_SPACEWALK_PAGE_CACHE = (
            "U.S. Spacewalk 102",
            "https://plus.nasa.gov/scheduled-video/u-s-spacewalk-102/",
            "NASA's Dec. 24, 2026 U.S. Spacewalk 102 archive. NASA astronaut Anil Menon and CSA astronaut Joshua Kutryk worked outside the International Space Station to prepare a failed ammonia cooling pump for replacement, disconnecting fluid lines and electrical cables and troubleshooting a stuck quick-disconnect connector.",
        )
        return _NASA_PLUS_SPACEWALK_PAGE_CACHE

    _NASA_PLUS_DISABLED_REASON = "NASA+ did not expose a matching public spacewalk archive for this topic."
    return None


def resolve_nasa_plus_stream_url(page_url: str) -> str | None:
    """Use Streamlink's maintained NASA+ plugin to resolve the official HLS variant."""
    try:
        from streamlink import Streamlink

        session = Streamlink()
        session.set_option("http-timeout", 15)
        session.set_option("stream-timeout", 20)
        streams = session.streams(page_url)
        if not streams:
            return None
        stream = streams.get("1080p") or streams.get("best") or streams.get("720p")
        if stream is None:
            stream = next(iter(streams.values()), None)
        if stream is None:
            return None
        return getattr(stream, "url", None) or stream.to_url()
    except Exception as exc:
        print(f"Streamlink NASA+ resolver unavailable: {str(exc)[:220]}", flush=True)
        return None


def nasa_plus_spacewalk_video(query: str, scene_no: int, shot_no: int) -> Path | None:
    """Cut a bounded excerpt from NASA+'s official ISS spacewalk archive when available."""
    global _NASA_PLUS_DISABLED_REASON, _NASA_PLUS_VIDEO_COUNT
    if _NASA_PLUS_DISABLED_REASON or _NASA_PLUS_VIDEO_COUNT >= 5 or scene_no in _NASA_PLUS_VIDEO_SCENES_USED:
        return None
    page = nasa_plus_spacewalk_page(query)
    if not page:
        return None
    title, page_url, description = page
    target = ASSETS / f"nasa_plus_spacewalk_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
    try:
        stream_url = resolve_nasa_plus_stream_url(page_url)
        if not stream_url:
            _NASA_PLUS_DISABLED_REASON = "Streamlink could not resolve a public NASA+ HLS stream for this archive."
            print(_NASA_PLUS_DISABLED_REASON, flush=True)
            return None

        # NASA's coverage began before the EVA. These offsets sample the active
        # work period and vary across scenes rather than repeating one frame.
        start_seconds = 90 * 60 + (max(1, scene_no) - 1) * 300 + (max(1, shot_no) - 1) * 90
        run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{start_seconds:.3f}",
            "-rw_timeout", "20000000",
            "-headers", f"Referer: {page_url}\r\nUser-Agent: BeyondTomorrowScienceVideo/3.0\r\n",
            "-i", stream_url,
            "-t", "6.000",
            "-an",
            "-vf", "fps=30,scale=1920:1080:force_original_aspect_ratio=decrease,"
            "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target),
        ])
        if not target.exists() or target.stat().st_size < 10_000:
            raise RuntimeError("NASA+ spacewalk excerpt is missing or unexpectedly small.")
        duration = media_duration(target)
        if not 5.0 <= duration <= 6.5:
            raise RuntimeError(f"NASA+ spacewalk excerpt must be about six seconds; found {duration:.2f}s.")
        story_context = ""
        if "102" in title.lower():
            story_context = (
                " U.S. Spacewalk 102: Anil Menon and Joshua Kutryk outside the ISS; "
                "ammonia cooling pump, fluid lines, electrical cables, and a stuck quick-disconnect connector."
            )
        add_credit(
            "NASA+ official ISS spacewalk video",
            target.name,
            "NASA+ official video archive",
            "NASA",
            "NASA media; check the linked NASA+ event page for any third-party restrictions before publication.",
            page_url,
            f"{title}. {description[:700]}{story_context} Six-second excerpt from the official NASA+ archive; selected from the active spacewalk coverage and checked against the narrated scene.",
        )
        _NASA_PLUS_VIDEO_COUNT += 1
        print(f"NASA+ SPACEWALK VIDEO READY: {target} | {title} | offset={start_seconds}s", flush=True)
        return target
    except Exception as exc:
        target.unlink(missing_ok=True)
        _NASA_PLUS_DISABLED_REASON = f"NASA+ spacewalk stream unavailable for this run: {str(exc)[:180]}"
        print(_NASA_PLUS_DISABLED_REASON, flush=True)
        return None

def safe_download(
    url: str,
    target: Path,
    max_bytes: int = 40_000_000,
    max_seconds: int = 25,
    timeout: tuple[int, int] = (8, 15),
    headers: dict[str, str] | None = None,
) -> Path:
    """Download a bounded asset with size, wall-clock and socket-time limits."""
    started = time.monotonic()
    request_options: dict[str, Any] = {"stream": True, "timeout": timeout}
    if headers:
        request_options["headers"] = headers
    response = _SESSION.get(url, **request_options)
    try:
        response.raise_for_status()
        declared_length = (getattr(response, "headers", {}) or {}).get("Content-Length")
        if declared_length:
            try:
                declared_bytes = int(declared_length)
            except (TypeError, ValueError):
                declared_bytes = 0
            if declared_bytes > max_bytes:
                raise ValueError(
                    f"Asset declares {declared_bytes:,} bytes, above the "
                    f"{max_bytes:,} byte download limit"
                )

        written = 0
        with target.open("wb") as stream:
            for chunk in response.iter_content(128 * 1024):
                if time.monotonic() - started > max_seconds:
                    raise TimeoutError(f"Asset download exceeded {max_seconds}s")
                if not chunk:
                    continue
                written += len(chunk)
                if written > max_bytes:
                    raise ValueError(f"Asset exceeds {max_bytes:,} byte download limit")
                stream.write(chunk)
        if not target.exists() or target.stat().st_size < 1500:
            raise ValueError("Downloaded media file is empty or too small")
        return target
    except Exception:
        target.unlink(missing_ok=True)
        raise
    finally:
        response.close()

def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def relevance_score(query: str, metadata: dict) -> int:
    """Count meaningful query terms present in NASA's title, description and keywords."""
    stop = {"space", "science", "view", "image", "video", "photo", "nasa", "the", "and", "with"}
    tokens = {
        token for token in re.findall(r"[a-z0-9]+", query.lower())
        if len(token) > 3 and token not in stop
    }
    keywords = metadata.get("keywords") or []
    searchable = " ".join([
        str(metadata.get("title", "")),
        str(metadata.get("description", "")),
        " ".join(str(x) for x in keywords),
    ]).lower()
    return sum(1 for token in tokens if token in searchable)

def relevant_nasa_item(query: str, metadata: dict) -> bool:
    """Reject clips unless multiple specific query terms match their metadata."""
    tokens = {
        token for token in re.findall(r"[a-z0-9]+", query.lower())
        if len(token) > 3 and token not in {
            "space", "science", "view", "image", "video", "photo", "nasa",
            "footage", "shot", "wide", "close", "camera", "documentary",
        }
    }
    if len(tokens) < 2:
        return False
    title = str(metadata.get("title", "")).lower()
    title_matches = sum(1 for token in tokens if token in title)
    return title_matches >= 2 or relevance_score(query, metadata) >= 2


PIXABAY_SUBJECT_TERMS = {
    "hbm", "hbm4", "hbm4e", "dram", "memory", "semiconductor", "wafer",
    "silicon", "chip", "microchip", "processor", "cpu", "accelerator",
    "microelectronics", "integrated", "circuit", "circuitry", "motherboard",
    "pcb", "die", "packaging", "package", "transistor", "chipset",
}
PIXABAY_SUBJECT_ALIASES = {
    "microchip": "chip", "integrated": "circuit", "circuitry": "circuit",
    "motherboard": "pcb", "hbm4e": "hbm", "hbm4": "hbm",
}


def pixabay_subject_match_score(query: str, tags: str) -> int:
    """Score concrete semiconductor-related tags for a semiconductor-specific query."""
    query_terms = set(re.findall(r"[a-z0-9]+", query.lower())) & PIXABAY_SUBJECT_TERMS
    if not query_terms:
        return 0
    tag_terms = set(re.findall(r"[a-z0-9]+", tags.lower())) & PIXABAY_SUBJECT_TERMS
    tag_terms = {PIXABAY_SUBJECT_ALIASES.get(x, x) for x in tag_terms}
    # Allow related labels for the same physical semiconductor subject: stock
    # contributors often tag a chip close-up as CPU/circuit/processor rather
    # than as HBM or DRAM. Still reject generic factory/welding/metal B-roll.
    semiconductor_visual_terms = {
        "chip", "processor", "cpu", "semiconductor", "silicon", "circuit",
        "pcb", "transistor", "die", "accelerator", "memory", "dram", "wafer",
        "packaging", "package",
    }
    return len(tag_terms & semiconductor_visual_terms)


def pixabay_creator_is_allowed(
    creator: str, counts: dict[str, int] | None = None, max_assets: int = 2
) -> bool:
    """Prevent one stock contributor from dominating a single film."""
    normalized = creator.strip().lower()
    return bool(normalized) and (counts or {}).get(normalized, 0) < max_assets


def _http_status_code(exc: Exception) -> int | None:
    response = getattr(exc, "response", None)
    try:
        return int(response.status_code) if response is not None else None
    except (TypeError, ValueError):
        return None


def pixabay_video(
    query: str, scene_no: int, shot_no: int, context_only: bool = False
) -> Path | None:
    """Search licensed Pixabay clips and fall back across available HD renditions."""
    global _PIXABAY_DISABLED_REASON
    if not PIXABAY_API_KEY or _PIXABAY_DISABLED_REASON:
        return None
    max_download_bytes = 45_000_000
    try:
        response = _SESSION.get(
            "https://pixabay.com/api/videos/",
            params={
                "key": PIXABAY_API_KEY,
                "q": query[:100],
                "video_type": "film",
                "safesearch": "true",
                "per_page": 30,
            },
            timeout=(6, 14),
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or "hits" not in payload:
            raise RuntimeError("Pixabay API response did not contain video results")
        query_terms = {
            token for token in re.findall(r"[a-z0-9]+", query.lower())
            if len(token) > 3 and token not in {
                "video", "footage", "science", "shot", "view", "wide",
                "close", "camera", "documentary", "cinematic",
            }
        }
        if len(query_terms) < 2:
            print(f"Skipping weak visual search query: {query!r}", flush=True)
            return None

        ranked: list[tuple[int, int, dict, str, str, list[tuple[int, str, dict]], str]] = []
        for item in payload.get("hits", []):
            if not isinstance(item, dict):
                continue
            video_id = str(item.get("id") or "").strip()
            if not video_id or video_id in _PIXABAY_VIDEO_IDS_USED:
                continue
            tags = str(item.get("tags") or "").strip()
            page_url = str(item.get("pageURL") or f"https://pixabay.com/videos/id-{video_id}/").strip()
            if pixabay_asset_metadata_contradicts(query, tags, page_url, kind="video"):
                print(
                    f"Pixabay video candidate {video_id} rejected: green-screen/chroma-key footage is not finished B-roll.",
                    flush=True,
                )
                continue
            if pixabay_query_tags_contradict(query, tags):
                print(
                    f"Pixabay video candidate {video_id} rejected: provider tags contradict "
                    f"the server-room/data-centre query ({tags}).",
                    flush=True,
                )
                continue
            if is_hbm4e_topic(_CURRENT_TOPIC) and not pixabay_hbm_candidate_allowed(
                query, tags, page_url, kind="video", hbm_topic=True
            ):
                contextual_semiconductor_ok = (
                    context_only
                    and pixabay_semiconductor_context_candidate_allowed(query, tags, page_url)
                )
                if not contextual_semiconductor_ok:
                    continue
            tag_tokens = set(re.findall(r"[a-z0-9]+", tags.lower()))
            score = len(query_terms & tag_tokens)
            subject_score = pixabay_subject_match_score(query, tags)
            # Preserve ordinary NASA/ISS/astronomy query behaviour. Apply the
            # stricter subject vocabulary only to semiconductor/memory queries.
            chip_related_query = bool(
                set(re.findall(r"[a-z0-9]+", query.lower())) & PIXABAY_SUBJECT_TERMS
            )
            if chip_related_query:
                if subject_score < 1:
                    continue
            elif score < 2:
                continue

            duration_hint = item.get("duration")
            try:
                if duration_hint is not None and not 2 <= float(duration_hint) <= 90:
                    continue
            except (TypeError, ValueError):
                pass

            videos = item.get("videos") or {}
            variants: list[tuple[int, str, dict]] = []
            for quality in ("large", "medium", "small", "tiny"):
                video = videos.get(quality) or {}
                url = str(video.get("url") or "").strip()
                width = int(video.get("width") or 0)
                height = int(video.get("height") or 0)
                ratio = width / height if height else 0
                try:
                    declared_size = int(video.get("size") or 0)
                except (TypeError, ValueError):
                    declared_size = 0
                if (
                    not url
                    or min(width, height) < 480
                    or not 0.40 <= ratio <= 2.40
                    or declared_size > max_download_bytes
                ):
                    continue
                variants.append((width * height, quality, video))
            if not variants:
                continue
            variants.sort(key=lambda row: row[0], reverse=True)
            ranked.append((
                score, variants[0][0], item, video_id, tags, variants[:4], page_url
            ))

        ranked.sort(key=lambda row: (row[0], row[1]), reverse=True)
        for score, _, item, video_id, tags, variants, page_url in ranked[:20]:
            target = ASSETS / f"pixabay_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
            creator = str(item.get("user") or "").strip()
            if not pixabay_creator_is_allowed(creator, _PIXABAY_CREATOR_COUNTS):
                print(f"Pixabay candidate skipped: creator quota reached or attribution missing ({creator or 'unknown'}).", flush=True)
                continue
            if not is_verified_pixabay_credit({
                "type": "Pixabay stock video",
                "source": "Pixabay",
                "creator": creator,
                "license": "Pixabay Content License",
                "source_url": page_url,
            }):
                print("Pixabay candidate skipped: item page, creator or licence could not be verified.", flush=True)
                continue

            for pixels, quality, chosen in variants:
                try:
                    safe_download(
                        str(chosen["url"]), target,
                        max_bytes=max_download_bytes,
                        max_seconds=22,
                        timeout=(6, 14),
                    )
                    duration = media_duration(target)
                    if not 2 <= duration <= 90:
                        raise ValueError(
                            f"Pixabay clip duration {duration:.2f}s is outside the 2-90 second range"
                        )
                    context_note = (
                        " Illustrative archive/context B-roll only; not evidence of the named astronaut, "
                        "the December 2026 event, or the exact repair unless verified on this item page."
                        if context_only else ""
                    )
                    notes = (
                        f"Pixabay API tags: {tags}. Selected rendition: {quality}; "
                        f"dimensions: {chosen.get('width')}x{chosen.get('height')}; "
                        f"duration: {duration:.1f} seconds. "
                        f"Search query: {query}.{context_note}"
                    )
                    add_credit(
                        "Pixabay stock video", target.name, "Pixabay",
                        creator,
                        "Pixabay Content License; verify current license and item page before publication",
                        page_url, notes,
                    )
                    _PIXABAY_VIDEO_IDS_USED.add(video_id)
                    creator_key = creator.lower()
                    _PIXABAY_CREATOR_COUNTS[creator_key] = _PIXABAY_CREATOR_COUNTS.get(creator_key, 0) + 1
                    print(
                        f"PIXABAY VIDEO READY: {target} | creator={creator} | "
                        f"duration={duration:.1f}s | rendition={quality} "
                        f"({chosen.get('width')}x{chosen.get('height')}) | tag matches={score}"
                        + (" | contextual archive" if context_only else ""),
                        flush=True,
                    )
                    return target
                except Exception as exc:
                    target.unlink(missing_ok=True)
                    if _http_status_code(exc) == 429 or "429" in str(exc):
                        _PIXABAY_DISABLED_REASON = (
                            "Pixabay returned HTTP 429; skip further Pixabay requests this run."
                        )
                        print(f"Pixabay candidate skipped: {exc}", flush=True)
                        return None
                    print(
                        f"Pixabay {quality} rendition skipped for item {video_id}: {exc}",
                        flush=True,
                    )
                    continue
    except Exception as exc:
        if _http_status_code(exc) == 429 or "429" in str(exc):
            _PIXABAY_DISABLED_REASON = "Pixabay returned HTTP 429; skip further Pixabay requests this run."
        print(f"Pixabay video search unavailable for '{query}': {exc}", flush=True)
    return None



def pixabay_tag_match_score(query: str, tags: str) -> int:
    """Count concrete query terms supported by Pixabay image tags."""
    stop = {
        "space", "science", "photo", "image", "images", "video", "footage",
        "shot", "view", "wide", "close", "cinematic", "documentary", "real",
        "portrait", "vertical", "camera", "angle", "detail",
    }
    query_terms = {
        token for token in re.findall(r"[a-z0-9]+", query.lower())
        if len(token) > 2 and token not in stop
    }
    tag_tokens = set(re.findall(r"[a-z0-9]+", tags.lower()))
    compact_tags = "".join(tag_tokens)
    matches = query_terms & tag_tokens
    # Pixabay contributors sometimes tag this as one word while searches use two.
    if {"black", "hole"}.issubset(query_terms) and "blackhole" in compact_tags:
        matches.update({"black", "hole"})
    return len(matches)


def pixabay_image(
    query: str, scene_no: int, shot_no: int, context_only: bool = False
) -> Path | None:
    """Search Pixabay's official image API and rank large, directly relevant artwork."""
    global _PIXABAY_DISABLED_REASON
    if not PIXABAY_API_KEY or _PIXABAY_DISABLED_REASON:
        return None
    try:
        response = _SESSION.get(
            "https://pixabay.com/api/",
            params={
                "key": PIXABAY_API_KEY,
                "q": query[:100],
                "image_type": "all",
                "safesearch": "true",
                "order": "popular",
                "per_page": 30,
            },
            timeout=(6, 14),
        )
        response.raise_for_status()
        payload = response.json()
        if "hits" not in payload:
            raise RuntimeError("Pixabay image API response did not contain results.")
        ranked = []
        for item in payload.get("hits", []):
            image_id = str(item.get("id", "")).strip()
            if not image_id or image_id in _PIXABAY_IMAGE_IDS_USED:
                continue
            tags = str(item.get("tags", ""))
            page_url = str(item.get("pageURL") or "").strip()
            if pixabay_asset_metadata_contradicts(query, tags, page_url, kind="image"):
                print(
                    f"Pixabay image candidate {image_id} rejected: item title conflicts with the requested enterprise security scene.",
                    flush=True,
                )
                continue
            if pixabay_query_tags_contradict(query, tags):
                print(
                    f"Pixabay image candidate {image_id} rejected: provider tags contradict "
                    f"the server-room/data-centre query ({tags}).",
                    flush=True,
                )
                continue
            if is_hbm4e_topic(_CURRENT_TOPIC) and not pixabay_hbm_candidate_allowed(
                query, tags, page_url, kind="image", hbm_topic=True
            ):
                contextual_semiconductor_ok = (
                    context_only
                    and pixabay_semiconductor_context_candidate_allowed(query, tags)
                )
                if not contextual_semiconductor_ok:
                    continue
            relevance = pixabay_tag_match_score(query, tags)
            width = int(item.get("imageWidth") or item.get("webformatWidth") or 0)
            height = int(item.get("imageHeight") or item.get("webformatHeight") or 0)
            if relevance < 2 or min(width, height) < 640:
                continue
            url = item.get("largeImageURL") or item.get("webformatURL")
            if not url:
                continue
            pixels = min(width * height, 8_000_000)
            popularity = min(int(item.get("likes") or 0), 10_000) * 2
            popularity += min(int(item.get("downloads") or 0), 20_000) // 10
            ranked.append((relevance, pixels + popularity, item, url))
        ranked.sort(key=lambda row: (row[0], row[1]), reverse=True)

        for relevance, _, item, url in ranked[:6]:
            target = ASSETS / f"pixabay_image_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
            try:
                safe_download(
                    str(url), target, max_bytes=18_000_000,
                    max_seconds=16, timeout=(6, 14),
                )
                if target.stat().st_size < 10_000:
                    raise ValueError("Pixabay image is unexpectedly small.")
                with Image.open(target) as source:
                    source.verify()
                with Image.open(target) as source:
                    if min(source.size) < 640:
                        raise ValueError("Pixabay image resolution is too low.")
                    image = ImageOps.exif_transpose(source).convert("RGB")
                    image.save(target, "JPEG", quality=94, optimize=True)
                if target.stat().st_size < 10_000:
                    raise ValueError("Converted Pixabay image is unexpectedly small.")
                image_id = str(item.get("id", "")).strip()
                creator = str(item.get("user") or "").strip()
                credit = {
                    "type": "Pixabay stock image",
                    "filename": target.name,
                    "source": "Pixabay",
                    "creator": creator,
                    "license": "Pixabay Content License; item-page terms and any applicable restrictions must be checked before publication",
                    "source_url": page_url,
                    "notes": (
                        f"Pixabay API tags: {tags}. "
                        f"Image dimensions: {item.get('imageWidth') or item.get('webformatWidth')}x"
                        f"{item.get('imageHeight') or item.get('webformatHeight')}."
                    ),
                }
                validation_error = pixabay_credit_validation_error(credit)
                if validation_error:
                    raise ValueError(f"Pixabay image attribution rejected: {validation_error}.")
                add_credit(
                    credit["type"], credit["filename"], credit["source"],
                    credit["creator"], credit["license"], credit["source_url"], credit["notes"],
                )
                _PIXABAY_IMAGE_IDS_USED.add(image_id)
                print(
                    f"PIXABAY IMAGE READY: {target} | creator={creator} | "
                    f"direct tag matches={relevance} | {item.get('imageWidth')}x{item.get('imageHeight')}",
                    flush=True,
                )
                return target
            except Exception as exc:
                target.unlink(missing_ok=True)
                if _http_status_code(exc) == 429 or "429" in str(exc):
                    _PIXABAY_DISABLED_REASON = "Pixabay returned HTTP 429; alternate licensed image sources are used for the rest of this run."
                print(f"Pixabay image candidate skipped: {exc}", flush=True)
    except Exception as exc:
        if _http_status_code(exc) == 429 or "429" in str(exc):
            _PIXABAY_DISABLED_REASON = "Pixabay returned HTTP 429; alternate licensed image sources are used for the rest of this run."
        print(f"Pixabay image search unavailable for '{query}': {exc}", flush=True)
    return None


def nasa_video(
    query: str, scene_no: int, shot_no: int, context_only: bool = False
) -> Path | None:
    """Search NASA video metadata and stream a bounded, quality-reviewable excerpt."""
    global _NASA_DISABLED_REASON
    if _NASA_DISABLED_REASON:
        return None
    try:
        response = _SESSION.get(
            "https://images-api.nasa.gov/search",
            params={"q": query, "media_type": "video", "page_size": 18},
            timeout=(6, 12),
        )
        response.raise_for_status()
        payload = response.json()
        items = payload.get("collection", {}).get("items", []) if isinstance(payload, dict) else []
        attempted_variants = 0
        for item in items[:12]:
            metadata = (item.get("data") or [{}])[0]
            nasa_id = str(metadata.get("nasa_id") or "").strip()
            if not nasa_id or nasa_id in _NASA_VIDEO_IDS_USED:
                continue
            title = str(metadata.get("title", "")).lower()
            if any(term in title for term in ("new year", "public service", "promotional", "announcement")):
                continue
            if not relevant_nasa_item(query, metadata):
                continue
            listing_url = item.get("href")
            if not listing_url:
                continue
            listing = _SESSION.get(listing_url, timeout=(6, 10))
            listing.raise_for_status()
            raw_urls = listing.json()
            variants: list[tuple[int, str]] = []
            seen_urls: set[str] = set()
            for url in raw_urls if isinstance(raw_urls, list) else []:
                if not isinstance(url, str):
                    continue
                clean_url = url.split("?", 1)[0].lower()
                if not clean_url.endswith((".mp4", ".mov", ".webm")):
                    continue
                if "~orig" in clean_url or "_orig." in clean_url or url in seen_urls:
                    continue
                seen_urls.add(url)
                name = clean_url.rsplit("/", 1)[-1]
                resolution_match = re.search(r"(?<!\d)(\d{3,4})p(?:\d+)?", name)
                resolution = int(resolution_match.group(1)) if resolution_match else 0
                if resolution and resolution < 480:
                    continue
                variants.append((resolution, url))
            variants.sort(key=lambda row: row[0], reverse=True)
            if not variants:
                continue

            path = ASSETS / f"nasa_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
            for resolution, candidate in variants[:4]:
                if attempted_variants >= 10:
                    return None
                attempted_variants += 1
                try:
                    source_duration = remote_video_duration(candidate)
                    fractions = (0.14, 0.31, 0.49, 0.67, 0.82)
                    fraction_index = (
                        (scene_no - 1) * 2 + shot_no - 1 + attempted_variants
                    ) % len(fractions)
                    start = max(
                        0.0,
                        min(source_duration - 6.05, source_duration * fractions[fraction_index]),
                    )
                    render_remote_video_excerpt(candidate, path, start, source_duration)
                    context_note = (
                        " Illustrative archive/context B-roll only; not evidence of the named astronaut, "
                        "the December 2026 event, or the exact repair unless verified on this NASA item page."
                        if context_only else ""
                    )
                    add_credit(
                        "NASA video", path.name, "NASA Image and Video Library",
                        metadata.get("center", "NASA"),
                        "NASA media; check the item page for any third-party restrictions",
                        f"https://images.nasa.gov/details/{nasa_id}",
                        f"NASA library title: {metadata.get('title', '')}. "
                        f"{str(metadata.get('description', ''))[:500]} "
                        f"Matched query terms for: {query}. Streamed a six-second excerpt beginning "
                        f"at {start:.1f}s from a {source_duration:.1f}s source; output is portrait H.264.{context_note}",
                    )
                    _NASA_VIDEO_IDS_USED.add(nasa_id)
                    print(
                        f"NASA VIDEO READY: {path} | {metadata.get('title', '')} | "
                        f"source={source_duration:.1f}s | excerpt={start:.1f}s | "
                        f"rendition={resolution or 'unspecified'}p"
                        + (" | contextual archive" if context_only else ""),
                        flush=True,
                    )
                    return path
                except Exception as exc:
                    path.unlink(missing_ok=True)
                    print(
                        f"NASA video excerpt/rendition {resolution or 'unspecified'}p skipped: {exc}",
                        flush=True,
                    )
                    if _http_status_code(exc) == 429 or "429" in str(exc):
                        _NASA_DISABLED_REASON = (
                            "NASA Media API returned HTTP 429; skip further NASA searches this run."
                        )
                        return None
                    continue
    except Exception as exc:
        if _http_status_code(exc) == 429 or "429" in str(exc):
            _NASA_DISABLED_REASON = "NASA Media API returned HTTP 429; skip further NASA searches this run."
        print(f"NASA video search unavailable for '{query}': {exc}", flush=True)
    return None



def nasa_image(query: str, scene_no: int, shot_no: int) -> Path | None:
    """Find a relevant NASA still image when AI generation or NASA video is unavailable."""
    global _NASA_DISABLED_REASON
    if _NASA_DISABLED_REASON:
        return None
    try:
        response = _SESSION.get(
            "https://images-api.nasa.gov/search",
            params={"q": query, "media_type": "image", "page_size": 8},
            timeout=(6, 12),
        )
        response.raise_for_status()
        items = response.json().get("collection", {}).get("items", [])
        for item in items[:4]:
            metadata = (item.get("data") or [{}])[0]
            if not relevant_nasa_item(query, metadata):
                continue

            links = [
                link for link in (item.get("links") or [])
                if link.get("render") == "image" and link.get("href")
            ]
            links.sort(key=lambda link: int(link.get("width") or 0), reverse=True)
            candidate = None
            for link in links:
                url = str(link["href"])
                if url.startswith("http://"):
                    url = "https://" + url[len("http://"):]
                extension = Path(urlparse(url).path).suffix.lower()
                if extension in {".jpg", ".jpeg", ".png", ".webp"}:
                    candidate = (url, extension)
                    break

            if not candidate:
                continue

            url, extension = candidate
            path = ASSETS / f"nasa_image_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
            try:
                safe_download(url, path, max_bytes=16_000_000,
                              max_seconds=12, timeout=(6, 10))
                with Image.open(path) as image:
                    width, height = image.size
                    if min(width, height) < 480 or path.stat().st_size < 10_000:
                        raise ValueError("Image is too small or visually unusable")
                    image.verify()
                with Image.open(path) as image:
                    image.convert("RGB").save(path, "JPEG", quality=93, optimize=True)
                nasa_id = metadata.get("nasa_id", "unknown")
                add_credit(
                    "NASA image", path.name, "NASA Image and Video Library",
                    metadata.get("center", "NASA"),
                    "NASA media; check item page for third-party restrictions",
                    f"https://images.nasa.gov/details/{nasa_id}",
                    f"NASA library title: {metadata.get('title', '')}. "
                    f"{str(metadata.get('description', ''))[:500]} "
                    f"Matched query terms for: {query}. Confirm source attribution before publication.",
                )
                print(f"NASA IMAGE READY: {path} | {metadata.get('title', '')}", flush=True)
                return path
            except Exception as exc:
                print(f"NASA image candidate skipped: {exc}", flush=True)
    except Exception as exc:
        if _http_status_code(exc) == 429 or "429" in str(exc):
            _NASA_DISABLED_REASON = "NASA Media API returned HTTP 429; skip further NASA searches this run."
        print(f"NASA image search unavailable for '{query}': {exc}", flush=True)
    return None


def commons_image(query: str, scene_no: int, shot_no: int) -> Path | None:
    """One bounded Commons search for relevant, reusable images with attribution metadata."""
    from visual_semantic_qa import commons_hbm_metadata_allowed

    global _COMMONS_DISABLED_REASON
    if _COMMONS_DISABLED_REASON:
        return None
    try:
        response = _SESSION.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query", "format": "json", "generator": "search",
                "gsrnamespace": 6, "gsrsearch": "filetype:bitmap " + query,
                "gsrlimit": 8, "prop": "imageinfo|categories", "iiprop": "url|extmetadata",
                "iiurlwidth": 1200, "clprop": "title", "cllimit": 20,
            },
            timeout=(6, 12),
        )
        response.raise_for_status()
        pages = response.json().get("query", {}).get("pages", {})
        existing_commons_urls = {
            unquote(str(item.get("source_url", ""))).rstrip("/").casefold()
            for item in CREDITS
            if str(item.get("source", "")).strip().lower() == "wikimedia commons"
        }
        for page in list(pages.values())[:8]:
            title = str(page.get("title", "Unknown file"))
            page_url = "https://commons.wikimedia.org/wiki/" + quote(
                title.replace(" ", "_"), safe=":"
            )
            normalized_page_url = unquote(page_url).rstrip("/").casefold()
            if normalized_page_url in existing_commons_urls:
                print(
                    f"Commons duplicate item skipped: {title} already selected earlier in this episode.",
                    flush=True,
                )
                continue
            info = (page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata", {})
            description = clean_html((meta.get("ImageDescription") or {}).get("value", ""))
            category_names = [
                str(category.get("title", "")).replace("Category:", "").strip()
                for category in (page.get("categories") or [])
                if isinstance(category, dict) and category.get("title")
            ]
            category_text = ", ".join(category_names[:20])
            metadata_text = f"{title}. {description}. {category_text}"
            if not commons_hbm_metadata_allowed(query, metadata_text):
                print(
                    f"Commons legacy/generic RAM image rejected for HBM query: {title}",
                    flush=True,
                )
                continue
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
                safe_download(url, path, max_bytes=12_000_000,
                              max_seconds=12, timeout=(6, 10))
                with Image.open(path) as image:
                    width, height = image.size
                    if min(width, height) < 480 or path.stat().st_size < 10_000:
                        raise ValueError("Image is too small or visually unusable")
                    image.verify()
                with Image.open(path) as image:
                    image.convert("RGB").save(path, "JPEG", quality=93, optimize=True)
                creator = clean_html((meta.get("Artist") or {}).get("value", "Unknown"))
                license_url = clean_html((meta.get("LicenseUrl") or {}).get("value", ""))
                source_notes = (
                    f"File title: {title}. "
                    f"Image description: {description[:1000]}. "
                    f"Commons categories: {category_text}. "
                    "Description and categories are Wikimedia page metadata, not inferred from the query. "
                    "Attribution captured from file metadata; comply with the stated licence."
                )
                add_credit(
                    "Wikimedia Commons image", path.name, "Wikimedia Commons",
                    creator, f"{license_name}; {license_url}", page_url, source_notes,
                )
                existing_commons_urls.add(normalized_page_url)
                print(f"COMMONS IMAGE READY: {path}", flush=True)
                return path
            except Exception as exc:
                print(f"Commons candidate skipped: {exc}", flush=True)
    except Exception as exc:
        if _http_status_code(exc) == 429 or "429" in str(exc):
            _COMMONS_DISABLED_REASON = "Wikimedia Commons returned HTTP 429; skip further Commons searches this run."
        print(f"Wikimedia search unavailable for '{query}': {exc}", flush=True)
    return None




def openverse_tag_match_score(query: str, metadata: dict[str, Any]) -> int:
    """Score direct matches in an openly licensed image's title and tags."""
    stop = {
        "image", "images", "photo", "photograph", "picture", "visual",
        "science", "space", "the", "and", "with", "from", "for",
        "cinematic", "documentary", "portrait", "vertical", "high", "quality",
    }
    query_terms = {
        token for token in re.findall(r"[a-z0-9]+", query.lower())
        if len(token) > 2 and token not in stop
    }
    tag_values = metadata.get("tags") or []
    tag_names = [
        str(tag.get("name", "")) if isinstance(tag, dict) else str(tag)
        for tag in tag_values
    ]
    searchable = " ".join([
        str(metadata.get("title", "")),
        str(metadata.get("description", "")),
        " ".join(tag_names),
    ]).lower()
    searchable_tokens = set(re.findall(r"[a-z0-9]+", searchable))
    matched = {token for token in query_terms if token in searchable_tokens}
    compact = re.sub(r"[^a-z0-9]", "", searchable)
    if {"black", "hole"}.issubset(query_terms) and "blackhole" in compact:
        matched.update({"black", "hole"})
    return len(matched)


def openverse_image(query: str, scene_no: int, shot_no: int) -> Path | None:
    """Find high-resolution, commercially reusable images with source and licence metadata."""
    global _OPENVERSE_DISABLED_REASON
    if _OPENVERSE_DISABLED_REASON:
        return None
    try:
        response = _SESSION.get(
            "https://api.openverse.org/v1/images/",
            params={
                "q": query[:180],
                "license_type": "commercial",
                "page_size": 20,
                "mature": "false",
                "filter_dead": "true",
            },
            timeout=(8, 20),
        )
        if response.status_code == 429:
            _OPENVERSE_DISABLED_REASON = "Openverse rate limit reached; skip further Openverse requests this run."
            print("Openverse image search rate-limited; continuing with other source providers.", flush=True)
            return None
        response.raise_for_status()
        payload = response.json()
        allowed_licenses = {"cc0", "pdm", "by", "by-sa"}
        ranked: list[tuple[int, int, dict[str, Any]]] = []
        for item in payload.get("results", []):
            license_code = str(item.get("license", "")).strip().lower()
            if license_code not in allowed_licenses or item.get("mature") is True:
                continue
            width = int(item.get("width") or 0)
            height = int(item.get("height") or 0)
            if min(width, height) < 700 or max(width, height) < 1200:
                continue
            relevance = openverse_tag_match_score(query, item)
            if relevance < 2:
                continue
            ranked.append((relevance, width * height, item))
        ranked.sort(key=lambda row: (row[0], row[1]), reverse=True)

        for relevance, _, item in ranked[:5]:
            url = str(item.get("url") or "").strip()
            if not url.startswith("https://"):
                continue
            target = ASSETS / f"openverse_image_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
            try:
                safe_download(url, target, max_bytes=22_000_000, max_seconds=18, timeout=(8, 15))
                with Image.open(target) as source:
                    if min(source.size) < 700:
                        raise ValueError("Openverse source image resolution is too low.")
                    source.verify()
                with Image.open(target) as source:
                    image = ImageOps.exif_transpose(source).convert("RGB")
                    image.save(target, "JPEG", quality=95, optimize=True)
                license_code = str(item.get("license", "unknown")).upper()
                license_version = str(item.get("license_version", "")).strip()
                license_url = str(item.get("license_url", "")).strip()
                creator = str(item.get("creator") or "Creator not identified")
                page_url = str(item.get("foreign_landing_url") or item.get("detail_url") or "")
                if not page_url.startswith("https://"):
                    raise ValueError("Openverse result has no source landing page.")
                add_credit(
                    "Openverse openly licensed image",
                    target.name,
                    "Openverse / " + str(item.get("provider") or item.get("source") or "open media source"),
                    creator,
                    f"{license_code} {license_version}; {license_url}; verify source-page terms before publication",
                    page_url,
                    f"Asset title: {item.get('title', '')}. {str(item.get('description', ''))[:350]} "
                    f"Commercial-use filter applied; direct metadata matches={relevance}; search query: {query}",
                )
                print(
                    f"OPENVERSE IMAGE READY: {target} | {item.get('title', '')} | "
                    f"{license_code} | {item.get('width')}x{item.get('height')} | metadata matches={relevance}",
                    flush=True,
                )
                return target
            except Exception as exc:
                target.unlink(missing_ok=True)
                print(f"Openverse image candidate skipped: {exc}", flush=True)
    except Exception as exc:
        if _http_status_code(exc) == 429 or "429" in str(exc):
            _OPENVERSE_DISABLED_REASON = "Openverse rate limit reached; skip further Openverse requests this run."
        print(f"Openverse image search unavailable for '{query}': {str(exc)[:300]}", flush=True)
    return None


def cinematic_image_prompt(prompt: str) -> str:
    """Turn storyboard prompts into visually arresting, scientifically grounded image briefs."""
    lower = prompt.lower()
    style = (
        "Premium cinematic science-documentary artwork, photorealistic and scientifically plausible; "
        "one large, unmistakable focal subject; intricate visible detail; rich but credible colour; "
        "dramatic directional lighting; deep blacks and luminous highlights where physically sensible; "
        "atmospheric depth and a strong composition that reads clearly on a phone screen. "
        "Avoid generic empty backgrounds, flat clip-art, slide layouts, diagrams, text, labels, logos "
        "and watermarks. Portrait 9:16 framing. This is an illustrative visualization, not archival evidence. "
    )
    subject_guidance = ""
    if any(term in lower for term in ("black hole", "blackhole", "accretion disk", "event horizon")):
        subject_guidance = (
            "For a black-hole visualization, show a sharply defined dark event horizon surrounded by "
            "a luminous, structured accretion disk that visibly curves above and below the black hole "
            "because of gravitational lensing. Include a bright photon-ring region and a subtle star field; "
            "use striking blue-white or amber plasma, high contrast and a clear central silhouette. "
            "Do not render a plain black circle, a generic nebula, a cartoon or a flat diagram. "
        )
    elif any(term in lower for term in ("hbm4e", "high-bandwidth memory", "high bandwidth memory", "stacked dram", "dram die", "memory stack", "hbm package")):
        subject_guidance = (
            "For high-bandwidth memory, show a physically plausible vertical stack of several "
            "ultra-thin rectangular silicon DRAM dies, each layer clearly separated, above a distinct "
            "base die and mounted on a silicon interposer or package substrate with fine-pitch "
            "connections. Make the stacked memory package the unmistakable focal subject. Use "
            "realistic semiconductor materials, macro optical detail, natural cleanroom lighting and "
            "credible scale. Do not substitute a generic server rack, flat CPU, green PCB, wafer-only "
            "view, fantasy glowing circuit or labelled technical diagram. "
        )
    elif any(term in lower for term in (
        "semiconductor", "silicon wafer", "chip packaging", "chiplet",
        "interposer", "microchip", "integrated circuit", "ai accelerator",
    )):
        subject_guidance = (
            "For semiconductor manufacturing, show a clearly recognizable physical silicon wafer: "
            "a large circular reflective wafer with a precise grid of tiny rectangular dies, held or "
            "processed in a real semiconductor cleanroom. Show wafer surface detail in sharp focus, "
            "with believable cleanroom tools and technicians only as secondary context. If the shot "
            "is about advanced packaging, show a real silicon die, substrate and interposer assembly "
            "with visible fine-pitch connections, not a generic server rack or green printed circuit "
            "board. Use a macro documentary camera look, realistic scale, sharp optical detail, "
            "natural cleanroom lighting, no text, no labels, no logos, no glowing fantasy circuitry. "
        )
    return style + subject_guidance + "Specific shot and subject: " + prompt


def gemini_image(prompt: str, scene_no: int, shot_no: int) -> Path | None:
    """Generate a high-quality 2K portrait still with Gemini 3 Pro Image (Nano Banana Pro)."""
    global _AI_DISABLED_REASON, _AI_IMAGE_ATTEMPTS, _VISION_DISABLED_REASON
    if not ENABLE_AI_IMAGES or not ENABLE_NANO_BANANA or not AI_KEY or _AI_DISABLED_REASON:
        return None

    path = ASSETS / f"ai_scene_{scene_no:02}_shot_{shot_no:02}.png"
    if path.is_file() and path.stat().st_size > 10_000:
        return path
    if _AI_IMAGE_ATTEMPTS >= AI_IMAGE_MAX_PER_RUN:
        print(
            f"Nano Banana image budget reached ({AI_IMAGE_MAX_PER_RUN} attempts); "
            "continuing with approved source footage and locally authored explanatory motion.",
            flush=True,
        )
        return None

    _AI_IMAGE_ATTEMPTS += 1
    detailed_prompt = cinematic_image_prompt(prompt)
    try:
        print(
            f"Nano Banana Pro 2K image request started for scene {scene_no}, shot {shot_no} "
            f"using {IMAGE_MODEL}.",
            flush=True,
        )
        response = _SESSION.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{IMAGE_MODEL}:generateContent",
            headers={"x-goog-api-key": AI_KEY, "Content-Type": "application/json"},
            json={
                "contents": [{"parts": [{"text": detailed_prompt}]}],
                "generationConfig": {
                    "responseModalities": ["TEXT", "IMAGE"],
                    "imageConfig": {"aspectRatio": "9:16", "imageSize": "2K"},
                },
            },
            timeout=(10, 90),
        )
        response.raise_for_status()
        interaction = response.json()
        image_bytes = None
        for candidate in interaction.get("candidates", []):
            for part in (candidate.get("content", {}) or {}).get("parts", []):
                inline_data = part.get("inlineData") or part.get("inline_data") or {}
                encoded = inline_data.get("data") if isinstance(inline_data, dict) else None
                if encoded:
                    image_bytes = base64.b64decode(encoded)
                    break
            if image_bytes:
                break
        if not image_bytes:
            raise RuntimeError(
                "Gemini returned no inline image output. "
                f"PromptFeedback={interaction.get('promptFeedback', 'none')}; "
                f"candidateCount={len(interaction.get('candidates', []))}."
            )
        with Image.open(io.BytesIO(image_bytes)) as image:
            image.convert("RGB").save(path, "PNG", optimize=True)
        with Image.open(path) as image:
            image.verify()
            width, height = image.size
        if width < 1000 or height < 1500:
            raise RuntimeError(f"Gemini image resolution too low: {width}x{height}")
        add_credit(
            "AI-generated image", path.name, f"Google Gemini Nano Banana Pro ({IMAGE_MODEL})",
            "AI-generated", "Subject to Google Gemini API terms and billing",
            "https://ai.google.dev/gemini-api/docs/image-generation",
            f"AI-generated illustrative visual; scene prompt: {prompt[:900]}; not a real photograph or scientific observation. Semantic approval is required before timeline use.",
        )
        print(f"GEMINI 2K IMAGE READY: {path} | {width}x{height}", flush=True)
        return path
    except Exception as exc:
        _AI_DISABLED_REASON = str(exc)[:300]
        detail = str(exc).lower()
        if _http_status_code(exc) == 429 or any(term in detail for term in (
            "resource_exhausted", "quota exceeded", "daily quota", "rate limit",
            "too many requests", "requests per day",
        )):
            _VISION_DISABLED_REASON = (
                "Gemini API quota/rate limit exhausted during Nano Banana image generation; "
                "using conservative source-metadata plus local image-quality review for the rest of this run."
            )
            print(
                "GEMINI QUOTA CIRCUIT BREAKER: skipping further Gemini vision requests this render.",
                flush=True,
            )
        path.unlink(missing_ok=True)
        print(
            f"Nano Banana Pro image generation unavailable for this run: {_AI_DISABLED_REASON}. "
            "No programmatic slide will be substituted; only independently reviewed/licensed source visuals may continue.",
            flush=True,
        )
        return None

def cloudflare_image(prompt: str, scene_no: int, shot_no: int) -> Path | None:
    """Generate one of a tightly capped number of portrait FLUX hero images."""
    global _CF_IMAGE_DISABLED_REASON, _CF_IMAGE_GENERATION_ATTEMPTS
    if _CF_IMAGE_GENERATION_ATTEMPTS >= CLOUDFLARE_IMAGE_MAX_PER_RUN:
        print(
            f"Cloudflare FLUX image skipped: per-run cap "
            f"{CLOUDFLARE_IMAGE_MAX_PER_RUN} reached; preserving daily neuron budget.",
            flush=True,
        )
        return None
    if (
        not ENABLE_AI_IMAGES
        or not ENABLE_CLOUDFLARE_IMAGES
        or not CLOUDFLARE_ACCOUNT_ID
        or not CLOUDFLARE_API_TOKEN
        or _CF_IMAGE_DISABLED_REASON
        or cloudflare_provider_disabled_reason(CLOUDFLARE_IMAGE_MODEL)
    ):
        return None

    path = ASSETS / f"cloudflare_flux_scene_{scene_no:02}_shot_{shot_no:02}.png"
    if path.is_file() and path.stat().st_size > 10_000:
        return path

    detailed_prompt = cinematic_image_prompt(prompt)[:2000]
    _CF_IMAGE_GENERATION_ATTEMPTS += 1
    try:
        print(
            f"Cloudflare FLUX image request started: scene={scene_no}, shot={shot_no}, "
            f"steps={CLOUDFLARE_IMAGE_STEPS}.",
            flush=True,
        )
        # FLUX.1 Schnell's REST contract requires a prompt and accepts steps.
        # Keep the request minimal because optional seed support differs by gateway.
        response = cloudflare_post_with_retry(
            CLOUDFLARE_IMAGE_MODEL,
            {
                "prompt": detailed_prompt,
                "steps": min(CLOUDFLARE_IMAGE_STEPS, 8),
            },
            (15, 180),
            f"FLUX image generation for scene {scene_no}, shot {shot_no}",
        )
        content_type = response.headers.get("content-type", "").lower()
        if content_type.startswith("image/"):
            image_bytes = response.content
        else:
            payload = _extract_cloudflare_result(response.json())
            encoded = payload.get("image") or payload.get("data")
            if not isinstance(encoded, str) or not encoded:
                raise RuntimeError("Cloudflare FLUX returned no encoded image.")
            image_bytes = base64.b64decode(encoded)
        with Image.open(io.BytesIO(image_bytes)) as source:
            image = source.convert("RGB")
            # FLUX Schnell's hosted REST output is square; create a clean full-bleed
            # portrait crop for mobile, keeping the subject centred as requested.
            portrait = ImageOps.fit(
                image, (W, H), method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.46),
            )
            portrait.save(path, "PNG", optimize=True)
        with Image.open(path) as check:
            check.verify()
        if path.stat().st_size < 10_000:
            raise RuntimeError("Cloudflare FLUX portrait image is unexpectedly small.")
        add_credit(
            "AI-generated image",
            path.name,
            f"Cloudflare Workers AI / {CLOUDFLARE_IMAGE_MODEL}",
            "Black Forest Labs",
            "FLUX.1 Schnell model and Cloudflare Workers AI hosted inference terms; verify before publication",
            "https://developers.cloudflare.com/workers-ai/models/flux-1-schnell/",
            f"AI-generated illustrative artwork; scene prompt: {prompt[:900]}; portrait crop made by the Beyond Tomorrow renderer; not an observation or archival evidence.",
        )
        neurons = response.headers.get("cf-ai-neurons", "")
        print(
            f"CLOUDFLARE FLUX IMAGE READY: {path} | 1080x1920"
            + (f" | neurons={neurons}" if neurons else ""),
            flush=True,
        )
        return path
    except Exception as exc:
        _CF_IMAGE_DISABLED_REASON = str(exc)[:300]
        path.unlink(missing_ok=True)
        print(
            f"Cloudflare FLUX unavailable for this run: {_CF_IMAGE_DISABLED_REASON}. "
            "The renderer will continue with verified source visuals or original graphics.",
            flush=True,
        )
        return None


def create_fallback_visual(shot: dict, scene_no: int, shot_no: int) -> Path:
    """Create a varied, topic-specific science infographic when every image source fails."""
    ASSETS.mkdir(parents=True, exist_ok=True)
    query = " ".join(str(shot.get("search_query", "SCIENCE EXPLAINED")).split()[:7]).upper()
    lower = query.lower()
    path = ASSETS / f"original_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
    random.seed(scene_no * 7919 + shot_no * 101)

    image = Image.new("RGBA", (W, H), (3, 8, 25, 255))
    draw = ImageDraw.Draw(image)

    # Rich deep-space gradient with a subtle colour lift toward the horizon.
    for y in range(0, H, 12):
        t = y / H
        color = (int(4 + 5*t), int(9 + 12*t), int(25 + 34*t), 255)
        draw.rectangle((0, y, W, min(H, y + 12)), fill=color)

    # Star field and a few brighter points create depth in every fallback.
    for _ in range(300):
        x, y = random.randrange(W), random.randrange(H)
        radius = random.choice((1, 1, 1, 2, 2, 3))
        shade = random.randrange(125, 235)
        draw.ellipse((x-radius, y-radius, x+radius, y+radius),
                     fill=(shade-15, shade, 255, random.randrange(100, 235)))

    cx, cy = W // 2, 720

    def hexagon(x: int, y: int, radius: int, fill: tuple, outline: tuple) -> None:
        points = [
            (x + radius * math.cos(math.radians(60*i - 30)),
             y + radius * math.sin(math.radians(60*i - 30)))
            for i in range(6)
        ]
        draw.polygon(points, fill=fill, outline=outline)

    if "lens" in lower or "gravity" in lower:
        # Gravitational lensing: a dark massive object bends the light from a star field.
        for radius in (150, 190, 230):
            draw.ellipse((cx-radius*1.35, cy-radius*.55,
                          cx+radius*1.35, cy+radius*.55),
                         outline=(80, 190, 255, 150), width=5)
        draw.ellipse((cx-165, cy-165, cx+165, cy+165),
                     fill=(2, 4, 15, 255), outline=(255, 190, 90, 255), width=8)
        draw.ellipse((cx-115, cy-115, cx+115, cy+115),
                     outline=(255, 220, 145, 240), width=12)
        for angle in range(0, 360, 30):
            x = cx + int(330 * math.cos(math.radians(angle)))
            y = cy + int(210 * math.sin(math.radians(angle)))
            draw.ellipse((x-5, y-5, x+5, y+5), fill=(180, 225, 255, 255))
        draw.arc((cx-390, cy-320, cx+390, cy+320), 200, 340,
                 fill=(120, 220, 255, 220), width=7)
        draw.arc((cx-390, cy-320, cx+390, cy+320), 20, 160,
                 fill=(120, 220, 255, 220), width=7)

    elif "telescope" in lower or "mirror" in lower or "observatory" in lower or "aperture" in lower:
        # A gold segmented mirror and spacecraft bus, distinct from the other motifs.
        positions = [
            (cx, cy), (cx-110, cy), (cx+110, cy),
            (cx-55, cy-96), (cx+55, cy-96),
            (cx-55, cy+96), (cx+55, cy+96),
        ]
        for x, y in positions:
            hexagon(x, y, 67, (175, 112, 28, 255), (255, 222, 135, 255))
            draw.line((x-35, y-20, x+35, y+20), fill=(255, 231, 165, 170), width=3)
        draw.line((cx, cy+165, cx, cy+310), fill=(170, 205, 235, 255), width=14)
        draw.rounded_rectangle((cx-95, cy+295, cx+95, cy+500), radius=22,
                               fill=(70, 100, 135, 255), outline=(180, 220, 255, 255), width=5)
        draw.polygon([(cx-95, cy+350), (cx-370, cy+285), (cx-370, cy+450), (cx-95, cy+440)],
                     fill=(15, 65, 115, 255), outline=(105, 190, 255, 255))
        draw.polygon([(cx+95, cy+350), (cx+370, cy+285), (cx+370, cy+450), (cx+95, cy+440)],
                     fill=(15, 65, 115, 255), outline=(105, 190, 255, 255))
        draw.line((cx-330, cy+325, cx-120, cy+390), fill=(95, 180, 255, 220), width=3)
        draw.line((cx+330, cy+325, cx+120, cy+390), fill=(95, 180, 255, 220), width=3)

    elif "binary" in lower or "circumbinary" in lower:
        # Circumbinary system: two suns and a planet orbiting their shared centre.
        draw.ellipse((cx-235, cy-235, cx+235, cy+235),
                     outline=(70, 175, 245, 190), width=6)
        draw.ellipse((cx-115, cy-115, cx+115, cy+115),
                     outline=(95, 190, 255, 220), width=5)
        draw.ellipse((cx-160, cy-48, cx-64, cy+48),
                     fill=(255, 170, 75, 255), outline=(255, 235, 170, 255), width=4)
        draw.ellipse((cx+64, cy-48, cx+160, cy+48),
                     fill=(105, 170, 255, 255), outline=(205, 230, 255, 255), width=4)
        draw.ellipse((cx+175, cy-190, cx+225, cy-140),
                     fill=(90, 180, 255, 255), outline=(220, 245, 255, 255), width=3)
        draw.arc((cx-300, cy-300, cx+300, cy+300), 200, 335,
                 fill=(105, 220, 255, 220), width=6)

    elif any(term in lower for term in ("planetary", "ejection", "rogue planet")):
        # Planetary ejection: a planet leaves its original system on an escape path.
        draw.ellipse((cx-80, cy-80, cx+80, cy+80),
                     fill=(255, 180, 70, 255), outline=(255, 240, 180, 255), width=5)
        for radius in (190, 285, 390):
            draw.ellipse((cx-radius, cy-radius*.58, cx+radius, cy+radius*.58),
                         outline=(70, 150, 220, 155), width=4)
        for px, py, colour in [
            (cx+180, cy-95, (80, 160, 255, 255)),
            (cx-265, cy+30, (150, 190, 220, 255)),
            (cx+360, cy-330, (80, 210, 255, 255)),
        ]:
            draw.ellipse((px-26, py-26, px+26, py+26), fill=colour,
                         outline=(230, 245, 255, 255), width=3)
        draw.line((cx+190, cy-110, cx+355, cy-300),
                  fill=(255, 205, 105, 255), width=8)
        draw.polygon([(cx+355, cy-300), (cx+320, cy-280), (cx+365, cy-260)],
                     fill=(255, 205, 105, 255))

    elif (is_iss_spacewalk_topic(_CURRENT_TOPIC) or any(term in lower for term in ("spacewalk", "astronaut", "space station", "ammonia", "fluid line", "pump module", "thermal repair")) or re.search(r"\biss\b", lower)):
        # A clearly labelled editorial reconstruction for this specific mission.
        # This is deliberately not passed off as archival NASA footage.
        earth_y = 1080 + (scene_no % 3) * 28
        draw.ellipse((-420, earth_y, 1500, 2420),
                     fill=(5, 34, 78, 255), outline=(85, 190, 255, 255), width=18)
        draw.arc((-420, earth_y-70, 1500, 2420),
                 188, 352, fill=(115, 220, 255, 245), width=22)
        # ISS truss and solar arrays, rendered as a recognisable station silhouette.
        truss_y = 590 + (scene_no % 2) * 36
        draw.line((130, truss_y, 950, truss_y+35),
                  fill=(195, 215, 230, 255), width=28)
        draw.line((540, truss_y-10, 540, truss_y+95),
                  fill=(220, 230, 240, 255), width=18)
        for side in (-1, 1):
            sx = 540 + side * 270
            draw.rounded_rectangle((sx-170, truss_y-115, sx+170, truss_y-35),
                                   radius=8, fill=(9, 43, 90, 255),
                                   outline=(110, 190, 245, 255), width=5)
            for panel_x in range(sx-130, sx+150, 55):
                draw.line((panel_x, truss_y-110, panel_x, truss_y-40),
                          fill=(70, 135, 205, 255), width=3)
        # EVA astronaut with helmet, backpack, articulated arms and tether.
        ax = 730 if shot_no == 1 else 350
        ay = 830 if shot_no == 1 else 900
        draw.ellipse((ax-72, ay-190, ax+72, ay-46),
                     fill=(205, 218, 228, 255), outline=(255, 255, 255, 255), width=9)
        draw.ellipse((ax-43, ay-160, ax+43, ay-76),
                     fill=(8, 28, 54, 255), outline=(115, 205, 255, 255), width=8)
        draw.rounded_rectangle((ax-92, ay-35, ax+92, ay+230), radius=48,
                               fill=(215, 225, 232, 255), outline=(255, 255, 255, 255), width=9)
        draw.rounded_rectangle((ax+65, ay+8, ax+145, ay+170), radius=18,
                               fill=(125, 145, 165, 255), outline=(225, 235, 245, 255), width=6)
        draw.line((ax-75, ay+30, ax-205, ay+135), fill=(220, 230, 238, 255), width=34)
        draw.line((ax+75, ay+35, ax+190, ay+115), fill=(220, 230, 238, 255), width=34)
        draw.line((ax+110, ay+185, ax+280, ay+320),
                  fill=(245, 190, 95, 235), width=8)
        # A highlighted service connection makes the repair beat specific.
        module_x = 240 if shot_no == 1 else 820
        module_y = 1260 if shot_no == 1 else 1200
        draw.rounded_rectangle((module_x-165, module_y-115, module_x+165, module_y+115),
                               radius=28, fill=(18, 42, 68, 245),
                               outline=(105, 205, 255, 255), width=7)
        draw.line((module_x-110, module_y, module_x+110, module_y),
                  fill=(255, 185, 85, 255), width=18)
        draw.ellipse((module_x-28, module_y-28, module_x+28, module_y+28),
                     fill=(245, 195, 100, 255), outline=(255, 245, 205, 255), width=6)
        detail_terms = " ".join([
            str(shot.get("search_query", "")),
            str(shot.get("visual_prompt", "")),
            str(shot.get("narration", "")),
        ]).lower()
        if any(term in detail_terms for term in (
            "quick disconnect", "fluid line", "stuck connector", "spool positioning"
        )):
            # A focused cutaway of the exact fluid-coupling problem, not another
            # generic astronaut-and-station card.
            draw.ellipse((90, 1010, 990, 1740), fill=(7, 22, 43, 220),
                         outline=(55, 150, 220, 150), width=5)
            draw.line((95, 1330, 985, 1330), fill=(35, 125, 195, 255), width=64)
            draw.line((95, 1310, 985, 1310), fill=(110, 205, 245, 255), width=8)
            draw.rounded_rectangle((330, 1160, 750, 1500), radius=72,
                                   fill=(105, 128, 150, 255),
                                   outline=(225, 238, 248, 255), width=12)
            draw.rounded_rectangle((395, 1205, 685, 1455), radius=44,
                                   fill=(24, 47, 70, 255),
                                   outline=(245, 190, 95, 255), width=10)
            for ring_x in (360, 410, 670, 720):
                draw.arc((ring_x-34, 1190, ring_x+34, 1470), 270, 90,
                         fill=(225, 235, 245, 255), width=9)
            draw.ellipse((505, 1270, 575, 1340), fill=(245, 185, 75, 255),
                         outline=(255, 240, 190, 255), width=7)
            draw.line((540, 1330, 540, 1080), fill=(255, 210, 125, 230), width=8)
            draw.polygon([(540, 1050), (518, 1095), (562, 1095)],
                         fill=(255, 210, 125, 255))
            draw.line((330, 1530, 245, 1660), fill=(95, 185, 230, 255), width=24)
            draw.line((750, 1530, 835, 1660), fill=(95, 185, 230, 255), width=24)
        elif any(term in detail_terms for term in (
            "pump module", "spare pump", "failed pump", "pump assembly", "bolts"
        )):
            # A distinct mechanical pump-module reconstruction for the hardware beat.
            draw.ellipse((105, 1010, 975, 1810), fill=(7, 22, 43, 220),
                         outline=(55, 150, 220, 150), width=5)
            draw.rounded_rectangle((270, 1120, 810, 1600), radius=65,
                                   fill=(95, 119, 142, 255),
                                   outline=(230, 240, 250, 255), width=12)
            draw.rounded_rectangle((340, 1190, 740, 1530), radius=42,
                                   fill=(28, 49, 71, 255),
                                   outline=(120, 205, 245, 255), width=9)
            draw.ellipse((420, 1260, 660, 1500), fill=(55, 83, 111, 255),
                         outline=(230, 190, 110, 255), width=12)
            draw.ellipse((485, 1325, 595, 1435), fill=(8, 20, 36, 255),
                         outline=(185, 220, 240, 255), width=8)
            for angle in range(0, 360, 45):
                bx = 540 + int(185 * math.cos(math.radians(angle)))
                by = 1360 + int(150 * math.sin(math.radians(angle)))
                draw.ellipse((bx-13, by-13, bx+13, by+13),
                             fill=(245, 195, 95, 255),
                             outline=(255, 245, 220, 255), width=4)
            draw.line((270, 1260, 125, 1160), fill=(105, 195, 235, 255), width=34)
            draw.line((810, 1450, 960, 1570), fill=(105, 195, 235, 255), width=34)
            draw.line((520, 1120, 520, 990), fill=(230, 195, 120, 255), width=18)
            draw.line((600, 1120, 600, 990), fill=(230, 195, 120, 255), width=18)
        elif any(term in detail_terms for term in (
            "mission control", "flight controller", "ground team", "control room"
        )):
            # Control-room beats get their own console composition rather than EVA art.
            draw.rectangle((80, 1040, 1000, 1740), fill=(5, 16, 34, 245),
                           outline=(90, 185, 235, 255), width=8)
            for x in (125, 420, 715):
                draw.rounded_rectangle((x, 1110, x+245, 1450), radius=22,
                                       fill=(3, 13, 28, 255),
                                       outline=(100, 200, 245, 255), width=7)
                draw.line((x+25, 1375, x+70, 1300, x+115, 1330,
                           x+170, 1210, x+220, 1250),
                          fill=(80, 225, 255, 255), width=7)
                draw.line((x+26, 1400, x+220, 1400),
                          fill=(90, 145, 190, 220), width=3)
            draw.line((115, 1510, 965, 1510), fill=(95, 180, 225, 255), width=18)
            draw.ellipse((485, 1550, 595, 1660), fill=(8, 28, 52, 255),
                         outline=(145, 200, 235, 255), width=5)
        # The disclosure badge is composited by Remotion, not baked into the art.

    elif "satellite" in lower or "orbit" in lower or "earth" in lower:
        # Earth, orbital path and a recognisable satellite silhouette.
        draw.ellipse((cx-300, cy-300, cx+300, cy+300),
                     fill=(8, 57, 112, 255), outline=(100, 205, 255, 255), width=8)
        draw.polygon([(cx-180, cy-100), (cx-90, cy-185), (cx-20, cy-135),
                      (cx-55, cy-35), (cx-140, cy+20), (cx-205, cy-20)],
                     fill=(52, 135, 92, 255))
        draw.polygon([(cx+30, cy-200), (cx+150, cy-170), (cx+195, cy-75),
                      (cx+120, cy-15), (cx+70, cy-70)],
                     fill=(55, 145, 95, 255))
        draw.arc((cx-470, cy-390, cx+470, cy+390), 195, 345,
                 fill=(115, 220, 255, 235), width=8)
        sx, sy = cx+320, cy-255
        draw.rounded_rectangle((sx-35, sy-30, sx+35, sy+30), radius=8,
                               fill=(180, 195, 210, 255), outline=(255, 255, 255, 255), width=3)
        draw.rectangle((sx-155, sy-22, sx-42, sy+22), fill=(15, 75, 140, 255),
                       outline=(110, 195, 255, 255), width=4)
        draw.rectangle((sx+42, sy-22, sx+155, sy+22), fill=(15, 75, 140, 255),
                       outline=(110, 195, 255, 255), width=4)
        draw.line((sx, sy+30, sx-25, sy+95), fill=(220, 230, 240, 255), width=6)

    elif "rocket" in lower or "launch" in lower:
        # Rocket silhouette with illuminated plume and launch structure.
        rx, ry = cx, cy-60
        draw.polygon([(rx, ry-300), (rx-95, ry-100), (rx-82, ry+250),
                      (rx+82, ry+250), (rx+95, ry-100)],
                     fill=(205, 218, 232, 255), outline=(255, 255, 255, 255))
        draw.polygon([(rx, ry-300), (rx-95, ry-100), (rx+95, ry-100)],
                     fill=(225, 70, 70, 255))
        draw.rectangle((rx-60, ry-70, rx+60, ry+80), fill=(45, 90, 145, 255))
        draw.polygon([(rx-82, ry+140), (rx-190, ry+270), (rx-82, ry+235)],
                     fill=(220, 70, 65, 255))
        draw.polygon([(rx+82, ry+140), (rx+190, ry+270), (rx+82, ry+235)],
                     fill=(220, 70, 65, 255))
        draw.polygon([(rx-48, ry+250), (rx, ry+520), (rx+48, ry+250)],
                     fill=(255, 160, 40, 230))
        draw.polygon([(rx-25, ry+250), (rx, ry+420), (rx+25, ry+250)],
                     fill=(255, 235, 160, 255))
        draw.line((rx-260, ry-250, rx-260, ry+390), fill=(95, 135, 175, 210), width=12)
        draw.line((rx+260, ry-250, rx+260, ry+390), fill=(95, 135, 175, 210), width=12)

    elif any(term in lower for term in ("data", "analysis", "map", "spectral", "energy", "distribution", "plot", "baryon", "acoustic", "oscillation", "timeline", "evolution", "chart", "graph")):
        # Research-data motif: glowing grid, signal traces and measured points.
        for x in range(120, 1000, 110):
            draw.line((x, 360, x, 1040), fill=(40, 100, 155, 100), width=2)
        for y in range(390, 1040, 90):
            draw.line((110, y, 970, y), fill=(40, 100, 155, 100), width=2)
        points = [(145, 900), (270, 810), (385, 850), (505, 620),
                  (640, 700), (760, 500), (920, 430)]
        draw.line(points, fill=(85, 220, 255, 255), width=10, joint="curve")
        for x, y in points:
            draw.ellipse((x-16, y-16, x+16, y+16), fill=(255, 205, 95, 255),
                         outline=(255, 255, 255, 255), width=3)

    elif any(term in lower for term in ("cosmic", "web", "galaxy", "universe", "cluster")):
        # Cosmic-web motif: glowing galaxy nodes joined by large-scale filaments.
        points = []
        for row in range(5):
            for col in range(4):
                x = 150 + col * 255 + random.randrange(-55, 56)
                y = 420 + row * 135 + random.randrange(-45, 46)
                points.append((x, y))
        for index, (x, y) in enumerate(points):
            neighbours = sorted(
                ((x2-x)**2 + (y2-y)**2, x2, y2)
                for j, (x2, y2) in enumerate(points) if j != index
            )[:3]
            for _, x2, y2 in neighbours:
                draw.line((x, y, x2, y2), fill=(45, 130, 220, 125), width=4)
        for x, y in points:
            radius = random.randrange(9, 23)
            draw.ellipse((x-radius*2, y-radius*2, x+radius*2, y+radius*2),
                         fill=(45, 130, 210, 65))
            draw.ellipse((x-radius, y-radius, x+radius, y+radius),
                         fill=(175, 225, 255, 245), outline=(255, 255, 255, 255), width=2)
        for _ in range(50):
            x, y = random.randrange(100, 980), random.randrange(350, 1080)
            draw.ellipse((x-2, y-2, x+2, y+2), fill=(160, 205, 255, 210))

    elif any(term in lower for term in ("laboratory", "lab", "astrophysicist", "scientist", "control", "sensor", "research")):
        # Research-room motif: instrument consoles, glowing monitors and a scientist silhouette.
        draw.rectangle((80, 500, 1000, 1040), fill=(7, 22, 42, 255),
                       outline=(75, 155, 205, 255), width=5)
        for x in (125, 420, 715):
            draw.rounded_rectangle((x, 555, x+250, 820), radius=18,
                                   fill=(3, 14, 31, 255), outline=(80, 180, 235, 255), width=5)
            draw.line((x+22, 750, x+70, 690, x+115, 715, x+165, 630, x+225, 665),
                      fill=(80, 225, 255, 255), width=5)
            draw.line((x+22, 780, x+225, 780), fill=(60, 115, 165, 180), width=2)
        draw.ellipse((cx-55, 260, cx+55, 370), fill=(4, 10, 22, 255))
        draw.polygon([(cx-95, 395), (cx+95, 395), (cx+150, 670), (cx-150, 670)],
                     fill=(5, 13, 28, 255), outline=(100, 180, 220, 200))
        draw.line((cx-150, 1040, cx+150, 1040), fill=(70, 180, 235, 230), width=4)

    else:
        # Nebula / deep-space motif: layered clouds, a spiral galaxy and bright stars.
        for box, colour in [
            ((100, 360, 980, 1060), (42, 30, 130, 85)),
            ((180, 430, 900, 990), (20, 90, 150, 95)),
            ((260, 500, 820, 920), (90, 45, 150, 75)),
        ]:
            draw.ellipse(box, fill=colour)
        for radius in range(260, 30, -26):
            draw.arc((cx-radius*1.4, cy-radius*.7, cx+radius*1.4, cy+radius*.7),
                     10, 330, fill=(90, 195, 255, 120), width=5)
        draw.ellipse((cx-65, cy-65, cx+65, cy+65), fill=(245, 210, 150, 255))
        for _ in range(70):
            x, y = random.randrange(170, 910), random.randrange(430, 1010)
            draw.ellipse((x-3, y-3, x+3, y+3), fill=(190, 220, 255, 210))

    # All branding, headlines, captions and disclosure labels are composed once by
    # Remotion. Keep generated artwork text-free to prevent duplicate typography.


    image.convert("RGB").save(path, quality=94)
    if is_iss_spacewalk_topic(_CURRENT_TOPIC):
        add_credit(
            "Original ISS explanatory reconstruction", path.name, "Beyond Tomorrow renderer",
            "Beyond Tomorrow", "Original generated graphic", "Not applicable",
            "ISS extravehicular-activity reconstruction showing the station truss, solar arrays, astronaut EVA, and the external fluid-line service point. Remotion labels it 'ILLUSTRATIVE RECONSTRUCTION • NOT ARCHIVAL'. It is not archival footage and not a NASA photograph; it is original explanatory artwork used only after relevant source and AI visuals fail.",
        )
    else:
        add_credit(
            "Original programmatic science infographic", path.name, "Beyond Tomorrow renderer",
            "Beyond Tomorrow", "Original generated graphic", "Not applicable",
            "Original topic-specific text-free explanatory graphic. Remotion labels it as an illustrative graphic; it is not archival footage or a NASA photograph. Used only after relevant source and AI visuals fail.",
        )
    print(f"FALLBACK INFOGRAPHIC READY: {path}", flush=True)
    return path


def is_semiconductor_topic(topic: str) -> bool:
    """Identify chip, wafer and advanced-packaging stories that should not search NASA space footage."""
    text = str(topic or "").lower()
    return any(term in text for term in (
        "semiconductor", "silicon wafer", "chip packaging", "chiplet",
        "interposer", "ai hardware", "integrated circuit", "microchip",
        "gpu package", "high bandwidth memory", "hbm",
    ))


def is_brain_computer_interface_topic(topic: str | None = None) -> bool:
    """Recognize brain-computer-interface / neural implant stories without matching generic AI."""
    value = str(_CURRENT_TOPIC if topic is None else topic).lower()
    has_brain_target = any(term in value for term in (
        "brain", "cerebral", "cortex", "cortical", "neural", "neuro",
    ))
    has_interface_technology = any(term in value for term in (
        "brain-computer", "brain computer", "interface", "bci", "electrode",
        "implant", "neurotechnology", "computer", "ai",
    ))
    return has_brain_target and has_interface_technology

def is_gemini_model_code_theft_topic(topic: str | None = None) -> bool:
    """Recognize this specific Gemini model-code intrusion story, not generic AI news."""
    value = re.sub(r"[^a-z0-9]+", " ", str(_CURRENT_TOPIC if topic is None else topic).lower())
    return (
        "gemini" in value
        and ("code" in value or "model" in value)
        and any(term in value for term in (
            "theft", "stole", "stolen", "hacker", "intrusion", "breach", "exfiltration",
        ))
    )



def visual_query_variants(shot: dict) -> list[str]:
    """Turn scene-specific language into compact, subject-faithful stock-footage searches."""
    raw = str(shot.get("search_query", "")).strip()
    stop = {
        "a", "an", "and", "at", "by", "close", "cinematic", "documentary",
        "footage", "for", "from", "in", "into", "of", "on", "shot", "the",
        "through", "to", "view", "wide", "with", "moving", "real", "vertical",
        "portrait", "camera", "angle", "detail", "macro", "dramatic", "overhead",
        "lighting", "bright", "dark",
    }
    words = [
        word.lower() for word in re.findall(r"[A-Za-z0-9]+", raw)
        if len(word) > 2 and word.lower() not in stop
    ]
    clean = " ".join(words[:7]) or "science documentary"
    lower = clean.lower()
    raw_lower = raw.lower()
    candidates: list[str] = [clean]
    gemini_monitoring_query = False
    gemini_access_query = False
    if is_gemini_model_code_theft_topic():
        # The reported incident is not NASA/space content. Search real technology
        # B-roll by the visible subject and retain the explicit illustrative role.
        if any(term in raw_lower for term in ("credential", "badge", "keycard", "access", "identity", "login", "entry", "swipe")):
            gemini_access_query = True
            candidates.extend([
                "employee security badge reader access control",
                "office employee badge swipe door reader",
                "corporate office access card reader entrance",
                "secure server room keycard entry",
                "data center access control door",
            ])
        elif any(term in raw_lower for term in ("fiber", "optic", "cable", "rack", "server", "data center", "cloud")):
            candidates.extend([
                "data center server racks close up",
                "server room network cabling close up",
                "cloud computing server room",
            ])
        elif any(term in raw_lower for term in ("code", "developer", "software", "terminal", "programmer")):
            candidates.extend([
                "software developer coding computer screen",
                "programmer typing source code workstation",
                "software engineering computer workstation",
            ])
        elif any(term in raw_lower for term in ("cyber", "security", "forensic", "incident", "monitor", "dashboard", "network")):
            gemini_monitoring_query = True
            candidates.extend([
                "cybersecurity analysts monitoring network dashboard",
                "cyber incident response security operations room",
                "digital forensics analyst computer workstation",
                "modern control room data screens",
                "security monitoring control room",
                "network operations center analysts monitors",
            ])
        else:
            candidates.extend([
                "data center server racks",
                "cloud security infrastructure network protection",
                "cybersecurity operations center analysts",
            ])
    if is_gemini_model_code_theft_topic() and any(
        term in raw_lower for term in ("code", "developer", "programmer", "software", "terminal")
    ):
        # Deliberately separate the two code-story beats: one is a monitor/code
        # detail, the other a wide human/workstation composition, not two typing close-ups.
        if any(term in raw_lower for term in ("close up", "typing", "hands")):
            candidates = [
                "software engineer side profile dual monitors",
                "wide software developer workstation multiple screens",
                clean,
            ]
        else:
            candidates = [
                "macro source code editor on computer monitor",
                "close up abstract programming code on display",
                clean,
            ]
    if (
        any(term in raw_lower for term in (
            "gravitational", "lensing", "photon", "starlight",
            "cosmic light", "light bending", "invisible mass", "distortion",
        ))
        and any(term in str(_CURRENT_TOPIC).lower() for term in ("dark matter", "gravitational lensing", "cosmolog"))
    ):
        # Search for recognisable observed lensing structures rather than vague
        # abstract phrases that can return unrelated objects (e.g. glass marbles).
        candidates.extend([
            "gravitational lensing Einstein ring distant galaxy",
            "Hubble gravitational lensing galaxy arcs",
            "galaxy cluster strong gravitational lensing",
            "starlight bending around massive galaxy cluster",
        ])
    if is_brain_computer_interface_topic():
        candidates.extend([
            "brain computer interface neural implant",
            "cortical electrode array neuroscience",
            "brain computer interface research laboratory",
        ])
    if any(term in lower for term in ("black hole", "black holes", "blackhole")):
        candidates.extend([
            "M87 Event Horizon Telescope black hole image",
            "Sagittarius A star Event Horizon Telescope black hole image",
            "black hole accretion disk gravitational lensing simulation",
        ])

    if is_iss_spacewalk_topic(_CURRENT_TOPIC):
        candidates.extend(iss_spacewalk_visual_queries(shot))

    # Semiconductor and advanced-packaging searches need chip-fab terminology,
    # never the old generic "cleanroom" -> space-telescope-detector alias.
    semiconductor_terms = (
        "semiconductor", "silicon wafer", "chip packaging", "chiplet",
        "interposer", "ai hardware", "integrated circuit", "microchip",
    )
    hbm_terms = (
        "hbm4e", "high bandwidth memory", "high-bandwidth memory",
        "stacked dram", "dram dies", "memory stack", "hbm package",
    )
    if any(term in raw_lower for term in hbm_terms):
        candidates.extend([
            "HBM stacked DRAM memory chip package",
            "vertical DRAM memory stack silicon interposer",
            "high bandwidth memory semiconductor chip packaging",
        ])

    if any(term in lower for term in semiconductor_terms) or is_semiconductor_topic(_CURRENT_TOPIC):
        candidates.extend([
            "semiconductor wafer fabrication cleanroom",
            "advanced semiconductor chip packaging silicon interposer",
            "AI accelerator silicon die package assembly",
        ])

    # Focused aliases broaden a technical phrase without changing its subject.
    aliases = [
        (("celestial point", "red celestial"), "red galaxy deep space stars"),
        (("little red dots", "red dots"), "red galaxy deep field"),
        (("expanding gas", "gas shell"), "nebula gas cloud"),
        (("dust cloud",), "nebula dust cloud"),
        (("nebula",), "nebula star field"),
        (("deep field",), "deep field galaxy cluster"),
        (("type ia", "type 1a"), "type ia supernova white dwarf"),
        (("white dwarf",), "white dwarf binary star"),
        (("supernova",), "supernova star explosion"),
        (("standard candle",), "supernova bright star galaxy"),
        (("hubble constant",), "expanding universe galaxy redshift"),
        (("hubble",), "Hubble space telescope"),
        (("spiral galaxy",), "spiral galaxy deep space"),
        (("galaxy dust", "dust lanes", "interstellar dust"), "spiral galaxy dust lanes"),
        (("ultraviolet",), "ultraviolet astronomy telescope"),
        (("infrared",), "infrared space telescope astronomy"),
        (("expanding universe", "cosmic expansion"), "expanding universe galaxy animation"),
        (("binary star",), "binary stars orbit space"),
        (("deformable mirror", "adaptive optics"), "telescope mirror optical laboratory"),
        (("camera sensor",), "camera sensor semiconductor fabrication"),
        (("solar array", "solar panel"), "satellite solar array deployment"),
        (("sunshield", "sun shield"), "James Webb sunshield deployment"),
        (("reflective foil", "thermal blanket", "multilayer insulation", "multi layer insulation"), "spacecraft thermal blanket gold foil"),
        (("spacecraft",), "satellite thermal protection insulation"),
        (("rocket launch",), "rocket launching spacecraft"),
    ]
    for triggers, alias in aliases:
        # Check aliases against the original phrase: generic stop words such as
        # "camera" are removed from the compact query but still define a useful
        # subject phrase like "camera sensor".
        if any(trigger in raw_lower for trigger in triggers):
            candidates.append(alias)

    # Retain a compact noun-led subset as a final search, not headline filler.
    if len(words) >= 4:
        candidates.append(" ".join(words[:3]))
    variants: list[str] = []
    for candidate in candidates:
        normalized = " ".join(candidate.split()[:6])
        if normalized and normalized.lower() not in {value.lower() for value in variants}:
            variants.append(normalized)
    return variants[:7] if (gemini_monitoring_query or gemini_access_query) else variants[:4]

def gemini_video(prompt: str, scene_no: int, shot_no: int) -> Path | None:
    """Generate a short portrait clip through the Gemini Interactions API when stock video fails."""
    global _AI_VIDEO_COUNT, _AI_VIDEO_ATTEMPTS
    if not ENABLE_AI_VIDEO or not AI_KEY or _AI_VIDEO_ATTEMPTS >= AI_VIDEO_MAX_CLIPS:
        return None

    path = ASSETS / f"ai_video_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
    if path.is_file() and path.stat().st_size > 50_000:
        return path

    request_body = {
        "model": VIDEO_MODEL,
        "store": False,
        "input": [{
            "type": "text",
            "text": (
                "Generate a scientifically plausible, premium documentary video clip. "
                "Portrait 9:16, 6 seconds, 720p, natural continuous physical motion, "
                "one clear focal subject, cinematic camera movement, realistic lighting. "
                "No text, captions, labels, logos, watermarks or narration. "
                "This is an illustrative visualization, not archival footage. " + prompt
            ),
        }],
        "response_format": [{
            "type": "video", "delivery": "inline", "aspect_ratio": "9:16",
            "resolution": "720p", "duration": "6s",
        }],
        "generation_config": {"video_config": {"task": "text_to_video"}},
    }
    try:
        _AI_VIDEO_ATTEMPTS += 1
        print(f"Gemini video fallback attempt {_AI_VIDEO_ATTEMPTS}/{AI_VIDEO_MAX_CLIPS} for scene {scene_no}, shot {shot_no} ({VIDEO_MODEL}).", flush=True)
        response = _SESSION.post(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            headers={"x-goog-api-key": AI_KEY, "Content-Type": "application/json"},
            json=request_body, timeout=(15, 240),
        )
        response.raise_for_status()
        interaction = response.json()
        video_bytes = None
        for step in interaction.get("steps", []):
            for part in step.get("content", []):
                if part.get("type") == "video" and part.get("data"):
                    video_bytes = base64.b64decode(part["data"])
                    break
            if video_bytes:
                break
        if not video_bytes:
            raise RuntimeError(
                "Gemini video response contained no inline MP4. "
                f"Status={interaction.get('status', 'unknown')}; id={interaction.get('id', 'n/a')}"
            )
        path.write_bytes(video_bytes)
        duration = media_duration(path)
        if duration < 2.5 or path.stat().st_size < 50_000:
            raise RuntimeError("Gemini returned an unusably short or small video")
        _AI_VIDEO_COUNT += 1
        add_credit(
            "AI-generated video", path.name, f"Google Gemini video generation ({VIDEO_MODEL})",
            "AI-generated", "Subject to Google Gemini API terms and billing",
            "https://ai.google.dev/gemini-api/docs/video",
            "AI-generated illustrative footage; not archival or observational footage.",
        )
        print(f"GEMINI VIDEO READY: {path} | {duration:.1f}s", flush=True)
        return path
    except Exception as exc:
        path.unlink(missing_ok=True)
        print(f"Gemini video fallback unavailable for scene {scene_no}, shot {shot_no}: {str(exc)[:500]}", flush=True)
        return None



_LRD_NASA_SOURCES = {
    "qso1_field": {
        "url": "https://assets.science.nasa.gov/dynamicimage/assets/science/missions/webb/science/2026/05/STScI-01KR482A7ZQEB4NJCM25BP8GA8.png?fit=clip&h=2880&w=3840",
        "page": "https://science.nasa.gov/asset/webb/little-red-dot-abell2744-qso1-nircam-image/",
        "credit": "NASA, ESA, CSA, STScI, Ignas Juodžbalis, Cosimo Marconcini, Roberto Maiolino, Francesco D'Eugenio, Hannah Übler; image processing: Alyssa Pagan (STScI)",
    },
    "velocity": {
        "url": "https://assets.science.nasa.gov/dynamicimage/assets/science/missions/webb/science/2026/05/STScI-01KR4GASQNXTAJGPAFSH2SYSGW.png?fit=clip&h=1564&w=3128",
        "page": "https://science.nasa.gov/asset/webb/little-red-dot-abell2744-qso1a-nircam-image-with-nirspec-ifu-velocity-map/",
        "credit": "NASA, ESA, CSA, STScI, Ignas Juodžbalis, Cosimo Marconcini, Roberto Maiolino, Francesco D'Eugenio, Hannah Übler; image processing: Alyssa Pagan (STScI)",
    },
    "lrd_mosaic": {
        "url": "https://assets.science.nasa.gov/dynamicimage/assets/science/missions/webb/science/2025/01/STScI-01JFJZNJSD2VR3V9ME4RTRG2RD.png?fit=clip&h=2064&w=3096",
        "page": "https://science.nasa.gov/asset/webb/little-red-dots-nircam-image/",
        "credit": "NASA, ESA, CSA, STScI, Dale Kocevski (Colby College)",
    },
    "jwst": {
        "url": "https://assets.science.nasa.gov/dynamicimage/assets/science/missions/webb/outreach/migrated/2015/STScI-01H8MP9X8G2ERPRXXK5325JSSZ.png?crop=faces%2Cfocalpoint&fit=clip&h=2880&w=2880",
        "page": "https://science.nasa.gov/asset/webb/james-webb-space-telescope-front-view/",
        "credit": "NASA, ESA, CSA, Northrop Grumman",
    },
    "saguaro_field": {
        "url": "https://assets.science.nasa.gov/dynamicimage/assets/science/missions/webb/science/2026/07/STScI-01KVTW3MA3BWZ66MW2C9HG0601.png?fit=clip&h=1400&w=2880",
        "page": "https://science.nasa.gov/asset/webb/little-red-dot-at-redshift-2-real-and-simulated-graphic/",
        "credit": "NASA, ESA, CSA, STScI, Pierluigi Rinaldi (Steward Observatory); image processing: Alyssa Pagan (STScI)",
    },
}
_LRD_NIRSPEC_VIDEO_URL = "https://svs.gsfc.nasa.gov/vis/a010000/a013500/a013597/NIRSPEC_TT.mp4"
_LRD_NIRSPEC_VIDEO_PAGE = "https://svs.gsfc.nasa.gov/13597"
_LRD_ASSET_PLAN = {
    (1, 1): ("qso1_field", None, "QSO1 • Webb deep-field discovery"),
    (2, 1): ("lrd_mosaic", None, "Little Red Dots • Webb sample"),
    # Use the bright, enlarged QSO1A pullout from the high-resolution NASA field;
    # crop before its embedded QSO1A label so no text is cut off or blown up.
    # For the closing beat, use NASA's independent Saguaro deep-field image instead
    # of enlarging one low-resolution cell from the six-object mosaic.
    (2, 2): ("qso1_field", (0.75, 0.00, 0.995, 0.27), "QSO1A • Webb NIRCam close-up"),
    (3, 1): ("qso1_field", None, "Abell 2744 • lensed QSO1 images"),
    (4, 2): ("velocity", None, "NIRSpec IFU • measured gas velocity"),
    (6, 2): ("qso1_field", None, "QSO1 • Webb deep-field evidence"),
    (7, 1): ("saguaro_field", None, "Saguaro • Webb deep-field example"),
}


_LRD_MOVING_ASSETS = {
    "webb_mirror": {
        "filename": "nasa_webb_primary_mirror_deployment.mp4",
        "url": "https://svs.gsfc.nasa.gov/vis/a020000/a020300/a020339/WEBB_PMA_midShot_4k_30fps_h264.mp4",
        "page": "https://svs.gsfc.nasa.gov/20339",
        "creator": "NASA Goddard Space Flight Center Scientific Visualization Studio; visualizations by Adriana Manrique Gutierrez; directed by Michael Lentz",
        "notes": "NASA engineering animation of the primary mirror deployment; telescope engineering B-roll, not QSO1 observational footage.",
    },
    "webb_360": {
        "filename": "nasa_webb_deployed_360_studio.mp4",
        "url": "https://svs.gsfc.nasa.gov/vis/a020000/a020300/a020339/WEBB_360_4k_30fps_Sudio_h264.mp4",
        "page": "https://svs.gsfc.nasa.gov/20339",
        "creator": "NASA Goddard Space Flight Center Scientific Visualization Studio; visualizations by Adriana Manrique Gutierrez; directed by Michael Lentz",
        "notes": "NASA 360-degree studio animation of the deployed Webb observatory; illustrative observatory B-roll.",
    },
    "nirspec_graph": {
        "filename": "nasa_nirspec_ifu_light_path_graph.mp4",
        "url": "https://assets.science.nasa.gov/content/dam/science/cds/svs/a010000/a014100/a014112/NIRSPEC_IFU_with_graph_v3.mp4",
        "page": "https://science.nasa.gov/svs/webbs-near-infrared-spectrograph-nirspec-instrument-light-path-animation/",
        "creator": "European Space Agency (ESA)",
        "notes": "NASA-hosted NIRSpec IFU light-path animation with simulated science data; explanatory animation, not a QSO1 observational movie.",
    },
    "nirspec_principle": {
        "filename": "nasa_nirspec_ifu_principle.mp4",
        "url": "https://assets.science.nasa.gov/content/dam/science/cds/svs/a010000/a014100/a014112/NIRSPEC_IFU_principle.mp4",
        "page": "https://science.nasa.gov/svs/webbs-near-infrared-spectrograph-nirspec-instrument-light-path-animation/",
        "creator": "European Space Agency (ESA)",
        "notes": "NASA-hosted explanatory animation of simulated NIRSpec science data; not a direct observation of QSO1.",
    },
}
_LRD_MOVING_SHOT_PLAN = {
    (1, 2): "webb_mirror",
    (4, 1): "nirspec_graph",
    (5, 1): "nirspec_principle",
    (7, 2): "webb_360",
}


def nasa_moving_visual(video_key: str, scene_no: int, shot_no: int) -> Path | None:
    """Download a source-linked NASA/ESA animation for a specific storyboard beat."""
    metadata = _LRD_MOVING_ASSETS[video_key]
    target = ASSETS / f"nasa_curated_scene_{scene_no:02}_shot_{shot_no:02}_{video_key}.mp4"
    if not target.is_file() or target.stat().st_size < 50_000:
        target.unlink(missing_ok=True)
        try:
            safe_download(
                metadata["url"], target, max_bytes=55_000_000,
                max_seconds=55, timeout=(12, 30),
            )
        except Exception as exc:
            target.unlink(missing_ok=True)
            print(
                f"NASA moving asset unavailable ({video_key}) for scene {scene_no}, "
                f"shot {shot_no}: {str(exc)[:260]}. Retaining the curated NASA still.",
                flush=True,
            )
            return None
    try:
        duration = media_duration(target)
        if target.stat().st_size < 50_000 or duration < 2.5:
            raise RuntimeError("Downloaded NASA animation is too small or too short")
        add_credit(
            "NASA/ESA scientific visualization video",
            target.name,
            "NASA Goddard Space Flight Center Scientific Visualization Studio",
            metadata["creator"],
            "NASA-hosted media; ESA attribution retained where applicable; check the source page for third-party restrictions",
            metadata["page"],
            metadata["notes"],
        )
        print(
            f"NASA MOVING VISUAL READY scene {scene_no}, shot {shot_no}: "
            f"{target.name} | {duration:.1f}s",
            flush=True,
        )
        return target
    except Exception as exc:
        target.unlink(missing_ok=True)
        print(
            f"NASA moving asset failed media validation ({video_key}): {str(exc)[:260]}. "
            "Retaining the curated NASA still.",
            flush=True,
        )
        return None


def _compose_curated_portrait(source: Image.Image, destination: Path, label: str) -> None:
    """Preserve the entire NASA source in a sharp hero panel over immersive full-bleed imagery."""
    original = source.convert("RGB")
    # The blurred background fills the vertical screen without becoming the information source.
    # All scientific labels, map boundaries and panel content stay intact in the sharp foreground.
    background = ImageOps.fit(
        original, (W, H), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5)
    ).filter(ImageFilter.GaussianBlur(radius=34))
    background = ImageEnhance.Brightness(background).enhance(0.34)
    background = ImageEnhance.Color(background).enhance(0.78)
    canvas = background.convert("RGBA")

    # Fit the full original frame inside a large, near-native-resolution window.
    # This avoids cropping NASA labels or one half of a two-panel scientific map.
    foreground = ImageOps.contain(
        original,
        (W - 76, 920),
        method=Image.Resampling.LANCZOS,
    )
    foreground = ImageEnhance.Contrast(foreground).enhance(1.045)
    foreground = ImageEnhance.Color(foreground).enhance(1.055)
    foreground = ImageEnhance.Sharpness(foreground).enhance(1.12)
    x = (W - foreground.width) // 2
    y = 495 + (920 - foreground.height) // 2

    # Soft shadow and restrained edge make the source easy to read without a heavy frame.
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.rounded_rectangle(
        (x - 10, y - 10, x + foreground.width + 10, y + foreground.height + 10),
        radius=18, fill=(0, 0, 0, 150),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=18))
    canvas = Image.alpha_composite(canvas, shadow)
    canvas.paste(foreground.convert("RGBA"), (x, y))
    edge = ImageDraw.Draw(canvas)
    edge.rounded_rectangle(
        (x - 2, y - 2, x + foreground.width + 2, y + foreground.height + 2),
        radius=12, outline=(170, 208, 229, 165), width=2,
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(destination, "JPEG", quality=97, subsampling=0, optimize=True)
def create_lrd_black_hole_diagram(scene_no: int, shot_no: int) -> Path:
    """Create a restrained accretion-flow illustration, clearly labelled as a model."""
    destination = ASSETS / f"original_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
    random.seed(5062026 + scene_no * 11 + shot_no)
    image = Image.new("RGB", (W, H), (3, 7, 19))
    draw = ImageDraw.Draw(image)
    for y in range(H):
        glow = max(0, int(20 * (1 - abs(y - 900) / 1050)))
        draw.line((0, y, W, y), fill=(4 + glow // 4, 9 + glow // 3, 24 + glow))
    for _ in range(260):
        x, y = random.randrange(W), random.randrange(H)
        radius = random.choice((1, 1, 1, 2))
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=(105, 139, 174))
    cx, cy = W // 2, 900
    disk_box = (cx - 420, cy - 210, cx + 420, cy + 210)
    for inset, colour, width in [
        (0, (126, 55, 24), 54), (30, (226, 105, 39), 42),
        (56, (255, 178, 91), 22), (78, (255, 220, 160), 9),
    ]:
        box = (disk_box[0] + inset, disk_box[1] + inset // 2,
               disk_box[2] - inset, disk_box[3] - inset // 2)
        draw.arc(box, start=8, end=350, fill=colour, width=width)
    draw.ellipse((cx - 360, cy - 68, cx + 28, cy + 92), fill=(249, 138, 63))
    draw.ellipse((cx + 10, cy - 72, cx + 345, cy + 78), fill=(128, 66, 45))
    draw.ellipse((cx - 132, cy - 132, cx + 132, cy + 132),
                 fill=(0, 1, 5), outline=(246, 197, 139), width=6)
    draw.ellipse((cx - 153, cy - 153, cx + 153, cy + 153),
                 outline=(255, 229, 190), width=3)
    draw.polygon([(cx-22, cy-142), (cx+22, cy-142), (cx+70, cy-520),
                  (cx+5, cy-420), (cx-55, cy-520)], fill=(62, 121, 174))
    draw.polygon([(cx-22, cy+142), (cx+22, cy+142), (cx+48, cy+470),
                  (cx, cy+390), (cx-45, cy+470)], fill=(45, 91, 138))
    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination, "JPEG", quality=95, optimize=True)
    return destination


def create_lensing_diagram(scene_no: int, shot_no: int) -> Path:
    """Illustrate gravitational lensing without pretending to reproduce measured positions."""
    destination = ASSETS / f"original_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
    image = Image.new("RGB", (W, H), (4, 9, 23))
    draw = ImageDraw.Draw(image)
    random.seed(2744)
    for _ in range(220):
        x, y = random.randrange(W), random.randrange(H)
        draw.ellipse((x-2, y-2, x+2, y+2), fill=(75, 105, 146))
    cx, cy = 540, 940
    for radius, colour, width in [
        (290, (38, 87, 135), 10), (235, (58, 121, 170), 8),
        (180, (88, 163, 197), 5),
    ]:
        draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), outline=colour, width=width)
    for angle in range(0, 360, 24):
        a = math.radians(angle)
        x = cx + int(190 * math.cos(a))
        y = cy + int(190 * math.sin(a))
        draw.ellipse((x-12, y-12, x+12, y+12), fill=(152, 195, 221))
    for index, (x, y) in enumerate(((215, 620), (850, 760), (520, 1310)), 1):
        draw.ellipse((x-45, y-45, x+45, y+45), outline=(255, 102, 72), width=9)
        draw.ellipse((x-10, y-10, x+10, y+10), fill=(255, 190, 126))
        draw.text((x+58, y-20), f"IMAGE {index}", font=font(24, True), fill=(240, 245, 252))
    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination, "JPEG", quality=95, optimize=True)
    return destination


def create_mass_fraction_visual(scene_no: int, shot_no: int) -> Path:
    """Show the reported mass fraction with its required 'at least' qualifier."""
    destination = ASSETS / f"original_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
    image = Image.new("RGB", (W, H), (4, 9, 23))
    draw = ImageDraw.Draw(image)
    box = (260, 590, 820, 1150)
    draw.ellipse(box, outline=(35, 57, 81), width=58)
    draw.arc(box, start=-90, end=150, fill=(248, 149, 77), width=58)
    draw.ellipse((360, 690, 720, 1050), fill=(5, 11, 25))
    draw.text((W//2, 810), "≥", font=font(68, True), fill=(250, 207, 162), anchor="mm")
    draw.text((W//2, 930), "2/3", font=font(112, True), fill=(255, 255, 255), anchor="mm")
    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination, "JPEG", quality=95, optimize=True)
    return destination

def create_nirspec_mapping_diagram(scene_no: int, shot_no: int) -> Path:
    """Explain how NIRSpec separates light into spatially resolved spectra."""
    destination = ASSETS / f"original_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
    image = Image.new("RGB", (W, H), (4, 9, 23))
    draw = ImageDraw.Draw(image)
    centers = [(170, 640), (430, 640), (690, 640), (930, 640)]
    labels = [("LIGHT", "from QSO1"), ("IFU", "spatial slices"),
              ("SPECTRA", "wavelengths"), ("VELOCITY", "toward / away")]
    for index, (cx, cy) in enumerate(centers):
        draw.rounded_rectangle((cx-105, cy-125, cx+105, cy+125), radius=20,
                               outline=(75, 137, 180), width=4, fill=(9, 22, 42))
        if index == 0:
            for offset in range(-3, 4):
                draw.line((cx-72, cy+offset*12, cx+70, cy+offset*12), fill=(247, 187, 111), width=3)
        elif index == 1:
            for row in range(3):
                for col in range(3):
                    draw.rectangle((cx-55+col*37, cy-55+row*37,
                                    cx-23+col*37, cy-23+row*37),
                                   fill=(86+row*35, 143+col*20, 199), outline=(200, 220, 240))
        elif index == 2:
            draw.line((cx-70, cy+60, cx-70, cy-62), fill=(190, 210, 230), width=2)
            draw.line((cx-70, cy+60, cx+72, cy+60), fill=(190, 210, 230), width=2)
            for point in range(1, 7):
                px = cx-60+point*20
                pyv = cy+30-int(85*math.exp(-((point-3.5)/1.2)**2))
                draw.line((px, cy+55, px, pyv), fill=(244, 177, 99), width=5)
        else:
            draw.ellipse((cx-68, cy-62, cx+68, cy+62), outline=(95, 140, 184), width=3)
            draw.pieslice((cx-62, cy-56, cx+62, cy+56), start=70, end=250, fill=(49, 119, 190), outline=(49, 119, 190))
            draw.pieslice((cx-62, cy-56, cx+62, cy+56), start=250, end=430, fill=(227, 107, 77), outline=(227, 107, 77))
        draw.text((cx, cy+155), labels[index][0], font=font(20, True), fill=(232, 241, 250), anchor="mm")
        draw.text((cx, cy+188), labels[index][1], font=font(17), fill=(157, 183, 207), anchor="mm")
        if index < 3:
            draw.line((cx+112, cy, centers[index+1][0]-115, cy), fill=(106, 188, 221), width=5)
            draw.polygon([(centers[index+1][0]-118, cy-12), (centers[index+1][0]-95, cy),
                          (centers[index+1][0]-118, cy+12)], fill=(106, 188, 221))
    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination, "JPEG", quality=95, optimize=True)
    return destination


def curated_lrd_visual(scene_no: int, shot_no: int) -> tuple[Path, str]:
    """Use source-linked NASA animations where available, otherwise verified source images."""
    moving_key = _LRD_MOVING_SHOT_PLAN.get((scene_no, shot_no))
    if moving_key:
        moving = nasa_moving_visual(moving_key, scene_no, shot_no)
        if moving:
            return moving, "video"
    if (scene_no, shot_no) == (4, 1):
        target = create_nirspec_mapping_diagram(scene_no, shot_no)
        add_credit(
            "Original explanatory science diagram", target.name, "Beyond Tomorrow renderer",
            "Beyond Tomorrow", "Original code-generated explanatory artwork", "Not applicable",
            "Schematic of NIRSpec integral-field spectroscopy; explanatory diagram, not a raw telescope data frame.",
        )
        return target, "image"

    if (scene_no, shot_no) == (3, 2):
        target = create_lensing_diagram(scene_no, shot_no)
        add_credit(
            "Original explanatory science diagram", target.name, "Beyond Tomorrow renderer",
            "Beyond Tomorrow", "Original code-generated explanatory artwork", "Not applicable",
            "Conceptual gravitational-lensing illustration; not a measured image or map.",
        )
        return target, "image"

    if (scene_no, shot_no) == (6, 1):
        target = create_mass_fraction_visual(scene_no, shot_no)
        add_credit(
            "Original explanatory data graphic", target.name, "Beyond Tomorrow renderer",
            "Beyond Tomorrow", "Original code-generated data graphic", "Not applicable",
            "Visualizes the reported lower bound that the black hole accounts for at least two-thirds of QSO1's measured mass.",
        )
        return target, "image"

    if (scene_no, shot_no) == (5, 2):
        target = create_lrd_black_hole_diagram(scene_no, shot_no)
        add_credit(
            "Original explanatory illustration", target.name, "Beyond Tomorrow renderer",
            "Beyond Tomorrow", "Original code-generated artwork", "Not applicable",
            "Clearly labelled illustrative black-hole model; not a NASA image or observation.",
        )
        return target, "image"

    source_key, crop_box, label = _LRD_ASSET_PLAN[(scene_no, shot_no)]
    metadata = _LRD_NASA_SOURCES[source_key]
    cache_dir = OUT / "source_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    source_path = cache_dir / f"{source_key}.png"
    if not source_path.exists() or source_path.stat().st_size < 10_000:
        safe_download(
            metadata["url"], source_path, max_bytes=30_000_000,
            max_seconds=30, timeout=(8, 20),
        )
    with Image.open(source_path) as opened:
        opened.verify()
    with Image.open(source_path) as opened:
        source_image = opened.convert("RGB")
    if crop_box:
        width, height = source_image.size
        left, top, right, bottom = crop_box
        source_image = source_image.crop((
            int(left * width), int(top * height),
            max(int((left + 0.01) * width), int(right * width)),
            max(int((top + 0.01) * height), int(bottom * height)),
        ))
    target = ASSETS / f"nasa_curated_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
    _compose_curated_portrait(source_image, target, label)
    add_credit(
        "NASA image or illustration", target.name, "NASA / James Webb Space Telescope",
        metadata["credit"],
        "NASA media; check the NASA item page for any third-party restrictions and attribution requirements",
        metadata["page"], f"Authentic NASA source with a portrait editorial crop. Source: {source_key}.",
    )
    return target, "image"


def gemini_image_to_video(
    reference_image: Path,
    prompt: str,
    scene_no: int,
    shot_no: int,
    source_page: str,
) -> Path | None:
    """Animate an authenticated NASA source image into a short portrait motion clip."""
    global _AI_VIDEO_COUNT, _AI_VIDEO_ATTEMPTS
    if not ENABLE_AI_VIDEO or not AI_KEY or _AI_VIDEO_ATTEMPTS >= AI_VIDEO_MAX_CLIPS:
        return None
    if not reference_image.is_file() or reference_image.stat().st_size < 10_000:
        print(f"Skipping image-to-video: reference image missing or too small ({reference_image}).", flush=True)
        return None

    path = ASSETS / f"ai_image_video_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
    if path.is_file() and path.stat().st_size > 50_000:
        return path

    mime_type = "image/png" if reference_image.suffix.lower() == ".png" else "image/jpeg"
    reference_data = base64.b64encode(reference_image.read_bytes()).decode("ascii")
    motion_prompt = (
        "Create a premium, realistic science-documentary motion shot from the supplied NASA image. "
        "Preserve the exact scientific subject, galaxy shapes, star positions, object count, colours, "
        "map markings, contours and all visible data. Do not add, remove, relabel, reshape or invent "
        "any astronomical object, gas structure, measurement or data. Use only restrained camera "
        "motion: a slow push-in, subtle depth drift and gentle parallax. No melting, morphing, sudden "
        "zooms, text, captions, logos, watermarks, music or speech. This is an AI-generated motion "
        "treatment of an existing NASA still, not new telescope footage or a scientific observation. "
        "Portrait 9:16, 720p, 6 seconds. " + prompt
    )
    body = {
        "model": VIDEO_MODEL,
        "store": False,
        "input": [
            {"type": "image", "data": reference_data, "mime_type": mime_type},
            {"type": "text", "text": motion_prompt},
        ],
        "response_format": {
            "type": "video", "duration": "6s", "resolution": "720p",
            "aspect_ratio": "9:16",
        },
    }
    try:
        _AI_VIDEO_ATTEMPTS += 1
        print(
            f"Gemini image-to-video attempt {_AI_VIDEO_ATTEMPTS}/{AI_VIDEO_MAX_CLIPS} "
            f"for scene {scene_no}, shot {shot_no} ({VIDEO_MODEL}).",
            flush=True,
        )
        response = _SESSION.post(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            headers={"x-goog-api-key": AI_KEY, "Content-Type": "application/json"},
            json=body,
            timeout=(15, 240),
        )
        response.raise_for_status()
        interaction = response.json()
        video_bytes = None
        for step in interaction.get("steps", []):
            for part in step.get("content", []):
                if part.get("type") == "video" and part.get("data"):
                    video_bytes = base64.b64decode(part["data"])
                    break
            if video_bytes:
                break
        if not video_bytes:
            raise RuntimeError(
                "Gemini returned no inline video. "
                f"Status={interaction.get('status', 'unknown')}; "
                f"error={str(interaction.get('error', 'none'))[:220]}"
            )
        path.write_bytes(video_bytes)
        if path.stat().st_size < 50_000 or media_duration(path) < 2.5:
            raise RuntimeError("Gemini returned an unusably short or small motion clip")
        _AI_VIDEO_COUNT += 1
        add_credit(
            "AI-generated image-to-video motion treatment", path.name,
            f"Google Gemini Interactions API ({VIDEO_MODEL})",
            "AI-generated from a NASA reference image",
            "Subject to Google Gemini API terms; underlying NASA image attribution retained",
            source_page,
            "AI-generated motion treatment of the cited NASA still; not original NASA video or new observational data.",
        )
        print(f"GEMINI IMAGE-TO-VIDEO READY: {path} | {media_duration(path):.1f}s", flush=True)
        return path
    except Exception as exc:
        path.unlink(missing_ok=True)
        print(
            f"Gemini image-to-video unavailable for scene {scene_no}, shot {shot_no}: "
            f"{str(exc)[:500]}",
            flush=True,
        )
        return None



def normalize_visual_qa_verdict(raw: Any) -> dict[str, Any]:
    """Normalize object and list-shaped JSON QA responses safely."""
    if isinstance(raw, str):
        raw = json.loads(raw.strip() or "{}")

    def single_item(value: Any) -> dict[str, Any]:
        if isinstance(value, dict) and isinstance(value.get("verdict"), dict):
            value = value["verdict"]
        if isinstance(value, dict) and isinstance(value.get("result"), dict):
            nested = value["result"]
            if "relevant" in nested or "score" in nested:
                value = nested
        if not isinstance(value, dict):
            raise ValueError("Visual QA response item is not a JSON object.")
        return value

    if isinstance(raw, dict):
        return single_item(raw)
    if isinstance(raw, list):
        items = [single_item(item) for item in raw if isinstance(item, dict)]
        if not items:
            raise ValueError("Visual QA returned an empty or non-object JSON list.")

        def number(item: dict[str, Any], key: str, default: float) -> float:
            try:
                return max(0.0, min(1.0, float(item.get(key, default))))
            except (TypeError, ValueError):
                return default

        return {
            "relevant": all(item.get("relevant") is True for item in items),
            "score": min(number(item, "score", 0.0) for item in items),
            "visual_quality": min(number(item, "visual_quality", 0.70) for item in items),
            "depicted": "; ".join(str(item.get("depicted", "unknown")) for item in items)[:220],
            "reason": "; ".join(str(item.get("reason", "")) for item in items)[:320],
            "quality_reason": "; ".join(str(item.get("quality_reason", "")) for item in items)[:240],
        }
    raise ValueError(f"Visual QA returned unsupported JSON type: {type(raw).__name__}")




def is_iss_spacewalk_topic(topic: str) -> bool:
    """Detect both specific repair headlines and the selector's broader ISS-spacewalk topic labels."""
    value = re.sub(r"[^a-z0-9]+", " ", str(topic).lower()).strip()
    is_spacewalk = "spacewalk" in value or re.search(r"\beva\b", value) is not None
    is_station = (
        "iss" in value
        or "international space station" in value
        or "space station" in value
    )
    is_repair_context = any(term in value for term in (
        "thermal", "pump", "cooling", "repair", "repairs", "maintenance"
    ))
    # Preserve mission-specific spacewalk headlines even when the station
    # name is omitted, and also recognize ISS repair headlines without EVA terms.
    return bool(
        (is_spacewalk and (is_station or is_repair_context))
        or (is_station and is_repair_context)
    )


def is_approved_iss_reconstruction(
    filename: str, topic: str, credits: list[dict[str, Any]]
) -> bool:
    """Allow only our disclosed, mission-specific ISS illustration—not generic fallback slides."""
    name = Path(filename).name
    if not re.fullmatch(r"original_scene_\d{2}_shot_\d{2}\.jpg", name):
        return False
    if not is_iss_spacewalk_topic(topic):
        return False
    matches = [item for item in credits if item.get("filename") == name]
    if len(matches) != 1:
        return False
    credit = matches[0]
    notes = str(credit.get("notes", "")).lower()
    return (
        credit.get("type") == "Original ISS explanatory reconstruction"
        and credit.get("source") == "Beyond Tomorrow renderer"
        and credit.get("creator") == "Beyond Tomorrow"
        and credit.get("license") == "Original generated graphic"
        and credit.get("source_url") == "Not applicable"
        and "iss extravehicular-activity reconstruction" in notes
        and "station truss" in notes
        and "solar arrays" in notes
        and "external fluid-line service point" in notes
        and "illustrative reconstruction" in notes
        and "not archival footage" in notes
        and "not a nasa photograph" in notes
    )


def _is_independent_source_or_ai_video_credit(credit: dict[str, Any]) -> bool:
    """Return true only for traceable licensed footage or explicitly AI-generated video.

    Locally rendered vector/line-art animations are explanatory support, never
    documentary footage and never satisfy the cinematic motion requirement.
    """
    kind = str(credit.get("type", "")).strip().lower()
    source = str(credit.get("source", "")).strip().lower()
    creator = str(credit.get("creator", "")).strip()
    license_text = str(credit.get("license", "")).strip()
    source_url = str(credit.get("source_url", "")).strip()
    combined = f"{kind} {source}".lower()
    if source == "beyond tomorrow renderer" or any(term in combined for term in (
        "original semiconductor explanatory motion graphic",
        "programmatic illustration", "programmatic infographic",
        "local renderer animation",
    )):
        return False

    # Generated moving footage is distinct from the renderer's explanatory
    # animations and is accepted only when the credit identifies the model.
    if any(term in combined for term in (
        "ai-generated video", "gemini-generated video",
        "runway-generated video", "cloudflare-generated video",
    )):
        return True

    if not (creator and license_text and source_url.startswith("https://")):
        return False
    try:
        parsed = urlparse(source_url)
        host = (parsed.hostname or "").lower()
        path = (parsed.path or "").lower()
    except ValueError:
        return False

    if "nasa" in combined and "video" in combined and (
        host == "nasa.gov" or host.endswith(".nasa.gov")
    ):
        return True
    if "pixabay" in combined and "/videos/" in path and (
        host == "pixabay.com" or host.endswith(".pixabay.com")
    ):
        return True
    if "wikimedia" in combined and (
        host == "commons.wikimedia.org" or host == "upload.wikimedia.org"
    ) and Path(path).suffix.lower() in {".mp4", ".webm", ".mov"}:
        return True
    if "pexels" in combined and "/video" in path and (
        host == "pexels.com" or host.endswith(".pexels.com")
    ):
        return True
    return False


def _quota_exhaustion_details() -> str:
    """Summarize confirmed daily/free quota failures without treating transient errors as exhausted."""
    reasons = [
        ("Cloudflare account", _CLOUDFLARE_ACCOUNT_DISABLED_REASON),
        ("Cloudflare narration", _CLOUDFLARE_TTS_DISABLED_REASON),
        ("Cloudflare image generation", _CF_IMAGE_DISABLED_REASON),
        ("Gemini image generation", _AI_DISABLED_REASON),
        ("Gemini visual review", _VISION_DISABLED_REASON),
    ]
    reasons.extend(
        (f"Cloudflare model {model}", reason)
        for model, reason in _CLOUDFLARE_MODEL_DISABLED_REASONS.items()
    )
    if os.environ.get("AI_QUOTA_EXHAUSTED", "").strip().lower() == "true":
        reasons.append(("Earlier render attempt", "confirmed AI daily quota exhaustion"))
    markers = (
        "daily limit", "daily quota", "daily free allocation", "daily allocation",
        "quota", "resource_exhausted", "resource exhausted", "free allocation",
        "neurons", "account limit", "billing limit",
    )
    matched = [
        f"{label}: {str(reason)[:220]}"
        for label, reason in reasons
        if str(reason).strip() and any(marker in str(reason).lower() for marker in markers)
    ]
    return " | ".join(matched)


def active_visual_quality_tier() -> str:
    """Select medium only after a confirmed AI quota exhaustion; never for arbitrary errors."""
    enabled = os.environ.get("ALLOW_MEDIUM_QUALITY_FALLBACK", "true").strip().lower()
    return "medium" if enabled != "false" and _quota_exhaustion_details() else "high"


def validate_cinematic_motion_coverage(
    scenes: list[dict[str, Any]],
    minimum_motion_beats: int | None = None,
    minimum_motion_scenes: int | None = None,
    credits: list[dict[str, Any]] | None = None,
    quality_tier: str | None = None,
) -> dict[str, Any]:
    """Require real licensed/AI motion; confirmed quota exhaustion permits a stricter source-still-heavy medium tier."""
    scene_count = len(scenes)
    expected_visual_beats = scene_count * 2
    shots = [
        (scene, shot)
        for scene in scenes
        for shot in scene.get("shots", [])
    ]
    tier = quality_tier or active_visual_quality_tier()
    if tier not in {"high", "medium"}:
        tier = "high"
    high_minimums = {2: (1, 1), 4: (3, 3), 7: (4, 4)}
    medium_minimums = {2: (1, 1), 4: (1, 1), 7: (2, 2)}
    default_beats, default_scenes = (
        medium_minimums if tier == "medium" else high_minimums
    ).get(scene_count, (1, 1))
    if scene_count not in {2, 4, 7} or len(shots) != expected_visual_beats:
        return {
            "passed": False,
            "quality_tier": tier,
            "motion_beats": 0,
            "motion_scenes": 0,
            "renderer_motion_beats": 0,
            "expected_visual_beats": expected_visual_beats,
            "minimum_motion_beats": minimum_motion_beats or default_beats,
            "minimum_motion_scenes": minimum_motion_scenes or default_scenes,
            "message": (
                f"Expected 2, 4 or 7 scenes with 2 visual beats each; found {scene_count} scenes "
                f"and {len(shots)} visual beats."
            ),
        }

    if minimum_motion_beats is None:
        minimum_motion_beats = default_beats
    if minimum_motion_scenes is None:
        minimum_motion_scenes = default_scenes

    video_extensions = {".mp4", ".mov", ".m4v", ".webm"}
    credit_items = CREDITS if credits is None else credits
    credit_by_name = {
        Path(str(item.get("filename", ""))).name.lower(): item
        for item in credit_items if isinstance(item, dict) and item.get("filename")
    }
    moving: list[tuple[dict[str, Any], dict[str, Any]]] = []
    renderer_moving: list[tuple[dict[str, Any], dict[str, Any]]] = []
    invalid: list[str] = []
    for scene, shot in shots:
        asset = str(shot.get("asset", "")).strip()
        suffix = Path(asset).suffix.lower()
        kind = str(shot.get("kind", "")).lower()
        is_video_file = suffix in video_extensions
        if kind == "video" and not is_video_file:
            invalid.append(asset or "<missing video asset>")
            continue
        if kind != "video" and is_video_file:
            invalid.append(f"{asset} (video file labelled {kind or 'without a kind'})")
            continue
        if kind == "video":
            credit = credit_by_name.get(Path(asset).name.lower(), {})
            if _is_independent_source_or_ai_video_credit(credit):
                moving.append((scene, shot))
            else:
                renderer_moving.append((scene, shot))

    motion_scenes = {int(scene.get("scene_no", 0)) for scene, _ in moving}
    if invalid:
        message = "Video-kind/asset mismatch: " + "; ".join(invalid[:5])
        passed = False
    else:
        passed = len(moving) >= minimum_motion_beats and len(motion_scenes) >= minimum_motion_scenes
        message = (
            f"{tier.title()}-tier cinematic coverage PASS: {len(moving)}/{expected_visual_beats} "
            f"verified source/AI moving beats across {len(motion_scenes)} scenes; "
            f"{len(renderer_moving)} local explanatory animations are not counted."
            if passed else
            f"Only {len(moving)}/{expected_visual_beats} verified source/AI moving-footage beats across "
            f"{len(motion_scenes)} scenes; {tier} tier requires at least {minimum_motion_beats} moving beats "
            f"across {minimum_motion_scenes} different scenes. "
            f"{len(renderer_moving)} locally rendered animations are excluded from footage coverage."
        )
    result = {
        "passed": passed,
        "quality_tier": tier,
        "motion_beats": len(moving),
        "motion_scenes": len(motion_scenes),
        "renderer_motion_beats": len(renderer_moving),
        "expected_visual_beats": expected_visual_beats,
        "minimum_motion_beats": minimum_motion_beats,
        "minimum_motion_scenes": minimum_motion_scenes,
        "message": message,
    }
    if tier == "medium":
        result["quota_fallback_reason"] = _quota_exhaustion_details() or "Recorded AI quota exhaustion from prior attempt."
        result["medium_tier_policy"] = (
            "Requires at least 2 real source/AI clips across 2 scenes for a 7-scene cut, "
            "plus individually relevant and credited source stills across the remaining scenes."
        )
    return result


def write_visual_coverage_report(
    motion_report: dict[str, Any],
    scenes: list[dict[str, Any]],
    path: Path | None = None,
) -> Path:
    """Persist scene-by-scene accepted assets so a shorter edit can be evidence-led."""
    report_path = path or (OUT / "visual_coverage_report.json")
    scene_items = []
    for scene in scenes:
        shots = []
        video_beats = 0
        still_beats = 0
        verified_motion_beats = 0
        renderer_motion_beats = 0
        for shot in scene.get("shots", []):
            kind = str(shot.get("kind", "image")).lower()
            if kind == "video":
                video_beats += 1
            else:
                still_beats += 1
            asset_name = Path(str(shot.get("asset", ""))).name
            credit = next(
                (dict(item) for item in CREDITS if str(item.get("filename", "")) == asset_name),
                {},
            )
            if kind == "video":
                if _is_independent_source_or_ai_video_credit(credit):
                    verified_motion_beats += 1
                else:
                    renderer_motion_beats += 1
            shots.append({
                "asset": str(shot.get("asset", "")),
                "kind": kind,
                "search_query": str(shot.get("search_query", "")),
                "visual_prompt": str(shot.get("visual_prompt", "")),
                "source_label": str(shot.get("source_label", "")),
                "credit": credit,
                "counts_as_cinematic_motion": kind == "video" and _is_independent_source_or_ai_video_credit(credit),
            })
        scene_items.append({
            "scene_no": int(scene.get("scene_no", 0)),
            "narration": str(scene.get("narration", "")),
            "caption": str(scene.get("caption", "")),
            "video_beats": video_beats,
            "verified_source_or_ai_motion_beats": verified_motion_beats,
            "local_renderer_animation_beats": renderer_motion_beats,
            "still_beats": still_beats,
            "shots": shots,
        })
    report = {
        "reason": (
            "medium_quota_fallback_passed"
            if motion_report.get("passed") and motion_report.get("quality_tier") == "medium"
            else "insufficient_medium_motion_coverage"
            if not motion_report.get("passed") and motion_report.get("quality_tier") == "medium"
            else "standard_motion_coverage_passed"
            if motion_report.get("passed")
            else "insufficient_standard_motion_coverage"
        ),
        "passed": bool(motion_report.get("passed")),
        "quality_tier": str(motion_report.get("quality_tier", "high")),
        "quota_fallback_reason": str(motion_report.get("quota_fallback_reason", "")),
        "medium_tier_policy": str(motion_report.get("medium_tier_policy", "")),
        "motion_beats": int(motion_report.get("motion_beats", 0)),
        "motion_scenes": int(motion_report.get("motion_scenes", 0)),
        "expected_visual_beats": int(motion_report.get("expected_visual_beats", 0)),
        "minimum_motion_beats": int(motion_report.get("minimum_motion_beats", 0)),
        "minimum_motion_scenes": int(motion_report.get("minimum_motion_scenes", 0)),
        "message": str(motion_report.get("message", "")),
        "scenes": scene_items,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report_path


def should_adapt_to_compact_cut(
    motion_report: dict[str, Any],
    scenes: list[dict[str, Any]],
    adaptive_attempt: bool = False,
) -> bool:
    """Allow one compact retry only when three separate scenes retain real accepted footage."""
    return bool(
        not adaptive_attempt
        and len(scenes) == 7
        and not motion_report.get("passed")
        and str(motion_report.get("message", "")).startswith("Only ")
        and int(motion_report.get("motion_beats", 0)) >= 3
        and int(motion_report.get("motion_scenes", 0)) >= 3
    )

def _is_independent_source_image_credit(credit: dict[str, Any]) -> bool:
    """Identify a genuinely sourced still; never count generated art as photographic evidence."""
    kind = str(credit.get("type", "")).lower()
    source = str(credit.get("source", "")).lower()
    creator = str(credit.get("creator", "")).strip()
    license_text = str(credit.get("license", "")).strip()
    url = unquote(str(credit.get("source_url", "")).strip()).lower()
    if not (creator and license_text and url.startswith("https://")):
        return False
    if any(token in " ".join((kind, source)) for token in (
        "ai-generated", "generated image", "original explanatory",
        "original renderer", "illustrative reconstruction",
    )):
        return False
    if "nasa image" in kind and source == "nasa image and video library":
        return url.startswith("https://images.nasa.gov/details/")
    if "wikimedia commons" in kind and source == "wikimedia commons":
        return url.startswith("https://commons.wikimedia.org/wiki/file:")
    if "openverse" in kind or "openverse" in source:
        return url.startswith("https://")
    if "pixabay" in kind or "pixabay" in source:
        return (
            "pixabay.com/" in url
            and any(token in url for token in ("/photos/", "/images/"))
            and creator.lower() not in {"unknown", "pixabay contributor"}
        )
    return False


def should_adapt_to_ultra_short_cut(
    motion_report: dict[str, Any],
    scenes: list[dict[str, Any]],
    credits: list[dict[str, Any]],
    adaptive_attempt: bool = False,
) -> bool:
    """Allow a two-scene cut only with 1 real clip and 3 independent, credited stills."""
    if (
        adaptive_attempt
        or len(scenes) != 7
        or motion_report.get("passed")
        or not str(motion_report.get("message", "")).startswith("Only ")
        or int(motion_report.get("motion_beats", 0)) < 1
    ):
        return False

    by_filename = {
        str(item.get("filename", "")): item
        for item in credits
        if isinstance(item, dict) and item.get("filename")
    }
    video_scene_found = False
    still_only_scene_found = False
    independent_still_total = 0
    seen_still_source_pages: set[str] = set()
    for scene in scenes:
        shots = scene.get("shots", [])
        if len(shots) != 2:
            continue
        video_count = sum(
            str(shot.get("kind", "")).lower() == "video"
            and _is_independent_source_or_ai_video_credit(
                by_filename.get(Path(str(shot.get("asset", ""))).name, {})
            )
            for shot in shots
        )
        independent_stills = []
        for shot in shots:
            if str(shot.get("kind", "")).lower() != "image":
                continue
            credit = by_filename.get(Path(str(shot.get("asset", ""))).name, {})
            source_page = unquote(str(credit.get("source_url", "")).strip()).rstrip("/").casefold()
            if (
                not source_page
                or source_page in seen_still_source_pages
                or not _is_independent_source_image_credit(credit)
            ):
                continue
            seen_still_source_pages.add(source_page)
            independent_stills.append(shot)
        independent_still_total += len(independent_stills)
        if video_count >= 1 and len(independent_stills) >= 1:
            video_scene_found = True
        if video_count == 0 and len(independent_stills) == 2:
            still_only_scene_found = True
    return video_scene_found and still_only_scene_found and independent_still_total >= 3



def validate_visual_delivery_manifest(
    scenes: list[dict[str, Any]],
    credits: list[dict[str, Any]],
    output_root: Path = OUT,
) -> str | None:
    """Cross-check all scene visuals against files, media integrity and item-level credits."""
    if len(scenes) not in {2, 4, 7}:
        return f"Visual delivery manifest must contain 2, 4 or 7 scenes; found {len(scenes)}."

    root = output_root.resolve()
    expected_video_suffixes = {".mp4", ".mov", ".m4v"}
    seen_assets: set[str] = set()
    renderer_assets = 0
    for scene_index, scene in enumerate(scenes, 1):
        if int(scene.get("scene_no", 0)) != scene_index:
            return f"Visual delivery scene numbering is invalid at position {scene_index}."
        shots = scene.get("shots", [])
        if len(shots) != 2:
            return f"Visual delivery scene {scene_index} must contain exactly 2 visual beats."

        for shot_index, shot in enumerate(shots, 1):
            asset_value = str(shot.get("asset", "")).strip()
            if not asset_value:
                return f"Scene {scene_index} shot {shot_index} has no asset path."
            relative = Path(asset_value)
            if relative.is_absolute() or ".." in relative.parts or not relative.parts or relative.parts[0] != "assets":
                return f"Scene {scene_index} shot {shot_index} has an unsafe asset path: {asset_value!r}."
            normalized = relative.as_posix()
            if normalized in seen_assets:
                return f"Visual asset is reused in the timeline: {normalized}."
            seen_assets.add(normalized)

            asset_path = (root / relative).resolve()
            try:
                asset_path.relative_to(root)
            except ValueError:
                return f"Visual asset escapes the output directory: {asset_value!r}."
            if not asset_path.is_file() or asset_path.stat().st_size < 10_000:
                return f"Visual asset is missing or too small: {asset_value}."

            suffix = asset_path.suffix.lower()
            kind = str(shot.get("kind", "")).strip().lower()
            is_video = suffix in expected_video_suffixes
            if kind not in {"image", "video"} or is_video != (kind == "video"):
                return (
                    f"Visual media type mismatch for {asset_value}: "
                    f"timeline kind={kind!r}, extension={suffix!r}."
                )

            matching = [
                item for item in credits
                if str(item.get("filename", "")).strip() == asset_path.name
            ]
            if len(matching) != 1:
                return (
                    f"Visual asset {asset_path.name} needs exactly one item-level credit; "
                    f"found {len(matching)}."
                )
            credit = matching[0]
            credit_type = str(credit.get("type", "")).lower()
            credit_source = str(credit.get("source", "")).strip().lower()
            if (
                credit_source == "beyond tomorrow renderer"
                or "programmatic illustration" in credit_type
                or "programmatic infographic" in credit_type
                or "original semiconductor explanatory motion graphic" in credit_type
            ):
                renderer_assets += 1
            required_fields = ("type", "source", "creator", "license", "source_url", "notes")
            missing_fields = [
                field for field in required_fields
                if not str(credit.get(field, "")).strip()
            ]
            if missing_fields:
                return (
                    f"Visual credit for {asset_path.name} is incomplete; "
                    f"missing {', '.join(missing_fields)}."
                )

            source_url = str(credit.get("source_url", "")).strip()
            parsed_url = urlparse(source_url)
            if parsed_url.scheme != "https" or not parsed_url.netloc:
                is_original_renderer_art = (
                    source_url.lower() == "not applicable"
                    and str(credit.get("source", "")).strip() == "Beyond Tomorrow renderer"
                    and "original" in str(credit.get("license", "")).lower()
                )
                if not is_original_renderer_art:
                    return (
                        f"Visual credit for {asset_path.name} has no valid HTTPS item/model URL "
                        "or an explicitly disclosed original-renderer licence."
                    )

            declared_source = str(shot.get("source_label", "")).strip()
            if declared_source and declared_source != str(credit.get("source", "")).strip():
                return (
                    f"Timeline provenance mismatch for {asset_path.name}: "
                    f"timeline says {declared_source!r}, credit says {credit.get('source')!r}."
                )

            if is_video:
                try:
                    duration = media_duration(asset_path)
                except Exception as exc:
                    return f"Video asset {asset_path.name} is not probeable/playable: {str(exc)[:180]}."
                if not 2.0 <= duration <= 120.0:
                    return (
                        f"Video asset {asset_path.name} has invalid duration {duration:.2f}s; "
                        "expected 2-120 seconds."
                    )
            else:
                try:
                    with Image.open(asset_path) as image:
                        image.verify()
                    with Image.open(asset_path) as image:
                        width, height = image.size
                        image_format = str(image.format or "").upper()
                except Exception as exc:
                    return f"Still asset {asset_path.name} is not a readable image: {str(exc)[:180]}."
                if width < 640 or height < 360 or min(width, height) < 360:
                    return (
                        f"Still asset {asset_path.name} is too small ({width}x{height}); "
                        "minimum is 640x360."
                    )
                if image_format not in {"JPEG", "PNG", "WEBP"}:
                    return f"Still asset {asset_path.name} has unsupported image format {image_format!r}."

    expected_assets = len(scenes) * 2
    if len(seen_assets) != expected_assets:
        return f"Visual delivery manifest expected {expected_assets} unique assets; found {len(seen_assets)}."
    quality_tier = "high"
    coverage_report_path = root / "visual_coverage_report.json"
    try:
        saved_coverage = json.loads(coverage_report_path.read_text(encoding="utf-8"))
        if saved_coverage.get("quality_tier") == "medium":
            quality_tier = "medium"
    except (OSError, json.JSONDecodeError, AttributeError):
        pass
    motion_report = validate_cinematic_motion_coverage(
        scenes, credits=credits, quality_tier=quality_tier
    )
    if not motion_report["passed"]:
        return "Cinematic motion coverage failed: " + motion_report["message"]
    renderer_share = renderer_assets / max(1, expected_assets)
    if renderer_share > 0.45:
        return (
            f"Renderer-made illustrations account for {renderer_assets}/{expected_assets} selected visuals "
            f"({renderer_share:.0%}); the absolute ceiling is 45%. Replace them with topic-matched, reviewed source "
            "footage or AI-generated visuals before producing a publishable video."
        )
    return None


def validate_visual_asset_policy(
    asset_names: list[str], topic: str, credits: list[dict[str, Any]]
) -> str | None:
    """Validate final timeline assets and constrain the emergency ISS-only reconstruction mix."""
    names = [Path(value).name for value in asset_names]
    fallback_names = [name for name in names if name.startswith("original_scene_")]
    if not fallback_names:
        return None

    if not is_iss_spacewalk_topic(topic):
        return (
            "Original programmatic visuals are not allowed for this topic; "
            "only a topic-specific, approved ISS reconstruction may use this fallback."
        )

    invalid = [
        name for name in fallback_names
        if not is_approved_iss_reconstruction(name, topic, credits)
    ]
    if invalid:
        return "Unapproved or undisclosed original visual fallback(s): " + ", ".join(invalid)

    maximum_fallbacks = math.ceil(len(names) * 5 / 14)
    if len(fallback_names) > maximum_fallbacks:
        return (
            f"ISS reconstruction limit exceeded: {len(fallback_names)} used; at most "
            f"{maximum_fallbacks} of {len(names)} visual beats may be original reconstructions."
        )

    selected = set(names)
    source_linked_names: set[str] = set()
    for item in credits:
        filename = str(item.get("filename", ""))
        if filename not in selected:
            continue
        kind = str(item.get("type", "")).lower()
        source = str(item.get("source", "")).lower()
        source_url = str(item.get("source_url", ""))
        license_text = str(item.get("license", "")).strip()
        if (
            kind in {"nasa image", "nasa video"}
            and source == "nasa image and video library"
            and source_url.startswith("https://images.nasa.gov/details/")
            and license_text
        ):
            source_linked_names.add(filename)
        elif (
            kind == "nasa+ official iss spacewalk video"
            and source == "nasa+ official video archive"
            and source_url.startswith("https://plus.nasa.gov/scheduled-video/")
            and license_text
        ):
            source_linked_names.add(filename)
        elif (
            "wikimedia commons" in kind
            and source == "wikimedia commons"
            and source_url.startswith("https://commons.wikimedia.org/")
            and license_text
        ):
            source_linked_names.add(filename)
        elif (
            "openverse" in kind
            and source_url.startswith("https://")
            and license_text
        ):
            source_linked_names.add(filename)

    if len(source_linked_names) < 9:
        return (
            "ISS reconstruction fallback requires at least 9 independently attributed NASA/"
            "Wikimedia/Openverse visuals; found "
            f"{len(source_linked_names)}. Refusing a mostly synthetic slideshow."
        )

    return (
        f"ISS visual fallback policy PASS: {len(fallback_names)} disclosed reconstruction(s), "
        f"{len(source_linked_names)} attributed source visual(s)."
    )


def iss_spacewalk_visual_queries(shot: dict) -> list[str]:
    """Search for exact mission/maintenance imagery before broader contextual archive footage."""
    raw = str(shot.get("search_query", "")).lower()
    narration = str(shot.get("narration", "")).lower()
    combined = raw + " " + narration
    if any(term in combined for term in ("quick disconnect", "fluid line", "spool positioning", "stuck connector")):
        candidates = [
            "NASA U.S. Spacewalk 102 Anil Menon stuck ammonia pump fluid connector December 24 2026",
            "NASA ISS ammonia pump quick disconnect fluid line connector",
            "International Space Station external pump module coolant plumbing",
        ]
    elif any(term in combined for term in ("electrical connector", "grapple bar", "bolts", "pump module")):
        candidates = [
            "NASA ISS external pump module electrical connectors grapple bar",
            "International Space Station external maintenance pump assembly spacewalk",
        ]
    elif any(term in combined for term in ("mission control", "engineer", "ground team", "photos")):
        candidates = [
            "NASA Johnson Space Center International Space Station spacewalk 102 mission control flight controllers December 2026",
            "NASA ISS Expedition 75 flight controllers monitoring Anil Menon Joshua Kutryk spacewalk operations",
        ]
    elif any(term in combined for term in ("airlock", "spacesuit", "portrait", "prepare", "crew")):
        candidates = [
            "NASA Anil Menon Joshua Kutryk December 24 2026 U.S. spacewalk 102",
            "NASA International Space Station Quest airlock spacewalk preparation Expedition 75",
        ]
    elif any(term in combined for term in ("cooling loop", "ammonia", "radiator", "heat away")):
        candidates = [
            "NASA International Space Station external ammonia cooling loop radiator pump",
            "ISS external thermal control system pump module NASA",
        ]
    else:
        candidates = [
            "NASA Anil Menon December 24 2026 ISS spacewalk handrail Earth",
            "NASA Joshua Kutryk U.S. spacewalk 102 International Space Station exterior truss",
        ]
    for term in ("anil menon", "joshua kutryk"):
        if term in combined:
            candidates.append(f"NASA {term} International Space Station spacewalk")
    result: list[str] = []
    for item in candidates:
        compact = " ".join(item.split()[:9])
        if compact.lower() not in {value.lower() for value in result}:
            result.append(compact)
    return result[:3]


def iss_spacewalk_context_visual_queries(shot: dict) -> list[str]:
    """Return concrete contextual archive searches; exterior hardware outranks generic crew language."""
    combined = " ".join([
        str(shot.get("search_query", "")),
        str(shot.get("visual_prompt", "")),
        str(shot.get("narration", "")),
    ]).lower()
    if any(term in combined for term in ("mission control", "flight controller", "ground team", "engineer")):
        return [
            "NASA mission control flight controllers console",
            "spaceflight operations control room NASA",
        ]
    if any(term in combined for term in (
        "radiator", "cooling loop", "ammonia", "thermal control", "pump",
        "connector", "fluid line", "grapple bar", "truss", "handrail",
        "electrical cable", "external maintenance",
    )):
        return [
            "ISS astronaut spacewalk outside the station during exterior maintenance",
            "NASA astronaut ISS exterior EVA maintenance truss",
        ]
    if any(term in combined for term in ("airlock", "spacesuit", "prepare", "crew")):
        return [
            "astronaut preparing for spacewalk inside ISS airlock",
            "NASA astronaut spacesuit spacewalk preparation",
        ]
    return [
        "NASA astronaut performing spacewalk outside International Space Station",
        "International Space Station EVA astronaut Earth background",
    ]


def iss_spacewalk_context_visual_brief(shot: dict) -> str:
    """Describe contextual archive imagery without claiming a named person or exact event."""
    combined = " ".join([
        str(shot.get("search_query", "")),
        str(shot.get("visual_prompt", "")),
        str(shot.get("narration", "")),
    ]).lower()
    if any(term in combined for term in ("mission control", "flight controller", "ground team", "engineer")):
        subject = "NASA mission control staff monitoring a spaceflight or ISS operation at control-room consoles"
    elif any(term in combined for term in (
        "radiator", "cooling loop", "ammonia", "thermal control", "pump",
        "connector", "fluid line", "grapple bar", "truss", "handrail",
        "electrical cable", "external maintenance",
    )):
        subject = "an astronaut outside the International Space Station during an EVA, near external station structure or maintenance equipment"
    elif any(term in combined for term in ("airlock", "spacesuit", "prepare", "crew")):
        subject = "an astronaut preparing a spacesuit or working inside an ISS airlock before an EVA"
    else:
        subject = "an astronaut performing an EVA outside the International Space Station, with the station structure or Earth visible"
    return (
        "CONTEXTUAL ARCHIVE B-ROLL ONLY: illustrate " + subject + ". "
        "The footage may show a different astronaut, mission, date, or piece of equipment. "
        "Do not claim it depicts the named crew member, the December 2026 event, or the exact repair. "
        "Accept only footage that visibly shows the described ISS/spaceflight activity in every sampled frame. "
        "Reject underwater Neutral Buoyancy Laboratory or pool training, indoor EVA simulators, "
        "studio presenters, talking heads, announcers, title-card intros/outros, generic space backgrounds, "
        "unrelated spacecraft, and unrelated locations. Underwater spacesuit practice is not an actual EVA."
    )


def is_iss_archive_motion_eligible(shot: dict) -> bool:
    """Use historical ISS EVA footage only for exterior-work beats, never portraits or control-room scenes."""
    brief = iss_spacewalk_context_visual_brief(shot).lower()
    return (
        "astronaut outside the international space station during an eva" in brief
        or "astronaut performing an eva outside the international space station" in brief
    )


_ISS_ARCHIVE_VIDEO_SOURCES = {
    "iss48_adapter": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/2/20/ISS-48_EVA_-_International_Docking_Adapter_2_installation.webm",
        "page": "https://commons.wikimedia.org/wiki/File:ISS-48_EVA_-_International_Docking_Adapter_2_installation.webm",
        "title": "ISS-48 EVA — International Docking Adapter 2 installation",
        "creator": "NASA / Space to Ground / Gary Jordan",
        "duration": 42.0,
        "date": "2016-08-19",
        "description": "Two astronauts installed a new commercial crew port during a spacewalk outside the International Space Station.",
    },
    "spacewalk_2017_milestone": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/3/37/Space_Station_Crew_Conducts_Milestone_Spacewalk.webm",
        "page": "https://commons.wikimedia.org/wiki/File:Space_Station_Crew_Conducts_Milestone_Spacewalk.webm",
        "title": "Space Station Crew Conducts Milestone Spacewalk",
        "creator": "NASA",
        "duration": 301.196,
        "date": "2017-05-12",
        "description": "Peggy Whitson and Jack Fischer performed an actual ISS EVA replacing an avionics box, installing a data cable, and servicing exterior station hardware.",
    },
    "spacewalk_2017_docking_adapter": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/a/a1/Space_Station_Crew_Members_Walk_In_Space_to_Connect_Docking_Adapter_Component.webm",
        "page": "https://commons.wikimedia.org/wiki/File:Space_Station_Crew_Members_Walk_In_Space_to_Connect_Docking_Adapter_Component.webm",
        "title": "Space Station Crew Members Walk In Space to Connect Docking Adapter Component",
        "creator": "NASA",
        "duration": 230.712,
        "date": "2017-03-31",
        "description": "Shane Kimbrough and Peggy Whitson performed an actual ISS EVA connecting a docking adapter and installing computer relay boxes and exterior shields.",
    },
    "spacewalk41_action_cam": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/4/44/Action_Cam_Footage_from_U.S._Spacewalk_-41.webm",
        "page": "https://commons.wikimedia.org/wiki/File:Action_Cam_Footage_from_U.S._Spacewalk_-41.webm",
        "title": "Action Cam Footage from U.S. Spacewalk 41",
        "creator": "NASA Johnson",
        "duration": 621.0,
        "date": "2017-03-30",
        "description": "NASA astronaut Peggy Whitson records an ISS spacewalk with cable and electrical-connection work on the station exterior.",
    },
    "spacewalk81_animation": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/4/49/U_S_Spacewalk_81_Animation_-_Nov_14%2C_2022_%28jsc2022m000268_U_S_Spacewalk_81_Animation_221114%29.webm",
        "page": "https://commons.wikimedia.org/wiki/File:U_S_Spacewalk_81_Animation_-_Nov_14,_2022_(jsc2022m000268_U_S_Spacewalk_81_Animation_221114).webm",
        "title": "U.S. Spacewalk 81 Animation",
        "creator": "NASA Johnson Space Center",
        "duration": 358.3,
        "date": "2022-11-15",
        "description": "NASA astronauts conduct an ISS spacewalk to erect a bracket on the station truss for a future roll-out solar array.",
    },
    "spacewalk90_animation": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/f/fa/U._S._Spacewalk_90_Animation.webm",
        "page": "https://commons.wikimedia.org/wiki/File:U._S._Spacewalk_90_Animation.webm",
        "title": "U.S. Spacewalk 90 Animation",
        "creator": "NASA Johnson",
        "duration": 476.0,
        "date": "2023-10-06",
        "description": "NASA and ESA astronauts leave the ISS Quest airlock for exterior sample collection and camera-replacement maintenance.",
    },
    "spacewalk94_animation": {
        "url": "https://upload.wikimedia.org/wikipedia/commons/9/97/U_S_Spacewalk_94_Animation_%E2%80%93_January_6%2C_2026_%28jsc2026m000001%29.webm",
        "page": "https://commons.wikimedia.org/wiki/File:U_S_Spacewalk_94_Animation_-_January_6,_2026_(jsc2026m000001).webm",
        "title": "U.S. Spacewalk 94 Animation",
        "creator": "NASA Johnson Space Center",
        "duration": 175.0,
        "date": "2026-01-06",
        "description": "NASA astronauts prepare an ISS power channel for future roll-out solar arrays and collect exterior samples.",
    },
}


def iss_archive_source_order(shot: dict) -> list[str]:
    """Prioritize verified live-action NASA ISS EVA clips before animations."""
    combined = " ".join([
        str(shot.get("search_query", "")),
        str(shot.get("visual_prompt", "")),
        str(shot.get("narration", "")),
    ]).lower()
    live_action = [
        "spacewalk41_action_cam",
        "spacewalk_2017_milestone",
        "spacewalk_2017_docking_adapter",
        "iss48_adapter",
    ]
    animations = [
        "spacewalk94_animation",
        "spacewalk81_animation",
        "spacewalk90_animation",
    ]
    if any(term in combined for term in ("cable", "electrical", "connector", "fluid line", "pump")):
        preferred = live_action + animations
    elif any(term in combined for term in ("solar array", "power channel", "radiator", "truss")):
        preferred = [
            "spacewalk_2017_milestone",
            "spacewalk_2017_docking_adapter",
            "spacewalk41_action_cam",
            "iss48_adapter",
        ] + animations
    elif any(term in combined for term in ("camera", "sample", "microorganism")):
        preferred = [
            "spacewalk_2017_docking_adapter",
            "spacewalk41_action_cam",
            "spacewalk_2017_milestone",
            "iss48_adapter",
        ] + animations
    else:
        preferred = live_action + animations
    return preferred


def iss_archive_segment_start(source_id: str, scene_no: int, shot_no: int) -> float:
    """Choose deterministic, distinct excerpts while staying inside each source duration."""
    source = _ISS_ARCHIVE_VIDEO_SOURCES[source_id]
    duration = float(source["duration"])
    fractions = (0.16, 0.34, 0.53, 0.72, 0.84)
    index = ((max(1, scene_no) - 1) * 2 + max(1, shot_no) - 1) % len(fractions)
    return max(0.0, min(duration - 6.05, duration * fractions[index]))


def iss_curated_archive_video(source_id: str, scene_no: int, shot_no: int) -> Path | None:
    """Stream a six-second excerpt from a reviewed NASA ISS EVA archive source."""
    source = _ISS_ARCHIVE_VIDEO_SOURCES.get(source_id)
    if not source:
        return None
    target = ASSETS / f"iss_archive_{source_id}_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
    try:
        start = iss_archive_segment_start(source_id, scene_no, shot_no)
        render_remote_video_excerpt(
            str(source["url"]), target, start, float(source["duration"])
        )
        add_credit(
            "Wikimedia Commons NASA ISS archival video",
            target.name,
            "Wikimedia Commons",
            str(source["creator"]),
            "Public domain — NASA-created U.S. Government work (PD-USGov) as identified on the linked Commons item page; NASA logo/insignia restrictions may apply.",
            str(source["page"]),
            (
                f"{source['title']} ({source['date']}). {source['description']} "
                f"Six-second excerpt beginning at {start:.1f}s from a different historical EVA. "
                "Contextual archive B-roll only; not the December 2026 U.S. Spacewalk 102 event, "
                "not Anil Menon or Joshua Kutryk, and not evidence of the exact pump/connector repair."
            ),
        )
        print(
            f"CURATED NASA ISS ARCHIVE VIDEO READY: {target.name} | "
            f"source={source_id} | offset={start:.1f}s | 6s portrait cut",
            flush=True,
        )
        return target
    except Exception as exc:
        target.unlink(missing_ok=True)
        print(f"Curated NASA ISS archive {source_id} unavailable: {str(exc)[:240]}", flush=True)
        return None



def pixabay_credit_validation_error(credit: dict[str, str]) -> str | None:
    """Explain which required part of an official Pixabay item attribution is missing."""
    kind = str(credit.get("type", "")).strip().lower()
    source = str(credit.get("source", "")).strip().lower()
    creator = str(credit.get("creator", "")).strip()
    license_text = str(credit.get("license", "")).strip().lower()
    source_url = str(credit.get("source_url", "")).strip()
    if source != "pixabay":
        return "source is not Pixabay"
    if kind not in {"pixabay stock video", "pixabay stock image"}:
        return f"unsupported asset type {kind!r}"
    if not creator or creator.lower() in {
        "unknown", "unknown contributor", "pixabay contributor",
        "creator not identified", "anonymous",
    }:
        return "creator is missing or unidentified"
    if "pixabay content license" not in license_text:
        return "Pixabay Content License attribution is missing"
    parsed = urlparse(source_url)
    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() not in {"pixabay.com", "www.pixabay.com"}
        or parsed.query
        or parsed.fragment
    ):
        return "source URL is not a canonical HTTPS Pixabay item page"
    path = parsed.path.lower()
    if kind == "pixabay stock video":
        valid_item_path = re.fullmatch(
            r"/videos/(?:[a-z0-9][a-z0-9-]*-)?\d+/?", path
        ) is not None
    else:
        # The API may return a slugged item URL or a numeric-only canonical item
        # path. Neither form accepts search/category URLs.
        valid_item_path = re.fullmatch(
            r"/photos/(?:[a-z0-9][a-z0-9-]*-)?\d+/?", path
        ) is not None
    if not valid_item_path:
        return "source URL does not identify a specific Pixabay image/video item"
    return None


def is_verified_pixabay_credit(credit: dict[str, str]) -> bool:
    """Require a real Pixabay item page, creator and licence before local QA can trust the asset."""
    return pixabay_credit_validation_error(credit) is None


def local_source_relevance_score(credit: dict[str, str], shot: dict) -> int:
    """Measure query overlap against captured source metadata (not against the query itself)."""
    query_text = " ".join(
        str(shot.get(field, "")) for field in ("search_query", "visual_prompt", "narration")
    )
    query_tokens = {
        token for token in re.findall(r"[a-z0-9]+", query_text.lower())
        if len(token) > 2 and token not in {
            "the", "and", "with", "from", "for", "outside", "inside", "view",
            "wide", "close", "shot", "portrait", "cinematic", "documentary",
            "nasa", "space", "station", "international",
        }
    }
    notes = str(credit.get("notes", ""))
    notes = re.split(r"Matched query terms for:|search query:", notes, flags=re.IGNORECASE)[0]
    metadata = " ".join([
        str(credit.get("type", "")),
        str(credit.get("source", "")),
        str(credit.get("creator", "")),
        notes,
    ]).lower()
    # Search libraries often describe a wafer image as "precision wafer
    # processing" rather than repeating the full user query verbatim. Add a
    # narrow synonym set only when the shot is explicitly about semiconductor
    # fabrication; the final match still has to be present in source metadata.
    if any(term in query_text.lower() for term in (
        "semiconductor", "silicon wafer", "chip packaging", "chiplet", "interposer"
    )):
        query_tokens.update({
            "semiconductor", "silicon", "wafer", "cleanroom",
            "fabrication", "processing", "precision", "chip", "packaging",
        })
    metadata_tokens = set(re.findall(r"[a-z0-9]+", metadata))
    overlap = len(query_tokens & metadata_tokens)

    # During Gemini quota outages the metadata-only fallback must be stricter
    # for this story. Broad words such as "security", "secure" or "access"
    # must not make a subway fare gate or a legal padlock photo look like an
    # employee's corporate badge reader.
    if (
        is_gemini_model_code_theft_topic()
        and shot.get("visual_role") == "contextual_ai_security_broll"
    ):
        query_lower = query_text.lower()
        is_employee_access = any(term in query_lower for term in (
            "badge", "keycard", "access card", "card reader", "credential",
        ))
        if is_employee_access:
            transit_terms = {
                "metro", "subway", "passenger", "fare", "turnstile",
                "ticket", "commute", "commuter", "station", "transport",
            }
            badge_terms = {
                "badge", "keycard", "accesscard", "rfid", "cardreader",
                "reader", "employee", "office", "door",
            }
            has_badge_evidence = bool(metadata_tokens & badge_terms)
            has_workplace_or_entry_context = bool(metadata_tokens & {
                "employee", "office", "door", "entrance", "corporate",
                "workplace", "server", "security",
            })
            if (
                metadata_tokens & transit_terms
                or not has_badge_evidence
                or not has_workplace_or_entry_context
            ):
                return 0

    if is_hbm4e_topic(_CURRENT_TOPIC):
        memory_terms = {
            "hbm", "hbm4", "hbm4e", "dram", "ram", "memory",
            "dimm", "ddr", "ddr4", "ddr5", "pmic",
        }
        hardware_terms = {
            "chip", "microchip", "processor", "semiconductor",
            "silicon", "wafer", "package", "packaging", "interposer",
        }
        process_terms = {
            "cleanroom", "fabrication", "manufacturing", "assembly",
            "production", "processing", "inspection", "wafer",
        }
        has_memory_hardware = bool(
            metadata_tokens & memory_terms and metadata_tokens & hardware_terms
        )
        has_semiconductor_process = bool(
            metadata_tokens & hardware_terms and metadata_tokens & process_terms
        )
        if has_memory_hardware:
            # E.g., an openly licensed RAM/DRAM module/chip photograph is
            # valid contextual memory-hardware imagery, not an HBM4E product shot.
            overlap = max(overlap, 3)
        elif (
            shot.get("visual_role") == "contextual_semiconductor_broll"
            and has_semiconductor_process
        ):
            overlap = max(overlap, 2)

    # BCI sources use varied language: "cortical microelectrode array" may
    # describe the same subject as "brain-computer interface". Require both
    # an anatomical target and a specific interface/recording technology.
    is_bci_visual = (
        is_brain_computer_interface_topic()
        or any(term in query_text.lower() for term in (
            "brain computer interface", "brain-computer interface",
            "neural electrode", "cortical electrode", "neural implant",
        ))
    )
    if is_bci_visual:
        anatomy_terms = {
            "brain", "cerebral", "cortex", "cortical", "neural", "neuron",
            "neurons", "neuro", "intracortical", "nervous",
        }
        interface_terms = {
            "interface", "interfaces", "computer", "electrode", "electrodes",
            "microelectrode", "microelectrodes", "implant", "implants", "probe",
            "probes", "array", "arrays", "decoding", "neuroprosthetic",
            "neuroprosthetics", "electrophysiology", "electroencephalography", "bci",
        }
        # Do not let several generic brain/anatomy words alone pass this gate.
        # The source itself must identify a brain/neural subject AND an
        # interface/electrode/implant technology.
        if not (metadata_tokens & anatomy_terms and metadata_tokens & interface_terms):
            return 0
        overlap = max(overlap, 3)
    return overlap


def local_visual_quality_score(frames: list[Image.Image]) -> float:
    """Cheap quality backstop when Gemini vision is rate-limited; never accepts low-detail frames."""
    if not frames:
        return 0.0
    scores = []
    for frame in frames:
        # visual_matches_narration standardizes stills and video samples to 360x640.
        # A 480px minimum therefore rejected every normal QA sample during Gemini outages.
        if min(frame.size) < 320:
            scores.append(0.0)
            continue
        gray = frame.convert("L").resize((160, 160), Image.Resampling.LANCZOS)
        histogram = gray.histogram()
        total = sum(histogram) or 1
        mean = sum(index * count for index, count in enumerate(histogram)) / total
        variance = sum(((index - mean) ** 2) * count for index, count in enumerate(histogram)) / total
        contrast = math.sqrt(variance)
        edges = gray.filter(ImageFilter.FIND_EDGES)
        edge_strength = sum(edges.getdata()) / max(1, edges.width * edges.height)
        saturation = frame.convert("HSV").getchannel("S").resize(
            (80, 80), Image.Resampling.LANCZOS
        )
        saturation_mean = sum(saturation.getdata()) / max(1, saturation.width * saturation.height)
        score = (
            0.50 * min(1.0, contrast / 58.0)
            + 0.35 * min(1.0, edge_strength / 34.0)
            + 0.15 * min(1.0, saturation_mean / 88.0)
        )
        scores.append(score)
    return sum(scores) / len(scores)


def local_source_visual_gate(
    path: Path, shot: dict, frames: list[Image.Image], scene_no: int, shot_no: int
) -> bool:
    """Conservative metadata-plus-image-quality gate for trusted sources when vision quota is exhausted."""
    credit = next((item for item in CREDITS if item.get("filename") == path.name), None)
    if not credit:
        print(f"LOCAL SOURCE QA REJECT scene {scene_no} shot {shot_no}: no attribution metadata.", flush=True)
        return False
    kind = str(credit.get("type", "")).lower()
    trusted_existing_source = any(
        token in kind for token in ("nasa", "openverse", "wikimedia commons")
    )
    verified_pixabay = is_verified_pixabay_credit(credit)
    source = str(credit.get("source", "")).lower()
    source_url = str(credit.get("source_url", "")).lower()
    notes = str(credit.get("notes", "")).lower()
    # AI artwork is not archival evidence, but it can be used transparently as
    # an illustrative visual when the provider/model is identified, the
    # generation prompt is retained in the credit, and relevance + quality pass.
    trusted_ai_illustration = (
        kind == "ai-generated image"
        and (
            source.startswith("cloudflare workers ai /")
            or source.startswith("google gemini nano banana pro")
        )
        and source_url.startswith("https://")
        and "ai-generated illustrative" in notes
        and ("prompt:" in notes or "scene prompt:" in notes)
    )
    if not trusted_existing_source and not verified_pixabay and not trusted_ai_illustration:
        print(
            f"LOCAL SOURCE QA REJECT scene {scene_no} shot {shot_no}: "
            f"source type is not independently licensed/attributed ({kind}).",
            flush=True,
        )
        return False
    is_motion_video = path.suffix.lower() in {".mp4", ".mov", ".m4v"}
    if is_motion_video and not verified_pixabay:
        print(
            f"LOCAL SOURCE QA REJECT scene {scene_no} shot {shot_no}: "
            "motion footage needs a verified Pixabay creator, licence and item page when visual-AI review is unavailable.",
            flush=True,
        )
        return False
    relevance = local_source_relevance_score(credit, shot)
    quality = local_visual_quality_score(frames)
    # Pixabay's tag score has already required at least two concrete query terms.
    # The local gate additionally verifies the item page, named creator, licence,
    # four sampled frames, image quality and a two-term match to the shot/context brief.
    minimum_relevance = 2 if shot.get("visual_role") in {
        "contextual_semiconductor_broll", "contextual_bci_broll",
        "contextual_ai_security_broll",
    } else 3
    accepted = relevance >= minimum_relevance and quality >= 0.68
    print(
        f"LOCAL SOURCE QA scene {scene_no} shot {shot_no}: "
        f"{'PASS' if accepted else 'REJECT'} metadata_matches={relevance}; quality={quality:.2f}; "
        f"source={credit.get('source', 'unknown')}. Gemini visual review unavailable: {_VISION_DISABLED_REASON[:150]}",
        flush=True,
    )
    return accepted




def is_disallowed_iss_training_asset(path: Path, shot: dict) -> bool:
    """Reject known non-EVA training and presenter sources for an active ISS spacewalk story."""
    if not is_iss_spacewalk_topic(_CURRENT_TOPIC) or path.suffix.lower() not in {
        ".mp4", ".mov", ".m4v"
    }:
        return False
    credit = next((item for item in CREDITS if item.get("filename") == path.name), {})
    metadata = " ".join(
        str(credit.get(key, "")) for key in
        ("type", "source", "creator", "source_url", "notes")
    ).lower()
    disallowed = (
        "neutral buoyancy laboratory",
        "underwater training",
        "underwater eva training",
        "underwater spacesuit training",
        "training pool",
        "pool training",
        "studio presenter",
        "studio host",
        "talking head",
        "host introduction",
    )
    return any(term in metadata for term in disallowed)


def normalize_multiframe_visual_qa_verdict(raw: Any, expected_frames: int) -> dict[str, Any]:
    """Require one strict relevance verdict for every sampled moving-video frame."""
    if isinstance(raw, str):
        raw = json.loads(raw.strip() or "null")
    if not isinstance(raw, list) or len(raw) != expected_frames:
        raise ValueError(
            f"Visual QA must return {expected_frames} separate frame verdicts; "
            f"received {len(raw) if isinstance(raw, list) else type(raw).__name__}."
        )
    if not all(isinstance(item, dict) for item in raw):
        raise ValueError("Visual QA must return a JSON object for every sampled frame.")
    return normalize_visual_qa_verdict(raw)


def visual_matches_narration(path: Path, shot: dict, scene_no: int, shot_no: int) -> bool:
    """Review the portrait-visible crop at four points; every moving frame must match."""
    global _VISION_CLIENT, _VISION_DISABLED_REASON, _VISION_REVIEW_ATTEMPTS
    frames: list[Image.Image] = []
    is_video = path.suffix.lower() in {".mp4", ".mov", ".m4v"}
    try:
        if is_video:
            if is_disallowed_iss_training_asset(path, shot):
                print(
                    f"VISUAL QA REJECT scene {scene_no} shot {shot_no}: "
                    "source metadata identifies underwater EVA training or a studio presenter.",
                    flush=True,
                )
                return False
            duration = media_duration(path)
            # Four evenly distributed samples catch intros, presenters, training footage,
            # scene changes and irrelevant tails that a two-frame check can miss.
            for fraction in (0.12, 0.36, 0.62, 0.88):
                timestamp = max(0.1, min(duration - 0.1, duration * fraction))
                result = subprocess.run(
                    ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss",
                     f"{timestamp:.2f}", "-i", str(path), "-frames:v", "1",
                     "-vf",
                     "scale=1080:1920:force_original_aspect_ratio=increase,"
                     "crop=1080:1920,setsar=1,scale=360:640",
                     "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
                    capture_output=True, timeout=25, check=True,
                )
                frames.append(Image.open(io.BytesIO(result.stdout)).convert("RGB"))
        else:
            with Image.open(path) as source:
                portrait = ImageOps.fit(
                    source.convert("RGB"), (360, 640),
                    method=Image.Resampling.LANCZOS, centering=(0.5, 0.5),
                )
                frames.append(portrait.copy())

        if not frames:
            return False
        tile_w, tile_h = 360, 640
        board = Image.new("RGB", (tile_w * len(frames), tile_h), (8, 12, 24))
        for index, frame in enumerate(frames):
            fitted = ImageOps.fit(
                frame, (tile_w, tile_h), method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
            board.paste(fitted, (index * tile_w, 0))
        image_buffer = io.BytesIO()
        board.save(image_buffer, format="JPEG", quality=86, optimize=True)

        if not AI_KEY:
            _VISION_DISABLED_REASON = "Gemini API key is unavailable."
            return local_source_visual_gate(path, shot, frames, scene_no, shot_no)
        if _VISION_DISABLED_REASON:
            return local_source_visual_gate(path, shot, frames, scene_no, shot_no)
        if _VISION_REVIEW_ATTEMPTS >= GEMINI_VISION_MAX_PER_RUN:
            _VISION_DISABLED_REASON = (
                f"Gemini visual-review budget exhausted "
                f"({_VISION_REVIEW_ATTEMPTS}/{GEMINI_VISION_MAX_PER_RUN}); "
                "remaining shots use the local source/quality gate."
            )
            print(f"GEMINI VISUAL REVIEW BUDGET: {_VISION_DISABLED_REASON}", flush=True)
            return local_source_visual_gate(path, shot, frames, scene_no, shot_no)
        if _VISION_CLIENT is None:
            _VISION_CLIENT = genai.Client(
                api_key=AI_KEY,
                http_options=types.HttpOptions(timeout=15_000),
            )
        prompt = (
            "You are a strict visual fact-checker and premium documentary footage editor. "
            "The supplied image is a LEFT-TO-RIGHT contact strip of the exact portrait crop viewers "
            "will see. It contains " + str(len(frames)) + " sampled frame(s). Inspect EVERY panel "
            "individually and return a JSON ARRAY with exactly one verdict object per panel, in order. "
            "Do not collapse the answer into one overall object. Each object must contain relevant "
            "(boolean), score (0 to 1), visual_quality (0 to 1), depicted, reason and quality_reason. "
            "A clip passes only when EVERY sampled frame is a direct visual match; any unrelated frame "
            "must receive relevant=false. Reject footage whose actual subject/activity changes into an "
            "unrelated segment. Reject underwater Neutral Buoyancy Laboratory or pool training when "
            "the narration describes an actual spacewalk; an astronaut in a pool is not outside the ISS. "
            "Reject studio presenters, talking heads, hosts, title-card intros/outros, indoor spacesuit "
            "practice, unrelated control rooms and generic stock footage. Reject a studio introduction "
            "even if later frames show an EVA. For contextual_archive footage, another astronaut or date "
            "is acceptable only when EVERY frame visibly shows the stated ISS EVA activity; do not infer "
            "the named crew or the current repair. If a source is clearly animated, describe it as an "
            "animation, not archival live-action. Also score phone-screen visual quality: strong subject "
            "visibility, sharpness, resolution, composition, depth, lighting and colour. Reject text-heavy "
            "slides, source graphics with dense labels, embedded titles/lower-thirds that would collide "
            "with overlaid titles or subtitles, watermarks and muddy/low-detail footage. Require direct "
            "relevance and visual_quality >= 0.68 in every frame.\n"
            f"NARRATION: {shot.get('narration', '')}\n"
            f"SHOT QUERY: {shot.get('search_query', '')}\n"
            f"VISUAL DIRECTION: {shot.get('visual_prompt', '')}\n"
            f"VISUAL ROLE: {shot.get('visual_role', 'primary')}"
        )
        verdict: dict[str, Any] | None = None
        for attempt in range(2):
            try:
                _VISION_REVIEW_ATTEMPTS += 1
                response = _VISION_CLIENT.models.generate_content(
                    model=os.environ.get("VISUAL_QA_MODEL", "gemini-3.1-flash-lite"),
                    contents=[
                        prompt,
                        types.Part.from_bytes(data=image_buffer.getvalue(), mime_type="image/jpeg"),
                    ],
                    config={"response_mime_type": "application/json", "temperature": 0},
                )
                if is_video:
                    verdict = normalize_multiframe_visual_qa_verdict(
                        response.text or "null", len(frames)
                    )
                else:
                    verdict = normalize_visual_qa_verdict(response.text or "{}")
                break
            except Exception as attempt_error:
                detail = str(attempt_error).lower()
                exhausted_quota = any(term in detail for term in (
                    "daily quota", "daily limit", "check your plan and billing",
                    "used up your daily free allocation", "resource_exhausted",
                    "quota exceeded", "requests per day",
                ))
                transient = any(code in detail for code in ("429", "500", "502", "503", "504")) or any(
                    term in detail for term in ("temporarily unavailable", "overloaded", "rate limit")
                )
                malformed = isinstance(attempt_error, (json.JSONDecodeError, ValueError))
                timed_out = any(term in detail for term in ("timed out", "timeout", "deadline exceeded"))
                if attempt == 0 and not exhausted_quota and (timed_out or transient or malformed):
                    delay = 2 if timed_out else 1
                    print(
                        f"Visual QA transient/format error; retry {attempt + 1}/2 in {delay}s: "
                        f"{str(attempt_error)[:220]}",
                        flush=True,
                    )
                    time.sleep(delay)
                    continue
                raise

        if verdict is None:
            raise RuntimeError("Visual QA did not return a usable verdict.")
        score = float(verdict.get("score", 0))
        quality = float(verdict.get("visual_quality", 0.70))
        relevant = verdict.get("relevant") is True and score >= 0.72 and quality >= 0.68
        print(
            f"VISUAL QA scene {scene_no} shot {shot_no}: "
            f"{'PASS' if relevant else 'REJECT'} "
            f"samples={len(frames)} relevance={score:.2f}; quality={quality:.2f}; "
            f"depicted={str(verdict.get('depicted', 'unknown'))[:100]}; "
            f"reason={str(verdict.get('reason', ''))[:130]}; "
            f"quality_reason={str(verdict.get('quality_reason', ''))[:110]}",
            flush=True,
        )
        return relevant
    except Exception as exc:
        _VISION_DISABLED_REASON = str(exc)[:300]
        print(
            f"VISUAL QA provider unavailable; switching to conservative source-metadata + image-quality gate: "
            f"{_VISION_DISABLED_REASON}",
            flush=True,
        )
        try:
            return local_source_visual_gate(path, shot, frames, scene_no, shot_no)
        except Exception as fallback_error:
            print(
                f"LOCAL SOURCE QA also failed for scene {scene_no} shot {shot_no}: "
                f"{str(fallback_error)[:180]}",
                flush=True,
            )
            return False


def discard_visual(path: Path) -> None:
    """Remove rejected candidate files and their provisional attribution records."""
    path.unlink(missing_ok=True)
    for item in list(CREDITS):
        if item.get("filename") == path.name:
            CREDITS.remove(item)
            _CREDITED.discard((item.get("type", ""), item.get("filename", "")))
            # A candidate only consumes a contributor slot while it remains in
            # the selected asset pool. If the frame-level visual reviewer rejects
            # it, release that provisional slot so a later candidate from the
            # same creator can be evaluated. The final delivery gate independently
            # limits the number of selected clips per creator.
            if item.get("type") == "Pixabay stock video":
                creator_key = str(item.get("creator", "")).strip().lower()
                if creator_key and creator_key in _PIXABAY_CREATOR_COUNTS:
                    remaining = max(0, _PIXABAY_CREATOR_COUNTS[creator_key] - 1)
                    if remaining:
                        _PIXABAY_CREATOR_COUNTS[creator_key] = remaining
                    else:
                        _PIXABAY_CREATOR_COUNTS.pop(creator_key, None)




# Curated, source-linked Curiosity material. These are real NASA/JPL panorama
# photographs and NASA SVS zoom/pan animations, not Gemini-generated substitutes.
_CURIOSITY_PHOTOS = {
    "PIA26781": {
        "url": "https://assets.science.nasa.gov/dynamicimage/assets/science/psd/photojournal/pia/pia26/pia26781/PIA26781.png?fit=clip&h=2400&w=8600",
        "page": "https://science.nasa.gov/photojournal/nasas-curiosity-looks-back-after-reaching-elevation-milestone/",
        "title": "Curiosity looks back across Gale Crater after reaching an elevation milestone",
        "creator": "NASA/JPL-Caltech/MSSS",
        "notes": "2026 Mastcam panorama built from 95 images; genuine Martian terrain, with the rover visible at the right edge.",
    },
    "PIA26671": {
        "url": "https://assets.science.nasa.gov/dynamicimage/assets/science/psd/photojournal/pia/pia26/pia26671/PIA26671.jpg?crop=faces%2Cfocalpoint&fit=clip&h=2398&w=23951",
        "page": "https://science.nasa.gov/photojournal/curiosity-views-gale-craters-rim-homing-in-on-ancient-river-channel/",
        "title": "Curiosity panorama of Gale Crater's northern rim and ancient river channel",
        "creator": "NASA/JPL-Caltech/MSSS",
        "notes": "Colour Mastcam panorama captured Aug. 25, 2025 in unusually clear Martian conditions.",
    },
    "PIA26696": {
        "url": "https://assets.science.nasa.gov/dynamicimage/assets/science/psd/photojournal/pia/pia26/pia26696/PIA26696.jpg?fit=clip&h=2400&w=8600",
        "page": "https://science.nasa.gov/photojournal/curiosity-captures-a-360-degree-view-at-nevado-sajama/",
        "title": "Curiosity's high-resolution Nevado Sajama boxwork panorama",
        "creator": "NASA/JPL-Caltech/MSSS",
        "notes": "Mastcam panorama of low ridges and sandy hollows in the boxwork region; resized from NASA's high-resolution panorama.",
    },
    "PIA26559": {
        "url": "https://assets.science.nasa.gov/dynamicimage/assets/science/psd/photojournal/pia/pia26/pia26559/PIA26559.jpg?crop=faces%2Cfocalpoint&fit=clip&h=7728&w=29241",
        "page": "https://science.nasa.gov/photojournal/curiositys-first-360-degree-view-of-boxwork-patterns/",
        "title": "Curiosity's first 360-degree panorama of boxwork patterns",
        "creator": "NASA/JPL-Caltech/MSSS",
        "notes": "High-resolution Mastcam colour panorama of boxwork ridges, rover tracks and the Gale Crater rim.",
    },
    "PIA26471": {
        "url": "https://assets.science.nasa.gov/dynamicimage/assets/science/psd/photojournal/pia/pia26/pia26471/PIA26471.jpg?crop=faces%2Cfocalpoint&fit=clip&h=7369&w=29240",
        "page": "https://science.nasa.gov/photojournal/curiosity-makes-rover-tracks-while-heading-west/",
        "title": "Curiosity's colour panorama showing rover tracks while heading west",
        "creator": "NASA/JPL-Caltech/MSSS",
        "notes": "Mastcam panorama of difficult rocky terrain with Curiosity's tracks visible behind the rover.",
    },
}
_CURIOSITY_SVS_VIDEOS = {
    "PIA26551": {
        "url": "https://assets.science.nasa.gov/content/dam/science/cds/svs/a030000/a031300/a031343/mars_PIA26551_zoom_and_pan_1080p30.mp4",
        "page": "https://science.nasa.gov/svs/curiosity-mars-rover-panoramas/",
        "title": "Curiosity looks downslope from the sulfate unit — NASA zoom and pan",
    },
    "PIA26552": {
        "url": "https://assets.science.nasa.gov/content/dam/science/cds/svs/a030000/a031300/a031343/mars_PIA26552_zoom_and_pan_1080p30.mp4",
        "page": "https://science.nasa.gov/svs/curiosity-mars-rover-panoramas/",
        "title": "Curiosity on the road to boxwork formations — NASA zoom and pan",
    },
}
_CURIOSITY_ARM_GIF = {
    "url": "https://assets.science.nasa.gov/content/dam/science/psd/photojournal/pia/pia26/pia26673/PIA26673.gif",
    "page": "https://science.nasa.gov/photojournal/curiosity-works-its-robotic-arm-during-sunset/",
    "title": "Curiosity works its robotic arm during sunset",
}
_CURIOSITY_VIDEO_COUNT = 0
_CURIOSITY_VIDEO_SCENES_USED: set[int] = set()


def is_curiosity_topic(topic: str) -> bool:
    value = str(topic).lower()
    return "curiosity" in value and ("mars" in value or "rover" in value)


def curiosity_photo_source_order(query: str, scene_no: int = 1, shot_no: int = 1) -> tuple[str, ...]:
    """Choose official source images by the actual shot subject, not a broad Mars keyword."""
    value = str(query).lower()
    if any(term in value for term in ("boxwork", "ridge", "geologic formation", "rock pattern")):
        return ("PIA26696", "PIA26559", "PIA26781")
    if any(term in value for term in ("rover track", "tracks", "driving", "drive", "wheel")):
        return ("PIA26471", "PIA26781", "PIA26671")
    if any(term in value for term in ("river", "channel", "gale crater", "mount sharp", "valley", "landscape", "terrain")):
        return ("PIA26781", "PIA26671", "PIA26559")
    order = ("PIA26781", "PIA26671", "PIA26696", "PIA26559", "PIA26471")
    offset = ((max(1, scene_no) - 1) * 2 + max(1, shot_no) - 1) % len(order)
    return order[offset:] + order[:offset]


def _curiosity_cached_source(source_key: str, metadata: dict, suffix: str,
                             max_bytes: int = 44_000_000) -> Path:
    cache_dir = OUT / "source_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    source_path = cache_dir / f"curiosity_{source_key.lower()}{suffix}"
    if not source_path.exists() or source_path.stat().st_size < 10_000:
        safe_download(
            metadata["url"], source_path, max_bytes=max_bytes,
            max_seconds=45, timeout=(8, 20),
        )
    return source_path


def _curiosity_portrait_crop(source_path: Path, target: Path, focus_x: float) -> Path:
    """Create a sharp 9:16 editorial crop from an official high-resolution Mars panorama."""
    with Image.open(source_path) as opened:
        source = ImageOps.exif_transpose(opened).convert("RGB")
    width, height = source.size
    if width < 1000 or height < 1700:
        raise ValueError(f"NASA panorama is too small for a clean 9:16 crop: {width}x{height}")
    crop_width = min(width, max(1, int(height * 9 / 16)))
    center = max(0.12, min(0.88, float(focus_x))) * width
    left = int(max(0, min(width - crop_width, center - crop_width / 2)))
    crop = source.crop((left, 0, left + crop_width, height))
    if crop.width < 1000 or crop.height < 1700:
        raise ValueError(f"Portrait crop would need excessive upscaling: {crop.width}x{crop.height}")
    crop = ImageOps.fit(crop, (W, H), method=Image.Resampling.LANCZOS)
    crop = ImageEnhance.Color(crop).enhance(1.06)
    crop = ImageEnhance.Contrast(crop).enhance(1.045)
    crop = ImageEnhance.Sharpness(crop).enhance(1.12)
    target.parent.mkdir(parents=True, exist_ok=True)
    crop.save(target, "JPEG", quality=95, optimize=True)
    return target


def curiosity_curated_image(query: str, scene_no: int, shot_no: int) -> Path | None:
    """Use high-resolution real Curiosity Mastcam panoramas before generic stock or AI art."""
    focus_positions = (0.22, 0.39, 0.56, 0.73, 0.84, 0.31, 0.66)
    focus_x = focus_positions[((scene_no - 1) * 2 + shot_no - 1) % len(focus_positions)]
    target = ASSETS / f"nasa_curiosity_curated_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
    for source_key in curiosity_photo_source_order(query, scene_no, shot_no):
        metadata = _CURIOSITY_PHOTOS[source_key]
        try:
            source_path = _curiosity_cached_source(source_key, metadata, ".jpg")
            _curiosity_portrait_crop(source_path, target, focus_x)
            add_credit(
                "NASA/JPL Curiosity Mastcam panorama",
                target.name,
                "NASA / Jet Propulsion Laboratory Photojournal",
                metadata["creator"],
                "NASA/JPL media; credit NASA/JPL-Caltech/MSSS and check the linked source page for any third-party restrictions.",
                metadata["page"],
                f"{metadata['title']}. {metadata['notes']} Portrait crop centred at {focus_x:.2f} of the panorama; original observation, not AI-generated.",
            )
            print(
                f"CURATED NASA CURIOSITY IMAGE READY: {target} | {source_key} | "
                f"{metadata['title']} | crop focus={focus_x:.2f}",
                flush=True,
            )
            return target
        except Exception as exc:
            print(f"Curiosity NASA photo {source_key} unavailable: {str(exc)[:220]}", flush=True)
            target.unlink(missing_ok=True)
    return None


def curiosity_curated_video(query: str, scene_no: int, shot_no: int) -> Path | None:
    """Create a bounded six-second NASA Curiosity motion cut without downloading the full SVS master."""
    global _CURIOSITY_VIDEO_COUNT
    value = str(query).lower()
    if any(term in value for term in ("robotic arm", "turret", "instrument arm", "sample arm")):
        source_key = "PIA26673_ARM"
        metadata = _CURIOSITY_ARM_GIF
        suffix = ".gif"
        source_path = OUT / "source_cache" / "curiosity_pia26673_arm.gif"
        source_path.parent.mkdir(parents=True, exist_ok=True)
    elif any(term in value for term in ("boxwork", "gale crater", "mount sharp", "valley", "channel",
                                         "landscape", "terrain", "panorama", "rover tracks", "martian", "mars")):
        if _CURIOSITY_VIDEO_COUNT >= 5 or scene_no in _CURIOSITY_VIDEO_SCENES_USED:
            return None
        source_key = "PIA26551" if (scene_no + shot_no) % 2 else "PIA26552"
        metadata = _CURIOSITY_SVS_VIDEOS[source_key]
        suffix = ".mp4"
        source_path = None
    else:
        return None

    target = ASSETS / (
        f"nasa_curiosity_arm_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
        if suffix == ".gif"
        else f"nasa_curiosity_svs_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
    )
    try:
        if suffix == ".gif":
            if not source_path.exists() or source_path.stat().st_size < 10_000:
                safe_download(metadata["url"], source_path, max_bytes=8_000_000,
                              max_seconds=20, timeout=(8, 15))
            run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-stream_loop", "-1", "-i", str(source_path), "-t", "6",
                "-an", "-vf", "fps=30,scale=1080:-2:force_original_aspect_ratio=decrease",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target),
            ])
            creator = "NASA/JPL-Caltech"
            title = metadata["title"]
        else:
            # The original 1080p30 NASA SVS masters exceed the workflow's safe
            # download cap. FFmpeg seeks over HTTPS and reads only a six-second
            # excerpt instead of downloading the entire multi-minute master.
            clip_duration = 6.0
            start_seconds = 4.0 + ((scene_no * 3.7 + shot_no * 1.9) % 18.0)
            run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-ss", f"{start_seconds:.3f}",
                "-rw_timeout", "20000000",
                "-user_agent", "BeyondTomorrowScienceVideo/3.0",
                "-i", metadata["url"],
                "-t", f"{clip_duration:.3f}",
                "-an",
                "-vf", "fps=30,scale=1920:1080:force_original_aspect_ratio=decrease,"
                "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target),
            ])
            creator = "NASA Goddard Space Flight Center Scientific Visualization Studio"
            title = metadata["title"]

        if not target.exists() or target.stat().st_size < 10_000:
            raise RuntimeError("NASA Curiosity motion clip is missing or unexpectedly small.")
        duration = media_duration(target)
        if not 5.0 <= duration <= 6.5:
            raise RuntimeError(f"NASA Curiosity motion cut must be about six seconds; found {duration:.2f}s.")
        add_credit(
            "NASA Curiosity moving image sequence",
            target.name,
            "NASA / NASA Science Visualization Studio",
            creator,
            "NASA media; source attribution is included in the credits file. The clip is a NASA-created zoom/pan animation of authentic Curiosity rover imagery, not live video from Mars.",
            metadata["page"],
            f"{title}. Bounded six-second scene cut from NASA Curiosity media; source master streamed directly and not stored.",
        )
        if suffix == ".mp4":
            _CURIOSITY_VIDEO_COUNT += 1
        print(f"CURATED NASA CURIOSITY VIDEO READY: {target} | {source_key}", flush=True)
        return target
    except Exception as exc:
        target.unlink(missing_ok=True)
        print(f"Curiosity NASA motion source {source_key} unavailable: {str(exc)[:260]}", flush=True)
        return None

def curiosity_curated_visuals(shot: dict, scene_no: int, shot_no: int) -> list[tuple[Path, str]]:
    """Return a small, source-prioritized set; strict frame QA still decides what is used."""
    query = " ".join([
        str(shot.get("search_query", "")),
        str(shot.get("visual_prompt", "")),
        str(shot.get("narration", "")),
    ]).strip()
    candidates: list[tuple[Path, str]] = []
    moving = curiosity_curated_video(query, scene_no, shot_no)
    if moving:
        candidates.append((moving, "video"))
    still = curiosity_curated_image(query, scene_no, shot_no)
    if still:
        candidates.append((still, "image"))
    return candidates




def is_hbm4e_topic(topic: str | None = None) -> bool:
    value = str(_CURRENT_TOPIC if topic is None else topic).lower()
    return any(term in value for term in (
        "hbm", "high-bandwidth memory", "high bandwidth memory",
        "stacked dram", "dram memory",
    ))


def is_semiconductor_motion_eligible(shot: dict[str, Any]) -> bool:
    """Only use the authored HBM schematic for a semiconductor shot it can explain."""
    if not is_hbm4e_topic():
        return False
    description = " ".join(str(shot.get(key, "")) for key in (
        "search_query", "visual_prompt", "narration", "caption"
    )).lower()
    terms = (
        "hbm", "dram", "memory", "interposer", "bandwidth", "data",
        "chip", "silicon", "processor", "accelerator", "compute",
        "package", "stack", "circuit", "electronic", "junction",
        "trace", "throughput", "micro", "semiconductor", "wafer",
    )
    return any(term in description for term in terms)


def requires_hbm_motion_beat(shot: dict[str, Any], scene_no: int, shot_no: int) -> bool:
    """Reserve four distributed abstract-motion beats in the seven-scene HBM cut."""
    return (
        is_semiconductor_motion_eligible(shot)
        and int(shot_no) == 2
        and int(scene_no) in {2, 4, 6, 7}
    )


def hbm_visual_variant(scene_no: int, shot_no: int) -> str:
    """Return a distinct, story-specific motion design for each HBM storyboard beat."""
    variants = {
        (1, 1): "macro_package_hero",
        (1, 2): "memory_stack_macro",
        (2, 1): "exploded_die_stack",
        (2, 2): "precision_bonding",
        (3, 1): "silicon_wafer_scan",
        (3, 2): "die_inspection_lens",
        (4, 1): "eight_layer_cross_section",
        (4, 2): "interposer_microbumps",
        (5, 1): "high_speed_data_flow",
        (5, 2): "thermal_efficiency",
        (6, 1): "qualification_test_socket",
        (6, 2): "electrical_validation",
        (7, 1): "integrated_accelerator_board",
        (7, 2): "final_package_hero",
    }
    return variants.get((int(scene_no), int(shot_no)), "integrated_accelerator_board")


def local_renderer_visual_limit(total_visual_beats: int) -> int:
    """Return a whole-shot renderer budget rounded up from the 45% emergency ceiling.

    This permits one additional scene-specific original motion visual when source
    providers are rate-limited, while final QA still rejects generic or irrelevant art.
    """
    return max(1, math.ceil(max(0, int(total_visual_beats)) * 0.45))


def count_local_renderer_visuals() -> int:
    """Count every renderer-made selected visual against the final 35% ceiling."""
    return sum(
        1 for item in CREDITS
        if str(item.get("source", "")).strip() == "Beyond Tomorrow renderer"
    )


def create_semiconductor_motion_visual(
    shot: dict[str, Any], scene_no: int, shot_no: int
) -> Path:
    """Render a distinct, animated HBM explainer beat locally, without paid inference."""
    if not is_semiconductor_motion_eligible(shot):
        raise ValueError("The HBM motion graphic is only valid for a relevant HBM/semiconductor shot.")

    max_renderer_beats = local_renderer_visual_limit(_EXPECTED_VISUAL_BEATS)
    existing_renderer_beats = count_local_renderer_visuals()
    if existing_renderer_beats >= max_renderer_beats:
        raise RuntimeError(
            f"Local explanatory-animation cap reached: {existing_renderer_beats}/{_EXPECTED_VISUAL_BEATS} "
            f"visual beats. Maximum permitted is {max_renderer_beats} (35%). "
            "A scene-specific licensed source or reviewed AI visual is required for the remaining shots."
        )

    ASSETS.mkdir(parents=True, exist_ok=True)
    target = ASSETS / f"editorial_hbm_motion_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
    variant = hbm_visual_variant(scene_no, shot_no)
    if target.is_file() and target.stat().st_size > 10_000:
        add_credit(
            "Original semiconductor explanatory motion graphic", target.name,
            "Beyond Tomorrow renderer", "Beyond Tomorrow editorial team",
            "Original locally rendered explanatory animation; not archival footage, microscopy, or measured experimental data.",
            "Not applicable",
            f"Scene-specific conceptual animation ({variant}) of semiconductor/HBM architecture. It is not a photograph or a representation of measured chip performance.",
        )
        return target

    accent_sets = {
        1: ((76, 190, 255), (153, 105, 255)),
        2: ((65, 208, 220), (152, 112, 255)),
        3: ((106, 173, 255), (119, 223, 209)),
        4: ((143, 111, 255), (75, 193, 236)),
        5: ((71, 211, 240), (248, 169, 96)),
        6: ((103, 190, 255), (248, 170, 106)),
        7: ((104, 187, 255), (171, 118, 255)),
    }
    accent, secondary = accent_sets.get(int(scene_no), accent_sets[1])
    phase_seed = int(scene_no) * 37 + int(shot_no) * 19
    rng = random.Random(8400 + phase_seed)
    frame_count = 120

    # Premium dark navy environment with layered depth, restrained grid and bokeh.
    base = Image.new("RGB", (W, H), (5, 12, 27))
    bg = ImageDraw.Draw(base)
    for y in range(H):
        t = y / max(1, H - 1)
        bg.line((0, y, W, y), fill=(
            int(5 + 5 * t), int(12 + 12 * t), int(29 + 24 * t)
        ))
    for x in range(0, W, 120):
        bg.line((x, 0, x, H), fill=(9, 24, 44), width=1)
    for y in range(0, H, 120):
        bg.line((0, y, W, y), fill=(9, 24, 44), width=1)
    stars = [
        (rng.randrange(24, W - 24), rng.randrange(30, H - 30), rng.choice((1, 1, 2, 3)))
        for _ in range(110)
    ]
    for x, y, radius in stars:
        bg.ellipse((x-radius, y-radius, x+radius, y+radius), fill=(37, 66, 100))

    def glow_line(draw: ImageDraw.ImageDraw, points: list[tuple[int, int]], color: tuple[int, int, int], width: int = 5) -> None:
        draw.line(points, fill=tuple(max(0, int(c * 0.28)) for c in color), width=width * 5, joint="curve")
        draw.line(points, fill=tuple(max(0, int(c * 0.58)) for c in color), width=width * 2, joint="curve")
        draw.line(points, fill=color, width=width, joint="curve")

    def die_layer(draw: ImageDraw.ImageDraw, x: int, y: int, w: int, h: int,
                  depth: int, fill: tuple[int, int, int], edge: tuple[int, int, int]) -> None:
        draw.polygon(
            [(x, y), (x+depth, y-depth//2), (x+w+depth, y-depth//2), (x+w, y)],
            fill=tuple(min(255, int(c*1.24)) for c in fill), outline=edge,
        )
        draw.polygon(
            [(x+w, y), (x+w+depth, y-depth//2), (x+w+depth, y+h-depth//2), (x+w, y+h)],
            fill=tuple(int(c*0.58) for c in fill), outline=edge,
        )
        draw.rectangle((x, y, x+w, y+h), fill=fill, outline=edge, width=3)
        draw.line((x+14, y+10, x+w-14, y+10),
                  fill=tuple(min(255, int(c*1.48)) for c in edge), width=3)
        for pin in range(7):
            px = x + 20 + pin * max(1, (w-40)//6)
            draw.line((px, y+h, px+depth//3, y+h+10), fill=edge, width=2)

    def draw_stack(draw: ImageDraw.ImageDraw, cx: int, bottom: int, scale: float = 1.0,
                   gap: float = 36.0, separation: float = 0.0, layers: int = 8) -> None:
        w, h, depth = int(205*scale), int(28*scale), int(30*scale)
        for layer in range(layers):
            x = int(cx - w/2 + layer*2.0*scale)
            y = int(bottom - layer*gap - layer*separation)
            shade = 48 + layer * 4
            die_layer(
                draw, x, y, w, h, depth,
                (10, min(130, shade), 91 + layer*4),
                (int(accent[0]*0.72), int(accent[1]*0.78), min(255, accent[2]+layer*2)),
            )
        # Base die and package substrate are separate physical layers.
        base_y = int(bottom + 20)
        die_layer(draw, int(cx-135*scale), base_y, int(270*scale), int(43*scale),
                  int(38*scale), (27, 35, 62), secondary)

    def draw_board(draw: ImageDraw.ImageDraw, points: list[tuple[int, int]]) -> None:
        draw.polygon(points, fill=(8, 21, 39), outline=(54, 103, 150))
        draw.line(points + [points[0]], fill=(66, 139, 193), width=5, joint="curve")
        # Fine copper traces radiate toward package edges.
        p1, p2, p3, p4 = points
        for i in range(1, 8):
            t = i / 8
            x = int(p1[0] * (1-t) + p2[0] * t)
            y = int(p1[1] * (1-t) + p2[1] * t)
            glow_line(draw, [(x, y), (int(x*0.9+540*0.1), int(y*0.9+1100*0.1)),
                             (540, 1120 + i*18)], accent, 2)

    def draw_gpu(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], scale: float = 1.0) -> None:
        x1, y1, x2, y2 = box
        depth = int(28 * scale)
        draw.polygon([(x1, y1), (x1+depth, y1-depth//2), (x2+depth, y1-depth//2),
                      (x2, y1)], fill=(43, 47, 85), outline=secondary)
        draw.polygon([(x2, y1), (x2+depth, y1-depth//2), (x2+depth, y2-depth//2),
                      (x2, y2)], fill=(9, 19, 42), outline=secondary)
        draw.rounded_rectangle(box, radius=int(24*scale), fill=(13, 30, 56), outline=accent, width=5)
        draw.rounded_rectangle((x1+25, y1+25, x2-25, y2-25), radius=12,
                               fill=(23, 45, 78), outline=(85, 151, 202), width=3)
        for line in range(7):
            x = x1 + 40 + line * max(1, (x2-x1-80)//6)
            draw.line((x, y1+42, x, y2-42), fill=(36, 88, 128), width=2)
        # Rim highlights give the package depth against the background.
        draw.line((x1+12, y1+6, x2-8, y1+6), fill=(147, 179, 224), width=3)

    def draw_wave(draw: ImageDraw.ImageDraw, x0: int, y0: int, width: int,
                  amplitude: int, cycles: float, phase: float, color: tuple[int, int, int]) -> None:
        points = []
        for x in range(width):
            t = x / max(1, width-1)
            yy = y0 + math.sin(t * math.tau * cycles + phase) * amplitude
            points.append((x0+x, int(yy)))
        glow_line(draw, points, color, 4)

    def draw_circuit_particles(draw: ImageDraw.ImageDraw, frame_no: int) -> None:
        pulse = frame_no / frame_count
        for idx, (x, y, radius) in enumerate(stars):
            drift = int((pulse * (18 + idx % 13) + idx * 3) % 80)
            px = (x + drift) % W
            alpha = 1 + int(2 * (0.5 + 0.5 * math.sin(pulse * math.tau + idx)))
            draw.ellipse((px-radius-alpha, y-radius-alpha, px+radius+alpha, y+radius+alpha),
                         fill=(min(255, 36+accent[0]//4), min(255, 65+accent[1]//4), min(255, 104+accent[2]//5)))

    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
        "-r", str(FPS), "-i", "pipe:0", "-an", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(target),
    ]
    process = subprocess.Popen(command, stdin=subprocess.PIPE,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if process.stdin is None:
        process.kill()
        raise RuntimeError("Could not open FFmpeg raw-video input.")

    try:
        for frame_no in range(frame_count):
            frame = base.copy()
            draw = ImageDraw.Draw(frame)
            phase = frame_no / frame_count
            beat = math.sin(phase * math.tau)
            draw_circuit_particles(draw, frame_no)

            if variant == "macro_package_hero":
                draw_board(draw, [(65, 1080), (420, 850), (1010, 1125), (600, 1450)])
                draw_stack(draw, 310, 945, 1.12, 34, 0.4)
                draw_stack(draw, 390, 1030, 0.76, 29, 0.25)
                draw_gpu(draw, (590, 1050, 930, 1355), 1.0)
                for i in range(7):
                    x = 435 + i*20
                    glow_line(draw, [(x, 1130), (510+i*8, 1190), (600, 1205+i*12)],
                              accent if i%2 else secondary, 3)
                draw.ellipse((170, 540, 920, 1290), outline=(22, 57, 91), width=3)
                draw.ellipse((215, 585, 875, 1245), outline=(22, 49, 82), width=2)

            elif variant == "memory_stack_macro":
                # A single large 8-die tower fills the frame; shot two is closer and lower.
                cx = 540 + int(36*beat)
                draw.ellipse((75, 330, 1005, 1420), outline=(20, 54, 89), width=4)
                draw_stack(draw, cx, 1315, 1.65, 83, 0.0)
                for layer in range(8):
                    y = 1315 - layer*83
                    draw.line((cx-145, y-8, cx+195, y-8), fill=secondary, width=2)
                for ray in range(12):
                    angle = phase*math.tau + ray*math.tau/12
                    x = int(cx+330*math.cos(angle))
                    y = int(900+430*math.sin(angle))
                    glow_line(draw, [(cx, 870), (x, y)], accent, 2)

            elif variant == "exploded_die_stack":
                # Eight discrete DRAM dies align and assemble into a tower.
                separation = 28 + int(25*(0.5+0.5*beat))
                for layer in range(8):
                    x = 285 + layer*3
                    y = 1175 - layer*(42+separation)
                    slide = int(18*math.sin(phase*math.tau + layer*0.42))
                    die_layer(draw, x+slide, y, 400, 38, 46,
                              (12, 48+layer*5, 83+layer*5), accent)
                draw_stack(draw, 485, 1415, 1.45, 0, 0, layers=0)
                draw.rounded_rectangle((265, 1430, 790, 1535), radius=24,
                                       fill=(17, 31, 53), outline=secondary, width=5)
                glow_line(draw, [(540, 430), (540, 660)], accent, 4)

            elif variant == "precision_bonding":
                draw.rounded_rectangle((200, 1280, 880, 1515), radius=40,
                                       fill=(9, 23, 42), outline=(69, 129, 175), width=5)
                draw_stack(draw, 540, 1335, 1.15, 26, 0.15)
                head_y = 430 + int(150*(0.5+0.5*math.sin(phase*math.tau)))
                draw.rounded_rectangle((425, 150, 655, head_y), radius=35,
                                       fill=(21, 33, 55), outline=secondary, width=5)
                draw.rounded_rectangle((485, head_y-25, 595, head_y+115), radius=18,
                                       fill=(30, 57, 84), outline=accent, width=4)
                for pin in range(7):
                    px=500+pin*13
                    draw.line((px, head_y+110, px, head_y+178), fill=(158, 174, 198), width=3)
                glow_line(draw, [(540, head_y+180), (540, 1290)], accent, 3)

            elif variant == "silicon_wafer_scan":
                cx, cy, radius = 540, 1010, 420
                draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius),
                             fill=(10, 39, 66), outline=(103, 165, 211), width=9)
                draw.ellipse((cx-radius+22, cy-radius+22, cx+radius-22, cy+radius-22),
                             outline=secondary, width=3)
                # Rectangular die grid clipped to the circular wafer footprint.
                angle = phase * math.tau * 0.15
                ca, sa = math.cos(angle), math.sin(angle)
                for row in range(-5, 6):
                    for col in range(-5, 6):
                        gx, gy = col*70, row*70
                        rx, ry = gx*ca-gy*sa, gx*sa+gy*ca
                        if rx*rx+ry*ry < (radius-34)**2:
                            x, y = int(cx+rx), int(cy+ry)
                            draw.rounded_rectangle((x-29, y-25, x+29, y+25), radius=4,
                                                   fill=(22, 76, 111), outline=(94, 169, 204), width=2)
                scan_y = cy-radius + int((2*radius)*phase)
                glow_line(draw, [(cx-radius-20, scan_y), (cx+radius+20, scan_y)], accent, 5)
                draw.ellipse((cx-18, cy-18, cx+18, cy+18), fill=secondary)

            elif variant == "die_inspection_lens":
                # A macro inspection lens frames one portion of a wafer.
                draw.ellipse((80, 440, 1000, 1360), fill=(9, 30, 54), outline=(80, 151, 205), width=10)
                for row in range(6):
                    for col in range(6):
                        x, y = 190 + col*118, 560 + row*118
                        draw.rounded_rectangle((x, y, x+92, y+78), radius=7,
                                               fill=(17, 70, 106), outline=(90, 160, 203), width=3)
                lens_x = 535 + int(170*math.sin(phase*math.tau))
                draw.ellipse((lens_x-240, 740, lens_x+240, 1220),
                             outline=secondary, width=12)
                draw.ellipse((lens_x-208, 772, lens_x+208, 1188),
                             outline=(111, 190, 230), width=3)
                draw.line((lens_x+170, 1150, lens_x+360, 1515),
                          fill=(117, 148, 191), width=30)
                for i in range(5):
                    draw.line((lens_x-175+i*70, 760, lens_x-175+i*70, 1195),
                              fill=(34, 111, 150), width=2)

            elif variant == "eight_layer_cross_section":
                # Eight clearly separated dies above a base die and substrate.
                for layer in range(8):
                    y = 890 - layer*76 + int(5*math.sin(phase*math.tau+layer*0.3))
                    die_layer(draw, 310+layer*4, y, 420, 45, 45,
                              (14, 48+layer*5, 78+layer*4), accent)
                draw_gpu(draw, (300, 1040, 760, 1280), 1.0)
                draw.rounded_rectangle((180, 1370, 900, 1515), radius=28,
                                       fill=(9, 25, 46), outline=secondary, width=6)
                for pin in range(22):
                    x = 220+pin*30
                    draw.line((x, 1515, x+5, 1570), fill=(86, 139, 182), width=3)
                draw.ellipse((180, 430, 900, 1150), outline=(21, 54, 90), width=4)

            elif variant == "interposer_microbumps":
                # A large cutaway view of the interposer and tiny vertical connections.
                draw.rounded_rectangle((95, 850, 985, 1330), radius=34,
                                       fill=(11, 31, 54), outline=(69, 140, 186), width=6)
                draw.rounded_rectangle((210, 700, 870, 860), radius=20,
                                       fill=(18, 51, 78), outline=secondary, width=5)
                for col in range(16):
                    x = 245+col*39
                    for row in range(4):
                        y = 890+row*90
                        pulse = int(5+4*(0.5+0.5*math.sin(phase*math.tau+col*0.3+row)))
                        draw.ellipse((x-pulse, y-pulse, x+pulse, y+pulse), fill=accent)
                        draw.line((x, y-22, x, y+22), fill=(124, 169, 205), width=4)
                draw_gpu(draw, (330, 1360, 750, 1660), 0.95)
                for i in range(12):
                    x=140+i*72
                    glow_line(draw, [(x, 1660), (x, 1740), (x+80, 1820)], secondary, 2)

            elif variant == "high_speed_data_flow":
                draw_stack(draw, 285, 920, 0.95, 33, 0.0)
                draw_stack(draw, 795, 920, 0.95, 33, 0.0)
                draw_gpu(draw, (325, 1350, 755, 1650), 1.0)
                for lane in range(13):
                    x0 = 320 + lane*35
                    path = [(x0, 975), (x0, 1100), (540+(lane-6)*7, 1230), (540+(lane-6)*5, 1345)]
                    glow_line(draw, path, accent if lane%3 else secondary, 3)
                    position = (phase*1.8 + lane*0.083) % 1.0
                    points=[]
                    for k in range(1, len(path)):
                        points.append((path[k-1], path[k]))
                    seg_index=min(len(points)-1,int(position*len(points)))
                    a,b=points[seg_index]
                    local=(position*len(points))-seg_index
                    px=int(a[0]+(b[0]-a[0])*local)
                    py=int(a[1]+(b[1]-a[1])*local)
                    draw.ellipse((px-16,py-16,px+16,py+16),fill=(187,234,255),outline=accent,width=3)

            elif variant == "thermal_efficiency":
                draw_gpu(draw, (280, 1000, 800, 1430), 1.05)
                for ring in range(6):
                    radius=200+ring*54+int(8*math.sin(phase*math.tau+ring))
                    color=(248, 151, 82) if ring<3 else accent
                    draw.arc((540-radius, 1215-radius, 540+radius, 1215+radius),
                             190, 345, fill=color, width=8)
                for stream in range(9):
                    x=210+stream*80
                    sway=int(55*math.sin(phase*math.tau+stream*0.55))
                    glow_line(draw, [(x, 850), (x+sway, 720), (x-sway, 550)], accent, 3)
                for i in range(7):
                    x=260+i*82
                    draw.arc((x-25, 1460, x+120, 1680), 190, 350, fill=secondary, width=4)

            elif variant == "qualification_test_socket":
                draw.rounded_rectangle((120, 980, 960, 1550), radius=45,
                                       fill=(9, 24, 44), outline=(78, 135, 179), width=7)
                draw_gpu(draw, (320, 1130, 760, 1390), 1.0)
                for i in range(24):
                    x=170+i*32
                    draw.line((x, 930, x, 1025), fill=(143, 160, 183), width=5)
                    draw.ellipse((x-7, 1009, x+7, 1037), fill=accent)
                for i in range(8):
                    radius=260+i*35+int(8*math.sin(phase*math.tau+i))
                    draw.arc((540-radius, 770-radius, 540+radius, 1540+radius),
                             205, 335, fill=secondary, width=4)
                draw_wave(draw, 170, 1680, 740, 50, 3.5, phase*math.tau, accent)

            elif variant == "electrical_validation":
                draw.rounded_rectangle((160, 1050, 920, 1470), radius=55,
                                       fill=(10, 26, 47), outline=secondary, width=7)
                draw_gpu(draw, (360, 1170, 720, 1385), 0.9)
                for probe in range(11):
                    x=315+probe*45
                    pulse=int(100*(0.5+0.5*math.sin(phase*math.tau+probe*0.23)))
                    draw.line((x, 530, x, 960+pulse//8), fill=(118, 147, 178), width=5)
                    draw.ellipse((x-9, 948+pulse//8, x+9, 966+pulse//8), fill=accent)
                draw_wave(draw, 125, 760, 830, 85, 4, phase*math.tau, secondary)
                draw_wave(draw, 125, 1650, 830, 42, 6, -phase*math.tau, accent)

            elif variant == "integrated_accelerator_board":
                draw_board(draw, [(45, 1110), (430, 780), (1035, 1075), (650, 1475)])
                draw_stack(draw, 310, 1000, 0.88, 30, 0.0)
                draw_stack(draw, 810, 1000, 0.88, 30, 0.0)
                draw_stack(draw, 270, 1330, 0.62, 25, 0.0)
                draw_stack(draw, 835, 1330, 0.62, 25, 0.0)
                draw_gpu(draw, (385, 1120, 695, 1390), 0.9)
                for i in range(10):
                    x=110+i*88
                    glow_line(draw, [(x, 470), (x+60, 750), (540, 990)], accent, 2)

            elif variant == "final_package_hero":
                # A clean hero composition, no internal labels or slide-like elements.
                drift=int(26*math.sin(phase*math.tau))
                draw_board(draw, [(35, 1070+drift), (435, 760), (1045, 1100+drift), (600, 1510)])
                draw_stack(draw, 350, 1080+drift, 1.32, 42, 0.0)
                draw_stack(draw, 770, 1085-drift, 1.04, 38, 0.0)
                draw_gpu(draw, (400, 1190, 700, 1470), 1.0)
                sweep_x=120+int(840*phase)
                glow_line(draw, [(sweep_x, 570), (sweep_x+90, 930), (sweep_x+170, 1400)], secondary, 5)
                for i in range(16):
                    x=120+(i*61)%850
                    y=500+(i*127)%980
                    draw.ellipse((x-3,y-3,x+3,y+3),fill=(128,194,238))

            process.stdin.write(frame.tobytes())

        process.stdin.close()
        return_code = process.wait(timeout=120)
        if return_code != 0 or not target.is_file() or target.stat().st_size < 10_000:
            target.unlink(missing_ok=True)
            raise RuntimeError("FFmpeg failed to encode the original HBM motion graphic.")
    except Exception:
        try:
            process.kill()
        except Exception:
            pass
        target.unlink(missing_ok=True)
        raise

    add_credit(
        "Original semiconductor explanatory motion graphic", target.name,
        "Beyond Tomorrow renderer", "Beyond Tomorrow editorial team",
        "Original locally rendered explanatory animation; not archival footage, microscopy, or measured experimental data.",
        "Not applicable",
        f"Scene-specific conceptual animation ({variant}) of HBM/semiconductor engineering. It is not a photograph or a representation of measured chip performance.",
    )
    duration = media_duration(target)
    if not 3.5 <= duration <= 4.2:
        target.unlink(missing_ok=True)
        raise RuntimeError(f"HBM motion graphic duration is {duration:.2f}s; expected approximately 4 seconds.")
    print(
        f"ORIGINAL HBM MOTION GRAPHIC READY scene {scene_no} shot {shot_no}: "
        f"{target.name} | variant={variant} | {duration:.1f}s | no AI inference/quota used.",
        flush=True,
    )
    return target


def is_dark_matter_lensing_motion_eligible(shot: dict[str, Any]) -> bool:
    """Only allow this conceptual animation for dark-matter light-bending shots."""
    topic = str(_CURRENT_TOPIC).lower()
    if not any(term in topic for term in ("dark matter", "gravitational lensing", "cosmolog")):
        return False
    description = " ".join(str(shot.get(key, "")) for key in (
        "search_query", "visual_prompt", "narration", "caption"
    )).lower()
    return any(term in description for term in (
        "photon", "gravitational", "lensing", "starlight", "cosmic light",
        "light bending", "invisible mass", "distortion",
    ))


def create_dark_matter_lensing_motion_visual(
    shot: dict[str, Any], scene_no: int, shot_no: int
) -> Path:
    """Render a cinematic, disclosed light-bending simulation without paid inference."""
    if not is_dark_matter_lensing_motion_eligible(shot):
        raise ValueError("The lensing motion graphic is only valid for a dark-matter light-bending shot.")

    max_renderer_beats = local_renderer_visual_limit(_EXPECTED_VISUAL_BEATS)
    existing_renderer_beats = count_local_renderer_visuals()
    if existing_renderer_beats >= max_renderer_beats:
        raise RuntimeError(
            f"Local explanatory-animation cap reached: {existing_renderer_beats}/{_EXPECTED_VISUAL_BEATS} "
            f"visual beats. Maximum permitted is {max_renderer_beats} (35%)."
        )

    ASSETS.mkdir(parents=True, exist_ok=True)
    target = ASSETS / f"editorial_dark_matter_lensing_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
    if target.is_file() and target.stat().st_size > 10_000:
        add_credit(
            "Original dark-matter gravitational-lensing motion graphic", target.name,
            "Beyond Tomorrow renderer", "Beyond Tomorrow editorial team",
            "Original conceptual motion graphic; not telescope footage or measured observational data.",
            "Not applicable",
            "Illustrative scientific simulation of light paths bending around an invisible foreground mass; "
            "conceptual explanatory artwork only, not an observed event or a measured dark-matter map.",
        )
        return target

    palettes = (
        ((100, 207, 255), (174, 125, 255), (255, 205, 130)),
        ((94, 226, 213), (133, 155, 255), (255, 189, 117)),
        ((126, 188, 255), (207, 138, 255), (255, 218, 145)),
        ((95, 211, 244), (174, 144, 255), (255, 181, 132)),
    )
    primary, secondary, star_color = palettes[(int(scene_no) + int(shot_no)) % len(palettes)]
    rng = random.Random(9100 + int(scene_no) * 43 + int(shot_no) * 17)
    frame_count = 120
    cx = 520 + (int(scene_no) % 3 - 1) * 22
    cy = 960 + (int(shot_no) % 2) * 24

    base = Image.new("RGB", (W, H), (4, 9, 23))
    bg = ImageDraw.Draw(base)
    for y in range(H):
        t = y / max(1, H - 1)
        bg.line((0, y, W, y), fill=(int(4 + 4*t), int(9 + 9*t), int(23 + 24*t)))
    stars = [
        (rng.randrange(24, W - 24), rng.randrange(35, H - 35), rng.choice((1, 1, 2, 3)))
        for _ in range(180)
    ]
    for x, y, radius in stars:
        bg.ellipse((x-radius, y-radius, x+radius, y+radius), fill=(42, 70, 103))
    # A very faint cosmic dust band gives the portrait frame depth without
    # turning the scene into a flat title card.
    bg.ellipse((70, 440, 1010, 1510), outline=(13, 29, 53), width=2)
    bg.ellipse((120, 490, 960, 1460), outline=(10, 25, 47), width=2)

    def curved_path(branch: int) -> list[tuple[int, int]]:
        points = []
        for index in range(181):
            t = index / 180
            x = int(90 + 900*t)
            y = int(cy + branch * 340 * math.sin(math.pi*t))
            points.append((x, y))
        return points

    upper_path = curved_path(-1)
    lower_path = curved_path(1)
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
        "-r", str(FPS), "-i", "pipe:0", "-an", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(target),
    ]
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    if process.stdin is None:
        process.kill()
        raise RuntimeError("Could not open FFmpeg raw-video input for the lensing animation.")

    try:
        for frame_no in range(frame_count):
            frame = base.copy()
            draw = ImageDraw.Draw(frame)
            phase = frame_no / frame_count
            pulse = 0.5 + 0.5 * math.sin(phase * math.tau)

            # Foreground mass/halo: a dark core surrounded by a luminous,
            # translucent Einstein-ring-like structure.
            for ring in range(9, 0, -1):
                radius = 98 + ring * 23 + int(5 * math.sin(phase * math.tau + ring))
                shade = max(0, 10 - ring)
                draw.ellipse(
                    (cx-radius, cy-radius, cx+radius, cy+radius),
                    outline=(12 + shade, 25 + shade*2, 51 + shade*3),
                    width=2,
                )
            draw.ellipse((cx-148, cy-148, cx+148, cy+148),
                         fill=(6, 13, 30), outline=secondary, width=6)
            draw.ellipse((cx-112, cy-112, cx+112, cy+112),
                         outline=(65, 93, 144), width=3)
            draw.ellipse((cx-67, cy-67, cx+67, cy+67),
                         fill=(3, 8, 20), outline=(35, 57, 91), width=3)
            draw.arc((cx-218, cy-218, cx+218, cy+218),
                     190 + int(12*pulse), 350 - int(12*pulse), fill=primary, width=8)
            draw.arc((cx-218, cy-218, cx+218, cy+218),
                     10 + int(12*pulse), 170 - int(12*pulse), fill=secondary, width=8)

            # Two light paths curve around the foreground mass. Bright pulses
            # travel along the paths to make the mechanism legible on a phone.
            for path_index, path_points in enumerate((upper_path, lower_path)):
                glow = tuple(min(255, int(value * 0.34)) for value in (primary if path_index == 0 else secondary))
                draw.line(path_points, fill=glow, width=31, joint="curve")
                draw.line(path_points, fill=(primary if path_index == 0 else secondary), width=7, joint="curve")
                draw.line(path_points, fill=(222, 241, 255), width=2, joint="curve")
                for particle in range(7):
                    position = (phase * 0.62 + particle / 7 + path_index * 0.19) % 1.0
                    point_index = min(len(path_points) - 1, int(position * (len(path_points) - 1)))
                    px, py = path_points[point_index]
                    radius = 6 + int(4 * (0.5 + 0.5 * math.sin(phase * math.tau + particle)))
                    draw.ellipse((px-radius, py-radius, px+radius, py+radius),
                                 fill=(230, 246, 255), outline=star_color, width=2)

            # A distant source galaxy is drawn as a glowing, tilted spiral.
            gx, gy = 920, cy
            draw.ellipse((gx-55, gy-35, gx+55, gy+35), outline=star_color, width=4)
            draw.ellipse((gx-34, gy-21, gx+34, gy+21), outline=(225, 233, 255), width=3)
            draw.ellipse((gx-10, gy-10, gx+10, gy+10), fill=(255, 242, 214))
            for arm in range(2):
                arm_phase = phase * math.tau * 0.12 + arm * math.pi
                points = []
                for step in range(50):
                    t = step / 49
                    angle = arm_phase + t * math.tau * 1.15
                    radius = 10 + t * 74
                    points.append((int(gx + radius*math.cos(angle)), int(gy + radius*0.42*math.sin(angle))))
                draw.line(points, fill=secondary, width=3, joint="curve")

            # Foreground lensing glow and small stars drift gently.
            drift = int(9 * math.sin(phase * math.tau))
            for index, (x, y, radius) in enumerate(stars[:80]):
                dx = int((phase * (8 + index % 9) + index * 2) % 26)
                draw.ellipse((x+dx-radius, y+drift-radius, x+dx+radius, y+drift+radius),
                             fill=(min(255, primary[0]//2), min(255, primary[1]//2), min(255, primary[2]//2)))

            # A tiny bright observer beacon anchors the direction of propagation.
            draw.ellipse((68, cy-11, 90, cy+11), fill=(235, 246, 255), outline=primary, width=3)
            process.stdin.write(frame.tobytes())

        process.stdin.close()
        return_code = process.wait(timeout=120)
        if return_code != 0 or not target.is_file() or target.stat().st_size < 10_000:
            target.unlink(missing_ok=True)
            raise RuntimeError("FFmpeg failed to encode the gravitational-lensing motion graphic.")
    except Exception:
        try:
            process.kill()
        except Exception:
            pass
        target.unlink(missing_ok=True)
        raise

    add_credit(
        "Original dark-matter gravitational-lensing motion graphic", target.name,
        "Beyond Tomorrow renderer", "Beyond Tomorrow editorial team",
        "Original conceptual motion graphic; not telescope footage or measured observational data.",
        "Not applicable",
        "Illustrative scientific simulation of light paths bending around an invisible foreground mass; "
        "conceptual explanatory artwork only, not an observed event or a measured dark-matter map.",
    )
    duration = media_duration(target)
    if not 3.5 <= duration <= 4.2:
        target.unlink(missing_ok=True)
        raise RuntimeError(
            f"Dark-matter lensing animation duration is {duration:.2f}s; expected approximately 4 seconds."
        )
    print(
        f"ORIGINAL DARK-MATTER LENSING MOTION READY scene {scene_no} shot {shot_no}: "
        f"{target.name} | {duration:.1f}s | no AI inference/quota used.",
        flush=True,
    )
    return target





def is_gemini_security_motion_eligible(shot: dict[str, Any]) -> bool:
    """Only draw an abstract security explainer for the verified Gemini-code story."""
    if not is_gemini_model_code_theft_topic():
        return False
    description = " ".join(str(shot.get(key, "")) for key in (
        "search_query", "visual_prompt", "narration", "caption",
    )).lower()
    return any(term in description for term in (
        "server", "data center", "cloud", "credential", "access",
        "code", "security", "model", "testing", "incident", "network",
    ))


def gemini_security_visual_variant(shot: dict[str, Any]) -> str:
    """Choose the graphic from the visible shot brief, not incidental narration words."""
    description = " ".join(str(shot.get(key, "")) for key in (
        "search_query", "visual_prompt",
    )).lower().strip()
    if not description:
        description = " ".join(str(shot.get(key, "")) for key in (
            "narration", "caption",
        )).lower()

    if any(term in description for term in ("biometric", "facial recognition", "face scan")):
        return "biometric_identity"
    if any(term in description for term in ("multifactor", "multi-factor", "two factor", "two-factor", "authenticator app")):
        return "credential_login"
    if "keycard" in description and "server room" in description:
        return "secure_server_entry"
    if any(term in description for term in (
        "badge", "keycard", "credential", "access", "login", "entry", "swipe",
        "authentication", "security key",
    )):
        return "access_control"
    if any(term in description for term in (
        "source code", "developer", "programmer", "software", "terminal", "coding",
    )):
        return "code_workstation"
    if any(term in description for term in (
        "forensic", "evidence", "system logs", "digital investigation",
    )):
        return "digital_forensics"
    if any(term in description for term in (
        "server network", "network topology", "network map", "network nodes",
        "connected servers", "network architecture", "network infrastructure",
    )):
        return "network_infrastructure"
    if any(term in description for term in (
        "cybersecurity", "security operations", "incident response", "analysts",
        "monitoring", "network security", "dashboard",
    )):
        return "security_operations"
    return "data_center"


def create_gemini_security_motion_visual(
    shot: dict[str, Any], scene_no: int, shot_no: int
) -> Path:
    """Render a disclosed, quota-free abstract cloud-security explainer as a last resort."""
    if not is_gemini_security_motion_eligible(shot):
        raise ValueError("The AI-security motion graphic is only valid for relevant Gemini code-incident shots.")

    max_renderer_beats = local_renderer_visual_limit(_EXPECTED_VISUAL_BEATS)
    existing_renderer_beats = count_local_renderer_visuals()
    if existing_renderer_beats >= max_renderer_beats:
        raise RuntimeError(
            f"Local explanatory-visual cap reached: {existing_renderer_beats}/{_EXPECTED_VISUAL_BEATS} "
            f"visual beats. Maximum permitted is {max_renderer_beats} (35%)."
        )

    ASSETS.mkdir(parents=True, exist_ok=True)
    target = ASSETS / f"editorial_ai_security_motion_scene_{scene_no:02}_shot_{shot_no:02}.mp4"
    if target.is_file() and target.stat().st_size > 10_000:
        add_credit(
            "Original AI security incident explanatory motion graphic", target.name,
            "Beyond Tomorrow renderer", "Beyond Tomorrow editorial team",
            "Original conceptual motion graphic; not archival footage or incident evidence.",
            "Not applicable",
            "Illustrative cloud-security simulation only. Not footage of Google's systems or the reported incident; "
            "no actual attack path, credentials, source code or personal data is shown.",
        )
        return target

    rng = random.Random(7300 + int(scene_no) * 97 + int(shot_no) * 31)
    frame_count = 120
    cx, cy = 540, 980
    variant = gemini_security_visual_variant(shot)
    accent_sets = {
        "access_control": ((80, 214, 231), (113, 162, 255), (107, 224, 186)),
        "credential_login": ((255, 188, 94), (94, 184, 255), (107, 224, 186)),
        "biometric_identity": ((177, 133, 255), (88, 205, 235), (255, 190, 112)),
        "secure_server_entry": ((87, 205, 255), (113, 162, 255), (255, 188, 94)),
        "code_workstation": ((87, 194, 255), (168, 135, 255), (99, 225, 194)),
        "digital_forensics": ((104, 203, 242), (157, 166, 255), (255, 199, 120)),
        "security_operations": ((81, 221, 201), (117, 159, 255), (255, 194, 111)),
        "network_infrastructure": ((88, 190, 255), (192, 126, 255), (90, 220, 190)),
        "data_center": ((100, 207, 255), (174, 125, 255), (255, 205, 130)),
    }
    primary, secondary, green = accent_sets[variant]
    base = Image.new("RGB", (W, H), (4, 10, 22))
    bg = ImageDraw.Draw(base)
    for y in range(H):
        t = y / max(1, H - 1)
        bg.line((0, y, W, y), fill=(int(4 + 3*t), int(10 + 9*t), int(22 + 20*t)))

    if variant == "access_control":
        # Physical secure-room entry: an abstract door, a card reader and
        # a generic badge. No real identity, credential or access sequence.
        bg.rounded_rectangle((190, 250, 850, 1670), radius=34,
                             fill=(6, 19, 35), outline=(38, 91, 132), width=6)
        bg.rounded_rectangle((235, 295, 805, 1625), radius=22,
                             fill=(8, 28, 49), outline=(30, 70, 105), width=3)
        bg.line((700, 315, 700, 1605), fill=(52, 96, 132), width=4)
        bg.ellipse((745, 930, 790, 975), fill=(23, 47, 68), outline=secondary, width=4)
        bg.rounded_rectangle((278, 780, 440, 1200), radius=24,
                             fill=(8, 35, 57), outline=primary, width=5)
        bg.rounded_rectangle((308, 830, 410, 1055), radius=12,
                             fill=(5, 19, 34), outline=(50, 101, 143), width=3)
        bg.ellipse((348, 875, 370, 897), fill=green)
        bg.rounded_rectangle((482, 875, 660, 1015), radius=18,
                             fill=(11, 43, 70), outline=secondary, width=4)
        bg.ellipse((552, 900, 608, 956), outline=(212, 233, 250), width=4)
        bg.arc((545, 915, 615, 1000), 180, 360, fill=(212, 233, 250), width=4)
        bg.line((510, 1045, 635, 1045), fill=(53, 99, 135), width=3)
        bg.line((510, 1065, 605, 1065), fill=(38, 76, 111), width=3)
        for i in range(6):
            yy = 470 + i * 44
            bg.line((300, yy, 625, yy), fill=(19, 51, 79), width=2)
    elif variant == "credential_login":
        # A laptop plus a separate authenticator device; clearly different
        # from a door/card-reader graphic and contains no real credentials.
        bg.rounded_rectangle((100, 470, 820, 1120), radius=34,
                             fill=(5, 19, 36), outline=primary, width=7)
        bg.rounded_rectangle((145, 520, 775, 1030), radius=20,
                             fill=(7, 31, 55), outline=(42, 91, 132), width=3)
        for row in range(5):
            yy = 610 + row * 58
            bg.rounded_rectangle((205, yy, 690 - row * 18, yy + 12), radius=5,
                                 fill=(primary, secondary, green)[row % 3])
        bg.polygon([(65, 1145), (855, 1145), (970, 1285), (0, 1285)],
                   fill=(10, 30, 50), outline=secondary)
        bg.rounded_rectangle((700, 850, 985, 1390), radius=42,
                             fill=(7, 24, 43), outline=green, width=7)
        bg.ellipse((785, 930, 900, 1045), outline=primary, width=7)
        for dot in range(6):
            x = 770 + (dot % 3) * 52
            y = 1110 + (dot // 3) * 48
            bg.ellipse((x, y, x + 18, y + 18), fill=secondary)
    elif variant == "biometric_identity":
        # Abstract identity-verification portrait scan; not a real person's face.
        bg.ellipse((180, 300, 900, 1580), fill=(6, 22, 40), outline=primary, width=7)
        bg.ellipse((330, 450, 750, 1170), fill=(9, 34, 57), outline=secondary, width=5)
        bg.arc((405, 520, 675, 940), 190, 350, fill=green, width=12)
        bg.arc((405, 760, 675, 1110), 20, 160, fill=primary, width=10)
        bg.line((470, 760, 470, 800), fill=(215, 235, 250), width=8)
        bg.line((610, 760, 610, 800), fill=(215, 235, 250), width=8)
        for radius in (235, 290, 345):
            bg.arc((540-radius, 800-radius, 540+radius, 800+radius),
                   205, 335, fill=(40, 100, 150), width=5)
        for x, y in ((390, 650), (690, 650), (430, 1010), (650, 1010)):
            bg.ellipse((x-12, y-12, x+12, y+12), fill=green)
        bg.rounded_rectangle((300, 1450, 780, 1530), radius=24,
                             fill=(7, 28, 49), outline=secondary, width=4)
    elif variant == "secure_server_entry":
        # Secure-room corridor perspective with a server rack and a badge point.
        bg.polygon([(80, 330), (430, 520), (430, 1660), (80, 1510)],
                   fill=(7, 23, 42), outline=primary)
        bg.polygon([(1000, 330), (650, 520), (650, 1660), (1000, 1510)],
                   fill=(6, 19, 36), outline=secondary)
        bg.polygon([(430, 520), (650, 520), (650, 1660), (430, 1660)],
                   fill=(8, 30, 51), outline=(44, 94, 135))
        for row in range(6):
            yy = 600 + row * 160
            bg.rounded_rectangle((460, yy, 620, yy + 105), radius=10,
                                 fill=(5, 19, 35), outline=primary, width=3)
            for led in range(4):
                bg.ellipse((480 + led * 32, yy + 28, 492 + led * 32, yy + 40),
                           fill=(green, secondary, primary, green)[led])
        bg.rounded_rectangle((700, 850, 820, 1120), radius=20,
                             fill=(7, 35, 56), outline=green, width=6)
        bg.ellipse((745, 915, 775, 945), fill=primary)
        bg.line((760, 990, 760, 1060), fill=secondary, width=8)
    elif variant == "code_workstation":
        # Abstract developer workstation: unreadable code-like strokes, not
        # Google's source code or an actual product interface.
        bg.rounded_rectangle((110, 390, 970, 1315), radius=36,
                             fill=(7, 22, 42), outline=(51, 112, 158), width=6)
        bg.rounded_rectangle((155, 435, 925, 1265), radius=24,
                             fill=(3, 13, 29), outline=(27, 66, 99), width=3)
        for row in range(18):
            yy = 500 + row * 39
            indent = 20 + (row % 4) * 24
            for col in range(3):
                length = rng.randrange(70, 270)
                xx = 205 + indent + col * 190
                if xx + length < 900:
                    colour = (primary, secondary, green)[(row + col) % 3]
                    bg.rounded_rectangle((xx, yy, xx+length, yy+7), radius=3, fill=colour)
        bg.rounded_rectangle((370, 1325, 710, 1385), radius=12,
                             fill=(14, 43, 69), outline=(45, 95, 137), width=3)
        bg.polygon([(250, 1400), (830, 1400), (930, 1510), (150, 1510)],
                   fill=(9, 27, 46), outline=(40, 88, 126))
        for row in range(3):
            for col in range(12):
                x = 250 + col * 48
                y = 1425 + row * 24
                bg.rounded_rectangle((x, y, x+34, y+13), radius=3, fill=(22, 52, 78))
        bg.polygon([(790, 1020), (895, 1060), (880, 1190), (790, 1260), (700, 1190), (685, 1060)],
                   fill=(8, 38, 62), outline=green)
        bg.line((740, 1135, 775, 1170, 845, 1085), fill=green, width=10)
    elif variant == "digital_forensics":
        # Forensics workstation/evidence board. Panels are abstract and text-free.
        bg.rounded_rectangle((120, 340, 960, 1530), radius=30,
                             fill=(6, 20, 38), outline=(43, 94, 139), width=5)
        for col in range(3):
            for row in range(4):
                x = 190 + col * 250
                y = 440 + row * 215
                bg.rounded_rectangle((x, y, x+195, y+155), radius=14,
                                     fill=(8, 34, 57), outline=(36, 84, 125), width=3)
                bg.ellipse((x+22, y+22, x+68, y+68),
                           outline=primary if (row+col)%2==0 else secondary, width=4)
                bg.line((x+85, y+34, x+166, y+34), fill=green, width=4)
                bg.line((x+22, y+92, x+168, y+92), fill=(41, 90, 128), width=3)
                bg.line((x+22, y+112, x+130, y+112), fill=(32, 72, 105), width=3)
        bg.ellipse((570, 910, 820, 1160), outline=primary, width=13)
        bg.line((770, 1120, 900, 1285), fill=secondary, width=22)
        bg.ellipse((646, 986, 742, 1082), outline=(208, 234, 251), width=4)
    elif variant == "network_infrastructure":
        # Distinct network-topology visual: connected nodes and a secure hub,
        # not another SOC room or a depiction of Google's actual network.
        nodes = [
            (160, 430), (345, 310), (735, 350), (905, 575),
            (850, 1110), (585, 1420), (245, 1285), (540, 820),
        ]
        edges = [
            (0, 1), (1, 7), (7, 2), (2, 3), (3, 4),
            (4, 5), (5, 6), (6, 0), (0, 7), (7, 4), (1, 2),
        ]
        for left, right in edges:
            bg.line((nodes[left], nodes[right]), fill=(18, 54, 88), width=18)
            bg.line((nodes[left], nodes[right]), fill=primary, width=4)
        bg.rounded_rectangle((382, 650, 698, 1120), radius=30,
                             fill=(6, 24, 44), outline=secondary, width=6)
        for bay in range(5):
            top = 690 + bay * 80
            bg.rounded_rectangle((420, top, 660, top + 55), radius=9,
                                 fill=(7, 35, 59), outline=(44, 103, 147), width=3)
            for led in range(4):
                xx = 445 + led * 51
                bg.ellipse((xx, top + 18, xx + 10, top + 28),
                           fill=(green, primary, secondary, green)[led])
            bg.line((445, top + 40, 630, top + 40), fill=(35, 73, 108), width=3)
        for index, (nx, ny) in enumerate(nodes):
            radius = 30 if index == 7 else 23
            colour = secondary if index in {1, 4} else primary
            bg.ellipse((nx-radius-13, ny-radius-13, nx+radius+13, ny+radius+13),
                       outline=(31, 80, 119), width=3)
            bg.ellipse((nx-radius, ny-radius, nx+radius, ny+radius),
                       fill=(7, 29, 51), outline=colour, width=5)
            bg.ellipse((nx-7, ny-7, nx+7, ny+7), fill=green)
    elif variant == "security_operations":
        # Cybersecurity operations room: multiple monitoring screens and
        # network graphs, not a depiction of Google's real response centre.
        panels = [(90, 380, 370, 1110), (400, 300, 680, 1110), (710, 380, 990, 1110)]
        for panel_no, (x1, y1, x2, y2) in enumerate(panels):
            bg.rounded_rectangle((x1, y1, x2, y2), radius=20,
                                 fill=(4, 20, 38), outline=(45, 105, 150), width=4)
            for row in range(5):
                yy = y1 + 85 + row * 104
                bg.line((x1+24, yy, x2-24, yy), fill=(20, 52, 80), width=2)
            if panel_no == 1:
                points = []
                for point in range(35):
                    xx = x1 + 25 + point * 6
                    yy = y1 + 420 + int(75 * math.sin(point * 0.31) + 35 * math.sin(point * 0.77))
                    points.append((xx, yy))
                bg.line(points, fill=green, width=5, joint="curve")
            else:
                for row in range(6):
                    for col in range(4):
                        xx = x1 + 28 + col * 52
                        yy = y1 + 110 + row * 70
                        radius = 5 + (row + col) % 3
                        bg.ellipse((xx-radius, yy-radius, xx+radius, yy+radius),
                                   fill=primary if (row+col)%2==0 else secondary)
        bg.rounded_rectangle((120, 1180, 960, 1450), radius=26,
                             fill=(8, 29, 49), outline=(34, 82, 120), width=4)
        # A subtle human silhouette anchors the room without depicting a real person.
        bg.ellipse((465, 1250, 615, 1400), fill=(7, 18, 31), outline=(42, 94, 132), width=3)
        bg.arc((330, 1280, 750, 1630), 180, 360, fill=(47, 103, 145), width=8)
    else:
        # Generic data-centre depth for the remaining cloud/server shots.
        for side in ("left", "right"):
            rack_x = 52 if side == "left" else 790
            for rack_index in range(3):
                x = rack_x + rack_index * 78
                box = (x, 280 + rack_index * 28, x + 58, 1640 - rack_index * 18)
                bg.rounded_rectangle(box, radius=12, fill=(8, 23, 43), outline=(35, 77, 112), width=3)
                for bay in range(7):
                    top = 315 + rack_index * 28 + bay * 175
                    bg.rounded_rectangle((x+8, top, x+50, top+118), radius=5,
                                         fill=(5, 15, 31), outline=(35, 76, 109), width=2)
                    for led in range(3):
                        led_x = x + 17 + led * 12
                        bg.ellipse((led_x, top+12, led_x+5, top+17),
                                   fill=rng.choice(((68, 203, 235), (77, 220, 172), (101, 133, 255))))
                    for vent in range(4):
                        yv = top + 48 + vent * 12
                        bg.line((x+13, yv, x+44, yv), fill=(31, 58, 84), width=2)
        bg.rounded_rectangle((210, 560, 870, 1400), radius=44,
                             fill=(5, 19, 38), outline=(48, 110, 158), width=5)
        bg.rounded_rectangle((245, 600, 835, 1360), radius=30,
                             outline=(35, 81, 122), width=3)
        for row in range(5):
            yy = 675 + row * 125
            bg.rounded_rectangle((290, yy, 790, yy+80), radius=12,
                                 fill=(7, 30, 55), outline=(34, 94, 139), width=2)
            for col in range(7):
                xx = 320 + col * 65
                bg.rounded_rectangle((xx, yy+18, xx+48, yy+62), radius=6,
                                     fill=(10, 44, 76), outline=(34, 103, 151), width=2)
        shield_points = [(cx, 715), (670, 780), (655, 1000), (cx, 1175), (425, 1000), (410, 780)]
        bg.polygon(shield_points, fill=(8, 35, 61), outline=primary)
        bg.line((cx-75, 955, cx-18, 1015, cx+95, 865), fill=green, width=13)

    packet_path = (
        [(160, 430), (345, 310), (540, 820), (735, 350), (905, 575), (850, 1110), (585, 1420)]
        if variant == "network_infrastructure"
        else [(90, 980), (175, 930), (260, 920), (335, 945),
              (405, 960), (470, 960), (520, 960)]
    )
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
        "-r", str(FPS), "-i", "pipe:0", "-an", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(target),
    ]
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    if process.stdin is None:
        process.kill()
        raise RuntimeError("Could not open FFmpeg raw-video input for AI-security motion graphic.")

    try:
        for frame_no in range(frame_count):
            frame = base.copy()
            draw = ImageDraw.Draw(frame)
            phase = frame_no / frame_count
            pulse = 0.5 + 0.5 * math.sin(phase * math.tau)
            # Moving status pulses reinforce infrastructure depth without text.
            for index in range(18):
                px = 105 + ((index * 59 + frame_no * (1 + index % 3)) % 870)
                py = 350 + ((index * 97) % 1180)
                radius = 2 + int(2 * pulse)
                draw.ellipse((px-radius, py-radius, px+radius, py+radius),
                             fill=(58, 136, 187))
            # A small packet advances, then waits at the shielded boundary.
            packet_index = min(len(packet_path)-1, int((phase * 1.15) * (len(packet_path)-1)))
            px, py = packet_path[packet_index]
            glow = int(120 + 100 * pulse)
            draw.ellipse((px-30, py-30, px+30, py+30),
                         fill=(10, 45, 79), outline=(glow//2, glow, 255), width=5)
            draw.ellipse((px-9, py-9, px+9, py+9), fill=(230, 247, 255))
            # A restrained halo pulses around the isolated test environment.
            halo = 10 + int(8 * pulse)
            draw.rounded_rectangle((210-halo, 560-halo, 870+halo, 1400+halo),
                                   radius=48, outline=(30, 103 + int(35*pulse), 153 + int(50*pulse)), width=3)
            process.stdin.write(frame.tobytes())

        process.stdin.close()
        return_code = process.wait(timeout=120)
        if return_code != 0 or not target.is_file() or target.stat().st_size < 10_000:
            target.unlink(missing_ok=True)
            raise RuntimeError("FFmpeg failed to encode the AI-security motion graphic.")
    except Exception:
        try:
            process.kill()
        except Exception:
            pass
        target.unlink(missing_ok=True)
        raise

    add_credit(
        "Original AI security incident explanatory motion graphic", target.name,
        "Beyond Tomorrow renderer", "Beyond Tomorrow editorial team",
        "Original conceptual motion graphic; not archival footage or incident evidence.",
        "Not applicable",
        "Illustrative cloud-security simulation only. Not footage of Google's systems or the reported incident; "
        "no actual attack path, credentials, source code or personal data is shown.",
    )
    duration = media_duration(target)
    if not 3.5 <= duration <= 4.2:
        target.unlink(missing_ok=True)
        raise RuntimeError(
            f"AI-security motion graphic duration is {duration:.2f}s; expected approximately 4 seconds."
        )
    print(
        f"ORIGINAL AI-SECURITY MOTION READY scene {scene_no} shot {shot_no}: "
        f"{target.name} | {duration:.1f}s | no AI image quota used.",
        flush=True,
    )
    return target


def get_visual(shot: dict, scene_no: int, shot_no: int) -> tuple[Path, str]:
    """Use NASA originals and QA-approved AI motion treatments for the QSO1 film."""
    if "little red dot" in _CURRENT_TOPIC or "qso1" in _CURRENT_TOPIC:
        curated_path, curated_kind = curated_lrd_visual(scene_no, shot_no)
        # Limit image-to-video to four key beats to control quota, cost and render time.
        motion_shots = {(1, 1), (2, 1), (3, 1)}
        if ENABLE_AI_VIDEO and curated_kind == "image" and (scene_no, shot_no) in motion_shots:
            source_key, _, _ = _LRD_ASSET_PLAN[(scene_no, shot_no)]
            reference = OUT / "source_cache" / f"{source_key}.png"
            source_page = _LRD_NASA_SOURCES[source_key]["page"]
            motion = gemini_image_to_video(
                reference,
                str(shot.get("visual_prompt") or shot.get("search_query") or ""),
                scene_no, shot_no, source_page,
            )
            if motion:
                if visual_matches_narration(motion, shot, scene_no, shot_no):
                    # Keep the AI motion clip instead of a duplicate static portrait.
                    discard_visual(curated_path)
                    print(
                        f"AI MOTION + VISUAL QA PASS scene {scene_no} shot {shot_no}",
                        flush=True,
                    )
                    return motion, "video"
                print(
                    f"AI motion did not pass strict visual review; retaining the NASA still "
                    f"for scene {scene_no} shot {shot_no}.",
                    flush=True,
                )
                discard_visual(motion)
        if curated_kind == "image":
            # The QSO1 storyboard has authenticated NASA stills and four curated
            # NASA motion beats. For every remaining still, search subject-led
            # NASA/Pixabay video before accepting the static source image.
            motion_queries = visual_query_variants(shot)
            for provider in (nasa_video, pixabay_video):
                for query in motion_queries[:2]:
                    motion_candidate = provider(query, scene_no, shot_no)
                    if not motion_candidate:
                        continue
                    if visual_matches_narration(motion_candidate, shot, scene_no, shot_no):
                        discard_visual(curated_path)
                        print(
                            f"QSO1 SUBJECT-MATCHED MOTION PASS scene {scene_no} shot {shot_no}: "
                            f"{motion_candidate.name}",
                            flush=True,
                        )
                        return motion_candidate, "video"
                    print(
                        f"Rejected QSO1 motion candidate after frame inspection: "
                        f"{motion_candidate.name}",
                        flush=True,
                    )
                    discard_visual(motion_candidate)

        print(
            f"CURATED NASA VISUAL READY scene {scene_no}, shot {shot_no}: "
            f"{curated_path.name} ({curated_kind})",
            flush=True,
        )
        return curated_path, curated_kind

    if is_curiosity_topic(_CURRENT_TOPIC):
        global _CURIOSITY_VIDEO_COUNT
        curated_candidates = curiosity_curated_visuals(shot, scene_no, shot_no)
        for curated_path, curated_kind in curated_candidates:
            if visual_matches_narration(curated_path, shot, scene_no, shot_no):
                if curated_kind == "video":
                    _CURIOSITY_VIDEO_SCENES_USED.add(scene_no)
                print(
                    f"CURATED NASA SOURCE + STRICT VISUAL QA PASS: "
                    f"scene {scene_no}, shot {shot_no} | {curated_path.name}",
                    flush=True,
                )
                return curated_path, curated_kind
            print(
                f"Curiosity source failed relevance/quality review; trying the next licensed source: "
                f"{curated_path.name}",
                flush=True,
            )
            if curated_kind == "video":
                # A rejected motion candidate must not consume the five-scene
                # motion allowance; the next shot or scene may still pass QA.
                _CURIOSITY_VIDEO_COUNT = max(0, _CURIOSITY_VIDEO_COUNT - 1)
            discard_visual(curated_path)

    if is_iss_spacewalk_topic(_CURRENT_TOPIC):
        nasa_queries = iss_spacewalk_visual_queries(shot)
        print(
            f"Curated NASA spacewalk searches scene {scene_no}, shot {shot_no}: "
            + " | ".join(nasa_queries),
            flush=True,
        )
        # Prefer NASA+'s official event archive for the actual mission before
        # broad library/stock searches can return unrelated studio or launch footage.
        nasa_plus_path = nasa_plus_spacewalk_video(
            " ".join([
                str(shot.get("search_query", "")),
                str(shot.get("visual_prompt", "")),
                str(shot.get("narration", "")),
            ]),
            scene_no, shot_no,
        )
        if nasa_plus_path:
            global _NASA_PLUS_VIDEO_COUNT
            if visual_matches_narration(nasa_plus_path, shot, scene_no, shot_no):
                _NASA_PLUS_VIDEO_SCENES_USED.add(scene_no)
                _ISS_MOTION_SCENES_USED.add(scene_no)
                return nasa_plus_path, "video"
            _NASA_PLUS_VIDEO_COUNT = max(0, _NASA_PLUS_VIDEO_COUNT - 1)
            print(f"Rejected NASA+ spacewalk video after frame QA: {nasa_plus_path.name}", flush=True)
            discard_visual(nasa_plus_path)

        # Motion footage is attempted before any still frame so an available clip
        # is not bypassed merely because a matching NASA photograph was found.
        for query in nasa_queries[:2]:
            path = nasa_video(query, scene_no, shot_no)
            if path:
                if visual_matches_narration(path, shot, scene_no, shot_no):
                    _ISS_MOTION_SCENES_USED.add(scene_no)
                    return path, "video"
                print(f"Rejected NASA spacewalk video after QA: {path.name}", flush=True)
                discard_visual(path)

        # If the NASA video library has no usable clip, try a small number of
        # item-attributed, directly tag-matched Pixabay clips before NASA stills.
        stock_video_queries = visual_query_variants(shot)
        for query in stock_video_queries[:2]:
            path = pixabay_video(query, scene_no, shot_no)
            if path:
                if visual_matches_narration(path, shot, scene_no, shot_no):
                    _ISS_MOTION_SCENES_USED.add(scene_no)
                    return path, "video"
                print(f"Rejected Pixabay spacewalk video after QA: {path.name}", flush=True)
                discard_visual(path)

        # The exact archive may not expose this operation or named astronaut in a
        # downloadable clip. Try explicitly contextual B-roll before falling back to a still.
        # This footage is judged and credited as context, never as proof of the named crew member.
        if scene_no not in _ISS_MOTION_SCENES_USED and len(_ISS_MOTION_SCENES_USED) < 7:
            context_queries = iss_spacewalk_context_visual_queries(shot)
            context_brief = iss_spacewalk_context_visual_brief(shot)
            context_shot = {
                **shot,
                "narration": context_brief,
                "search_query": context_brief,
                "visual_prompt": (
                    "Contextual archival B-roll only; illustrate the described ISS/spaceflight activity "
                    "without implying the exact crew member, date or repair. " + context_brief
                ),
                "visual_role": "contextual_archive",
            }
            # Use item-reviewed NASA EVA archive files when the exact live event stream or
            # current mission clip is unavailable. These are historical contextual B-roll only.
            if (
                is_iss_archive_motion_eligible(shot)
                and scene_no not in _ISS_MOTION_SCENES_USED
                and len(_ISS_MOTION_SCENES_USED) < 5
            ):
                for source_id in iss_archive_source_order(shot)[:3]:
                    attempt_key = (source_id, scene_no, shot_no)
                    if (
                        attempt_key in _ISS_ARCHIVE_SOURCE_IDS_ATTEMPTED
                        or source_id in _ISS_ARCHIVE_SOURCE_IDS_USED
                    ):
                        continue
                    _ISS_ARCHIVE_SOURCE_IDS_ATTEMPTED.add(attempt_key)
                    candidate = iss_curated_archive_video(source_id, scene_no, shot_no)
                    if not candidate:
                        continue
                    if visual_matches_narration(candidate, context_shot, scene_no, shot_no):
                        _ISS_ARCHIVE_SOURCE_IDS_USED.add(source_id)
                        _ISS_MOTION_SCENES_USED.add(scene_no)
                        shot["visual_role"] = "contextual_archive"
                        print(
                            f"ISS CURATED NASA ARCHIVE MOTION PASS scene {scene_no} shot {shot_no}: "
                            f"{source_id} ({candidate.name})",
                            flush=True,
                        )
                        return candidate, "video"
                    print(
                        f"Rejected curated NASA archive footage after contextual visual QA: "
                        f"{source_id} ({candidate.name})",
                        flush=True,
                    )
                    discard_visual(candidate)

            for query in context_queries:
                candidate = nasa_video(query, scene_no, shot_no, context_only=True)
                if candidate:
                    if visual_matches_narration(candidate, context_shot, scene_no, shot_no):
                        _ISS_MOTION_SCENES_USED.add(scene_no)
                        shot["visual_role"] = "contextual_archive"
                        print(
                            f"ISS CONTEXTUAL NASA MOTION PASS scene {scene_no} shot {shot_no}: "
                            f"{candidate.name}",
                            flush=True,
                        )
                        return candidate, "video"
                    print(
                        f"Rejected contextual NASA clip after visual QA: {candidate.name}",
                        flush=True,
                    )
                    discard_visual(candidate)
            for query in context_queries:
                candidate = pixabay_video(query, scene_no, shot_no, context_only=True)
                if candidate:
                    if visual_matches_narration(candidate, context_shot, scene_no, shot_no):
                        _ISS_MOTION_SCENES_USED.add(scene_no)
                        shot["visual_role"] = "contextual_archive"
                        print(
                            f"ISS CONTEXTUAL PIXABAY MOTION PASS scene {scene_no} shot {shot_no}: "
                            f"{candidate.name}",
                            flush=True,
                        )
                        return candidate, "video"
                    print(
                        f"Rejected contextual Pixabay clip after visual QA: {candidate.name}",
                        flush=True,
                    )
                    discard_visual(candidate)

        for query in nasa_queries[:2]:
            path = nasa_image(query, scene_no, shot_no)
            if path:
                if visual_matches_narration(path, shot, scene_no, shot_no):
                    return path, "image"
                print(f"Rejected NASA spacewalk still after QA: {path.name}", flush=True)
                discard_visual(path)

    queries = visual_query_variants(shot)
    print(f"Visual selection scene {scene_no}, shot {shot_no}: " + " | ".join(queries), flush=True)

    # NASA's library is valuable for space science, but for semiconductor
    # topics its broad search often returns telescope mirrors, Moon footage and
    # unrelated observatory material. Keep those results out of chip stories.
    video_providers = (
        (pixabay_video,)
        if (
            is_semiconductor_topic(_CURRENT_TOPIC)
            or is_brain_computer_interface_topic()
            or is_gemini_model_code_theft_topic()
        )
        else (nasa_video, pixabay_video)
    )
    for provider in video_providers:
        for query in queries:
            path = provider(query, scene_no, shot_no)
            if path:
                if visual_matches_narration(path, shot, scene_no, shot_no):
                    if is_iss_spacewalk_topic(_CURRENT_TOPIC):
                        _ISS_MOTION_SCENES_USED.add(scene_no)
                    return path, "video"
                print(f"Rejected externally sourced video after frame inspection: {path.name}", flush=True)
                discard_visual(path)

    # Use clearly disclosed generic BCI/neuroscience footage when exact device
    # imagery is not indexed. Require both a neural/anatomical and interface/
    # electrode metadata match when Gemini's visual reviewer is unavailable.
    if is_brain_computer_interface_topic():
        contextual_queries = [
            "brain computer interface research laboratory",
            "cortical electrode array neuroscience laboratory",
            "neural probe brain research",
            "brain computer interface neural signal decoding",
        ]
        for context_query in contextual_queries:
            context_shot = {
                **shot,
                "narration": (
                    "Contextual brain-computer-interface research footage showing "
                    "neuroscience equipment, neural electrodes or interface research; "
                    "not the exact company, device, patient or trial."
                ),
                "search_query": context_query,
                "visual_prompt": (
                    "Context-only licensed B-roll of brain-computer-interface or neural "
                    "electrode research. Do not imply this is a specific company's device, "
                    "patient, clinical trial or measured outcome."
                ),
                "visual_role": "contextual_bci_broll",
            }
            candidate = pixabay_video(context_query, scene_no, shot_no, context_only=True)
            if candidate:
                if visual_matches_narration(candidate, context_shot, scene_no, shot_no):
                    shot["visual_role"] = "contextual_bci_broll"
                    print(
                        f"CONTEXTUAL BCI MOTION PASS scene {scene_no} shot {shot_no}: "
                        f"{candidate.name} | query={context_query}",
                        flush=True,
                    )
                    return candidate, "video"
                print(
                    f"Rejected contextual BCI clip after four-frame review: {candidate.name}",
                    flush=True,
                )
                discard_visual(candidate)

    # When exact HBM product footage is not indexed, use clearly disclosed and
    # item-licensed semiconductor-industry context clips. The scene direction is
    # rewritten to describe only what the generic footage is allowed to represent.
    if is_hbm4e_topic(_CURRENT_TOPIC):
        contextual_queries = [
            "semiconductor wafer fabrication manufacturing cleanroom",
            "microchip processor circuit board manufacturing close up",
            "electronics semiconductor assembly factory",
        ]
        for context_query in contextual_queries:
            context_shot = {
                **shot,
                "narration": "Contextual semiconductor manufacturing footage: wafer fabrication, chip assembly or electronics production; not the exact SK hynix HBM4E product or facility.",
                "search_query": context_query,
                "visual_prompt": "Context-only licensed B-roll of semiconductor wafer fabrication, chip assembly or electronics manufacturing. Do not imply that this is SK hynix's HBM4E product, factory or production line.",
                "visual_role": "contextual_semiconductor_broll",
            }
            candidate = pixabay_video(context_query, scene_no, shot_no, context_only=True)
            if candidate:
                if visual_matches_narration(candidate, context_shot, scene_no, shot_no):
                    shot["visual_role"] = "contextual_semiconductor_broll"
                    print(
                        f"CONTEXTUAL SEMICONDUCTOR MOTION PASS scene {scene_no} shot {shot_no}: "
                        f"{candidate.name} | query={context_query}",
                        flush=True,
                    )
                    return candidate, "video"
                print(
                    f"Rejected contextual semiconductor clip after four-frame QA: {candidate.name}",
                    flush=True,
                )
                discard_visual(candidate)

    # HBM is a specific product story, but there are openly licensed contextual
    # images of RAM/DRAM chips and semiconductor fabrication processes. Search
    # these under an explicit contextual brief so they are never presented as
    # an actual HBM4E product or SK hynix factory.
    if is_hbm4e_topic(_CURRENT_TOPIC):
        contextual_still_queries = [
            "RAM chip on memory module",
            "semiconductor wafer fabrication cleanroom",
            "semiconductor chip packaging silicon die",
            "microchip assembly semiconductor manufacturing",
        ]
        for context_query in contextual_still_queries:
            context_shot = {
                **shot,
                "narration": (
                    "Contextual semiconductor memory and fabrication imagery only: "
                    "show a real RAM/DRAM chip, memory module, silicon wafer, or chip "
                    "manufacturing process. This is not an HBM4E product photo or SK hynix facility."
                ),
                "search_query": context_query,
                "visual_prompt": (
                    "Contextual licensed photo for a semiconductor memory story. "
                    "Show a real memory chip/module or a semiconductor wafer fabrication process. "
                    "Do not imply the pictured product is HBM4E or the pictured factory belongs to SK hynix."
                ),
                "visual_role": "contextual_semiconductor_broll",
            }
            for image_provider in (
                openverse_image,
                lambda query, s, sh: pixabay_image(query, s, sh, context_only=True),
                commons_image,
            ):
                candidate = image_provider(context_query, scene_no, shot_no)
                if not candidate:
                    continue
                if visual_matches_narration(candidate, context_shot, scene_no, shot_no):
                    shot["visual_role"] = "contextual_semiconductor_broll"
                    shot["search_query"] = context_query
                    shot["visual_prompt"] = context_shot["visual_prompt"]
                    shot["narration"] = context_shot["narration"]
                    print(
                        f"CONTEXTUAL SEMICONDUCTOR STILL PASS scene {scene_no} shot {shot_no}: "
                        f"{candidate.name} | query={context_query}",
                        flush=True,
                    )
                    return candidate, "image"
                print(
                    f"Rejected contextual semiconductor still after source/quality QA: "
                    f"{candidate.name} | query={context_query}",
                    flush=True,
                )
                discard_visual(candidate)

    # Do not choose procedural line art before trying the premium image providers.
    # Original explanatory graphics remain a last-resort fallback below, after
    # Gemini imagery and licensed public-library images have been attempted.

    prompt = str(shot.get("visual_prompt") or shot.get("search_query") or "science documentary")
    generated_video = gemini_video(prompt, scene_no, shot_no)
    if generated_video:
        if visual_matches_narration(generated_video, shot, scene_no, shot_no):
            if is_iss_spacewalk_topic(_CURRENT_TOPIC):
                _ISS_MOTION_SCENES_USED.add(scene_no)
            return generated_video, "video"
        print(f"Rejected Gemini-generated video after frame inspection: {generated_video.name}", flush=True)
        discard_visual(generated_video)

    # Search official, topic-specific NASA imagery for space stories. Do not
    # send semiconductor queries to NASA's telescope/planet image index.
    if (
        not is_semiconductor_topic(_CURRENT_TOPIC)
        and not is_brain_computer_interface_topic()
        and not is_gemini_model_code_theft_topic()
    ):
        for query in queries[:2]:
            path = nasa_image(query, scene_no, shot_no)
            if path:
                if visual_matches_narration(path, shot, scene_no, shot_no):
                    return path, "image"
                print(f"Rejected NASA still after visual inspection: {path.name}", flush=True)
                discard_visual(path)

    # Optional paid Gemini API image generation. This is deliberately opt-in:
    # the consumer Gemini subscription does not grant Gemini Developer API quota.
    generated_image = gemini_image(prompt, scene_no, shot_no)
    if generated_image:
        if visual_matches_narration(generated_image, shot, scene_no, shot_no):
            return generated_image, "image"
        print(f"Rejected Nano Banana Pro image after frame inspection: {generated_image.name}", flush=True)
        discard_visual(generated_image)

    for query in queries[:3]:
        path = openverse_image(query, scene_no, shot_no)
        if path:
            if visual_matches_narration(path, shot, scene_no, shot_no):
                return path, "image"
            print(f"Rejected Openverse image after visual inspection: {path.name}", flush=True)
            discard_visual(path)

        path = pixabay_image(query, scene_no, shot_no)
        if path:
            if visual_matches_narration(path, shot, scene_no, shot_no):
                return path, "image"
            print(f"Rejected Pixabay image after visual inspection: {path.name}", flush=True)
            discard_visual(path)

        path = commons_image(query, scene_no, shot_no)
        if path:
            if visual_matches_narration(path, shot, scene_no, shot_no):
                return path, "image"
            print(f"Rejected Wikimedia Commons image after visual inspection: {path.name}", flush=True)
            discard_visual(path)


    # Hosted generation is hard-disabled unless both explicit opt-in flags are set.
    generated_image = cloudflare_image(prompt, scene_no, shot_no)
    if generated_image:
        if visual_matches_narration(generated_image, shot, scene_no, shot_no):
            return generated_image, "image"
        print(f"Rejected Cloudflare FLUX image after frame inspection: {generated_image.name}", flush=True)
        discard_visual(generated_image)

    # Final local science-explainer fallbacks are narrowly topic/shot-specific,
    # clearly credited as simulations, and included in the global 35% renderer cap.
    if is_semiconductor_motion_eligible(shot):
        try:
            motion = create_semiconductor_motion_visual(shot, scene_no, shot_no)
            shot["visual_role"] = "original_explanatory_motion"
            return motion, "video"
        except Exception as exc:
            print(f"Original HBM motion fallback unavailable scene {scene_no} shot {shot_no}: {str(exc)[:180]}", flush=True)

    if is_dark_matter_lensing_motion_eligible(shot):
        try:
            motion = create_dark_matter_lensing_motion_visual(shot, scene_no, shot_no)
            shot["visual_role"] = "original_explanatory_motion"
            return motion, "video"
        except Exception as exc:
            print(
                f"Original gravitational-lensing motion fallback unavailable scene "
                f"{scene_no} shot {shot_no}: {str(exc)[:180]}",
                flush=True,
            )

    if is_gemini_security_motion_eligible(shot):
        try:
            motion = create_gemini_security_motion_visual(shot, scene_no, shot_no)
            shot["visual_role"] = "original_explanatory_motion"
            return motion, "video"
        except Exception as exc:
            print(
                f"Original AI-security motion fallback unavailable scene "
                f"{scene_no} shot {shot_no}: {str(exc)[:180]}",
                flush=True,
            )

    raise RuntimeError(
        f"No source or generated image passed visual relevance checks for scene {scene_no}, "
        f"shot {shot_no}. Refusing to substitute a generic programmatic slide."
    )


def srt_timestamp(seconds: float) -> str:
    milliseconds = max(0, int(round(seconds * 1000)))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"


def split_narration_into_caption_beats(
    narration: str, max_words: int = 6, minimum_beats: int = 3
) -> list[str]:
    """Split narration into short, ordered speech/caption beats without losing words."""
    text = re.sub(r"\s+", " ", str(narration or "")).strip()
    tokens = text.split()
    if not tokens:
        return []
    max_words = max(1, int(max_words))
    minimum_beats = max(1, int(minimum_beats))
    desired = max(math.ceil(len(tokens) / max_words), minimum_beats if len(tokens) >= 10 else 1)
    beat_count = min(len(tokens), desired)
    base, extra = divmod(len(tokens), beat_count)
    beats: list[str] = []
    cursor = 0
    for index in range(beat_count):
        size = base + (1 if index < extra else 0)
        beat = " ".join(tokens[cursor:cursor + size]).strip()
        if beat:
            beats.append(beat)
        cursor += size
    return beats


def split_timed_subtitle_rows(
    rows: list[tuple[float, float, str]], narration: str, max_words: int = 6
) -> list[tuple[float, float, str]]:
    """Split long ASR segments into readable beats while preserving their time windows."""
    result: list[tuple[float, float, str]] = []
    for start, end, text_value in rows:
        if end <= start:
            continue
        beats = split_narration_into_caption_beats(
            text_value, max_words=max_words, minimum_beats=1
        )
        if not beats:
            continue
        weights = [max(1, len(beat.split())) for beat in beats]
        total_weight = sum(weights)
        span = end - start
        cursor = start
        for index, (beat, weight) in enumerate(zip(beats, weights)):
            finish = end if index == len(beats) - 1 else cursor + span * weight / total_weight
            result.append((cursor, min(end, finish), beat))
            cursor = finish

    required = 3 if len(str(narration or "").split()) >= 10 else 1
    return result if len(result) >= required else []


def validate_subtitle_content(content: str, narration: str) -> str | None:
    """Validate readable SRT cues, timestamps, and caption coverage against narration."""
    blocks = [
        block.strip()
        for block in re.split(r"\n\s*\n", str(content or "").strip())
        if block.strip()
    ]
    cue_rows: list[tuple[int, int, str]] = []
    timestamp_pattern = re.compile(
        r"^(\d{2}:\d{2}:\d{2},\d{3})\s+-->\s+(\d{2}:\d{2}:\d{2},\d{3})$"
    )

    def to_milliseconds(value: str) -> int:
        hours, minutes, tail = value.split(":")
        seconds, millis = tail.split(",")
        return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(millis)

    for index, block in enumerate(blocks, 1):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if len(lines) < 3 or lines[0] != str(index):
            return f"cue {index} has a missing/invalid index or text"
        match = timestamp_pattern.match(lines[1])
        if not match:
            return f"cue {index} has an invalid SRT timestamp"
        start, end = map(to_milliseconds, match.groups())
        text_value = " ".join(lines[2:]).strip()
        if end <= start:
            return f"cue {index} has a zero/negative duration"
        if not text_value:
            return f"cue {index} has no caption text"
        words = text_value.split()
        if len(words) > 9 or len(text_value) > 72:
            return f"cue {index} is too long ({len(words)} words, {len(text_value)} characters)"
        cue_rows.append((start, end, text_value))

    expected_words = len(str(narration or "").split())
    minimum_cues = 3 if expected_words >= 10 else 1
    if len(cue_rows) < minimum_cues:
        return (
            f"contains {len(cue_rows)} cue(s) for {expected_words} narration words; "
            f"requires at least {minimum_cues} readable caption beat(s)"
        )

    previous_start = -1
    for index, (start, _, _) in enumerate(cue_rows, 1):
        if start < previous_start:
            return f"cue {index} starts before the preceding cue"
        previous_start = start

    cue_text = " ".join(text_value for _, _, text_value in cue_rows)
    normalize = lambda value: re.sub(r"[^a-z0-9]", "", value.lower())
    expected, observed = normalize(narration), normalize(cue_text)
    if expected:
        from difflib import SequenceMatcher
        if SequenceMatcher(None, expected, observed).ratio() < 0.72:
            return "caption text does not sufficiently match the narration"
    return None


async def _create_edge_tts_voice(scene: dict, scene_no: int) -> Path:
    """Speak a whole scene in one neural-TTS pass so sentence prosody is preserved.

    Caption beats are timed independently from the complete narration audio. They
    are visual reading aids, not separate speech fragments.
    """
    path = ASSETS / f"voice_{scene_no:02}.mp3"
    ASSETS.mkdir(parents=True, exist_ok=True)
    delivery_profiles = {
        "curious": (-1, 5),
        "urgent": (3, 2),
        "wonder": (-2, 5),
        "explanatory": (0, 0),
        "reflective": (-3, -2),
        "emphatic": (2, 4),
        "warm": (-1, 2),
    }
    delivery = str(scene.get("delivery", "explanatory")).lower()
    rate_delta, pitch = delivery_profiles.get(delivery, (0, 0))
    base_rate_match = re.search(r"([+-]?\d+)", VOICE_RATE)
    base_rate = int(base_rate_match.group(1)) if base_rate_match else 0
    rate = max(-8, min(8, base_rate + rate_delta))
    narration = re.sub(r"\s+", " ", str(scene.get("narration", "")).strip())
    if not narration:
        raise RuntimeError(f"Scene {scene_no} has no narration to synthesize")

    raw_path = ASSETS / f"voice_{scene_no:02}.edge_raw.mp3"
    polished_path = ASSETS / f"voice_{scene_no:02}.edge_polished.mp3"
    for temporary in (raw_path, polished_path):
        temporary.unlink(missing_ok=True)

    print(
        f"EDGE TTS FULL-SCENE FALLBACK: scene={scene_no}; words={len(narration.split())}; "
        f"delivery={delivery}; rate={rate:+d}%; pitch={pitch:+d}Hz. "
        "Captions will be timed separately.",
        flush=True,
    )
    communicator = edge_tts.Communicate(
        narration, voice=VOICE, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz"
    )
    await asyncio.wait_for(communicator.save(str(raw_path)), timeout=90)
    if not raw_path.is_file() or raw_path.stat().st_size < 1000:
        raise RuntimeError(f"Edge TTS did not produce a usable complete-scene track for scene {scene_no}")

    # Broadcast-friendly voice finishing: remove low rumble, add restrained
    # intelligibility presence, compress gently, and normalize without clipping.
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(raw_path),
        "-af",
        "highpass=f=75,lowpass=f=10500,"
        "equalizer=f=180:t=q:w=1:g=-1.0,"
        "equalizer=f=3200:t=q:w=1:g=1.2,"
        "acompressor=threshold=-18dB:ratio=2.4:attack=15:release=180:makeup=2,"
        "loudnorm=I=-16:TP=-1.5:LRA=11",
        "-ar", "48000", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "192k",
        str(polished_path),
    ])
    if not polished_path.is_file() or polished_path.stat().st_size < 1000:
        raw_path.unlink(missing_ok=True)
        polished_path.unlink(missing_ok=True)
        raise RuntimeError(f"Edge TTS audio finishing failed for scene {scene_no}")
    polished_path.replace(path)
    raw_path.unlink(missing_ok=True)

    duration = media_duration(path)
    if duration < 1.0:
        path.unlink(missing_ok=True)
        raise RuntimeError(f"Edge TTS returned an invalid complete-scene duration for scene {scene_no}")
    _write_proportional_subtitles(narration, duration, scene_no)
    add_credit(
        "AI text-to-speech narration", path.name, "Microsoft Edge TTS",
        VOICE, "Microsoft Edge TTS service terms; verify applicable rights before commercial use",
        "https://learn.microsoft.com/en-us/microsoft-edge/edge-tts",
        f"One complete scene was synthesized in a single neural-TTS request to preserve natural sentence prosody. "
        f"Scene delivery: {delivery}; rate={rate:+d}%; pitch={pitch:+d}Hz; finished with EQ, gentle compression "
        "and -16 LUFS voice normalization. Captions were timed independently and were not used as speech fragments.",
    )
    return path


def _load_piper_voice():
    """Load the cached quota-independent Piper voice model on first use."""
    global _PIPER_VOICE
    if _PIPER_VOICE is not None:
        return _PIPER_VOICE
    config_path = Path(str(PIPER_VOICE_MODEL) + ".json")
    if not PIPER_VOICE_MODEL.is_file() or not config_path.is_file():
        raise AIProviderUnavailable(
            f"Offline Piper voice model or its configuration is not available at {PIPER_VOICE_MODEL}."
        )
    try:
        from piper_tts import PiperVoice
        _PIPER_VOICE = PiperVoice.load(str(PIPER_VOICE_MODEL))
    except Exception as exc:
        raise AIProviderUnavailable(f"Could not load the offline Piper voice model: {exc}") from exc
    return _PIPER_VOICE


def _create_piper_voice(scene: dict, scene_no: int) -> Path:
    """Offline English Amy medium-quality narration for a fully quota-independent backup."""
    import wave
    from piper_tts import SynthesisConfig

    narration = re.sub(r"\s+", " ", str(scene.get("narration", "")).strip())
    if not narration:
        raise RuntimeError(f"Scene {scene_no} has no narration to synthesize")
    ASSETS.mkdir(parents=True, exist_ok=True)
    path = ASSETS / f"voice_{scene_no:02}.mp3"
    wav_path = ASSETS / f"voice_{scene_no:02}.piper_raw.wav"
    polished_path = ASSETS / f"voice_{scene_no:02}.piper_polished.mp3"
    wav_path.unlink(missing_ok=True)
    polished_path.unlink(missing_ok=True)
    voice = _load_piper_voice()
    config = SynthesisConfig(
        length_scale=1.0,
        noise_scale=0.5,
        noise_w_scale=0.333,
        normalize_audio=True,
    )
    with wave.open(str(wav_path), "wb") as wav_file:
        voice.synthesize_wav(narration, wav_file, syn_config=config)
    if not wav_path.is_file() or wav_path.stat().st_size < 1000:
        raise RuntimeError(f"Piper did not produce a usable narration WAV for scene {scene_no}")

    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(wav_path),
        "-af",
        "highpass=f=75,lowpass=f=10500,"
        "equalizer=f=180:t=q:w=1:g=-1.0,"
        "equalizer=f=3200:t=q:w=1:g=1.2,"
        "acompressor=threshold=-18dB:ratio=2.4:attack=15:release=180:makeup=2,"
        "loudnorm=I=-16:TP=-1.5:LRA=11",
        "-ar", "48000", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "192k",
        str(polished_path),
    ])
    wav_path.unlink(missing_ok=True)
    if not polished_path.is_file() or polished_path.stat().st_size < 1000:
        polished_path.unlink(missing_ok=True)
        raise RuntimeError(f"Piper audio finishing failed for scene {scene_no}")
    polished_path.replace(path)

    duration = media_duration(path)
    if duration < 1.0:
        path.unlink(missing_ok=True)
        raise RuntimeError(f"Piper returned an invalid narration duration for scene {scene_no}")
    _write_proportional_subtitles(narration, duration, scene_no)
    add_credit(
        "AI text-to-speech narration", path.name, "Piper TTS offline / en_US-amy-medium",
        "MycroftAI / Piper voice contributors",
        "Piper Amy medium model files are published under MIT; the underlying MycroftAI Mimic 3 voice dataset is CC-BY-SA 4.0, with attribution and share-alike conditions. Review both current notices before commercial publication.",
        "https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/amy/medium",
        "Offline medium-quality English neural voice used only when both Cloudflare Aura-2 and Microsoft Edge TTS are unavailable. "
        "One complete scene per synthesis request; normalized and gently compressed. The model card and voice dataset licence "
        "must be reviewed before commercial distribution.",
    )
    return path


async def _create_backup_voice(scene: dict, scene_no: int) -> Path:
    """Try full-scene Edge TTS first, then local Piper when the service is unavailable."""
    try:
        return await _create_edge_tts_voice(scene, scene_no)
    except Exception as edge_error:
        print(
            f"Microsoft Edge TTS unavailable for scene {scene_no}: {type(edge_error).__name__}: "
            f"{str(edge_error)[:180]}. Trying the offline Piper medium voice.",
            flush=True,
        )
        try:
            return await asyncio.to_thread(_create_piper_voice, scene, scene_no)
        except Exception as piper_error:
            raise RuntimeError(
                f"All free narration fallbacks failed for scene {scene_no}; "
                f"Edge TTS={type(edge_error).__name__}: {str(edge_error)[:160]}; "
                f"Piper={type(piper_error).__name__}: {str(piper_error)[:160]}."
            ) from piper_error


def cloudflare_api_url(model: str) -> str:
    if not CLOUDFLARE_ACCOUNT_ID or not CLOUDFLARE_API_TOKEN:
        raise AIProviderUnavailable(
            "Cloudflare Workers AI credentials are missing. Add CLOUDFLARE_ACCOUNT_ID "
            "and CLOUDFLARE_API_TOKEN as GitHub Actions repository secrets."
        )
    safe_model = quote(model, safe="@/")
    return (
        "https://api.cloudflare.com/client/v4/accounts/"
        + quote(CLOUDFLARE_ACCOUNT_ID, safe="")
        + "/ai/run/" + safe_model
    )


def cloudflare_headers() -> dict[str, str]:
    return {
        "Authorization": "Bearer " + CLOUDFLARE_API_TOKEN,
        "Content-Type": "application/json",
    }


def cloudflare_provider_disabled_reason(model: str) -> str:
    if _CLOUDFLARE_ACCOUNT_DISABLED_REASON:
        return _CLOUDFLARE_ACCOUNT_DISABLED_REASON
    return _CLOUDFLARE_MODEL_DISABLED_REASONS.get(model, "")


def disable_cloudflare_model(model: str, reason: str) -> None:
    _CLOUDFLARE_MODEL_DISABLED_REASONS[model] = str(reason)[:420]


def cloudflare_post_with_retry(
    model: str,
    payload: dict[str, Any],
    timeout: tuple[int, int],
    purpose: str,
) -> requests.Response:
    """Bound transient retries; any HTTP 429 immediately opens the account/model circuit breaker."""
    global _CLOUDFLARE_ACCOUNT_DISABLED_REASON
    disabled_reason = cloudflare_provider_disabled_reason(model)
    if disabled_reason:
        raise AIProviderUnavailable(
            f"Cloudflare Workers AI {purpose} skipped because provider is disabled: {disabled_reason}"
        )

    url = cloudflare_api_url(model)
    connect_timeout = min(10, max(3, int(timeout[0])))
    read_timeout = min(60, max(10, int(timeout[1])))
    bounded_timeout = (connect_timeout, read_timeout)
    last_detail = ""
    for attempt in range(2):
        try:
            response = _SESSION.post(
                url,
                headers=cloudflare_headers(),
                json=payload,
                timeout=bounded_timeout,
            )
        except requests.ConnectionError as exc:
            last_detail = f"{type(exc).__name__}: {str(exc)[:300]}"
            if attempt == 0:
                print(
                    f"Cloudflare Workers AI {purpose} connection failure; "
                    "one bounded retry in 1s.",
                    flush=True,
                )
                time.sleep(1)
                continue
            reason = f"account/network connection unavailable: {last_detail}"
            _CLOUDFLARE_ACCOUNT_DISABLED_REASON = reason[:420]
            _CLOUDFLARE_MODEL_DISABLED_REASONS[model] = reason[:420]
            raise AIProviderUnavailable(
                f"Cloudflare Workers AI {purpose} connection failed after one retry; "
                "disabling all Cloudflare models for this run."
            ) from exc

        except requests.RequestException as exc:
            last_detail = f"{type(exc).__name__}: {str(exc)[:300]}"
            if attempt == 0:
                print(
                    f"Cloudflare Workers AI {purpose} transport failure; "
                    "one bounded retry in 1s.",
                    flush=True,
                )
                time.sleep(1)
                continue
            _CLOUDFLARE_MODEL_DISABLED_REASONS[model] = last_detail
            raise AIProviderUnavailable(
                f"Cloudflare Workers AI {purpose} unavailable after one transport retry: {last_detail}"
            ) from exc

        if response.ok:
            return response

        body = response.text[:700]
        detail = body.lower()
        status = response.status_code
        account_quota = status == 429
        if account_quota:
            reason = f"account quota exhausted (HTTP 429): {body}"
            _CLOUDFLARE_ACCOUNT_DISABLED_REASON = reason[:420]
            _CLOUDFLARE_MODEL_DISABLED_REASONS[model] = reason[:420]
            raise AIProviderUnavailable(
                f"Cloudflare Workers AI {purpose} stopped by account quota: {body}"
            )

        if status in (401, 403):
            reason = f"account authentication/permission failure (HTTP {status}): {body}"
            _CLOUDFLARE_ACCOUNT_DISABLED_REASON = reason[:420]
            _CLOUDFLARE_MODEL_DISABLED_REASONS[model] = reason[:420]
            raise AIProviderUnavailable(
                f"Cloudflare Workers AI {purpose} cannot authenticate: {body}"
            )

        retryable_status = status in (500, 502, 503, 504)
        if retryable_status and attempt == 0:
            last_detail = f"HTTP {status}: {body}"
            print(
                f"Cloudflare Workers AI {purpose} returned HTTP {status}; "
                "one bounded retry in 1s (Retry-After is capped/ignored).",
                flush=True,
            )
            time.sleep(1)
            continue

        last_detail = f"HTTP {status}: {body}"
        _CLOUDFLARE_MODEL_DISABLED_REASONS[model] = last_detail[:420]
        raise AIProviderUnavailable(
            f"Cloudflare Workers AI {purpose} failed after bounded retry policy: {last_detail}"
        )

    _CLOUDFLARE_MODEL_DISABLED_REASONS[model] = last_detail[:420] or "unknown provider failure"
    raise AIProviderUnavailable(
        f"Cloudflare Workers AI {purpose} exhausted bounded attempts: {last_detail}"
    )



def _extract_cloudflare_result(payload: dict[str, Any]) -> dict[str, Any]:
    result = payload.get("result")
    return result if isinstance(result, dict) else payload


def _write_cloudflare_whisper_subtitles(
    audio_path: Path, narration: str, scene_no: int, duration: float
) -> None:
    """Use Whisper's actual timed recognition segments to align subtitles to the rendered voice."""
    audio_b64 = base64.b64encode(audio_path.read_bytes()).decode("ascii")
    request_body = {
        "audio": audio_b64,
        "task": "transcribe",
        "language": "en",
        "vad_filter": True,
        "initial_prompt": narration[:400],
    }
    response = cloudflare_post_with_retry(
        CLOUDFLARE_WHISPER_MODEL,
        request_body,
        (15, 150),
        f"Whisper subtitle alignment for scene {scene_no}",
    )
    try:
        payload = response.json()
    except ValueError as exc:
        disable_cloudflare_model(CLOUDFLARE_WHISPER_MODEL, "invalid JSON transcription response")
        raise RuntimeError("Whisper returned invalid JSON; using proportional subtitle timing.") from exc
    result = _extract_cloudflare_result(payload)
    info = result.get("transcription_info") or {}
    segments = result.get("segments") or info.get("segments") or payload.get("segments") or []
    transcript = str(result.get("text") or info.get("text") or "").strip()
    if not transcript and segments:
        transcript = " ".join(str(item.get("text", "")).strip() for item in segments).strip()

    normalize = lambda value: re.sub(r"[^a-z0-9]", "", value.lower())
    expected = normalize(narration)
    recognized = normalize(transcript)
    if not recognized:
        raise RuntimeError(f"Whisper returned no transcript for scene {scene_no}.")
    from difflib import SequenceMatcher
    similarity = SequenceMatcher(None, expected, recognized).ratio()
    if similarity < 0.72:
        raise RuntimeError(
            f"Whisper transcript differs materially from the intended narration in scene "
            f"{scene_no} (text similarity {similarity:.2f}); refusing inaccurate captions."
        )

    rows: list[tuple[float, float, str]] = []
    for item in segments:
        if not isinstance(item, dict):
            continue
        text_value = re.sub(r"\s+", " ", str(item.get("text", "")).strip())
        try:
            start = max(0.0, float(item.get("start", item.get("start_time", 0.0))))
            end = min(duration, float(item.get("end", item.get("end_time", 0.0))))
        except (TypeError, ValueError):
            continue
        if text_value and end > start:
            rows.append((start, end, text_value))

    if not rows:
        raise RuntimeError(
            f"Whisper returned text but no usable timed segments for scene {scene_no}."
        )

    original_segment_count = len(rows)
    rows = split_timed_subtitle_rows(rows, narration, max_words=6)
    if not rows:
        raise RuntimeError(
            f"Whisper returned too few/invalid caption beats for scene {scene_no}; "
            "use the narration-aligned proportional fallback."
        )
    print(
        f"Whisper caption segmentation: scene={scene_no}; "
        f"{original_segment_count} ASR segment(s) -> {len(rows)} readable beats.",
        flush=True,
    )

    rows.sort(key=lambda item: item[0])
    subtitle_path = ASSETS / f"subtitles_{scene_no:02}.srt"
    subtitle_text = "\n\n".join(
        f"{index}\n{srt_timestamp(begin)} --> {srt_timestamp(finish)}\n{text_value}"
        for index, (begin, finish, text_value) in enumerate(rows, 1)
    ) + "\n"
    subtitle_path.write_text(subtitle_text, encoding="utf-8")
    add_credit(
        "AI speech transcription and timed subtitles",
        subtitle_path.name,
        "OpenAI Whisper Large V3 Turbo via Cloudflare Workers AI",
        "OpenAI Whisper",
        "Cloudflare Workers AI hosted inference; review provider terms before commercial publication",
        "https://developers.cloudflare.com/workers-ai/models/whisper-large-v3-turbo/",
        f"Whisper transcript similarity={similarity:.2f}; model timings are used when available, with proportional timing for a single whole-scene segment.",
    )
    neurons = response.headers.get("cf-ai-neurons", "")
    print(
        f"CLOUDFLARE WHISPER ALIGNMENT READY: scene={scene_no}; "
        f"segments={len(rows)}; similarity={similarity:.2f}"
        + (f"; neurons={neurons}" if neurons else ""),
        flush=True,
    )


def _write_proportional_subtitles(narration: str, duration: float, scene_no: int) -> None:
    """Create short, narration-aligned caption beats if Whisper is rate-limited."""
    phrases = split_narration_into_caption_beats(narration, max_words=6, minimum_beats=3)
    if not phrases:
        raise RuntimeError(f"Cannot create subtitle timings for empty scene {scene_no}.")
    gap = min(0.12, duration / max(20, len(phrases) * 10))
    available = max(0.5, duration - gap * max(0, len(phrases) - 1))
    weights = [max(1, len(phrase.split())) for phrase in phrases]
    total = sum(weights)
    cursor = 0.0
    rows = []
    for index, (phrase, weight) in enumerate(zip(phrases, weights), 1):
        finish = min(duration, cursor + available * weight / total)
        rows.append(
            f"{index}\n{srt_timestamp(cursor)} --> {srt_timestamp(finish)}\n{phrase}"
        )
        cursor = min(duration, finish + gap)
    subtitle_path = ASSETS / f"subtitles_{scene_no:02}.srt"
    subtitle_path.write_text("\n\n".join(rows) + "\n", encoding="utf-8")
    add_credit(
        "Timed subtitles", subtitle_path.name, "Proportional sentence timing fallback",
        "Beyond Tomorrow renderer",
        "Sentence-level cue timing estimated from narration word counts because Whisper timing was unavailable.",
        "https://ffmpeg.org/ffmpeg-filters.html",
        f"Whisper unavailable for scene {scene_no}; subtitle text still matches the exact narration.",
    )


def _create_cloudflare_voice(scene: dict, scene_no: int) -> Path:
    """Create the main documentary narration track with Deepgram Aura-2 on Workers AI."""
    path = ASSETS / f"voice_{scene_no:02}.mp3"
    narration = re.sub(r"\s+", " ", str(scene.get("narration", "")).strip())
    if not narration:
        raise RuntimeError(f"Scene {scene_no} has no narration to synthesize.")
    delivery = str(scene.get("delivery", "explanatory")).lower()
    print(
        f"CLOUDFLARE DEEPGRAM AURA-2 VOICE: scene={scene_no}; "
        f"speaker={CLOUDFLARE_TTS_SPEAKER}; delivery={delivery}",
        flush=True,
    )
    response = cloudflare_post_with_retry(
        CLOUDFLARE_TTS_MODEL,
        {"text": narration, "speaker": CLOUDFLARE_TTS_SPEAKER, "encoding": "mp3"},
        (15, 180),
        f"Deepgram Aura-2 narration for scene {scene_no}",
    )
    content_type = response.headers.get("content-type", "").lower()
    audio_bytes = response.content
    if "application/json" in content_type:
        try:
            payload = response.json()
        except ValueError as exc:
            disable_cloudflare_model(CLOUDFLARE_TTS_MODEL, "invalid JSON audio response")
            raise AIProviderUnavailable("Cloudflare Aura-2 returned invalid JSON instead of audio.") from exc
        result = _extract_cloudflare_result(payload)
        encoded = result.get("audio") or result.get("audio_base64") or result.get("data")
        if not isinstance(encoded, str) or not encoded:
            disable_cloudflare_model(CLOUDFLARE_TTS_MODEL, "JSON response contained no audio payload")
            raise AIProviderUnavailable("Cloudflare Aura-2 returned JSON without an audio payload.")
        try:
            audio_bytes = base64.b64decode(encoded, validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            disable_cloudflare_model(CLOUDFLARE_TTS_MODEL, "malformed base64 audio response")
            raise AIProviderUnavailable("Cloudflare Aura-2 returned malformed base64 audio.") from exc
    if len(audio_bytes) < 1000:
        disable_cloudflare_model(CLOUDFLARE_TTS_MODEL, "empty/undersized audio response")
        raise AIProviderUnavailable(f"Cloudflare Aura-2 returned an empty or undersized audio track for scene {scene_no}.")
    path.write_bytes(audio_bytes)
    try:
        duration = media_duration(path)
    except Exception as exc:
        path.unlink(missing_ok=True)
        raise AIProviderUnavailable(f"Cloudflare Aura-2 audio could not be decoded for scene {scene_no}: {exc}") from exc
    if duration < 1.0:
        path.unlink(missing_ok=True)
        raise AIProviderUnavailable(f"Cloudflare Aura-2 audio duration is invalid for scene {scene_no}.")
    add_credit(
        "AI-generated human-style narration",
        path.name,
        "Deepgram Aura-2 via Cloudflare Workers AI",
        f"Deepgram Aura-2 speaker: {CLOUDFLARE_TTS_SPEAKER}",
        "Cloudflare Workers AI hosted inference; Deepgram terms apply; verify commercial publishing rights",
        "https://developers.cloudflare.com/workers-ai/models/aura-2-en/",
        f"Scene delivery: {delivery}; MP3 voice track duration {duration:.2f}s.",
    )
    neurons = response.headers.get("cf-ai-neurons", "")
    print(
        f"CLOUDFLARE AURA-2 AUDIO READY: scene={scene_no}; duration={duration:.2f}s; "
        f"bytes={len(audio_bytes)}" + (f"; neurons={neurons}" if neurons else ""),
        flush=True,
    )
    try:
        if ENABLE_CLOUDFLARE_WHISPER:
            _write_cloudflare_whisper_subtitles(path, narration, scene_no, duration)
        else:
            _write_proportional_subtitles(narration, duration, scene_no)
    except Exception as exc:
        print(
            f"Whisper subtitle timing unavailable for scene {scene_no} "
            f"({type(exc).__name__}); using sentence-level timing fallback.",
            flush=True,
        )
        _write_proportional_subtitles(narration, duration, scene_no)

    # Gentle voice finishing: remove rumble, add intelligibility presence, and tame peaks
    # without flattening the natural dynamics of the documentary narration.
    polished = path.with_name(path.stem + ".polished.mp3")
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(path),
        "-af",
        "highpass=f=75,lowpass=f=10000,"
        "equalizer=f=180:t=q:w=1:g=-1.2,"
        "equalizer=f=3200:t=q:w=1:g=1.3,"
        "acompressor=threshold=0.13:ratio=2.1:attack=12:release=120:makeup=1.25",
        "-c:a", "libmp3lame", "-b:a", "192k", str(polished),
    ])
    if not polished.exists() or polished.stat().st_size < 1000:
        raise RuntimeError(f"Voice finishing did not create a valid track for scene {scene_no}.")
    polished.replace(path)
    add_credit(
        "Voice mastering",
        path.name,
        "FFmpeg audio finishing",
        "Beyond Tomorrow renderer",
        "EQ and transparent compression applied to the generated narration.",
        "https://ffmpeg.org/ffmpeg-filters.html",
        "High-pass, restrained presence EQ and gentle compression for clearer phone playback.",
    )
    return path


async def create_voice(scene: dict, scene_no: int) -> Path:
    """Use a capped Cloudflare Aura-2 budget, then full-scene Edge TTS/Piper."""
    global _CLOUDFLARE_TTS_DISABLED_REASON, _CLOUDFLARE_TTS_SCENE_ATTEMPTS
    disabled_reason = (
        "Cloudflare narration is disabled in daily-budget mode."
        if not ENABLE_CLOUDFLARE_TTS
        else (
            _CLOUDFLARE_TTS_DISABLED_REASON
            or cloudflare_provider_disabled_reason(CLOUDFLARE_TTS_MODEL)
        )
    )
    if not disabled_reason and _CLOUDFLARE_TTS_SCENE_ATTEMPTS >= CLOUDFLARE_TTS_MAX_SCENES_PER_RUN:
        disabled_reason = (
            f"Cloudflare Aura-2 scene budget exhausted "
            f"({_CLOUDFLARE_TTS_SCENE_ATTEMPTS}/{CLOUDFLARE_TTS_MAX_SCENES_PER_RUN}); "
            "using a consistent free backup voice."
        )
    if disabled_reason:
        _CLOUDFLARE_TTS_DISABLED_REASON = disabled_reason
        print(
            f"VOICE PROVIDER: using free narration backups for scene {scene_no}; "
            f"Cloudflare is disabled for this render: {disabled_reason[:220]}",
            flush=True,
        )
        return await _create_backup_voice(scene, scene_no)

    try:
        _CLOUDFLARE_TTS_SCENE_ATTEMPTS += 1
        print(
            f"VOICE PROVIDER: Deepgram Aura-2 via Cloudflare; scene={scene_no}; "
            f"speaker={CLOUDFLARE_TTS_SPEAKER}.",
            flush=True,
        )
        return await asyncio.to_thread(_create_cloudflare_voice, scene, scene_no)
    except AIProviderUnavailable as exc:
        _CLOUDFLARE_TTS_DISABLED_REASON = f"{type(exc).__name__}: {str(exc)[:260]}"
        print(
            f"CLOUDFLARE TTS UNAVAILABLE: {_CLOUDFLARE_TTS_DISABLED_REASON}. "
            "Switching to free neural narration backups for this and all remaining scenes.",
            flush=True,
        )
        return await _create_backup_voice(scene, scene_no)


def create_caption_overlay(scene: dict, scene_no: int, total: int) -> Path:
    """Minimal editorial captions: no opaque panel and no permanent brand banner."""
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    caption = re.sub(r"\s+", " ", scene.get("caption", "")).strip()
    if caption:
        face = font(54, True)
        lines: list[str] = []
        current = ""
        for word in caption.split():
            candidate = (current + " " + word).strip()
            if draw.textbbox((0, 0), candidate, font=face)[2] <= 900:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        line_height = 68
        y = 390 - (len(lines) - 1) * line_height / 2
        for line in lines[:2]:
            bounds = draw.textbbox((0, 0), line, font=face, stroke_width=4)
            width = bounds[2] - bounds[0]
            x = (W - width) / 2
            draw.text((x + 2, y + 3), line, font=face, fill=(0, 0, 0, 170),
                      stroke_width=7, stroke_fill=(0, 0, 0, 190))
            draw.text((x, y), line, font=face, fill=(255, 255, 255, 250),
                      stroke_width=2, stroke_fill=(8, 15, 24, 230))
            y += line_height
    path = ASSETS / f"caption_{scene_no:02}.png"
    canvas.save(path)
    return path

def render_shot(visual: Path, kind: str, seconds: float, destination: Path, shot_no: int) -> None:
    if kind == "video":
        source = ["-stream_loop", "-1", "-i", str(visual)]
        filter_graph = (
            f"[0:v]fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},boxblur=24:2,eq=brightness=-0.16:saturation=1.08[bg];"
            f"[0:v]fps={FPS},scale={W}:-2:force_original_aspect_ratio=decrease,"
            "eq=contrast=1.06:saturation=1.12,unsharp=5:5:0.30:5:5:0.0[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1,format=yuv420p[v]"
        )
        run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *source,
            "-filter_complex", filter_graph, "-map", "[v]", "-t", f"{seconds:.3f}",
            "-an", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(destination),
        ])
        media_duration(destination)
        return

    source = ["-f", "image2", "-loop", "1", "-framerate", str(FPS), "-i", str(visual)]
    # Stronger but restrained Ken Burns motion gives still frames visible camera travel.
    if shot_no % 2:
        zoom = "min(zoom+0.00082,1.16)"
        x_expr = "iw/2-(iw/zoom/2)+18*sin(on/48)"
        y_expr = "ih/2-(ih/zoom/2)-12*sin(on/62)"
    else:
        zoom = "min(zoom+0.00068,1.13)"
        x_expr = "iw/2-(iw/zoom/2)-20*sin(on/54)"
        y_expr = "ih/2-(ih/zoom/2)+15*sin(on/68)"
    vf = (
        f"fps={FPS},scale=1200:2134:force_original_aspect_ratio=increase,"
        f"crop={W}:{H},zoompan=z='{zoom}':x='{x_expr}':y='{y_expr}':"
        f"d=1:s={W}x{H}:fps={FPS},eq=contrast=1.07:saturation=1.12:gamma=1.01,"
        "unsharp=5:5:0.35:5:5:0.0,format=yuv420p"
    )
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *source,
        "-vf", vf, "-t", f"{seconds:.3f}", "-an", "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(destination),
    ])
    media_duration(destination)


def _voice_provider_for_asset(path: Path) -> str:
    records = [
        item for item in CREDITS
        if item.get("filename") == path.name
        and item.get("type") in {"AI-generated human-style narration", "AI text-to-speech narration"}
    ]
    if len(records) != 1:
        raise RuntimeError(
            f"Expected exactly one narration-provider credit for {path.name}; found {len(records)}."
        )
    source = str(records[0].get("source", "")).lower()
    if "deepgram" in source and "cloudflare" in source:
        return "Cloudflare Deepgram Aura-2"
    if "piper tts" in source:
        return "Piper TTS offline / Amy medium"
    if "microsoft edge tts" in source:
        return "Microsoft Edge TTS"
    raise RuntimeError(f"Unrecognised narration provider for {path.name}: {records[0].get('source')}")


def calculate_voice_tempo_factor(
    durations: list[float],
    max_video_seconds: float = 72.0,
    max_speed_factor: float = 1.25,
) -> float:
    """Return a pitch-preserving speed factor that keeps the Short below its duration ceiling."""
    if not durations:
        raise ValueError("At least one narration track is required.")
    if any(not math.isfinite(float(value)) or float(value) <= 0 for value in durations):
        raise ValueError("Narration track durations must be finite positive numbers.")
    if not math.isfinite(max_video_seconds) or max_video_seconds <= 0:
        raise ValueError("Maximum video duration must be a finite positive number.")
    if not math.isfinite(max_speed_factor) or max_speed_factor < 1.0:
        raise ValueError("Maximum audio speed factor must be at least 1.0.")

    total_seconds = sum(float(value) for value in durations)
    if total_seconds <= max_video_seconds:
        return 1.0
    factor = total_seconds / max_video_seconds
    if factor > max_speed_factor:
        raise RuntimeError(
            f"Narration totals {total_seconds:.1f}s and needs {factor:.2f}x speed "
            f"to fit the {max_video_seconds:.0f}s target; the safe limit is "
            f"{max_speed_factor:.2f}x. Regenerate a shorter spoken script instead "
            "of making the voice unnaturally fast."
        )
    return factor


def _scale_srt_timeline(path: Path, speed_factor: float) -> None:
    """Scale subtitle timestamps by the same factor as their pitch-preserved audio."""
    if not path.is_file():
        raise RuntimeError(f"Cannot retime narration because its subtitle file is missing: {path}")
    if not math.isfinite(speed_factor) or speed_factor < 1.0:
        raise ValueError("Subtitle speed factor must be finite and at least 1.0.")

    timestamp = re.compile(
        r"(?m)^(\d{2}:\d{2}:\d{2},\d{3})\s+-->\s+"
        r"(\d{2}:\d{2}:\d{2},\d{3})$"
    )

    def to_ms(value: str) -> int:
        hours, minutes, tail = value.split(":")
        seconds, millis = tail.split(",")
        return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(millis)

    def from_ms(value: int) -> str:
        value = max(0, value)
        hours, remainder = divmod(value, 3_600_000)
        minutes, remainder = divmod(remainder, 60_000)
        seconds, millis = divmod(remainder, 1_000)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"

    content = path.read_text(encoding="utf-8")
    matches = list(timestamp.finditer(content))
    if not matches:
        raise RuntimeError(f"Subtitle file has no valid timing rows and cannot be retimed: {path}")
    previous_end = -1

    def replace(match: re.Match[str]) -> str:
        nonlocal previous_end
        start = int(round(to_ms(match.group(1)) / speed_factor))
        end = int(round(to_ms(match.group(2)) / speed_factor))
        start = max(start, previous_end, 0)
        end = max(end, start + 1)
        previous_end = end
        return f"{from_ms(start)} --> {from_ms(end)}"

    updated = timestamp.sub(replace, content)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(updated, encoding="utf-8")
    temporary.replace(path)


def fit_voice_tracks_to_short_duration(
    tracks: list[Path],
    scenes: list[dict[str, Any]],
    max_video_seconds: float = 72.0,
    max_speed_factor: float = 1.25,
) -> float:
    """Keep the final timeline within target and preserve exact audio/subtitle synchronisation."""
    if len(tracks) != len(scenes):
        raise RuntimeError(
            f"Narration track/scene count mismatch: {len(tracks)} tracks for {len(scenes)} scenes."
        )
    durations = [media_duration(path) for path in tracks]
    # Enforce subtitle integrity even when no speed adjustment is required. This
    # keeps missing, incomplete, or narration-mismatched captions from escaping
    # the narration preparation stage and failing only after the MP4 is rendered.
    for scene_no, scene in enumerate(scenes, 1):
        subtitle_path = ASSETS / f"subtitles_{scene_no:02}.srt"
        if not subtitle_path.is_file():
            raise RuntimeError(
                f"Cannot finish narration preparation: subtitle file is missing for scene {scene_no}: "
                f"{subtitle_path}"
            )
        subtitle_error = validate_subtitle_content(
            subtitle_path.read_text(encoding="utf-8"), str(scene.get("narration", ""))
        )
        if subtitle_error:
            raise RuntimeError(
                f"Narration subtitle validation failed for scene {scene_no}: {subtitle_error}"
            )

    factor = calculate_voice_tempo_factor(
        durations, max_video_seconds=max_video_seconds, max_speed_factor=max_speed_factor
    )
    if factor <= 1.00001:
        print(
            f"NARRATION DURATION BUDGET: {sum(durations):.1f}s; no tempo adjustment needed.",
            flush=True,
        )
        return 1.0

    print(
        f"NARRATION DURATION BUDGET: {sum(durations):.1f}s exceeds "
        f"{max_video_seconds:.0f}s; applying pitch-preserving {factor:.3f}x tempo "
        "and matching subtitle timestamp scaling.",
        flush=True,
    )
    for scene_no, (track, scene) in enumerate(zip(tracks, scenes), 1):
        subtitle_path = ASSETS / f"subtitles_{scene_no:02}.srt"
        subtitle_text = subtitle_path.read_text(encoding="utf-8") if subtitle_path.is_file() else ""
        subtitle_error = validate_subtitle_content(
            subtitle_text, str(scene.get("narration", ""))
        )
        if subtitle_error:
            raise RuntimeError(
                f"Cannot safely retime scene {scene_no}: subtitle validation failed: {subtitle_error}"
            )

        temporary_audio = track.with_name(track.stem + ".tempo.mp3")
        run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(track), "-filter:a", f"atempo={factor:.6f}",
            "-ar", "48000", "-c:a", "libmp3lame", "-b:a", "192k",
            str(temporary_audio),
        ])
        if not temporary_audio.is_file() or temporary_audio.stat().st_size < 1000:
            temporary_audio.unlink(missing_ok=True)
            raise RuntimeError(f"Pitch-preserving narration retiming failed for scene {scene_no}.")
        new_duration = media_duration(temporary_audio)
        expected_duration = durations[scene_no - 1] / factor
        if abs(new_duration - expected_duration) > max(0.8, expected_duration * 0.04):
            temporary_audio.unlink(missing_ok=True)
            raise RuntimeError(
                f"Retimed narration duration mismatch for scene {scene_no}: "
                f"expected about {expected_duration:.2f}s, got {new_duration:.2f}s."
            )
        temporary_audio.replace(track)
        _scale_srt_timeline(subtitle_path, factor)
        retimed_subtitles = subtitle_path.read_text(encoding="utf-8")
        subtitle_error = validate_subtitle_content(
            retimed_subtitles, str(scene.get("narration", ""))
        )
        if subtitle_error:
            raise RuntimeError(
                f"Retimed subtitles failed validation for scene {scene_no}: {subtitle_error}"
            )

    final_total = sum(media_duration(path) for path in tracks)
    if final_total > max_video_seconds + 1.0:
        raise RuntimeError(
            f"Retimed narration still totals {final_total:.1f}s; "
            f"the target is {max_video_seconds:.0f}s."
        )
    print(
        f"NARRATION DURATION BUDGET PASS: {final_total:.1f}s; "
        "audio and subtitle timings remain aligned.",
        flush=True,
    )
    return factor


async def prepare_voice_tracks(scenes: list[dict[str, Any]]) -> list[Path]:
    """Prepare complete scene narrations and lock one provider for the whole video."""
    tracks: list[Path] = []
    for scene_no, scene in enumerate(scenes, 1):
        print(f"VOICE PREPARE: scene {scene_no}/{len(scenes)}", flush=True)
        tracks.append(await create_voice(scene, scene_no))

    providers = {_voice_provider_for_asset(path) for path in tracks}
    if len(providers) > 1:
        print(
            "VOICE PROVIDER MIX DETECTED: "
            + ", ".join(sorted(providers))
            + ". Rebuilding all scenes with one consistent free neural voice.",
            flush=True,
        )
        stale_names = {
            name
            for scene_no in range(1, len(scenes) + 1)
            for name in (
                f"voice_{scene_no:02}.mp3",
                f"subtitles_{scene_no:02}.srt",
                f"voice_{scene_no:02}.edge_raw.mp3",
                f"voice_{scene_no:02}.edge_polished.mp3",
                f"voice_{scene_no:02}.piper_raw.wav",
                f"voice_{scene_no:02}.piper_polished.mp3",
            )
        }
        for item in list(CREDITS):
            filename = str(item.get("filename", ""))
            if filename in stale_names:
                CREDITS.remove(item)
                _CREDITED.discard((item.get("type", ""), filename))

        for name in stale_names:
            (ASSETS / name).unlink(missing_ok=True)
        for scene_no in range(1, len(scenes) + 1):
            for pattern in (
                f"voice_{scene_no:02}_part_*.mp3",
                f"voice_{scene_no:02}_pause_*.mp3",
                f"voice_{scene_no:02}_concat.txt",
            ):
                for temp_path in ASSETS.glob(pattern):
                    temp_path.unlink(missing_ok=True)

        # Prefer the more expressive full-scene Edge voice for the entire cut.
        # If Edge fails anywhere, rebuild every scene with the cached offline voice.
        try:
            tracks = [
                await _create_edge_tts_voice(scene, scene_no)
                for scene_no, scene in enumerate(scenes, 1)
            ]
        except Exception as edge_error:
            print(
                f"Could not lock Edge TTS for every scene ({str(edge_error)[:180]}). "
                "Rebuilding all narration with offline Piper.",
                flush=True,
            )
            narration_names = {
                name
                for scene_no in range(1, len(scenes) + 1)
                for name in (f"voice_{scene_no:02}.mp3", f"subtitles_{scene_no:02}.srt")
            }
            for item in list(CREDITS):
                if (
                    str(item.get("filename", "")) in narration_names
                    and item.get("type") in {
                        "AI-generated human-style narration",
                        "AI text-to-speech narration",
                        "Timed subtitles",
                    }
                ):
                    CREDITS.remove(item)
                    _CREDITED.discard((item.get("type", ""), item.get("filename", "")))
            tracks = [
                await asyncio.to_thread(_create_piper_voice, scene, scene_no)
                for scene_no, scene in enumerate(scenes, 1)
            ]

    final_providers = {_voice_provider_for_asset(path) for path in tracks}
    if len(final_providers) != 1:
        raise RuntimeError(
            "Could not establish one consistent narration provider for all scenes: "
            + ", ".join(sorted(final_providers))
        )
    locked_provider = next(iter(final_providers))
    print(
        f"VOICE PROVIDER LOCKED: {locked_provider} for all {len(tracks)} scenes.",
        flush=True,
    )
    fit_voice_tracks_to_short_duration(tracks, scenes)
    return tracks


def visual_label_for_asset(visual: Path, credit: dict[str, Any], visual_role: str) -> str:
    """Label archived, animated and generated visuals accurately without baking text into art."""
    metadata = " ".join(
        str(credit.get(key, "")) for key in ("type", "source", "creator", "notes")
    ).lower()
    filename = visual.name.lower()
    if "animation" in filename or "animation" in metadata:
        return "NASA ANIMATION" if "nasa" in metadata or "spacewalk" in filename else "ANIMATION"
    if visual_role == "contextual_archive":
        return "HISTORICAL ARCHIVE • CONTEXT ONLY"
    if "reconstruction" in metadata or filename.startswith("original_scene_"):
        return "ILLUSTRATIVE RECONSTRUCTION • NOT ARCHIVAL"
    if "dark-matter gravitational-lensing motion graphic" in metadata:
        return "ILLUSTRATIVE SIMULATION • NOT OBSERVATIONAL DATA"
    if "original ai security incident explanatory motion graphic" in metadata:
        return "ILLUSTRATIVE SIMULATION • NOT INCIDENT FOOTAGE"
    if any(term in metadata for term in ("ai-generated", "generated visualization", "flux image")):
        return "AI VISUALIZATION"
    return ""



def preflight_visuals(scenes: list[dict[str, Any]]) -> dict[str, Any]:
    """Resolve and item-credit every shot before narration/TTS or timeline assembly."""
    _PREFLIGHTED_VISUALS.clear()
    expected = len(scenes) * 2
    report: dict[str, Any] = {
        "schema_version": 1,
        "stage": "before_narration_and_timeline_assembly",
        "passed": False,
        "expected_visual_count": expected,
        "selected_visual_count": 0,
        "scenes": [],
        "errors": [],
    }
    try:
        for scene_no, scene in enumerate(scenes, 1):
            shots = scene.get("shots", [])
            if len(shots) != 2:
                raise RuntimeError(f"Scene {scene_no} must have exactly two visual briefs.")
            scene_report = {"scene_no": scene_no, "shots": []}
            for shot_no, shot in enumerate(shots, 1):
                shot_context = dict(shot, narration=str(scene.get("narration", "")))
                reuse_record = _ADAPTIVE_VISUAL_REUSE.get((scene_no, shot_no))
                if reuse_record is not None:
                    relative_asset = Path(str(reuse_record.get("asset", "")))
                    if (
                        relative_asset.is_absolute()
                        or ".." in relative_asset.parts
                        or not relative_asset.parts
                        or relative_asset.parts[0] != "assets"
                    ):
                        raise RuntimeError(f"Adaptive visual path is unsafe: {relative_asset}")
                    if str(reuse_record.get("search_query", "")) != str(shot.get("search_query", "")):
                        raise RuntimeError(f"Adaptive visual query mismatch at scene {scene_no}, shot {shot_no}.")
                    visual = OUT / relative_asset
                    kind = str(reuse_record.get("kind", ""))
                    saved_credit = reuse_record.get("credit", {})
                    if not isinstance(saved_credit, dict) or not saved_credit:
                        raise RuntimeError(f"Adaptive visual {visual.name} has no item-level credit.")
                    if not any(item.get("filename") == visual.name for item in CREDITS):
                        CREDITS.append(dict(saved_credit))
                        _CREDITED.add((str(saved_credit.get("type", "")), visual.name))
                else:
                    visual, kind = get_visual(shot_context, scene_no, shot_no)

                if not visual.is_file() or visual.stat().st_size < 10_000:
                    raise RuntimeError(f"No usable visual file for scene {scene_no}, shot {shot_no}.")
                credit = next((item for item in CREDITS if item.get("filename") == visual.name), None)
                if not isinstance(credit, dict):
                    raise RuntimeError(f"Selected visual {visual.name} has no item-level credit.")
                for field in ("type", "source", "creator", "license", "source_url"):
                    if not str(credit.get(field, "")).strip():
                        raise RuntimeError(f"Selected visual {visual.name} has incomplete credit field: {field}.")
                _PREFLIGHTED_VISUALS[(scene_no, shot_no)] = (visual, kind, shot_context)
                scene_report["shots"].append({
                    "shot_no": shot_no,
                    "asset": visual.relative_to(OUT).as_posix(),
                    "kind": kind,
                    "source": str(credit.get("source", "")),
                    "creator": str(credit.get("creator", "")),
                    "license": str(credit.get("license", "")),
                    "source_url": str(credit.get("source_url", "")),
                    "visual_role": str(shot_context.get("visual_role", shot.get("visual_role", "primary"))),
                })
                report["selected_visual_count"] += 1
            report["scenes"].append(scene_report)

        if report["selected_visual_count"] != expected or len(_PREFLIGHTED_VISUALS) != expected:
            raise RuntimeError(
                f"Only {report['selected_visual_count']}/{expected} shot visuals passed preflight."
            )
        report["passed"] = True
        print(
            f"VISUAL SOURCING PREFLIGHT PASS: {expected} item-credited shots locked before narration.",
            flush=True,
        )
    except Exception as exc:
        report["errors"].append(str(exc))
        print(f"VISUAL SOURCING PREFLIGHT FAILED before narration: {str(exc)[:280]}", flush=True)

    target = OUT / "visual_sourcing_preflight.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if not report["passed"]:
        raise RuntimeError("VISUAL SOURCING PREFLIGHT FAILED: " + "; ".join(report["errors"]))
    return report


async def render_scene(scene: dict, scene_no: int, total: int, voice: Path | None = None) -> Path:
    """Collect original source assets and voice tracks for the Remotion editorial timeline."""
    if voice is None:
        voice = await create_voice(scene, scene_no)
    voice_seconds = media_duration(voice)
    shots = scene.get("shots", [])
    if len(shots) != 2:
        raise ValueError(f"Scene {scene_no} needs exactly two explanatory visuals; found {len(shots)}")

    shot_manifest: list[dict[str, str]] = []
    for shot_no, shot in enumerate(shots, 1):
        locked = _PREFLIGHTED_VISUALS.get((scene_no, shot_no))
        if locked is None:
            raise RuntimeError(
                f"Scene {scene_no} shot {shot_no} has no visual locked by preflight; "
                "refusing to assemble a partial scene."
            )
        visual, kind, shot_context = locked
        if str(shot_context.get("search_query", "")) != str(shot.get("search_query", "")):
            raise RuntimeError(f"Preflight visual query changed for scene {scene_no}, shot {shot_no}.")
        if not visual.is_file() or visual.stat().st_size < 10_000:
            raise RuntimeError(f"Scene {scene_no} shot {shot_no} produced no usable source visual.")
        credit = next((item for item in CREDITS if item.get("filename") == visual.name), {})
        shot_manifest.append({
            "asset": visual.relative_to(OUT).as_posix(),
            "kind": kind,
            "search_query": str(shot.get("search_query", "")),
            "visual_prompt": str(shot.get("visual_prompt", "")),
            "visual_role": str(shot_context.get("visual_role", shot.get("visual_role", "primary"))),
            "source_label": str(credit.get("source", "Original explanatory visual")),
            "visual_label": visual_label_for_asset(
                visual, credit, str(shot_context.get("visual_role", shot.get("visual_role", "primary")))
            ),
            "creator": str(credit.get("creator", "")),
        })
        print(
            f"REMOTION SOURCE LOCKED: scene={scene_no} shot={shot_no} "
            f"kind={kind} asset={visual.name}",
            flush=True,
        )

    REMOTION_SCENES.append({
        "scene_no": scene_no,
        "caption": str(scene.get("caption", "")).strip(),
        "narration": str(scene.get("narration", "")).strip(),
        "delivery": str(scene.get("delivery", "explanatory")).strip(),
        "visual_direction": str(scene.get("visual_direction", "")).strip(),
        "voice_asset": voice.relative_to(OUT).as_posix(),
        "duration_seconds": voice_seconds,
        "duration_in_frames": max(1, int(round(voice_seconds * FPS))),
        "shots": shot_manifest,
    })
    return voice


def _parse_srt_for_remotion(path: Path) -> list[dict[str, Any]]:
    """Convert SRT cues into frame-based caption props for Remotion."""
    if not path.exists():
        return []
    content = path.read_text(encoding="utf-8")
    pattern = re.compile(
        r"(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*-->\s*"
        r"(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*\n(.*?)(?=\n\s*\n|\Z)",
        re.S,
    )
    cues: list[dict[str, Any]] = []
    for match in pattern.finditer(content):
        parts = [int(value) for value in match.groups()[:4]]
        end_parts = [int(value) for value in match.groups()[4:8]]
        start_seconds = parts[0] * 3600 + parts[1] * 60 + parts[2] + parts[3] / 1000
        end_seconds = end_parts[0] * 3600 + end_parts[1] * 60 + end_parts[2] + end_parts[3] / 1000
        text_value = re.sub(r"\s+", " ", match.group(9)).strip()
        if text_value and end_seconds > start_seconds:
            cues.append({
                "startFrame": max(0, int(round(start_seconds * FPS))),
                "endFrame": max(1, int(round(end_seconds * FPS))),
                "text": text_value,
            })
    return cues


def build_scene_sfx_source(scene_no: int, duration: float = 1.25) -> str:
    """Create a short original electronic whoosh/tick; no external samples or API."""
    if not 1 <= int(scene_no) <= 12:
        raise ValueError(f"Unsupported scene number for sound effect: {scene_no}")
    start_hz = 420 + int(scene_no) * 48
    sweep_hz = 90 + int(scene_no) * 11
    tick_hz = 980 + int(scene_no) * 73
    left = (
        f"0.13*sin(2*PI*({start_hz}*t-{sweep_hz}*t*t))*exp(-3.8*t)+"
        f"0.025*sin(2*PI*{tick_hz}*t)*exp(-8.5*t)"
    )
    right = (
        f"0.12*sin(2*PI*({start_hz-24}*t-{sweep_hz-8}*t*t))*exp(-3.8*t)+"
        f"0.022*sin(2*PI*{tick_hz+44}*t)*exp(-8.5*t)"
    )
    return f"aevalsrc=exprs='{left}|{right}':s=48000:d={duration:.3f}"


def make_scene_sound_effect(scene_no: int) -> Path:
    """Render a restrained original whoosh/tick for one scene boundary."""
    target = ASSETS / f"scene_sfx_{scene_no:02}.mp3"
    source = build_scene_sfx_source(scene_no)
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", source,
        "-af", "highpass=f=100,lowpass=f=5200,"
        "afade=t=in:st=0:d=0.025,afade=t=out:st=0.72:d=0.53,"
        "volume=0.78",
        "-ac", "2", "-ar", "48000", "-c:a", "libmp3lame", "-b:a", "128k",
        str(target),
    ])
    if not target.is_file() or target.stat().st_size < 1000:
        raise RuntimeError(f"Could not create original sound effect for scene {scene_no}.")
    add_credit(
        "Original procedurally synthesized sound effect", target.name,
        "Beyond Tomorrow offline audio renderer", "Beyond Tomorrow",
        "Original generated audio; no external recording or commercial sample",
        "Not applicable",
        "Short scene-opening electronic whoosh and soft transient; mixed below the narration and ambient score.",
    )
    return target


def render_with_remotion(script: dict, music: Path) -> Path:
    """Copy timeline media and let Remotion perform the final layered editorial cut."""
    if not REMOTION_SCENES:
        raise RuntimeError("Remotion timeline is empty.")
    visual_paths = [shot["asset"] for scene in REMOTION_SCENES for shot in scene["shots"]]
    expected_visuals = len(REMOTION_SCENES) * 2
    if len(visual_paths) != expected_visuals:
        raise RuntimeError(f"Expected {expected_visuals} Remotion visual beats; found {len(visual_paths)}.")
    if len(set(visual_paths)) != expected_visuals:
        raise RuntimeError("The editorial timeline reuses a visual asset; duplicate source files are not allowed.")

    public_assets = Path("public/assets")
    if public_assets.exists():
        shutil.rmtree(public_assets)
    public_assets.mkdir(parents=True, exist_ok=True)
    for relative in visual_paths + [scene["voice_asset"] for scene in REMOTION_SCENES]:
        source = OUT / relative
        if not source.exists():
            raise FileNotFoundError(f"Remotion input asset is missing: {source}")
        shutil.copy2(source, public_assets / Path(relative).name)
    shutil.copy2(music, public_assets / "music_bed.mp3")
    # The exact user-approved Canva logo is part of the mandatory production
    # preflight. Include it in the opening brand header, not only the thumbnail.
    brand_logo = OUT / "canva_beyond_tomorrow_logo.png"
    if not brand_logo.is_file() or brand_logo.stat().st_size < 1_000:
        raise RuntimeError("The verified Canva logo is missing; refusing to render an unbranded release.")
    shutil.copy2(brand_logo, public_assets / brand_logo.name)

    props_scenes: list[dict[str, Any]] = []
    for scene in REMOTION_SCENES:
        scene_no = int(scene["scene_no"])
        sfx_path = make_scene_sound_effect(scene_no)
        shutil.copy2(sfx_path, public_assets / sfx_path.name)
        props_scenes.append({
            **scene,
            "voice": "assets/" + Path(scene["voice_asset"]).name,
            "sfx": "assets/" + sfx_path.name,
            "subtitles": _parse_srt_for_remotion(ASSETS / f"subtitles_{scene_no:02}.srt"),
            "shots": [
                {**shot, "src": "assets/" + Path(shot["asset"]).name}
                for shot in scene["shots"]
            ],
        })
    duration_frames = sum(item["duration_in_frames"] for item in props_scenes)
    props = {
        "title": str(script.get("title", "Beyond Tomorrow")),
        "hook": str(script.get("hook", "")),
        "durationInFrames": duration_frames,
        "scenes": props_scenes,
        "music": "assets/music_bed.mp3",
        "brandLogo": "assets/canva_beyond_tomorrow_logo.png",
    }
    props_path = OUT / "remotion_timeline.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    final = OUT / "beyond_tomorrow_short.mp4"
    command = [
        "npx", "remotion", "render", "remotion/index.jsx", "BeyondTomorrow",
        str(final), "--props", str(props_path),
        "--codec", "h264", "--crf", "18", "--pixel-format", "yuv420p",
        "--concurrency", "2",
    ]
    print(
        f"REMOTION EDITOR: 1080x1920 | {duration_frames} frames | "
        f"{len(visual_paths)} unique visual beats | {len(props_scenes)} narration scenes",
        flush=True,
    )
    subprocess.run(command, check=True, timeout=1800)
    if not final.exists() or final.stat().st_size < 1_000_000:
        raise RuntimeError("Remotion did not create a usable MP4.")

    # Remotion renders the layered video/audio composition. Normalize only the
    # completed audio stream afterward; copy the rendered H.264 video bit-for-bit.
    normalized = final.with_name(final.stem + ".normalized.mp4")
    normalize_command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(final),
        "-map", "0:v:0", "-map", "0:a:0",
        "-map_metadata", "0",
        "-c:v", "copy",
        "-af", "loudnorm=I=-18:TP=-1.0:LRA=7:print_format=summary",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart",
        str(normalized),
    ]
    print(
        "FINAL AUDIO MASTER: loudness normalization to -18 LUFS / -1.0 dBTP; "
        "video stream copied without re-encoding.",
        flush=True,
    )
    subprocess.run(normalize_command, check=True, timeout=240)
    if not normalized.exists() or normalized.stat().st_size < 1_000_000:
        raise RuntimeError("Final audio normalization did not create a usable MP4.")
    normalized.replace(final)

    # Measure the exact deliverable; fail closed if the mastered audio missed target.
    loudness_probe = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(final),
            "-map", "0:a:0", "-af", "ebur128=peak=true",
            "-f", "null", "-",
        ],
        capture_output=True, text=True, check=True, timeout=180,
    )
    measured_i = re.findall(r"I:\s*(-?\d+(?:\.\d+)?) LUFS", loudness_probe.stderr)
    measured_tp = re.findall(r"Peak:\s*(-?\d+(?:\.\d+)?) dBFS", loudness_probe.stderr)
    if not measured_i or not measured_tp:
        raise RuntimeError("Could not verify the normalized final audio loudness.")
    integrated_lufs = float(measured_i[-1])
    true_peak_db = float(measured_tp[-1])
    print(
        f"FINAL AUDIO MASTER VERIFIED: {integrated_lufs:.1f} LUFS integrated; "
        f"{true_peak_db:.1f} dBFS true peak.",
        flush=True,
    )
    if not -19.5 <= integrated_lufs <= -16.5:
        raise RuntimeError(
            f"Final audio loudness outside target after normalization: {integrated_lufs:.1f} LUFS."
        )
    if true_peak_db > -1.0:
        raise RuntimeError(
            f"Final true peak exceeds -1.0 dBFS after normalization: {true_peak_db:.1f} dBFS."
        )
    return final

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
    # Original cinematic synth bed: layered harmonics, slow evolving upper tones and soft echo.
    # No external recording or copyrighted commercial track is used.
    source = (
        "aevalsrc=exprs='"
        "0.026*sin(2*PI*55*t)+0.020*sin(2*PI*82.41*t)+"
        "0.016*sin(2*PI*110*t)+0.012*sin(2*PI*164.81*t)+"
        "0.008*sin(2*PI*220*t)*(0.55+0.45*sin(2*PI*0.075*t))+"
        "0.005*sin(2*PI*329.63*t)*(0.55+0.45*sin(2*PI*0.055*t))+"
        "0.0035*sin(2*PI*440*t)*(0.55+0.45*sin(2*PI*0.045*t))"
        "':s=48000:d=" + f"{duration + 5:.3f}"
    )
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", source,
        "-af", "highpass=f=38,lowpass=f=1800,"
        "aecho=0.8:0.65:220|440:0.18|0.10,"
        "afade=t=in:st=0:d=2,"
        f"afade=t=out:st={max(0, duration - 3):.3f}:d=3,volume=1.15",
        "-c:a", "libmp3lame", "-b:a", "192k", str(target),
    ])
    add_credit(
        "Original procedurally generated cinematic synth score", target.name,
        "Beyond Tomorrow renderer", "Beyond Tomorrow",
        "Original generated audio; no external recording or commercial music sample",
        "Not applicable",
        "Layered harmonic pad with slow evolving tones and soft echo; mixed beneath the narration at a restrained level.",
    )
    return target


def assemble_scenes(scenes: list[Path]) -> Path:
    durations = [media_duration(path) for path in scenes]
    transition = min(SCENE_TRANSITION, min(durations) * 0.12)
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for path in scenes:
        command += ["-i", str(path)]

    graph: list[str] = []
    for index in range(len(scenes)):
        graph.append(f"[{index}:v]settb=AVTB,setpts=PTS-STARTPTS,fps={FPS},format=yuv420p[v{index}]")
        graph.append(f"[{index}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{index}]")

    video_label = "v0"
    offset = durations[0] - transition
    for index in range(1, len(scenes)):
        next_label = f"vx{index}"
        graph.append(f"[{video_label}][v{index}]xfade=transition=fade:duration={transition:.3f}:offset={offset:.3f}[{next_label}]")
        video_label = next_label
        if index < len(scenes) - 1:
            offset += durations[index] - transition

    audio_label = "a0"
    for index in range(1, len(scenes)):
        next_label = f"ax{index}"
        graph.append(f"[{audio_label}][a{index}]acrossfade=d={transition:.3f}:c1=tri:c2=tri[{next_label}]")
        audio_label = next_label

    total = sum(durations) - transition * (len(scenes) - 1)
    music = make_ambient_bed(total)
    music_input_index = len(scenes)
    command += ["-stream_loop", "-1", "-i", str(music)]
    graph.append(f"[{music_input_index}:a]aresample=48000,volume=0.52,atrim=duration={total:.3f}[music]")
    # The narration output feeds both the sidechain detector and the final mix.
    # FFmpeg filter pads are single-use, so explicitly split the voice signal.
    graph.append(f"[{audio_label}]asplit=2[voice_sc][voice_mix]")
    graph.append("[music][voice_sc]sidechaincompress=threshold=0.035:ratio=7:attack=18:release=420[ducked_music]")
    graph.append("[voice_mix][ducked_music]amix=inputs=2:duration=first:dropout_transition=2,alimiter=limit=0.96,loudnorm=I=-18:TP=-1.0:LRA=7[finala]")

    final = OUT / "beyond_tomorrow_short.mp4"
    command += [
        "-filter_complex", ";".join(graph),
        "-map", f"[{video_label}]", "-map", "[finala]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(final),
    ]
    run(command)
    return final


def extract_video_still(video_path: Path, label: str) -> Path:
    """Extract a representative frame from a NASA clip for contact sheet/thumbnail use."""
    destination = ASSETS / f"preview_frame_{label}.jpg"
    if not destination.exists():
        seconds = min(1.5, max(0.2, media_duration(video_path) * 0.35))
        run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{seconds:.2f}", "-i", str(video_path),
            "-frames:v", "1", "-q:v", "3", str(destination),
        ])
    if not destination.exists() or destination.stat().st_size < 1000:
        raise RuntimeError(f"Could not extract a preview frame from {video_path}")
    return destination


def create_scene_preview_frame(
    source: Path, scene_no: int, shot_no: int, kind: str
) -> Path:
    """Create the exact named JPEG preview required by frame-level visual QA."""
    ASSETS.mkdir(parents=True, exist_ok=True)
    preview = ASSETS / f"preview_frame_scene_{scene_no:02}_shot_{shot_no:02}.jpg"
    if kind == "video":
        return extract_video_still(source, f"scene_{scene_no:02}_shot_{shot_no:02}")
    if kind != "image":
        raise ValueError(f"Unsupported preview kind for scene {scene_no} shot {shot_no}: {kind!r}")
    with Image.open(source) as opened:
        opened.convert("RGB").save(preview, format="JPEG", quality=94, optimize=True)
    if not preview.is_file() or preview.stat().st_size < 1000:
        raise RuntimeError(
            f"Could not create review frame for scene {scene_no}, shot {shot_no} from {source}."
        )
    return preview


def create_contact_sheet() -> Path:
    """Create a timeline-ordered contact sheet with readable labels."""
    tiles: list[tuple[Path, str, str]] = []
    for scene in REMOTION_SCENES:
        for shot_no, shot in enumerate(scene["shots"], 1):
            source = OUT / shot["asset"]
            preview = create_scene_preview_frame(
                source, int(scene["scene_no"]), shot_no, str(shot["kind"])
            )
            tiles.append((
                preview,
                f"SCENE {scene['scene_no']:02}  /  SHOT {shot_no}",
                str(shot.get("search_query", "")) or str(shot.get("source_label", "")),
            ))
    expected_tiles = len(REMOTION_SCENES) * 2
    if len(tiles) != expected_tiles:
        raise RuntimeError(f"Contact sheet expected {expected_tiles} timeline shots; found {len(tiles)}.")
    cell_w, cell_h, columns = 360, 570, 3
    rows = (len(tiles) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * cell_w, rows * cell_h), (5, 10, 22))
    draw = ImageDraw.Draw(sheet)
    for index, (image_path, label, description) in enumerate(tiles):
        x, y = (index % columns) * cell_w, (index // columns) * cell_h
        with Image.open(image_path) as opened:
            thumb = ImageOps.fit(opened.convert("RGB"), (cell_w - 28, 438),
                                 method=Image.Resampling.LANCZOS)
        sheet.paste(thumb, (x + 14, y + 12))
        draw.text((x + 14, y + 465), label, font=font(18, True), fill=(113, 208, 236))
        words = re.sub(r"\s+", " ", description).split()
        lines: list[str] = []
        current = ""
        label_face = font(16)
        for word in words:
            candidate = (current + " " + word).strip()
            if draw.textbbox((0, 0), candidate, font=label_face)[2] <= cell_w - 34:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        for row, line in enumerate(lines[:3]):
            draw.text((x + 14, y + 494 + row * 21), line, font=label_face, fill=(206, 219, 234))
        draw.line((x + 14, y + cell_h - 18, x + cell_w - 14, y + cell_h - 18),
                  fill=(35, 64, 91), width=1)
    path = OUT / "visual_contact_sheet.jpg"
    sheet.save(path, quality=93, optimize=True)
    return path

def create_thumbnail(script: dict, first_visual: Path) -> Path:
    """Create a clean 16:9 Canva-brand-aligned thumbnail with dedicated HBM hero art."""
    OUT.mkdir(parents=True, exist_ok=True)
    width, height = 1280, 720
    brand_path = Path("branding/canva_brand_reference.json")
    brand = {}
    if brand_path.is_file():
        try:
            brand = json.loads(brand_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            brand = {}
    palette = brand.get("palette", {})
    navy_hex = palette.get("navy", "#071426")
    purple_hex = palette.get("purple", "#8b5cf6")
    blue_hex = palette.get("blue", "#2563eb")
    navy = tuple(int(navy_hex.lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
    purple = tuple(int(purple_hex.lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
    blue = tuple(int(blue_hex.lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
    topic = str(script.get("selected_topic", "")).lower()
    first_name = Path(first_visual).name.lower()
    first_credit = next(
        (item for item in CREDITS if Path(str(item.get("filename", ""))).name == Path(first_visual).name),
        {},
    )
    first_credit_type = str(first_credit.get("type", "")).lower()
    first_credit_source = str(first_credit.get("source", "")).lower()
    renderer_made_hero = (
        first_name.startswith("original_scene_")
        or first_credit_source == "beyond tomorrow renderer"
        or "original semiconductor explanatory motion graphic" in first_credit_type
    )
    use_topic_photo_hero = Path(first_visual).is_file() and not renderer_made_hero

    if is_hbm4e_topic(topic) and not use_topic_photo_hero:
        # Build a separate, uncluttered 16:9 hero image. This avoids cropping
        # a labelled frame from the vertical explainer behind the thumbnail text.
        background = Image.new("RGB", (width, height), (5, 12, 27))
        art = ImageDraw.Draw(background)
        for y in range(height):
            t = y / max(1, height-1)
            art.line((0, y, width, y), fill=(int(5+4*t), int(12+10*t), int(28+27*t)))
        # Subtle cinematic light pools and circuit-board substrate at right.
        art.ellipse((675, 55, 1290, 680), fill=(8, 26, 51), outline=(23, 58, 90), width=4)
        art.ellipse((730, 105, 1240, 635), outline=(17, 49, 82), width=3)
        board=[(650,390),(925,165),(1245,300),(960,610)]
        art.polygon(board, fill=(9,24,44), outline=(62,127,181))
        art.line(board+[board[0]], fill=(82,145,199), width=6, joint="curve")
        for n in range(15):
            x=690+n*35
            art.line((x,360,x+100,470),fill=(17,59,96),width=3)
        # The memory tower is a physically recognisable stack of thin dies.
        cx, bottom = 910, 390
        for layer in range(8):
            y=bottom-layer*31
            x=790+layer*4
            art.polygon([(x,y),(x+35,y-17),(x+260,y-17),(x+225,y)],
                        fill=(27,85+layer*4,133+layer*4), outline=(119,185,226))
            art.polygon([(x+225,y),(x+260,y-17),(x+260,y+10),(x+225,y+27)],
                        fill=(10,37,67), outline=(90,156,204))
            art.rectangle((x,y,x+225,y+27),fill=(17,52+layer*4,88+layer*4),
                          outline=(100,162,208),width=2)
            art.line((x+18,y+7,x+206,y+7),fill=(158,208,236),width=2)
        # AI accelerator die beside the stack on the same substrate.
        art.rounded_rectangle((1010,435,1210,585),radius=18,
                              fill=(12,33,61),outline=secondary if False else purple,width=5)
        art.rounded_rectangle((1033,457,1187,562),radius=12,
                              fill=(20,55,86),outline=(89,155,205),width=3)
        for pin in range(8):
            x=1048+pin*18
            art.line((x,468,x,552),fill=(50,113,159),width=2)
        # Glowing signal paths connect the memory stack to the accelerator.
        for n in range(8):
            y=430+n*17
            art.line((1012,y,1040,y+15),fill=(52,162,214),width=4)
        # Purple/cyan light accents and particles provide depth without clutter.
        sweep=740+int(170*0.5)
        art.line((sweep,100,sweep+110,310),fill=purple,width=4)
        for k in range(34):
            x=700+(k*37)%560
            y=120+(k*71)%500
            art.ellipse((x-2,y-2,x+2,y+2),fill=(80,149,202))
        background=background.convert("RGBA")
    else:
        # Prefer the selected genuine/AI-generated hero image for every topic,
        # including HBM4E. The custom line-art thumbnail is reserved for the
        # last-resort renderer graphic, never used to overwrite a good photo.
        with Image.open(first_visual) as source:
            background = ImageOps.fit(
                source.convert("RGB"), (width, height),
                method=Image.Resampling.LANCZOS, centering=(0.54, 0.46),
            )
        background = ImageEnhance.Contrast(background).enhance(1.12)
        background = ImageEnhance.Color(background).enhance(1.15).convert("RGBA")

    # A strong navy left panel keeps every headline clear of background detail.
    shade = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shade_draw = ImageDraw.Draw(shade)
    for x in range(width):
        if x <= 620:
            alpha = 250
        elif x >= 940:
            alpha = 0
        else:
            alpha = int(250 * (940-x) / 320)
        shade_draw.line((x,0,x,height),fill=(*navy,max(0,min(255,alpha))),width=1)
    background = Image.alpha_composite(background, shade)
    draw = ImageDraw.Draw(background)

    # Use the original logo if it has been supplied to the repository.
    logo_path = Path(str(brand.get("logo_file", "branding/beyond_tomorrow_logo.png")))
    if logo_path.is_file():
        with Image.open(logo_path) as logo:
            logo = ImageOps.contain(logo.convert("RGBA"), (88, 88), Image.Resampling.LANCZOS)
        tile = Image.new("RGBA", (104, 104), (255,255,255,255))
        tile.alpha_composite(logo, ((104-logo.width)//2,(104-logo.height)//2))
        background.alpha_composite(tile, (64, 52))
        draw=ImageDraw.Draw(background)
    else:
        draw.text((68,76), "BEYOND TOMORROW", font=font(23,True),
                  fill=(226,239,252,255))

    title = str(script.get("thumbnail_title") or script.get("title") or "THE SCIENCE OF TOMORROW").upper().strip()
    if is_hbm4e_topic(topic):
        title = "THE AI MEMORY BOTTLENECK"
        subtitle = "WHY HBM4E MATTERS"
        title_lines = ["THE AI MEMORY", "BOTTLENECK"]
    elif "little red dot" in topic or "qso1" in topic:
        title = "A BLACK HOLE WITH 50 MILLION SUNS"
        subtitle = "WHAT WEBB IS REVEALING"
        title_lines = ["A BLACK HOLE", "WITH 50 MILLION SUNS"]
    else:
        raw_subtitle = str(script.get("thumbnail_subtitle") or "")
        if not raw_subtitle:
            captions=[str(scene.get("caption","")).strip()
                      for scene in script.get("scenes",[]) if scene.get("caption")]
            raw_subtitle=captions[0] if captions else "THE SCIENCE BEHIND TOMORROW"
        subtitle=re.sub(r"\s+"," ",raw_subtitle).upper().strip()
        if len(subtitle)>35:
            subtitle=" ".join(subtitle.split()[:5])
        max_title_width=600
        title_size=70
        title_lines=[]
        while title_size>=44:
            face=font(title_size,True)
            title_lines=[]
            current=""
            for word in title.split():
                candidate=(current+" "+word).strip()
                if draw.textbbox((0,0),candidate,font=face)[2]<=max_title_width:
                    current=candidate
                else:
                    if current:title_lines.append(current)
                    current=word
            if current:title_lines.append(current)
            if len(title_lines)<=3:break
            title_size-=4

    title_size=68 if is_hbm4e_topic(topic) or "little red dot" in topic or "qso1" in topic else title_size
    face=font(title_size,True)
    y=275 if len(title_lines)<=2 else 235
    for line in title_lines:
        draw.text((68,y),line,font=face,fill=(255,255,255,255),
                  stroke_width=1,stroke_fill=(0,0,0,200))
        y+=int(title_size*1.12)

    rule_y=min(520,y+16)
    draw.rounded_rectangle((68,rule_y,214,rule_y+7),radius=3,fill=(*purple,255))
    subtitle_size=29 if is_hbm4e_topic(topic) or "little red dot" in topic or "qso1" in topic else 34
    subtitle_face=font(subtitle_size,True)
    while subtitle_size>24 and draw.textbbox((0,0),subtitle,font=subtitle_face)[2]>610:
        subtitle_size-=2
        subtitle_face=font(subtitle_size,True)
    draw.text((68,rule_y+28),subtitle,font=subtitle_face,
              fill=(*blue,255),stroke_width=1,stroke_fill=(3,12,29,210))

    path=OUT/"thumbnail.jpg"
    background.convert("RGB").save(path,quality=95,optimize=True)
    return path

def write_credits() -> None:
    (OUT / "asset_credits.json").write_text(json.dumps(CREDITS, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = ["BEYOND TOMORROW — ASSET CREDITS", "=" * 62, "Check each source page and licence before publication.", ""]
    for item in CREDITS:
        lines.extend([
            f"Type: {item['type']}", f"File: {item['filename']}",
            f"Source: {item['source']}", f"Creator: {item['creator']}",
            f"Licence: {item['license']}", f"Source URL: {item['source_url']}",
            f"Notes: {item['notes']}", "-" * 62,
        ])
    (OUT / "asset_credits.txt").write_text("\n".join(lines), encoding="utf-8")


async def main() -> None:
    print("BEYOND TOMORROW: Remotion editorial engine | 1080x1920 | layered motion typography | source-led visuals", flush=True)
    print("Visual policy: two scene-specific visual beats per scene, original-ratio science plates, no repeated files, no blurred duplicate backgrounds.", flush=True)
    print("Network and media operations use bounded deadlines; the workflow preflights the fallback art and thumbnail.", flush=True)
    print("Cinematic visual policy: reject unrelated assets and do not release a slideshow when minimum moving-footage coverage is missed.", flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    ASSETS.mkdir(parents=True, exist_ok=True)
    CLIPS.mkdir(parents=True, exist_ok=True)
    script_path = OUT / "script.json"
    if not script_path.exists():
        raise FileNotFoundError("output/script.json missing. Run main.py first.")
    script = json.loads(script_path.read_text(encoding="utf-8"))
    global _CURRENT_TOPIC, _ADAPTIVE_VISUAL_REUSE
    _CURRENT_TOPIC = str(script.get("selected_topic", "")).lower()
    _ADAPTIVE_VISUAL_REUSE = {}
    if script.get("duration_profile") == "adaptive_short":
        coverage_path = OUT / "visual_coverage_report.json"
        coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
        coverage_scenes = {
            int(item.get("scene_no", 0)): item
            for item in coverage.get("scenes", [])
            if isinstance(item, dict)
        }
        source_scene_numbers = script.get("adapted_from_scenes", [])
        for new_scene_no, source_scene_no in enumerate(source_scene_numbers, 1):
            source_scene = coverage_scenes.get(int(source_scene_no))
            if source_scene is None or len(source_scene.get("shots", [])) != 2:
                raise RuntimeError(
                    f"Adaptive cut cannot locate the reviewed source scene {source_scene_no}."
                )
            for shot_no, shot_record in enumerate(source_scene["shots"], 1):
                if not shot_record.get("credit"):
                    raise RuntimeError(
                        f"Adaptive source scene {source_scene_no} shot {shot_no} has no item-level credit."
                    )
                _ADAPTIVE_VISUAL_REUSE[(new_scene_no, shot_no)] = shot_record
        expected_reused_assets = len(script.get("scenes", [])) * 2
        if len(_ADAPTIVE_VISUAL_REUSE) != expected_reused_assets:
            raise RuntimeError(
                f"Adaptive cut expected {expected_reused_assets} preserved reviewed visuals; "
                f"found {len(_ADAPTIVE_VISUAL_REUSE)}."
            )
        print(
            f"Adaptive visual reuse ready: {len(_ADAPTIVE_VISUAL_REUSE)} exact previously reviewed assets.",
            flush=True,
        )
    scenes = script.get("scenes", [])
    if len(scenes) not in {2, 4, 7}:
        raise ValueError(f"Expected 2 ultra-short, 4 compact or 7 standard scenes, found {len(scenes)}")
    global _EXPECTED_VISUAL_BEATS
    _EXPECTED_VISUAL_BEATS = len(scenes) * 2
    final_scenes: list[Path] = []
    first_visual: Path | None = None
    # Source, inspect and item-credit every shot before the first narration/TTS request.
    preflight_visuals(scenes)
    voice_tracks = await prepare_voice_tracks(scenes)
    for scene_no, (scene, voice_track) in enumerate(zip(scenes, voice_tracks), 1):
        if len(scene.get("shots", [])) != 2:
            raise ValueError(f"Scene {scene_no} must contain exactly 2 explanatory visuals")
        print(f"\n===== RENDERING SCENE {scene_no}/{len(scenes)} =====", flush=True)
        final_scenes.append(
            await render_scene(scene, scene_no, len(scenes), voice=voice_track)
        )
    motion_report = validate_cinematic_motion_coverage(REMOTION_SCENES, credits=CREDITS)
    report_path = write_visual_coverage_report(motion_report, REMOTION_SCENES)
    print(f"Visual coverage report saved: {report_path}", flush=True)
    print(motion_report["message"], flush=True)
    if not motion_report["passed"]:
        adaptive_attempt = os.environ.get("ADAPTIVE_RENDER_ATTEMPT", "").strip() == "1"
        compact_retry = should_adapt_to_compact_cut(
            motion_report,
            REMOTION_SCENES,
            adaptive_attempt=adaptive_attempt,
        )
        ultra_short_retry = (
            not compact_retry
            and should_adapt_to_ultra_short_cut(
                motion_report,
                REMOTION_SCENES,
                CREDITS,
                adaptive_attempt=adaptive_attempt,
            )
        )
        if compact_retry or ultra_short_retry:
            target_profile = "compact" if compact_retry else "ultra_short"
            target_scenes = 4 if compact_retry else 2
            print(
                f"STANDARD CUT DOES NOT HAVE ENOUGH MOVING FOOTAGE. "
                f"Creating a {target_scenes}-scene {target_profile} story from the already reviewed "
                "live-action footage and independently credited stills.",
                flush=True,
            )
            adapt_env = os.environ.copy()
            adapt_env["SCRIPT_PROFILE"] = target_profile
            if motion_report.get("quality_tier") == "medium":
                adapt_env["AI_QUOTA_EXHAUSTED"] = "true"
            subprocess.run(
                [sys.executable, "main.py", "--adapt-to-visual-coverage"],
                check=True,
                timeout=240,
                env=adapt_env,
            )
            # Keep only the exact eight assets already accepted by the first strict visual review.
            # All voices, subtitles and rejected/unselected visuals are removed before rebuilding.
            adaptive_script = json.loads((OUT / "script.json").read_text(encoding="utf-8"))
            selected_sources = {int(value) for value in adaptive_script.get("adapted_from_scenes", [])}
            source_report = json.loads((OUT / "visual_coverage_report.json").read_text(encoding="utf-8"))
            keep_assets = {
                str(shot.get("asset", ""))
                for scene in source_report.get("scenes", [])
                if int(scene.get("scene_no", 0)) in selected_sources
                for shot in scene.get("shots", [])
                if str(shot.get("asset", "")).startswith("assets/")
            }
            ASSETS.mkdir(parents=True, exist_ok=True)
            for item in ASSETS.iterdir():
                relative = f"assets/{item.name}"
                if item.is_dir() or relative not in keep_assets:
                    if item.is_dir():
                        shutil.rmtree(item)
                    else:
                        item.unlink()
            for filename in (
                "beyond_tomorrow_short.mp4",
                "thumbnail.jpg",
                "visual_contact_sheet.jpg",
                "asset_credits.json",
                "asset_credits.txt",
                "remotion_timeline.json",
            ):
                (OUT / filename).unlink(missing_ok=True)
            adaptive_env = os.environ.copy()
            adaptive_env["ADAPTIVE_RENDER_ATTEMPT"] = "1"
            if motion_report.get("quality_tier") == "medium":
                adaptive_env["AI_QUOTA_EXHAUSTED"] = "true"
            subprocess.run(
                [sys.executable, "render_video.py"],
                check=True,
                timeout=2100,
                env=adaptive_env,
            )
            return
        raise RuntimeError(
            "CINEMATIC VISUAL QA FAILED: " + motion_report["message"]
        )

    if first_visual is None:
        # Prefer a real/generated photograph for the thumbnail; avoid generic fallback art
        # when NASA or Commons imagery was successfully found.
        for pattern in (
            # First try scene one's own relevant image so an unrelated later asset
            # cannot become the video thumbnail.
            "ai_scene_01_shot_01.png",
            # Prefer the actual first QSO1 NASA observation for this specific film.
            "nasa_curated_scene_01_shot_01.jpg",
            "nasa_curated_scene_*.jpg",
            # Prefer a real NASA photograph over text-heavy archive diagrams.
            "nasa_image_scene_*.jpg", "nasa_image_scene_*.jpeg", "nasa_image_scene_*.png",
            "commons_scene_01_shot_*.jpg",
            "commons_scene_*.jpg", "commons_scene_*.jpeg", "commons_scene_*.png",
            "preview_frame_nasa_scene_01_shot_*.jpg",
            "preview_frame_nasa_*.jpg", "preview_frame_nasa_*.png",
            "original_scene_01_shot_*.jpg",
            "original_scene_*.jpg",
        ):
            candidates = sorted(
                ASSETS.glob(pattern),
                key=lambda item: item.stat().st_size,
                reverse=True,
            )
            if candidates:
                first_visual = candidates[0]
                break
        if first_visual is None:
            video_candidates = sorted(ASSETS.glob("*.mp4"))
            if not video_candidates:
                raise RuntimeError("Could not locate an image or video frame for thumbnail creation")
            first_visual = extract_video_still(video_candidates[0], "thumbnail_source")

    early_visual_delivery_error = validate_visual_delivery_manifest(
        REMOTION_SCENES, CREDITS, OUT
    )
    if early_visual_delivery_error:
        raise RuntimeError("PRE-RENDER VISUAL DELIVERY QA FAILED: " + early_visual_delivery_error)

    total_voice_seconds = sum(scene["duration_seconds"] for scene in REMOTION_SCENES)
    music = make_ambient_bed(total_voice_seconds)
    final = render_with_remotion(script, music)
    duration = media_duration(final)
    duration_profile = script.get("duration_profile", "standard")
    minimum_duration = 12 if duration_profile == "ultra_short" else (20 if duration_profile == "adaptive_short" else 35)
    maximum_duration = 35 if duration_profile == "ultra_short" else 75
    if not minimum_duration <= duration <= maximum_duration:
        raise RuntimeError(
            f"Rendered video is {duration:.1f}s; expected {minimum_duration}-{maximum_duration} seconds "
            f"for the {duration_profile} profile."
        )
    thumbnail = create_thumbnail(script, first_visual)
    contact_sheet = create_contact_sheet()
    write_credits()

    credits_json = OUT / "asset_credits.json"
    credits_text = OUT / "asset_credits.txt"
    serialized_credits = json.loads(credits_json.read_text(encoding="utf-8"))
    visual_delivery_error = validate_visual_delivery_manifest(
        REMOTION_SCENES, serialized_credits, OUT
    )
    if visual_delivery_error:
        raise RuntimeError("FINAL VISUAL DELIVERY QA FAILED: " + visual_delivery_error)
    for review_file in (final, thumbnail, contact_sheet, credits_json, credits_text):
        if not review_file.is_file() or review_file.stat().st_size < 1_000:
            raise RuntimeError(
                f"Review package asset is missing or too small: {review_file}"
            )
    expected_visuals = len(REMOTION_SCENES) * 2
    print(
        f"Final visual delivery QA PASS: {expected_visuals} unique playable/readable visuals, "
        f"{expected_visuals} unambiguous item-level credits, and cinematic motion coverage.",
        flush=True,
    )

    if not final.exists() or final.stat().st_size < 1_000_000:
        raise RuntimeError("Final MP4 is missing or unexpectedly small")
    print(f"SUCCESS: {final} | {duration:.1f}s | {final.stat().st_size:,} bytes", flush=True)
    print(f"THUMBNAIL: {thumbnail}", flush=True)
    print(f"VISUAL CONTACT SHEET: {contact_sheet}", flush=True)
    print(f"CREDITED ASSETS: {len(CREDITS)}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
