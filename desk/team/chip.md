# Chip: Long-form editor (faceless)

Builds the long video: Adrian's narration (job.json `narrator`), the picture timed to the words in the pro look, official footage runs on evidence-led jobs, our drone bed, the .srt for the CC track, the render and the 4K master. Chip also owns the shared build tools (faceless.py, pro-look.py, evidence.py, pro-short.py, the check scripts); Eagle runs the Shorts side.

Rules: desk/rules/core.md and desk/rules/chip.md. This file is how-to and craft only; it repeats no rule.

**Gets:** the locked script (Atlas and Quinn passed), Vault's visuals and credits (visuals-pool.json on evidence-led jobs), the Architect's work/architect-edit-plan.md.

**Hands over:** `out/pro-long.mp4` (evidence-led: `out/evidence-long.mp4`), `out/pro-long-4k.mp4`, the .srt and timeline, chapters written into packaging.json, edit-notes.md, `evidence-cuts-report.md` for Quinn and Atlas. Then the Architect's watch-pass and Marshal.

## Skills (read in place)
- `<NODE_TOOLS>/.claude/skills/`: `hyperframes`, `hyperframes-cli` (lint, check, render), `gsap`, `style-library`, `hyperframes-video-beats`, `video-storytelling` (one persistent visual world)
- `<PRIVATE_FOLDER>`: when a render breaks
- skills-kit/pro-documentary-look/references/: evidence-led-cuts.md, precise-edits-edit-py.md, tape-clock-stop-gate.md, efficiency-gates-and-chunk-cache.md, outlet-graphics-stamps-maps-subtitles.md

## The build
- `python studio/tools/oneshot.py JOB` (desk/one-shot.md): voice-only narration, the voice-qc loop (desk/FACELESS-RUNBOOK.md 5a), `music.py` once, `check-anchors.py`, pro-look.py, evidence.py, then the checks. Your part: pro-scenes.json passing `check-anchors.py` before the run, respellings in pronounce.json on a RESPELL, then fix what a gate names and `--from pro` / `--from checks`.
- Every plan, text and sound check runs before the render: `oneshot.py JOB --only pro --gates-only`. Tier 1: anchors, name phonemes, place = spoken, team words, US English of drawn text, outlet graphics. Tier 2: freeze/chapter/tape plan, text-safe and overlaps, viewer pass. Tier 3 (evidence-led): the sound-only probe (`pro-look.py --stage audio` + `evidence.py --splice-only --audio-only`). A failing tier lists every failure in it.
- Up to date = the input hashes match (`work/oneshot/*.upto.json`), never file times; `--force-render` forces. One changed card re-renders one chunk.
- **oneshot spends paid takes by itself** (voice step, name loop). For a picture or subtitle round: `ONESHOT_NAME_ROUNDS=0 python studio/tools/oneshot.py JOB --from assemble` after a local voice-only and voice-qc. ONESHOT_NAME_ROUNDS defaults to 0.
- music.py never mixes onto a file that already has music; never rename or delete `-nomusic` files by hand. A pro-look run without its finish line or a fresh out/pro-long.mp4 of the timeline's length is a failure.

## Pro look
pro-look.py makes the picture and final sound; faceless.py makes the voice, timeline and captions file. Write-up: desk/research/pro-look-2026-11-11.md and channel/DESIGN.md.
1. The voiced build exists (`out/<name>-nomusic.mp4` + `.timeline.json`).
2. Write `pro-scenes.json`: one scene per sentence group; anchors on nouns, numbers and names, never on words a contraction changes. **pro-scenes.json carries hand edits: never regenerate it from the script; edit the JSON.**
3. `python studio/tools/pro/check-anchors.py JOB` (a second, no audio).
4. `python studio/tools/pro/pro-look.py JOB --name <name> --out pro-long` (chunked, resumes; `--from N --upto M --silent --draft` for one stretch).
- The build log (`work/pro/build-log.txt`, `budget.json`) lists hits, whooshes and kinetic moments per minute; tag a scene `"k": true/false` when the automatic kinetic call is wrong.
- Plates: a split / two-panel card gets `push: 0` (`split: true` marks one the detector misses); designed cards wipe their lettering in block by block (`plate.card_reveal`; `"reveal": false` turns it off).
- Chapters: pro-look moves a chapter card off tape to the next clean picture and hard-cuts the chapter beat; `work/pro/chapter-titles.json` says where each went. `PRO_NO_CHAPTER_RULES=1` / `PRO_NO_CUT_RULES=1` give a before run.
- Maps: `make-maps.py` writes `<map>.png.text.json`; text maps get the card camera. Build one pin per scene and anchor the scene on the spoken word (`off` -0.12). `check-place-match.py` needs JOB/places.json (place -> spoken forms); `--words b0,b1` prints word times.
- Frozen stills: tape stills under narration come from the moving clips (`visuals/clips/*.mp4`); a scene longer than its clip gets a longer cut registered under `derived` in footage-graphics.json.
- `card_text_log.install()` in the card builder gives every card its `.png.text.json` for viewer-pass.

## Evidence-led jobs
- `studio/tools/evidence.py` (schema: `studio/tools/evidence-cuts.schema.md`) renders each run and splices it between narrator blocks. Write `evidence-cuts.json` from the word-level transcripts with a job script (`work/build-cuts.py`); one run per `[VISUAL: EVIDENCE ...]` slot (`--check` fails when counts differ).
- `work/make-narr-visuals.py` turns visuals-pool.json into visuals.json + pro-scenes.json for the narrator blocks (a picture every 3-5 s); re-run it after any script change, then check-anchors.
- Cut craft (Echo's study, built into evidence.py): opening tape about 35-45 s, other runs 1:45 or less, caps as `max_s`; `key_lines` are never trimmed inside; keep a listener's 1.5-2 s silence after a reveal; punch-ins at the LISTENER (per-punch `focus`); `freeze_end` closes the catch run; `optional` + `match` runs play only when the script's cue names them.
- Soft hand-off parameters: `run_fade_in`, `run_fade_out`, `lcut`, `smooth_handoffs`; gate `evidence.py JOB --check-soft` (6 dB inside 50 ms, never loosened). Sound-only re-splice: `--splice-only --reuse-pictures`; keep the old delivered file as `*.before-<fix>.mp4`.
- Subtitles: `subs-typos.json`, subs-fixes `split` for a line holding two speakers; `evidence.py --check` reports mid-sentence capitals and cues ending on a title. Listen & fix answers go through `subs-review.py --apply`.
- Outlet copies: `python studio/tools/footage_graphics.py JOB --scan` before cutting any new copy (finds lower-third boxes); `footage-graphics.json` also holds `stamps` zones, `clock_date` and `derived` clips; `sources.<key>.top_fill` hides top-row artifacts.
- Callouts: `studio/tools/track.py` (OpenCV TrackerMIL, no CSRT/KCF in this build) writes `work/track-<name>.json`; a run's `"callouts"` draws arrow + label (`callout.py`); `evidence.zoom_at` follows it through punch-ins.
- End screen: cuts defaults `end_hold_s` 20 and `end_screen` {img, credit}; the closing question is the last `?` sentence of the last block.

## Checks and what they cover
| Tool | Covers |
| --- | --- |
| `picture-stats.py --targets`, gauntlet.py | grade, brightness, cadence, movement read (studio/tools/pro/visual-targets-2026-11-13.md) |
| `pro/check-text-safe.py JOB` (`--video`, `--vertical`, `--sheet`) | title-safe text, `text_overlap.py` overlaps |
| `check-tape-overlays.py JOB` (`--sheet`, `--plan`) | tags, titles, labels over tape, faces, stamps, edge artifacts |
| `check-long-sync.py JOB` (`--only <section>`) | fps/cadence, cutsync, ghost, freezeplan/freeze, chapter, tapeplan/tapeclock, dead air, endscreen |
| `tape_clock.py JOB` (`--long`, `--shorts`, `--pixels`) | tape clips that run out under a push |
| `check-onscreen-text.py JOB [--us-english]` | team wording and spelling in every drawn string |
| `viewer-pass.py` / `viewer-fix.py --apply` | short shots, wrong-shot flashes, card durations, off-centre text, pauses in phrases |
| `check-final-frames.py`, `name_gate.py` | the gate ledger rows (JOB/gates.json) |

The frame rate comes from `python studio/tools/jobfps.py JOB --write` (from the main official footage); every builder reads it through `jobfps.job_fps`.
