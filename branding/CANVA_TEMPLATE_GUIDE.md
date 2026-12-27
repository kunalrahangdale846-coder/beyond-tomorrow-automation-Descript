# Beyond Tomorrow — Canva hybrid template guide

## Brand direction
Use the canonical palette and rules in [brand_kit.json](./brand_kit.json). The channel should feel like a premium science documentary: midnight navy, electric blue, ice cyan and restrained cosmic violet, with white typography and topic-first imagery.

## Canva designs to create
1. **Shorts master template** — 1080 × 1920. Keep the centre and lower-third safe for the actual footage and timed captions. Include only a small wordmark, subtle cyan/violet linework and a brief opening/end card. Do not put a persistent opaque panel over the footage.
2. **Thumbnail master** — 1280 × 720. Use one strong, relevant frame or image, a curiosity-led headline of 3–7 words where possible, and a small Beyond Tomorrow signature. Keep the face/object/astronomical subject unobstructed.
3. **Channel identity kit** — wordmark, compact icon, palette and headline/body font pairing. Avoid complex logo details that disappear on a phone.

## Hybrid production workflow
- GitHub Actions remains responsible for research, script, source-led footage selection, narration, timed subtitles, cinematic Remotion render, technical QA, thumbnail generation and credits.
- Canva is the editable design workspace for the reusable brand templates and optional premium finishing graphics.
- Export only approved finished design elements (for example, transparent PNG/SVG logo lockup or a thumbnail treatment) into branding/canva/ and commit them through a reviewed pull request. Keep source and licence information with every imported asset.
- The production renderer must continue to work if Canva is unavailable. Do not make daily video generation depend on an interactive Canva login or browser session.
- Do not put Canva passwords, OAuth tokens or personal access tokens in repository files. A future direct Canva API integration requires a separate OAuth/API capability review; Pro Lite does not include Canva Autofill, so do not design around Autofill.

## Manual Canva setup
In Canva, create a Brand Kit named **Beyond Tomorrow** using the palette in brand_kit.json. Create the two reusable templates above. Keep the editable originals in the user's Canva account; only export the approved reusable assets needed by GitHub.
