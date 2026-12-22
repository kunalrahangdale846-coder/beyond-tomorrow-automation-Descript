Beyond Tomorrow — AI Science Video Automation

This package replaces the earlier two-file prototype with a review-first production pipeline:



A topic is supplied manually, or left blank to choose a recent science topic from Google News RSS headlines.

The topic is researched through OpenAlex scholarly metadata and accessible abstracts.

Gemini generates a 7-scene, approximately 60-second script and a four-shot storyboard for every scene.

Each scene contains four distinct visual beats (28 per Short). Every beat searches for footage tied to the exact sentence and concrete subject being narrated in that scene. Pixabay candidates must match multiple specific query terms; NASA candidates must pass a metadata relevance check. **Every final shot must be moving video. Static images, generated illustrations, diagrams and fallback graphics are disabled in the final render.** If a sufficiently relevant clip cannot be found, the render stops instead of filling the gap with unrelated footage.

Captions are lightweight outlined text with no opaque caption panel, keeping the footage visible. The renderer uses frequent cuts, camera motion, and crossfades.

Edge TTS generates narration with scene-specific delivery (curiosity, urgency, wonder, explanation, reflection, emphasis or warmth), small phrase-level pitch/rate changes and natural sentence pauses. FFmpeg creates vertical 1080×1920 video with motion, shot transitions, on-screen captions, ambient audio, and scene transitions.

The pipeline creates an MP4, thumbnail, visual contact sheet, script, metadata and attribution files.

The generated workflow artifact is for human review. A separate, manually triggered workflow uploads the selected run to YouTube (Unlisted by default).


Files


main.py — optional recent-topic selection, OpenAlex research, script and storyboard.

render_video.py — relevance-checked Pixabay / NASA moving footage, expressive Edge TTS narration, FFmpeg, thumbnail and credits.

authorize_youtube.py — one-time local OAuth authorization.

upload_youtube.py — uploads a reviewed artifact through YouTube Data API v3.

.github/workflows/generate_script.yml — creates a review package.

.github/workflows/upload_youtube.yml — separately uploads a selected review artifact.


1. Replace the repository files

Copy these files/folders into the same locations in your repository. Disable or delete the old .github/workflows/generate_script.yml workflow so you do not accidentally run the old workflow.


main.py
render_video.py
requirements.txt
authorize_youtube.py
upload_youtube.py
README.md
.gitignore
.github/workflows/generate_script.yml
.github/workflows/upload_youtube.yml

Commit the changes to your default branch.


2. Add the Gemini API key

In GitHub: Settings → Secrets and variables → Actions → New repository secret.



Name: GEMINI_API_KEY

Value: your Google AI Studio API key.

For genuine stock footage beyond NASA's space and aviation archive, optionally add another repository secret:

Name: PIXABAY_API_KEY

Value: your free Pixabay API key from https://www.pixabay.com/api/docs/ . Without it, the renderer tries NASA moving footage only. If no suitable moving clip exists for a shot, the render fails rather than inserting a still image.


The script writer uses the configured Gemini text model and falls back to a research-based storyboard when Gemini is temporarily unavailable. The final video renderer uses moving Pixabay/NASA footage only; it does not replace missing clips with AI still images or generic graphics.


3. Generate a review video


Open the repository's Actions tab.

Choose Beyond Tomorrow - Generate Review Video.

Select Run workflow.

Enter a science topic. Leave the topic blank to select one from recent Google News science headlines.

Run the workflow and wait for it to finish.

Open the completed run and download the artifact named beyond-tomorrow-review-RUN_ID.


Copy the numeric run ID from the workflow run URL. The artifact includes:



beyond_tomorrow_short.mp4 — the video to watch and review.

thumbnail.jpg — a generated landscape thumbnail.

visual_contact_sheet.jpg — preview frames extracted from the moving clips for quick visual review; these frames are not used as still-image shots.

script.json and video_metadata.json.

asset_credits.txt and asset_credits.json.

assets/ — downloaded moving video clips, preview frames, voice tracks, and supporting render assets.


The generator intentionally does not upload to YouTube.


4. Authorize your own YouTube channel (one time)

YouTube uploads require OAuth 2.0 user authorization. An API key alone cannot upload to a channel. Follow Google's official YouTube upload guide and OAuth authorization guide.



Open Google Cloud Console, create/select a project, and enable YouTube Data API v3.


Configure the OAuth consent screen and add your own Google account as a test user if the app is still in Testing.


Create an OAuth 2.0 Desktop app client ID and download the client JSON.


On your own computer, install the dependencies:

python -m pip install -r requirements.txt

Save the downloaded file as client_secret.json in this folder, then run:

python authorize_youtube.py --client-secrets client_secret.json --output youtube_token.json

Complete the browser consent using the Google account that owns/manages the Beyond Tomorrow channel. The script saves youtube_token.json with a refresh token.


In GitHub repository Settings → Secrets and variables → Actions, create:

YOUTUBE_CLIENT_SECRETS_JSON — paste the full contents of client_secret.json.
YOUTUBE_TOKEN_JSON — paste the full contents of youtube_token.json.


Never commit either JSON file to GitHub. Keep the OAuth token secret. If you revoke access or Google expires the refresh token, repeat the authorization and update the GitHub secret.


5. Upload a reviewed video


First watch the MP4 and inspect the credits and thumbnail from the generation artifact.

Open Actions → Beyond Tomorrow - Upload Approved Video to YouTube.

Click Run workflow.

Enter the numeric video_run_id from the successful generation workflow URL.

Leave privacy as unlisted for the first upload. Select public only after you have reviewed the finished upload and confirmed the channel settings.

Choose the correct Made for Kids answer for the content. The default is false; change it when the video is specifically directed to children.

Review Contains Synthetic Media. The default is true because this pipeline may use realistic AI-generated imagery. Keep it enabled when the finished video contains realistic synthetic scenes covered by YouTube's disclosure policy; only select false when that disclosure does not apply.

Run the workflow. The result log prints the YouTube URL.


The upload workflow can only upload the video artifact from the specified completed run. It does not publish automatically after video generation.


6. Local smoke checks

Python syntax checks:


python -m py_compile main.py render_video.py authorize_youtube.py upload_youtube.py

System tools required by the renderer: ffmpeg and ffprobe.


Important limits and publishing checks


This is automated production, not a guarantee of virality or audience retention. Review each MP4 before making it public.

OpenAlex records are research discovery sources; check the cited papers and claims before publication. Headlines used for topic selection are not treated as scientific evidence.

NASA media items can contain third-party restrictions. Check each NASA item page. Wikimedia images include captured licence/creator details; comply with the licence shown in the credits.

AI-generated visuals are illustrations, not real evidence. Clearly label reconstructions/artist impressions when needed.

Edge TTS uses a network service; the runner needs outbound internet access.

The renderer requires 28 relevant moving clips. Stricter relevance checks can cause a run to stop when a provider returns unrelated results; this is intentional because irrelevant footage should not be inserted just to complete a video.

The uploader includes YouTube's status.containsSyntheticMedia disclosure. The upload workflow defaults this to true because realistic AI-generated imagery may appear; review the final video and make the disclosure truthful. See the YouTube video resource and policy revision notes.

The uploader is designed to upload your own content to your own authorized channel. Do not use it for other people's channels or content without permission.

