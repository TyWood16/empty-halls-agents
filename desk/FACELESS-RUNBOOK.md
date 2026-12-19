# FACELESS RUNBOOK: one topic to a finished The Empty Halls video

Written 11 Nov 2026 for Sonnet to follow exactly. desk/notes.md wins over this file; desk/team/<member>.md says who does what. JOB = <STUDIO_ROOT>\jobs\<id> (never in OneDrive). TEAM = the team folder (working directory). ID = the idea id from desk/ideas/ideas.json.

## 0. One shot (12 Nov 2026, Ty: "Ideally we wanna be able to just one-shot videos once we get the style we want down")
The mechanical part of steps 3, 5, 5a, 6 and the measurable part of 8 is ONE command now: **`python studio/tools/oneshot.py JOB`** (desk/one-shot.md has the flow and the table of every Ty note and where it is checked).
- Quinn's gate before any voicing: `python studio/tools/oneshot.py JOB --only text` until it says PASS.
- Then Ace runs `python studio/tools/oneshot.py JOB` (voice -> voice-qc loop -> music once -> pro look -> checks -> Shorts -> summary). It stops loudly on any failed gate, says what to fix and who fixes it; fix, then `--from <step>`.
- Never run faceless.py, music.py, short-music.py, pro-look.py or pro-short.py by hand for a delivery build; the commands below explain what oneshot runs. A locked job (approved, posted, or going live within 24 h) needs `--force` and Ty's say-so.
- `--dry-run` first when in doubt: it shows the plan, the lock, what is running and the text gates, and writes nothing in the job.

## Budget (hard)
- Image reads (Read on a picture), whole job: about 40. Web searches: Quill 12, Atlas 15, Vault 25. One review round.
- Narration is generated per paragraph and cached (JOB\voice). Re-running the build only re-voices paragraphs whose text changed.

## 1. Script (Quill) -> content/scripts/<ID>.md
Format and rules: the prompt Quill got for Forest Haven (narration under "# Narration", "## Chapter", "[VISUAL: ...]" cues, "# Sources", "# Shorts" with "## Short N: hook"). Length follows the material (no padding). Unconfirmed facts marked [VERIFY: ...]. **Playbook v2 (13 Nov 2026):** `playbook: v2` in the front matter, and the writing rules in desk/research/storytelling-playbook.md section 2 (sentence median 13-16, none over 30, 12-20% short one at a time, `[turn]` / `[payoff]` / `[chain]` markers, promise by 0:45 paid at 55-75%, the long ending order ending on ONE question built from the record with both sides attributed; Shorts line 1 14-20 words, endings per Loop's A/B).

## 2. Facts (Atlas) -> content/scripts/<ID>.sources.md
Every claim -> source URL -> VERIFIED / CHANGED / CUT. Primary sources first (court opinions, government records, newspapers of the time). Fix or cut lines in the script; remove every [VERIFY] (a [VERIFY] left in the script blocks the build).

## 3. Voice check (Quinn)
desk/team/quinn.md: smallest edits; facts untouched; narration stays a calm documentary voice. Done when `python studio/tools/oneshot.py JOB --only text` says PASS (restatements, runs of 3+ short sentences except one marked `[chain]` per long video, average 12+ / median 16 or under / no sentence over 30 words, banned process / "the record" talk, stock callbacks, AI tells and v2 cliches, `playbook: v2`, a [VISUAL] cue per paragraph, the long video's last line exactly one comment-hook question). Reads: pairs that are not fact + turn, short share outside 12-20%, connectors under 20% / 30%, a Short's line 1 outside 14-20 words (desk/one-shot.md).

## 4. Visuals (Vault) -> JOB\visuals\ + JOB\visuals.json + JOB\visuals-credits.md
- Copy the script to JOB\script.md. Run `python studio/tools/faceless.py JOB --list` to get the numbered paragraphs (blocks) and their cues.
- For each block pick 1-2 shots. Shot types:
  - photo: {"image": "visuals/<file>", "credit": "<short on-screen credit when the license needs it>", "motion": "in|out|left|right|up|down"}
  - card: {"card": "title|chapter|timeline|quote|doc|map", "kicker": "...", "title": "...", "sub": "..."}. Use cards for dates, numbers, court quotes, chapter openers.
  - footage: {"video": "visuals/<file>.mp4", "start": 0, "speed": 0.5-1, "credit": "..."}. Sources: Google Earth Studio fly-overs (credit "Google Earth" + data providers on screen), Pexels/Pixabay mood clips (never presented as the real place), public-domain archive films (NARA, Internet Archive Prelinger). Never other creators' footage.
  - 3D reconstruction (from video #2): Blender fly-throughs built from OpenStreetMap footprints (ODbL, credit "OpenStreetMap contributors") and USGS maps, labeled "3D reconstruction" on screen; RunPod GPU only after telling Ty the card and hourly price (a sibling project's 3D pipeline: <SIBLING_PROJECT> "3D on Ty's PC").
- Sources and licenses: desk/team/vault.md (public domain, CC0, CC BY with credit, US government works, Pexels/Pixabay, Google Earth/Maps with attribution). Download into JOB\visuals with a clear name; log file -> source URL -> license -> credit line in visuals-credits.md (Caddie copies credits into the description).
- Never: other creators' footage or thumbnails, Google Images, news video, NC/ND licenses, AI images presented as real photos.
- Aim (v2 visual targets, studio/tools/pro/visual-targets-2026-11-13.md): 5-12 picture changes a minute, median hold 4-8 s, something moving in every hold, bright real pictures; never the same photo twice in a row; prefer motion "in" for people/buildings, "left"/"right" for wide aerials and maps.

## 5. Build (Chip), run by `oneshot.py JOB` (steps voice, assemble, pro, checks)
- Narrator: Ace logs it in channel/narrators.json "log" (or job.json "narrator"); oneshot uses it, with `--flow` for every Chatterbox voice. Our voice (ours-personality) is the default.
- oneshot runs `faceless.py JOB --narrator <id> --name video-ours --voice-only --flow`, the 5a loop, `music.py JOB --name video-ours --mood drone` exactly once (music.py refuses to mix music onto music and does nothing on a second run), then `pro/check-anchors.py` and `pro/pro-look.py JOB --name video-ours --out pro-long --no-letterbox` (v2: full frame).
- Output: JOB\out\pro-long.mp4 (the delivered video, -16 LUFS, **no burned-in captions**: Ty 13 Nov / v2 C16; the checks step fails a plan that asks for `burn_captions`), out\pro-long.srt (uploaded as the CC track), out\video-ours.timeline.json; packaging.json chapters are recomputed from the timeline by the checks step (Ty 12 Nov, "chapter marks").

### 5a. Voice QC, after the narration and before ANY render (Ty, 12 Nov 2026: "yeah we need to catch stuff like that when going through all the timing of the videos")
Ty heard "one stayed in the Dutch... [lag] ...Room" and a sentence that only restated the one before. `studio/tools/voice-qc.py` finds those without anyone listening to the whole video.
1. Before voicing, Quinn runs `python studio/tools/voice-qc.py JOB --text-only --script JOB\script.md` (and `--vertical short-N` for each Short) and cuts any sentence that only restates the one before it.
2. Voice only: `python studio/tools/faceless.py JOB --narrator <id> --name video-ours --voice-only`.
3. `python studio/tools/voice-qc.py JOB --name video-ours` (Whisper large-v3; add `--device cpu` while another GPU job runs). Exit 0 = PASS. It writes JOB\voice-qc.md + voice-qc.json and prints the blocks to re-voice. It flags:
   - **hitches**: a pause of 0.15 s or more where the script has no punctuation (Whisper gaps plus silence measured in the audio)
   - **misreads**: words heard differently after normalising numbers, contractions and case ("Monet" for "Manet")
   - **dropped and extra words, stutters** ("um", a repeated word)
   - **rising key lines** (v2 C4): hook, `[payoff]`, turn (`[turn]` or a short But/Then/So line) and closing-question lines whose last word rises +1.5 st or more over the rest of the sentence are re-voiced like a hitch; the overall rising share is reported against 15%.
   - other **rising endings** (+5 st) and **restatements**, which go on the listen list only.
   Every misread or stutter is heard a second time on a cut of the spot; if the second pass hears the script, it moves to the listen list.
4. If it says **RESPELL <word>** (the same word misheard the same way 3+ times, e.g. Lorincz heard as "Lawrence"): a new seed will not change a pronunciation. Add a respelling for those blocks to JOB\pronounce.json (captions keep the real spelling) and voice again; or, once Ty says it sounds right, add `"heard_ok": {"Lorincz": ["Lorentz", "Lorenz"]}`.
5. Re-voice the flagged blocks with a new seed, every other block stays cached: `python studio/tools/faceless.py JOB --narrator <id> --name video-ours --voice-only --revoice 13,21 --seed-bump`, then re-check just those blocks: `python studio/tools/voice-qc.py JOB --name video-ours --blocks 13,21`. **Loop up to 3 re-voices per block** (JOB\voice\revoice.json counts them). Then one full `voice-qc.py JOB --name video-ours` run.
6. A block still flagged after 3 re-voices goes on **Ty's listen list** (voice-qc.md says which), with the time to listen at. Nothing else waits for Ty.
7. Only now: pro-look / the picture render. Marshal fails a build without a PASSing voice-qc.json newer than the narration.
Root cause seen on Gardner and Perfect Neighbor (12 Nov 2026): most hitches contain 0.2-0.3 s of exact digital silence inserted by chatterbox-voice.py's sentence-break padding at a wrongly guessed sentence end (voice-qc.md says "silence our tools inserted"). A new seed moves the guess, which is why --revoice fixes them.
- Check: one contact sheet (`python -I studio/tools/sheets.py JOB\out\video.mp4 JOB\out\check --every 20 --cols 8 --rows 5 --width 240`), Read it once: no black frames, labels where needed, cards readable. silencedetect on out/video-nomusic.mp4: no pause over 0.5 s except chapter changes.

## 6. Shorts plan (Loop, with Eagle and Chip), then Shorts (Eagle)
- Loop (agent `tiktok`, desk/team/loop.md) reads the script and writes JOB\shorts-plan.json. It sets 5-8 clips plus 1-2 Visualized, with for each: lengths per platform (TikTok over 60 s when the moment holds), start and stop points, Part 1/2/3 series with cliffhanger endings, the on-screen hook and first line, and the ending type. Eagle answers each clip in the plan (feasible / needs X) before anything is cut; Quill writes the `# Shorts` lines to match.
- oneshot's `shorts` step does all of the below per Short, one at a time (voice-only -> voice-qc loop -> viz-sync -> faceless --vertical -> short-music once -> pro-short when pro-shorts-plan.json has the clip, or `--pro-all-shorts`).
- Render: `python studio/tools/faceless.py JOB --vertical short-N --narrator <id>`, using visuals.json "short-N" keys (Shorts gap profile 0.20-0.30 s is automatic for `--vertical`). Every Short gets word-by-word highlighted captions 66-75% down automatically; the top hook headline (shorts.json `onscreen_hook`/`hook`) is optional (v2 C8, A/B). Endings: flat fact or bookend by default, the comment question only on the clips Loop marks (v2 C1). Lengths: 60-80 s with a turn, 40-55 s single fact (v2 C11). Then `python studio/tools/short-music.py JOB short-1 ... --mood drone`.
- Check: `python studio/tools/check-shorts-bar.py JOB` PASS (hook box optional, question only where planned, caption height 66-75%, footage/3D-led clips with `"carried_by"` get relaxed cut floors); frame 1 of every Short shows the strongest picture already moving; the mid frames show captions; the lengths match Loop's plan. Output JOB\out\short-N.mp4.
- Voice QC per Short (same loop as 5a): `python studio/tools/voice-qc.py JOB --vertical short-N` (uses out/shots-short-N/words.json + narration.wav), re-voice with `faceless.py JOB --vertical short-N --narrator <id> --revoice <blocks> --seed-bump`, up to 3 rounds; writes JOB\voice-qc-short-N.md/.json. Block numbers are the Short's own blocks.

## 7. Thumbnail (Flag), YouTube copy (Caddie), social copy (Birdie)
- Thumbnail: the strongest licensed image + 2-5 words, The Empty Halls look (dark green-black, pale fluorescent light, Cormorant serif, rust accent). 1920x1080 under 2 MB. Readable at 168 px.
- packaging.json: title (from the script's options), description (summary + "Sources:" list from the sources file + "Image credits:" from visuals-credits.md), chapters from video.timeline.json (first 0:00), tags, pinned comment = the video's comment hook; title decided by the team from desk/research/titles-*.md (title_choice + runner-up for Test & Compare).
- shorts.json: TikTok/Instagram/Shorts captions, max 5 hashtags.
- Quinn checks all copy.

## 8. Final check (Marshal), one round
Start from JOB\oneshot-summary.md and JOB\listen-list.md (oneshot already measured loudness, black/frozen picture, pauses, effects budget, AI clips, chapters, .srt and voice-qc; it lists what agents still owe). Then: voice-qc.json (long video) and every voice-qc-short-N.json say PASS and are newer than their timeline.json (open hitches, misreads or stutters = FIX; blocks on Ty's listen list are listed for him, not failed); no [VERIFY] left; every image in visuals-credits.md with a license; credits in the description; no fake historic photos; respectful wording; loudness -17 to -15 LUFS; chapters valid; thumbnail readable small; narrator logged.

## 9. Deliver (Ace)
Register outputs in the job (video, thumbnail, captions, packaging, shorts, shorts.json) so they show in the Library. Note the cost (session-report skill) in the done line.
