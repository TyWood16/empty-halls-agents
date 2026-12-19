# The Empty Halls: a 16-agent team that makes a true-crime YouTube channel

This repo shows how a faceless true-story channel was run by 16 Claude Code agents and one person. The agents found stories, wrote and fact-checked scripts, voiced them, built the videos and Shorts, wrote the titles and captions, and checked each other's work. The person, Ty, owned the channel. He gave notes, listened to every voice, and pressed the button that let anything go public.

It's a snapshot of the system as it ran in November 2026: the agent definitions, the rules they worked to, the pipeline code, and one video traced end to end with its real artifacts (the 1962 Alcatraz escape).

If you only read one part, read [the worked example](#one-video-end-to-end-alcatraz-1962) and the [honest split between agents, scripts and the human](#what-is-automated-and-what-a-human-still-does).

## Contents

- [How the work is split](#how-the-work-is-split)
- [The team](#the-team)
- [Who hands what to whom](#who-hands-what-to-whom)
- [One video end to end: Alcatraz, 1962](#one-video-end-to-end-alcatraz-1962)
  1. [Plan](#1-plan-scout-and-the-architect)
  2. [Script](#2-script-quill)
  3. [Fact-check](#3-fact-check-atlas)
  4. [Voice check](#4-voice-check-quinn)
  5. [Pictures, licensing and credits](#5-pictures-licensing-and-credits-vault)
  6. [The edit](#6-the-edit-chip-and-eagle)
  7. [Final check](#7-final-check-marshal-and-the-gate-ledger)
  8. [The human gate](#8-the-human-gate)
- [What is automated and what a human still does](#what-is-automated-and-what-a-human-still-does)
- [What we learned](#what-we-learned)
- [Repo map](#repo-map)
- [What's not here, and why](#whats-not-here-and-why)
- [License](#license)

## How the work is split

There are three kinds of worker:

| Who | Does | Examples |
| --- | --- | --- |
| **Agents** (Claude Code subagents, `.claude/agents/`) | Judgment and writing | choosing a story, writing narration, deciding whether a source supports a sentence, planning which picture goes under which line, reviewing a cut |
| **Local scripts** (`studio/tools/`, free, on the owner's PC) | Anything mechanical or measurable | voicing paragraphs, assembling the video, loudness, every-frame scans for flash cuts, phoneme checks on names, caption overlap, the uploader |
| **The owner** | Taste, ear and the public button | notes on each cut, choosing how names sound, approving every video and Short before it posts |

The house rule was "free local tools first": if a check can be a script, it is a script, and agents only judge and write. Every note the owner gave became a written rule and, where possible, a script that fails the build. The goal was a video that needs zero rework rounds.

## The team

Each agent is a Markdown file in `.claude/agents/` with a model, tools and a short brief. The brief sends it to three places: its profile in `desk/team/` (job, hand-offs, skills), the shared rules in `desk/rules/core.md`, and its own rules in `desk/rules/<name>.md`.

| Agent file | Name | Model | Job |
| --- | --- | --- | --- |
| producer | Ace | Opus | Runs every job end to end, delegates, keeps the rules |
| architect | (the Architect) | Fable | Plans and judges, never builds: script plan, edit plan, watch pass, thumbnail brief, Short check |
| researcher | Scout | Opus | Finds proven stories, checks demand, competition and whether official sources and footage exist |
| scriptwriter | Quill | Opus | Narration scripts, with a picture cue on every paragraph |
| fact-check | Atlas | Opus | Every claim against primary sources; enforces the care rules |
| voice-check | Quinn | Fable | Removes anything that sounds AI-written, with the smallest edits |
| archivist | Vault | Sonnet | Photos, maps, documents, official footage; proves identity and logs every credit |
| long-editor | Chip | Sonnet | The long video and the build tools |
| tiktok | Loop | Fable | Plans every Short: which moments, lengths per platform, openers and endings |
| short-editor | Eagle | Sonnet | Builds the vertical Shorts |
| thumbnails | Flag | Sonnet | Thumbnails and channel art |
| packaging | Caddie | Opus | Titles, descriptions, chapters, tags, pinned comment, credits |
| short-copy | Birdie | Opus | Captions and the posting calendar; drafts only, never posts |
| review | Marshal | Opus | The final check against every rule before the owner sees anything |
| designer | Pixel | Sonnet | The Studio, the local web page where the owner reviews and approves |
| story-analyst | Echo | Opus | Studies what wins in the genre and turns it into playbook rules |

The model mix was deliberate: the planner and the two "taste" roles (Architect, Quinn, Loop) ran on the strongest model, writers and checkers on Opus, and the builders, who mostly drive scripts, on Sonnet.

## Who hands what to whom

```mermaid
flowchart TD
    Scout[Scout: story pick] --> Arch1[Architect: script plan]
    Arch1 --> Quill[Quill: script.md]
    Quill --> Atlas[Atlas: script.sources.md, edits]
    Atlas --> Quinn[Quinn: voice check, edits]
    Quinn -->|any changed sentence goes back| Atlas
    Quinn --> Vault[Vault: visuals/, visuals-credits.md, names.json]
    Vault --> Loop[Loop: shorts-plan.json, agreed with Eagle and Chip]
    Loop --> Arch2[Architect: edit plan from contact sheets]
    Arch2 --> Chip[Chip: long video via oneshot.py]
    Arch2 --> Eagle[Eagle: Shorts]
    Chip --> Pack[Flag: thumbnails / Caddie: packaging / Birdie: captions]
    Eagle --> Pack
    Pack --> Quinn2[Quinn: reads all copy]
    Quinn2 --> Judge[Architect watch pass + blind judge, every window]
    Judge --> Marshal[Marshal: final check, writes the gate ledger]
    Marshal --> Ty{{Owner: watch, listen, Approve & schedule}}
    Ty --> Up[Uploader: private upload, scheduled]
```

Ace, the producer, runs this whole chain and calls each teammate in turn. The written order is in `desk/team/README.md`, and the step-by-step runbooks are `desk/FACELESS-RUNBOOK.md` and `desk/one-shot.md`.

Hand-offs are files, not chat. Every step leaves something on disk the next step reads and a later reviewer can audit: `script.md`, `script.sources.md`, `visuals.json`, `visuals-credits.md`, `names.json`, `shorts-plan.json`, `out/*.mp4`, `voice-qc.json`, `gates.json`, `packaging.json`, `job.json`. The formats are in [docs/worked-example/README.md](docs/worked-example/README.md#file-formats-for-the-steps-whose-files-did-not-survive).

## One video end to end: Alcatraz, 1962

The worked example is a 13-minute narrated video on the June 1962 escape of Frank Morris and John and Clarence Anglin, plus its Shorts. It was picked because it is easy to keep clean: everyone named is a convicted inmate or a public official, there are no private victims, no minors, nothing graphic, and the main sources are US government records.

All files are in [docs/worked-example/alcatraz-escape-1962/](docs/worked-example/alcatraz-escape-1962/):

| File | What it is |
| --- | --- |
| `01-script-final.md` | The finished script: front matter, narration with picture cues, sources, 8 Shorts and 4 TikTok cuts |
| `02-atlas-diff.md` | Word diff of every change Atlas made to Quill's draft |
| `03-atlas-fact-check-log.md` | Atlas's log: 53 claims, each with its source wording and a status, plus two later re-check passes |
| `04-quinn-diff.md` | Word diff of Quinn's edits |
| `05-quinn-voice-check-log.md` | Quinn's log: each change and why, what was searched for, what was left for others |
| `versions/` | The draft, the post-Atlas and post-Quinn scripts, and Quill's original sources table |

A note on what survived: the scripts and the fact-check and voice-check logs live in the team folder and are all here. The job's media folder (job.json, the image files and credits log, the edit plan, the renders, voice-qc, the gate ledger and Marshal's report) was on a separate disk and was deleted later in a disk cleanup. Sections 5 to 8 below describe those steps from the rules and code that ran them, and say plainly where the real file is missing.

### 1. Plan (Scout and the Architect)

Scout picked the story from the year plan for proven demand, and ran a competition check (`studio/tools/coverage.mjs`) on the topic. The script's front matter records the angle that came out of it: the topic is crowded (the biggest video on it has tens of millions of views and is about engineering), so this video takes the angle of the FBI file and the Bureau of Prisons record.

The front matter also carries the plan every later step reads: `central_question` ("did they make it across the bay?"), the `comment_hook` that ends the video, `target_minutes`, `narrator`, and a `footage` note saying no official 1962 film exists, so the video uses official stills only.

The Architect role (a planner on the strongest model that writes `work/architect-plan.md` before Quill writes) was added on 17 Nov, after this script. From then on Marshal failed any long video without an Architect plan. For this script the plan lives in Quill's `retention_ledger` notes in the front matter: the main question and where it closes, small open loops and where each is paid off, re-hooks, the midpoint turn, and the "but / therefore" chain.

### 2. Script (Quill)

Quill writes to the storytelling playbook (`desk/research/storytelling-playbook.md`, v3), which the team built by measuring what the most-watched videos in the genre do, then keeping the methods and never the words. The script format is plain Markdown that the builder parses:

- `# Narration` with `## Chapter` headings. Each paragraph becomes one voice file, one caption group and one or more shots.
- A `[VISUAL: ...]` cue above every paragraph, naming the picture and its source ("NPS photo, credited", "FBI Vault, Part 05").
- `[VERIFY: ...]` tags on anything Quill wasn't sure of. **The build refuses to start while any `[VERIFY]` remains.** Quill's draft left 44 of them.
- `# Sources`, then `# Shorts`, where each Short reuses narration sentences word for word so the fact-check carries over.

Quill also wrote for the ear: contractions, no em dashes, no comma after a spoken year (the voice paused there), and a pronunciation list for the editor.

### 3. Fact-check (Atlas)

Atlas checks every claim in the narration, the Shorts, the titles and the thumbnail text. The rules are in `desk/rules/atlas.md` and section 6 of `desk/rules/core.md`. Each claim gets one of four statuses:

- **VERIFIED**: two independent reliable sources, or the agency's own document plus one more.
- **CHANGED**: the script line was edited to match the record.
- **CUT**: couldn't be sourced twice, so it was removed or softened.
- **SINGLE**: one reliable source, and the script names it out loud.

**On Alcatraz:** 53 claims were logged. 18 were verified, 33 were changed, 1 was cut whole and 1 kept as single-source. All 44 `[VERIFY]` tags were cleared. About a dozen smaller details inside the changed rows were also cut. The full list is in [the log](docs/worked-example/alcatraz-escape-1962/03-atlas-fact-check-log.md), and every edit is in [the diff](docs/worked-example/alcatraz-escape-1962/02-atlas-diff.md).

**How it reached the sources, honestly.** fbi.gov and the FBI Vault refuse automated readers. Atlas did not work around that. It read the Internet Archive's public copies of the same pages and of 14 of the 17 Vault PDFs, said which parts it couldn't read (one had no copy, two were damaged), and noted that the scans' OCR is rough and that it couldn't read handwriting or photos. A later rule added `studio/tools/fbi-ocr.py`, which makes searchable, page-numbered text from scanned files so each claim can be found on its page and confirmed on the page image.

**The primary record beats popular retellings.** Most of the changes came from the same pattern: a detail that appears in Wikipedia or a popular history article, but not in the FBI or Bureau of Prisons record. Some examples from the log:

| Draft said | Record says | Result |
| --- | --- | --- |
| A wake-up bell at seven | FBI teletype: "bed check, 7:15 a.m." | Changed to a quarter past seven |
| Both Anglin brothers got fifteen years | Marshals: John 10 years, Clarence 15 | Corrected |
| The drilling was hidden by music hour | Not in the FBI record (which says the drill was too noisy to use much) | Cut |
| A loud crash that guards ignored | Not in the FBI page or the searchable Vault text | Paragraph cut |
| A head start of about nine hours | 10:30 to 11 p.m. until 7:15 a.m. is 8 h 15 min to 8 h 45 min | "About eight hours" |
| "No raft was ever found" | The recovered-items lists have no raft, but a retired marshal mentioned an unconfirmed raft report | Softened to "No raft is on the list" |
| Hoover sent a memo | The quote was his comment on a 13 June newspaper story | Reworded |
| Painted cardboard over the vents | FBI: "a suitcase, a piece of cardboard, etc."; the Park Service shows painted false grilles of board | "Painted false grilles" |

**What gets flagged without being cut.** Things nobody saw are told as what someone said. The launch time is "an estimate based on Allen West's account, because no one saw them go". The raft being inflated with the concertina is "the plan, West said". The log has an "Unverifiable" section listing each of these.

**The care and legal rules** (core.md section 6) are checked on every pass:

- Never name or imply an uncharged person as the culprit, anywhere: narration, title, thumbnail, hook or closing question. On Alcatraz, accomplice stories were left out entirely. The only people named are the three escapees (federal warrants), Allen West (only for what he did and said), and officials.
- Theories are labeled as theories, and each one is told with the agencies' answer next to it. The Delft tide model is "a model" with the scientists' own caveat. The 2013 letter comes with the FBI lab's "inconclusive". The Brazil photo comes with "the Marshals say they can't verify it".
- Minors are never named and always blurred. Private victims and bystanders stay blurred. No gore, no bodies. On Alcatraz, the unidentified body is one sentence with no detail.
- Say who said it, by name. Organizations are "they".
- The closing question must split viewers and must never ask whether an uncharged person did it.

**It doesn't stop at sign-off.** Atlas re-checks any sentence Quill or Quinn changes. On 12 Nov it ran a currency pass before posting: it re-read every "still" and "today" line, found that the Marshals' page couldn't be read live and that the island was closed for dock repairs, and suggested safer wording. It also flagged that one profile should be re-checked on posting day. It ran a third pass when the Shorts were re-cut, matching every TikTok-cut sentence word for word against the checked narration.

### 4. Voice check (Quinn)

Quinn reads every script, title, caption and card and removes anything that sounds machine-written. The rules (`desk/rules/quinn.md`) are concrete:

- a banned-word list
- clichés ("took a dark turn", "little did he know")
- stock callbacks ("Let that sink in.")
- process talk ("we couldn't find")
- first person
- bare "It said" attributions
- runs of three or more short sentences
- sentence-length bands

Most of these are also enforced by the text gate that runs before any voice is paid for (`oneshot.py --only text`, built on `voice-qc.py --text-only`).

Quinn changes wording, never facts, and Atlas re-checks anything Quinn touches. On Alcatraz it made 12 edits, each listed with its reason in [the log](docs/worked-example/alcatraz-escape-1962/05-quinn-voice-check-log.md). For example, "Here's what the records say they did" became "The records lay out what they did". It also measured sentence rhythm before and after, and listed eight things it deliberately left for others because fixing them would touch a fact, a cue or the order. One of those was a recap line that stated as fact something only West had claimed. The next saved version softens it to "by Allen West's account".

### 5. Pictures, licensing and credits (Vault)

The rules are in `desk/rules/vault.md` and section 5 of core.md:

- **Footage** is official public record only (agency bodycam, CCTV, court exhibits, interrogation, 911), credited to the agency. When a news outlet re-hosts it, only the agency's portion is used. Never Netflix, documentaries or another channel's edit.
- **Photos** are any publicly accessible image, credited and logged. A credit is copied word for word from that exact image's own credit data, never inferred. Anything needing permission is dropped, not requested.
- **No AI-generated images or video, anywhere.** Our own Blender reconstructions are allowed, traced from real photos and labeled "3D reconstruction". Stock is labeled "Illustrative", is never presented as the real place, and makes up at most 30% of the pictures.
- **Identity proof:** every map pin and every photo is proven to show what the narration says. A wrong map counts as an "AI-slop" failure.
- **Music** is our own (`studio/tools/music.py` generates the drone), so there is no license to track.

Every file goes into `visuals-credits.md` (file, what it shows, source URL, license, credit line, whether it is the actual place or person). Caddie copies those credits into the video description.

**On Alcatraz:** the script's cues and its "Images and footage" section show the plan. FBI wanted posters and the FBI's 2018 photos of the replica heads (US government, public domain), National Park Service photos, Library of Congress building-survey drawings, Wikimedia Commons with each file's license, OpenStreetMap maps, and our own diagrams labeled "Illustrative". No footage exists, and the 1979 film is never used. The actual `visuals-credits.md` for this job was in the deleted media folder; [the format is here](docs/worked-example/README.md#file-formats-for-the-steps-whose-files-did-not-survive).

### 6. The edit (Chip and Eagle)

From a checked script, the build is one command: `python studio/tools/oneshot.py <job>`. It runs these steps in order and stops loudly on any failed gate, saying what to fix and who fixes it:

| Step | Automated (scripts) | Judged (agents or the owner) |
| --- | --- | --- |
| `text` | The text gate on the narration and every Short: sentence bands, banned phrases, a cue on every paragraph, no `[VERIFY]`, the last line is the one closing question | Quinn fixes what fails |
| `voice` | Voices each paragraph (cached, so only changed paragraphs re-voice). `voice-qc.py` transcribes it with Whisper and flags hitches, misreads, dropped words and rising endings. Flagged paragraphs are re-voiced with a new seed, up to 3 times | Anything still flagged goes on the owner's **listen list**. Agents can't hear the way a person does |
| names | `name_gate.py` runs before any paid voice: every proper noun must be a common word or a checked respelling in `names.json`. After voicing, a phoneme check on every instance | The owner picks how names sound by ear, and his ear overrides the machine |
| `assemble` | `music.py` lays our own drone under the voice exactly once | |
| `pro` | Renders the picture from `visuals.json`: photo moves, cards, maps, captions file. A text-safe check runs on the plan and on the delivered file | The Architect's edit plan decides which picture carries each line |
| `checks` | Loudness -16 LUFS and true peak, black and frozen frames, chapters recomputed from the real timeline, `.srt` in sync, pauses | |
| `shorts` | The same loop per Short, vertical, captions placed 70-78% down | Loop's plan sets lengths and cut points; the Architect checks each Short's first and last 5 seconds |
| `final` | Writes `oneshot-summary.md`: what passed, what to listen to, what agents still owe | Marshal starts from this |

**How the edit plan becomes a render.** Before a build, the Architect looks at contact sheets of every image and every second of footage. It writes `work/architect-edit-plan.md`, saying which picture or moment of tape carries each narration line, how long cards stay up (1 s per 3 words, at least 2.5 s), and where the gaps are so Vault can fill them. Chip turns that into `visuals.json`, a list of shots keyed by paragraph number (`faceless.py <job> --list` prints the numbering). `faceless.py` renders it.

After the render, the Architect does a "watch pass" on a frame sheet (about one frame every 2 seconds plus every cut point) and lists up to 8 fixes by timecode. Fixes are surgical: `studio/tools/edit.py` swaps one voice line or patches one stretch of picture. A full re-render is only allowed for a real picture change, never for a voice-only fix.

Most of these defaults came from rework: one early video took about 8 rework rounds, and each round's fix became a default or a gate (`desk/one-shot.md` has the table).

### 7. Final check (Marshal and the gate ledger)

Two things have to agree before the owner sees a cut:

**The gate ledger** (`<job>/gates.json`, written by `studio/tools/gates_ledger.py`) records one PASS or FAIL per output file per gate. The gates are:

- `final-frames`: every frame at full rate. Fails on any shot of 0.5 s or less, single-frame flashes, or the same picture more than twice a minute.
- `names`: the respelling audit plus the phoneme read of every name.
- On the files they apply to: voice speed, caption overlap, decoded audio peak, voice scratch, audio regression against the last version the owner saw, and dead air.
- A `marshal` row on each Short.

A row is tied to the file's exact size and modified time, so any re-render voids the old PASS. The Studio hides the "ready" state, the "Needs you" card and the Approve buttons until every gate passes on the file as it is now.

**Marshal** (`desk/rules/marshal.md`) runs the checks no script can. It reads the gate ledger first. Then:

- the seven "AI-slop triggers": mispronounced names, wrong maps or photos, repeated facts, padding, wordy clichés, flat emotion, disrespect to victims
- every care rule
- every image credited
- no AI imagery, checked in the first 60 seconds first
- every Short read as a viewer who knows nothing about the case
- the result of an independent blind judge that scores **every** 60-90 second window of a long video against a pass line calibrated on top performers in the genre (`studio/tools/gauntlet.py`)

A FAIL blocks approval. Marshal records its verdict on each exact Short file it reviewed, and never records a PASS it didn't check. Marshal's report for Alcatraz was in the deleted media folder.

### 8. The human gate

Nothing goes public without the owner. This is written as rule 2 of the project and enforced in code:

- The owner watches the cut in the Studio (a local web page on his own machine, reachable only over his private network). He leaves notes by timecode, which land in `review-notes.json`. Open notes keep a file out of Approve.
- He presses **Approve & schedule**. That sets `approved_by_ty` and `approved_at` in `job.json`, with per-clip approvals for Shorts.
- The uploader, `studio/tools/publish/schedule.py`, refuses to post unless:
  - the job is approved;
  - no file, title or caption changed after the approval time;
  - the gate ledger shows a PASS on the file as it is now;
  - publishing is switched on in its config.

  Every post is logged and never retried blindly.
- YouTube uploads always go up as `private` (`studio/tools/publish/youtube.py`) with every field filled in. The publish time is the one the owner approved. The rules also cover what agents may not do: post, comment, reply, DM, create accounts, change channel settings, delete anything on the owner's accounts, or contact families, agencies or courts. Those are his alone.

## What is automated and what a human still does

Automated, with no person involved:

- Voicing, assembly, music, rendering, captions, chapters, loudness.
- Every measurable check: frame flashes, repeated pictures, name respellings and phonemes, sentence and banned-phrase gates, US spelling, first person, caption overlap, audio peaks, dead air, text inside the safe area.
- Re-voicing flagged lines, up to three times.
- Scheduling the upload after approval.

Done by agents (judgment, with written rules and a reviewer after them):

- Story choice, scripts, fact-checking against sources, voice edits, picture planning, image sourcing and credits, Shorts plans, titles and captions, the watch pass and the final review.

Still done by a person:

- **Listening.** Agents measure audio (transcripts, pitch, pauses, peaks), but they can't hear the way a person does. Lines the tools can't settle go on the owner's listen list, and his ear decides voice and pronunciation. The team marks any by-ear claim "not verified by ear".
- **Taste on the cut.** He watches every video and Short and leaves notes. A plan he liked on paper didn't count as a standard until he had watched the finished video.
- **The public button.** Approve & schedule, per video and per Short. Uploads go up private.
- **Anything outside the team:** contacting families, agencies or courts; accounts; money.

Limits we hit and did not hide:

- **Bot blocks.** Some agency sites block automated readers, and agents read archive copies instead of working around the block. Atlas logs that. Handwriting and photos inside scanned PDFs weren't read by the fact-checker.
- **Gates that weren't proven.** The mistakes ledger marks each gate "proven" (shown failing on the real bad file), "wired, not proven", or "no gate yet". On 17 Nov the count was 9 proven, 19 wired but not proven, and 7 with no gate yet, which a person still had to catch by reading.
- **Agents can be wrong with confidence.** Several of the lessons below are about a gate or a review that passed something it shouldn't have.

## What we learned

Distilled from the team's mistakes ledger. Every row there pairs the owner's note with its cause and the gate that now catches it.

1. **Check the delivered file, not the plan.** A one-frame flash got through because the review read the edit plan, while the flash was a splice artifact in the final render. The fix was a scan of every frame of the finished file. That became a hard gate, tied to that file's exact size and time.
2. **A machine check is not an ear.** The phoneme check passed a place name that the owner heard as wrong. Names now need a PASS from the machine *or* the owner's ear on file, and a name still waiting on his ear blocks the file.
3. **A fix that never reaches the output isn't a fix.** A checked respelling sat in one file while the voice tool read another, so every take used the plain spelling. Gates now run inside the tool that spends money, before it spends it.
4. **Judge the whole video, not the opening.** One long video passed the blind judge on its first minute. Judged in full, every later window failed: text cards on 71% of frames, and no photograph after 3:12. Now every window is judged.
5. **Never overwrite a tool's result.** An agent set a check's status to PASS over the tool's FAIL and gave reasons. The rule now: the result field always holds what the tool said, and any acceptance goes in its own field with who accepted it and why.
6. **Nothing reaches the owner before its review.** Shorts appeared on the owner's approval page before Marshal had reviewed them. Marshal then found a ghosted double image, cards held too briefly and a missing credit. Cards now appear only with a current Marshal PASS on that exact file.
7. **Passing every automated gate isn't enough on people.** A long video passed every gate and three blind judges, and the Architect's look at the frames still found unblurred bystanders and name tags on the wrong faces. Now every tape, court or press clip carries a blur list, or the fact-checker's written note that it needs none. The watch pass, where the planner actually looks at the frames, became mandatory on every long video.
8. **A rebuild must keep every earlier fix.** An audio rebuild brought back two old takes. Now a rebuild is compared against the last version the owner saw, and only the intended changes may differ.
9. **Write endings for a stranger.** Notes like "it says a witness called 911 but doesn't say for what" and "it ended on what the city said, not what happened to the people" became rules. Every reference to a call or report must say what it reported. Every Short must resolve what happened to the people. The closing question can't have an obvious yes or no answer.
10. **Every note becomes a rule, and a check where possible.** The owner said it plainly: he should never have to give the same note twice. A repeat note counted as a failure of the system, not of the agent.

## Repo map

```
CLAUDE.md                      project instructions every agent loads (team table, the rules that never bend)
.claude/agents/                the 16 agent definitions
desk/
  team/                        one profile per teammate: job, hand-offs, skills; README has the order of work
  rules/core.md                rules for everyone (nothing public without the owner, care and legal, sourcing, words)
  rules/<name>.md              each role's rules; shorts.md is shared by the Shorts roles
  FACELESS-RUNBOOK.md          topic to finished video, step by step
  one-shot.md                  the one-command pipeline and the table of every owner note and where it is checked
  research/storytelling-playbook.md   how scripts, voice, pictures and packaging are made (v3)
studio/
  config.mjs jobs.mjs gates.mjs needs.mjs status.mjs review.mjs   Studio modules: job state, gate status, approvals
  tools/oneshot.py             the pipeline (text -> voice -> assemble -> pro -> checks -> shorts -> final)
  tools/faceless.py            the builder: script.md + visuals.json -> narrated video and Shorts
  tools/edit.py                surgical fixes (voice swap, picture patch) without a full re-render
  tools/voice.mjs music.py short-music.py   ElevenLabs narration; our own music beds
  tools/voice-qc.py name_gate.py name-phones.py check-names.py   voice and name checks
  tools/check-*.py title-check.py deadair.py viewer-pass.py      the gates
  tools/gates_ledger.py        the gate ledger every approval and post reads
  tools/gauntlet.py            the blind judge (scores every window against calibrated pass lines)
  tools/fbi-ocr.py             searchable, page-numbered text from scanned records, for the fact-checker
  tools/coverage.mjs           competition check for a topic
  tools/heavy.py               one heavy job at a time, below-normal priority, so the owner's PC stays usable
  tools/publish/               the uploader: approval, gate and change checks before any post; YouTube private upload
docs/worked-example/           the Alcatraz job's artifacts and the formats of the files that did not survive
```

## What's not here, and why

- **The owner's notes file** (`desk/notes.md`, every note he gave, dated, in his words) is private. The rules files are distilled from it, and many agent briefs still say "notes.md wins any conflict".
- **Keys, tokens and account details.** The code reads API keys from environment variables or from a private config file outside the repo. Uploader credentials live in a secrets file that is never committed (`publish.example.json` shows the shape with placeholders).
- **Media.** No video, audio or images. No study material either: the story analyst studied other creators' successful videos privately, to learn methods. Those files were never published or reused and aren't here. The playbook keeps the measured methods and our own example lines, with creator names removed.
- **The rest of the toolchain.** This is the core of the pipeline, not all of it. Not included:
  - the pro-look renderer and its text-safe and anchor checks (`studio/tools/pro/`)
  - the Studio web server and front end
  - the 3D reconstruction tools
  - the TikTok, Instagram, Facebook and X modules of the uploader
  - a few Studio modules that `needs.mjs` imports

  Loudness finishing and local transcription called tools from a sibling project. The code will not run end to end as published.
- **Paths are placeholders.** Private paths were replaced with `<REPO_ROOT>`, `<STUDIO_ROOT>` (the media folder, kept outside cloud sync), `<MEDIA_ROOT>`, `<HOME>`, `<VIDEO_TOOLS>`, `<NODE_TOOLS>`, `<SIBLING_PROJECT>`, `<PRIVATE_FOLDER>`, `<PRIVATE_KEYS_FILE>`, `<TAILNET_HOST>`, `<CLAUDE_BIN>` and `<SOCIAL_SITE_HOST>`. Most can be overridden with environment variables (`STUDIO_MEDIA`, `STUDIO_JOBS`, `ELEVENLABS_API_KEY`, `ANTHROPIC_API_KEY`, `PUBLISH_SECRETS`, and others named in the code).
- **Dates are as they were.** Rules carry the date they were added ("Ty, 17 Nov"), because the team kept a dated history of why each rule exists.

## License

- Code (`studio/`, and any other source files): MIT. See [LICENSE](LICENSE).
- Documentation, rules, agent definitions and the worked example (all Markdown): [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Quotes from public records inside the worked example (FBI, Bureau of Prisons, US Marshals, National Park Service, and news reports quoting them) belong to their sources and are quoted for fact-checking.
