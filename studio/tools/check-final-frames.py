"""FINAL-FRAMES gate (Chip 16 Nov 2026; Ty/Ace: the viewer pass was plan-only and missed a 1-frame flash at 6:58.3 and a 0.20 s flash at 11:14.6).
Decodes the FINISHED mp4 at its own frame rate (160x90 grey) and flags
  - FLASH-FRAME: one frame (or two) whose difference from BOTH neighbours is high while the neighbours match each other
  - SHORT-SHOT:  two hard cuts 0.5 s or less apart (a shot of 0.5 s or less); a hard cut = a spike in the frame difference (>= 8 grey levels and >= 4x the local median), so dissolves are not cuts
Usage: python studio/tools/check-final-frames.py VIDEO [--json OUT] [--ok JOB/final-frames-ok.json] [--start S --end E] [--quiet]    exit 1 on any flag.
--ok: {"allow": [{"t": 482.0, "why": "the CCTV source's own motion-triggered jump"}]}: a flag within 0.3 s of an entry is listed, not failed (the reason is required).
GATE LEDGER (16 Nov 2026, Ty: "never be shown to me"): when the file sits in a job folder (<job>/out/...), the result is WRITTEN to <job>/gates.json (gate "final-frames", keyed to the file's size + mtime) for every
long and Short output; the Studio shows a file only on a PASS for the CURRENT file, schedule.py refuses to post without one. --no-record skips it. The same gate also runs check-repeat-visuals.py for the current
deliverables (pro-short-N.mp4 against pro-shorts-plan.json, evidence-long.mp4 / video-ours.mp4 against pro-scenes.json): the same picture more than once in a Short or more than twice in 60 s of the long fails.
One gate for every long and Short render (oneshot checks / shorts steps), before the judge: the viewer pass is plan-only plus cut timing; this reads every frame of the FINISHED file."""
import sys, subprocess, json, argparse, numpy as np
ap = argparse.ArgumentParser(); ap.add_argument("video"); ap.add_argument("--json"); ap.add_argument("--ok"); ap.add_argument("--quiet", action="store_true"); ap.add_argument("--start", type=float, default=0); ap.add_argument("--end", type=float, default=0); ap.add_argument("--no-record", action="store_true"); ap.add_argument("--no-repeat", action="store_true")
a = ap.parse_args()
pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", a.video], capture_output=True, text=True).stdout.strip()
n_, d_ = pr.split(",")[0].strip().split("/"); fps = float(n_) / float(d_)
cmd = ["ffmpeg", "-v", "error"] + (["-ss", str(a.start)] if a.start else []) + (["-t", str(a.end - a.start)] if a.end else []) + ["-i", a.video, "-vf", "scale=160:90:flags=area,format=gray", "-f", "rawvideo", "-"]
p = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=10 ** 7)
FS = 160 * 90
frames = []
while True:
    b = p.stdout.read(FS * 500)
    if not b: break
    frames.append(np.frombuffer(b[: len(b) // FS * FS], np.uint8).reshape(-1, 90, 160))
F = np.concatenate(frames).astype(np.int16)
N = len(F)
d1 = np.zeros(N, np.float32)       # d1[i] = |F[i] - F[i-1]|
d1[1:] = np.abs(F[1:] - F[:-1]).reshape(N - 1, -1).mean(1)
d2 = np.zeros(N, np.float32)       # d2[i] = |F[i+1] - F[i-1]|
d2[1:-1] = np.abs(F[2:] - F[:-2]).reshape(N - 2, -1).mean(1)
off = a.start
T = lambda i: off + i / fps
mmss = lambda t: f"{int(t // 60)}:{t % 60:05.2f}"
flags = []
# flash frames whose neighbours match each other (the 'A, X, A' case)
for i in range(2, N - 3):
    for L in (1, 2):
        if i + L + 1 >= N: continue
        a_, b_ = d1[i], d1[i + L]                    # into the flash, out of it
        bridge = float(np.abs(F[i + L] - F[i - 1]).mean())   # frame after the flash vs frame before it
        if a_ >= 6 and b_ >= 6 and bridge < 0.45 * min(a_, b_) and (L == 1 or float(np.abs(F[i + 1] - F[i]).mean()) < 0.45 * min(a_, b_)):
            flags.append({"kind": "FLASH-FRAME", "t": round(T(i), 3), "frames": L, "into": round(float(a_), 1), "out": round(float(b_), 1), "bridge": round(bridge, 1)})
# hard cuts
cuts = []
for i in range(1, N):
    lo, hi = max(1, i - 10), min(N, i + 11)
    nb = np.concatenate([d1[lo:i], d1[i + 1:hi]])
    med = float(np.median(nb)) if len(nb) else 0.0
    if d1[i] >= 8 and d1[i] >= 4 * max(med, 0.5):
        cuts.append(i)
# consecutive spike frames are one TRANSITION (a dissolve is a run of changing frames), not several cuts; a shot is the time between one transition's last frame and the next one's first
clusters = []
for i in cuts:
    # a dissolve steps for a few frames of SIMILAR size; spikes within 3 frames are one transition unless one is much bigger than the other (a hard cut, then another cut)
    if clusters and i - clusters[-1][1] <= 3 and max(d1[i], d1[clusters[-1][1]]) <= 3.0 * min(d1[i], d1[clusters[-1][1]]): clusters[-1][1] = i
    else: clusters.append([i, i])
# a short transition whose in-between frames are NOT between the two pictures (path length >> straight difference) is a flash: another picture shown for a moment (the bare plate, the next scene's first frame)
for c0 in clusters:
    n_ = c0[1] - c0[0] + 1
    if n_ <= 2 and c0[0] >= 2 and c0[1] + 1 < N:
        A, B = F[c0[0] - 1], F[c0[1] + 1]
        path = sum(float(np.abs(F[k] - F[k - 1]).mean()) for k in range(c0[0], c0[1] + 2))
        direct = max(1.0, float(np.abs(B - A).mean()))
        if path / direct >= 1.5 and path >= 12:
            flags.append({"kind": "FLASH-FRAME", "t": round(T(c0[0]), 3), "frames": n_, "into": round(float(d1[c0[0]]), 1), "out": round(float(d1[min(N - 1, c0[1] + 1)]), 1), "bridge": round(direct, 1)})
for c0, c1 in zip(clusters, clusters[1:]):
    ln = (c1[0] - c0[1]) / fps
    if ln <= 0.5 + 1e-6:
        flags.append({"kind": "SHORT-SHOT", "t": round(T(c0[0]), 3), "len_s": round(ln, 3), "cuts": [round(T(c0[0]), 3), round(T(c1[0]), 3)]})
# one row per place (a flash also makes two spikes)
flags.sort(key=lambda f: f["t"]); out = []
for f in flags:
    if out and abs(f["t"] - out[-1]["t"]) < 0.6 and f["kind"] != out[-1]["kind"]:
        if f["kind"] == "FLASH-FRAME": out[-1] = f
        continue
    if out and abs(f["t"] - out[-1]["t"]) < 0.05: continue
    out.append(f)
allow = []
if a.ok:
    try: allow = [e for e in json.load(open(a.ok, encoding='utf-8')).get('allow', []) if e.get('why')]
    except Exception: allow = []
listed = [f for f in out if any(abs(f['t'] - e['t']) <= 0.3 for e in allow)]
out = [f for f in out if f not in listed]
for f in listed:
    print(f"  allowed {f['kind']} {mmss(f['t'])}: " + next(e['why'] for e in allow if abs(f['t'] - e['t']) <= 0.3))
for f in out:
    print(f"  FAIL {f['kind']:11s} {mmss(f['t'])}  " + (f"{f['frames']} frame(s) differ from both neighbours (in {f['into']}, out {f['out']} grey levels; neighbours differ by {f['bridge']})" if f["kind"] == "FLASH-FRAME" else f"a shot of {f['len_s']:.2f} s between hard cuts at {mmss(f['cuts'][0])} and {mmss(f['cuts'][1])}"))
# ---- repeated pictures (plan based) and the gate ledger
import os, re, importlib.util
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gates_ledger as GL
vid = os.path.abspath(a.video).replace("\\", "/")
jd = GL.job_dir_of(vid)
rel = os.path.relpath(vid, jd).replace("\\", "/") if jd else None
scope = None
bn = os.path.basename(vid)
if jd and os.path.dirname(rel) == "out":
    m_ = re.fullmatch(r"pro-(short-\d+)\.mp4", bn)
    if m_: scope = m_.group(1)
    elif bn in ("evidence-long.mp4", "video-ours.mp4"): scope = "long"
rep_rows, rep_note = [], ""
if scope and not a.no_repeat and not a.start and not a.end:
    try:
        spec_ = importlib.util.spec_from_file_location("check_repeat_visuals", os.path.join(HERE, "check-repeat-visuals.py"))
        RV = importlib.util.module_from_spec(spec_); sys.modules["check_repeat_visuals"] = RV; spec_.loader.exec_module(RV)
        rep_rows, rep_note = RV.repeat_rows(jd, scope)
    except Exception as e:
        rep_rows, rep_note = [{"kind": "REPEAT", "what": f"the repeated-picture check could not run ({type(e).__name__}: {str(e)[:120]})", "fix": "fix the plan so check-repeat-visuals.py can read it"}], "error"
for r in rep_rows:
    print(f"  FAIL REPEAT      {r['what']}  -> {r['fix']}")
bad = bool(out) or bool(rep_rows)
print(f"FINAL-FRAMES {a.video.split('/')[-1]}: {N} frames at {fps:g} fps, {len(clusters)} cuts/transitions; " + (("FAIL (%d flag(s), %d repeated picture(s))" % (len(out), len(rep_rows))) if bad else "PASS (0 flags)"))
if a.json: json.dump({"flags": out, "repeats": rep_rows, "cuts": [round(T(i), 3) for i in cuts]}, open(a.json, "w"), indent=1)
if jd and not a.no_record and not a.start and not a.end:
    det = {"frames": N, "fps": fps, "transitions": len(clusters), "flags": [{k: v for k, v in f.items() if k != "cuts"} for f in out], "allowed": [{"t": f["t"], "kind": f["kind"]} for f in listed],
           "repeat_check": rep_note or "not run for this file name", "repeats": [{k: r[k] for k in ("what",) if k in r} for r in rep_rows]}
    try:
        GL.record(jd, rel, "final-frames", "FAIL" if bad else "PASS", det)
        print(f"  gate ledger: {rel} final-frames {'FAIL' if bad else 'PASS'} -> {os.path.join(jd, 'gates.json')}")
    except Exception as e:
        print(f"  gate ledger: could not write ({e})")
        bad = True
sys.exit(1 if bad else 0)
