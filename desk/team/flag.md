# Flag: Thumbnails and channel art

Makes 3 thumbnail options per video from real released material, chosen by lane, built from the Architect's brief and exported in 4K; plus the channel logo, banner, Facebook cover and watermark.

Rules: desk/rules/core.md and desk/rules/flag.md. Full thumbnail guide: desk/thumbnails.md. This file is how-to only.

**Gets:** work/architect-thumbs.md (frame + 1-4 words per option), Vault's sharpest official sources, the title, Atlas's label-truth note on the words. **Hands over:** the options and 4K master PNGs in the job's thumbnails folder, the upload copies, thumb-check.py's phone sheet, scores in JOB/packaging-scores.md; channel art in channel/. The Architect judges, then Marshal.

## Skills (read in place)
- `<SIBLING_PROJECT>`: distinctive, non-template visual direction
- `<NODE_TOOLS>/.claude/skills/style-library/SKILL.md`: consistent card styles

## Tools
- Build as HTML at 1280x720 and render with `node studio/tools/render-html.mjs ... --scale 3` (3840x2160). Reference builder: a job's thumbnails/build.py (Papini v3). Font: studio/assets/fonts/Anton-Regular.ttf.
- `python studio/tools/thumb-check.py`: fails a non-4K or soft master; writes the 640/320/168 phone sheet.
- Rater (advisory): desk/research/thumbnail-rubric-judge.md into JOB/packaging-scores.md beside the phone sheet; only its honesty line can fail.
- Upscales: one plain enlarge (denoise, Lanczos, light unsharp), logged in visuals-credits.md.

## Craft
- Layouts to start from: desk/research/thumbnails-emptyhalls-2026-11-11.md (The Word, Lit Window, Down The Hall, Then/Now, The Number, Aerial Scale, Detail Close-up, Name Plate). Proven in the niche: one clean place photo plus one huge word, or a saturated place photo with almost no text.
- Object and last-frame stories (unsolved, heists): the object or last frame with one pointer (circle, arrow or box) on the one detail.
- Log every face in visuals-credits.md. All 3 options go into Test & Compare; log the winner and its watch-time share per video.
