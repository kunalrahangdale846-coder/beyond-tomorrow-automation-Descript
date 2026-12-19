# Beyond Tomorrow renderer replacement

Replace these repository files with the matching files in this package:
- `main.py`
- `render_video.py`
- `requirements.txt`
- `.github/workflows/generate_script.yml`

Optional local assets:
- `ai_assets/scene_01.png` through `scene_08.png` (AI images; add only if you have them)
- `audio/background_music.mp3` (music you are licensed to use)
- `audio/sfx/scene_01.mp3` through `scene_08.mp3` (licensed sound effects)

The renderer will still run without optional AI images, music or SFX. It searches NASA video first,
then Wikimedia Commons images, and creates original animated scientific graphics if neither works.

GitHub setup:
1. Ensure repository secret `GEMINI_API_KEY` exists.
2. Commit all four replacement files.
3. Open Actions > Beyond Tomorrow - Video Production > Run workflow.
4. Enter a topic and run it.
5. Open the successful run, scroll to Artifacts, and download `beyond-tomorrow-cinematic-video`.
6. Extract the ZIP. The MP4 is `output/beyond_tomorrow_short.mp4`.

Important: no code can guarantee that a third-party API, external media search, or GitHub runner never
fails. This version fails loudly if the MP4 was not produced, rather than reporting a false success.
