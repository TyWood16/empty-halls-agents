"""Every name and place the narrator says has a checked pronunciation (Ty, 13 Nov 2026: viewers' #1 "AI channel"
trigger is mispronounced names and places; "make sure we fix these for every video").

  python studio/tools/check-names.py JOB            check: exit 1 lists every spoken proper noun without a checked entry
  python studio/tools/check-names.py JOB --init     write/extend JOB/names.json with every found name as "unchecked"

JOB/names.json:
  {"Lorincz": {"say": "LOR-ints", "respell": "Lorints", "source": "WESH 2 broadcast, 3 Jun 2023 (URL)", "checked": true},
   "Ocala":   {"common": true}}
  - checked: true + say + source  -> OK (source = where the pronunciation was heard: broadcast audio, an official video,
    the person's own channel, a court hearing; not a guess)
  - common: true -> OK (an everyday word any narrator says right: Florida, Tuesday, Christmas)
  - respell: what the voice reads instead (faceless.py's pronounce.json per-block respellings still apply; this is the
    job-wide pronunciation sheet that Ty's listen list and the narrator both use)
Built-in common list: months, weekdays, US states, big countries/cities, agencies read as letters (FBI, CIA ...).
"""
import json, os, re, sys

COMMON = set("""
January February March April May June July August September October November December Monday Tuesday Wednesday
Thursday Friday Saturday Sunday Christmas Easter Thanksgiving Halloween God
Alabama Alaska Arizona Arkansas California Colorado Connecticut Delaware Florida Georgia Hawaii Idaho Illinois Indiana
Iowa Kansas Kentucky Louisiana Maine Maryland Massachusetts Michigan Minnesota Mississippi Missouri Montana Nebraska
Nevada Hampshire Jersey Mexico York Carolina Dakota Ohio Oklahoma Oregon Pennsylvania Rhode Island Tennessee Texas Utah
Vermont Virginia Washington Wisconsin Wyoming America American Americans United States Canada England Britain British
London Paris France French Germany German Europe European Ireland Irish Scotland Scottish Australia Chicago Boston Los
Angeles San Francisco Seattle Miami Dallas Houston Atlanta Detroit Philadelphia Pacific Atlantic Ocean River Lake Bay
Island Street Road Avenue County City Park Airport Hospital Church School University College Court Supreme Police
Department Office Sheriff Sheriff's FBI CIA DNA CCTV NBC CBS ABC CNN AP BBC ITV DPP US U.S. Mr Mrs Ms Dr Doctor Sister
Father Saint St Officer Detective Agent Judge Captain Lieutenant Sergeant Governor President Senator Netflix YouTube
Facebook Instagram TikTok Google Wikipedia North South East West Northern Southern Eastern Western Central New Old The
""".split())
STARTERS = set("""A An And As At But By For From He Her His How I If In Into It Its Just Like Next No Not Now Of On One
Only Or Our Over So Some Still That The Their Then There These They This Those Three Two Under Until We What When Where
Which While Who Why With Within Without Yet You Your Here Each Every Even Ever Few First Last Later Most Much Never Nobody
Nothing Once Other Since Soon Than Theirs Though Through Today Tomorrow Tonight Twenty Thirty Forty Fifty Sixty Seventy
Eighty Ninety Hundred Thousand Million Billion Four Five Six Seven Eight Nine Ten Eleven Twelve Both All Any Another
Because Before After Again Already Also Always Around Back Behind Below Between Beyond Could Did Do Does Down During Had
Has Have Instead Is Let Maybe May Might More Must Neither Nor Off Out Perhaps Prosecutors Investigators Police Officers
Deputies Witnesses Reports Records She Someone Something Sometimes That's There's It's He's She's They're We're Was Were
Will Would Yes Well Look Here's What's Nobody's Everyone Everything Anyone Anything Part Either Mine Others People
Friends Online Hope Tips Attorney General State Crime Stoppers Campus Cadaver Islands Virgin Mother Brother Sister Son
Daughter Wife Husband Mom Dad Family Chapter Episode Season Video Theory""".split())
# Common English words that open sentences even when the script never uses them in lowercase (textgate fix, 17 Nov 2026).
OPENER_WORDS = set("""possible should listen according about inside none step stand born ground nineteen twenty
imagine consider remember picture think suppose assume notice watch wait stop start begin say tell ask answer
questions question answers fact facts truth sometimes whatever however meanwhile finally eventually suddenly
instead rather actually honestly simply clearly quietly slowly quickly nearly almost barely hardly surely certainly
probably possibly perhaps maybe somebody everybody anybody nothing anything everything somewhere nowhere anywhere
everywhere half several many most some both either neither plenty enough little less more another others
meanwhile afterward afterwards beforehand overall still yet""".split())


def narration(script_path):
    """Only what the narrator says: the '# Narration' section and the Shorts' spoken lines (faceless.py's own parser)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import importlib.util
    spec = importlib.util.spec_from_file_location("faceless", os.path.join(os.path.dirname(os.path.abspath(__file__)), "faceless.py"))
    fl = importlib.util.module_from_spec(spec); spec.loader.exec_module(fl)
    fm, sections = fl.parse_script(script_path)
    texts = [b["text"] for b in fl.narration_blocks(sections.get("narration", ""))]
    for m in re.finditer(r"^## Short\s*([\w-]+)", sections.get("shorts", ""), re.M | re.I):
        try:
            texts += [b["text"] for b in fl.short_blocks(sections, "short-" + m.group(1))]
        except SystemExit:
            pass
    return "\n".join(re.sub(r"\[[^\]]*\]", " ", t) for t in texts)


def names_in(text):
    """Proper nouns the narrator says. A capitalized word that only opens a sentence is not a name when the script also
    uses it in lowercase ("Possible", "Should", "Listen", "Step", "According": textgate fix, 17 Nov 2026) or it is on the
    stoplist; a name opening a sentence is still caught by its other mentions and by names.json."""
    found = {}
    lower_vocab = set(re.findall(r"\b[a-z][a-z'’\-]*", text))
    for sent in re.split(r"(?<=[.!?:\"])\s+|\n", text):
        lead = len(sent) - len(sent.lstrip(" \t\"“‘'(["))
        for mt in re.finditer(r"[A-Z][\w'’\-\.]*(?:\s+(?:[A-Z][\w'’\-\.]*|de|du|van|der|von|la|le|del))*", sent):
            tok = mt.group(0)
            opens = mt.start() <= lead
            words = [w.strip(".,'’") for w in tok.split()]
            for i, w in enumerate(words):
                if not w or not w[0].isupper():
                    continue
                base = re.sub(r"(['’]s)$", "", w)
                if base in COMMON or base in STARTERS:
                    continue
                if i == 0 and opens and (base.lower() in lower_vocab or base.lower() in OPENER_WORDS):
                    continue
                if len(base) <= 1 or base.isdigit():
                    continue
                found[base] = found.get(base, 0) + 1
    return found


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    job = sys.argv[1]
    script = os.path.join(job, "script.md")
    if not os.path.exists(script):
        sys.exit(f"no script.md in {job}")
    names = names_in(narration(script))
    sheet_p = os.path.join(job, "names.json")
    sheet = json.load(open(sheet_p, encoding="utf-8-sig")) if os.path.exists(sheet_p) else {}
    if "--init" in sys.argv:
        added = 0
        for n in sorted(names):
            if n not in sheet:
                sheet[n] = {"say": "", "respell": "", "source": "", "checked": False, "count": names[n]}
                added += 1
        json.dump(sheet, open(sheet_p, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        print(f"names.json: {added} new names added as unchecked ({len(sheet)} total) -> {sheet_p}")
    missing = []
    for n, c in sorted(names.items(), key=lambda kv: -kv[1]):
        e = sheet.get(n) or {}
        if e.get("common") or (e.get("checked") and e.get("say") and e.get("source")):
            continue
        missing.append((n, c, "unchecked" if n in sheet else "not in names.json"))
    print(f"{len(names)} spoken names/places in script.md; {len(names) - len(missing)} checked or common, {len(missing)} not checked")
    for n, c, why in missing:
        print(f"  NAME  {n}  (said {c}x)  {why}")
    sys.exit(1 if missing else 0)


if __name__ == "__main__":
    main()
