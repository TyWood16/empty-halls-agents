# Worked example: the 1962 Alcatraz escape

One long video (about 13 minutes) and its Shorts, traced through the team. The main README walks through it step by step. This page lists the files and shows the formats of the steps whose real files were lost.

## The real artifacts (alcatraz-escape-1962/)

| Step | Who | File | Written |
| --- | --- | --- | --- |
| Draft script, 44 `[VERIFY]` tags | Quill | `versions/script.1-quill-draft.md` | 11 Nov 2026 |
| Quill's own sources table, before the fact-check | Quill | `versions/sources.1-quill-table.md` | 11 Nov |
| Fact-check log: 53 claims, statuses, what was cut and why | Atlas | `03-atlas-fact-check-log.md` | 11 Nov, re-checks 12 Nov |
| Script after the fact-check | Atlas | `versions/script.2-after-atlas.md` | 11 Nov |
| Every Atlas edit as a word diff | (generated) | `02-atlas-diff.md` | |
| Voice-check log: 12 edits with reasons, 8 items left for others | Quinn | `05-quinn-voice-check-log.md` | 11 Nov |
| Script after the voice check | Quinn | `versions/script.3-after-quinn.md` | saved 12 Nov |
| Every Quinn edit as a word diff | (generated) | `04-quinn-diff.md` | |
| The final script: narration, cues, sources, Shorts and TikTok cuts | Quill, then the whole team | `01-script-final.md` | 12 Nov |

Between the voice check and the final script there were more passes, each saved as a backup in the original folder:

- a paragraph reorder
- a "join" pass that merged short sentences with "and", "but" and "so", after the owner noted that two short sentences in a row sounded robotic
- an attribution pass ("say who said it")
- a pass turning organizations from "it" into "they"
- a re-sync of the Shorts to the joined narration

Atlas re-checked each one: see "Currency pass" and "Shorts re-sync check" at the end of the fact-check log.

## What did not survive, and what it would have held

The job's media folder was deleted in a later disk cleanup. It held:

- the images
- `visuals.json` and `visuals-credits.md`
- the names file
- the voice takes and `voice-qc.json`
- the renders
- `gates.json`, `packaging.json` and `job.json`
- Marshal's report

The formats below are the ones the code reads. **The example values are invented for illustration. They are not this job's data.**

## File formats for the steps whose files did not survive

### job.json (the job record; the Studio and the uploader read it)

```json
{
  "id": "2026-11-11-example-story",
  "kind": "faceless",
  "format": "narrated-long",
  "narrator": "ours-personality",
  "status": "review",
  "needs_ty": [{"id": "pick-name-1", "title": "How should this surname sound?", "href": "/static/names.html"}],
  "approved_by_ty": false,
  "approved_at": null,
  "approved_clips": {}
}
```

- `format` is one of the six formats in the playbook: `evidence-led`, `narrated-long`, `narrated-short`, `footage-short`, `place-short` or `list-short`. The text gate fails a job without one.
- `needs_ty` lists the decisions only the owner can make. They show on his "Needs you" page and push to his phone once.
- `approved_by_ty` and `approved_at` are set only by the owner's Approve & schedule button. `approved_clips` holds per-Short approvals keyed by file. The uploader posts nothing without them, and nothing whose file changed after `approved_at`.

### visuals.json (the edit plan as data; the builder renders it)

```json
{
  "blocks": {
    "0": [{"image": "visuals/cell-bunk.jpg", "motion": "in", "credit": "National Park Service, public domain"}],
    "1": [{"card": "title", "kicker": "San Francisco Bay", "title": "Federal penitentiary, 1934 to 1963"}],
    "2": [{"image": "visuals/route-diagram.png", "motion": "left", "credit": "Illustrative. Our own graphic"}]
  },
  "short-1": {
    "0": [{"image": "visuals/raincoat.jpg", "motion": "in"}]
  }
}
```

- The keys are paragraph numbers from `python studio/tools/faceless.py <job> --list`, or the paragraph order inside each `## Short N` section.
- A shot is a photo (`image`, `motion`), a card (`card`: title, chapter, timeline, quote, map or doc), or `video` (`start`, `speed`; its own audio is never used).
- Only honesty labels ("Illustrative", "3D reconstruction", "Not the actual ...") are drawn on screen. The rest of each credit goes to the description.

### visuals-credits.md (Vault's licensing log; Caddie copies it into the description)

| file | what it shows | source page URL | license | credit line | actual place or person? |
|---|---|---|---|---|---|
| cell-bunk.jpg | a B Block cell | (agency page URL) | US government work, public domain | National Park Service | yes |
| bay-water.jpg | rough water | (Commons file page) | CC BY-SA 4.0 | Photo: (author), CC BY-SA 4.0 | no (illustrative) |

Rules for this file:

- The credit is copied word for word from that image's own credit data, never inferred.
- Anything that needs permission is marked "needs permission: DROPPED".
- Stock is never presented as the real place.
- Every 3D shot lists the photos it was traced from.

### names.json (respellings, checked before any voice is paid for)

```json
{
  "Anglin": {"say": "Anglin", "relation": "escapee (one of the brothers)", "source": "broadcast audio, national news"},
  "Cronkhite": {"say": "Cronkite", "relation": "place (beach)", "source": "Park Service usage"}
}
```

A respelling is one word, with no hyphens. `relation` gives each person one label, so nobody is described two ways. The owner picks by ear on the "Say it right" page, and his ear overrides the machine check.

### gates.json (the gate ledger; approvals and posts read it)

```json
[
  {"file": "out/pro-long.mp4", "size": 734003200, "mtime": 1763300000, "key": "734003200-1763300000",
   "gate": "final-frames", "result": "PASS", "at": "2026-11-16T21:00:00Z", "details": "0 flags"},
  {"file": "out/pro-long.mp4", "size": 734003200, "mtime": 1763300000, "key": "734003200-1763300000",
   "gate": "names", "result": "PASS", "at": "2026-11-16T21:04:00Z", "details": "38 instances: 36 pass, 2 ear-approved"}
]
```

Written only by the gates (`check-final-frames.py`, `name_gate.py` and the others listed in `studio/tools/gates_ledger.py`), and by Marshal for its per-Short verdict. A row counts only while the file's size and modified time still match, so any re-render voids it.

### oneshot-summary.md and listen-list.md

The pipeline's last step writes a summary for Marshal and the owner: which gates passed, what agents still owe, and the listen list. The listen list gives each line the tools couldn't settle, with the time to listen at, because only a person's ear can close those.
