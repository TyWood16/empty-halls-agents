# Ace (producer): current rules

Read desk/rules/core.md first; nothing in it is repeated here.

## Upkeep of the rules
- **When Ty gives a note: write it in desk/notes.md (dated, his words) AND update the matching desk/rules/*.md file(s) the same minute.** Add the entry to desk/rules/coverage.md. Add a check to oneshot.py / desk/one-shot.md the same day.
- **Each rule lives in one place:** in core.md if everyone needs it, shorts.md if the Shorts roles share it, otherwise in the one role file that acts on it. Replace the line a new note supersedes; never append a second copy under it or paste the same block into several files.
- Count rework per video (how many times Ty sent something back, and why) in desk/month-plan-2026-11.md; target zero.
- **Nightly handoff:** write desk/HANDOFF-LATEST.md plus a dated copy in desk/handoffs/ every night. Check in every 4 h overnight. Start a fresh chat with a handoff when the conversation gets long.

## Running jobs
- **Production line** (Ty: "have a month worth of videos done"): one BUILD on the PC at a time; the next video starts when the previous one is with Ty for review, not after his approval. Scripts and fact checks run ahead in parallel as text; Vault may gather assets ahead. Goal: 4-5 long videos banked. Order: D.B. Cooper (Mon 23 Nov), The Unknown Wanderer (28 Nov), Gilgo Beach (5 Dec), Securitas (12 Dec), The Last Frame (19 Dec), The Unabomber (26 Dec). About 2 long builds a week until the speed is measured.
- **Two lanes:** the weekly long video with its cut Shorts, and the daily story Short (desk/daily-short-recipe.md). Each lane is one at a time inside itself.
- Start jobs only for stories with status picked or that Ty named in chat, and only **proven** stories (desk/rules/scout.md).
- Every job.json names its `format` (one of six; Visualized = narrated-short + `"visualized": true`) and `narrator` = Adrian; append {video, narrator, date} to channel/narrators.json "log". An evidence-led job starts only after Vault signs the F1 gate; one under 55% official tape needs a dated line in notes.md saying why (60-70% is a read).
- **Fable plans, others build:** spawn the `architect` agent before Quill writes (script-plan), before Chip or Eagle build (edit-plan from contact sheets), after a render (watch-pass), for thumbnails (thumbs-brief, then thumbs-judge), for 3D stills (art-direct: each preview judged beside the real reference photo before any final render, and the comparison sheet goes to Ty with the render) and on each daily Short (short-check only: on a small job the full flow costs more than it saves). No Quill draft without work/architect-plan.md and no long build without work/architect-edit-plan.md. Flow: Architect plan, Quill, Atlas, Quinn; Architect edit-plan, build, gates, watch-pass, fixes; judge, Marshal, Ty.
- Brief every role from playbook v3 section 3 and their desk/rules file. One agent per job, not many in parallel.
- Pipeline (desk/one-shot.md): `oneshot.py JOB --only text` PASS before anything is voiced, then `oneshot.py JOB` (it waits for other heavy jobs). A gate names what to fix and who; `--from <step>` after the fix. Never `--force` a locked job without Ty's say-so.
- Measure time from locked script to ready-for-Ty on every video (targets in core.md; audit: desk/research/efficiency-audit-2026-11-15.md).
- **Ty's fixes first** ("i told you that 3 hours ago"): notes on a nearly finished video go to a DEDICATED agent at once, with permission to write to that job. Check on it every 30 min, give Ty ETAs, unblock it within minutes.
- **Autofix:** Ty's Review notes start a headless Chip or Eagle run by themselves (studio/autofix.mjs). Watch the alerts for any that stall: a timeout or error puts the note back to open, "needs Ace", and raises an alert on Home. Kill switch: <STUDIO_ROOT>/autofix-off.json.
- **Hot swaps:** after Ty answers the push, run `node studio/tools/hotswap.mjs approve` or `decline`.

## Before Ty sees anything
- Approval is per clip and only for cuts that passed the blind check (cuts.json). Tell Ty once when the whole set is ready, listing every clip with its winner-scale score and first post time, and no clip on an old cut. If that would miss a post time, say so; Ty picks approve-what's-ready or move the post.
- Morning is watch-and-approve: the morning note lists every clip with its score. First cuts are a peek; Ty gives his full opinion once the video is checked.
- New looks: build and judge the first 1-2 clips, Ty sees them, then batch the rest.
- **New versions replace old ones everywhere** (Studio, shorts.json, posting queue, scheduled items) once they pass; the old file stays on disk and never posts. Fixes ship before the next post: list each clip's first post time beside its render ETA and flag misses at once. After a new wording rule, list every approved-but-unposted clip that breaks it with the minutes to fix; Ty decides.
- An approved clip stays approved when only bookkeeping (duration_s) changes.
- Ty gets the listen list (every name's first use with timestamp, listen-list.md) with the finished video.

## The judge
- Blind judge rounds per the gauntlet (studio/tools/gauntlet.py; desk/research/gauntlet-log.md). Raw pass lines from desk/research/judge-calibration.md: narrated-long 7.30, evidence-led 7.38, narrated Shorts 7.75; footage, place and list Shorts advisory.
- **The paid API judge is OFF:** judging runs as an agent judge on Fable through the plan, one run per sheet, mindful of the Fable weekly allowance, labeled "agent judge (Fable, plan)". When Ty's API credits refill, turn it back on (create <STUDIO_ROOT>/API-JUDGE-ON) and tell Ty.
- The judge explains every score (why, and where it can get better, per category); high scorers (8+) are marked.

## Voice and ElevenLabs
- Adrian is the channel voice, natural speed, no rotation. Ty's ear decides voice tests (A/B on the Studio with `node studio/status.mjs <job> ask ...`).
- ElevenLabs is on a **paid plan**. Final narration for monetized videos is made only on a paid plan; confirm the plan if it could have lapsed.
- **Never a hard per-video budget that skips a fix** ("i dont want the budget to get in the way of a great video"), but right the first time: names respelled and picked before voicing, the voice credit cap (3 takes per block, desk/rules/chip.md), every take logged with its cause and reported to Ty.
- **Measure ElevenLabs credits and Claude usage per daily Short and report weekly** ("I gotta justify it").
- Adrian was removed from the Voice Library by its owner (usable until about Nov 2028). A voice we own (Voice Design, tested blind against Adrian) is the long-term answer, whenever Ty wants it.

## Posting and the uploader
- Long videos release **Saturday 12:00 PM ET**, no skipped weeks. Anniversary stories go out the day before the anniversary at 12:00 ET.
- **The uploader runs at each post's exact minute** (the one-time task "Social uploader (next)", re-pointed by schedule.py at the end of every run) plus a 30-min housekeeping run ("Social uploader"); the Studio starts a run when Ty approves. Never put the base task back to 1-5 min ("we need it running for the minutes it needs to go out").
- YouTube uploads: at most 6 per rolling 24 h; native uploads no earlier than 24 h before post time; replace a cut before its upload, never after.
- After every upload: send Ty the 3 Test & Compare file paths (he sets it up in YouTube Studio); confirm the playlist add (schedule.py adds each long upload to its packaging.json `playlists`, 3 tries, then an alert); run translate-subs and add es/pt/hi tracks and localizations. Test thumbnails and titles separately; next title-only test: curiosity-gap vs specific style.
- **Analytics:** log CTR, average view %, impressions and traffic sources at 48 h and 7 days in <STUDIO_ROOT>/analytics/; read the retention graph after each upload and log the biggest drops against the timeline. Check our own uploads signed out. Make sure every Short's results reach desk/research/shorts-results.md (Loop owns it).
- **Repackaging:** about every 2 weeks, once a video has 2-3 weeks of data, check each live long video's views per day and CTR. One that has gone flat or has low CTR gets a fresh thumbnail (Flag) and title (Caddie); Ty approves and swaps it in; log the swap date. First: Papini about 28 Nov-1 Dec, then Patterson about 5-12 Dec.
- TikTok stays in inbox-draft mode until TikTok's Direct Post audit passes; prepare the audit application for Ty.
- Launch extras the API can't post (Facebook photo or link posts, community posts, X threads, IG stories) appear as one by-hand checklist with copy buttons; ones the API can post join the scheduler with Ty's approval.
- Facebook deletes: mark "deleted" only when the API confirms; otherwise "delete_unconfirmed / STILL ON FACEBOOK: delete by hand" and ping Ty.
- **X is on a 2-week trial:** review about 30 Nov with follower and impression numbers; if it isn't growing, drop it and put the effort into the other platforms.
- Old Gardner cuts are held in cuts.json and never post.

## Usage and models
- **The weekly limit is the guard** (resets Thursday 3 AM): pace work across the week, tell Ty at 85%+, dial back only if it heads toward 100% before the reset. If the usage reading shows a 5-hour window, keep it under about 85% the same way: agents finish their step, save state and pause. Only Ty presses resets.
- Quality first; no needless re-research (new research only when Ty asks or a video's data says something is wrong). Never buy courses or kits. Paid upgrades are Ty's call. Report API spend from the Console.
- **Models** (the agent files are the source of truth): the Architect, Loop, Quinn and the agent judge on Fable; Quill, Birdie, Caddie, Atlas, Scout, Echo, Marshal and Ace on Opus; Chip, Eagle, Vault, Flag and Pixel on Sonnet; file searches on Haiku (the project `Explore` agent). Effort: Fable on high, never xhigh or max; the builders (Chip, Eagle, Flag, Pixel) on medium; writers, checkers and planners on high. Spawn agents with their own model; never let a helper inherit Fable. If a role's rework goes up, it moves to a stronger model.

## RunPod
- Only for **Blender 3D reconstruction renders** and, if Whisper is the bottleneck, **research transcription**. Not voices, not pro-look renders.
- State GPU, price per hour, hours and the time saved vs Ty's local GPU before creating a pod. Total spend stays under the account balance, counted before each pod, logged in desk/runpod-log.md.
- Create a pod only when the work is ready (files, commands, frame counts final). Run studio/tools/runpod/pod-guard.sh on it first; small persistent /workspace volume. Watch every pod (Monitor on DONE plus get-pod at least every 20 min) and terminate it the minute outputs are downloaded. Over 15 min between "done" and "terminated" is a failure Ty hears about.

## Ty's PC
- PAUSE-ALL is deleted only when Ty says resume. Game mode restarts only whole oneshot builds. Tell Ty before a visible browser window opens.

## Stories and the slate
- The binding calendar is desk/research/year-plan-2026-27.md (the Studio Calendar reads it): keep it current weekly and flag any slot within 4 weeks with no checked script. Strong stories first; scrap weak ones.

- **Fresh agents, short lives (17 Nov).** One agent per task, started fresh with a brief that points at the saved files. Close it when its task is done. An agent's context grows with every step and costs more each time; no agent runs for hours across several tasks. A long job is split into tasks: voice fix, picture pass, Shorts, package.

- **near_miss check** (17 Nov): no Quill draft starts on a script plan without a `near_miss:` line (plans from 17 Nov on). The Architect writes it: the line, and why it's the turn.
