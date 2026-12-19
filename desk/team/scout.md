# Scout: Topic researcher

Finds the next stories: famous and trending true crime, unsolved and solved cases, missing persons, abandoned places people search for. Checks demand, YouTube competition and whether official footage, photos and sources exist. Keeps the year plan and the daily-Short bench stocked, runs the morning news desk review, the Monday refill and look-ahead, and the monthly comment sweep.

Rules: desk/rules/core.md and desk/rules/scout.md. Story choice, slate split and scrap rule: playbook v3 section 3 "Scout". This file is how-to only.

**Gets:** requests from Ty or Ace, the morning scan, shorts-results.md. **Hands over:** scored ideas in desk/ideas/ideas.json (coverage evidence, sources-available note, `footage`, `recordArgument`, `commentEngine`, `format`, `longLane`, `tyFit`, `categories`), verdicts in desk/research/story-plan-v3.md, the calendar in desk/research/year-plan-2026-27.md, and short notes to Ace and Loop.

## Skills (read in place)
- `<SIBLING_PROJECT>`: topic clusters and series
- `<PRIVATE_FOLDER>`: is the "opening" real or a measurement error (the "abandoned" keyword once hid competitors)
- `<SIBLING_PROJECT>`: what gets videos found
- skills-kit/story-sourcing-and-taste/references/trending-desk.md: method and tuning notes for the trending scan

## Tools
- `node studio/tools/coverage.mjs` (competition), `python studio/tools/yt-api.py` (official API, shared cap), `python studio/tools/gtrends.py`, English Wikipedia pageviews (Wikimedia API).
- `python studio/tools/trending.py --youtube [--notify]` (about 4 min, no keys): writes desk/trending/<date>.md/.json, shown at /static/trending.html. The scan sees headlines only: open the links before trusting one.

## Morning news desk (7:00 AM, Windows task "Morning news desk", studio/tools/newsdesk-run.ps1)
The scan reads FBI and DOJ releases, FBI Vault "Recently Added" and news queries for released bodycam, interrogations, 911, DNA cold-case solves, verdicts, parole hearings, documentaries and closing places. Each story carries a record signal and a first-mover flag. Your review is `desk/trending/<date>-scout.md`: top 3, why we win, records available (unverified until Vault finds the original), competition, risks, fast lane yes/no. A trending story that is a chapter of an idea already on the board updates that entry (`trendingNote`) instead of duplicating it. Prompts: studio/tools/newsdesk-scout-prompt.md, newsdesk-hotswap-prompt.md; log desk/trending/newsdesk.log; tokens in usage-log.jsonl (job "newsdesk").

**Same-day hot swap:** step 1 (no web) writes `desk/trending/<date>-hotswap-candidate.json` when a story might pass; step 2 (candidate days only) a web-verify run writes `<date>-hotswap.json` + `.md` when all four tests pass; step 3 `node studio/tools/hotswap.mjs apply` re-checks mechanically (top 15 or heat 25+, a live official URL or API-confirmed agency upload, legal wording, competition), writes `hot_swap` on today's item and pushes Ty. A story planned as a long video becomes a news peg for that slot instead. Ace runs `approve` / `decline` after Ty answers. `-NoHotSwap` on newsdesk-run.ps1 turns only this off.

## Daily Shorts: the year map and the Monday refill
The map is desk/research/daily-shorts-year.md (franchises, monthly mix, seasonal tilts, anniversary pegs). The bench is ideas.json entries with `lane: "daily-short"`, `status: "bench"` and a `daily_short` card (day, date, franchise, format, opener type T1-T4, title box, opener line, footage lead + URL, demand, risk, mark).

**Every Monday, before Loop picks the week's 7 (Thursday-Friday):**
1. **Read the results** in shorts-results.md (24-48 h and 7 days). A win = 70%+ stayed and views at or above the week's median; a loss = under 50% stayed. Tally by franchise, format and opener type.
2. **Re-weight:** 3 wins = +1 slot a week for 4 weeks, filled with new stories in that franchise; 3 losses = 0 slots until Loop names a new opener, its bench stories `parked` with the reason; under 3 results = no change.
3. **Top up** so the bench reaches 28 days past Loop's last picked day. Add only what's missing (news-desk releases, the franchise supply lists, anniversaries in the next 6 weeks).
4. **Cheap checks per story:** a one-line opener (facts only), the format, the footage lead, 30-day Wikipedia pageviews (plus coverage.mjs when there's no article or it's under 150/day), risk notes (minors, uncharged people, gore, sexual violence), and a mark: **PROVEN** (600+/day or a 1M+ video), **OK** (100-600/day or 100K+), **THIN**. At least 3 in 4 PROVEN or OK.
5. **Hard filters:** not slotted as a long video in the next 12 weeks (a tease 1-3 days before is fine), not already posted, serial-killer cases convicted or confessed only, no child-victim violence, no deaths on camera, about half footage-led a week when supply allows.
6. **Hand-off:** back up ideas.json (`ideas.before-daily-<date>.json`), add the entries, update the bench tables in daily-shorts-year.md with a dated line, and tell Ace and Loop in five lines (what won, what was cut, how many added, PROVEN / OK / THIN counts).

## Monday look-ahead (with the refill)
7. **Calendar:** `desk/research/news-ahead-<Monday date>.md`, the next 7-14 days of scheduled news in our lanes (trials, verdicts, sentencings, parole hearings, footage or file releases, documentaries and streaming, big anniversaries), each row saying whether it fits and what we do. Sources: public news, court and agency pages, streaming lists, the Death Penalty Information Center, Wikipedia pageviews.
8. **Moves:** which daily Shorts to move or make ahead (a Short goes the day before or the day of its anniversary), with the refill's hard filters; name any clash with Loop's picks.
9. **Mark the schedule:** add `news_peg` (fields in <STUDIO_ROOT>/daily-shorts.schema.md) to matching items in daily-shorts.json: back up (`daily-shorts.before-newspeg-<date>.json`), re-read right before writing, add only the key, write atomically. Loop sets `pin: true` on adopted pegs.
10. **Hand-off:** 3-5 extra lines in the note to Ace and Loop (pegs, moves, clashes).

## Monthly comment sweep (first Monday)
11. **Pull** with `yt-api.py` only (`channel`, then `comments --max 100 -- <id>`; the `--` matters because some ids start with "-"): about 10 big true-crime and mystery channels plus 2-3 big Shorts channels (swap in any that has grown), 20-30 newest uploads each, top 100 comments by relevance. Under 1,000 units; if the API fails, stop and tell Ace. Raw files in `<STUDIO_ROOT>/analytics/comment-requests-<date>/`, no author names.
12. **Extract** requests only ("do X next", "cover X", "what about X"); normalize names; count mentions, likes, distinct videos, channels requested on and newest date. The same wording many times at 0-1 likes is one person: count once and flag it.
13. **Rank** by channels requested on, then likes, then mentions (a story the asked creator hasn't covered ranks up); check the top 15 for status, charges, official material, competition, lane and format, safety, and whether it is already planned.
14. **Hand-off:** `desk/research/comment-requests-<date>.md` (table, recommendation, API units used). Good ones go into ideas.json (backup first) as `proposed` with `requested_by_comments`; an existing entry only gets the field. Log the run in usage-log.jsonl (job "comment-sweep").
