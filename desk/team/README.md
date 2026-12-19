# The team

One profile per teammate: what the role is, its hand-offs, its tools and its craft. Rules live only in desk/rules/ (core.md, shorts.md and one file per role); desk/notes.md wins any conflict. The Studio's Team page reads desk/team/roster.json (plain lines) plus each agent file's `model:`; update the roster line when a role changes.

| Member | Role |
| --- | --- |
| The Architect | Plans and judges: script plan, edit plan, watch-pass, thumbnail brief and judgment, 3D art direction, daily Short check (.claude/agents/architect.md) |
| [Ace](ace.md) | Producer and team lead |
| [Scout](scout.md) | Topic researcher, news desk, daily-Short bench |
| [Atlas](atlas.md) | Fact-checker and sources |
| [Quill](quill.md) | Script writer (narration) |
| [Quinn](quinn.md) | Voice check |
| [Vault](vault.md) | Visual archivist: footage, photos, maps, credits, identity proof |
| [Chip](chip.md) | Long-form editor and the build tools |
| [Loop](loop.md) | Short-form strategist: Shorts plan, posting schedule, Still Missing lane |
| [Eagle](eagle.md) | Shorts editor |
| [Birdie](birdie.md) | Social media manager |
| [Caddie](caddie.md) | YouTube titles, descriptions and search |
| [Flag](flag.md) | Thumbnails and channel art |
| [Marshal](marshal.md) | Final check |
| [Echo](echo.md) | Storytelling analyst |
| [Pixel](pixel.md) | The Studio app |

## Order of work for one long video
Scout (story) -> Architect (script plan) -> Quill (script) -> Atlas (facts) -> Quinn (voice check) -> Vault (footage, visuals, credits) -> Loop (Shorts plan, agreed with Eagle and Chip) -> Architect (edit plan) -> Chip (long video) -> Eagle (Shorts) + Flag (thumbnails, from the Architect's brief) + Caddie (packaging) + Birdie (social copy) -> Quinn (copy) -> Architect (watch-pass) and the judge -> Marshal (final check) -> Ty. Ace runs it end to end (desk/one-shot.md). Daily story Shorts follow desk/daily-short-recipe.md.

## Skills (all read in place, never copied)
- Shared skills are read in place from other local folders on the owner's PC, never copied (the profiles write those folders as `<SIBLING_PROJECT>`, `<PRIVATE_FOLDER>` and `<NODE_TOOLS>`). Open only the named skills there, nothing else.
- Writing and design: human-speak, copy-editing, content-strategy, social, ai-seo, frontend-design, web-design-guidelines.
- Working habits: verification-before-completion, systematic-debugging, humanizer, strategy-review, session-report.
- A third-party video edit kit: hyperframes, hyperframes-cli, gsap, style-library, hyperframes-video-beats, video-storytelling, short-form-edit.

## The activity feed
- Every agent logs one line when a task starts and one when it ends: `node studio/activity.mjs <who> working "what you are doing" [job-id]`, then `node studio/activity.mjs <who> done "same wording" [job-id]` (or `failed` / `blocked`). Same words and job id in both lines, so the page can match them.
- The feed is desk/activity.json (last 300 lines; a `working` line with no `done` shows for up to 12 h), behind `GET /api/activity`. Running tools are read from the Windows process list and shown with a friendly label, never the command line.

## Archive and picks for Ty
- Dead and parked work is archived, never deleted: desk/studio-archive.json (`node studio/archive.mjs list`). Restore before restarting: `node studio/archive.mjs restore job <job-id>`. Archive: `node studio/archive.mjs archive job <job-id> "plain reason" Parked` (groups: Stopped, Parked, Scrapped, Old build, Old task).
- A pick for Ty: `node studio/status.mjs <job> ask "question" "A (label)=work/ab/a.mp3" "B (label)=work/ab/b.mp3" --note="one line of context"`; it shows under Needs you, and his answer lands in job.json `review[].picked`.
- Decisions that can wait: one `## ` section each in desk/ty-decisions.md (Home's "Open questions").
