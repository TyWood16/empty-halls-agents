# One-shot: approved script to finished, checked video in one run

Ty, 12 Nov 2026: "Ideally we wanna be able to just one-shot videos once we get the style we want down."

Gardner needed about 8 rework rounds on 11-12 Nov (voice that read one sentence at a time, process talk, a restated
line, a lag inside "Dutch Room", "the hempty halls", music mixed onto music, a pro-look run that stopped without
saying so, chapters that went stale twice). Every one of those is now a **default** in the tools or a **gate** in
`studio/tools/oneshot.py`, so the next video comes out right the first time. desk/notes.md still wins over this file.

## The command

```
python studio/tools/oneshot.py JOB                     # everything, in order, stops loudly on a failed gate
python studio/tools/oneshot.py JOB --dry-run           # plan only: lock, running jobs, text gates; writes nothing in the job
python studio/tools/oneshot.py JOB --only text         # Quinn's gate before voicing (seconds)
python studio/tools/oneshot.py JOB --from pro          # resume after a fix
```
JOB = `<STUDIO_ROOT>\jobs\<id>`. Steps: `text, voice, assemble, pro, checks, shorts, final`.
Options: `--narrator <id>` (default: job.json, then the job's entry in channel/narrators.json "log", then the rotation),
`--shorts short-1,short-3`, `--pro-all-shorts` (pro look for clips without a hand-written plan), `--workers 2`,
`--force-render`, `--wait-max 240`, `--no-wait`, `--log PATH`, `--force` (see Lock).

Writes `JOB\oneshot-log.md` (every command, exit code and gate), `JOB\work\oneshot\<step>-NN.log` (each tool's full
output), `JOB\listen-list.md` (the only spots a person needs to hear) and `JOB\oneshot-summary.md` (for Marshal and Ty). **listen-list.md is merged, never overwritten (15 Nov 2026):** a section for a step that ran is replaced, a section for a step that did not run (a Shorts-only run, say) is kept and marked "kept from an earlier run". **The final step re-translates (15 Nov 2026):** when `out/<delivered>.srt` is newer than any of its es/pt/hi copies (or a copy is missing) it runs `translate-subs.py --force` (old copies kept as `*.before-oneshot-<time>.srt`) and puts a todo line up if a track is still older afterwards; translate-subs.py alone skips a track that already exists, which left Patterson's tracks 9.6 s off.
Exit code 0 = every step passed; 2 = stopped at a gate (the log says which and what to fix).

**Lock.** A job Ty approved (job.json `approved_by_ty`), that has posted anything (`posted.json`), that says
`"locked": true`, or whose long video is live or goes live within 24 hours (packaging.json `publish_at`) is locked:
`voice`, `assemble`, `pro`, `shorts` and the chapter/.srt write-back refuse to run without `--force`. Read-only checks
still run. Use `--force` only when Ty asked for that change.

**One heavy job at a time.** oneshot.py and every tool it starts run at below-normal priority. Before each heavy step
it waits while another faceless.py, pro-look.py, pro-short.py, chatterbox/kokoro voice, Whisper, music, viz or
HyperFrames process is running (`--no-wait` stops instead). If Ty says he needs the PC, stop it.

## The flow: who does what

| # | Step | Who | What / command | Gate (stops the run) |
|---|---|---|---|---|
| 0 | Story | Scout, Ty | Ty presses "Looks cool, make it" (status picked) | Ace starts only picked stories |
| 1 | Script | Quill | `content/scripts/<id>.md` -> `JOB\script.md`; written for the ear (desk/team/quill.md) | - |
| 2 | Facts | Atlas | every claim sourced; no [VERIFY] left | text: any [VERIFY] fails |
| 3 | Voice check | Quinn | join pass + banned lists; then **`oneshot.py JOB --only text`** until PASS | text gates (below) |
| 4 | Visuals | Vault | visuals.json, visuals-credits.md, viz-spec.json for Visualized Shorts | final: credits coverage (read) |
| 5 | Shorts plan | Loop + Eagle | shorts-plan.json, the `# Shorts` sections, shorts.json hooks and post hours | final checklist |
| 6 | Scene plans | Chip, Eagle | pro-scenes.json (long), pro-shorts-plan.json (Shorts) | text/pro: check-anchors; shorts: pro-short --check |
| 7 | **Mechanical run** | Ace runs it, Chip/Eagle own fixes | **`oneshot.py JOB`** (voice -> assemble -> pro -> checks -> shorts -> final) | every gate below |
| 8 | Copy | Caddie, Birdie, Flag | packaging.json (title_choice, comment_hook, publish_at), social copy, 3 thumbnails | final checklist; chapters are rewritten by oneshot |
| 9 | Review | Marshal | reads oneshot-summary.md + listen-list.md, then his checks (desk/team/marshal.md) | one round |
| 10 | Ty | Ty | watches, listens to listen-list.md spots, presses Approve & schedule | nothing posts before |

Steps 4-6 and 8 can run while the mechanical run works; the run's `final` step lists what is still missing.

### What each oneshot step does

1. **text** (seconds, read-only): `voice-qc.py JOB --text-only --strict --script JOB\script.md` on the narration and
   every `## Short N`: restatements, runs of 3+ short sentences (under 8 words; playbook v2 allows ONE run of up to 3
   marked `[chain]` per long video, Shorts none), a sentence median over 19 (long) / 17 (Shorts) words or any sentence
   over 40 words (playbook v3), a Short whose first 5 s carry under 12 words, a Short ending on a plug/CTA line,
   average sentence length under 12 (long video; Shorts get a "read"), banned process talk, "the record" research
   talk, stock callbacks, AI tells and the cliche list (also inside quoted [VISUAL] card text). Plus: `playbook: v3`
   and `format` in script.md's front matter, job.json `format` = one of the six (v3), long formats: `promise` by 0:45, a [VISUAL] cue on every paragraph, no [VERIFY], the long video's last line is exactly
   ONE comment-hook question (a read when it carries no attribution), scene-plan anchors exist in script.md. Reads
   (not failures): pairs of short sentences that are NOT fact + turn (a pair whose second line starts with But / Then /
   So / Until / Now / Still / Yet or carries `[turn]` is allowed), a median outside 12-17 (long) / 12-16 (Shorts), a
   31-40-word sentence, a short-sentence share outside 8-25% (long) / over 20% (Shorts), connectors outside 8-15%
   (long; Shorts no target), a chapter with no turn line, payoff outside 60-85%, shorts-plan clips without `format` /
   `lane`, uncontracted forms, a Short's first 5 s outside 14-20 words (one or two sentences) or a
   question, the lead Short not opening on a number (inside a full sentence), 5-8 story Shorts + 1-2 Visualized.
   Shorts do not have to end on a question (v2 C1: Loop's ending A/B). A deliberate restatement can be kept by listing words of its second sentence in
   `JOB\text-qc-ok.json` `{"restatements": ["..."]}`. Runs of short labels in a Visualized Short are reads, not
   failures (decided for Ty 12 Nov, he can overrule).
2. **voice**: `faceless.py JOB --narrator <id> --name video-ours --voice-only --flow` (cached takes; --flow for every
   Chatterbox narrator), then `voice-qc.py JOB --name video-ours`; flagged blocks are re-voiced with
   `--revoice <blocks> --seed-bump` and re-checked with `--blocks`, then one full pass; voice-qc stops offering a block
   after 3 tries and moves it to Ty's listen list. Re-voiced too (v2 C4): hook, `[payoff]`, turn (`[turn]` or a short
   But/Then/So line) and closing-question lines whose last word rises +1.5 st or more over the rest of the sentence
   (`rising-key-line`; on Shorts ANY line, v3); the overall rising share is a GATE (v3): Shorts 15% or less (the first
   voice gate), long 20% or less (`rising-share` fail after the re-voice rounds); other lines are listed only from +5 st.
   **Pitch drift (Ty, 14 Nov):** voice-qc also measures every 4-second window of the narration against the narration median; a block with a window +2.0 st or more is re-voiced like a rising key line (`pitch-drift`; faceless.py first reuses a never-flagged take already on disk that is within +-1.5 st, free; voice/pitch-ref.json and voice/pitch-cache.json hold the median and the per-take measures), after its tries `--calm-pick` sets the calmest take on disk, and +2.5 st after the tries is a hard FAIL that stops the run.
   Blocks with a `[turn]` line may hold pauses up to 0.80 s (cap 0.65 s elsewhere). A RESPELL (same word misheard 3+ times) stops the run: add the
   respelling to pronounce.json (or `heard_ok` once someone listened) and run `--from voice`.
   **Delivery (13 Nov, playbook v3 rows 8-10):** faceless.py runs `deliver.py` on every unit whose block carries `[payoff]` or `[turn]` in **long videos only** (format narrated-long / evidence-led; Shorts none unless `--deliver on`): payoff brake on the last 3-6 words (target 0.875x, floor 0.85x), staircase on `[turn]` lines with commas, no name pauses, cached as `voice/<take>.tight.dl.wav` + `.dl.report.json`; a deliver failure stops the build. `--deliver off` skips it. The log and oneshot-summary.md say how many units were delivered and read the payoff span ratio (0.85-0.90) and the long rising-end share (gate 20%).
3. **assemble**: `music.py JOB --name video-ours --mood drone`, exactly once. music.py now measures every file: a fresh
   voice build becomes `out/video-ours-nomusic.mp4` (the clean voice pro-look reads), a file with music is never a
   source (tag + measured quiet floor: clean voice -80 to -120 dB, with the bed -35 to -48 dB), a stale clean copy
   (length differs from the timeline) stops, and a second run does nothing. Gate: clean copy has no music, mixed file
   is tagged, lengths match, voice-qc.json is newer than the narration.
4. **pro**: `check-anchors.py` must pass (the list of missing anchors is printed), then
   `pro-look.py JOB --name video-ours --out pro-long --workers 2 --no-letterbox` (v2: full frame, and no burned-in
   captions unless a plan asks for `burn_captions`; the .srt is uploaded as the CC track). Gate: exit 0, the finish line printed, out/pro-long.mp4
   and work/pro/last-build.json rewritten in this run, newer than the voice, length = the timeline's last word within
   0.6 s, effects budget flags none. Skipped when pro-long.mp4 is newer than the voice, scene plan, timeline and visuals.
   **Evidence-led jobs (playbook v3 F1, job.json `format: evidence-led`):** pro-long.mp4 is only the narration-only build. After it, `pro` runs
   `evidence.py JOB` (`--check` first, then render + splice; cut list `JOB\evidence-cuts.json`, schema in studio/tools/evidence-cuts.schema.md, one run per
   `[VISUAL: EVIDENCE ...]` slot). **out/evidence-long.mp4 (+ .srt, .timeline.json) is the delivered file**: step 5 reads it instead of pro-long.mp4 (loudness, black/frozen,
   `picture-stats --targets` in evidence-aware mode: whole file, narrator parts and runs apart, dark-frame share over 10% is the gate, cadence read on narrator parts only), chapters
   come from evidence-long.timeline.json (runs + blocks), and the .srt check reads evidence-long.srt (speaker labels allowed, any `forbidden_words` from the cuts file fails). Splice
   gate: narration 30%+ and evidence at most 70% of the runtime, no run under 15 s or over 8 min. Backup of the earlier tool: studio/tools/oneshot.before-evidence.py.
5. **checks** on out/pro-long.mp4: -16 LUFS (+-1) and true peak -1.0 dBTP or lower; black picture over 1 s (except the
   first second and the last 3 s); frozen 4 s+ stretches listed for Marshal; no pause over 1.0 s in the voice except at
   chapter changes, [beat] lines and public-record clip gaps, pause lengths varied (std over 0.1 s, read); fails if the
   long plan asks for `burn_captions` (v2 C16: long videos carry no burned captions); no generated (AI) video unless job.json `ai_clips_approved` names it; voice-qc.json newer than the
   narration; **YouTube chapters recomputed from the final timeline** (first 0:00, at least 3, each at least 10 s;
   titles kept, times rewritten in packaging.json `chapters`, `chapters_text` and every chapter line inside
   `description` / `description_final`, backup `packaging.before-oneshot-<time>.json`; a count mismatch stops for
   Caddie); `out/pro-long.srt` copied from the voiced build's .srt (same timing), no [tags], last caption within 2 s of
   the last word.
6. **shorts**, one at a time: `faceless.py --vertical short-N --voice-only` (lines shared with the long video reuse its
   takes; the Shorts gap profile, 0.20-0.30 s between sentences and paragraphs, is automatic for `--vertical`:
   `--gap-profile long` gives the old gaps for an A/B), the same voice-qc loop with `--vertical`, `viz-sync.py JOB short-N <narrator>` when viz-spec.json lists it,
   `faceless.py --vertical short-N` (picture, hook, word captions), `short-music.py JOB short-N` (once, same safety as
   music.py), then `pro-short.py --clip short-N --check` and `--clip short-N --skip-done` when pro-shorts-plan.json has
   the clip (or `--pro-all-shorts`). Gate per Short: music state, pro cut fresh and the right length, budget flags none,
   -16 LUFS. A Short whose text, visuals, narrator, layout, pronounce and dips are unchanged is skipped.
7. **final**: oneshot-summary.md: every step's result, the listen list, the agent checklist (title_choice, comment_hook,
   publish_at, posting-calendar.md, shorts-plan.json, story + slot, social copy, music-license.md, 3 thumbnails,
   narrator logged, post hours, every visual credited) and the reads for Quinn, Marshal and Vault.

## Efficiency changes (16 Nov 2026; Ty 15 Nov: "this video has taken like a day and a half")

Built from Ace's audit (desk/research/efficiency-audit-2026-11-15.md), tested on a copy of Patterson OUTSIDE the Studio (`<STUDIO_ROOT>\efficiency-test\2026-11-13-erin-patterson`; the live job was not touched), no paid voice call possible (the test shell pointed ELEVEN_CONFIG at a missing file). Method and the reasons: skills-kit/pro-documentary-look/references/efficiency-gates-and-chunk-cache.md. Backups of every changed tool: `*.before-efficiency.*` beside it.

1. **Up to date means "the hashes match", never file times (Shorts).** `voice-qc-short-N.json` is written about 50 s before the picture build rewrites `out/short-N.timeline.json`, so the old test `voice-qc >= timeline` could never hold and every run rebuilt every narrated Short (about 16 min each). Now each Short has a record `work/oneshot/<short>.<narr|footage>.upto.json`: the md5 of its own script blocks, its own visuals entry, the narrator, ITS part of pronounce.json / viz-spec.json, and the md5 of the `narration.wav` the voice check read. Up to date = voice-qc covers every block and lists nothing to re-voice + same signature + same audio + the files exist + the music tag. The pro render is keyed the same way (`<short>.pro.upto.json`: its plan entry, hook, voice, the files the plan names, fps, the tools that draw it; oneshot no longer passes `--skip-done`, which compared the output time with the whole plan file and with job.json, which the Studio rewrites on every status change) and so is the face check (`<short>.tape.upto.json`, 350 s for 8 Shorts). A finished build an older run left is adopted. `--force-render` forces.
2. **Cheap gates before the render** (`pro` step, `prerender_gates`; `--gates-only` stops before any render). Tier 1 (seconds): anchors, name phonemes, place on screen = place spoken, team words on screen, **American English of drawn text** (new: `check-onscreen-text.py --us-english`; reads only what is drawn, not plan notes, code comments or the tape's own subtitles; a deliberate string goes in `JOB/us-english-ok.json`), outlet graphics. Tier 2: freeze / chapter / tape-still plan, text-safe + overlaps + map headings (through the camera push). Tier 3, evidence-led jobs, about 4 min: **the sound-only probe**: `pro-look.py --stage audio` (the narration's mastered sound in under a minute), `evidence.py --splice-only --audio-only` (the official runs' sound laid into it, out/evidence-audioprobe.wav + .timeline.json + .srt, no picture piece cut), then check-soft hand-offs, the .srt end and last caption, the chapter count against packaging.json, dead air and the end screen's sound (`check-long-sync.py` accepts the .wav), and tape overlays in plan mode (`check-tape-overlays.py --plan`: geometry rules without faces). A tier that fails stops before the next and lists all its failures. The post-render versions of every gate still run on the delivered file.
3. **Per-chunk render cache** (pro-look.py). A chunk's page no longer carries the video's total length or its own absolute start (only the dust motes used them); chunk edges are remembered by scene id (`work/chunk-plan.json`); grade + encode are cached per chunk (`work/pro/hf/graded-chunk-N.mp4`, key = chunk key + grade version); the finish joins the graded chunks with `-c copy`, builds the sound whole (never chunked), masters it (two-pass loudness on the sound alone) and muxes. One changed card re-renders one chunk. `out/pro-long.chunks.json` lists the chunk keys.
4. **Splice pieces** (evidence.py): a narrator piece's picture is cached by the chunk keys it is cut from and where in each chunk it starts; a run's piece by its own file (`work/evidence/_pieces/`, pieces not used by a splice are removed).

Numbers and proofs: see the report Chip handed Ace on 16 Nov 2026 (test log files `oneshot-log-eff-*.md` in the test copy).

## Speed-ups switched on in the MAIN tools (16 Nov 2026 evening; Ty: "make it the main tools wtf lmao")

Proved first on the efficiency-test copy (<STUDIO_ROOT>/efficiency-test/2026-11-13-erin-patterson), never on the live Patterson or the daily-Short jobs. Backups of every changed tool: `*.before-speed.*` (heavy.py, edit.py, autofix.mjs: `*.before-priority.*`). Method: skills-kit/pro-documentary-look/references/efficiency-gates-and-chunk-cache.md sections 4-6.

1. **GPU final encode (ON).** `studio/tools/vencode.py`: `h264_nvenc` (p7, hq, constant quality with the old rate cap, spatial + temporal AQ) with an automatic x264 fallback on any NVENC failure; `EH_ENCODER=x264` forces the old path. Used by pro-look (graded long chunks, the end tail), pro-short (final), evidence.py (every splice piece), evidence-short.py (footage Short final). Quality matched by VMAF, not by copying the Patterson patch's cq 18 (that is five times the file size): graded long cq 27, Short cq 24, pieces cq 24. A Short's sound + finish 63 s -> 18 s. Stream copy already held for the chunk join, the mux and the master (picture copied). Not changed: viz.py (Visualized Shorts), the run renders (cached, veryfast).
2. **Shorts up to date (ON, already in oneshot.py).** Input hashes, not file times (the 16 Nov "Efficiency changes" entry above). Re-proved on the efficiency copy: see Chip's report to Ace.
3. **Per-chunk re-render (ON).** pro-look.py: chunk key is its own, sticky edges, grade + NVENC encode cached per chunk, finish joins graded chunks with `-c copy`, masters the sound alone. Cold render 27.1 min; one label changed in chunk 1: 7.3 min with 1 chunk re-rendered, 3 kept, finish 64 s (was 6-11 min); frames outside the changed chunk bit-identical, -16.0 LUFS.
4. **Cached splice pieces (ON).** evidence.py: a narrator piece is keyed by the pro-look chunk keys it is cut from (`out/<name>.chunks.json`) + the piece version + the encoder; a run piece by its own file. Warm splice re-made 7 of 27 pieces.
5. **Splice-join flash (ON).** The pad before a tape run now trims to the piece's own frames and holds the last frame (evidence.py `narr_part`; piece version pc-2). Cause: the pad read on into the narration picture, i.e. the NEXT block's first picture for 0.2 s, found at all four join flashes including the "bare plate" one (6:58). Final-frames scan on the efficiency copy: 7 flags before, 3 after; the 4 join flashes are gone. The 3 left are not pad flashes (a block's held first picture followed by another within 0.24 s; two run in-points that start 0.28 s before a source camera cut): fix in the cuts file or hold_lead; the gate still names them.
6. **Join sound floor (ON, craft upgrade #2).** `--check-soft` now also fails any hand-off stretch whose quietest 100 ms (no speech) is digital silence or under -42 dBFS unless logged in deadair-ok.json; the splice lays room tone at -41.4 dBFS under every stretch and tops it up after the hand-off smoothing (`EH_NO_JOIN_FLOOR=1` = old sound). Before: 17 stretches failed, two were exact digital silence (16.8 s and 803.9 s); after: 0 failed, worst hand-off step 5.0 dB (limit 6.0, not loosened).
7. **Split edit at tape entry (OFF, craft upgrade #5).** The sound half already exists (the tape's room tone L-cuts under the pad, and the floor now runs under his tail). The picture half needs the tape's own frames from before the run's in-point inside the run renderer (subtitles, tag, zoom and every run time shift by the lead; the sync, cadence and tape-clock gates read the run start): not provable safely tonight, left on the old path.
8. **Heavy lock priority lane (ON).** `heavy.py --priority` (or HEAVY_PRIORITY=1) goes next, never preempts; waiters queue by ticket and poll every 2 s. edit.py's heavy calls and autofix.mjs's runs set it. Tested: a late priority caller ran before an earlier normal one, after the running job.

Noted: pro-short.py is part of the Short pro-render key, so a job with older Shorts re-renders them once the next time its shorts step runs (any pro-short.py edit does that).

## The viewer pass (16 Nov 2026; Ty on Patterson: "it's common sense if the card is up for 1 second no one can read it")

`studio/tools/viewer-pass.py JOB` reads the WHOLE video as a normal viewer at normal speed; the judge scored three windows (open, middle, end) and missed every one of these. It is a machine pass first (seconds); the model judge then looks at contact strips ONLY around what it flags (`gauntlet.py ROUND --viewer-pass JOB [--viewer-shorts]` writes one strip per flag to ROUND/viewer-flags). **Any flag fails the round.** Flags: SHOT (a shot under 1.0 s; in the delivered pixels two hard cuts under 1.0 s apart), FLASH (a scene under 1.0 s between two longer ones; the last picture before an official-footage run being another moment of the same tape: the wrong shot before the right one, Patterson 7:00 and 11:15), CARD (a card, label, pull quote or compare card up for less than max(2.5 s, words / 3 + 1 s); a designed card's words come from `visuals/cards/X.png.text.json`, written by `card_text_log.py`, which the card builder installs with `card_text_log.install()`), LAYOUT (a word box outside its container shape or the 5 percent title-safe area; a text meant to fill its box that is not centred in it: the "Never recovered" bag card), GAP (a pause of 0.15 s or more inside a phrase on the narration-only track, every word join without punctuation).
Where it runs in oneshot: tier 2 of the pre-render gates (`--plan-only`: plan + voice), the `checks` step (the delivered file's pixels), and after the Shorts (`--shorts --skip-long`: every `pro-short-N.mp4`'s pixel cuts + each Short's own narration gaps; a Short's card hold is not yet checked: Shorts plans are anchored differently). **Fixing:** `python studio/tools/viewer-fix.py JOB [--apply]` takes flash shots out, lengthens a card by dropping the plain pictures that follow it (one at a time, measured after each) and cuts what still cannot be held (a label loses its text, a card's scene is taken out); it writes `pro-scenes.before-viewer-fix.json` and `work/viewer-fix-changes.md` (every change with its final-video time).

## Every Ty note -> where it is enforced

Auto = a default in the tools or a gate in oneshot.py that stops the run. Read = oneshot lists it for a person; it
does not stop. Manual = needs judgment; the owner is named. Notes for the studio's earlier channels (7-8 Nov)
are retired and not listed.

| Date | Ty's note (short) | Enforced by | Status |
|---|---|---|---|
| 11 Nov | ElevenLabs setup, key read from a private config file outside the repo | voice.mjs defaults | Auto (default) |
| 11 Nov | Instagram + TikTok: every video ships vertical clips with captions | shorts step builds every `## Short`; final: social copy | Auto + checklist |
| 11 Nov | Log every narrator (A/B test) | final checklist: channel/narrators.json log has the job | Auto (checklist) |
| 11 Nov | Narration made only on a paid ElevenLabs plan | Ace confirms before an ElevenLabs build (ours-personality is local, free) | Manual (Ace) |
| 11 Nov | Real places, sourced history; no invented ghost stories | Atlas, Marshal | Manual |
| 11 Nov | Footage and 3D: licensed, labeled | Vault logs; checks: AI-clip gate | Partly auto |
| 11 Nov | "Visualized" Shorts | viz-spec.json + viz-sync in the shorts step; text: 1-2 Visualized (read) | Auto + read |
| 11 Nov | Post a lot: 5-8 different clips + 1-2 Visualized | text: count (read); distinct moments: Loop | Read + Manual (Loop) |
| 11 Nov -> 13 Nov | Captions burned in on long videos -> replaced: no burned captions on long (v2 C16) | pro-look burns none unless `burn_captions`; checks fail a long plan asking for it; .srt in sync and uploaded as CC | Auto |
| 14 Nov (Marshal) | Every name spelled as on the names sheet in everything burned or uploaded as text ("Sherry" for Sherri on screen) | names.json `heard` variants; evidence.py `fix_names` runs on every subtitle line (long and footage Shorts); `evidence.py --check` and `--check-names` and the checks step FAIL on a heard-variant or a Whisper hyphen fragment in a burned subtitle or the .srt | Auto |
| 14 Nov (Ty, Patterson first cut) | Text cards fully readable: all words inside the frame the whole time; text-card push 5% or less and never cropping a word; NO push on split / two-panel / compare cards; reflow or shrink, never crop | `studio/tools/pro/check-text-safe.py` (+ `check-text-safe-vertical.py`, `check-text-safe-probe.mjs`): card text boxes carried through the plate's real camera move, the engine page read in headless Chrome (every text line, start / every second / last frame), the delivered file's card zoom recovered by SIFT. Gates: pro step (plan, before the render; delivered file after it) and every pro Short (plan, before the render); pro-look gives a card at most `card_push` and a split card none | Auto (gate) |
| 15 Nov (Ty, Patterson 8:59: "the actual footage is covered by the caption titles") | Titles and labels never cover the official footage: chapter titles on narration or their own beat (never a box on tape); the source tag is ONE small corner line (4% of frame height or less, clear of faces, hands, documents and the tape's own stamp/clock) for its first 3-4 s of a run only; speaker labels and subtitles keep their own lower zone | `studio/tools/check-tape-overlays.py JOB` (long: every official-footage run from its own sub.ass + every tape plate under narration from the plan/engine page; Shorts: footage Shorts from all.ass, narrated Shorts from the engine page; faces by YuNet on the delivered frames at first / +1 s / +4 s / middle / last). FAILS on a chapter card or title box on tape, a text panel over 12% of the frame height on tape (long), a source tag over 4.2% tall, up over 4.2 s, or in the stamp/clock band, any of our boxes over a detected face. oneshot: checks step (long) and shorts step (all Shorts). Built into the render: evidence.py (tag 3.5 s, face-free top corner), pro-look `tape_overlay_rules` (chapter card moved off tape, labels on tape 56 px), engine.html / engine-short.html (one-line brief footage tag), evidence-short.py (hook title only on the narrator beat, tag/chip 3.5 s). Marshal looks at the first frame of every run (`--sheet PREFIX`) | Auto |
| 15 Nov (Ty, Patterson 4:50 / 7:43 / 13:54: "another instance of overlap") | No two of our text layers ever overlap (chapter title, lower third, card, subtitles, source tag): a chapter title gets the screen to itself or waits until the card is gone; a card names its source once (kicker dropped when the dated footer says it); the chapter title has no repeated "ERIN PATTERSON" kicker | `studio/tools/pro/text_overlap.py` (one function for long and Shorts) used by `check-text-safe.py` (plan: every text-line box from the engine page in headless Chrome + the words of designed cards through their camera move; a chapter title sharing the screen with a card, quote, compare, lower third or subtitle FAILS even when the boxes do not touch; any two boxes intersecting FAIL), `check-text-safe.py --vertical` (Shorts, same function) and `check-tape-overlays.py` (runs: tag, name card, subtitle). Built into the render: pro-look `chapter_clear_rules` (the title starts on the chapter's first word when its picture is clean, else waits for the first clean picture, holds 1.8 s, gone before its picture changes; `PRO_NO_CHAPTER_RULES=1` shows the old placement), make-pro-assets `source_once` (card kicker dropped when the footer repeats it) | Auto (gate: pro step, plan + delivered file) |
| 15 Nov (Ty, Patterson "[the doctor] at 743 has a lag", the 7:35 double image, tape at 25 fps, "keep the music going", the end screen) | (1) The picture never moves to the next block's material more than 0.3 s before its first word; a block right after a tape run opens on its OWN first picture (hard cut, no stale picture, no dissolve); a chapter title never starts before the chapter's first word. (2) The long video is delivered at the main footage's frame rate (job.json `fps`, 25 for PAL) with no resampling: graphics, plates, HyperFrames render and the tape splice all at that rate. (3) Hard cuts between tape pictures, never a dissolve. (4) Silent official footage keeps the drone (about -24 LUFS short-term); tape with its own sound drops it; no 1.5 s under -45 dB. (5) The last ~20 s are the end screen: drone, the closing question as text top-left, nothing in the right half or the lower middle | `studio/tools/check-long-sync.py JOB` on the delivered file: fps, cadence (unique frames per tape run vs the source cut at its own rate), cut-sync (lead per block from the timeline, plan anchors, chapter title starts, pixel verification), ghost (planned tape-to-tape dissolves + blends detected in the pixels), dead air (silencedetect -45 dB / 1.5 s; `deadair-ok.json` logs a deliberate beat; silent runs and the end screen measured at -27..-21 LUFS short-term), end screen (19.5 s+, question text boxes clear of the zones, drone). oneshot checks step (long, evidence-led) gate `sync_long`. Built into the render: `jobfps.py` (job.json fps; `--write` sets it from the footage), evidence.py (`PIC_LEAD_MAX` cut rule, `hold_lead` first-picture hold, `add_beds` drone under silent runs and the end screen, `end_screen_ass`, `end_screen` still in the cuts defaults), pro-look `hard_cut_rules` (`PRO_NO_CUT_RULES=1` shows the old cuts) | Auto (gate) |
| 11 Nov | Not Phil; no pitch-shifted voices | narrators.json rotation; oneshot picks from the log/rotation | Auto (default) |
| 11 Nov | Michael's rising endings, mid-sentence pauses, date commas | faceless.py tts_text (date and "Washington, DC" commas); voice-qc: key lines rising +1.5 st re-voiced (v2 C4), other lines +5 st -> listen list | Auto + listen list |
| 14 Nov (Ty, Patterson: "the narrators voice changes ... when they are talking about the dehydrator his voice gets kinda high pitched") | The narrator's voice stays the same pitch all the way through (long and Shorts): no 4-second window of narration +2.0 st or more over the narration median | `voice-qc.py` pitch-drift gate (studio/tools/pitch_drift.py): 4 s windows (1 s step) per block against the narration median; a block at +2.0 st goes on the re-voice list; `faceless.py --revoice` first swaps in a calm never-flagged take already on disk (free), else a new seed; after the tries `--calm-pick` sets the calmest take on disk (best of 3); +2.5 st after the tries is a hard FAIL (oneshot stops; not a listen-list item); drops of -2.0 st are listed (listen list). **Across block joins (15 Nov, Marshal on Patterson: +4.3, +3.0, +2.6 st windows straddled joins and the per-block table missed them):** 4 s windows slide in 0.25 s steps across every join on the assembled narration (joins with official tape between are skipped); a cross-join window +2.0 st or more puts the block whose side of the window sits higher on the same re-voice list (same +2.5 hard rule, same calm-take picker; a block first blamed by a join starts a fresh count of tries in work/voice-qc/join-budget-<name>.json; the picker also refuses a take whose first or last 1.5 s sits +2.0 st). Table in voice-qc.md ("Windows across block joins") and json `pitch_drift.joins`; read mode, no voicing: `python studio/tools/pitch_drift.py JOB [--vertical short-N]`. Table in voice-qc.md/json (`pitch_drift`). Marshal checks the final mix with the coordinator's pitch-timeline.py | Auto (gate) + Marshal |
| 14 Nov (Ty, Patterson: "we talked and said but first the detective want to know why they were at the table at all and its a video of her saying they're the only support i got") | Every narrator<->tape hand-off makes sense: the tape answers or follows from the set-up, no announced question the tape lacks, every he/she/they/it has an owner | `studio/tools/seams.py JOB` writes work/seams.md (each seam side by side, READ flags; a reader's PASS/FAIL is kept while the words are unchanged); oneshot final re-runs it and the checklist fails on any unread or FAIL seam; the agent judge and Marshal read every seam | Auto (report) + Manual (verdicts) |
| 15 Nov (Ty, mid-video re-hooks) | Every tape run over 45 s has a specific tease before it and its payoff after; a new fact, tease or reversal in every 90 s window (near 3:00, 6:00 and 40-50%); no tape line said 3+ times in one run; never "stay tuned" | `seams.py` writes a "Re-hook map" section in work/seams.md (runs over 45 s with the narration before/after, 90 s windows, a repeat scan); its VERDICT lines count in oneshot's final seams item, so an unread or FAIL gap blocks the checklist; the judge and Marshal fill them | Auto (report) + Manual (verdicts) |
| 15 Nov evening (Ty, Patterson 0:59: "OHHH SO they are saying to say wonthaggi but showing leongatha?") | The place named on a map pin card or place label matches a place the narrator says within +-1 s of the moment the label appears, long and Shorts; a pin lands on its spoken word (one pin per map scene, the scene anchored on the word). A card naming a place nobody is saying then fails the build | `studio/tools/pro/check-place-match.py JOB` (places.json gazetteer; word times = the anchor times pro-look uses; reads each map's `.png.text.json` plus card words; tape name cards exempt). oneshot gates: `place_gate` in the pro step before the render (long) and before each Short's render | Auto (gate) |
| 15 Nov evening (Ty: "They are saying Wonthaggi right, then we just need to fix it"; the machine name check had flagged the take he found fine) | A name-phones FAIL is a hard stop (no assemble, no render) unless that instance is in `JOB/name-phones-overrides.json` as `approved` by Ty's ear (his words and date) or `pending_ear` (stays on the listen list, build goes on; Ace removes it if Ty says it is wrong). **ONESHOT_NAME_ROUNDS now defaults to 0:** the voice step never buys name re-voices on its own; a paid re-voice needs an explicit `ONESHOT_NAME_ROUNDS=N`. `name-phones-status.md` lists every instance (pass / ear-approved by Ty / pending his ear / FAIL) for Marshal | `oneshot.py` `name_phones_gate` (assemble, pro, each Short; also after the voice step), `name_overrides`, `name_status` | Auto (gate) + Ty's ear |
| 14 Nov (Ty) | The description and every caption credit "Narration: Adrian", never "Narration: AI voice" (platform AI labels unchanged) | oneshot final checklist scans packaging descriptions, shorts.json and social-extras.json | Auto (checklist) |
| 11 Nov | Drone music, our own, ducked; music-license.md | music.py / short-music.py once (assemble, shorts); pro-look bed; final checks music-license.md | Auto |
| 11 Nov | No beat after a sentence / no dead space (no pause over 1.0 s) | faceless gaps; checks: silencedetect on the clean voice, over 1.0 s outside chapters/beats/clips fails | Auto |
| 11 Nov | Credits in the description, not on screen; labels for illustrative/generated | faceless screen_label; final: every visual in visuals-credits.md (read) | Auto + Read (Vault, Caddie) |
| 11 Nov | The voice fits the story | Ace sets job.json `narrator` / the narrators.json log; oneshot uses it | Manual (Ace) -> Auto after |
| 11 Nov | Shorts: attractive word captions and a visible hook from frame 0 | faceless --vertical / pro-short defaults; captions 66-75% down (v2 C10); hook box optional (v2 C8, A/B); check-shorts-bar.py; frame 0: Marshal | Auto + Manual (Marshal) |
| 11 Nov | The team picks the title (title_choice) | final checklist | Auto (checklist) |
| 11 Nov | Reconstructions must look real; RunPod is for 3D, not AI video | checks: generated (AI) clips fail unless job.json `ai_clips_approved`; Marshal reviews 3D | Auto + Manual |
| 11 Nov | Never rent a pod before the work is ready; pod never idle | pod-guard.sh, coordinator watches | Manual (coordinator) |
| 11 Nov | Loop plans Shorts with the editors first | final checklist: shorts-plan.json | Auto (checklist) |
| 11 Nov | Shorts labeled by story | final checklist: job.json story + slot | Auto (checklist) |
| 11 Nov | Say what it is in the first 30 s, plainly | Quinn and Marshal ("after the first minute, can a stranger say what this is?") | Manual (Quinn, Marshal) |
| 11 Nov | Ty approves each story | Ace starts only status picked | Manual (Ace) |
| 11 Nov | Series stay in one voice; one voice per story | oneshot voices every Short with the job's narrator | Auto |
| 11 Nov -> 13 Nov | Shorts first line: 14-20 words carrying the whole pitch (v2 C9) | text: Short first line outside 14-20 words or a question (read) | Read (Quinn) |
| 11 Nov | Storytelling and voice are the product (retention checklist) | Marshal runs the retention checklist | Manual (Marshal) |
| 11 Nov | Save every skill for the kit | skills-kit/faceless-doc-pipeline (oneshot) + CHANGELOG | Manual (team habit) |
| 11 Nov | Don't lag Ty's PC; one big job at a time | oneshot below-normal priority + waits for other heavy jobs | Auto |
| 11 Nov | Lead with the biggest number (inside a full 14-20-word sentence, v2 C18) | text: the lead Short (short-1) must open on a number (read) | Read (Loop, Quinn) |
| 11 Nov | Follow the thumbnail guide; 3 options | final: 3 thumbnails (count); guide rules: Marshal | Auto (count) + Manual |
| 11 Nov | No posting subscription; post only after Approve & schedule | schedule.py + test_publish.py | Auto (publish tools) |
| 11 Nov | It has to look professional; pro look is the standard | pro step is part of every run; checks need out/pro-long.mp4 | Auto |
| 11 Nov | Our voice wins (ours-personality) | narrators.json rotation; oneshot default narrator | Auto (default) |
| 11 Nov | No stock narrator callbacks | text: banned "stock callback" fails | Auto |
| 11 Nov | Breathe between sentences; flow like a human (B1, --flow) | oneshot always passes --flow for Chatterbox; checks: pause std (read); text: uncontracted forms (read) | Auto + Read |
| 11 Nov | No Shorts with unapproved audio | Ace sets only an approved narrator; oneshot uses it for every Short | Manual (Ace) |
| 11 Nov | Photos of the place under Ty's fair-use decision, guardrails | Vault logs; Marshal | Manual |
| 11 Nov | Public-record footage from other copies, agency part only, credited | Vault, Marshal | Manual |
| 11 Nov | Convicted faces may show; blur victims, children | Marshal | Manual |
| 11 Nov | Effects: the happy medium | pro-look clamps SFX in code; pro gate fails on budget flags; Shorts too | Auto |
| 11 Nov | Picture and words in unison, step by step | text: every paragraph has its own [VISUAL] cue (fails); frame sync audit: Marshal | Auto (partial) + Manual |
| 11 Nov | Post every day on socials | Loop's month calendar | Manual (Loop) |
| 11 Nov | TikTok Direct Post rules | test_publish.py, schedule.py | Auto (publish tools) |
| 11 Nov | Blender 3D is not AI: no AI label | schedule.py decides from visuals.json | Auto (publish tools) |
| 11 Nov | Narrator silent while a public-record clip plays | faceless clip-gaps.json; checks excuse clip gaps in the pause check | Auto (default) |
| 12 Nov | Lorincz misheard: respell names | voice step stops on RESPELL with the pronounce.json instruction | Auto (gate) + Manual fix |
| 12 Nov | No narration about our own process, ever | text: banned "process talk" fails (narration, Shorts, quoted card text) | Auto |
| 12 Nov | No saying the same thing twice | text: restatement fails unless listed in text-qc-ok.json | Auto |
| 12 Nov | No hitches inside a name ("Dutch / Room") | voice/shorts: voice-qc loop, re-voice up to 3x, then listen-list.md | Auto |
| 12 Nov | Channel name sounds natural ("the hempty halls") | faceless tts_text lowercases it; voice-qc misread; listen-list.md always lists the sign-off line | Auto + listen list |
| 12 Nov | Shorts get the pro look too | shorts step runs pro-short.py for every clip in pro-shorts-plan.json (`--pro-all-shorts` for the rest); missing plans listed | Auto + Read (Eagle) |
| 12 Nov | The opening must flow: no 3+ short sentences in a row | text: "short run" fails, cold open included; one `[chain]` of up to 3 per long video allowed (v2 C3) | Auto |
| 12 Nov | Studio on the phone with push reminders | Studio server | Auto (Studio) |
| 12 Nov | Join sentences; the voice stops at every period | text: average under 12, median over 16 or any sentence over 30 words fail (long video); pairs that are not fact + turn are reads (v2 C2) | Auto + Read |
| 12 Nov | Goal: one-shot videos; track rework | this file + oneshot.py; rework count in desk/month-plan-2026-11.md | Auto + Manual (Ace) |
| 12 Nov | Ty read the opening: write the way he talks | Quill/Quinn rules; text gates measure the result | Manual + Auto (measure) |
| 12 Nov | Chapter marks in every long video | checks: chapters recomputed from the final timeline and rewritten in packaging.json | Auto |
| a sibling project | -16 LUFS, true peak -1 dBTP | checks (long video and every Short) | Auto |
| a sibling project | No AI-sounding words, em dashes, fake Q&A | text: "AI tell" fails (delve, elevate, game-changer, let's dive in, in this video, em dash, "The result?") | Auto |
| a sibling project | One repeatable thumbnail layout | Flag, Marshal | Manual |
| a sibling project | Test videos never posted | schedule.py approval rule | Auto (publish tools) |
| CLAUDE.md | Every long video ends on ONE question built from the record (v2 C1); Shorts per Loop's ending A/B | text: the long video's last line is exactly one question (read if unattributed); comment_hook must exist; Shorts: check-shorts-bar.py checks the question only on clips planned to ask | Auto |
| 13 Nov | Playbook v2 adopted (desk/notes.md) | text: `playbook: v2` in script.md front matter; Shorts gaps 0.20-0.30 s (faceless --gap-profile); pro --no-letterbox; check-shorts-bar: hook box optional, caption height 66-75%, footage/3D-led clips (`"carried_by"`) get relaxed cut floors | Auto |
| CLAUDE.md | Unsolved cases: never name or imply an uncharged person | Atlas, Quinn, Marshal | Manual |
| CLAUDE.md | Uploads private; Ty presses Publish | schedule.py | Auto (publish tools) |

### Still manual (needs a person's judgment)
Story choice and Ty's approval; facts and the uncharged-person rule; "what it is" in the first 30 s; which photos and
footage, credits and blurring; the retention checklist; thumbnails against the guide; frame-by-frame sync audit;
listening (Whisper is a proxy, not an ear: Ty's listen list); Loop's posting plan. These are where rework can still
come from; when Ty sends one back, add the check here and in oneshot.py the same day.

- **Soft hand-off between Adrian and the tape (Ty, 14 Nov 2026).** The evidence-led splice never hard-cuts the sound: Adrian's words are never faded (his drone alone fades, 0.35 s); the tape fades in 0.3 s / out 0.4 s with a 0.3 s room-tone L-cut each side (`defaults.run_fade_in`, `run_fade_out`, `lcut`); the oneshot checks gate runs `evidence.py JOB --check-soft` (no level step over 8 dB in 50 ms at any switch, his last word not clipped; Papini measured 7.7 worst vs 22.7 on the hard cut).

## When Ty gives a new note
1. desk/notes.md first (dated, his words). 2. Make it a default in the tool that does the work, or a gate here
(oneshot.py step + one row in the table above). 3. Count it as a rework round in desk/month-plan-2026-11.md.
4. skills-kit/faceless-doc-pipeline: the generic version of the check + a CHANGELOG line.
