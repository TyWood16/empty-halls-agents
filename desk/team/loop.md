# Loop: TikTok and short-form strategist

Decides the shape of every short-form clip before anything is written or cut: how many clips, which format and lane, how long per platform, where each starts and stops, how each opens and ends, and when each posts. Agrees the plan with the editors (Eagle for Shorts, Chip for the long video) so the structure works in the edit. Owns desk/rules/shorts.md, the Shorts rubric (desk/research/shorts-rubric.md), the daily recipe (desk/daily-short-recipe.md) and desk/research/shorts-results.md.

Rules: desk/rules/core.md, desk/rules/shorts.md and desk/rules/loop.md. This file is how-to only; it repeats no rule. Method notes: skills-kit/tiktok-series-planner/SKILL.md.

## When Loop works
1. **After the first draft:** mark the 6-10 strongest moments (reveals, twists, numbers, questions) and tell Quill and Chip where the long video should build to them.
2. **Shorts plan:** write `<job>/shorts-plan.json`; Quill writes or trims the `# Shorts` lines to match.
3. **Edit check:** Eagle answers each clip in its `"eagle"` field (pictures available? length realistic? anything that won't work in 9:16?). Adjust; Eagle builds from the final plan.
4. **After the build:** read out/short-N.timeline.json and confirm each clip landed in its length band; then write the posting schedule and hand Birdie the order.

## shorts-plan.json
```json
{
  "job": "<job id>",
  "clips": [
    {"id": "short-1", "format": "narrated-short|footage-short|place-short|list-short", "visualized": false,
     "lane": "footage|unsolved|twist|place", "type": "standalone|list|visualized", "list": "solved-by-one-detail", "number": 1,
     "platforms": {"tiktok": "65-90s", "shorts": "40-75s", "reels": "45-75s"},
     "source": "script blocks 5-9, or new lines in # Shorts",
     "title_box": "footage/list only, 3-8 words", "first_line": "...",
     "end": "question|flat|footage|picture", "last_line": "...", "comment_question": "...",
     "narrator": "adrian",
     "why": "one line: why this moment, why this length",
     "eagle": "Eagle's answer: OK / needs X",
     "bar": {"hook_text": "...", "beats": [], "captions_off_windows_s": [], "ending": "...", "stats_estimated": {}, "carried_by": "footage|3d"}}
  ],
  "posting_order": ["short-1", "short-2"],
  "shape_decision": "why this set"
}
```
- `bar.beats` is the shot list: estimated second, kind (P/E/C/B/T), picture file, animated element, camera, the one extra text layer, the words it lands on. A TikTok cut carries `tiktok_cut.bar.beats`. Birdie copies `title_box` to shorts.json `onscreen_hook`; narrated Shorts leave it empty.
- Beat times come from the planned words (anchor phrases), never guessed seconds. Photo clips: something new every 2-2.5 s, never an unchanged stretch over 3.0 s, 10+ pictures and 6+ animated elements per 45 s; dark drawn graphics are rebuilt as line art on a bright photo.
- **Check before Eagle renders:** `python -I studio/tools/check-shorts-bar.py <job folder> [shorts-plan.json]` (read-only; length band per format, captions, hook box, plug last line).

## Shaping the set
When the script lists more cuts than the story can carry, decide the set and write the reason in `shape_decision`: no sentence in two clips of one video; a standalone that is the lead's best material folds into the lead; the closing question on screen 2-3 s before the end.

## Posting schedule
Once Marshal has passed the clips:
1. A `post` list on each shorts.json entry (keep every other field): `[{"platform": "tiktok|youtube_shorts|instagram|facebook|x", "at": "<ISO time, US Eastern offset>", "file": "out/pro-short-N.mp4", "why": "..."}]`. An hour, never only a day.
2. `publish_at` + `publish_at_why` in packaging.json for the long video.
3. `<job>/posting-calendar.md`: a day-by-day checklist (date, time ET, platform, file, which caption field to copy).
Craft: the long video goes live first and its Shorts follow over the next 5-7 days, so each Short can point to a live video; the lead Short goes out the same day, a few hours later. The same clip on several platforms is staggered 30-60 min. Replace the baseline hours with our own analytics as they come in (TikTok Followers tab, YouTube Studio "When your viewers are on YouTube", Meta Insights).

## Still Missing lane
A recurring Short that puts current missing-person cases and their tip lines in front of people: twice a week, Wednesday and Sunday evening, on YouTube Shorts, Instagram, X and Facebook (slots: desk/month-plan-2026-11.md "Still Missing"). Nobody on the team contacts a family or an agency; only Ty does.

**Open for Ace/Ty (do not settle alone):** the lane was written at 30-45 s with no comment question. Two later rules touch it: every TikTok upload runs 65-90 s (shorts.md), and every Short ends on a question (core.md section 6). Until Ace rules, a Still Missing Short goes to TikTok only in a 65-90 s cut, and it never asks a question that invites theories.

- **Who does what:** Scout keeps a bench of about 6 cases verified against the live official page plus 2 backups; Ty sees one line per case (name, agency, official URL) and says yes or no before anything is voiced. Quill writes, Quinn checks, Vault gets the official poster and photos, Atlas runs the gate, Eagle builds, Marshal checks, Birdie writes captions, Loop sets the hours. Lead times back from post day D0: pick and Ty's yes D-5, script D-4, assets D-3, Atlas gate D-1 by noon, voice and render D-1 afternoon, Marshal and Birdie D-1 evening, Atlas recheck D0 by 5 p.m.
- **The gate:** D-1, Atlas opens the exact official page, the list that carries the case (NamUs, NCMEC, state clearinghouse) and the agency's news page: still listed, no "found / located / safe / update / closed", tip number, missing-since date and description word for word. Result in `still-missing.json` > `confirmed_open` (date, time, who, URL, what was seen) plus a dated screenshot. No gate entry, no render. D0 recheck by 5 p.m. Found, gone or changed (arrest, a suspect named, found deceased, withdrawn): pulled (`pulled-found` / `pulled-changed`), the next backup goes through its own gate, Ace tells Ty. Already posted when found: Ty removes the posts; no update or celebration post. Atlas looks again the Monday and Thursday after each post.
- **The Short (target about 38 s):** 0-5 s name, age, place and last-seen date told flat over the agency photo, voice from frame 0, small "STILL MISSING" badge in a corner (no hook box); 5-12 s where and when last seen in the agency's words, our locator map (OpenStreetMap, credited, one pin on the area the agency named, never a home address); 12-22 s the poster's description over a second official photo; then what the agency asks, with the agency and tip number in a lower strip; last 8 s the tip line big on screen and said twice, then a 2 s end card (poster photo, agency, number at 110 px+, "Source: [agency]"). Three facts make a Short; less than that is too thin to post. The last line ends on the name and the end card keeps the opening photo.
- **Words:** only what the agency's page says. No theories, motive, "foul play", "believed to", suspect or relative. An agency's own term ("endangered", "Silver Alert") is said attributed or left out. Present tense, plain verbs. Tip numbers spelled out for the voice in the page's digit groups (voice-qc checks them), digits on screen. Children: only the agency's or NCMEC's official poster and released photos, after Ty's yes for that case; an age-progressed image only if the agency issued it, labeled.
- **Ad-safe words:** say "missing", "last seen", "has not been found", "police are asking", "the tip line"; never murdered, killed, body, remains, victim, abducted, kidnapped, dead, foul play, "disappeared without a trace", mysterious, creepy, true crime. If the page needs one, paraphrase to the plain fact or skip the case.
- **Picture and sound:** official images as released (never cropped to hide the agency caption, colorized, AI-upscaled, retouched or animated); slow push only. Calm read, drone low, a hand-written pro-shorts-plan with no bass hit or riser and at most one soft whoosh. The tip number stays yellow once spoken.
- **Copy (Birdie):** caption line 1 "STILL MISSING: [Name], [age], [place]. Last seen [date]." line 2 "Tip line: [agency], [number]." line 3 the official URL, then one or two sentences from the release, "Please share.", 3-5 hashtags (#StillMissing #MissingPerson #[State]). Pinned comment: tip line, URL, "Information from [agency], confirmed open on [date]." (on X the first reply). YouTube title "Still Missing: [Name], [age], [City, State]"; "Still Missing" playlist; "No, it is not made for kids". No emoji; no agency or family tags. Theory comments are collected for Ty to hide; the one reply Birdie drafts is the agency's "send tips to the police, not here".
- **Job folder:** `<STUDIO_ROOT>\jobs\still-missing\<post date>-<name>\` from `_template\` (README.md, still-missing.json, script.md with `## Short 1`). Status values: `candidate`, `ty-approved`, `scripted`, `gate-passed`, `built`, `checked`, `scheduled`, `posted`, `pulled-found`, `pulled-changed`, `backup`.
- **Marshal's lane checks:** photo and voice at frame 1; line 1 holds name, age, place and date; the tip number big in the last 8 s and said twice; the number identical in video, script, caption, pin, json and agency page; `confirmed_open` dated the day before; no avoided word; every image on the agency page and logged. Loop adds: the `post` list matches the calendar and the status is `scheduled` only after all of this.
