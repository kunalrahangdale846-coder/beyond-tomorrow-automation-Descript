# Beyond Tomorrow — Free-First AI Science Video Automation

A review-first production pipeline for vertical science explainers. It creates a 1080×1920 MP4, thumbnail, visual contact sheet, narration, timed subtitles, research references and asset credits. Generation never publishes to YouTube automatically.

## Free-first production stack

- Research and writing: Gemini Flash for the first draft and Google Search grounding where free-tier quota is available; OpenAlex and primary-source NASA/ESA/NOAA research fallbacks remain available. Science claims must be checked against original sources.
- Preferred narrator: ElevenLabs v4 with performance direction for curious, wonder, explanatory, urgent, emphatic and reflective scenes. An explicitly owned voice ID can be configured; if none is supplied, the renderer can request an original Voice Design voice.
- Resilient narrator fallback: If the ElevenLabs API key lacks voice_generation permission or the requested voice is blocked by the account tier, the renderer switches once to the verified Deepgram Aura-2 voice for all seven scenes and logs the reason. The final QA checks the actual single provider used.
- Timed subtitles: Character-level alignment from ElevenLabs speech or Whisper timing from Cloudflare Aura-2, always converted into short, phone-readable caption beats.
- Cinematic still imagery: high-resolution Pixabay images, NASA images and eligible Wikimedia Commons images are searched using scene-specific terms; FLUX.1 Schnell and Gemini image generation provide illustrative fallbacks. Candidate visuals are checked against the exact narration before use, and every external asset receives a source/creator/licence credit.
- Real motion footage: NASA/agency video and frame-reviewed Pixabay video are prioritized. Stills receive gentle camera movement in the edit. Paid Gemini video generation is disabled in the free configuration. If no relevant visual passes checks, the render fails instead of inserting a generic slide.
- Editorial visuals: high-resolution NASA originals, complete source-frame preservation, a sharp source panel over a cinematic full-screen fill, restrained Ken Burns motion, smooth cross-dissolves, clean explanatory graphics, timed captions and mastered sound. Landscape charts and telescope video are contained rather than cropped, preserving scientific labels and all data panels.
- Music: original ambient bed or tracks manually selected from the YouTube Audio Library. Check individual attribution requirements before upload.
- Quality checks: Gemini vision frame checks where its free quota is available, narration transcript comparison, source credits, vertical format, complete audio, subtitle, clipping and loudness checks.

Cloudflare Workers AI currently documents a shared free allocation of 10,000 Neurons per account per day, reset at 00:00 UTC (05:30 India Standard Time). The allowance is shared across models, not granted separately to each model. If the allowance is exhausted, further requests fail on the Free plan. Actual daily video capacity depends on script length, number of generated images, usage by other workloads, and provider capacity. The workflow must not assume the free quota guarantees one successful video every day.

## Required GitHub Actions secrets

In repository Settings → Secrets and variables → Actions:

- GEMINI_API_KEY — research/script generation and visual QA when the free Gemini tier is available.
- ELEVENLABS_API_KEY — preferred expressive narration; grant the API key the voice_generation permission. If unavailable, the verified Cloudflare narrator is used.
- ELEVENLABS_VOICE_ID — optional; use an owned/eligible API voice ID, not a Voice Library voice on the Free API tier.
- CLOUDFLARE_ACCOUNT_ID — Cloudflare account identifier.
- CLOUDFLARE_API_TOKEN — Workers AI REST API token with Workers AI Read and Workers AI Edit permissions.
- PIXABAY_API_KEY — Pixabay stock video and high-resolution still-image search access (recommended).

Do not put API keys in chat, source files, workflow logs, or commits. Never print secret values.

## Cloudflare models and configuration

The default workflow uses:

- TTS: @cf/deepgram/aura-2-en
- Speaker: apollo
- Image generation: @cf/black-forest-labs/flux-1-schnell (8 steps for more detail; consumes the shared daily allocation)
- Speech transcription: @cf/openai/whisper-large-v3-turbo

The speaker can be changed in the workflow environment variable CLOUDFLARE_TTS_SPEAKER after listening to sample outputs. Different models and voices are not guaranteed to sound identical; review the actual audio before publication.

## Automated trending-topic selection

The **Beyond Tomorrow - Select Trending Science Topic** workflow runs daily at 08:00 India time and can also be started manually from the Actions tab. When it finds a topic that meets the evidence and freshness rules, it automatically dispatches a separate **Generate Review Video** run. That second run researches the selected topic, writes the script/storyboard, creates narration and renders the review MP4. If no topic qualifies, it safely stops without starting a video. Neither workflow uploads or publishes to YouTube.

The selector (and downstream video handoff):
- Scans six Google News RSS science feeds across space/astronomy, physics, climate/energy, life sciences, frontier technology and general science, and supplements them with direct BBC, Nature, Phys.org, New Scientist, WIRED, ScienceDaily and NASA RSS feeds.
- Considers articles published in the last seven days.
- Requires at least three matching headlines from at least two independent publishers, both recognised science or mainstream news sources. The topic must include at least two concrete event/discovery details beyond a shared organisation or mission name, and every counted headline or RSS summary must directly match at least two of those details.
- Maintains a versioned 21-day cooldown: history created under older, weaker scoring rules is re-evaluated rather than blocking topics under the current rules. Company-owned and promotional sources do not count as independent coverage.
- Scores topic candidates using independent publisher coverage, article breadth, freshness and feed diversity. This is a transparent editorial score, not search volume, views or a claim about platform-wide popularity.
- Avoids near-duplicate topics from the last 21 days using a small GitHub Actions cache of recent selections.
- Produces a reviewable `topic_selection.json` with supporting headline links, publishers, dates, selection method and alternative topics.

After a successful run, download the `beyond-tomorrow-topic-selection-RUN_ID` artifact to see the chosen topic and its evidence. Headlines are discovery signals only; the video-writing stage must still verify all science claims against primary sources.

## Generate a review video

1. Open the repository's Actions tab.
2. Select Beyond Tomorrow - Generate Review Video.
3. Choose Run workflow.
4. Enter a specific science topic to override the selector, or leave the topic blank to let the video workflow automatically select a recent trend.
5. Download the beyond-tomorrow-review-RUN_ID artifact after the run completes.

Pull-request QA deliberately uses a fixed QSO1 topic for repeatable tests; a blank manual workflow dispatch uses automatic trend selection. The artifact includes the MP4, thumbnail, contact sheet, script, metadata, topic-selection evidence, source credits, narration tracks, timed SRT subtitles and source media.

## Free-tier and licensing safeguards

- No paid AI video-generation API is called by the free workflow.
- The preferred narrator is ElevenLabs v4. The Free API tier cannot call Voice Library voices; API keys also need the voice_generation permission for Voice Design/TTS. If either check fails, the workflow explicitly falls back to Deepgram Aura-2 and validates the actual provider used.
- ElevenLabs Free output is non-commercial and requires attribution; paid plans unlock commercial use rights. Review the current ElevenLabs plan, voice licensing, API usage and commercial terms before monetizing.
- Cloudflare's 10,000-Neuron daily allowance is shared by Deepgram Aura-2 narration, Whisper transcription and any other Cloudflare model used. Monitor actual use in the Cloudflare dashboard.
- Provider API access and model licences are not a blanket guarantee that every generated output is cleared for every commercial use. Check current Deepgram, Cloudflare and model terms before monetized publication.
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

After the **Generate Review Video** workflow completes all research, rendering and quality checks successfully, a dependent job automatically uploads the MP4 to the connected YouTube channel with privacy set to **Unlisted**. Pull-request QA renders are never uploaded. If upload credentials are missing or invalid, the upload job fails visibly; the generated review artifact remains available in GitHub Actions.

Before enabling this job, add these two repository Actions secrets under Settings → Secrets and variables → Actions:

- `YOUTUBE_CLIENT_SECRETS_JSON` — the full OAuth 2.0 Desktop app client JSON downloaded from Google Cloud Console.
- `YOUTUBE_TOKEN_JSON` — an authorized token JSON containing an access token, refresh token and the `https://www.googleapis.com/auth/youtube.upload` scope.

**Android-friendly authorization option:**

1. In Google Cloud Console, create/select a project, enable **YouTube Data API v3**, configure the OAuth consent screen, and create an OAuth client of type **Web application**.
2. Add this exact authorized redirect URI to that OAuth client: `https://developers.google.com/oauthplayground`.
3. Open the official [Google OAuth 2.0 Playground](https://developers.google.com/oauthplayground/). Open its settings, enable **Use your own OAuth credentials**, and enter the Web application's client ID and client secret. Set access type to **Offline** and force consent.
4. In Step 1, enter the scope `https://www.googleapis.com/auth/youtube.upload`, authorize it with the Google account that owns the target YouTube channel, then in Step 2 exchange the authorization code for tokens.
5. Add the downloaded Web application client JSON as `YOUTUBE_CLIENT_SECRETS_JSON`. Create `YOUTUBE_TOKEN_JSON` as JSON with `token` set to the Playground access token, `refresh_token` set to its refresh token, `token_uri` set to `https://oauth2.googleapis.com/token`, `client_id` and `client_secret` from the Web client, and `scopes` set to `["https://www.googleapis.com/auth/youtube.upload"]`.
6. Add both values under the repository's Settings → Secrets and variables → Actions. Never paste either secret into chat or commit them.

Google notes that unattended access requires offline access and a refresh token. If the OAuth consent screen remains in Testing, refresh tokens for these scopes can expire after seven days; configure the app's publishing status appropriately for long-term use and complete any Google verification requirements that apply.

Keep both JSON files private and never commit them. The uploader refreshes an expired access token using the refresh token. If consent is revoked or the refresh token expires, re-authorize and replace the token secret.

The uploader sets the video to Unlisted by default. Review the video, title, description, thumbnail, credits and synthetic-media disclosure in YouTube Studio. Change it to Public yourself only when approved. The separate manual upload workflow remains available for deliberate re-uploads and supports an explicitly chosen privacy status.

## Technical notes

- Script and research: main.py.
- Media renderer: render_video.py.
- FFmpeg and ffprobe are required.
- The project uses authentic footage wherever possible, with AI-generated images and original motion graphics only as supplements.

The production workflow must generate seven consistent narration tracks, seven short timed subtitle files, and a reviewed visual package. The actual narrator provider is checked in the artifact QA; ElevenLabs is preferred when the configured key and voice are eligible, with an explicit Deepgram Aura-2 fallback. The generated artifact remains review-only until a human has watched it end-to-end.


## New editing engine

The main edit now runs in Remotion 4 using a React-based timeline composition. FFmpeg remains for media preparation, audio utilities and diagnostics. The composition uses animated scene typography, two distinct source shots per scene, caption cues and layered soundtrack. Remotion's free licence is for individuals and teams of up to three; review the current licence for your use case before commercial production.
