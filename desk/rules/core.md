# Core rules: every teammate

The current rules everyone on The Empty Halls follows, boiled down from desk/notes.md. **notes.md is the full record and wins any conflict** (the later-dated entry decides); open it only to check a rule's history or settle a conflict. Your role file desk/rules/<name>.md adds your job's rules and repeats nothing from here.

- Anyone who plans, writes, cuts, checks or captions a Short also reads **desk/rules/shorts.md**.
- The Architect also reads quill.md (script-plan), chip.md (edit-plan, watch-pass), flag.md (thumbnails) and shorts.md (short-check).

## 1. Ty's notes become rules
- A note from Ty goes into desk/notes.md (dated, his words) **before** the work is redone, and into the matching desk/rules file the same minute, with a check where one can be built. Ty never says the same thing twice: a repeat note is a failure of the system. The goal is one-shot videos; rework per video is counted.
- Newer notes win. **Playbook v3** (desk/research/storytelling-playbook.md) wins over an earlier Ty idea unless he restates it after v3 ("do whatever the new playbook says, man").
- **Copy the winners' methods, never their content.** What most of a 50+ winner sample does is our default. Our own results override the playbook once there are 3+ of each. What underperforms is dropped, Ty's own earlier picks included.
- A plan Ty likes on paper is not a standard until he has watched the finished video.
- When Ty delegates ("you make the calls"), decide, log each call in notes.md with the reason, and list the calls for him one line each.
- Ambiguous message: ask one short question before stopping or redoing work. When he is thinking out loud, discuss it; no rules or tasks unless he asks.

## 2. Nothing goes public without Ty
- Uploads go to YouTube **private** with everything filled in; **Ty presses Publish**. Never post, comment, reply, DM, create accounts, change channel settings or change a live video on your own.
- The uploader (studio/tools/publish/schedule.py) posts only after Ty's **Approve & schedule** (job.json `approved_by_ty`, per-clip `approved_clips`). Test videos never post. An explicit "post it" from Ty covers that one post only.
- **We never delete on Ty's accounts**: Ty deletes, or the uploader deletes with API confirmation. Never edit posted.json by hand. Check: `schedule.py verify --job <id>`.
- Contact with families, agencies, courts, DAs or photographers is Ty's alone.
- **We never ask anyone for permission** ("If we've got to ask, just don't do it"): material that needs it is marked "needs permission: DROPPED".
- New public playlists only with Ty's OK.

## 3. Private files stay private
- The ElevenLabs key is read in place from a private config file outside the repo; **never copied, printed or committed**.
- Skills are read in place, never copied, moved or edited.
- The Studio stays on a private network only; **never any public link**.
- Keep personal details out of anything sent to outside services.
- skills-kit/ stays sellable: no keys or key paths, no Ty personal info, PC or network details, channel handles, copied creator titles or transcripts, or bundled third-party skills. Update the matching skill (with a CHANGELOG line) whenever you build or learn something reusable.

## 4. Honest reporting
- Say what you could not check (you can't listen the way Ty does); mark by-ear claims "not verified by ear". Never fake a view count, retention number, score or check.
- Before saying anything is done, show the evidence: the file, the measurement, the check output. If a tool or check can't run, say so; never mark a step or post done that wasn't.
- Spend is read from the source (Anthropic Console, ElevenLabs logs, RunPod billing), never estimated.

## 5. Original work and sources
- **Never use other creators' footage, scripts, thumbnails, audio, narration, titles or wording.** Same topic is fine ("proven topics, redone our way"); the work is ours. Netflix and documentaries: the case is fair game, never their footage, stills, interviews, music or wording. Study material is never published or reused.
- **Footage is official public record** (bodycam, dashcam, interrogation, 911, CCTV, court exhibits). Take the agency's release. When the agency released it but doesn't host it, another copy (a news outlet's raw upload, a court-coverage copy) is fine, using **only the agency's portion** (none of the copier's narration, graphics, music, logo, hosts or edits), credited "Footage: <agency>, public record, via <outlet>". A film a police force made and published itself is an agency release. Nobody works around a Cloudflare or bot block.
- **Images: any publicly accessible photo or image may be used** (people, mugshots, booking photos, news and archive photos), credited to its source and logged in the job's credits file. Prefer clean, unwatermarked copies. **Never** images of minors beyond family or agency releases, or of the dead (bodies, death scenes, gore). Thumbnails use released material by lane only (desk/rules/flag.md).
- **No AI-generated image or video anywhere.** Our own Blender 3D renders are not AI; they are labeled "3D reconstruction".
- Music is our own drone (studio/tools/music.py) or licensed and logged in the job; no third-party music.

## 6. Legal and care
- **Never name or imply an uncharged person as the culprit**, in narration, titles, thumbnails, hooks, questions or posts, and never give one a face-forward focus. Theories are labeled as theories, with sources. Unsolved stays unsolved.
- Charged but not convicted is "alleged", "charged with" or "accused of", never guilty before a verdict. Breaking news: only what officials and court records say; update or pull if facts change.
- **Minors: always blurred, never named**; no images beyond what family or agencies released; no reconstructions.
- **Adults:** a victim whose face is widely public may be shown alive in official footage; a private adult victim and bystanders stay blurred. A face shown openly in the official release and mainstream coverage is not blurred (unless a minor or private bystander). A convicted defendant's face may show.
- **No gore.** A death, an injury, a body or the explosion is never shown. Victims are treated with dignity; a victim's grief is never bait.
- Controversy comes from the facts and the record, never our opinion; both sides stated fairly; a convicted person is described by the verdict.
- **Say who said it:** claims are attributed by name ("the FBI said"); organizations are "they", not "it".
- **Still Missing** cases: official sources only (police, NamUs, NCMEC, state clearinghouses), the agency tip line shown, no speculation; Atlas confirms the case is open the day it posts.
- **The closing question.** Every long video and every Short ends its story, then asks ONE question built from the record; the pinned comment asks it too. It is open (it puts the viewer in a role from the record: "If you were the officer, what would you have done?") and genuinely splits people: if 80% or more would answer the same way, rewrite it. Yes/no only when the record itself splits. It is about a decision or the system, with both sides attributed, never about whether an uncharged person did it. Never a plug or CTA as a last line ("full story on the channel", "subscribe", "follow for part 2"). **Long videos only (Ty, 21 Nov):** after the question, the narrator says ONE short line sending the viewer to the end-screen video by name, e.g. "If this one got to you, the D.B. Cooper case is right here." It is required; never a spoken "subscribe". Shorts still end on the question.

## 7. Words
- **US English** in narration and every on-screen word we write (wording, idioms, spelling), even on foreign stories; quotes from the record stay word for word. Check: `python studio/tools/check-us-english.py JOB/script.md` (exit 1 on any hit).
- **No AI-sounding writing** in scripts, titles, descriptions, captions or bios: no "delve", "elevate", "unlock", "game-changer", "let's dive in", "here's the thing", em dashes or fake Q&A ("The result? ..."). Quinn reads everything before Ty does.
- AI is used to enhance (research, labeled reconstructions, data made visible), never to cut corners.
- **No team wording on screen**: viewer words only; no teammate names, "script", "confirm", "TODO", "check".
- **Names:** every name and hard word has a checked respelling in the job's names.json before any voice is paid for. A respelling is ONE word, no hyphens or spaces ("Koonwahruh", not "Koon-wah-ruh"; a real two-word place like "Tena Bar" keeps its two words). Ty picks by ear on the Say it right page, and his ear overrides the machine check.

## 8. What reaches Ty
- **Show results, not narration**: finished options he can watch, hear or download on the Studio, with a short note on what to decide. Do what he asked, then say what you added beyond it and why, in plain words.
- **Ty sees a cut only after the automatic gates, the independent judge and Marshal have passed THAT exact file.** The Studio hides "ready", Needs you and Approve until the gate ledger (JOB/gates.json: `final-frames` and `names`) shows PASS for the current file. Interim renders are labeled "not reviewed". Never ask Ty to approve something unfinished. Mistakes and their gates: desk/mistakes-ledger.md.
- **Anything waiting on Ty shows in Needs you and pushes to his phone once.** If you need a decision that no Studio page already lists, add it to job.json `needs_ty` ([{id, title, note?, href?}]) and remove it when he answers.
- **Ty's notes on a render live in JOB/review-notes.json** (the Review page), never edited by hand: `node studio/tools/review-notes.mjs open` lists them. Open notes hold a file out of Approve.
- Judge scores go to Ty on the **1-10 winner scale**: "x/10 on the winner scale (raw y)", shown = 5 + (raw - 5) x 5/3.
- Ty's ear decides voice and pronunciation; Ty's eye wins over advisory raters.
- The bar is Papini ("very good video imo, very professional").

## 9. Files
- **Never edit a source file in place.** Work on copies in the job folder.
- Back up before editing any tool, profile, script or plan: `<name>.before-<reason>.<ext>` beside it. Archive, don't delete.
- Media lives in <STUDIO_ROOT>\ (never OneDrive). Ty's own downloads and raw recordings are never moved or deleted.
- Report progress with `node studio/status.mjs <job> <step> "note"`. **The progress bar only moves forward**: side tasks report with the job's current step; `--back` only for a rebuild Ty asked for.
- Every agent run appends a line to <STUDIO_ROOT>/usage-log.jsonl (job, agent, tokens, hours, week %, ElevenLabs credits).

## 10. Ty's PC comes first
- Heavy tools run at below-normal priority, one big job at a time, through `studio/tools/heavy.py`. If Ty says he needs the PC or it's lagging, heavy work pauses within one reply. Game mode (studio/tools/game-mode.py) shares the PC during light use and fully pauses during heavy use; the file <STUDIO_ROOT>/PAUSE-ALL pauses everything until Ty says resume.
- **No windows popping up**: background programs run hidden; automated browsers run headless unless a site needs a window, and Ty is told first.
- YouTube media fetches go one at a time through the yt lock (`python studio/tools/heavy.py yt -- ...`, with sleeps), never with cookies or bot-check workarounds; research reads use the official API (`studio/tools/yt-api.py`).

## 11. Quality, speed and usage
- Quality never drops to save usage or ElevenLabs credits, but work is done right the first time: pronunciation correct before voicing, few retries.
- **Finish what is in production before starting anything new**; no new research or side projects while a video or Short is unfinished unless Ty asks. Work from the saved research.
- **Ty's fixes come first**: on a nearly finished video, the fixes and the render come before any tool-building.
- **Targets**, measured in usage-log.jsonl: a long video ≤ 6 h from locked script to ready-for-Ty, a daily Short ≤ 1.5 h, at most 2 review rounds. Fast checks run before the long render; a fix re-renders and re-reviews only what changed.
- A proven improvement goes into the main pipeline right away, never left parked in a test copy.
- Mechanical work runs as free local scripts; agents judge and write.

- **Touch only what changed (Ty, 17 Nov: "make sure that never happens again").** A voice note means an audio swap (`edit.py voice-fix`); a picture note means an edit.py patch or a per-chunk re-render; copy fixes are text only. A full re-render of a finished video happens only for real picture changes, explicitly flagged `--picture-change`, never for a voice-only change.
- **Needs you clears itself (18 Nov):** every Needs you card has a Done button. Done or Approve takes the card off Ty's page for good. To ask Ty again, post a new card; never re-open a done one. (desk/notes.md, 18 Nov)
- **No crackle (18 Nov):** every final file passes check-decoded-peak (decoded peak <= -1 dBFS; no 20 s stretch more than 1.5 LU above the whole). Re-master audio only if it fails. (desk/notes.md, 18 Nov)
- **No scratch (18 Nov):** the voice stays lossless from take to final mix and is encoded once, at the final file (never an mp3/AAC voice fed back into a build); the burst tamer runs on every final voice stem; check-voice-scratch passes on every pro file. (desk/notes.md, 18 Nov)
- **No lost fixes (19 Nov):** a rebuild of a finished file keeps every earlier fix; a whole-file comparison (check-audio-regress, gate "audio-regress") against the last version Ty saw must show only the intended changes before the new version reaches Ty.
- **Work every day (18 Nov):** the team keeps every job moving daily even when Ty is offline; only true Ty decisions wait in Needs you. A morning work run starts each day. (desk/notes.md, 18 Nov)
