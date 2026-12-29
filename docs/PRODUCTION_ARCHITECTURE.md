# Beyond Tomorrow production architecture

## Production quality checkpoints

| Checkpoint | Implementation status | Release behavior |
|---|---|---|
| A — Scene-specific image generation | Implemented with budget controls | Nano Banana Pro uses 2K 9:16 output when a valid Gemini API key and quota are available; maximum two requests per run by default. Cloudflare FLUX is an independent, separately gated fallback and remains off by default to avoid unexpected usage charges. |
| B — Real footage selection | Implemented | Every candidate video is checked at four points (12%, 36%, 62%, 88%). Footage must have item-level provenance and pass semantic visual review. Local renderer animations never count as real footage. |
| C — Canva Brand Kit | Partial | The Beyond Tomorrow Brand Kit ID, reference design, colours and layout are used in the local thumbnail renderer. The authenticated Worker currently has no verified design/export routes, the reference design has no Autofill fields, and the actual logo file is not bundled in this repository. Therefore the production workflow does not claim to export a live Canva design. |
| D — Visual quality gates | Implemented | The pipeline blocks renderer-dominated visual packages, low-quality AI stills, soft/unrelated visuals, poor thumbnail image statistics, insufficient source footage, incomplete credits, and technical/audio defects. The independent readiness report must pass before a review package can be promoted. |
| E — YouTube publishing | Preserved | Upload remains in the protected `youtube-publish` environment and requires explicit human watch-through and rights-review confirmations. No unapproved automatic public upload occurs. |
| Sound design | Implemented | The renderer adds an original scene-boundary whoosh/tick effect and a low-level evolving synth ambience beneath narration; final loudness and peak checks remain mandatory. |

## Single-run production path

The scheduled or manually dispatched `select_trending_topic.yml` workflow performs topic discovery, evidence hand-off, and a reusable `generate_script.yml` job in the same GitHub Actions run. There is no second topic-copy/paste dispatch.

1. **Discovery:** rank recent science and technology stories using independent RSS coverage and freshness.
2. **Research:** use linked scholarly records and topic-specific primary sources. News headlines establish current interest, not scientific truth. The script stage refuses to invent support when it cannot find enough linked evidence.
3. **Editorial script:** build a scene-by-scene storyboard with two distinct visual beats per scene. Adaptive duration is allowed only when the shorter cut has enough accepted source footage and independent source stills.
4. **Visual acquisition:** search relevant moving footage first, then primary-source and licensed stills. For technology topics, search terms target the actual physical subject (for example, silicon wafers, cleanroom fabrication, chip packaging/interposers and AI data-centre hardware). Reject unrelated studios, presenters, training footage and generic stock.
5. **AI stills:** for shots still lacking a suitable source visual, request a topic-specific Nano Banana Pro still at 2K portrait resolution when the Gemini API is enabled and quota is available. The default cap is two image requests per run. Cloudflare FLUX is implemented as an independent fallback but remains opt-in because its free daily allocation is limited and excess usage may be billable. API calls are subject to the user's active quota and billing settings; an API key alone does not guarantee free access.
6. **Motion coverage:** four sampled frames are reviewed for each candidate clip. Only item-level credited source footage or explicitly identified AI-generated video can satisfy cinematic motion coverage. Local explanatory animations are clearly labelled, can support a concept, and are capped at 35% of all visual beats; they cannot substitute for the documentary footage quota.
7. **Voice and captions:** the default voice path is Microsoft Edge TTS when the Cloudflare voice allocation is unavailable. Audio generation must cover the complete film; captions are aligned to narration duration and are not counted as a single cue merely because a scene uses a fallback voice.
8. **Sound and film render:** FFmpeg synthesizes restrained scene-boundary effects and an ambient music bed; Remotion composes the vertical film. Final H.264/AAC, 1080x1920, 30 FPS, audio duration, loudness and peak checks are required.
9. **Thumbnail and brand:** every episode receives a topic-specific 1280x720 thumbnail using the stored Canva palette and reference layout. The renderer includes the original logo only when `branding/beyond_tomorrow_logo.png` is present. The current repository does not contain that logo file, so text branding is used until the actual logo is supplied as a repository asset. Canva itself does not export the thumbnail in the current Worker configuration.
10. **Release gate:** validate research evidence, semantic scene relevance, image quality, visual diversity, moving footage, renderer-art ratio, credits, thumbnail image quality, captions, audio and encoding. Any failed gate blocks promotion to the YouTube review/publish workflow.
11. **YouTube:** upload is a separate approval workflow; the pipeline does not publish automatically.

## Canva automation boundary

- Brand Kit ID: `kAHe8NNiSkQ`
- Reference design ID: `DAHfCkimwZA`
- The inspected reference design has no Autofill fields.
- The configured Worker redirects to Canva for OAuth authorization, but its design/export routes returned HTTP 404 during the prior production probe.
- The local workflow therefore uses the actual Brand Kit palette and reference layout metadata; it does not modify or export a live Canva design.
- To complete the final Canva sub-checkpoint, the Worker needs a verified authenticated design-create/export route, and the real logo must be added to the repository. No Canva subscription or Autofill operation is assumed by the current workflow.

## Release and monetization

The automated report states technical and editorial readiness only. It does not guarantee acceptance into the YouTube Partner Program or monetization. Human review of the complete video, thumbnail, sourcing, commercial-use rights and disclosure settings remains mandatory.

## Quality principle

A relevant still can support a short visual beat, but pan/zoom on a still does not count as moving-footage coverage. A local explanatory animation is not archival footage or a scientific observation. If the source/AI visual requirements are not met, fail closed instead of publishing unrelated stock, generic slides or a renderer-only video.
