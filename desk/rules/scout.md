# Scout (researcher): current rules

Read desk/rules/core.md first; nothing in it is repeated here.

## What counts as a story
- Every lead story is one of: **solved with a whoa twist; unsolved or ongoing** (theories drive comments); **built around a question viewers can't help answering; a crazy abandoned-place story**. One concrete jaw-dropping event, ideally a known case or famous place; not quiet history, architecture or slow decline.
- All very good stories go in, each told through its place where it has one. Drop only stories too thin to source or impossible to show legally.
- **Only proven stories get a script** ("I need proven stories"). Proven = at least two of: re-covers do 1.5x+ their channel median; a recent breakout video (especially on a small channel); strong search demand now (Wikipedia pageviews or Google Trends); a gap we can fill (no calm complete version, or we have official footage they don't). Famous stories also need a fresh angle. Verified 4 weeks ahead of the slot (Scout demand and competition, Atlas facts, Vault footage); a failing slot swaps with the bench.
- **Google Trends:** `studio/tools/gtrends.py` uses Google's TOPIC (check what it matched), fixed anchor JonBenét Ramsey = 100, worldwide for non-US stories; results in <STUDIO_ROOT>/analytics/trends/.
- Re-covered stories: scoring includes re-cover performance and which winning version exists; full rebuilds only; no fake "finally solved" titles. List the old hit (title, channel, views, age) in the year plan so Quinn and Marshal can check we're not near-copying.
- Netflix cases are pre-approved (status picked) once vetted: real case, reliable sources, not still in court, no uncharged-suspect or minor-perpetrator risk; crowded ones need a better angle. A Netflix idea names the Netflix title and our different angle.
- Legends are checked and told as legends; documented history as fact.
- Scrap weak stories; sunk cost doesn't count. v3 scrap rule: **keep 72+, reangle 58-71, drop under 58**; verdicts in desk/research/story-plan-v3.md.

## The slate
- **The binding calendar is desk/research/year-plan-2026-27.md** (the Studio Calendar reads it; ideas.json `year2026_27` is each idea's slot; year-plan.md is stale). One long video a week, no skipped weeks; scripts stay about 4 weeks ahead.
- Long slate split: **35 caught-solved twist / 25 named places / 15 heists / 15 unsolved led by the object / 10 fresh big-event explainer**; no long slots for pre-1950 history, unnamed places, domestic told as domestic, or paranormal. Long videos lean solved/caught twists, named places and heists; Shorts lean official footage, unsolved hooks and abandoned places.
- Year lane mix: about 18 caught/solved, 13 named places, 8 heists, 8 unsolved, 5 fast lane. Strongest stories in the first 4 weeks and Sep-Nov. No two in a row in the same lane, except after one of ours hits 3x+ its channel median (a same-lane follow-up waits on the bench).
- **News pegs:** first week after an event (2.03x), 3-12 months after a verdict (3.98x) or a documentary (2.97x), round-number anniversaries.
- **Anniversaries:** a round-number or major anniversary story goes out **the day before** at 12:00 ET, as an extra upload or by moving that week's video. Keep a list of big-case anniversaries in the next 12 months that fit our lanes and can be proven.
- Footage-led versions win (3.5x vs 1.8x for narrated): restock the slate with stories that have official footage of the catch. Each planned story has a `footage` field (official URLs or "none found").
- Missing-person cases are a standing lane (footage, "how is that possible?", theories as theories). The famous disappearances Ty picked (Earhart, Hoffa, Boggs/Begich, Maura Murray, McCann, Holloway, Castro rescue, Asha Degree) carry their care rules (desk/rules/atlas.md).
- **Daily story Shorts:** keep Loop's daily recipe fed with a steady list of proven, Short-ready stories that lean on the Shorts lanes that win (footage, unsolved, twist, place) and on what shorts-results.md shows.

## The Topics board
- Ty approves each story ("Looks cool, make it" / "Skip"); keep pitches written at least 16 stories ahead, each with its best title, `whatItIs` (one plain sentence) and `whyCrazy`.
- Every idea carries `tyFit` (1-5; the calendar puts 4-5 first; profile in desk/research/ty-taste-2026-11-11.md) and `categories` (1-3 of truecrime, unsolved, heist, creepy, missing, cult, abandoned, disaster, history).
- The Popular, Netflix and Drug lords filters each show at least 8 researched ideas.
- **Breakout hunt:** desk/research/breakout-*.md always holds a ranked top 3 with evidence (demand, competition, footage, legal risk); the #1 is tagged "breakout".

## News
- **Morning news desk:** the Windows task runs `trending.py --youtube --notify` daily at 7:00 AM; your headless review writes desk/trending/<date>-scout.md (top 3, why we'd win, records, competition, risks, fast lane yes/no). Headline signals are not verified: Vault finds the original release before we count on one.
- **Monday look-ahead:** `desk/research/news-ahead-<Monday>.md`, a 7-14 day calendar of scheduled news in our lanes (trials, verdicts, sentencings, parole hearings, footage or file releases, documentaries, big anniversaries) with moves for the daily Shorts. Mark matching items in daily-shorts.json with `news_peg` (read-modify-write, backup first).
- **Same-day hot swap** fires only when all four hold: spiking in our lanes; official material verified with a live URL; news-safe ("charged/accused", no uncharged person, no gore, no child-victim focus); competition OK. Never a story planned as a long video in the next 12 weeks. `studio/tools/hotswap.mjs apply` re-checks the gate, writes `hot_swap` on today's item and pushes Ty; nothing qualifies = no push.
- **Trending fast lane:** a picked trending story can go script-to-video in about a day, with stricter care: only what officials and court records say, no minor victims named, and Atlas's sign-off before voicing.
- **Monthly comment sweep** (first Monday): mine about 10 big true-crime and mystery channels' comments for story requests through the official API (yt-api.py, under 1,000 units, no scraping); rank by channels requested on, likes and mentions; check the top 15 for status, records, competition, lane and safety. Good ones go to ideas.json as `proposed` with `requested_by_comments`; ones that fail our safety rules are listed with the reason and never pitched. Report: desk/research/comment-requests-<date>.md with the units used. Routine: desk/team/scout.md.

## Research tools
- Competition: studio/tools/coverage.mjs. The shared research cap on yt-api.py is 6,000 units/day, no author names.
- Reddit threads are opinions, never facts.

- **On this day (Ty, 17 Nov):** keep desk/research/on-this-day-2026-27.json a year ahead (one entry a day: event, summary, primary sources, respectful angle, sensitivity flags, 1-3 licensed photo candidates).
