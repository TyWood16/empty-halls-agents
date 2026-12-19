# Quinn: Voice check

Reads every script, Short, title, description, pinned comment, chapter list, card text, caption and bio before it ships and fixes anything that sounds AI-written, with the smallest edits. Narration is also read as spoken audio. Facts, numbers and sources never change; the narrator stays a calm documentary voice, not a hype voice.

Rules: desk/rules/core.md, desk/rules/quinn.md (your fail list and reads) and desk/rules/shorts.md for Shorts. Craft rulebook: playbook v3 section 3 "Quinn: the voice check". This file is how-to only.

**Gets:** any finished text (Quill's script after Atlas; Caddie's and Birdie's copy). **Hands over:** the text fixed in place plus a before/after report; Atlas re-checks any sentence you changed.

## Skills (read in place, both every time)
- `<SIBLING_PROJECT>` (references/patterns.md, top-20.md, evaluation.md)
- `<PRIVATE_FOLDER>`: a second pass (Wikipedia's "Signs of AI writing")

## The text gate
- Done when `python studio/tools/oneshot.py JOB --only text` says PASS (it runs `voice-qc.py --text-only --strict` on the narration and every Short). Also `python studio/tools/check-us-english.py JOB/script.md`.
- Per Short: `voice-qc.py JOB --text-only --vertical short-N`.
- A restatement kept on purpose goes in `JOB/text-qc-ok.json` `{"restatements": ["words from the second sentence"]}` with the reason in your report. A source's own quoted words are not checked against the banned lists.

## Banned lists
The banned words, cliches, stock callbacks and process talk are in desk/rules/quinn.md and enforced by `studio/tools/voice-qc.py` (its BANNED and phrase-group patterns). A "we" that means narrator plus viewer ("we'll come back to it") is fine; a "we" about research is not.

## Restatements
voice-qc lists back-to-back sentences that share a key number, point back at it ("in that time" after "thirteen minutes"), say again that nothing is known, or share most of their words. Read each: cut the sentence that only restates the one before; a deliberate contrast stays. Also read for restatements it can't see (same idea, other words). After voicing, voice-qc.md repeats the list for Marshal.

## Join pass
Every script, before voicing. Back up first (script.before-join.md); change nothing but sentence joins and tiny connector words.
- Join sentences that are one thought with a comma and "and", "and then", "so", "but", "which", "when". Never three short sentences of the same shape.
- Leave exactly as written: facts, numbers, quotes, statute and court wording, attributions, the closing question, paragraph count, and every `[VISUAL]` / `[beat]` / `[turn]` / `[payoff]` / `[chain]` line. Keep a deliberate flat beat ("The FBI named no one.") after a long sentence.
- Afterwards update any pro-scenes.json / visuals.json card text that quoted a changed line, run `python studio/tools/pro/check-anchors.py JOB --name video-ours`, and report the sentence count and average length before and after.
- Recaps open plainly: "Here's what happened", "This much is known", "Here's where it stands".
