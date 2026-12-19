"""deadair.py: the "no long pauses" measurement (Eagle, 19 Nov 2026; Ty: "these shorts have alot of long pauses in them").

Measures the voice-and-tape track of a footage Short BEFORE the music bed (evidence-short.py writes work/footage-short-N/voice-tape.wav; the final mix has the drone in it, so it
cannot be used). A run is "silent" when its 20 ms RMS sits under the stem's own floor (the quietest of -50 dBFS and 30 dB under the stem's loud level), so tape room tone counts as silence the
way a viewer hears it. Limits (desk/rules/shorts.md, Formats and lengths):
  line gap    0.35 s  between narration lines (both neighbours narration, no tape sound in between)         FAIL
  end tail    1.00 s  after the last line (the last sound to the end of the clip)                            FAIL
  silent run  1.50 s  of silent picture (no voice, no tape sound; a silent-tape piece, or the gap before it)  FAIL
  tape pause  0.80 s  a silence inside or at the edge of a tape piece that has its own sound                 FLAG (trimmed to about 0.4 s only after Atlas OKs each trim; never a FAIL)

Python:  import deadair; res = deadair.analyze(stem_wav, pieces, total)      res = {"ok": bool, "fails": [...], "flags": [...], "runs": [...]}
CLI:     python deadair.py JOB short-N [--rebuild] [--json out.json] [--record out/pro-short-N.mp4]
         exit 1 when a limit FAILS; --rebuild rebuilds the stem from the job's existing work files when evidence-short.py has not written one yet (an older build);
         --record writes the gate "dead-air" to JOB/gates.json (gates_ledger).
"""
import json, os, subprocess, sys
import numpy as np

MAX_LINE_GAP = 0.35
MAX_END_TAIL = 1.0
MAX_SILENT_RUN = 1.5
TAPE_PAUSE_FLAG = 0.8
TIKTOK_MIN_S = 65.0
WIN = 0.02
SR = 16000
MIN_RUN = 0.15            # runs shorter than this are never reported
EPS = 0.04                # measurement slack (two 20 ms windows)

HERE = os.path.dirname(os.path.abspath(__file__))


def load_mono(path, sr=SR):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.float32)


def env_db(x, win=WIN, sr=SR):
    n = int(sr * win)
    k = len(x) // n
    if k == 0:
        return np.zeros(0)
    return 20 * np.log10(np.sqrt((x[:k * n].reshape(k, n) ** 2).mean(1)) + 1e-9)


def threshold(e):
    """The stem's silence floor: -50 dBFS, or 30 dB under its loud level when that is lower (a quiet stem), never under -62."""
    if not len(e):
        return -50.0
    loud = float(np.percentile(e, 90))
    return float(max(-62.0, min(-50.0, loud - 30.0)))


def runs_below(e, thr, win=WIN, min_len=MIN_RUN):
    """thr: one dB value, or one per window (tape pieces carry their own room tone, so they get their own floor)."""
    q = (e < thr) if np.isscalar(thr) else (e < np.asarray(thr)[:len(e)])
    out, s = [], None
    for i, v in enumerate(list(q) + [False]):
        if v and s is None:
            s = i
        if not v and s is not None:
            if (i - s) * win >= min_len:
                out.append((round(s * win, 3), round(i * win, 3)))
            s = None
    return out


def analyze(stem, pieces, total=None):
    """pieces: [{"id", "type" ("beat"|"tape"), "t0", "t1", "audio" ("none" for a silent exhibit)}]. Returns the result dict."""
    x = load_mono(stem)
    e = env_db(x)
    T = len(e) * WIN
    total = float(total or T)
    thr = threshold(e)
    thr_arr = np.full(len(e), thr)
    for p in pieces:        # inside a tape piece with its own sound the floor is 17 dB under that piece's loud level (its room tone sits near -38 dB beside speech near -16)
        if p["type"] == "tape" and p.get("audio") != "none":
            i0, i1 = int(p["t0"] / WIN), min(len(e), int(p["t1"] / WIN))
            if i1 - i0 > 10:
                thr_arr[i0:i1] = max(-48.0, float(np.percentile(e[i0:i1], 90)) - 17.0)
    runs = runs_below(e, thr_arr)
    fails, flags, rep = [], [], []
    for (a, b) in runs:
        if b >= T - 0.05 or b >= total - 0.05:
            a_, b_ = a, total
            kind, lim = "end tail", MAX_END_TAIL
        else:
            ov = [p for p in pieces if p["t1"] > a + 0.02 and p["t0"] < b - 0.02]
            tape_snd = [p for p in ov if p["type"] == "tape" and p.get("audio") != "none"]
            tape_none = [p for p in ov if p["type"] == "tape" and p.get("audio") == "none"]
            if tape_snd:
                kind, lim = "tape pause", TAPE_PAUSE_FLAG
            elif tape_none:
                kind, lim = "silent picture", MAX_SILENT_RUN
            else:
                kind, lim = "line gap", MAX_LINE_GAP
            a_, b_ = a, b
        L = b_ - a_
        where = ",".join(p["id"] for p in pieces if p["t1"] > a_ + 0.02 and p["t0"] < b_ - 0.02) or "-"
        row = {"kind": kind, "t0": round(a_, 2), "t1": round(b_, 2), "len": round(L, 2), "limit": lim, "pieces": where}
        rep.append(row)
        if L > lim + EPS:
            (flags if kind == "tape pause" else fails).append(row)
    return {"ok": not fails, "threshold_db": round(thr, 1), "length_s": round(total, 2), "fails": fails, "flags": flags, "runs": rep,
            "silent_total_s": round(sum(r["len"] for r in rep), 2)}


def describe(r):
    return f"{r['kind']} {r['t0']:.2f}-{r['t1']:.2f} s = {r['len']:.2f} s (limit {r['limit']:g}; {r['pieces']})"


# ---------------------------------------------------------------- stems
def pieces_of(job, clip):
    sm = json.load(open(os.path.join(job, "work", "footage-" + clip, "summary.json"), encoding="utf-8"))
    specs = json.load(open(os.path.join(job, "footage-shorts.json"), encoding="utf-8"))["clips"]
    spec = specs[clip] if clip in specs else specs[clip.rsplit("-", 1)[0]]      # Eagle 19 Nov 2026: an option build "short-1-tight" (evidence-short.py --suffix=-tight) reads the spec of "short-1"
    audio = {p["id"]: p.get("audio") for p in spec["pieces"]}
    lead = {p["id"]: float(p.get("lead", 0.12)) for p in spec["pieces"]}
    ps = [{"id": p["id"], "type": p["type"], "t0": p["t0"], "t1": p["t1"], "audio": audio.get(p["id"]), "lead": lead.get(p["id"], 0.12)} for p in sm["pieces"]]
    return ps, sm["length_s"], sm


def rebuild_stem(job, clip, out=None):
    """Voice-and-tape track from an older build's own files: the processed tape (all-a-proc.wav) plus each narration block (narr-<piece>.wav) at its beat's start + lead. No bed. Used until a
    build writes work/footage-<clip>/voice-tape.wav itself (the tape gain is not stored, so tape is at unity here: only a relative floor is used, which the thresholds allow for)."""
    wd = os.path.join(job, "work", "footage-" + clip)
    ps, total, _ = pieces_of(job, clip)
    SR48 = 48000
    n = int(round(total * SR48)) + SR48
    mix = np.zeros(n, np.float32)
    proc = load_mono(os.path.join(wd, "all-a-proc.wav"), SR48)
    mix[:min(n, len(proc))] += proc[:n]
    for p in ps:
        f = os.path.join(wd, "narr-" + p["id"] + ".wav")
        if p["type"] == "beat" and os.path.exists(f):
            v = load_mono(f, SR48)
            i0 = int(round((p["t0"] + p["lead"]) * SR48))
            m = min(len(v), n - i0)
            if m > 0:
                mix[i0:i0 + m] += v[:m]
    out = out or os.path.join(wd, "voice-tape.rebuilt.wav")
    import wave
    w = wave.open(out, "wb")
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR48)
    w.writeframes((np.clip(mix, -1, 1) * 32767).astype("<i2").tobytes())
    w.close()
    return out


def stem_for(job, clip, rebuild=False):
    wd = os.path.join(job, "work", "footage-" + clip)
    p = os.path.join(wd, "voice-tape.wav")
    if os.path.exists(p):
        return p, "voice-tape.wav (written by the build)"
    if rebuild:
        return rebuild_stem(job, clip), "rebuilt from the build's own files"
    return None, "no voice-tape.wav (rebuild the Short, or run deadair.py --rebuild)"


def check_job_clip(job, clip, rebuild=False, quiet=False):
    stem, how = stem_for(job, clip, rebuild)
    if not stem:
        return None, how
    ps, total, sm = pieces_of(job, clip)
    res = analyze(stem, ps, total)
    res["stem"] = how
    return res, how


def tiktok_shortfall(job, clip, total):
    """Seconds under the TikTok 65 s minimum when the clip is a TikTok cut (shorts-plan.json platforms has tiktok), else None."""
    try:
        plan = json.load(open(os.path.join(job, "shorts-plan.json"), encoding="utf-8"))
        for c in plan["clips"]:
            if c["id"] == clip and "tiktok" in [str(p).lower() for p in (c.get("platforms") or [])]:
                return round(max(0.0, TIKTOK_MIN_S - total), 2)
    except Exception:
        pass
    return None


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("job"); ap.add_argument("clip")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--json")
    ap.add_argument("--record", help="out/pro-short-N.mp4: write gate 'dead-air' to JOB/gates.json")
    a = ap.parse_args()
    job = os.path.abspath(a.job)
    res, how = check_job_clip(job, a.clip, a.rebuild)
    if res is None:
        print(f"{a.clip}: {how}")
        sys.exit(2)
    print(f"{a.clip}: {res['length_s']} s, floor {res['threshold_db']} dBFS, {len(res['runs'])} silent runs, {res['silent_total_s']} s silent  [{how}]")
    for r in res["fails"]:
        print("    FAIL: " + describe(r))
    for r in res["flags"]:
        print("    FLAG: " + describe(r))
    print("DEAD-AIR:", "PASS" if res["ok"] else "FAIL")
    if a.json:
        json.dump(res, open(a.json, "w", encoding="utf-8"), indent=1)
    if a.record:
        sys.path.insert(0, HERE)
        import gates_ledger as GL
        GL.record(job, a.record, "dead-air", "PASS" if res["ok"] else "FAIL", "; ".join(describe(r) for r in res["fails"][:4]) or f"{len(res['runs'])} silent runs, none over a limit")
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
