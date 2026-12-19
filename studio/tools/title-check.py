"""Title check (Echo, 14 Nov 2026; Ty: "Do we have a title rating as well as a thumbnail rater?").

The mechanical half of the title rater. The scored half (stakes, pull, specifics, honesty) is
desk/research/title-rubric-judge.md, read by an agent judge. Rules come from playbook v3 (Caddie 1-8, K2-K5) and
the scale-packaging study (3,498 titles vs their own channel median; 112 hits / 66 flops).

  python studio/tools/title-check.py "Title one" ["Title two" ...] [--short] [--json]
  python studio/tools/title-check.py --job <STUDIO_ROOT>/jobs/<job-id>   (reads packaging.json title + titleOptions)

Checks
  FAIL  length outside 45-75 characters (long; --short: 20-75). Under 40 is the weakest band (0.90x).
  FAIL  a fully capitalised title (0/112 hits), emoji or symbols, "..." / an ellipsis.
  FAIL  single quotes used as quotation marks ('Kidnapped'): use double quotes ("Kidnapped"). Apostrophes are fine.
        (Ty, 14 Nov 2026: "make them quotation marks".)
  FAIL  farm phrases and fake claims: "you won't believe", "changed everything", "finally solved", "the truth about",
        "what really happened", "shocking", "Horrifying/Disturbing Case of", "gone wrong", em dashes (no em dashes, 25 Oct).
  WARN  a How/Why/What/When/Who opener (0.89x) unless it reads as a method title ("How Police Caught ...").
  WARN  "unsolved"/"mystery" in a long title (worse in 5 of 6 channels); "twist" (0.84x); more than one CAPS word.
  WARN  names neither who nor what: no role word, no capitalised name and no place/thing noun.
  INFO  digit (1.10x), killer/murder word (1.11x), judgment word (1.07x; must be true on the record), 60-75 chars (1.09x),
        question mark (1.16x, a sometimes-tool), named person or role.

  mech score: 0-10 from these items only (10 = clean and in the best band). It is a floor check, not the rating.
Exit code 1 if any FAIL.
"""
import sys, re, json, os

ACR = set("FBI CIA CCTV USA UFO NASA KKK DNA LAPD NYPD UK ISIS ICE TV ATM CEO DEA ATF IRS NSA LSD JFK BTK HIV AI SWAT "
          "NYC DC ER ICU CPS DMV TSA BBC CNN NFL NBA MLB WWII WWI US MI6 OJ GPS RV SUV".split())
ROLE = (r"\b(mom|mother|dad|father|wife|husband|girl|boy|teen|teenager|woman|women|man|men|cop|cops|officer|police|"
        r"detectives?|killer|family|couple|student|nurse|doctor|son|daughter|kid|kids|child|children|baby|boyfriend|"
        r"girlfriend|neighbou?r|stranger|hiker|driver|pastor|priest|teacher|coach|sister|brother|twins?|employee|"
        r"worker|guard|inmate|prisoner|thief|thieves|robbers?|fbi|agent|sheriff|jury|judge|she|he|they)\b")
THING = (r"\b(heist|murder|kidnapp\w*|hoax|case|mall|asylum|prison|hospital|hotel|town|school|island|house|museum|"
         r"bank|dna|footage|bodycam|911|call|tape|interrogation|body|car|ship|plane|room|cabin|church|park|mine)\b")
FARM = [r"you won'?t believe", r"changed? everything", r"finally solved", r"the truth about", r"what really happened",
        r"\bshocking\b", r"(horrifying|disturbing) case of", r"gone wrong", r"will shock you", r"\bmind[- ]blowing\b",
        r"\bunbelievable\b", r"—"]
JUDG = (r"\b(\w+est|most|perfect|genius|evil|insane|craziest|dumbest|smartest|worst|biggest|coldest|cruelest|"
        r"bizarre|strangest|creepiest|boldest)\b")
METHOD = r"^(how)\s+(\w+\s+){0,4}(caught|captured|solved|found|stole|tracked|cracked|faked|fooled|escaped|robbed|got away)"


def single_quotes_as_marks(t):
    """'Word' or 'Two words' used as quotation marks. Apostrophes inside words (They'd, Papini's, rock 'n' roll aside)
    are fine: a mark counts only when it opens before a letter at a word start and closes after a letter at a word end."""
    s = t.replace("\u2018", "'").replace("\u2019", "'")
    return bool(re.search(r"(^|[\s(\[:])'[A-Za-z][^']*[A-Za-z.!?,]'(?=$|[\s).,:;!?\]])", s))


def check(t, short=False):
    tl = t.lower()
    n = len(t)
    fails, warns, info = [], [], []
    lo = 20 if short else 45
    if n < lo or n > 75:
        fails.append(f"length {n} (want {lo}-75; under 40 is the weakest band, 60-75 the best)")
    elif n >= 60:
        info.append(f"length {n}: best band (60-75, 1.09x)")
    else:
        info.append(f"length {n}: ok (45-59)")
    letters = re.sub(r"[^A-Za-z]", "", t)
    if letters and letters.isupper():
        fails.append("fully capitalised title (0/112 hits)")
    if re.search(r"[\u2600-\u27bf\U0001F000-\U0001FFFF\u2b00-\u2bff]", t):
        fails.append("emoji or symbol")
    if "..." in t or "\u2026" in t:
        fails.append("ellipsis (lower ceiling, no lift)")
    if single_quotes_as_marks(t):
        fails.append("single quotes used as quotation marks: use double quotes (Ty, 14 Nov)")
    for f in FARM:
        if re.search(f, tl):
            fails.append(f"farm phrase / fake claim / em dash: {f}")
    if re.match(r"(how|why|what|when|who)\b", tl) and not re.search(METHOD, tl):
        warns.append("How/Why/What opener that isn't a method title (0.89x)")
    if not short and re.search(r"\b(unsolved|myster\w*)\b", tl):
        warns.append("'unsolved'/'mystery' in a long title (worse in 5 of 6 channels): put the strange fact in instead")
    if re.search(r"\btwists?\b", tl):
        warns.append("'twist' (0.84x)")
    capsw = [w for w in re.findall(r"[A-Za-z']+", t) if len(w) >= 3 and w.isupper() and w.strip("'") not in ACR]
    if len(capsw) > 1:
        warns.append(f"{len(capsw)} CAPS words ({', '.join(capsw)}): one at most")
    words = re.findall(r"[A-Za-z0-9$'\u2019]+", t)
    proper = [w for i, w in enumerate(words) if i > 0 and w[:1].isupper() and w.lower() not in
              ("the", "a", "an", "and", "of", "in", "on", "with", "to", "for", "at", "by", "from", "her", "his")]
    has_role = bool(re.search(ROLE, tl))
    has_thing = bool(re.search(THING, tl))
    # Title Case makes every word capitalised, so a proper-noun guess is weak; count it only with a role or thing too
    if not (has_role or has_thing):
        warns.append("names neither who nor what (no role, no crime/place/evidence word)")
    else:
        info.append("names who/what: " + ", ".join(x for x, ok in (("role", has_role), ("crime/place/evidence", has_thing)) if ok))
    if re.search(r"\d", t):
        info.append("digit (1.10x)")
    if re.search(r"\b(kill|murder|serial|slay)", tl):
        info.append("killer/murder word (1.11x)")
    if re.search(JUDG, tl):
        info.append("judgment word (1.07x): must hold on the record (Atlas)")
    if "?" in t:
        info.append("question mark (1.16x, a sometimes-tool)")
    if re.search(r"\b(no idea|never knew|doesn'?t know|didn'?t know|had no clue|unaware)\b", tl):
        info.append("dramatic irony")
    score = 10.0
    score -= 4 * len(fails)
    score -= 1.5 * len(warns)
    if 45 <= n < 60:
        score -= 0.5
    score = max(0.0, min(10.0, score))
    return {"title": t, "chars": n, "fail": fails, "warn": warns, "info": info, "mech": round(score, 1),
            "status": "FAIL" if fails else ("WARN" if warns else "PASS"), "caps_words": capsw, "proper_guess": proper[:6]}


def main(argv):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    short = "--short" in argv
    as_json = "--json" in argv
    args = [a for a in argv if not a.startswith("--")]
    if "--job" in argv:
        job = argv[argv.index("--job") + 1]
        args = [a for a in args if a != job]
        p = json.load(open(os.path.join(job, "packaging.json"), encoding="utf-8"))
        ts = [p.get("title", "")] + [x for x in p.get("titleOptions", []) if x != p.get("title")]
        args = [x for x in ts if x] + args
    if not args:
        print(__doc__)
        return 2
    res = [check(t, short) for t in args]
    if as_json:
        print(json.dumps(res, indent=1, ensure_ascii=False))
    else:
        for r in res:
            print(f"{r['status']:4s}  mech {r['mech']:4.1f}  {r['chars']:3d}  {r['title']}")
            for f in r["fail"]:
                print(f"        FAIL  {f}")
            for w in r["warn"]:
                print(f"        WARN  {w}")
            for i in r["info"]:
                print(f"        info  {i}")
        print("Scored half: desk/research/title-rubric-judge.md (agent judge).")
    return 1 if any(r["fail"] for r in res) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
