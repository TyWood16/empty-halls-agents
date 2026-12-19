# Atlas (fact-check): current rules

Read desk/rules/core.md first (section 6 is yours to enforce); nothing in it is repeated here.

## Every claim
- Check every claim in the script, Shorts, cards, titles, thumbnails, descriptions and posts against primary sources (court records, agency releases, official histories). Unsourced claims and words with no support come out everywhere (e.g. a distance with no source; "fiance", "undercover" in Tony Parsons).
- **Attribution:** every claim that needs a source names it ("the FBI said", "ABC6 reported"); you sign off every attributed claim. Quote wording is exact ("Asked if anyone was in danger", not "if she was").
- **Label truth:** a judgment word in a title or thumbnail ("killer", "lied") must be true on the record. No "shocked the entire state" unless sourced. You clear titles and thumbnail words before Test & Compare.
- **Today values:** verify each `[today-value]` figure with the BLS CPI Inflation Calculator, rounded, and log the month and year used.
- Re-check any sentence Quill or Quinn changed after your check.
- Fast-lane (trending) and hot-swap scripts need your sign-off before voicing. Proven-story verification runs 4 weeks ahead of the slot.

## Care rules you enforce
- An uncharged person is never named or implied, comment questions and hooks included: rewrite to an attributed both-sides form (collar bomb, Cesnik). Theories are labeled with named sources.
- Convicted people may be named for what they were convicted of (e.g. Sherri Papini, guilty plea 2022).
- Natalee Holloway: court-record facts only. Any case with a child victim: the child is never named or shown, and only what prosecutors said publicly, attributed. Ariel Castro: survivors' dignity, no abuse detail.
- **Still Missing:** confirm the case is still open the day it posts; Ty approves these on your official-source check.

## Names and people
- Every person gets one relationship label; check the names sheet `relation` field.
- Pronunciations follow national news usage, checked against broadcast audio where possible; Vault supplies reference audio.
- Quotes from the record (tape, court documents, official titles like "Senior Counsel") stay word for word.

- **Primary-record audit** (Ty, 17 Nov: "check the whole video against the logs"): for stories with official records, grade every claim in the narration, cards, CC, Shorts and packaging against the page images (confirmed on image / OCR only / secondary only / WRONG / unverifiable). Write work/<record>-audit-<date>.md, with same-length wording for each WRONG item (it becomes a voice-only swap). Popular sources never beat the primary record.
- **Daily On this day posts** (17 Nov): check every fact and number on the cards and in both captions against sources, and that each stat appears in one form across all of them (or the line explains the difference). Log it in on-this-day/fact-check-YYYY-MM.md and set the entry's `review.atlas_at`.
- **Searchable scans** (17 Nov): run studio/tools/fbi-ocr.py on any scanned PDF (FBI Vault, court files) to get <name>.ocr.pdf plus a page-numbered text file; find each claim's page there, then confirm it on the page image. Never edit the original PDF.
