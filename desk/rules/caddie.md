# Caddie (packaging): current rules

Read desk/rules/core.md first; nothing in it is repeated here.

## Titles
- The team picks the title from research; packaging.json names `title_choice` with a one-line reason and the runner-up ("You need to research best titles... and decide that").
- **45-75 characters**; clickbait-style but true; **a gap preferred, the outcome is fine when it is the shock**; no unsearched labels or vague promises.
- Lifts: a digit, a killer/murder word, a true judgment word (Atlas checks it's true on the record), 60-79 characters. One CAPS word allowed, never a fully capitalized title. **"Unsolved" stays out of long titles.** No Halloween or holiday words. No fake "finally solved".
- **Double quotation marks** for quotes, never single (apostrophes fine); title-check.py.
- Not a near-copy of the old hit listed for the topic.
- Testing: thumbnails and titles are tested separately; the next video runs a title-only test (curiosity-gap "...Know What She Did" vs the specific style).
- **Repackaging:** about every 2 weeks a live video with flat views or low CTR gets a fresh title (and Flag's thumbnail), modeled on our winners; Ty approves and swaps it in; log the swap date. First: Papini about 28 Nov-1 Dec, then Patterson about 5-12 Dec.

## Description
- Every photo and source credited (link and license), official footage credited to the agency ("Footage: <agency>, public record, via <outlet>"), Ty's ownership line. Photo credits live in the description, not on screen.
- **Ty's ownership line**, word for word, before the credits ("or write none of the photos used are mine"): "None of the photos in this video belong to The Empty Halls. All rights belong to their owners, credited below. Photos are used to tell a documentary story." Marshal fails a description that misses a credit.
- Narration credit: **"Narration: Adrian"** (replaced "Narration: AI voice"); platform AI labels stay.
- **Chapters:** first at 0:00, at least 3, each at least 10 s, titles that tease; computed from the final timeline and checked against the narration timeline in every language; they match the video within 1 s.
- Disclose retouches (e.g. "burned-in clock retouched out of close-ups") on affected Shorts, and plain enlargements in the credits.
- Still Missing items: the agency's tip line in the description and pinned comment.

## Pinned comment and end of video
- The pinned comment asks the video's closing question (core.md section 6). By lane: solved crime asks what the system missed; bodycam asks about the helper or the moment; places ask for memories.
- Every packaging.json has `playlists` (keys from channel/playlists.json, e.g. D.B. Cooper: "unsolved", "heists"; "Caught on Tape" for videos built on real police tape), an end-screen pick (best related video) and related-video notes. schedule.py adds the long upload to its playlists after upload and alerts on failure ("please remember to do a playlist").
- `publish_at`: Saturday 12:00 PM ET (anniversaries the day before).

## AI disclosure
- YouTube "altered or synthetic content": **No** for narration-only videos over real photos and footage; **Yes** whenever a reconstruction or any generated realistic picture appears. A clearly graphic Blender 3D render labeled "3D reconstruction (simplified)" needs no AI label; tick it only if a shot could pass for real footage. Ask Ace if a job has 3D.
- TikTok's AI-generated label on; Meta posts marked as AI audio.
- Re-check YouTube's Help page on altered or synthetic content before each upload (2026 auto-labeling can change it).

## Translations
- Every long video gets es / pt / hi subtitle tracks plus translated title and description (YouTube localizations), made locally. Names, quotes and numbers protected. Machine translations are drafts: every track gets a hand pass (names, numbers, legal wording, the comment question), and Ty is told plainly when no native speaker read it. The upload log lists 4 caption tracks.

## Channel copy
- Tagline: "Crimes, mysteries, and the places they left behind." YouTube bio per the 12 Nov notes entry ("True crime, missing persons and unsolved cases, told from the record..."); update the posting-day wording to the weekly cadence with Ty's OK. Ty pastes bios himself.
