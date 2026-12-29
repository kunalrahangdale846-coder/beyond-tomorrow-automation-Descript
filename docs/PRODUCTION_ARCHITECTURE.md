# Beyond Tomorrow production architecture

## Single-run production path

The scheduled or manual select_trending_topic.yml workflow performs topic discovery, evidence hand-off, and a reusable generate_script.yml job in the same GitHub Actions run. There is no second topic-copy/paste dispatch.

1. Discovery: rank recent science and technology stories using independent RSS coverage and freshness. Gemini is optional and disabled in quota-safe production mode.
2. Research: use linked OpenAlex scholarly records and topic-specific primary sources. News headlines establish current interest, not scientific truth. The script stage refuses to invent support when it cannot find enough linked evidence.
3. Editorial script: produce a seven-scene, two-shot storyboard when source coverage supports it. Existing topic-specific fallbacks cover HBM4E, Roman, Hubble and the Little Red Dots.
4. Visual acquisition: search relevant moving footage first, then NASA, Openverse, Wikimedia Commons and Pixabay stills. For semiconductor topics, search for actual wafer fabrication, cleanrooms, advanced packaging, chip assembly and AI data-centre footage. Inspect multiple frames of each video and candidate relevance; item-level credits are mandatory. Unrelated footage is rejected.
5. Abstract-concept motion: for HBM4E data-flow/interposer beats, render an original H.264 animated schematic locally only as a clearly labelled supporting visual. It is never counted as external cinematic coverage and cannot substitute for a balanced mix of source footage and approved images.
6. Voice and captions: Microsoft Edge TTS is the default voice path. Subtitle timing is local; Cloudflare TTS and Whisper are not required.
7. Film render: Remotion composes the 9:16 Short; FFmpeg handles source clips, transitions, sound and encoding.
8. Canva brand stage: the actual Beyond Tomorrow Canva Brand Kit and inspected reference thumbnail define the thumbnail palette and layout. The review artifact contains the Canva design links and a machine-readable brand handoff. The local renderer creates the thumbnail; Canva does not render the MP4.
9. Release gate: validate H.264/AAC MP4, duration, motion coverage, audio loudness/peaks, narration-aligned captions, visual uniqueness, relevance, and asset credits. Upload the review package only when the full QA gate passes.
10. YouTube: upload is a separate approval workflow; this pipeline does not publish automatically. A seven-scene short needs at least seven source/AI visual beats across five scenes and at least one source/AI motion clip before it can reach human review.

## Quota and cost policy

Gemini text research/script and visual-review calls use the configured `GEMINI_API_KEY` when available, with deterministic/source-based fallbacks. Gemini image-generation models (Nano Banana Pro and Gemini Flash Image) are billed API capabilities and are disabled by default. The workflow only enables them when the repository variable `ALLOW_PAID_GEMINI_IMAGE_GENERATION=true` is deliberately set; do not set this variable on a no-spend setup. The image budget defaults to zero. Cloudflare Workers AI image generation remains opt-in and shares the account's daily neuron allocation with TTS and Whisper, so it must not be enabled in a way that starves narration. Public media endpoints, OpenAlex, and Edge TTS remain the free-first fallback path and are guarded by bounded retries and fail-closed quality checks.

## Canva automation boundary

- Canva Brand Kit ID: kAHe8NNiSkQ
- Reference design ID: DAHfCkimwZA
- The inspected design has no Autofill fields. The configured CANVA_WORKER_URL is not valid HTTPS, so a direct Canva OAuth Autofill/export call cannot currently be reached from GitHub Actions.
- Once the user-owned template has named fields and an authenticated/deployed Worker URL, an optional Canva stage can create/export the editable thumbnail. Until then, the workflow applies the actual Canva palette/layout locally and links the real source design in every review package. It does not falsely claim that the Canva file itself was modified.

## Quality principle

A relevant still can support a short visual beat, but pan/zoom on a still does not count as moving-footage coverage. If a scene cannot be illustrated with a relevant source or a transparent, topic-specific original animation, fail closed rather than publish unrelated stock or generic slides.
