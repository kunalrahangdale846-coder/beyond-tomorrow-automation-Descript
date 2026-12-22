# Beyond Tomorrow — AI Science Video Automation

A review-first production pipeline for vertical science explainers. It creates a 1080×1920 MP4, a thumbnail, a visual contact sheet, narration, research references and asset credits. Generation never publishes to YouTube automatically.

## Current production approach

- Seven-scene science story, normally 125–155 spoken words (about one minute). For the current Roman Space Telescope first-images topic, a NASA-sourced 143-word fallback story uses 14 distinct shot searches and three NASA primary-source links when Gemini script generation is quota-limited. OpenAlex research discovery is supplemented with Gemini Google Search grounding; the run prefers a current Google Search-grounded brief, but if Gemini quota is exhausted it can fall back to linked OpenAlex scholarly records, explicitly labelled for human fact-checking.
- Two distinct explanatory visual beats per scene (14 total): relevant stock footage first, then short Gemini-generated video, relevant NASA/Wikimedia stills, Gemini-generated images, and finally original designed explanatory artwork.
- Still images receive slow camera movement so the result remains an explainer rather than a static slideshow.
- Full phrase-level narration subtitles are timed to the synthesized speech, burned into the video, and saved as seven SRT sidecars; short scene headings remain separate.
- Expressive scene-level and phrase-level Edge TTS delivery, pauses, on-screen scene captions, transitions and an original low-level ambient bed.
- Vertical H.264/AAC output with 1080×1920 resolution and fast-start MP4 metadata.
- A frame-level Gemini visual review now inspects actual frames from externally sourced stock clips and stills against the exact narration and shot prompt. Unrelated stock footage is rejected rather than accepted on keyword overlap alone. If visual review cannot run, external stock assets fail closed and the pipeline falls back to generated/original explanatory visuals.
- The workflow creates a review artifact only. A separate manually triggered upload workflow is kept separate.

## Required GitHub Actions secrets

In repository Settings → Secrets and variables → Actions:

- `GEMINI_API_KEY` — Google Gemini API key for script generation, visual review, and generated visual fallbacks.
- `PIXABAY_API_KEY` — optional key for Pixabay stock video. If absent, the pipeline uses NASA and other supported visual fallbacks.

Never paste API keys into chat, source code, workflow files, or commit history.

## Generate a review video

1. Open the repository's Actions tab.
2. Select **Beyond Tomorrow - Generate Review Video**.
3. Choose **Run workflow**.
4. Enter a specific science topic, or leave it blank to select a recent science topic.
5. Wait for the workflow to finish and download the `beyond-tomorrow-review-RUN_ID` artifact.

The artifact includes:

- `beyond_tomorrow_short.mp4` — review video.
- `thumbnail.jpg` and `visual_contact_sheet.jpg`.
- `script.json` and `video_metadata.json`.
- `asset_credits.txt` and `asset_credits.json`.
- `assets/` — source media, generated visuals, narration and preview frames.

## More natural narration

The renderer can use **ElevenLabs v4** for a more lifelike, performed presenter voice. Enable it by adding an Actions secret named `ELEVENLABS_API_KEY` under the repository's **Settings → Secrets and variables → Actions**. The default voice is **Lawrence — Bright and Informative**. You can override it with an Actions variable named `ELEVENLABS_VOICE_ID` after auditioning a voice in ElevenLabs. Character-level timing from the API is used to align the sentence subtitles. If the secret is absent or the service is unavailable, the existing Edge TTS voice remains the fallback.

## Review before publication

A green workflow result means technical checks passed; it does not prove that the video is editorially excellent, scientifically flawless, or guaranteed to perform well. Before uploading, watch the complete MP4 and check:

1. Every visual matches the sentence being narrated; inspect the contact sheet and any AI-generated scenes.
2. Each factual claim is supported by the cited research or primary source; remove or qualify claims that go beyond the evidence.
3. The first seconds establish a clear curiosity gap without misleading clickbait.
4. Captions are readable on a phone and do not cover important visual information or YouTube interface areas.
5. Narration is clear and natural; music never masks speech; the ending feels intentional.
6. Asset licences and attribution are suitable for the intended commercial use.
7. If realistic synthetic scenes are present, apply YouTube's altered/synthetic-content disclosure as required.

## YouTube upload

The separate **Beyond Tomorrow - Upload Approved Video to YouTube** workflow is manually triggered and requires the run ID of a reviewed generation. It does not upload automatically after generation. YouTube OAuth credentials must be configured as repository secrets. Keep the first upload unlisted until the uploaded video and metadata have been checked.

## Technical notes

- Renderer: `render_video.py`.
- Script and research: `main.py`.
- FFmpeg and ffprobe are required.
- Google Gemini image generation uses `gemini-3.1-flash-image`; short-video generation uses `gemini-omni-1.2-flash`; visual review uses `gemini-3.1-flash-lite`.
- Gemini video generation is capped per run to control latency and API usage.
- NASA and Wikimedia assets can have item-specific attribution or licence requirements; verify the source page before publication.
- AI-generated imagery is illustrative, not archival evidence or a real scientific observation.
- The pipeline is an automated production aid, not a guarantee of virality, monetization, or audience retention.
