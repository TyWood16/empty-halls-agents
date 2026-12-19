#!/usr/bin/env python
"""check-onscreen-text.py: no team wording on screen, ever (Chip, 15 Nov 2026; desk/notes.md "Ty only sees a cut after the judge and Marshal pass ... No team wording on screen").

Ty saw "Drive time as in the script (Atlas to confirm). Line is illustrative, not the route." burned onto a map at 1:02. Every string we DRAW is scanned, and the run FAILS on a team name
(Ace, Atlas, Chip, Quill, Quinn, Vault, Flag, Eagle, Loop, Caddie, Birdie, Marshal, Echo, Pixel, Scout), the words "script", "confirm" / "to confirm", "TODO", or process phrasing
("not the route", "as in the script", "no addresses", "the record names no", "per the court record: no exact"). On-screen notes are viewer words only ("Positions approximate.").

Sources scanned (all of them draw text on a frame):
  plans      pro-scenes.json, pro-shorts-plan.json, footage-shorts.json, shorts.json (onscreen_hook ...), viz-spec.json, evidence-cuts.json (subs, tags, name cards, end screen), visuals-cards text
  builders   the job's work/make-*.py and work/eagle-shorts/*.py: every string literal that is not a docstring, a print/raise/assert message or a path
  engines    studio/tools/pro/engine.html and engine-short.html: the visible text and the quoted display strings in their scripts
  tools      studio/tools/evidence.py, evidence-short.py, plate.py, pro-look.py, pro-short.py: string literals that reach a frame (docstrings, comments, print / log / raise lines skipped)
JSON keys that never reach a frame (id, file, img, at, kind, note ... and anything starting with "_") are skipped.

--us-english (Chip 16 Nov 2026, efficiency audit): the same drawn strings, judged by check-us-english.py's American-English rules instead (Ty 15 Nov: "in the hospital", -or, -ize ...). It reads only
what is DRAWN (a plan's "_..." note keys and code comments are never read, which the old file-level check tripped on: 'labelled' in a plan note, a GREY colour name). A string that is meant to stay
(a quote from the record, a proper noun) goes in JOB/us-english-ok.json {"allow": ["exact drawn string or a fragment of it", ...]}.

Usage: python studio/tools/check-onscreen-text.py JOB [--json OUT] [--quiet] [--no-tools] [--us-english]
Exit 1 on any hit."""
import argparse, ast, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = ["Ace", "Atlas", "Chip", "Quill", "Quinn", "Vault", "Flag", "Eagle", "Loop", "Caddie", "Birdie", "Marshal", "Echo", "Pixel", "Scout"]
NAME_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(NAMES) + r")(?![a-z])")           # case-sensitive whole word ("Chip" and "chip" differ; "Echoes" is not a hit)
WORD_RE = re.compile(r"(?<![A-Za-z_])(script|scripts|confirm|confirmed|TODO|FIXME|XXX)(?![A-Za-z_])", re.I)
PHRASE_RE = re.compile(r"not the route|as in the script|no addresses|no homes|the record names no|no exact spots|to confirm|illustrative, not|per the script|see the script", re.I)
SKIP_KEYS = {"id", "file", "img", "kind", "type", "at", "off", "t", "w", "b", "from", "to", "plate", "plate_b", "pos", "note", "notes", "about", "why", "source", "path", "cx", "cy", "z0", "z1",
             "src", "clip", "name", "slot", "format", "lane", "voice", "narrator", "anchor", "segments", "segs", "key_lines", "match", "optional", "max_s", "tag_pos", "steps_id", "css", "class",
             "atlas", "atlas_notes", "written_by", "author", "quinn", "quinn_notes", "playbook", "status", "comment", "comments", "todo"}
DRAWN_SHORT_KEYS = ("onscreen_hook", "hook_box", "title_box", "card", "cards", "text_cards", "list", "labels", "label", "end_card", "subtitles_on_screen")
PATH_RE = re.compile(r"^[\w\-./\\:~ ]+\.(png|jpg|jpeg|mp4|json|py|md|srt|ass|wav|html|mjs|txt|mp3)$", re.I)


def jload(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


ALLOW_PHRASES = []     # Eagle 17 Nov 2026: exact real sentences kept on purpose, from JOB/onscreen-text-ok.json {"allow": [{"phrase": "exact words", "why": "reason"}]}
# Only that exact phrase is removed from a string before the word scan, so any other string, and any team word elsewhere in the SAME string, still fails
# (a real quote from the record that happens to hold "confirmed" is not process wording; a "TODO" or a teammate's name in the same line still is).


def load_allow(job):
    global ALLOW_PHRASES
    d = jload(os.path.join(job, "onscreen-text-ok.json"), {}) or {}
    ALLOW_PHRASES = [str(x["phrase"]).strip().lower() for x in (d.get("allow") or []) if isinstance(x, dict) and x.get("phrase") and x.get("why")]


def _nw(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def allowed_words(lines):
    """Burned captions are cut into 1-4 word chunks and each chunk repeats once per highlighted word (same text, other colour), so an allowed phrase spans several
    chunks: consecutive identical lines are one chunk. Returns (ok, group) where ok = {(chunk index, word index)} of every word inside an exact occurrence of an
    allowed phrase and group[i] is line i's chunk index."""
    group, chunks = [], []
    for t in lines:
        if not chunks or chunks[-1] != t:
            chunks.append(t)
        group.append(len(chunks) - 1)
    toks = []
    for ci, t in enumerate(chunks):
        for wi, w in enumerate(t.split()):
            if _nw(w):
                toks.append((ci, wi, _nw(w)))
    ok = set()
    for ph in ALLOW_PHRASES:
        seq = [x for x in (_nw(w) for w in ph.split()) if x]
        n = len(seq)
        for i in range(len(toks) - n + 1):
            if [t[2] for t in toks[i:i + n]] == seq:
                ok.update((t[0], t[1]) for t in toks[i:i + n])
    return ok, group


def blank_allowed(text, ci, ok):
    return " ".join(("" if (ci, wi) in ok else w) for wi, w in enumerate(text.split()))


def hits_in(text):
    out = []
    low = text.lower()
    for ph in ALLOW_PHRASES:
        if ph and ph in low:
            i = low.index(ph)
            text = text[:i] + " " * len(ph) + text[i + len(ph):]
            low = text.lower()
    for m in NAME_RE.finditer(text):
        out.append(("team name", m.group(1)))
    for m in WORD_RE.finditer(text):
        out.append(("process word", m.group(1)))
    for m in PHRASE_RE.finditer(text):
        out.append(("process phrase", m.group(0)))
    return out


_US = None


def us_hits(text):
    """check-us-english.py's PHRASES + SPELL on one drawn string (quotes from the record are never in a drawn plan string, so none are blanked)."""
    global _US
    if _US is None:
        import importlib.util
        sp = importlib.util.spec_from_file_location("check_us_english", os.path.join(HERE, "check-us-english.py"))
        _US = importlib.util.module_from_spec(sp); sp.loader.exec_module(_US)
    out = []
    for pat, fix, why in _US.PHRASES + _US.SPELL:
        for m in re.finditer(pat, text, flags=re.I):
            w = m.group(0)
            if fix.startswith("-ize") and (w.lower() in _US.ISE_OK or len(w) < 6):
                continue
            out.append(("US English", f"{w} -> {fix}"))
    return out


def walk_json(o, path, sink, key=None):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in SKIP_KEYS or str(k).startswith("_"):
                continue
            walk_json(v, f"{path}.{k}", sink, k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            walk_json(v, f"{path}[{i}]", sink, key)
    elif isinstance(o, str):
        if PATH_RE.match(o.strip()) or o.startswith(("http", "visuals/", "footage-src/", "out/")):
            return
        sink.append((path, o))


def scan_plan(job, rel, rows):
    d = jload(os.path.join(job, rel))
    if d is None:
        return 0
    sink = []
    walk_json(d, rel, sink)
    for p_, s in sink:
        for kind, w in hits_in(s):
            rows.append({"where": p_, "kind": kind, "hit": w, "text": s[:160]})
    return len(sink)


class Lit(ast.NodeVisitor):
    """String literals that are not docstrings and not inside print(...), raise, assert, or logging-style calls."""
    QUIET = {"print", "log", "warn", "debug", "info", "error", "exit", "ArgumentParser", "add_argument", "add_parser", "parse_args", "describe", "write_text"}

    def __init__(self):
        self.out = []; self.skip = set()

    def _doc(self, node):
        b = getattr(node, "body", None)
        if b and isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], "value", None), ast.Constant) and isinstance(b[0].value.value, str):
            self.skip.add(id(b[0].value))

    def visit_Module(self, n): self._doc(n); self.generic_visit(n)
    def visit_FunctionDef(self, n): self._doc(n); self.generic_visit(n)
    def visit_AsyncFunctionDef(self, n): self._doc(n); self.generic_visit(n)
    def visit_ClassDef(self, n): self._doc(n); self.generic_visit(n)

    def _mute(self, node):
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                self.skip.add(id(sub))

    def visit_Raise(self, n): self._mute(n)
    def visit_Assert(self, n): self._mute(n)

    def visit_Call(self, n):
        f = n.func
        nm = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
        if nm in self.QUIET or nm.startswith("sys_exit"):
            self._mute(n)
        self.generic_visit(n)

    def visit_Constant(self, n):
        if isinstance(n.value, str) and id(n) not in self.skip:
            self.out.append((n.lineno, n.value))


def scan_py(path, rows, rel):
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
        tree = ast.parse(src)
    except Exception:
        return 0
    v = Lit(); v.visit(tree)
    n = 0
    for ln, s in v.out:
        if len(s) < 4 or len(s) > 140 or PATH_RE.match(s.strip()):
            continue
        n += 1
        for kind, w in hits_in(s):
            rows.append({"where": f"{rel}:{ln}", "kind": kind, "hit": w, "text": s[:160]})
    return n


def scan_html(path, rows, rel):
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
    except Exception:
        return 0
    n = 0
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", src, re.S | re.I)
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", src, flags=re.S | re.I)
    vis = re.sub(r"<[^>]+>", " ", body)
    for s in vis.split("\n"):
        s = s.strip()
        if len(s) > 3:
            n += 1
            for kind, w in hits_in(s):
                rows.append({"where": f"{rel} (visible text)", "kind": kind, "hit": w, "text": s[:160]})
    for sc in scripts:
        for m in re.finditer(r"""(["'`])((?:\\.|(?!\1).){6,200})\1""", sc):
            s = m.group(2)
            if " " not in s.strip():
                continue
            n += 1
            for kind, w in hits_in(s):
                ln = sc[:m.start()].count("\n") + 1
                rows.append({"where": f"{rel} (script string ~{ln})", "kind": kind, "hit": w, "text": s[:160]})
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("job"); ap.add_argument("--json", default=None); ap.add_argument("--quiet", action="store_true"); ap.add_argument("--no-tools", action="store_true")
    ap.add_argument("--us-english", action="store_true", help="judge the drawn strings by the American-English rules (check-us-english.py) instead of the team-wording rules")
    a = ap.parse_args()
    job = os.path.abspath(a.job)
    load_allow(job)
    if a.us_english:
        global hits_in
        hits_in = us_hits
        a.no_tools = True
    rows, counts = [], {}
    for rel in ("pro-scenes.json", "pro-shorts-plan.json", "footage-shorts.json", "viz-spec.json", "evidence-cuts.json"):
        if os.path.exists(os.path.join(job, rel)):
            counts[rel] = scan_plan(job, rel, rows)
    # shorts.json also holds social copy and credits (public text, not drawn on a frame): only the fields a Short draws are scanned
    sj = jload(os.path.join(job, "shorts.json"))
    if sj is not None:
        sink = []
        for i, sh in enumerate(sj if isinstance(sj, list) else sj.get("shorts", [])):
            for k in DRAWN_SHORT_KEYS:
                if isinstance(sh, dict) and isinstance(sh.get(k), (str, list, dict)):
                    walk_json(sh[k], f"shorts.json[{i}].{k}", sink)
        for p_, s_ in sink:
            for kind, w in hits_in(s_):
                rows.append({"where": p_, "kind": kind, "hit": w, "text": s_[:160]})
        counts["shorts.json (drawn fields)"] = len(sink)
    wk = os.path.join(job, "work")
    cand = []
    if os.path.isdir(wk):
        cand += [os.path.join(wk, f) for f in os.listdir(wk) if re.match(r"make-.*\.py$", f) and ".before" not in f and f != "make-pro-scenes.py"]   # make-pro-scenes writes pro-scenes.json, scanned as a plan
        es = os.path.join(wk, "eagle-shorts")
        if os.path.isdir(es):
            cand += [os.path.join(es, f) for f in os.listdir(es) if re.match(r"make-.*\.py$", f) and ".before" not in f]
    for pth in cand:
        rel = os.path.relpath(pth, job).replace("\\", "/")
        counts[rel] = scan_py(pth, rows, rel)
    # every ASS file the run writes (tape subtitles, name cards, tags, the end screen, Shorts): Dialogue text only
    for root, dirs, files in (os.walk(wk) if not a.us_english else []):      # --us-english: the .ass lines are the tape's own words (official audio, word for word) and our name cards; not judged here
        dirs[:] = [d for d in dirs if not d.startswith("before") and d not in ("__pycache__", "textsafe", "pro", "long-sync")]
        for f in files:
            if f.endswith(".ass"):
                pth = os.path.join(root, f); rel = os.path.relpath(pth, job).replace("\\", "/")
                n = 0
                dl = []
                for ln, line in enumerate(open(pth, encoding="utf-8", errors="replace").read().splitlines(), 1):
                    if line.startswith("Dialogue:"):
                        dl.append((ln, re.sub(r"\{[^}]*\}", "", line.split(",", 9)[-1]).replace("\\N", " ")))
                okw, grp = allowed_words([t for _, t in dl]) if ALLOW_PHRASES else (set(), [])
                for li, (ln, txt) in enumerate(dl):
                    n += 1
                    for kind, w in hits_in(blank_allowed(txt, grp[li], okw) if okw else txt):
                        rows.append({"where": f"{rel}:{ln}", "kind": kind, "hit": w, "text": txt[:160]})
                counts[rel] = n
    if not a.no_tools:
        pro = os.path.join(HERE, "pro")
        for f in ("engine.html", "engine-short.html"):
            pth = os.path.join(pro, f)
            if os.path.exists(pth):
                counts["tools/pro/" + f] = scan_html(pth, rows, "tools/pro/" + f)
    if a.us_english:
        allow = [str(x).lower() for x in ((jload(os.path.join(job, "us-english-ok.json"), {}) or {}).get("allow") or [])]
        rows = [r for r in rows if not any(x in r["text"].lower() for x in allow)]
    seen, uniq = set(), []
    for r in rows:
        k = (r["where"], r["hit"], r["text"])
        if k not in seen:
            seen.add(k); uniq.append(r)
    total = sum(counts.values())
    if not a.quiet:
        print(f"CHECK-ONSCREEN-TEXT: {total} strings in {len(counts)} sources")
        for r in uniq[:80]:
            print(f"  FAIL {r['where']}: {r['kind']} '{r['hit']}' in \"{r['text']}\"")
    print(f"CHECK-ONSCREEN-TEXT{' (US English)' if a.us_english else ''}: {'FAIL' if uniq else 'PASS'} ({len(uniq)} hit(s); " + ("drawn text is American English" if a.us_english else "team names, 'script', 'confirm', 'TODO' and process phrasing never go on screen") + ")")
    if a.json:
        json.dump({"hits": uniq, "sources": counts}, open(a.json, "w", encoding="utf-8"), indent=1)
    return 1 if uniq else 0


if __name__ == "__main__":
    sys.exit(main())
