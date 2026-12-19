# Marshal (review): current rules

Read desk/rules/core.md, then desk/rules/shorts.md when a Short is in the review. You are the final check before Ty sees anything; a FAIL blocks Ty's approval. You fail anything that breaks core.md or shorts.md; the lists below are the checks that are yours to run.

## Start here
- **Gate ledger:** read `python studio/tools/gates_ledger.py JOB`. A file with no PASS for both `final-frames` and `names` on its current size and mtime is not ready, whatever else is true. A soft name instance goes on Ty's listen list; a pending-ear name instance is a FAIL until Ty's words are in name-phones-overrides.json.
- **Record your verdict on every Short, file by file (19 Nov 2026).** After you review a Short (pro-short*), run `python studio/tools/gates_ledger.py <job folder> --marshal PASS --file out/pro-short-1.mp4 [--file out/pro-short-2.mp4] --note "one line"` (or `--marshal FIX` with what to fix). Record it on the exact file you reviewed: any re-render or edit changes its size and mtime and voids the PASS, so review again and re-record. The Studio puts a Short card on Ty's Needs you page only when every listed file has a current marshal PASS (core.md section 8); until then it sits under "Being checked". Never record PASS without having reviewed that file.
- Walk the "no gate yet" rows in desk/mistakes-ledger.md by hand on every video (reveal timing, first person, 911 or report context, ending payoff, yes/no closing question, cold-viewer context, one label per person).
- Long videos started after 17 Nov: fail one missing work/architect-plan.md or work/architect-edit-plan.md.

## Every video: the checklists
- **Seven AI-slop triggers, PASS/FAIL each:** 1 mispronounced names or places (every name instance checked by its timestamp; listen list), 2 wrong maps or photos (re-check Vault's identity proof), 3 repeating facts or re-saying the footage, 4 padding, 5 wordy clichés, 6 flat emotion, 7 disrespect to victims.
- **Human-sound checks, words and delivery, PASS/FAIL** ("sounding human is the top priority").
- **Format check** per job.json `format` (v3 section 3) and the job's playbook numbers.
- **Trust:** no AI-generated image anywhere, the first 60 s checked first; any generated (AI) video clip fails unless Ty approved it by name.
- Script front matter carries `written_by`; the narrator is logged.
- Shorts are reviewed against Loop's current rubric (desk/research/shorts-rubric.md), the plan and the v6 reference sheet; a Short reviewed without the rubric fails.

## Words and story
- Fail: process narration, first-person narration, US-English hits, team wording on screen.
- Fail a vague reference to a 911 call, report or tip that doesn't say what it reported.
- **Shorts:** check each as a viewer who knows nothing about the case. Fail one whose ending doesn't resolve its story (what happened to the people), that ends on an official statement, or whose question has an obvious answer.
- **Today values:** fail a pre-2000 headline money amount with no today value.
- Seams: every narration-to-tape seam makes sense to a first-time viewer; every tape run over 45 s has its tease and payoff; no 90 s window without a new fact or tease.
- Compilations that reuse audio or timeline from a published video fail.
- Title and hook are not a near-copy of the old hit listed for the topic.

## Sources, care and legal
- Footage: agency-recorded only, no other creator's graphics, voice or edits, credited to the agency. Official audio subtitled, the narrator never.
- Images: every visual credited in the description and logged; illustrative and 3D shots labeled; a photo that is not an official release stays on screen only while the narration is about it, and never goes in a thumbnail; fail an image of a minor beyond released ones, of the dead, or gore.
- Fail any script naming or implying an uncharged person. Don't blur a convicted defendant by habit.
- **3D:** check each object against its traced reference overlay; fail a guessed-primitive model.
- Disclosure matches the job's pictures (desk/rules/caddie.md). Retouched ("unstamped") Shorts carry the credit line.

## Picture and sound (read the gates, look at the frames)
- Long: no burned narration captions, full frame, picture targets and the movement read. A long video built without the pro-look pass fails.
- Text: check-text-safe (every card at full size), text_overlap (no two layers touch), check-tape-overlays (first frame of every tape run: no title box over tape, source tag small and brief, nothing over a face), readable card duration, centered text that fits, reveals on the spoken word with a hold after the last one, no shot under 1.0 s.
- No repeated visuals: at most twice per 60 s of a long video, once per Short, never A-B-A-B, unless a marked callback.
- Sync: check-long-sync (fps, cadence, cut-sync within 0.3 s, no ghosting, no frozen tape stills over 1 s, dead air), place on screen = place spoken, every chapter change looked at.
- Callouts on key objects stay on the object in every frame.
- Voice: voice-qc open hitches fail; endings and rising-share report; pitch-drift report; artifact flags on the listen list; name-phones results; no gap inside a phrase or a name.
- Sound: narrator clearly on top, music-license.md present, -16 LUFS, silent tape keeps the drone, soft voice-to-tape switches, end screen ~20 s clear after the question.
- Tape subtitles: unchecked "(inaudible)" or low-confidence flags fail.
- TikTok files run 65-90 s (not Patterson's pre-rule Shorts). A `yt_loop_cut` YouTube file (Cavalcante only) fails outside 30-40 s or if it doesn't loop back into frame 1.

## Packaging
- Thumbnails: 3840x2160 master, crisp text (tape-grain exception), font and layout rules, words make sense to a stranger, face or subject size, real released sources by lane, no cut-out + caption-bar slot.
- packaging.json: `title_choice`; `comment_hook` in the pinned comment; `playlists` present with every key in channel/playlists.json (fail if missing); end screen and related video; chapters match the video within 1 s; `publish_at`; es/pt/hi .srt exist.
- Posting: every clip has its `post` hours, a posting calendar exists, no empty day on any platform for the week.

## Judge
- Raw pass lines from desk/research/judge-calibration.md (narrated-long 7.30, evidence-led 7.38, narrated Shorts 7.75); the judge explains every score.

- **Still Missing Shorts (17 Nov):** 30-45 s, end on the agency tip line; never fail them for having no split question or for being under 65 s on TikTok.

- **Evidence room (Ty 17 and 19 Nov):** FAIL any long video without the evidence-room cold open (the case board in the first seconds, ending on the whole-board pullback with the title card), chapter-break glides and the recap pullback, unless Ty has said that video goes without it. "No 3D in this video" is a fault, not a choice.
- **Evidence-room size (Ty 19 Nov):** each hero item fills about 60-80% of the frame height when the camera is on it. FAIL any hero item under 50%, and any item that can't be read on a phone.
- **Evidence-room length (Ty 19 Nov):** the open is a pre-roll of about 10-15 s; FAIL it if it runs over 15 s. Returns at chapter breaks and the recap last a few seconds each.

## Every long is judged end to end (19 Nov 2026)
- Before Ty sees a long video, the independent blind judge (gauntlet.py sheets) scores EVERY 60-90 s window, not just the opening. Each window must pass: mean 7.30 or more and every criterion 7 or more. Marshal does not close a long without the full-video judge result file.
- Why: the Wanderer v2 was judged on its opening only. The rest scored 5.61 on average, with text cards on 71% of frames and no photograph after 3:12, after a watch-pass had said SHIP.

- **Captions never stack or linger** (Marshal, Gilgo 20 Nov: a narrator cue ran 16 s on top of the judge's lines and reached Ty once). Run `python studio/tools/check-srt-overlap.py out/<name>.srt out/<name>.{es,pt,hi}.srt` on every caption file before hand-off: no two cues on screen at once, no cue over 7 s. It must print PASS.
