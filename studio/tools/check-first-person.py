"""First-person gate for the narration (Ty, 15 Nov 2026: "We don't give our own personal feelings, just facts.";
mistakes-ledger row 25: the narrator said "I really don't know that I could have done that").

  python studio/tools/check-first-person.py JOB/script.md [JOB/script.md ...] [--json out.json]     exit 1 lists every hit

The narrator is the channel, not a person with opinions. FAILS any first-person word in what the narrator says:
I, I'm, I've, I'll, I'd, me, my, mine, myself, we, we're, we've, we'll, we'd, our, ours, ourselves, us.
Scans only the spoken sections ("# Narration" and "# Shorts", the lines a voice reads). Skips: front matter, '#' / '##'
headings, [VISUAL: ...] / [SHORT-NOTE ...] / [...] cue notes and inline [audio tags], "Narrator:" note lines, the
"# Sources" and every other non-spoken section, and quoted speech from the record (anything inside "double quotes":
a court line, a 911 call, a news quote stays word for word). Case matters for "US" and "ME" (United States, Maine);
"mine" the pit ("the coal mine") and roman numerals ("World War I", "Henry I") are not flagged; "My Lai" is a place.
A deliberate exception goes in JOB/first-person-ok.json: ["a snippet of the line", ...] (the line must contain it).
Used by oneshot.py's text step (step_text) so a first-person line stops the build before any voice is paid for.
"""
import json, os, re, sys

sys.stdout.reconfigure(encoding="utf-8")

SPOKEN_SECTIONS = ("narration", "shorts")
# case-sensitive, so "US" (United States) and "ME" never match; the first letter may be capital at a sentence start
FIRST = {"I", "I'm", "I've", "I'll", "I'd", "me", "Me", "my", "My", "mine", "Mine", "myself", "Myself", "we", "We", "we're",
         "We're", "we've", "We've", "we'll", "We'll", "we'd", "We'd", "our", "Our", "ours", "Ours", "ourselves", "Ourselves",
         "us", "Us"}
MINE_NOT_PRONOUN = {"the", "a", "an", "this", "that", "his", "her", "their", "its", "old", "abandoned", "coal", "gold", "silver",
                    "salt", "copper", "tin", "iron", "lead", "zinc", "uranium", "diamond", "open-pit", "nearby", "local", "same",
                    "one", "another", "deep", "closed", "former", "mercury", "opal", "lime", "potash", "quarry", "of", "in"}
ROMAN_BEFORE = {"war", "part", "chapter", "type", "class", "act", "phase", "world", "henry", "richard", "george", "james",
                "edward", "william", "charles", "louis", "napoleon", "elizabeth", "pius", "paul", "john", "category", "level",
                "grade", "stage", "step", "section", "volume", "vol", "book", "article", "title", "route", "interstate",
                "schedule", "tier", "group", "unit", "block", "wing", "cell", "no", "number"}
QUOTE = re.compile(r"\"[^\"]*\"|“[^”]*”")
WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
BRACKET = re.compile(r"\[[^\]]*\]")


def norm(w):
    return w.replace("’", "'")


def scan(path):
    """-> [(line_no, word, line_text)]"""
    ok = []
    okp = os.path.join(os.path.dirname(os.path.abspath(path)), "first-person-ok.json")
    if os.path.exists(okp):
        try:
            ok = [x if isinstance(x, str) else x.get("text", "") for x in json.load(open(okp, encoding="utf-8-sig"))]
        except Exception:
            ok = []
    lines = open(path, encoding="utf-8").read().replace("\r", "").split("\n")
    front = bool(lines) and lines[0].strip() == "---"
    spoken = False
    hits = []
    for i, raw in enumerate(lines, 1):
        if front:
            if i > 1 and raw.strip() == "---":
                front = False
            continue
        h = re.match(r"^#\s+(.*)$", raw)
        if h:  # top-level heading: only Narration and Shorts are spoken
            spoken = h.group(1).strip().lower().startswith(SPOKEN_SECTIONS)
            continue
        if not spoken or raw.lstrip().startswith("#"):
            continue
        s = raw.strip()
        if not s or s.startswith("[") or re.match(r"^(narrator|note|notes)\s*:", s, re.I):
            continue
        text = BRACKET.sub(lambda m: " " * len(m.group(0)), raw)
        text = QUOTE.sub(lambda m: " " * len(m.group(0)), text)
        if any(o and o in raw for o in ok):
            continue
        for m in WORD.finditer(text):
            w = norm(m.group(0))
            if w not in FIRST:
                continue
            before = [norm(x).lower() for x in WORD.findall(text[:m.start()])][-1:]
            prev = before[0] if before else ""
            if w.lower() == "mine" and prev in MINE_NOT_PRONOUN:
                continue
            if w == "I":
                pm = re.search(r"([A-Za-z]+)\s*$", text[:m.start()])
                if pm and (pm.group(1).lower() in ROMAN_BEFORE or (pm.group(1)[0].isupper() and re.search(r"[a-z,;]\s+[A-Z][a-z]+\s*$", text[:m.start()]))):
                    continue  # World War I, Henry I, Part I
                if re.match(r"\.\s*[A-Z]\.", text[m.end():m.end() + 4]):
                    continue  # initials: "I. M. Pei"
            if w == "My" and re.match(r"\s+Lai\b", text[m.end():]):
                continue
            hits.append((i, w, raw.strip()[max(0, m.start() - 50):m.end() + 50]))
    return hits


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = None
    if "--json" in sys.argv:
        k = sys.argv.index("--json")
        out = sys.argv[k + 1]
        args = [a for a in args if a != out]
    if not args:
        print(__doc__)
        return 2
    total, res = 0, []
    for p in args:
        for ln, w, ctx in scan(p):
            total += 1
            res.append({"file": p, "line": ln, "word": w, "context": ctx})
            print(f"{p}:{ln}: first person '{w}' in narration (the narrator gives facts, never feelings; Ty 15 Nov) | ...{ctx}...")
    print(f"first-person gate: {total} hit(s)" if total else "first-person gate: PASS")
    if out:
        json.dump({"status": "FAIL" if total else "PASS", "hits": res}, open(out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
