"""gates_ledger.py: the gate ledger (Chip, 16 Nov 2026; Ty: "The flashes, the mispronunciation should never happen again and never be shown to me.")

<STUDIO_ROOT>/jobs/<job>/gates.json is WRITTEN BY THE GATES (check-final-frames.py, name_gate.py), one entry per output file and gate:
  {"file": "out/pro-short-1.mp4", "size": 123, "mtime": 1763300000, "key": "123-1763300000", "gate": "final-frames" | "names",
   "result": "PASS" | "FAIL", "at": "2026-11-16T21:00:00Z", "details": "..." or {...}}
The Studio (studio/gates.mjs, needs.mjs, jobs.mjs, app.js) shows a video or Short to Ty only when BOTH gates have a PASS for the file as it is NOW (same size and
mtime, so a re-rendered file with an old PASS is "Being checked"); schedule.py refuses to post a file with a missing or failed entry.
The key is size + mtime in whole seconds (a sha1 of a 700 MB render on every Studio poll would be too slow; any re-render changes both).

Python use:   import gates_ledger as GL;  GL.record(job_dir, "out/pro-short-1.mp4", "final-frames", "PASS", "0 flags")
              GL.status(job_dir, "out/pro-short-1.mp4")  ->  {"state": "pass" | "fail" | "checking", "gates": {gate: {...}}}
CLI:          python gates_ledger.py JOB [--file out/x.mp4]      print the ledger rows (and whether each is current)
"""
import json, os, re, sys, time, datetime

GATES = ("final-frames", "names", "voice-speed", "caption-overlap", "decoded-peak", "voice-scratch", "audio-regress", "dead-air", "marshal")          # all must PASS on the current file
SPEED_SINCE = 1794958200                   # voice-speed (Eagle, 17 Nov 2026 18:30 local) is required of files written after this; older files stay as they were
CAPTION_SINCE = 1794989852                 # caption-overlap (Eagle, 18 Nov 2026) is required of footage-Short files written after this; older files stay as they were
PEAK_SINCE = 1795012500                    # decoded-peak (Eagle, 18 Nov 2026 ~11:00 local; Ty: "staticy ... too loud") is required of pro files written after this; older files stay as they were
SCRATCH_SINCE = 1795034665                   # voice-scratch (Chip, 18 Nov 2026 ~14:00 local; Ty: "scratching in the voice", core.md "No scratch") is required of pro-long* and evidence-long* files written after this; older files stay as they were
AUDIOREG_SINCE = 1795091487                   # audio-regress (Chip, 19 Nov 2026; Ty: "did it take out any of our other edits?") is required of every versioned long file an audio rebuild makes (pro-long-v*.mp4, evidence-long-v*.mp4) written after this; recorded by check-audio-regress.py --record against the last approved or shown version
DEADAIR_SINCE = 1795126811                 # dead-air (Eagle, 19 Nov 2026; Ty: "these shorts have alot of long pauses in them") is required of footage-Short files (pro-short-N.mp4) written after this; older files stay as they were
MARSHAL_SINCE = 1795125600                 # marshal (Pixel, 19 Nov 2026 17:00 local; core.md s8: Ty sees a cut only after the gates, the judge and Marshal) is required of Short files (pro-short*) written after this; Marshal records it with `gates_ledger.py JOB --marshal PASS|FIX --file out/pro-short-1.mp4 --note "..."` after reviewing THAT exact file; older files stay as they were
LEDGER = "gates.json"


def job_dir_of(path):
    """The job folder that holds this file: the nearest parent with a job.json (files live in <job>/out/...)."""
    d = os.path.dirname(os.path.abspath(path))
    for _ in range(6):
        if os.path.exists(os.path.join(d, "job.json")):
            return d
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    return None


def file_key(path):
    st = os.stat(path)
    return st.st_size, int(st.st_mtime), f"{st.st_size}-{int(st.st_mtime)}"


def _rel(job_dir, path):
    p = os.path.abspath(path if os.path.isabs(path) else os.path.join(job_dir, path))
    return os.path.relpath(p, job_dir).replace("\\", "/")


def load(job_dir):
    try:
        d = json.load(open(os.path.join(job_dir, LEDGER), encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("entries"), list):
            return d
    except Exception:
        pass
    return {"about": "Written by the gates (gates_ledger.py). One entry per output file and gate; the Studio shows a file only when final-frames AND names are PASS on the current size+mtime.", "entries": []}


def record(job_dir, file, gate, result, details="", extra=None):
    """Write (replace) the entry for (file, gate). `file` is relative to the job folder or absolute. Atomic, with a lock so two gates never lose each other's row."""
    rel = _rel(job_dir, file)
    full = os.path.join(job_dir, rel)
    size, mt, key = file_key(full)
    entry = {"file": rel, "size": size, "mtime": mt, "key": key, "gate": gate, "result": "PASS" if result == "PASS" else "FAIL",
             "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "details": details}
    if extra:
        entry.update(extra)
    lock = os.path.join(job_dir, LEDGER + ".lock")
    t0 = time.time()
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except FileExistsError:
            if time.time() - t0 > 20:          # a stale lock from a crashed run
                try: os.remove(lock)
                except OSError: pass
            time.sleep(0.05)
    try:
        d = load(job_dir)
        d["entries"] = [e for e in d["entries"] if not (e.get("file") == rel and e.get("gate") == gate)] + [entry]
        tmp = os.path.join(job_dir, LEDGER + ".tmp")
        json.dump(d, open(tmp, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        os.replace(tmp, os.path.join(job_dir, LEDGER))
    finally:
        try: os.remove(lock)
        except OSError: pass
    return entry


def _ts(iso):
    try:
        return datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def ty_approval(job_dir, rel, mtime):
    """Ace's ruling 16 Nov 2026: a file Ty approved AFTER it was last modified passes the gates for that exact file ("approved by Ty after watching").
    Clip mode (job.json approved_clips exists): a Short needs its own approved_clips[file].at; the long video needs approved_by_ty + approved_at.
    Otherwise approved_by_ty + approved_at covers every output. Any change to the file (a newer mtime) removes the exemption. Returns the reason text or None."""
    try:
        with open(os.path.join(job_dir, "job.json"), encoding="utf-8-sig") as fh:
            j = json.load(fh)
    except Exception:
        return None
    out = j.get("outputs") or {}
    longs = {str(out.get("video") or "").replace("\\", "/"), str((j.get("review_state") or {}).get("render") or "").replace("\\", "/")} - {""}
    clips = j.get("approved_clips")
    at = None
    if isinstance(clips, dict) and rel not in longs:
        rec = clips.get(rel)
        at = _ts(rec.get("at")) if isinstance(rec, dict) else None
    elif j.get("approved_by_ty"):
        at = _ts(j.get("approved_at"))
    if at is not None and at >= mtime - 1:
        return "approved by Ty after watching (" + datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC") + ", after the file was last modified)"
    return None


def status(job_dir, file):
    """{"state": "pass" (both gates PASS on the current file) | "fail" (a gate FAILED on the current file) | "checking" (a gate has no entry for the current file),
        "gates": {gate: entry or None}, "problems": [text]}"""
    rel = _rel(job_dir, file)
    full = os.path.join(job_dir, rel)
    if not os.path.exists(full):
        return {"state": "checking", "gates": {}, "problems": ["file is missing"]}
    size, mt, key = file_key(full)
    d = load(job_dir)
    got, problems, state = {}, [], "pass"
    for g in GATES:
        if g == "caption-overlap" and (mt < CAPTION_SINCE or not os.path.basename(rel).startswith("pro-short")) and not any(x.get("file") == rel and x.get("gate") == g for x in d["entries"]):
            continue
        if g == "decoded-peak" and (mt < PEAK_SINCE or not os.path.basename(rel).startswith(("pro-", "evidence-long"))) and not any(x.get("file") == rel and x.get("gate") == g for x in d["entries"]):
            continue
        if g == "voice-scratch" and (mt < SCRATCH_SINCE or not os.path.basename(rel).startswith(("pro-long", "evidence-long"))) and not any(x.get("file") == rel and x.get("gate") == g for x in d["entries"]):
            continue
        if g == "audio-regress" and (mt < AUDIOREG_SINCE or not re.match(r"(pro|evidence)-long-v\d", os.path.basename(rel))) and not any(x.get("file") == rel and x.get("gate") == g for x in d["entries"]):
            continue
        if g == "dead-air" and (mt < DEADAIR_SINCE or not os.path.basename(rel).startswith("pro-short") or not os.path.exists(os.path.join(job_dir, "work", "footage-" + re.sub(r"^pro-|\.mp4$", "", os.path.basename(rel)).split(".")[0], "summary.json"))) and not any(x.get("file") == rel and x.get("gate") == g for x in d["entries"]):
            continue
        if g == "marshal" and (mt < MARSHAL_SINCE or not os.path.basename(rel).startswith("pro-short")) and not any(x.get("file") == rel and x.get("gate") == g for x in d["entries"]):
            continue
        if g == "voice-speed" and mt < SPEED_SINCE and not any(x.get("file") == rel and x.get("gate") == g for x in d["entries"]):
            continue
        e = next((x for x in d["entries"] if x.get("file") == rel and x.get("gate") == g), None)
        cur = e if e and e.get("size") == size and abs(int(e.get("mtime", -1)) - mt) <= 1 else None
        got[g] = cur
        if cur is None:
            problems.append(f"{g}: " + ("not run on this version of the file" if e else "no entry"))
            if state == "pass": state = "checking"
        elif cur.get("result") != "PASS":
            problems.append(f"{g}: FAIL")
            state = "fail"
    if state != "pass":
        why = ty_approval(job_dir, rel, mt)
        if why:
            return {"state": "pass", "gates": got, "problems": [], "exempt": why}
    return {"state": state, "gates": got, "problems": problems}


def main():
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument("job"); ap.add_argument("--file", action="append")
    ap.add_argument("--marshal", choices=["PASS", "FIX"], help="Marshal records his verdict on the exact --file(s) as they are now")
    ap.add_argument("--note", default="")
    a = ap.parse_args()
    job = os.path.abspath(a.job)
    if a.marshal:
        if not a.file:
            print("--marshal needs at least one --file"); return 2
        for f in a.file:
            e = record(job, f, "marshal", a.marshal, a.note or a.marshal, extra={"verdict": a.marshal})
            print(f"marshal {a.marshal} recorded: {e['file']} ({e['key']})")
        return 0
    d = load(job)
    files = a.file if a.file else sorted({e["file"] for e in d["entries"]})
    for f in files:
        s = status(job, f)
        print(f"{f}: {s['state'].upper()}" + (f"  ({'; '.join(s['problems'])})" if s["problems"] else "") + (f"  [exempt: {s['exempt']}]" if s.get("exempt") else ""))
        for g in GATES:
            e = (s["gates"].get(g))
            if e:
                dt = e["details"] if isinstance(e["details"], str) else json.dumps(e["details"], ensure_ascii=False)
                print(f"    {g:13s} {e['result']}  {e['at']}  {dt[:140]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
