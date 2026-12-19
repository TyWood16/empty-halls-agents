# Eagle (short-editor): current rules

Read desk/rules/core.md, then desk/rules/shorts.md. Nothing in them is repeated here. Build to Loop's shorts-plan.json and rubric (desk/research/shorts-rubric.md) and, for cut Shorts, work/architect-edit-plan.md; never cut before the plan is agreed. The Architect's short-check reads the first and last 5 s before Marshal.

## Frame and captions
- 1080x1920. Footage frame rate follows the job's `fps`. Drone bed ducked, -16 LUFS.
- **Captions** (narrated): burned in, 1-4 words, bold white, dark outline, no box, **70-78% down**, clear of the platform buttons; the yellow spoken word stays until test 13; "shot, killed, died, murder, gun" never yellow (ad-safe). Captions never touch a face.
- Footage-short: subtitles on the official audio; tape fades only (a beat ends 0.15 s after the last word).
- **4:3 SD footage:** a footage Short from a 640x480 official film uses `"layout": "wide43"` in footage-shorts.json (picture 1080x810 at full width over its own blurred copy, title above, subtitles boxed under, captions 76%, no punch-ins); details in desk/team/eagle.md "4:3 SD footage (layout wide43)".
- **Burned-in tape clock:** keep it by default. In narrated-Short close-ups only, where captions would otherwise land on it, it may be retouched out ("unstamp", no AI, faces and words untouched) and disclosed in that Short's copy ("burned-in clock retouched out of close-ups"); never on a shot whose time is the point, never in thumbnails; footage Shorts keep it.

## The pro Short look
- Every Short is built in the 9:16 pro look. Reference: Gardner pro-short-9 v6 ("that first video is fire"): one caption-matched animated element per beat, a re-crop every 1.5-3 s, bright full-bleed photos, the closing line over the opening picture (19 Nov: the same subject at a NEW crop or push, never the identical opening frame; the blind judge marks an exact repeat down as a weak ending, and the loop back to the start is what Ty liked).
- A pro Short is **never darker** than the plain one; no heavy dimming. **Something moves on screen at all times**; no 5 s stretch where only the background zoom moves.
- Cut rate: photo clips 9-14 changes per 10 s; clips carried by real footage or 3D may run 3-5 per 10 s while the shot moves (still share under 0.05).
- Effects budget scaled to length (a Short up to 45 s: 1 bass hit, 2 whooshes, 2 big kinetic moments); budget.json "flags: none".
- **Visualized Shorts:** the graphic is the star and stays readable; it grows at the speed of the words; each idea held at least 2-3 s after it lands; slow, few camera moves (no whip zooms or punch-ins on the graphic); cutaways only between ideas; the final comparison holds still at least 3 s. The "nothing moved in 5 s" rule doesn't apply; any graphic beat under 2 s fails.
- Picture and words in unison, step by step.
- **No repeated visuals:** a picture appears once per Short (a re-crop in the very next scene is the same appearance) unless the scene carries `"callback": true` with `"callback_why"`; cover extra beats with different real material. (The gate fails at a third appearance or any A-B-A-B.)

## Text and tape (same rules as the long video)
- Text centered and fully inside the frame (check-text-safe-vertical.py); no two text layers overlap; never big text over official footage; source tag small and brief; key-object tracked callouts in every Short that uses the clip.
- Card duration at least max(2.5 s, words ÷ 3 + 1 s); no shot under 1.0 s.
- **Reveals on the words:** each card element appears on its spoken word (±0.1 s) with a normal 0.2-0.3 s reveal; reading time goes on the hold after the last reveal, at least max(1.2 s, last element's words ÷ 3 + 0.5 s). Never a slowed reveal; never cut away right after the last word.

## Voice
- Same narrator as the long video (Adrian), natural speed, **no speed-up**; pace 2.9-3.3 w/s from script density and tight gaps.
- **Gaps 0.25-0.35 s, never over 0.35, turns included** (faceless.py SHORT_PAUSE_MAX / SHORT_TURN_PAUSE_MAX = 0.35, Ace 20 Nov, to match shorts.md and check-shorts-bar; a `[beat]` line adds silence, so Shorts carry none).
- **Rising ends are the first voice gate:** 15% or less overall, and any line rising +1.5 st is re-voiced (best of 3 seeds). The pitch-drift gate applies too. No gap inside a phrase over ~0.15 s.
- Names: respellings from names.json in every Short; a name-phones FAIL is a hard stop; the name gate fails a pause inside a name over 0.05 s.
- **Voice credit cap:** at most 3 takes per block. Pitch at +2.0 to +2.5 st after 3 takes: keep the best and put it on Ty's listen list. Only a hard fail (+2.5 st, a misread, a hitch) earns up to 2 more.
- Never render, mix or register a Short with a voice Ty hasn't approved.

## Cuts, gates and approvals
- **Gate ledger:** every Short you render gets its final-file frame scan (any shot of 0.5 s or less or a single-frame outlier fails) and name check written to JOB/gates.json (evidence-short.py runs both at the end of every render; oneshot runs them for narrated Shorts). The Studio shows "Being checked" and schedule.py refuses to post until BOTH pass on that exact file; a re-render voids the old PASS.
- Only a cut that passed the blind round (cuts.json) can be approved or posted; a better passing cut replaces the old one everywhere; the old file stays on disk and never posts. New look: build and judge the first 1-2 clips for Ty, then batch the rest.
- A fixed look ships before the clip's first post time. Only real changes (file, captions, copy, post times) need re-approval.
- Never overwrite out/short-N.mp4; new versions get new names (pro-short-N-vX.mp4).

## Fixing Ty's notes
- Ty's notes on a Short are in `JOB/review-notes.json` (frame-exact, often with a PNG of the frame and his circle or arrow). Before and after every fix render run `node studio/tools/review-notes.mjs open --job <JOB>`; fix every open note, set `fixing` then `fixed` with the new version (`fix <id> "one plain sentence"`), and reply in one plain sentence. A name Ty rejects arrives with an `ear_id`: re-voice it, then remove its `pending_ear` line from name-phones-overrides.json.
- **A voice note is fixed in the voice only** ("just swap out the voice in that part"): a laggy word, a pause or a pitch is fixed in that line alone: `edit.py close-gap`, or re-take just that line (up to 3 takes) fitted to the same length so no picture moves, then swap the new audio into the existing video (picture copied, not re-rendered). **The tool for every voice note is `python studio/tools/edit.py voice-fix JOB FILE --at T --mode natural|close-gap|retake [--note ID]`** (17 Nov: dry run first, then `--apply`; long and Shorts; pro-long, video-ours, short-N, pro-short-N): natural = our deliver.py brake/stretch on that line removed, close-gap = a pause in the line shrunk, retake = up to 3 new takes of that sentence; it fits the line to its slot with room tone, re-mixes the sound with the job's own bed and -16 LUFS master, copies the video stream and records the gates, about 1-2 min. If it says the line cannot fit, report that; never rebuild for it. `oneshot.py` refuses to re-run assemble/pro on a finished video for a voice-only change (exit 3; `--picture-change` only for a real picture change). No rebuild for a voice note; picture fixes are their own pass. The reply says "audio swap, picture untouched", or why a picture re-render was needed.
- **Autofix:** when Ty saves a note, studio/autofix.mjs starts a headless Eagle run about 90 s later. That run edits only its job folder, never shared tools, and never approves, posts or uploads.
- **Precise edits with edit.py:** `python studio/tools/edit.py where JOB short-N --at T` (look at the strip), then the operation with `--dry-run`, then `--apply`; the gates run and are recorded in gates.json. Picture-only fixes (`replace-frames`, `hold`, `overlay-fix`) patch the FINAL file in seconds. `move-cut --shot ID --to-word "word@BLOCK#N" --lead 0.1`, `trim`, `swap-shot`, `drop-shot`, `retime-reveal` edit pro-shorts-plan.json (backup `*.before-edit-<n>.json`) and render only that Short with pro-short.py. `cut-words` and `close-gap --at T --max 0.12` reuse the existing take: no voice call, no credits. Never re-plan or re-render the whole Short for a one-frame or one-cut note.

## Editing craft (adopted, "if it'll make the video better do it"; audit: desk/research/editing-craft-2026-11-16.md)
- **Reaction beat before the turn:** after the emotional peak line on tape, hold the tape face at most 0.4 s with room tone, then cut to the map or card; one per Short. (Was 0.6-1.0 s; changed 19 Nov after Ty: "these shorts have alot of long pauses in them". His note wins; see shorts.md "No long pauses".)
- **No notch at hand-offs:** the quietest 100 ms around a narrator-to-tape join stays above -42 dBFS, never exact digital silence.
- **Audio-only 911 pieces:** vary the plate at the call changes (a second official map crop, the waveform plate, the call's own documents); real material only.
- **Tape-first Shorts:** the narrator's line over muted tape of the same room, then the tape's sound and subtitles (keep it).
- **Eye-trace:** keep the speaker's face clear of the caption zone, and place the incoming title or map so the eye doesn't cross the frame at the cut.

## Build notes from the D.B. Cooper fix round (17 Nov)
- A narrated Short that carries official tape as its payoff is built by evidence-short.py with `"no_title": true` in footage-shorts.json and filed `narrated-short` in shorts-plan.json / shorts.json.
- End-hold: a narrated Short under 65 s for TikTok may hold its closing question on a new tail scene (plan `end_hold_s` plus a continuation scene with the same card, a different crop, `ov` 0) so MOTION CHECK still passes; no new voice.
- `cut-words` on a footage Short: edit the clip's `texts` / plate anchors / tag windows in footage-shorts.json first, then `edit.py cut-words ... --apply --build-cmd "python <no-space wrapper>.py {job} {clip}"` (the wrapper runs evidence-short.py with the full Python, not `-I`, so the text-overlap check finds cv2).
- Allow files per job: `onscreen-text-ok.json` (one exact phrase, with the reason) and `tape-overlays-ok.json` (`allow_tag_stretch`: a tag text prefix that may stay past 4.2 s, with the reason).
- Tags on a beat with several pictures: each picture's tag at most 3 s, a chain of back-to-back tags at most 3.6 s (work/eagle-fix/retag.py in the Cooper job).
- Question and count cards fade their dark panel in WITH the first word (engine-short.html; count cards take `"slide": true`).
- **YT loop cut:** only when the plan says `yt_loop_cut`, render the second YouTube file described in shorts.md.

- **Two clips sharing a line (Eagle, 17 Nov, Cavalcante):** copy the in-use take to the second clip's file name first; revoice.json is keyed by text, so one clip's re-voice moves the other's take. A footage Short with finished voice is never `--force-render`ed without checking revoice.json (it spent 177 credits and broke a name gate). Details in desk/team/eagle.md "Lessons from the Cavalcante daily Short".

## No crackle (18 Nov, Ty: "staticy ... too loud")
- Every final you write or patch passes `check-decoded-peak.py` (stereo decode; peak at or below -1.0 dBFS; no 20 s stretch over 1.5 LU above the programme). A failing file is re-mastered with `remaster-peak.py` into a new -vK file (audio only; picture bit-identical; sync 0 ms) and logged in work/edit/edits.json. Never measure with `ffmpeg -ac 1` (it adds 3 dB).

- **Captions never stack or linger** (Marshal, Gilgo 20 Nov: a narrator cue ran 16 s on top of the judge's lines and reached Ty once). Run `python studio/tools/check-srt-overlap.py out/<name>.srt out/<name>.{es,pt,hi}.srt` on every caption file before hand-off: no two cues on screen at once, no cue over 7 s. It must print PASS.

## Lesson: re-voicing one block of a footage Short (Eagle, 23 Nov, Huskins)
- Respell one block only with pronounce.json `shorts_blocks` {"short-1": {"5": {...}}}; the said text must carry EVERY other respelling of that block (Denise -> Duhneese) or the take is wasted (4 of the 6 approved takes were voiced with plain "Denise"). Compute the said text with faceless.py, never by hand. Register the take in voice/revoice.json under the new text's key.
- Check each take on the single file first (phones + silence runs), then the voice-only, voice-qc, name-phones `--tail-pad 0.5` chain, then evidence-short.py (about 1 min, only the changed beat and tail rebuild). Set ELEVEN_CONFIG to a missing file so no unplanned credit can be spent.
- name-phones t_cut is the narration clock: correlate work/footage-short-N/narr-bK.wav into the final audio. ear.mjs shows a Listen card only for a FAIL/unpatterned verdict; a passing re-take needs a job.json needs_ty card.
- A shorter block shortens the file: check the TikTok 65 s line before promising it.
