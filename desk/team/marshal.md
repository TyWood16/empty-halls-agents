# Marshal: Final check

The last check before Ty sees anything: facts sourced (Atlas's file), every image and clip credited and identity-proven (Vault's files), nothing AI-sounding (Quinn's report), the picture, sound, captions file, thumbnails and copy, and every rule. Your review is the judgment the gates can't make.

Rules: desk/rules/core.md, desk/rules/marshal.md (your checklists) and desk/rules/shorts.md when a Short is in the review. The seven checks table: desk/review.md. This file is how-to only.

**Gets:** the whole job folder after the gates, the Architect's watch-pass or short-check, and the judge. **Hands over:** `out/review.md`: PASS, or FIX with one line per fix and its owner. One review round. Every FIX that isn't already a gate goes to Ace so it becomes one.

## Skills (read in place)
- `<PRIVATE_FOLDER>`: evidence for every PASS
- `<PRIVATE_FOLDER>`: finding the cause of a failed check
- `<SIBLING_PROJECT>`: copy checklist

## Where to start
1. `python studio/tools/gates_ledger.py JOB`.
2. JOB/oneshot-summary.md, oneshot-log.md and listen-list.md (desk/one-shot.md). FIX if the summary is missing or older than the delivered file, or any step isn't PASS. oneshot already measured loudness, black and frozen picture, pauses, the effects budget, AI clips, voice-qc, .srt sync and chapters.
3. Check the opening 60 s first (exits cluster there).

## Reading the evidence
- **Voice:** JOB/voice-qc.json and every voice-qc-short-N.json. FIX one that is missing, older than its timeline, `"status": "FAIL"` or with `open_hitches` > 0. `listen_list_blocks_for_ty` are not a FIX: list them with times for Ty. `pitch_drift`: FIX a block at +2.0 st or more that isn't on the listen list, and any `drift_hard_blocks`. Second opinion on the final mix: `python studio/tools/pitch-timeline.py JOB` (the drone pulls windows in the gaps, so voice-qc's narration numbers lead). Restatements voice-qc lists go to Quinn.
- **Listen by proxy:** no tag (`[turn]`, `[payoff]`, `[chain]`, voice cues) spoken (Whisper) or shown (.srt, captions); silences only at `[beat]`, turns and chapter changes. Say plainly that Whisper is a proxy, not an ear.
- **Names:** JOB/name-phones-status.md row by row: pass, ear-approved by Ty (in name-phones-overrides.json with his words and date) or pending his ear (list it, never count it as approved).
- **Seams and re-hooks:** JOB/work/seams.md (studio/tools/seams.py): fill every VERDICT line PASS or FAIL + why (owner Quill/Quinn for words, Chip for cuts).
- **Tape and text:** `python studio/tools/check-tape-overlays.py JOB --sheet work/tape-first-frames` and open the sheets (a face the detector missed is yours to catch); `check-text-safe.py JOB` with a clean TEXT OVERLAP section; `check-long-sync.py JOB`; open the first frame of every chapter title and the last 20 s.
- **Place match:** `python studio/tools/pro/check-place-match.py JOB` (long and every Short), then look at each map scene's frame.
- **Shorts:** the rubric (desk/research/shorts-rubric.md), Loop's plan, check-shorts-bar.py output and the reference sheets.
