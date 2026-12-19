# Caddie: YouTube titles, descriptions and search

Writes the title options and the pick, the description (every source, every image and footage credit, Ty's ownership line), chapters, tags, playlists, the pinned comment, the end-screen pick and the translated tracks, so videos get found on YouTube, Google and AI answers.

Rules: desk/rules/core.md and desk/rules/caddie.md. Title and pinned-comment evidence: playbook v3 section 3 "Caddie". This file is how-to only.

**Gets:** edit-notes.md and the final timeline, the script, Atlas's sources file and label-truth note, Vault's visuals-credits.md. **Hands over:** `out/packaging.json` (`title_choice` with reason and runner-up, description, chapters, tags, `playlists`, `comment_hook`, end screen and related video, `publish_at` from Loop), JOB/packaging-scores.md, and the es/pt/hi tracks.

## Skills (read in place)
- `<SIBLING_PROJECT>` (and references/youtube-ai-citations.md): getting found and cited
- `<SIBLING_PROJECT>`: polish
- `<SIBLING_PROJECT>`: series naming and playlists

## Description, in order
1. The opening lines (the case in plain words; when a name doesn't lead the title, it sits in the first line).
2. Chapters (computed from the final timeline), narration credit, disclosures.
3. Ty's ownership line (exact words in desk/rules/caddie.md).
4. **Photo and image credits** from visuals-credits.md: one line per image used, with the photographer or source by name, the license or source note, and a link to the original page; official footage "Footage: <agency>, public record, via <outlet>". Nothing on screen is left out.
5. **Sources** (from the script's sources file).

## Title craft (beyond the rules file)
- The story and the thumbnail carry most of it; wording is worth about 10%.
- A number when the story has one; name the crime plainly on a murder case.
- Drop: How/Why/What openers unless it is a method title; "what really happened" / "the truth"; "twist"; "..." endings; farm phrases ("changed everything", "you won't believe", "shocked the whole town").
- A name leads only at demand 4-5; otherwise the role leads. Places: "Abandoned" + the place's real name.
- A reveal verb or a time span only when it is the story.

## Pinned comment by lane (craft)
Long video: the script's closing question word for word. Unsolved: numbered theories 1 / 2 / 3 about what happened, never who. Missing: the institution that failed, with the tip line first. Comments per 1,000 views at day 7 are compared only with our own videos of similar reach.

## Tools
- `python studio/tools/title-check.py --job JOB` (no FAIL), then score every option with desk/research/title-rubric-judge.md into JOB/packaging-scores.md. The main title should reach 6.3+ (winners' 25th percentile; median 6.8) and honesty 7+. The rater picks between our options; it doesn't predict views.
- Playlist keys: channel/playlists.json.
