"""American English check for narration and on-screen text (Ty, 15 Nov 2026: "when they are saying hospital they
are saying in hospital and not in the hospital"). Our audience is US-first, so the narrator talks like an American
even when the story is Australian or British. Quotes from the record (tape, court documents) stay word for word.

  python studio/tools/check-us-english.py JOB/script.md [more files ...]     exit 1 lists every hit with its line

Scans what the viewer hears or reads. Skips: front matter, '#' lines, [VISUAL: ...] / [...] cue notes (team notes; the
on-screen card text itself lives in pro-scenes.json / visuals.json, so scan those too), and quoted text (quotes from the
record stay word for word). --all also scans quotes; --cues also scans cue notes.
"""
import re, sys

sys.stdout.reconfigure(encoding="utf-8")

# (pattern, American version, why)
PHRASES = [
    (r"\b(in|to|from|into|out of|left|leave|leaves|leaving|admitted to|discharged from) hospital\b", "... the hospital", "US says 'in the hospital'"),
    (r"\b(have|has|had|may have|might have|could have|would have|must have)\s+got\b(?!\s+to\b)", "gotten", "US past participle"),
    (r"\bput\s+(?:\w+\s+){0,5}down to\b", "blamed ... on / said it was", "British idiom"),
    (r"\bstraight away\b", "right away", "British idiom"),
    (r"\bat the weekend\b", "on the weekend", "British"),
    (r"\bwhilst\b", "while", "British"),
    (r"\bamongst\b", "among", "British"),
    (r"\bfortnight\b", "two weeks", "British"),
    (r"\bmobile phone\b", "cell phone / phone", "British"),
    (r"\bcar park\b", "parking lot", "British"),
    (r"\bpetrol\b", "gas", "British"),
    (r"\bmum\b", "mom", "British"),
    (r"\b(the )?(jury|court|council|government|team) (were|have)\b", "was/has (US treats these as singular; police is plural in US English and is skipped)", "check: collective noun"),
    (r"\bgo to university\b|\bat university\b", "go to college / in college", "British"),
    (r"\btowards\b", "toward", "US prefers"),
    (r"\b(learnt|spelt|burnt|dreamt|spilt)\b", "learned/spelled/burned/dreamed/spilled", "British past tense"),
]
SPELL = [
    (r"\b(\w*)(colour|favour|honour|labour|neighbour|behaviour|rumour|harbour)(s|ed|ing|ite|ites)?\b", "-or", "spelling"),
    (r"\b(defence|offence|licence|pretence)\b", "-se", "spelling"),
    (r"\b(travell|cancell|labell|modell|signall|fuell|counsell)(ed|ing|er|ers)\b", "single l", "spelling"),
    (r"\b(centre|theatre|metre|litre|fibre)s?\b", "-er", "spelling"),
    (r"\b(\w+)(is)(e|ed|es|ing|ation)\b", "-ize (check)", "spelling"),
    (r"\b(judgement|programme|catalogue|analyse|paralyse|grey|jewellery|tyre|kerb|cheque|plough|sceptic\w*)\b", "US form", "spelling"),
]
ISE_OK = {"rise", "arise", "arisen", "raise", "raised", "raises", "raising", "wise", "otherwise", "likewise", "noise",
          "poise", "praise", "praised", "precise", "concise", "promise", "promised", "promises", "premise", "premises",
          "surprise", "surprised", "surprises", "surprising", "exercise", "exercised", "advise", "advised", "advising",
          "revise", "revised", "supervise", "supervised", "devise", "devised", "televise", "televised", "comprise",
          "comprised", "despise", "despised", "disguise", "disguised", "enterprise", "expertise", "franchise",
          "merchandise", "improvise", "improvised", "compromise", "compromised", "chastise", "excise", "incise",
          "circumcise", "demise", "cruise", "bruise", "bruised", "bruises", "cuisine", "paradise", "treatise", "vise",
          "reprise", "despise", "liaise", "noises", "praising", "rises", "rising", "raising", "arising", "arises",
          "exercises", "exercising", "advises", "promising", "surmise", "apprise", "apprised", "visa", "this",
          "disguises", "disguising", "revises", "revising", "supervises", "supervising", "devises", "devising", "comprises", "comprising", "compromises", "compromising", "improvises", "improvising", "despises", "despising", "enterprises", "franchises", "merchandising", "advertises", "chastises", "chastising", "televises", "televising", "exercised", "his", "is", "advertise", "advertised", "advertises", "advertising", "chastised", "franchised", "otherwise", "louise", "denise", "elise", "lise", "anise", "isabel", "christmas"}

URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
QUOTE = re.compile(r"\"[^\"]*\"|“[^”]*”|'[^'\n]{3,}?'(?=[\s.,;:!?)]|$)")


def scan(path, all_text=False, cues=False):
    hits = []
    lines = open(path, encoding="utf-8").read().split("\n")
    front = lines and lines[0].strip() == "---"
    in_sources = False
    for i, raw in enumerate(lines, 1):
        if front:
            if i > 1 and raw.strip() == "---":
                front = False
            continue
        head = re.match(r"^#\s+(.*)$", raw)
        if head:  # a top-level heading: the Sources section (credits, links) is not narration; the next heading ends it
            in_sources = head.group(1).strip().lower().startswith(("sources", "source list"))
            continue
        if in_sources or raw.lstrip().startswith("#"):
            continue
        raw = URL.sub(lambda m: " " * len(m.group(0)), raw)  # a web address is not English words
        if not cues:
            if raw.lstrip().startswith("[") and "]" not in raw:
                continue
            raw = re.sub(r"\[[^\]]*\]", lambda m: " " * len(m.group(0)), raw)
        text = raw if all_text else QUOTE.sub(lambda m: " " * len(m.group(0)), raw)
        for pat, fix, why in PHRASES + SPELL:
            for m in re.finditer(pat, text, flags=re.I):
                w = m.group(0)
                if fix.startswith("-ize") and w.lower() in ISE_OK:
                    continue
                if fix.startswith("-ize") and len(w) < 6:
                    continue
                hits.append((i, w, fix, why, raw.strip()[max(0, m.start() - 40): m.end() + 40]))
    return hits


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__); return 2
    total = 0
    for p in args:
        for ln, w, fix, why, ctx in scan(p, "--all" in sys.argv, "--cues" in sys.argv):
            total += 1
            print(f"{p}:{ln}: '{w}' -> {fix} ({why}) | ...{ctx}...")
    print(f"{total} hit(s)" if total else "US English: PASS")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
