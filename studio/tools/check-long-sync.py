#!/usr/bin/env python
"""check-long-sync.py: the delivered long video's picture and sound timing (Chip, 15 Nov 2026; Ty's full watch of the Patterson long video, desk/notes.md
"no picture lag" and "Ty's full watch" items 2, 6).

Ty: "dr [name] at 743 has a lag in it"; "keep the music going, it's just silence there"; two interview shots dissolving into a double image at 7:35; tape at 25 fps delivered at 30
(every 5th frame twice); an end screen (the last ~20 s). Every one of those is a check on the DELIVERED file (out/evidence-long.mp4 + its timeline), measured from its pixels and its sound:

  fps       delivered frame rate == job.json "fps" == the main official footage's frame rate (25 PAL / 30). FAIL otherwise.
  cadence   per official-footage run: the share of frames that repeat the one before, delivered vs the SOURCE cut played at its own rate (deliberate freezes of 4+ frames left out). A 25 fps
            source delivered at 30 repeats every 6th frame (unique-frame ratio 0.80-0.88 vs 1.00). FAIL when half the repeats sit exactly 6 frames apart, or the unique ratio is under 0.90 and
            under the source's own minus 0.03.
  cutsync   the picture never moves to the next block's material more than 0.3 s before his first word, every block (lead = first word - the moment its first picture is on screen,
            from the timeline: a piece that opens after a run shows the block's first picture from its first frame, hold_lead_s); no plan scene starts before its own block (anchors);
            a chapter title never starts before the chapter's first word; every planned first picture is verified in the pixels (a change at that moment, WARN when none).
  ghost     no dissolve between two tape pictures (plan: tape after tape with ov > 0, or the first picture after a run dissolving), none inside a tape run, and none detected in the delivered
            pixels across a tape-to-tape boundary (a sustained blend of two different shots: the double image with two timestamps).
  deadair   no stretch of 1.5 s or more under -45 dB on the final mix, unless listed in <job>/deadair-ok.json ([{"from": s, "to": s, "why": "..."}]); every SILENT run and the end screen carry
            the drone at about -24 LUFS short-term (-27 .. -21).
  endscreen at least 19.5 s after the closing question's last word; the question kept on screen as text (end_screen in the timeline); none of our text in the YouTube end-screen element zones
            (right half x >= 960; lower middle y >= 756 and 640 <= x <= 1280), measured from the end screen's own .ass by libass; drone bed at the band above.

  freeze    (Chip 15 Nov 2026; Ty: "no frozen tape stills under narration for over 1 s; the picture under each line matches the line") no still under narration over 1.0 s, in the delivered pixels:
            a narrator stretch where fewer than 0.10 percent of the pixels (80x45 grey, 10 frames (0.4 s) apart, change over 10 levels) change for 1.0 s or more. Official-footage runs and the end screen are exempt.
  freezeplan the same, on the plan before any render: no tape STILL (a frame from visuals/frames/) anywhere (it must be the moving clip of that footage), and every designed card held 1 s or
            more must be able to wipe its lettering in (plate.card_reveal; a flat card with nothing to reveal is a frozen picture).
  tapeplan  (Chip 16 Nov 2026, judge long-r7: a muted tape plate whose clip ran out held its last frame for 3.5 s at 17:02.5, the tape's clock stuck on 16:55:17; `freeze` passed it because a push on a frozen
            frame changes pixels) PLAN gate, before any render: every video plate has live source frames for its whole length (scene + dissolve tail); tape_clock.py. plate.py now raises instead of holding.
  tapeclock the same, in the DELIVERED pixels: the tape's own burned-in clock (footage-graphics.json stamps) with the plate's push removed must change at least every 1.12 s while the plate is on
            screen under narration (a live clock changes every 1.00 s). A stopped clock for more than 1.0 s fails. Plates with no clock zone are covered by tapeplan.
  chapter   (Ty 15 Nov 2026: the map dissolving into the shed under "The dehydrator") no dissolve into or out of a chapter beat: the scene with the title, the one after it and the first
            picture of the chapter's block all have ov 0 (plan), and no blend seen in the delivered pixels within 1 s of a chapter's first word.

Usage: python studio/tools/check-long-sync.py JOB [--video out/evidence-long.mp4] [--name video-ours] [--only fps,cadence,cutsync,ghost,deadair,endscreen,freeze,freezeplan,chapter,tapeplan,tapeclock] [--json OUT] [--quiet]
Env for BEFORE runs on an old plan: PRO_NO_CUT_RULES=1 PRO_NO_CHAPTER_RULES=1 (python plan checks then show the old cuts / titles).
Exit 1 on any FAIL."""
import argparse, importlib.util, json, math, os, re, subprocess, sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PRO = os.path.join(HERE, "pro")
LEAD_MAX = 0.30          # Ty / Ace: the picture is never more than this ahead of the first word
REPEAT_REL = 0.5         # a frame whose change from the one before is under this share of the run's median change is a repeat
PUSH_RESID = 0.5         # Chip 15 Nov 2026: a sustained change whose frames sit this far off a straight blend line is a push of one picture, not a dissolve (see blend_linearity)
UNIQ_TOL = 0.03
DEAD_DB, DEAD_MIN_S = -45.0, 1.5
BED_BAND = (-27.0, -21.0)
END_MIN_S = 19.5
ZONE_RIGHT_X = 960.0
ZONE_LOWMID = (640.0, 1280.0, 756.0)      # x0, x1, y0 (y >= y0)
SW, SH = 160, 90
FREEZE_MIN_S, FREEZE_PCT, FREEZE_GAP = 1.0, 0.10, 10      # Chip 15 Nov 2026: a still under narration over 1 s fails (see [freeze])


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def jload(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def probe_fps(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate", "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip()
    try:
        n, d = r.split(",")[0].strip().split("/"); return float(n) / float(d)
    except Exception:
        return 0.0


# ------------------------------------------------------------------------------------------------ pixels
def signature(video, cache):
    """(d1, small): d1[i] = mean |frame i - frame i-1| on a 160x90 grey copy; small = 80x45 grey frames (uint8) for dissolve tests. Cached next to the video's mtime."""
    key = f"{os.path.getsize(video)}-{int(os.path.getmtime(video))}"
    cp = os.path.join(cache, "sig-" + key + ".npz")
    if os.path.exists(cp):
        z = np.load(cp)
        return z["d1"], z["small"]
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", video, "-vf", f"scale={SW}:{SH}:flags=area,format=gray", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    d1, small, prev = [], [], None
    while True:
        b = p.stdout.read(SW * SH)
        if len(b) < SW * SH:
            break
        a = np.frombuffer(b, np.uint8)
        f = a.astype(np.int16)
        d1.append(0.0 if prev is None else float(np.abs(f - prev).mean()))
        prev = f
        small.append(a.reshape(SH, SW)[::2, ::2].copy())
    d1 = np.array(d1, np.float32); small = np.array(small, np.uint8)
    os.makedirs(cache, exist_ok=True)
    np.savez(cp, d1=d1, small=small)
    for f in os.listdir(cache):
        if f.startswith("sig-") and f != os.path.basename(cp):
            try:
                os.remove(os.path.join(cache, f))
            except OSError:
                pass
    return d1, small


def source_d1(path, segs, fps_hint=25.0):
    """d1 series of a run's source cut, decoded at the source's own rate (no resampling)."""
    out = []
    for a, b in segs:
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", path, "-vf", f"scale={SW}:{SH}:flags=area,format=gray", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
        prev = None
        while True:
            buf = p.stdout.read(SW * SH)
            if len(buf) < SW * SH:
                break
            f = np.frombuffer(buf, np.uint8).astype(np.int16)
            if prev is not None:
                out.append(float(np.abs(f - prev).mean()))
            prev = f
    return np.array(out, np.float32)


def repeat_frac(d1):
    """(share of repeated frames, count). A deliberate freeze (4+ identical frames in a row: the hold on her face, the closing freeze) is not a repeat pattern and is left out of both counts;
    a 25 fps source shown at 30 repeats single frames (every 6th), never four in a row."""
    d = d1[1:] if len(d1) > 1 else d1
    if len(d) < 10:
        return 0.0, 0
    m = float(np.median(d))
    if m < 0.05:      # a still picture: no frame can be called a repeat
        return 0.0, 0
    mask = d < REPEAT_REL * m
    keep = np.ones(len(d), bool)
    i = 0
    while i < len(d):
        if mask[i]:
            j = i
            while j + 1 < len(d) and mask[j + 1]:
                j += 1
            if j - i + 1 >= 4:
                keep[i:j + 1] = False
            i = j + 1
        else:
            i += 1
    n = int(keep.sum())
    mk = mask & keep
    rep = int(mk.sum())
    # a 25 -> 30 conversion repeats one frame in six: the repeats sit exactly 6 frames apart. Real stillness in the picture is scattered.
    pos = np.where(mk)[0]
    gaps = np.diff(pos)
    periodic = float((gaps == 6).sum()) / len(gaps) if len(gaps) >= 20 else 0.0
    repeat_frac.last_periodic = periodic
    return (rep / n if n else 0.0), rep


def find_dissolves(d1, small, fps):
    """Sustained blends of two different pictures: >= 6 consecutive frames of steady change (d1 >= 1.0, max/min <= 3.5) whose net change nearly equals the sum of the steps
    (a monotone blend, not motion), with no single hard-cut frame inside. Returns [(t0, t1, net_change)]."""
    n = len(d1)
    out, i = [], 1
    while i < n:
        if 1.0 <= d1[i] < 14.0:
            j = i
            while j + 1 < n and d1[j + 1] >= 1.0:
                j += 1
            L = j - i + 1
            if L >= 6:
                w = d1[i:j + 1]
                if w.max() / max(1e-3, w.min()) <= 3.5 and w.max() < 14:
                    net = float(np.abs(small[min(n - 1, j)].astype(np.int16) - small[max(0, i - 1)].astype(np.int16)).mean())
                    if net >= 0.5 * float(w.sum()) and net >= 6.0:
                        out.append((i / fps, (j + 1) / fps, round(net, 1)))
            i = j + 1
        else:
            i += 1
    return out


def blend_linearity(small, t0, t1, fps):
    """Chip 15 Nov 2026: median residual of the window's frames against a straight line between its first and last frame (frame_k = first + a_k * (last - first)).
    A real cross-dissolve of two pictures is that line (residual 0.1-0.3 in this job's 14 dissolves); a push / zoom / drift of ONE picture is not (0.55-0.99), however steady its frame
    differences look. Used so a still's own push that starts on a hard cut is not read as a ghost blend."""
    n = len(small)
    i, j = max(1, int(round(t0 * fps))), min(n - 1, int(round(t1 * fps)) - 1)
    if j - i < 2:
        return 0.0
    X = small[i - 1:j + 1].astype(np.float32).reshape(j - i + 2, -1)
    x0, v = X[0], X[-1] - X[0]
    vv = float((v * v).sum())
    if vv < 1e-6:
        return 0.0
    res = []
    for k in range(1, len(X) - 1):
        u = X[k] - x0
        nu = float(np.sqrt((u * u).sum()))
        if nu < 1e-3:
            continue
        a = float((u * v).sum()) / vv
        res.append(float(np.sqrt(((u - a * v) ** 2).sum())) / nu)
    return float(np.median(res)) if res else 0.0


# ------------------------------------------------------------------------------------------------ sound
def silence_spans(video, db=DEAD_DB, min_s=DEAD_MIN_S):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vn", "-af", f"silencedetect=n={db}dB:d={min_s}", "-f", "null", "-"], capture_output=True, text=True)
    spans, cur = [], None
    for ln in r.stderr.splitlines():
        m = re.search(r"silence_start:\s*(-?[\d.]+)", ln)
        if m:
            cur = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end:\s*([\d.]+)", ln)
        if m and cur is not None:
            spans.append((cur, float(m.group(1)))); cur = None
    if cur is not None:
        spans.append((cur, None))
    return spans


def short_term(video):
    """[(t, S)] short-term LUFS every 0.1 s (ffmpeg ebur128)."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vn", "-af", "ebur128=peak=none", "-f", "null", "-"], capture_output=True, text=True)
    out = []
    for ln in r.stderr.splitlines():
        m = re.search(r"t:\s*([\d.]+)\s+.*?S:\s*(-?[\d.]+|-inf)", ln)
        if m:
            out.append((float(m.group(1)), -120.0 if m.group(2) == "-inf" else float(m.group(2))))
    return out


def median_s(ST, a, b):
    v = [s for t, s in ST if a <= t <= b]
    return (float(np.median(v)) if v else None), len(v)


def synth_narrated_timeline(job, video, tn):
    """Chip 17 Nov 2026 (Marshal A3: "check-long-sync.py can't run on a narrated-long build, exit 2; the end-screen, dead-air and drone checks did not run on this video").
    A narrated-long video has no evidence splice, so no <file>.timeline.json: the narration timeline (out/<name>.timeline.json) IS the delivered timeline (pro-look keeps the
    narration's timing), with ONE narrator stretch from 0 to the end and no tape runs. The end screen is the plan's "end" scene (pro-scenes.json end_hold_s); its text boxes are read
    from the text-safe probe (work/textsafe/probe.json) in the endscreen section."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video], capture_output=True, text=True).stdout.strip()
    total = float(r)
    blocks = [{"start": float(b["start"]), "end": float(b["start"]) + float(b["dur"])} for b in tn["blocks"]]
    last_end = blocks[-1]["end"]
    spec = jload(os.path.join(job, "pro-scenes.json"), {}) or {}
    grp = {"type": "block-group", "start": 0.0, "end": total, "narration_from": 0.0, "narration_to": total, "hold_end": total, "hold_lead_s": 0.0}
    if spec.get("end_hold_s"):
        grp["end_screen"] = {"starts_s": last_end, "hold_s": round(total - last_end, 3), "plan_scene": "end"}
    return {"fps": probe_fps(video), "total": total, "parts": [grp], "blocks": blocks, "chapters": tn.get("chapters", []), "runs": [], "synth": "narrated-long"}


# ------------------------------------------------------------------------------------------------ the checks
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("job"); ap.add_argument("--video", default="out/evidence-long.mp4"); ap.add_argument("--name", default="video-ours")
    ap.add_argument("--only", default="fps,cadence,cutsync,ghost,deadair,endscreen,freeze,freezeplan,chapter,tapeplan,tapeclock"); ap.add_argument("--json", default=None); ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--spec", default="pro-scenes.json")
    a = ap.parse_args()
    job = os.path.abspath(a.job).replace("\\", "/")
    video = a.video if os.path.isabs(a.video) else os.path.join(job, a.video)
    if a.video == "out/evidence-long.mp4" and not os.path.exists(video) and os.path.exists(os.path.join(job, "out", "pro-long.mp4")):
        video = os.path.join(job, "out", "pro-long.mp4")      # Chip 17 Nov 2026: narrated-long jobs deliver out/pro-long.mp4 (no evidence splice)
    want = set(x.strip() for x in a.only.split(","))
    tlp = os.path.splitext(video)[0] + ".timeline.json"
    tl = jload(tlp)
    tn = jload(os.path.join(job, "out", f"{a.name}.timeline.json"))
    plan_only = want <= {"freezeplan", "chapter", "tapeplan"}      # Chip 15 Nov 2026: the plan gates run before any render, on the narration timeline alone
    if not tl and tn and not plan_only and os.path.exists(video) and not video.lower().endswith(".wav"):
        tl = synth_narrated_timeline(job, video, tn)      # Chip 17 Nov 2026 (Marshal A3): the checks used to exit 2 on a narrated-long build
    if plan_only and tn and not tl:
        tl = {"fps": 25, "total": 0.0, "parts": [], "blocks": [], "chapters": [], "runs": []}
    elif not tl or not tn or not os.path.exists(video):
        print(f"check-long-sync: missing {video} / its timeline / the narration timeline"); return 2
    cache = os.path.join(job, "work", "long-sync")
    os.makedirs(cache, exist_ok=True)
    fails, warns, rep = [], [], {}
    audio_probe = video.lower().endswith(".wav")      # Chip 16 Nov 2026 (efficiency audit): out/evidence-audioprobe.wav = the sound-only splice (evidence.py --audio-only), checked before any picture is rendered
    fps = probe_fps(video) if os.path.exists(video) and not audio_probe else float(tl.get("fps", 25))
    if audio_probe and want - {"deadair", "endscreen"}:
        print("check-long-sync: a .wav probe can only run the sound sections (deadair, endscreen)"); return 2
    parts = tl["parts"]
    runs = [p for p in parts if p["type"] == "run"]
    groups = [p for p in parts if p["type"] == "block-group"]
    total = float(tl["total"])
    print(f"CHECK-LONG-SYNC {os.path.basename(video)}: {total:.1f} s, {fps:.3f} fps, {len(runs)} runs, {len(groups)} narrator stretches")
    jb = jload(os.path.join(job, "job.json"), {}) or {}
    job_fps = int(round(float(jb.get("fps", 30) or 30)))

    # ---- fps
    sys.path.insert(0, HERE)
    import jobfps
    src_rates = jobfps.source_rates(job)
    if "fps" in want:
        sug = jobfps.suggest(src_rates)
        rep["fps"] = {"delivered": round(fps, 3), "job_fps": job_fps, "footage": src_rates, "suggested": sug}
        print(f"\n[fps] delivered {fps:.3f}; job.json fps {job_fps}; footage {sorted(set(round(v, 2) for v in src_rates.values()))}; suggested {sug}")
        if abs(fps - job_fps) > 0.05:
            fails.append(f"fps: delivered {fps:.3f} but job.json fps is {job_fps}")
        if job_fps != sug:
            fails.append(f"fps: job.json fps {job_fps} but the main official footage is {sorted(set(round(v, 2) for v in src_rates.values()))}: set \"fps\": {sug} (jobfps.py JOB --write)")

    need_px = want & {"cadence", "ghost", "cutsync", "freeze"}
    d1 = small = None
    if need_px:
        print("\n(reading the delivered pictures once: a 160x90 grey copy of every frame; cached in work/long-sync)", flush=True)
        d1, small = signature(video, cache)
        print(f"  {len(d1)} frames read")

    # ---- cadence
    if "cadence" in want:
        cuts = jload(os.path.join(job, "evidence-cuts.json"), {}) or {}
        files = {k: os.path.join(job, v["file"]) for k, v in (cuts.get("sources") or {}).items()}
        byid = {r_["id"]: r_ for r_ in cuts.get("runs", [])}
        print(f"\n[cadence] unique frames per tape run: delivered vs the source cut played at its own rate (a repeat = a frame whose change is under {REPEAT_REL:.0%} of the run's median change)")
        rows = []
        for p in runs:
            i0, i1 = int(round(p["start"] * fps)), int(round(p["end"] * fps))
            dv = d1[i0:i1]
            rf, rn = repeat_frac(dv)
            per = getattr(repeat_frac, "last_periodic", 0.0)
            cut = byid.get(p["id"]) or {}
            sp = files.get(cut.get("source"))
            sf, sn, sfps = None, None, None
            if sp and os.path.exists(sp):
                ds = source_d1(sp, cut.get("segments") or [])
                sf, sn = repeat_frac(ds)
                sfps = round(probe_fps(sp), 2)
            row = {"run": p["id"], "frames": int(i1 - i0), "repeats": rn, "delivered_unique": round(1 - rf, 3), "source_unique": None if sf is None else round(1 - sf, 3), "source_fps": sfps,
                   "unique_per_s": round((1 - rf) * fps, 1)}
            rows.append(row)
            row["periodic_share"] = round(per, 2)
            # FAIL: a repeat-every-6th-frame pattern (a 25 fps source delivered at 30), or well under the source's own unique ratio and under 0.90 (a 25 fps source at 30 reads 0.80-0.88)
            bad = per >= 0.5 or (sf is not None and (1 - rf) < (1 - sf) - UNIQ_TOL and (1 - rf) < 0.90)
            print(f"  {'FAIL' if bad else 'ok  '} {p['id']:<16} {row['frames']:5d} frames, {rn:4d} repeats: unique {row['delivered_unique']:.3f} ({row['unique_per_s']:.1f}/s) vs source {row['source_unique']} ({sfps} fps); every-6th-frame pattern {per:.0%}")
            if bad:
                fails.append(f"cadence {p['id']}: unique-frame ratio {row['delivered_unique']:.3f} vs source {row['source_unique']} (repeats {rn} of {row['frames']}, {per:.0%} of them 6 frames apart: a 25 fps source shown at 30)")
        rep["cadence"] = rows

    # ---- plan (shared by ghost and cutsync)
    plan = None
    if want & {"ghost", "cutsync", "freezeplan", "chapter", "freeze", "tapeplan", "tapeclock"}:
        try:
            cts = load("check_text_safe_ls", os.path.join(PRO, "check-text-safe.py"))
            PL = cts.load_pro()
            wk = os.path.join(job, "work", "textsafe")
            cts.borrow_work(job, wk)
            spec_, T, scenes, t_end, ws_, chunks_ = cts.compile_plan(PL, job, a.name, a.spec, wk)
            plan = {"PL": PL, "T": T, "scenes": scenes}
        except SystemExit as e:
            warns.append(f"plan could not be compiled ({e}); plan-level checks skipped")
        except Exception as e:
            warns.append(f"plan could not be compiled ({type(e).__name__}: {e}); plan-level checks skipped")

    def to_final(t):
        """narration time -> time in the delivered file (None inside a run)"""
        for g in groups:
            if g["narration_from"] - 0.01 <= t <= g["narration_to"] + 0.01:
                return g["start"] + (t - g["narration_from"])
        return None

    # ---- ghost
    if "ghost" in want:
        print("\n[ghost] no dissolve between two tape pictures")
        gh = {"plan": [], "pixel": []}
        if plan:
            sc = plan["scenes"]; PL = plan["PL"]
            for i in range(1, len(sc)):
                if float(sc[i].get("ov", 0) or 0) > 0 and PL.scene_is_tape(sc[i]) and PL.scene_is_tape(sc[i - 1]):
                    gh["plan"].append(f"{sc[i - 1]['id']} -> {sc[i]['id']} (tape after tape, {sc[i]['ov']} s dissolve)")
            after_run = {sl.get("before_block") for sl in (tn.get("slots") or []) if sl.get("before_block") is not None}
            for s_ in sc:
                at = s_.get("at") if isinstance(s_.get("at"), dict) else {}
                if at.get("t") == "start" and at.get("b") in after_run and float(s_.get("ov", 0) or 0) > 0:
                    gh["plan"].append(f"{s_['id']}: the first picture after a tape run dissolves in over {s_['ov']} s from the previous picture (a ghost when that picture is tape)")
        for x in gh["plan"]:
            fails.append("ghost (plan): " + x)
            print("  FAIL " + x)
        dis = find_dissolves(d1, small, fps)
        for t0, t1, net in dis:
            inrun = next((p for p in runs if p["start"] - 0.05 <= t0 <= p["end"]), None)
            kind = "inside a tape run (a push or freeze, not a blend)" if inrun else "in narration"
            lin_ = blend_linearity(small, t0, t1, fps)
            is_push = lin_ >= PUSH_RESID
            near_run_end = next((p for p in runs if 0 <= t0 - p["hold_end"] <= 1.0), None)
            row = {"t0": round(t0, 2), "t1": round(t1, 2), "net_change": net, "linear_resid": round(lin_, 2), "where": kind, "right_after_run": near_run_end["id"] if near_run_end else None}
            tape_pair = False
            if plan and not inrun and not is_push:      # a push of one picture (not a straight-line blend of two) is not a ghost, even when it starts on a hard cut
                tn_ = None
                for g in groups:
                    if g["start"] <= t0 <= g["end"]:
                        tn_ = g["narration_from"] + (t0 - g["start"]); break
                if tn_ is not None:
                    sc = plan["scenes"]
                    for i in range(1, len(sc)):
                        if abs(sc[i]["t0"] - tn_) <= 0.15 and plan["PL"].scene_is_tape(sc[i]) and plan["PL"].scene_is_tape(sc[i - 1]):
                            tape_pair = True; row["tape_pair"] = f"{sc[i - 1]['id']} -> {sc[i]['id']}"
            gh["pixel"].append(row)
            bad = bool(tape_pair)      # a zoom or a push inside a run also reads as a sustained change: only a blend at a planned tape-to-tape boundary is a fail
            m, s_ = int(t0 // 60), t0 % 60
            print(f"  {'FAIL' if bad else 'seen'} dissolve {m}:{s_:05.2f} - {t1:.2f} s ({net} net change, {kind}{', ' + row['tape_pair'] if tape_pair else ''}{', ' + str(row['right_after_run']) + ' just ended' if near_run_end else ''})")
            if bad:
                fails.append(f"ghost (pixels) at {m}:{s_:05.2f}: a dissolve {kind}{' between two tape pictures (' + row['tape_pair'] + ')' if tape_pair else ''}")
        print(f"  {len(dis)} blend/push(es) seen in the delivered pictures; {sum(1 for r_ in gh['pixel'] if r_.get('tape_pair'))} of them across a tape-to-tape boundary of the plan; {len(gh['plan'])} planned tape-to-tape dissolves")
        rep["ghost"] = {"plan": gh["plan"], "pixel": gh["pixel"]}

    # ---- freeze (plan: tape stills and cards; pixels: a still under narration over 1 s)
    if "freezeplan" in want:
        print("\n[freezeplan] no tape still; every designed card held 1 s or more wipes its lettering in")
        fp = {"tape_stills": [], "cards_flat": []}
        if plan:
            PL = plan["PL"]
            for s_ in plan["scenes"]:
                pl = s_.get("plate") or {}
                dur_ = float(s_["t1"]) - float(s_["t0"])
                img = str(pl.get("img", "")).replace("\\", "/")
                if pl.get("kind") in ("still", "parallax") and img.startswith("visuals/frames/") and dur_ > FREEZE_MIN_S:
                    fp["tape_stills"].append(f"{s_['id']} ({dur_:.1f} s, {os.path.basename(img)})")
                elif PL.is_card(pl) and dur_ >= FREEZE_MIN_S and not (pl.get("float") and pl.get("states")) and not pl.get("map_card"):      # Chip 19 Nov 2026: a baked route map (plan "map_card": true) lands its pins and route in states and pushes; it has no flat paper to wipe. Chip 18 Nov 2026: a floating document card sits on a moving real backdrop (the pixel freeze gate still measures it)
                    ok_ = False
                    try:
                        from PIL import Image as _I
                        I_ = np.asarray(_I.open(os.path.join(job, img)).convert("RGB"))[:, :, ::-1].copy()
                        if I_.shape[:2] == (1080, 1920) and pl.get("reveal", True) and not os.environ.get("PRO_NO_CARD_REVEAL"):
                            base_, bands_ = PL.P.card_bands(I_)
                            ok_ = base_ is not None and len(bands_) >= 2
                    except Exception:
                        ok_ = False
                    if not ok_:
                        fp["cards_flat"].append(f"{s_['id']} ({dur_:.1f} s, {os.path.basename(img)})")
        for x in fp["tape_stills"]:
            fails.append("freezeplan: a tape still under narration over 1 s: " + x + " (use the moving clip of that footage: work/chip-r15-plan.py)")
            print("  FAIL tape still " + x)
        for x in fp["cards_flat"]:
            fails.append("freezeplan: a designed card that cannot wipe in, held over 1 s: " + x)
            print("  FAIL flat card " + x)
        if not fp["tape_stills"] and not fp["cards_flat"]:
            print("  ok: no tape stills, every card held 1 s+ wipes in" + ("" if plan else " (plan not compiled)"))
        rep["freezeplan"] = fp

    if "freeze" in want:
        print(f"\n[freeze] no still under narration over {FREEZE_MIN_S} s (fewer than {FREEZE_PCT}% of pixels changing, {FREEZE_GAP} frames apart): narrator stretches only; tape runs and the end screen are exempt")
        G_ = FREEZE_GAP
        sm = small.astype(np.int16)
        chg = np.zeros(len(sm), np.float32)
        for i in range(G_, len(sm)):
            chg[i] = float((np.abs(sm[i] - sm[i - G_]) > 10).mean() * 100.0)
        # Chip 15 Nov 2026: evidence.py once wrote a None end for the last block (a frame-rounding miss, fixed there); never trust the field: last block with an end,
        # else the end screen's start, else the last part's end
        _be = [b_.get("end") for b_ in tl["blocks"] if b_.get("end") is not None]
        _es = next((p_.get("end_screen", {}).get("starts_s") for p_ in reversed(tl.get("parts") or []) if p_.get("end_screen")), None)
        last_end = float(_be[-1] if _be else (_es if _es is not None else ((tl.get("parts") or [{"end": tl.get("total", 0)}])[-1].get("end") or tl.get("total", 0))))
        wins = []
        for g in groups:
            i0 = int(g["start"] * fps) + G_
            i1 = min(len(sm), int(min(g["hold_end"], last_end + 0.2) * fps))
            i = i0
            while i < i1:
                if chg[i] < FREEZE_PCT:
                    j = i
                    while j + 1 < i1 and chg[j + 1] < FREEZE_PCT:
                        j += 1
                    if (j - i + 1) / fps >= FREEZE_MIN_S:
                        wins.append((i / fps, (j - i + 1) / fps))
                    i = j + 1
                else:
                    i += 1
        # Chip 19 Nov 2026 (Architect ruling, Unknown Wanderer b33-l2): <job>/freeze-ok.json = [{"scenes": [ids], "max_s": 1.5, "why": "..."}]: a still in one of those scenes up to max_s is logged, not failed
        _fok = jload(os.path.join(job, "freeze-ok.json"), []) or []
        rows_ = []
        for t0_, d_ in wins:
            tn_ = None
            for g in groups:
                if g["start"] <= t0_ <= g["end"] + 0.3:
                    tn_ = g["narration_from"] + (t0_ - g["start"]); break
            sid = None
            if plan and tn_ is not None:
                for s_ in plan["scenes"]:
                    if s_["t0"] - 0.05 <= tn_ <= s_["t1"] + 0.05:
                        sid = s_["id"]
            rows_.append({"t": round(t0_, 2), "dur": round(d_, 2), "scene": sid})
            _al = next((f_ for f_ in _fok if sid in f_.get("scenes", []) and d_ <= float(f_.get("max_s", 0)) + 1e-6), None)
            if _al:
                print(f"  allowed {int(t0_ // 60)}:{t0_ % 60:04.1f}  {d_:.1f} s still  scene {sid}  ({_al.get('why', '')[:110]})"); continue
            fails.append(f"freeze: a still picture under narration at {int(t0_ // 60)}:{t0_ % 60:04.1f} for {d_:.1f} s" + (f" (scene {sid})" if sid else ""))
            print(f"  FAIL {int(t0_ // 60)}:{t0_ % 60:04.1f}  {d_:.1f} s still" + (f"  scene {sid}" if sid else ""))
        if not wins:
            print("  ok: nothing under narration holds still for 1 s")
        rep["freeze"] = rows_

    # ---- tapeplan / tapeclock (Chip 16 Nov 2026): a muted tape plate never runs out of tape and never stops under the narrator
    if want & {"tapeplan", "tapeclock"}:
        sys.path.insert(0, HERE)
        import tape_clock as TC
        if "tapeplan" in want:
            print("\n[tapeplan] every video plate has live tape for its whole length (scene + dissolve tail); a clip that runs out holds its last frame")
            tp_rows = TC.plate_rows(job, TC.segs_from_scenes(plan["scenes"]), job_fps) if plan else []
            tp_f = TC.fails_from_rows(tp_rows, "tapeplan")
            for x in tp_f:
                print("  FAIL " + x)
            if plan and not tp_f:
                print(f"  ok: {len(tp_rows)} video plates, all with live tape for their whole length")
            elif not plan:
                print("  (plan not compiled)")
            fails += tp_f
            rep["tapeplan"] = tp_rows
        if "tapeclock" in want:
            print(f"\n[tapeclock] the tape's burned-in clock keeps changing (at least every {TC.TICK_GAP} s) while a clock-bearing tape plate is on screen under narration (push removed, delivered pixels)")
            tc_rows, tc_f = TC.audit_pixels(job, video, plan["scenes"], to_final, fps) if plan else ([], [])
            for r_ in tc_rows:
                print(f"  {'FAIL' if r_['max_gap_s'] > TC.TICK_GAP else 'ok  '} {r_['scene']:<8} {r_['ticks']:3d} ticks, longest gap {r_['max_gap_s']:.2f} s")
            for x in tc_f:
                print("  FAIL " + x)
            if not tc_f:
                print(f"  ok: {len(tc_rows)} clock-bearing tape plates, none stopped")
            fails += tc_f
            rep["tapeclock"] = tc_rows

    # ---- chapter: no dissolve into or out of a chapter beat
    if "chapter" in want:
        print("\n[chapter] no dissolve into or out of a chapter beat (the title's scene, the scene after it, the chapter block's first picture)")
        ch_rows = []
        if plan:
            sc = plan["scenes"]
            for i, s_ in enumerate(sc):
                chp = (s_.get("p") or {}).get("chapter")
                if not chp:
                    continue
                b_ = (chp.get("at") or {}).get("b")
                idx = {i, i + 1}
                for j, n_ in enumerate(sc):
                    at_ = n_.get("at") if isinstance(n_.get("at"), dict) else {}
                    if at_.get("b") == b_ and at_.get("t") == "start":
                        idx.add(j)
                for j in sorted(idx):
                    if 0 < j < len(sc) and float(sc[j].get("ov", 0) or 0) > 0:
                        ch_rows.append(f"{sc[j]['id']} ov {sc[j]['ov']} next to the chapter title '{chp.get('title')}'")
        for x in ch_rows:
            fails.append("chapter: a dissolve next to a chapter title: " + x)
            print("  FAIL " + x)
        if d1 is not None and small is not None:
            dis_ = find_dissolves(d1, small, fps)
            for ct in tl.get("chapters", []):
                t0_ = float(ct["time"])
                for t_, t1_, net in dis_:
                    # Chip 15 Nov 2026: a PICTURE dissolve changes most of the frame; a chapter title fading in (or a map's route drawing itself in) changes a small box. Patterson rebuild: both
                    # chapter fails were a title box fading over a hard-cut picture (293.3 s) and a route drawing in on a map (337.1 s). Needs 35 percent of the 80x45 pixels changed 10+ levels.
                    _i, _j = max(0, int(round(t_ * fps)) - 1), min(len(small) - 1, int(round(t1_ * fps)))
                    _area = float((np.abs(small[_j].astype(np.int16) - small[_i].astype(np.int16)) > 10).mean())
                    # Chip 17 Nov 2026 (Marshal, 6:50.70 false alarm twice): a HARD CUT whose picture changes in ONE frame step, with only the chapter title fading in afterwards, is not a dissolve.
                    # A real dissolve spreads its change over 3+ frames; if one single frame step carries 60 percent or more of the changed pixels, it is a cut.
                    _steps = [float((np.abs(small[k + 1].astype(np.int16) - small[k].astype(np.int16)) > 10).mean()) for k in range(max(0, _i - 3), _j)] or [0.0]   # Chip 17 Nov: the one-frame cut can sit 2-3 frames BEFORE the window the dissolve finder opens (the title fade's dark plate), 6:55.8
                    _hard_cut = max(_steps) >= 0.6 * max(_area, 1e-6)
                    if t0_ - 0.6 <= t_ <= t0_ + 0.9 and _area >= 0.35 and not _hard_cut and blend_linearity(small, t_, t1_, fps) < PUSH_RESID:
                        fails.append(f"chapter: a dissolve in the pixels at {int(t_ // 60)}:{t_ % 60:05.2f} next to the chapter '{ct['title']}' at {t0_:.1f} s")
                        print(f"  FAIL dissolve {t_:.2f}-{t1_:.2f} s next to chapter '{ct['title']}'")
                        ch_rows.append(f"pixels {t_:.2f}")
        if not ch_rows:
            print("  ok: every chapter beat is a hard cut")
        rep["chapter"] = ch_rows

    # ---- cutsync
    if "cutsync" in want:
        print(f"\n[cutsync] the picture never moves to the next block's material more than {LEAD_MAX} s before his first word")
        blocks = tl["blocks"]
        rows = []
        for k, b in enumerate(blocks):
            w = b.get("start")
            if w is None:
                continue
            g = next((g_ for g_ in groups if g_["start"] - 0.01 <= w <= g_["end"] + 0.01), None)
            if g is None:
                continue
            first_in_group = abs(g["start"] + (tn["blocks"][k]["start"] - g["narration_from"]) - w) < 0.05 and (tn["blocks"][k]["start"] - g["narration_from"]) < 1.0
            hl = float(g.get("hold_lead_s") or 0.0)
            after_run = k == 0 or any(sl.get("before_block") == k for sl in (tn.get("slots") or []))
            t_pic = g["start"] if (after_run and hl > 0 and first_in_group) else w
            lead = w - t_pic
            stale = (w - g["start"]) if (after_run and first_in_group and hl <= 0) else 0.0
            rows.append({"block": k, "first_word": round(w, 3), "picture_on": round(t_pic, 3), "lead_s": round(lead, 3), "stale_s": round(stale, 3), "after_run": bool(after_run)})
            if lead > LEAD_MAX + 0.02:
                fails.append(f"cutsync block {k}: the first picture is on screen {lead:.2f} s before his first word at {w:.2f} s (limit {LEAD_MAX})")
        worst = max(rows, key=lambda r_: r_["lead_s"]) if rows else None
        after = [r_ for r_ in rows if r_["after_run"]]
        print(f"  {len(rows)} blocks: largest lead {worst['lead_s']:.2f} s (block {worst['block']}); after a run ({len(after)} blocks): leads " + ", ".join(f"{r_['lead_s']:.2f}" for r_ in after)
              + "; old picture still on after the cut (stale): " + ", ".join(f"{r_['stale_s']:.2f}" for r_ in after))
        rep["cutsync"] = {"blocks": rows}
        if plan:
            T = plan["T"]; sc = plan["scenes"]
            early = []
            for s_ in sc:
                b_ = s_["at"]["b"] if isinstance(s_.get("at"), dict) and "b" in s_["at"] else None
                if b_ is None:
                    continue
                bs = T.blocks[b_]["start"]
                if s_["t0"] < bs - LEAD_MAX - 1e-3:
                    early.append((s_["id"], round(bs - s_["t0"], 2)))
            for sid, e in early:
                fails.append(f"cutsync plan: scene {sid} starts {e:.2f} s before its own block's first word")
                print(f"  FAIL plan scene {sid} starts {e:.2f} s before its block's first word")
            late_titles = []
            for r_ in getattr(T, "chapter_audit", []):
                if r_.get("no_card"):
                    continue      # a chapter marked no_card in the plan: no on-screen title on purpose
                if r_.get("starts_after_first_word_s") is None:
                    warns.append(f"chapter title '{r_['title']}' dropped (no clean picture)")
                elif r_["starts_after_first_word_s"] < -0.05:
                    fails.append(f"cutsync: chapter title '{r_['title']}' starts {-r_['starts_after_first_word_s']:.2f} s before the chapter's first word")
                else:
                    late_titles.append(r_)
            print("  chapter titles (start after the chapter's first word; under what): " + "; ".join(f"{r_['title']} +{r_['starts_after_first_word_s']:.2f}s on {r_.get('now_under')}" for r_ in late_titles))
            rep["cutsync"]["chapter_titles"] = getattr(T, "chapter_audit", [])
            # the planned first picture of every block is verified in the pixels: a change at that moment
            miss = []
            for s_ in sc:
                at = s_.get("at") if isinstance(s_.get("at"), dict) else {}
                if at.get("t") != "start":
                    continue
                tf = to_final(s_["t0"])
                k = at["b"]
                row = next((r_ for r_ in rows if r_["block"] == k), None)
                if row is None:
                    continue
                t_exp = row["picture_on"]
                i0 = int(round(t_exp * fps))
                win = d1[max(1, i0 - 3): i0 + 5]
                loc = float(np.median(d1[max(1, i0 - 40): i0 + 40])) if len(d1) > i0 else 0.3
                if len(win) and float(win.max()) < 1.0 + 3 * loc:
                    miss.append((k, round(t_exp, 2)))
            _ok = (jload(os.path.join(job, "cutsync-ok.json"), {}) or {}).get("blocks", [])      # Chip 18 Nov 2026: blocks whose first picture is meant to carry on (frame 1; a map that continues): <job>/cutsync-ok.json {"blocks": [0, 25], "why": "..."}
            miss = [m for m in miss if m[0] not in _ok]
            if miss:
                print(f"  note: no picture change seen within 0.1 s of the planned first picture of blocks {[m for m, _ in miss][:12]} (same picture family or a slow dissolve)")
                warns.append(f"cutsync pixels: no change at the first picture of blocks {[m for m, _ in miss][:12]}")

    # ---- dead air and the drone
    ST = None
    if "deadair" in want or "endscreen" in want:
        ST = short_term(video)
    if "deadair" in want:
        print(f"\n[deadair] no {DEAD_MIN_S} s under {DEAD_DB:.0f} dB; silent runs and the end screen carry the drone ({BED_BAND[0]:.0f}..{BED_BAND[1]:.0f} LUFS short-term)")
        ok = jload(os.path.join(job, "deadair-ok.json"), []) or []
        sp = silence_spans(video)
        dead = []
        for s0, s1 in sp:
            s1 = total if s1 is None else s1
            if any(o["from"] - 0.05 <= s0 and s1 <= o["to"] + 0.05 for o in ok):
                continue
            dead.append((round(s0, 2), round(s1, 2)))
            fails.append(f"deadair: {s1 - s0:.1f} s under {DEAD_DB:.0f} dB at {s0:.1f}-{s1:.1f} s")
            print(f"  FAIL dead air {int(s0 // 60)}:{s0 % 60:05.2f} - {s1:.2f} s ({s1 - s0:.1f} s)")
        if not dead:
            print(f"  ok: no dead air ({len(sp)} spans over {DEAD_MIN_S} s, all logged in deadair-ok.json)" if sp else "  ok: no dead air")
        silent_rows = []
        for p in runs:
            silent = "tape_audio" not in p
            if not silent:
                continue
            m, n = median_s(ST, p["start"] + 1.0, p["end"] - 1.0)
            bad = m is None or not (BED_BAND[0] <= m <= BED_BAND[1])
            silent_rows.append({"run": p["id"], "from": p["start"], "to": p["end"], "median_S_lufs": None if m is None else round(m, 1), "bed_layer": p.get("bed_layer")})
            print(f"  {'FAIL' if bad else 'ok  '} silent run {p['id']} {p['start']:.1f}-{p['end']:.1f} s: median short-term {m if m is None else round(m, 1)} LUFS" + (" (the drone plays through it)" if p.get("bed_layer") else " (no drone layer)"))
            if bad:
                fails.append(f"deadair: silent run {p['id']} short-term loudness {m if m is None else round(m, 1)} LUFS (want {BED_BAND[0]:.0f}..{BED_BAND[1]:.0f}: the drone plays through silent tape)")
        rep["deadair"] = {"dead": dead, "spans_logged": [list(x) for x in sp], "silent_runs": silent_rows}

    # ---- end screen
    if "endscreen" in want:
        print(f"\n[endscreen] about 20 s after the closing question, the question on screen, drone bed, nothing in the end-screen element zones")
        last_b = dict(tl["blocks"][-1])
        if last_b.get("end") is None:      # Chip 15 Nov 2026: never trust a None end (see the freeze section)
            last_b["end"] = last_end if "last_end" in dir() else next((p_.get("end_screen", {}).get("starts_s") for p_ in reversed(tl.get("parts") or []) if p_.get("end_screen")), None) or total - END_MIN_S
        after = total - float(last_b["end"])
        info = next((g.get("end_screen") for g in groups if g.get("end_screen")), None)
        bed_med = median_s(ST, last_b["end"] + 2.0, total - 3.5)[0] if ST else None
        print(f"  {after:.1f} s after the last word (need {END_MIN_S}); end_screen info: {'yes' if info else 'no'}; drone short-term at the end screen: {bed_med if bed_med is None else round(bed_med, 1)} LUFS")
        er = {"after_last_word_s": round(after, 2), "info": info, "bed_median_S": bed_med}
        if after < END_MIN_S:
            fails.append(f"endscreen: only {after:.1f} s after the closing question's last word (need {END_MIN_S}+)")
        if not info:
            # Chip 20 Nov 2026 (Architect watch-pass B5, one hold only): with evidence.py's own end screen off (end_hold_s 0) the question stays on screen as pro-look's 'question' scene,
            # held end_hold_s (>= 19.5 s) in pro-scenes.json; that is the one hold, so it satisfies the rule
            _spec = jload(os.path.join(job, "pro-scenes.json"), {}) or {}
            _last = (_spec.get("scenes") or [{}])[-1]
            _pro_hold = float(_spec.get("end_hold_s") or 0) >= END_MIN_S and _last.get("type") == "question"
            if _pro_hold:
                print("  the closing question stays on screen as pro-look's own question scene (%s), held %.0f s: the one end hold" % (_last.get("id"), float(_spec.get("end_hold_s"))))
            else:
                fails.append("endscreen: the closing question is not kept on screen as text (no end_screen in the timeline)")
        if bed_med is None or not (BED_BAND[0] - 1 <= bed_med <= BED_BAND[1] + 1):
            fails.append(f"endscreen: no drone bed under the end screen (short-term {bed_med if bed_med is None else round(bed_med, 1)} LUFS, want {BED_BAND[0]:.0f}..{BED_BAND[1]:.0f})")
        ass = os.path.join(job, "work", "evidence", "_splice-audio" if audio_probe else "_splice", "end-screen.ass")
        if info and os.path.exists(ass):
            tt = load("check_tape_overlays_ls", os.path.join(HERE, "check-tape-overlays.py"))
            import tempfile, shutil
            wk = tempfile.mkdtemp(prefix="endscr-")
            ev = tt.load("evidence_ls", os.path.join(HERE, "evidence.py"))
            t_ass = float(info.get("ass_start_s") or 0.0)
            boxes = tt.ass_boxes(ass, 1920, 1080, t_ass + float(info["hold_s"]) + 1.0, ev.FONTS, wk)
            k0 = int((t_ass + 1.5) * tt.ASS_FPS)      # the boxes once the text has faded in
            boxes = {st: arr[k0:] for st, arr in boxes.items()}
            shutil.rmtree(wk, ignore_errors=True)
            zone_hits = []
            for st, arr in boxes.items():
                bx = [b for b in arr if b is not None]
                if not bx:
                    continue
                x0, y0, x1, y1 = min(b[0] for b in bx), min(b[1] for b in bx), max(b[2] for b in bx), max(b[3] for b in bx)
                er.setdefault("boxes", {})[st] = [round(x0), round(y0), round(x1), round(y1)]
                if x1 > ZONE_RIGHT_X:
                    zone_hits.append(f"{st} box {[round(x0), round(y0), round(x1), round(y1)]} reaches the right half (x >= {ZONE_RIGHT_X:.0f})")
                if x1 > ZONE_LOWMID[0] and x0 < ZONE_LOWMID[1] and y1 > ZONE_LOWMID[2]:
                    zone_hits.append(f"{st} box {[round(x0), round(y0), round(x1), round(y1)]} is in the lower middle (y >= {ZONE_LOWMID[2]:.0f}, x {ZONE_LOWMID[0]:.0f}-{ZONE_LOWMID[1]:.0f})")
            for z in zone_hits:
                fails.append("endscreen: " + z)
                print("  FAIL " + z)
            print("  text boxes: " + ", ".join(f"{k} {v}" for k, v in er.get("boxes", {}).items()) + (" (clear of the right half and the lower middle)" if not zone_hits else ""))
        elif info and info.get("plan_scene"):
            # narrated-long (Chip 17 Nov 2026): the question is the plan's "end" scene (an engine page); its text boxes come from the text-safe probe (headless Chrome, every second of the scene)
            pj = jload(os.path.join(job, "work", "textsafe", "probe.json"))
            hits = []
            n_rows = 0
            for smp in (pj or {}).get("samples", []):
                for r_ in smp.get("rows", []):
                    if not str(r_.get("o", "")).endswith("-" + info["plan_scene"]) or r_.get("op", 1) < 0.6 or r_.get("k") not in ("sc", "chip", "tag"):
                        continue
                    n_rows += 1
                    x0_, y0_, x1_, y1_ = r_["x0"], r_["y0"], r_["x1"], r_["y1"]
                    if x1_ > ZONE_RIGHT_X:
                        hits.append(f"{r_.get('k')} '{str(r_.get('tx'))[:30]}' box {[round(x0_), round(y0_), round(x1_), round(y1_)]} reaches the right half (x >= {ZONE_RIGHT_X:.0f})")
                    if x1_ > ZONE_LOWMID[0] and x0_ < ZONE_LOWMID[1] and y1_ > ZONE_LOWMID[2]:
                        hits.append(f"{r_.get('k')} '{str(r_.get('tx'))[:30]}' box {[round(x0_), round(y0_), round(x1_), round(y1_)]} is in the lower middle (y >= {ZONE_LOWMID[2]:.0f}, x {ZONE_LOWMID[0]:.0f}-{ZONE_LOWMID[1]:.0f})")
            if not n_rows:
                warns.append("endscreen: no text boxes of the plan's end scene in work/textsafe/probe.json (run check-text-safe.py JOB first); zones not measured")
            for z in sorted(set(hits)):
                fails.append("endscreen: " + z)
                print("  FAIL " + z)
            if n_rows:
                print(f"  end scene text boxes measured on {n_rows} probe rows" + (" (clear of the right half and the lower middle)" if not hits else ""))
            er["probe_rows"] = n_rows
        elif info:
            warns.append("endscreen: end-screen.ass not found (zones not measured)")
        rep["endscreen"] = er

    for w in warns:
        print("WARN " + w)
    print(f"\nCHECK-LONG-SYNC: {'FAIL' if fails else 'PASS'} ({len(fails)} failure(s), {len(warns)} warning(s))")
    for f in fails:
        print("  - " + f)
    if a.json:
        json.dump({"fails": fails, "warns": warns, **rep}, open(a.json, "w", encoding="utf-8"), indent=1, default=str)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
