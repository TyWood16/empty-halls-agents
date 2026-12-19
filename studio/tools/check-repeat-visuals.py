"""check-repeat-visuals.py: the same picture or graphic over and over (Chip, 16 Nov 2026; Ty on Patterson Short 3: "weird cut... like 5 times", the illustrative "Welcome" phone graphic
cut to 4-5 times in about 12 s).

RULE (Ace's ruling, 16 Nov 2026; Ty's complaint was ONE graphic cutting in and out 5 times in 12 s): the same visual asset (a still image, a designed card, or one moment of a tape clip)
appears at most TWICE in a Short and at most TWICE in any 60 s of the long video, and NEVER alternates (A, B, A, B: Shorts = four scenes in a row, long = within 15 s), unless the extra scene is marked a
deliberate callback in the plan (`"callback": true` with `"callback_why"`). A scene's own second picture (plate_b, a re-crop inside the scene) and back-to-back scenes on one picture are one appearance.
Maps and backdrops that sit under different labels or zooms count as the same picture only when the frame looks the same: a map's key includes its zoom and centre (zoom to the nearest 0.5, centre to the nearest 0.2).
Asset key: plate.img (path), or plate.file + the start second (one moment of a clip; a different moment of the same tape is a different shot).
Plan based (pro-shorts-plan.json clips for Shorts; pro-scenes.json compiled to times for the long video), so it runs before any render. check-final-frames.py calls it for every file it
records, so the result lands in gates.json inside the final-frames gate.

Usage: python studio/tools/check-repeat-visuals.py JOB [--clip short-N | --long] [--json OUT]     exit 1 on any repeat
Module: repeat_rows(job_dir, scope) -> (rows, note)   scope = "long" | "short-N"
"""
import importlib.util, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOW_S = 60.0
MAX_SHORT = 2
MAX_LONG = 2
ALT_S = 15.0


def jload(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def key_of(pl):
    if not isinstance(pl, dict):
        return None
    img = pl.get("img")
    if img:
        k = str(img).replace("\\", "/")
        if "/maps/" in k or os.path.basename(k).startswith(("pm-", "map-")):     # a map under another zoom or centre does not look the same
            z = round(float(pl.get("z0", 1.0) or 1.0) * 2) / 2
            k += f"|z{z:g}|{round(float(pl.get('cx', 0.5) or 0.5) / 0.2) * 0.2:.1f},{round(float(pl.get('cy', 0.5) or 0.5) / 0.2) * 0.2:.1f}"
        return k
    f = pl.get("file")
    if f:
        return f"{str(f).replace(chr(92), '/')}@{round(float(pl.get('start', 0) or 0))}"
    return None


def label_of(k):
    return k.split("/")[-1].split("|")[0]


def short_rows(job, clip):
    plan = jload(os.path.join(job, "pro-shorts-plan.json"), {}) or {}
    c = (plan.get("clips") or {}).get(clip)
    if not c:
        return [], f"{clip}: no pro-shorts-plan entry (footage Short: backdrops are shared by design)"
    seen = {}
    prev = set()
    for s in c.get("scenes", []):
        if s.get("callback"):
            prev = set()
            continue
        ks = {k for k in (key_of(s.get("plate")), key_of(s.get("plate_b"))) if k}
        for k in ks:
            if k in prev:            # the scene right before already showed this picture: a re-crop / punch-in of one picture is one appearance
                continue
            seen.setdefault(k, []).append(s.get("id"))
        prev = ks
    rows = []
    for k, ids in seen.items():
        if len(ids) > MAX_SHORT:
            rows.append({"kind": "REPEAT", "asset": k, "scenes": ids, "count": len(ids),
                         "what": f"{label_of(k)} is the picture of {len(ids)} separate scenes in this Short ({', '.join(map(str, ids))}); the limit is {MAX_SHORT}",
                         "fix": 'use a different picture for the later scenes, or mark a deliberate callback with "callback": true and "callback_why" on that scene'})
    seq = []                                         # one key per appearance, in order (back-to-back scenes on one picture already merged above)
    prev = None
    for s in c.get("scenes", []):
        if s.get("callback"):
            prev = None
            continue
        k = key_of(s.get("plate"))
        if k and k != prev:
            seq.append((k, s.get("id")))
        prev = k
    for i in range(len(seq) - 3):
        a, b, a2, b2 = seq[i], seq[i + 1], seq[i + 2], seq[i + 3]
        if a[0] == a2[0] and b[0] == b2[0] and a[0] != b[0]:
            rows.append({"kind": "REPEAT", "asset": a[0], "scenes": [a[1], b[1], a2[1], b2[1]], "count": 2,
                         "what": f"{label_of(a[0])} and {label_of(b[0])} alternate A-B-A-B in four scenes in a row ({a[1]}, {b[1]}, {a2[1]}, {b2[1]})",
                         "fix": "give the later scenes different pictures, or mark a deliberate callback"})
            break
    return rows, f"{clip}: {len(c.get('scenes', []))} scenes, {len(seen)} distinct pictures"


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def long_rows(job, name="video-ours"):
    PRO = os.path.join(HERE, "pro")
    cts = load_mod("check_text_safe_rv", os.path.join(PRO, "check-text-safe.py"))
    PL = cts.load_pro()
    wk = os.path.join(job, "work", "textsafe")
    cts.borrow_work(job, wk)
    spec, T, scenes, t_end, ws, chunks = cts.compile_plan(PL, job, name, "pro-scenes.json", wk)
    apps = {}
    for s in scenes:
        if s.get("callback"):
            continue
        segs = [(s["t0"], s["plate"])]
        if "plate_b" in s and s.get("plate_b_at") is not None:
            segs.append((float(s["plate_b_at"]), s["plate_b"]))
        last = None
        for t0, pl in segs:
            k = key_of(pl)
            if not k or k == last:
                continue
            last = k
            lst = apps.setdefault(k, [])
            if lst and abs(lst[-1][1] - s["t0"]) < 0.06 and lst[-1][2] == k and lst[-1][3] == s["id"]:
                continue
            lst.append((t0, s["t0"], k, s["id"]))
    rows = []
    for k, lst in apps.items():
        ts = sorted(a[0] for a in lst)
        # merge appearances of one picture that run straight on from each other (a scene change on the same picture)
        merged = []
        for t in ts:
            if merged and t - merged[-1] < 0.06:
                continue
            merged.append(t)
        for i in range(len(merged)):
            inwin = [t for t in merged if merged[i] <= t < merged[i] + WINDOW_S]
            if len(inwin) > MAX_LONG:
                rows.append({"kind": "REPEAT", "asset": k, "t": round(merged[i], 2), "count": len(inwin),
                             "what": f"{label_of(k)} comes up {len(inwin)} times in {WINDOW_S:.0f} s from {int(merged[i] // 60)}:{merged[i] % 60:04.1f} (limit {MAX_LONG})",
                             "fix": 'a different picture for the later ones, or "callback": true with "callback_why" on a deliberate return'})
                break
    ev = sorted((t, k) for k, lst in apps.items() for t, *_ in lst)
    merged_ev = [e for i, e in enumerate(ev) if i == 0 or e[1] != ev[i - 1][1]]
    for i in range(len(merged_ev) - 3):
        (t0, a), (t1, b), (t2, a2), (t3, b2) = merged_ev[i:i + 4]
        if a == a2 and b == b2 and a != b and t3 - t0 <= ALT_S:
            rows.append({"kind": "REPEAT", "asset": a, "t": round(t0, 2), "count": 2,
                         "what": f"{label_of(a)} and {label_of(b)} alternate A-B-A-B inside {t3 - t0:.1f} s from {int(t0 // 60)}:{t0 % 60:04.1f}",
                         "fix": "different pictures for the later cuts, or a deliberate callback"})
            break
    return rows, f"long: {len(scenes)} scenes, {len(apps)} distinct pictures"


def repeat_rows(job_dir, scope):
    job = os.path.abspath(job_dir).replace("\\", "/")
    if scope == "long":
        if not os.path.exists(os.path.join(job, "pro-scenes.json")):
            return [], "long: no pro-scenes.json"
        return long_rows(job)
    return short_rows(job, scope)


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("job"); ap.add_argument("--clip"); ap.add_argument("--long", action="store_true"); ap.add_argument("--json")
    a = ap.parse_args()
    scopes = ["long"] if a.long else ([a.clip] if a.clip else ["long"] + sorted(
        ((jload(os.path.join(a.job, "pro-shorts-plan.json"), {}) or {}).get("clips") or {}).keys()))
    allrows = []
    for sc in scopes:
        rows, note = repeat_rows(a.job, sc)
        for r in rows:
            print(f"  FAIL REPEAT {sc}: {r['what']} -> {r['fix']}")
        print(f"REPEAT-VISUALS {sc}: {note}; " + ("FAIL (%d)" % len(rows) if rows else "PASS"))
        allrows += [dict(r, scope=sc) for r in rows]
    if a.json:
        json.dump({"flags": allrows}, open(a.json, "w", encoding="utf-8"), indent=1)
    return 1 if allrows else 0


if __name__ == "__main__":
    sys.exit(main())
