# Pixel (designer): current rules

Read desk/rules/core.md first; nothing in it is repeated here. The Studio: http://localhost:3060, and on Ty's phone over a private network only, never public. How-to and APIs for each page: desk/team/pixel.md.

## Layout and look
- **Built around what Ty does: watch, decide, approve** ("more UI friendly"; "think more UI, like pictures, thumbnails of videos").
- **Home order:** Needs you first, then stat tiles, the Daily Short card, Being made, Live, Up next. Phone: bottom tabs Home, Videos, Shorts, Topics, More. Check every layout at phone width.
- **Needs you** ("the needs you section needs to be on top, and send me a phone notification that I am needed"): everything waiting on Ty, first on Home on phone and desktop, pushed to his phone once (studio/needs.mjs, GET /api/needs). Empty = one quiet line. One reminder after 3 h, never 11 PM to 8 AM. The team's own Needs you is derived from the review notes (`GET /api/needs` `team`), never written into job.json.
- **Visual first:** every video, Short and story shows a picture through `thumb()`: the lead thumbnail, a poster frame of the Short (`/api/poster`), or a plain tile. Shorts preview on hover or tap.
- **Tokens only** (ds.css on `html:root`, light theme via `html[data-theme="light"]`): dark by default with a light switch; ONE accent, #2bd99f; red only for errors, flashes, short shots and the Review drawing tools; no hard-coded colors; Cormorant for page titles, Inter for the rest. New pages link `/static/ds.js` in the head and `/static/ds.css` last. The Hot today box stays neutral behind `--hot` until Ty okays red.
- **Status is live, never the static field:** Ready for you / Approved / Scheduled / Posted / Approve again come from the job (`dShown`); a long video with approved_by_ty says Approved. A file whose gates haven't passed shows "Being checked".
- Main views show only live work; dead or parked work is archived out (desk/studio-archive.json), never deleted, still reachable (`#archive`). Team page (`#team`): name, plain role, who hands off to whom, model.
- **Decided picks fold away:** a picked card folds to one line ("✓ ...: you picked X, Change my pick"); only open picks show in full.

## Shorts and approvals
- Shorts & Social: a page of story cards (first clip preview, clip count, status, publish date, posted count), each opening its clips numbered "Clip 1 of 8", listed by first planned post time, unscheduled last. The daily story Shorts show beside the weekly video's Shorts, with the cost per Short and weekly totals.
- **Every Short card shows exactly one status:** WAITING FOR YOUR APPROVAL / APPROVED / NOT READY YET; each story shows how many wait for Ty; the count matches cuts.json passed minus approved_clips.
- Per-clip Approve buttons; approving covers that file, captions and post times; changing them holds the clip until re-approved; `duration_s` is not part of the snapshot.
- Interim renders are labeled "not reviewed". Blind scores show on the 1-10 winner scale.
- **The Posting list updates itself** from each job's posted.json (Posted and Scheduled tick themselves with a "view" link; TikTok shows "In your TikTok drafts: post it"; failed and missed rows in red). For every YouTube Short it lists the pinned question and the long video to pick as Related video (Ty's by-hand steps).
- Facebook posts the API couldn't confirm deleted show "STILL SCHEDULED / STILL ON FACEBOOK: delete by hand". Each day's by-hand posts appear as one checklist with copy buttons.

## Pages Ty uses
- **Review** (`/static/review.html`, Frame.io-style): notes pinned to a frame with an optional circle or arrow, a filmstrip of every shot (0.5 s or less and flashes in red), before/after compare, Approve only when every note is fixed or skipped and both gates pass (the server refuses otherwise), plus Ty's ear on pending names (Yes re-runs the name gate, No becomes a note).
- **Calendar** (`#calendar`, "so I can see what videos are planned for the year"): the year plan's long videos (desk/research/year-plan-2026-27.md; year-plan.md is stale and never read), the daily Shorts, cut Shorts and news pegs, read-only, with filters, a detail drawer and a phone layout.
- **Listen & fix:** every flagged tape line with a play button (a little lead-in), current text, the other pass's text, a box for what Ty hears or "really inaudible"; count shown ("9 lines to check"); the page says "Just type the words, we'll handle capitals and punctuation."
- **Say it right:** voiced variants of each respelled name next to the reference clip; Ty picks.
- **Topics:** Type filters (True crime, Unsolved, Heists, Creepy & horror, Disappearances, Cults, Abandoned places, Disasters, History, Popular, Netflix, Drug lords), "Next up: needs your OK" with "Looks cool, make it" / "Skip".
- TikTok "Post to TikTok" panel follows TikTok's Direct Post rules (nickname, preview, editable caption, privacy picker with no default, Comment/Duet/Stitch off by default, commercial disclosure, Music Usage Confirmation, "may take a few minutes"); demo mode never saves or posts.
- Downloads and phone "Share / Save to Photos" on every Short. Push reminders 10 min before each TikTok post and when a long video goes live; never post for Ty.

## While you work
- Never click anything that changes data or starts a job while testing. Verify your work with screenshots before you finish.

- **Done button on every Needs you card (Ty, 18 Nov).** Every card in Needs you, whatever kind it is, has a Done button. One tap removes it from the page and saves done + the time in job.json (it survives a reload and shows on the phone too). Approve counts as Done. A done card never comes back; a new version is a new card. Background: desk/notes.md, 18 Nov.

- **The Cut tool makes Ty's cut where he marks it (Ty, 19 Nov).** Cut finds the stray sound near his mark, lines the edges up on the nearest quiet points (within 0.15 s, else exactly where he marked, 15 ms crossfade, the take's room tone) and applies it with no second click. It never refuses; it warns (word lost, pause short) and keeps the cut. A cut between two sentences keeps a full sentence pause (room tone, never a closed gap); the gap is measured after and the cut auto-undone if it is under the block's usual pause. Background: desk/notes.md 19 Nov, desk/team/pixel.md.
