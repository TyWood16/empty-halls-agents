"""name_gate.py: the NAME GATE (Chip, 16 Nov 2026; Ty: "The flashes, the mispronunciation should never happen again and never be shown to me.")

Two parts, one result per output file (written to JOB/gates.json as gate "names"):

 (a) PRE-VOICING AUDIT (no audio needed; faceless.py runs it before ANY ElevenLabs credit is spent, oneshot runs it again at the checks / shorts steps).
     Every proper noun the narrator says (people, places; the same finder as check-names.py) in the scope's own blocks must be one of
       - a common English word (check-names' built-in list, or names.json "common": true), or
       - in JOB/names.json, checked (say + source), AND
           * if names.json gives it a respelling: that respelling REACHES THE VOICE (pronounce.json "blocks"/"shorts"/"shorts_blocks" carries it for the block that says it), and
           * if it is UNFAMILIAR (it has a respelling, or names.json "unfamiliar": true): Ty has picked it (names-pick-answers.json has a variant or his own recording for it, or
             names.json "ty_pick", or his recorded ear approval in name-phones-overrides.json). An unpicked name STOPS the build before voicing and a needs_ty entry in job.json pushes Ty.
 (b) POST-VOICING: name-phones.py (wav2vec2 phonemes against the pass pattern for the name, Ty's pick as the reference; NOT Whisper's spelling: Whisper hears Lorincz as "Lawrence")
     for EVERY instance of a respelled name in the scope: pass (or soft, a near sound listed for Ty's ear) is PASS; a FAIL, a name with NO pattern (name-patterns.json), or an instance
     "pending Ty's ear" is a FAIL unless Ty ear-approved that instance in name-phones-overrides.json. A name-phones file older than the voiced take is a FAIL (re-run it).

Usage:
  python studio/tools/name_gate.py JOB --scope long|short-N [--file out/pro-short-1.mp4] [--record] [--audit-only] [--needs] [--run-phones]
     --record       write the result to JOB/gates.json for --file (after (b) as well)
     --audit-only   only part (a) (before voicing); exit 1 and print what is missing
     --needs        on an unpicked / unknown name, add a needs_ty entry to JOB/job.json (the Studio pushes it to Ty's phone)
     --run-phones   (b) re-runs name-phones.py (venv, CPU) when its json is missing or older than the voiced take
Exit 0 = PASS, 1 = FAIL.
"""
import importlib.util, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
VENV_PY = os.environ.get("EH_VENV_PY", "<STUDIO_ROOT>/tts/venv/Scripts/python.exe")


def jload(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8-sig"))
    except Exception:
        return default


def _mod(name, fn):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, fn))
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


_ENGLISH = None


def english_words(job):
    """Lowercase words seen anywhere in our own scripts (every job's script.md): a capitalised word that also appears in lowercase there is an ordinary English word
    ("Days" opening a sentence), not a name. Names like Lorincz never appear in lowercase."""
    global _ENGLISH
    if _ENGLISH is None:
        import glob
        words = set()
        for f in glob.glob(os.path.join(os.path.dirname(os.path.abspath(job)), "*", "script*.md")):
            try:
                for ln in open(f, encoding="utf-8", errors="replace").read().splitlines():
                    if ln.startswith(("[", "#", "---")) or re.match(r"^[a-z_]+\s*:", ln) or "/" in ln or "_" in ln:
                        continue                      # a cue, a heading, front matter, a path: not narration
                    for w in re.findall(r"\b[a-z][a-z']{2,}\b", ln):
                        words.add(w)
            except OSError:
                pass
        _ENGLISH = words
    return _ENGLISH


def scope_of_file(path):
    bn = os.path.basename(path)
    m = re.match(r"(?:pro-|footage-)?(short-\d+)", bn)
    if m:
        return m.group(1)
    return "long"


def blocks_for(job, scope):
    """[(block index, spoken text)] for the long narration or one Short, from the job's script.md (faceless.py's own parsers)."""
    fl = _mod("faceless_ng", "faceless.py")
    fm, sections = fl.parse_script(os.path.join(job, "script.md"))
    if scope == "long":
        bl = fl.narration_blocks(sections.get("narration", ""))
    else:
        bl = fl.short_blocks(sections, scope)
    return [(i, re.sub(r"\[[^\]]*\]", " ", b["text"])) for i, b in enumerate(bl)]


def pron_for_block(pj, scope, bi):
    if scope == "long":
        return dict((pj.get("blocks") or {}).get(str(bi), {}))
    base = dict(pj.get("shorts") or {})
    base.update(((pj.get("shorts_blocks") or {}).get(scope) or {}).get(str(bi), {}))
    return base


def has_ty_pick(job, name, entry, ov_names):
    ans = jload(os.path.join(job, "names-pick-answers.json"), {}) or {}
    a = ans.get(name)
    if a and a != "none":
        return f"Say it right pick {a}"
    if entry.get("ty_pick"):
        return "names.json ty_pick"
    if name in ov_names:
        return "ear approval in name-phones-overrides.json"
    try:
        import glob
        if glob.glob(os.path.join(job, "work", "names-pick", f"{name}-ty-*.wav")):
            return "Ty's own recording"
    except Exception:
        pass
    return None


def picked_respells(job, name):
    """The respelling(s) of the variant Ty picked on Say it right (names-pick.json + names-pick-answers.json), lowercase."""
    ans = (jload(os.path.join(job, "names-pick-answers.json"), {}) or {}).get(name)
    out = set()
    for x in (jload(os.path.join(job, "names-pick.json"), {}) or {}).get("names", []):
        if x.get("name") == name:
            for v in x.get("variants", []):
                if v.get("id") == ans and v.get("respell"):
                    out.add(v["respell"].strip().lower())
    return out


def add_needs(job, items):
    """Push Ty: job.json needs_ty [{id, title, note, href}] (studio/needs.mjs reads it, one push per new id)."""
    jp = os.path.join(job, "job.json")
    j = jload(jp)
    if not isinstance(j, dict) or not items:
        return
    cur = j.get("needs_ty")
    cur = cur if isinstance(cur, list) else []
    have = {(q.get("id") if isinstance(q, dict) else None) for q in cur}
    changed = False
    for it in items:
        if it["id"] not in have:
            cur.append(it); changed = True
    if changed:
        j["needs_ty"] = cur
        tmp = jp + ".tmp"
        json.dump(j, open(tmp, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
        os.replace(tmp, jp)


def audit(job, scope, needs=False):
    """Part (a). Returns {"ok": bool, "problems": [str], "names": int, "stops_before_voicing": bool}."""
    cn = _mod("check_names_ng", "check-names.py")
    names = jload(os.path.join(job, "names.json"), None)
    pj = jload(os.path.join(job, "pronounce.json"), {}) or {}
    ov = {e.get("name") for e in (jload(os.path.join(job, "name-phones-overrides.json"), {}) or {}).get("overrides", [])
          if e.get("status") == "approved" and e.get("approved_by")}
    problems, ask = [], []
    try:
        blocks = blocks_for(job, scope)
    except Exception as e:
        return {"ok": False, "problems": [f"cannot read the {scope} narration from script.md ({type(e).__name__}: {str(e)[:120]})"], "names": 0, "stops_before_voicing": True}
    if names is None:
        names = {}
        problems.append("no names.json in the job (Atlas/Vault write it; check-names.py --init drafts it)")
    seen = {}
    mid = set()                                # words capitalised in the MIDDLE of a sentence anywhere in this scope's lines: names, never plain words
    for _, text in blocks:
        for sent in re.split(r"(?<=[.!?])\s+|\n", text):
            for w in sent.split()[1:]:
                w = re.sub(r"[^A-Za-z']", "", w)
                if w[:1].isupper():
                    mid.add(re.sub(r"'s$", "", w))
    for bi, text in blocks:
        pron = pron_for_block(pj, scope, bi)
        for n in cn.names_in(text):
            e = names.get(n) or {}
            if e.get("common"):
                continue
            if not e and n not in mid and n.lower() in english_words(job):
                continue                       # an ordinary English word that opens a sentence (Days, Soon, Nothing), not a name
            first = seen.setdefault(n, bi)
            if not e:
                problems.append(f"block {bi}: \"{n}\" is not in names.json (a proper noun with no checked pronunciation)")
                ask.append((n, "unknown"))
                continue
            if not (e.get("checked") and e.get("say") and e.get("source")):
                problems.append(f"block {bi}: \"{n}\" is in names.json but not checked (needs say + source)")
                ask.append((n, "unchecked"))
                continue
            resp = (e.get("respell") or "").strip()
            if resp:
                got = pron.get(n)
                if not got:
                    problems.append(f"block {bi}: \"{n}\" has the respelling \"{resp}\" in names.json but pronounce.json does not send it to the voice for this block (the voice would read the plain spelling)")
                    continue
                if got.strip().lower() not in {resp.lower()} | picked_respells(job, n):
                    problems.append(f"block {bi}: \"{n}\" is voiced as \"{got}\" but names.json says \"{resp}\" and Ty's pick says {sorted(picked_respells(job, n)) or 'nothing'}")
            if (resp or e.get("unfamiliar")) and not has_ty_pick(job, n, e, ov):
                if (n, "unpicked") not in ask:
                    problems.append(f"\"{n}\" is an unfamiliar name with no pick from Ty on Say it right (first said in block {first})")
                    ask.append((n, "unpicked"))
    if needs and ask:
        jid = os.path.basename(job)
        add_needs(job, [{"id": f"name-pick-{re.sub(r'[^a-z0-9]+', '-', n.lower())}", "title": f"Pick how the narrator says \"{n}\"" if why == "unpicked" else f"A name needs a checked pronunciation: \"{n}\"",
                         "note": "The build is stopped before any voice is paid for until this is answered." if why == "unpicked" else "Atlas adds it to names.json with a source; then Ty's pick if it is unfamiliar.",
                         "href": f"/static/say-it-right.html?job={jid}"} for n, why in dict.fromkeys(ask)])
    return {"ok": not problems, "problems": problems, "names": len(seen), "stops_before_voicing": bool(problems)}


def phones_file(job, scope):
    return os.path.join(job, "name-phones.json" if scope == "long" else f"name-phones-{scope}.json")


def timeline_file(job, scope):
    return os.path.join(job, "out", ("video-ours" if scope == "long" else scope) + ".timeline.json")


def run_phones(job, scope):
    cmd = [VENV_PY, "-I", os.path.join(HERE, "name-phones.py"), job, "--device", "cpu"] + ([] if scope == "long" else ["--vertical", scope])
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=0x08000000 if os.name == "nt" else 0)
    return r.returncode, (r.stdout or "")[-400:]


def post_voice(job, scope, rerun=False):
    """Part (b). Returns {"ok", "problems", "pass", "soft", "ear_approved", "pending_ear", "fail"}."""
    pf, tf = phones_file(job, scope), timeline_file(job, scope)
    out = {"ok": False, "problems": [], "pass": 0, "soft": 0, "ear_approved": 0, "pending_ear": [], "fail": [], "soft_list": []}
    stale = (not os.path.exists(pf)) or (os.path.exists(tf) and os.path.getmtime(pf) < os.path.getmtime(tf) - 1)
    if stale and rerun:
        run_phones(job, scope)
        stale = (not os.path.exists(pf)) or (os.path.exists(tf) and os.path.getmtime(pf) < os.path.getmtime(tf) - 1)
    if not os.path.exists(pf):
        out["problems"].append(f"{os.path.basename(pf)} does not exist: name-phones.py has not read the voiced {scope} (it needs voice-qc's word times)")
        return out
    if stale:
        out["problems"].append(f"{os.path.basename(pf)} is older than the voiced take ({os.path.basename(tf)}): the names were not re-read after the voice changed")
        return out
    d = jload(pf, {}) or {}
    ov = {}
    for e in (jload(os.path.join(job, "name-phones-overrides.json"), {}) or {}).get("overrides", []):
        ov[(e.get("scope", "long"), int(e.get("block", -1)), e.get("name", ""))] = e
    for x in d.get("instances", []):
        v = x.get("verdict")
        if v == "pass":
            out["pass"] += 1
        elif v == "soft":
            out["soft"] += 1; out["soft_list"].append(f"{x['name']} block {x['block']}")
        else:
            e = ov.get((scope, int(x["block"]), x["name"]))
            if e and e.get("status") == "approved" and e.get("approved_by"):
                out["ear_approved"] += 1
            elif e and e.get("status") == "pending_ear":
                out["pending_ear"].append(f"{x['name']} block {x['block']} ({x.get('phones', '')})")
            else:
                out["fail"].append(f"{x['name']} block {x['block']} voiced \"{x.get('respell', '')}\" heard as [{x.get('phones', '')}]")
    for u in d.get("unpatterned", []):
        e = ov.get((scope, int(u["block"]), u["name"]))
        if e and e.get("status") == "approved" and e.get("approved_by"):
            out["ear_approved"] += 1
        else:
            out["fail"].append(f"{u['name']} block {u['block']}: respelled \"{u['respell']}\" but name-phones has NO pattern for it (add one to studio/tools/name-patterns.json, or Ty ear-approves each instance)")
    if out["fail"]:
        out["problems"].append(f"{len(out['fail'])} name instance(s) FAIL: " + "; ".join(out["fail"][:6]))
    if out["pending_ear"]:
        out["problems"].append(f"{len(out['pending_ear'])} name instance(s) pending Ty's ear (not ear-approved): " + "; ".join(out["pending_ear"][:8]))
    out["ok"] = not out["problems"]
    return out


def evaluate(job, scope, rerun=False, needs=False):
    a = audit(job, scope, needs=needs)
    b = post_voice(job, scope, rerun=rerun)
    ok = a["ok"] and b["ok"]
    problems = [f"audit: {p}" for p in a["problems"]] + [f"phonemes: {p}" for p in b["problems"]]
    summ = (f"{scope}: audit {'ok' if a['ok'] else 'FAIL'} ({a['names']} names); phonemes {b['pass']} pass, {b['soft']} soft (near sound, on Ty's listen list), "
            f"{b['ear_approved']} ear-approved by Ty, {len(b['pending_ear'])} pending Ty's ear, {len(b['fail'])} fail")
    return {"ok": ok, "summary": summ, "problems": problems, "audit": a, "phones": b}


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("job"); ap.add_argument("--scope"); ap.add_argument("--file"); ap.add_argument("--record", action="store_true")
    ap.add_argument("--audit-only", action="store_true"); ap.add_argument("--needs", action="store_true"); ap.add_argument("--run-phones", action="store_true")
    a = ap.parse_args()
    job = os.path.abspath(a.job).replace("\\", "/")
    scope = a.scope or (scope_of_file(a.file) if a.file else "long")
    if a.audit_only:
        r = audit(job, scope, needs=a.needs)
        for p in r["problems"]:
            print("  FAIL NAME " + p)
        print(f"NAME-AUDIT {os.path.basename(job)} {scope}: {r['names']} names; " + ("PASS" if r["ok"] else "FAIL (stop before voicing: no ElevenLabs credits spent)"))
        return 0 if r["ok"] else 1
    r = evaluate(job, scope, rerun=a.run_phones, needs=a.needs)
    for p in r["problems"]:
        print("  FAIL NAME " + p)
    print(f"NAME-GATE {os.path.basename(job)} {r['summary']}: " + ("PASS" if r["ok"] else "FAIL"))
    if a.record and a.file:
        sys.path.insert(0, HERE)
        import gates_ledger as GL
        GL.record(job, a.file, "names", "PASS" if r["ok"] else "FAIL", {"summary": r["summary"], "problems": r["problems"], "soft": r["phones"].get("soft_list", [])})
        print(f"  gate ledger: {a.file} names {'PASS' if r['ok'] else 'FAIL'}")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
