# Beyond Tomorrow — AI Science & Technology Video Automation

A review-first production pipeline for original science and technology explainers. It creates a vertical 1080×1920 MP4, 16:9 thumbnail, visual contact sheet, narration, timed subtitles, research references and item-level asset credits. Generation never publishes to YouTube automatically. A green technical run is a preflight result, not a promise of editorial quality, audience growth or YouTube Partner Program approval.

## Free-first production stack

- Research and writing: Gemini Flash for the first draft and Google Search grounding where free-tier quota is available; OpenAlex and primary-source NASA/ESA/NOAA research fallbacks remain available. Science claims must be checked against original sources.
- Primary narrator: Deepgram Aura-2 via Cloudflare Workers AI, with scene-level delivery direction (curious, wonder, explanatory, urgent, emphatic and reflective).
- Quota-safe narrator fallback: if Cloudflare TTS is rate-limited or its daily neuron allocation is exhausted, the renderer switches to Microsoft Edge TTS for the current and remaining scenes.
- Timed subtitles: Whisper is currently disabled to preserve the shared Cloudflare neuron budget. Sentence-level caption beats are generated from the exact full-scene narration and measured audio duration; the readiness gate checks that every caption track covers and matches the complete script.
- Cinematic still imagery: high-resolution Pixabay images, NASA images and eligible Wikimedia Commons images are searched using scene-specific terms; FLUX.1 Schnell and Gemini image generation provide illustrative fallbacks. Candidate visuals are checked against the exact narration before use, and every external asset receives a source/creator/licence credit.
- Real motion footage: NASA/agency video and frame-reviewed Pixabay video are prioritized. Stills receive gentle camera movement in the edit. Gemini video generation is disabled by default; it is an optional potentially chargeable API feature. If no relevant visual passes checks, the render fails instead of inserting a generic slide.
- Editorial visuals: full-screen portrait documentary imagery, original-ratio source-frame preservation, gentle camera movement, smooth cross-dissolves, restrained explanatory graphics, clean typography, timed captions and mastered sound. Avoid oversized dark panels and blurred duplicate backgrounds. A topic-specific photographic or clearly disclosed AI visual mix is required; original diagrams are supporting visuals, not a substitute for all cinematic imagery.
- Music: original ambient bed or tracks manually selected from the YouTube Audio Library. Check individual attribution requirements before upload.
- Quality checks: source/scene relevance, optional Gemini vision review when quota is available, frame-level composition diversity, exact caption-to-script matching, full-scene audio-duration checks, item-level credits, vertical format, caption timing, clipping and loudness checks. The automated system does not transcribe and compare the rendered speech with the script; listening to the complete narration remains part of mandatory human review before upload.

Cloudflare Workers AI currently documents a shared free allocation of 10,000 Neurons per account per day, reset at 00:00 UTC (05:30 India Standard Time). The allowance is shared across models, not granted separately to each model. If the allowance is exhausted, further requests fail on the Free plan. Actual daily video capacity depends on script length, number of generated images, usage by other workloads, and provider capacity. The workflow must not assume the free quota guarantees one successful video every day.

## Required GitHub Actions secrets

In repository Settings → Secrets and variables → Actions:

- GEMINI_API_KEY — research/script generation and visual QA when the free Gemini tier is available.
- CLOUDFLARE_ACCOUNT_ID — Cloudflare account identifier.
- CLOUDFLARE_API_TOKEN — Workers AI REST API token with Workers AI Read and Workers AI Edit permissions.
- PIXABAY_API_KEY — Pixabay stock video and high-resolution still-image search access (recommended).

Do not put API keys in chat, source files, workflow logs, or commits. Never print secret values.

## Cloudflare models and configuration

The default workflow uses:

- Narration: @cf/deepgram/aura-2-en (speaker: apollo); Microsoft Edge TTS is the quota-safe fallback.
- Image generation: @cf/black-forest-labs/flux-1-schnell (consumes the shared daily allocation).
- Speech transcription: @cf/openai/whisper-large-v3-turbo (local subtitle timing is used if the quota is unavailable).

The voice speaker can be changed through `CLOUDFLARE_TTS_SPEAKER`. Review the actual audio before publication.

## Automated trending-topic selection

The **Beyond Tomorrow - Approved Production Pipeline** is currently a manual `workflow_dispatch` entry point; no daily schedule is enabled yet. In one GitHub Actions run, it first performs the actual Canva logo export preflight, then selects an evidence-backed topic, uploads the topic/evidence and logo handoffs as internal artifacts, and calls the reusable production job only when both stages succeed. The production job then researches the topic, writes the script/storyboard, creates narration, renders the MP4 and runs release QA. If Canva export fails, no Gemini topic-selection or research/script calls start. If no topic qualifies, the run stops before the main research/script, narration and render stages. It never uploads or publishes to YouTube.

The selector (and downstream video handoff):
- Scans six Google News RSS science feeds across space/astronomy, physics, climate/energy, life sciences, frontier technology and general science, and supplements them with direct BBC, Nature, Phys.org, New Scientist, WIRED, ScienceDaily and NASA RSS feeds.
- Considers articles published in the last seven days.
- Requires at least three matching headlines from at least two independent publishers, both recognised science or mainstream news sources. The topic must include at least two concrete event/discovery details beyond a shared organisation or mission name, and every counted headline or RSS summary must directly match at least two of those details.
- Maintains a versioned 21-day cooldown: history created under older, weaker scoring rules is re-evaluated rather than blocking topics under the current rules. Company-owned and promotional sources do not count as independent coverage.
- Scores topic candidates using independent publisher coverage, article breadth, freshness and feed diversity. This is a transparent editorial score, not search volume, views or a claim about platform-wide popularity.
- Avoids near-duplicate topics from the last 21 days using a small GitHub Actions cache of recent selections.
- Produces a reviewable `topic_selection.json` with supporting headline links, publishers, dates, selection method and alternative topics.

After a successful run, download the `beyond-tomorrow-topic-selection-RUN_ID` artifact to see the chosen topic and its evidence. Headlines are discovery signals only; the video-writing stage must still verify all science claims against primary sources.


## YouTube channel connection

The uploader uses Google OAuth, not a YouTube API key. The authorization utility requests only the scopes needed to upload videos, verify the intended channel, and read non-monetary YouTube Analytics for the channel-improvement feedback loop:

- `youtube.upload` — upload the approved video and its metadata.
- `youtube.readonly` — verify the exact target channel before any upload.
- `yt-analytics.readonly` — read channel/video performance metrics such as views, watch time and retention-related measures.

One-time setup:

1. In Google Cloud Console, create or select a project for Beyond Tomorrow.
2. Enable **YouTube Data API v3** and **YouTube Analytics API**.
3. Configure Google Auth Platform. For a single-owner personal automation, choose **Personal** audience mode if the console offers it for this new project. It is limited to the account that created the app and avoids the seven-day token expiry that applies to External apps left in Testing. If using External mode, do not leave the app in Testing for ongoing automation.
4. Create an OAuth client of type **Desktop app** and download its JSON file.
5. Save it in the repository working folder as `client_secret.json`, then run `python authorize_youtube.py --client-secrets client_secret.json --output youtube_token.json`.
6. Complete Google's consent screen using the Google account that owns or manages the intended YouTube channel. The script prints the channel names and IDs visible to that account. Confirm the exact Beyond Tomorrow channel.
7. In GitHub repository Settings → Environments, create the protected environment `youtube-publish` (see the upload approval setup below), then add these as **environment secrets** there:
   - `YOUTUBE_CLIENT_SECRETS_JSON` — complete contents of the downloaded OAuth client JSON.
   - `YOUTUBE_TOKEN_JSON` — complete contents of `youtube_token.json`.
   - `YOUTUBE_CHANNEL_ID` — exact channel ID printed by the authorization script.

Never upload these JSON files to the repository, paste them into issues, or share them in chat. The uploader fails closed if `YOUTUBE_CHANNEL_ID` is missing or does not match the authenticated account's visible channels.

The upload workflow loads the generated `video_metadata.json` and `thumbnail.jpg`, uploads the title, description, tags and video, then waits for YouTube processing and sets the custom thumbnail. The production run now prepares an approval summary containing the proposed title, description, readiness result and review-artifact link. After a successful render, the `youtube-publish` job waits for your GitHub Environment approval. **Approve** uploads the video as Unlisted with the generated metadata and thumbnail; **Reject** skips the upload. The approval summary is written before the gate, and the YouTube secrets are available only after approval.

Create the protected environment in GitHub: Repository Settings → Environments → New environment → enter `youtube-publish`. Under deployment protection rules, select **Required reviewers** and add your GitHub account. Leave **Prevent self-review** disabled if you are the only person who will trigger and approve the release; otherwise add a second reviewer and enable it. Keep the environment public-repository protection rules active. Add the three YouTube secrets to this environment, not to workflow files or commits. Also add the environment variable `YOUTUBE_APPROVAL_GATE_ENABLED` with value `true` only after the Required reviewers rule is saved. The workflow fails closed when this variable is absent or false.

The Analytics permission enables an evidence-based feedback loop; it does not itself confer monetization eligibility. Channel analytics and YPP requirements must be evaluated separately.

## Canva integration status

The repository uses the Beyond Tomorrow Brand Kit identity (navy/purple/blue palette) and the existing approved reference design `DAHfCkimwZA`. The design has no Autofill data fields, so the pipeline does not use Canva Autofill and does not reuse the static AI-chip thumbnail as every episode's thumbnail. Instead, the production preflight calls the authenticated Worker to export the approved reference design, validates the returned PNG, and extracts the existing logo tile. That logo is handed to both the Remotion opening brand header and the Pillow thumbnail renderer. The workflow then builds a fresh topic-specific thumbnail with a new hero visual and headline. The live export has not yet been confirmed by a completed production run; the first end-to-end smoke test must pass the preflight before Gemini research, narration or video rendering can start. A successful OAuth callback alone is not proof that Canva export works.

The production artifact now includes `youtube_readiness_report.json`. In addition to technical, research, audio, caption and thumbnail checks, it requires a minimum proportion of externally sourced or AI-generated visual beats across different scenes, including at least one source/AI motion clip on standard/adaptive cuts. Locally rendered line-art diagrams alone do not pass. It records the Canva integration status and a mandatory human-review checklist, and explicitly marks YouTube Partner Program suitability as not assessed.

## Run the end-to-end production smoke test

1. Open the repository's Actions tab.
2. Select **Beyond Tomorrow - Approved Production Pipeline**.
3. Choose **Run workflow** and set `approve_production` to true. Leave the topic blank for evidence-backed automatic selection.
4. Keep `allow_gemini_api`, `enable_gemini_visual_review`, `enable_cloudflare_tts` and `enable_cloudflare_flux` enabled for the normal bounded quality path, subject to the API account's billing tier and quotas.
5. Leave `allow_nano_banana` and `enable_gemini_video` false for the free-first smoke test; those two Gemini media-generation options may incur separate API charges.
6. The pipeline exports the Canva logo first, selects an evidence-backed topic, then renders and uploads a review artifact. If the topic or Canva preflight fails, the video stage does not start.

Pull-request QA deliberately uses a fixed QSO1 topic for repeatable tests. A successful production run creates the **beyond-tomorrow-review-RUN_ID** artifact containing the MP4, thumbnail, contact sheet, script, metadata, topic-selection evidence, source credits, narration tracks, timed SRT subtitles and source media.

## Free-tier and licensing safeguards

- Gemini image/video generation is disabled by default in the free-first production workflow. Research/script/visual-review Gemini API calls remain enabled by default but are only free when the connected Google AI project has free-tier quota; a billed project can incur charges.
- Cloudflare's free daily neuron allocation is shared across Deepgram narration, Whisper transcription and FLUX image generation. When the TTS allocation is exhausted, the renderer switches to Edge TTS and does not keep retrying Cloudflare for narration. FLUX may still be unavailable until the quota resets.
- Edge TTS and Cloudflare/Deepgram have separate provider terms. Confirm the applicable commercial-use rights before monetizing videos; do not assume that free access automatically grants commercial rights.
- NASA and Wikimedia assets can have item-specific attribution or third-party restrictions; verify each source page.
- Pixabay assets are subject to the Pixabay Content License and API limits; retain attribution/source details and do not redistribute unmodified assets as standalone files.
- YouTube Audio Library tracks can have individual attribution requirements. Check the track page and current YouTube terms.
- A green workflow means technical gates passed; it does not prove editorial excellence, factual perfection, legal clearance, or guaranteed audience performance.

## Review before publication

Watch the entire MP4 and verify:

1. Every visual matches the exact sentence being narrated.
2. Claims are supported by source research, including dates and uncertainty.
3. The opening hook is accurate and compelling.
4. Captions are timed, legible on a phone and clear of interface overlays.
5. Narration and music are balanced, and the ending feels intentional.
6. Every asset has suitable commercial-use rights and required attribution.
7. Any realistic synthetic imagery is disclosed under YouTube's altered/synthetic-content rules when required.

## YouTube upload

The separate Beyond Tomorrow - Upload Approved Video to YouTube workflow is manually triggered and requires a generation run ID, an explicit confirmation that the complete video has been watched and reviewed, and a separate confirmation that commercial-use rights have been checked. Both confirmations default to false. The readiness report must pass, and the visual QA reports must pass. Upload remains Private or Unlisted; review the uploaded video in YouTube Studio before making it Public.

## Technical notes

- Script and research: main.py.
- Media renderer: render_video.py.
- FFmpeg and ffprobe are required.
- The project uses authentic footage wherever possible, with AI-generated images and original motion graphics only as supplements.

The production workflow creates two, four or seven consistent narration tracks and matching timed subtitle files, depending on the adaptive cut selected from the available high-quality footage. Artifact QA checks provider consistency and scene-level narration integrity. The generated artifact remains review-only until a human has watched it end-to-end.


## New editing engine

The main edit now runs in Remotion 4 using a React-based timeline composition. FFmpeg remains for media preparation, audio utilities and diagnostics. The composition uses animated scene typography, two distinct source shots per scene, caption cues and layered soundtrack. Remotion's free licence is for individuals and teams of up to three; review the current licence for your use case before commercial production.


## Production AI provider profile (budget-capped)

The production workflow uses the Gemini Developer API key for grounded research, script/storyboard generation and optional scene-frame review when the project has API quota. Nano Banana image generation is limited to **one attempt per run** and is disabled by default in the free-first workflow because it can incur separate Gemini API charges. A consumer Gemini subscription alone does not provide Gemini Developer API quota.

When both `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` secrets are present, Cloudflare Deepgram Aura-2 narration is enabled by default for up to seven scene requests, with Microsoft Edge TTS and local Piper Amy medium as consistent-provider fallbacks. Whisper is currently disabled; subtitles are timed locally against the full narration. If Workers AI quota is exhausted, the provider breaker switches to fallback instead of repeatedly retrying. Cloudflare FLUX image generation is bounded to one rescue attempt and is enabled by default; it shares the account's daily Workers AI allocation with Aura-2. Gemini Omni video generation is disabled by default and may be enabled manually using `enable_gemini_video=true` only when API charges are acceptable.

The upload workflow accepts only **Private** or **Unlisted** and now requires two explicit manual attestations: complete editorial review and rights/licence review. Review the MP4, contact sheet, readiness report, sources, title/description and thumbnail; change visibility to Public manually in YouTube Studio only after that review. These engineering gates improve reliability but cannot guarantee YPP eligibility, acceptance, views or earnings.
