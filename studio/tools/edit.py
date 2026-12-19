#!/usr/bin/env python
"""edit.py: precise, fast edits for Ty's review notes (Chip, 16 Nov 2026; Ty: "We need precise edits though, and a way for AI to make precise edits fast.")

Every fix to a finished file goes: where -> dry-run -> apply -> gates. Nothing is re-planned or fully re-rendered when a smaller edit does the job.

  python studio/tools/edit.py where JOB FILE --at 6:58            what is at this moment: shot, block, word, tape run, plan scene, the cuts around it, and a frame strip PNG of +-1 s
  python studio/tools/edit.py flashes JOB FILE                    scan the file (final-frames) and write the replace-frames ops for every flash frame (--ops file.json takes them in one pass)
  python studio/tools/edit.py replace-frames JOB FILE --from 10450 --to 10450 --with prev|next|FRAME --dry-run|--apply
  python studio/tools/edit.py hold JOB FILE --at 6:58 --for 1.5 --dry-run|--apply                    freeze the frame at T for S s over the next S s of picture (same length, audio untouched)
  python studio/tools/edit.py overlay-fix JOB FILE --from F1 --to F2 --box x,y,w,h (--with FRAME | --blur) --dry-run|--apply
  python studio/tools/edit.py move-cut JOB FILE --shot ID --to-word "Leongatha@12#2" [--lead 0.1]  --dry-run|--apply   (plan edit + a render of ONLY that file)
  python studio/tools/edit.py trim JOB FILE --shot ID [--head N] [--tail N]                          (frames; plan edit + render)
  python studio/tools/edit.py swap-shot JOB FILE --shot ID --with visuals/photo.jpg                  (plan edit + render)
  python studio/tools/edit.py retime-reveal JOB FILE --card ID --to-words                            (plan edit + render)
  python studio/tools/edit.py drop-shot JOB FILE --shot ID                                           (plan edit + render)
  python studio/tools/edit.py cut-words JOB FILE --block B --from-word W1 --to-word W2               a sentence out of an existing take at word boundaries (NO new voice, no credits), then rebuild + render
  python studio/tools/edit.py close-gap JOB FILE --at T [--max 0.12]                                 shrink the silence at T inside a take (NO new voice), then rebuild + render
  python studio/tools/edit.py voice-fix JOB FILE --at T --mode natural|close-gap|retake|cut|roomtone [--note ID]  ANY VOICE NOTE (Ty 17 Nov: "a voice note is fixed in the voice only"): the one line at T is
         replaced in the SOUND only (raw take at natural speed / pause shrunk / up to 3 new ElevenLabs takes of that sentence), fit to the same slot with room tone, re-mixed
         with the job's own bed and -16 LUFS master, muxed with the video stream copied. No render. About 1-2 min on the long. Details: studio/tools/voicefix.py

JOB is a job id (Studio/jobs/<id>, then Studio/efficiency-test/<id>) or a folder. FILE is out/pro-short-3.mp4, "short-3", or "long".
TIME (--at; for --from/--to/--with a bare integer is a FRAME number): 6:58 | 6:58.5 (decimal seconds) | 6:58+12 (12 frames after) | 418.5 | f10450 | word:Leongatha@12#2 (block 12, 2nd one) | shot:b12-3

PICTURE-ONLY FAST PATH (replace-frames, hold, overlay-fix): the FINAL file is patched. Only the GOP(s) around the edit are re-encoded (same encoder settings as the file, so its SPS/PPS match);
every other video packet and every audio packet is copied bit for bit (PyAV), so nothing else in the file loses a generation and an 18-minute file takes seconds. When the settings cannot be matched
(unknown encoder, no closed GOP at the cut) it falls back to a whole-file GPU encode (h264_nvenc p7 vbr, audio stream-copied). The original is kept as out/<name>.before-edit-<n>.mp4 and a copy of it
in out/versions/ for the Review page's before/after. --dry-run encodes only the segment and writes a before/after frame strip (work/edit/), the file is not touched.

PLAN EDITS and AUDIO EDITS change pro-scenes.json / pro-shorts-plan.json / script.md / one voice take (backup *.before-edit-<n>.* first) and re-render ONLY the affected file (a Short: pro-short.py --clip; the
long: oneshot.py --only pro). The paid voice is never called: ELEVEN_CONFIG points at a missing file for every build edit.py starts.

AFTER EVERY --apply the gates run on the result and are written to JOB/gates.json: final-frames (check-final-frames.py, includes the repeated-picture rule), names (name_gate.py; a picture-only edit
carries the file's earlier PASS when its audio stream is bit-identical, otherwise it re-runs), viewer-pass (plan edits and audio edits). One summary line prints at the end for the review-note reply.
"""
import argparse, glob, hashlib, importlib.util, json, math, os, re, shutil, subprocess, sys, time
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
PRO = os.path.join(HERE, "pro")
TEAM = os.path.dirname(os.path.dirname(HERE))
STUDIO = r"<STUDIO_ROOT>"
PY = sys.executable
sys.path.insert(0, HERE); sys.path.insert(0, PRO)
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def die(msg, code=2):
    print("edit.py: " + str(msg), file=sys.stderr); sys.exit(code)


def say(*a):
    print(*a, flush=True)


def utf8_env(env=None):
    e = dict(os.environ if env is None else env)
    e["PYTHONUTF8"] = "1"; e["PYTHONIOENCODING"] = "utf-8"      # a child that prints a phoneme (name_gate.py) must not die on cp1252 when its output is piped
    return e


def sh(cmd, **kw):
    kw.setdefault("creationflags", CREATE_NO_WINDOW)
    kw.setdefault("env", utf8_env())
    if kw.get("text"):
        kw.setdefault("encoding", "utf-8"); kw.setdefault("errors", "replace")
    return subprocess.run([str(c) for c in cmd], **kw)


def mmss(t):
    t = max(0.0, float(t))
    return f"{int(t // 60)}:{t % 60:05.2f}"


def jload(p, default=None):
    try:
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return default


def jdump(p, d, indent=1):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=indent, ensure_ascii=False)
    os.replace(tmp, p)


# ---------------------------------------------------------------- job and file
def job_dir(arg):
    a = str(arg).replace("\\", "/").rstrip("/")
    if os.path.exists(os.path.join(a, "job.json")):
        return os.path.abspath(a).replace("\\", "/")
    for root in (f"{STUDIO}/jobs", f"{STUDIO}/efficiency-test", f"{STUDIO}/edit-test"):
        p = f"{root}/{a}"
        if os.path.exists(os.path.join(p, "job.json")):
            return p
    die(f"no job '{arg}' (looked for a job.json in the folder, Studio/jobs, efficiency-test, edit-test)")


def resolve_file(job, f):
    f = str(f).replace("\\", "/")
    if re.fullmatch(r"short-\d+", f):
        f = f"out/pro-{f}.mp4"
    elif f in ("long", "video"):
        f = next((c for c in ("out/evidence-long.mp4", "out/video-ours.mp4", "out/pro-long.mp4") if os.path.exists(os.path.join(job, c))), "out/evidence-long.mp4")
    full = f if os.path.isabs(f) else os.path.join(job, f)
    if not os.path.exists(full):
        die(f"{full} does not exist")
    rel = os.path.relpath(full, job).replace("\\", "/")
    return rel, full.replace("\\", "/")


def lock_reason(job):
    """Same rule as oneshot.py: a job Ty approved, marked locked, or with something posted is not written without --force (a note from Ty on it is the permission)."""
    j = jload(os.path.join(job, "job.json"), {})
    if j.get("approved_by_ty"):
        return f"Ty approved it (job.json approved_by_ty, {j.get('approved_at', '')})"
    if j.get("locked"):
        return "job.json says locked"
    if jload(os.path.join(job, "posted.json")):
        return "something from this job is already posted (posted.json)"
    return None


def clip_of(rel):
    m = re.search(r"(short-\d+)", os.path.basename(rel))
    return m.group(1) if m else None


def probe(path):
    r = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate,nb_frames,duration,profile,level,pix_fmt,color_range,color_space,color_transfer,color_primaries,bit_rate",
            "-of", "json", path], capture_output=True, text=True)
    s = (json.loads(r.stdout).get("streams") or [{}])[0]
    n, d = s.get("avg_frame_rate", "25/1").split("/")
    s["fps_f"] = Fraction(int(n), int(d))
    s["fps"] = float(s["fps_f"])
    return s


def video_packets(path):
    """[(decode_index, pts_ticks_as_seconds, is_key)] in file (decode) order, from ffprobe."""
    r = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", path], capture_output=True, text=True)
    out = []
    for ln in r.stdout.splitlines():
        p = ln.strip().split(",")
        if len(p) < 2 or not p[0] or p[0] == "N/A":
            continue
        out.append((float(p[0]), "K" in p[1]))
    return out


# ---------------------------------------------------------------- time parsing
def parse_t(s, fps, ctx=None):
    """-> (seconds, frame). See the module doc for the forms."""
    s = str(s).strip()
    m = re.fullmatch(r"f(?:rame)?[:=]?\s*(\d+)", s, re.I)
    if m:
        n = int(m.group(1)); return n / fps, n
    if s.lower().startswith("word:") or s.lower().startswith("shot:"):
        if ctx is None:
            die("a word:/shot: anchor needs the job's timing; pass it through a command that has a job")
        t = ctx.anchor_time(s)
        return t, int(round(t * fps))
    m = re.fullmatch(r"((?:\d+:){0,2}\d+)(?:\.(\d+))?(?:\+(\d+))?s?", s)
    if not m:
        die(f"cannot read the time '{s}' (use 6:58, 6:58.5, 6:58+12, 418.5, f10450, word:NAME@B#N, shot:ID)")
    parts = [int(x) for x in m.group(1).split(":")]
    t = 0.0
    for x in parts:
        t = t * 60 + x
    if m.group(2):
        t += float("0." + m.group(2))
    if m.group(3):
        t += int(m.group(3)) / fps
    return t, int(round(t * fps))


def pf(s, fps, ctx=None):
    """A FRAME argument (--from, --to, --with): a bare integer is a frame number; anything else is a time (see parse_t)."""
    s = str(s).strip()
    if re.fullmatch(r"\d+", s):
        return int(s)
    return parse_t(s, fps, ctx)[1]


# ---------------------------------------------------------------- frames, strips
def extract_frames(path, start_frame, count, fps, w, h=None, step=1):
    """PIL images of `count` frames from start_frame (every `step`th), scaled to w (h from the aspect). Accurate seek by decoding from the keyframe."""
    from PIL import Image
    pr = probe(path)
    H = h or int(round(w * pr["height"] / pr["width"] / 2) * 2)
    t0 = max(0.0, (start_frame - 0.25) / fps) if start_frame else 0.0
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{t0:.6f}", "-i", path, "-frames:v", str(count * step + 2), "-vf", f"scale={w}:{H}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = sh(cmd, capture_output=True).stdout
    sz = w * H * 3
    n = len(raw) // sz
    imgs = [Image.frombytes("RGB", (w, H), raw[i * sz:(i + 1) * sz]) for i in range(n)]
    # -ss to 0.25 frame before start_frame lands on start_frame (CFR); frame 0 of `imgs` is start_frame
    return imgs[: count * step: step]


def strip_png(rows, out, fps, tile_w, cols=8, marks=()):
    """rows: [(label, first_frame, step, [PIL images])]; one labelled grid per row stacked into one PNG. marks: frame numbers drawn with a red frame."""
    from PIL import Image, ImageDraw, ImageFont
    try:
        font = ImageFont.load_default(size=13)
    except Exception:
        font = ImageFont.load_default()
    pad, lab = 4, 18
    blocks = []
    for label, f0, step, imgs in rows:
        if not imgs:
            continue
        tw, th = imgs[0].size
        nrow = int(math.ceil(len(imgs) / cols))
        W = cols * (tw + pad) + pad
        Hh = 22 + nrow * (th + lab + pad) + pad
        im = Image.new("RGB", (W, Hh), (18, 18, 18)); d = ImageDraw.Draw(im)
        d.text((pad, 3), label, fill=(255, 220, 120), font=font)
        for i, fr in enumerate(imgs):
            r, c = divmod(i, cols)
            x, y = pad + c * (tw + pad), 22 + r * (th + lab + pad)
            im.paste(fr, (x, y + lab))
            fn = f0 + i * step
            red = fn in marks
            d.text((x, y + 2), f"f{fn} {fn / fps:.2f}s", fill=(255, 90, 90) if red else (220, 220, 220), font=font)
            if red:
                d.rectangle([x - 1, y + lab - 1, x + tw, y + lab + th], outline=(255, 60, 60), width=2)
        blocks.append(im)
    W = max(b.size[0] for b in blocks); Hh = sum(b.size[1] for b in blocks)
    out_im = Image.new("RGB", (W, Hh), (18, 18, 18)); y = 0
    for b in blocks:
        out_im.paste(b, (0, y)); y += b.size[1]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    out_im.save(out)
    return out


def detect_cuts(path, t_a, t_b, fps):
    """Hard cuts (frame numbers) between t_a and t_b of a finished file: the same test as check-final-frames (a spike >= 8 grey levels and >= 4x the local median)."""
    import numpy as np
    ta = max(0.0, t_a - 1 / fps)
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{ta:.6f}", "-i", path, "-t", f"{t_b - ta:.4f}", "-vf", "scale=160:90:flags=area,format=gray", "-f", "rawvideo", "-"]
    raw = sh(cmd, capture_output=True).stdout
    n = len(raw) // (160 * 90)
    if n < 3:
        return []
    F = np.frombuffer(raw[: n * 160 * 90], np.uint8).reshape(n, 90, 160).astype(np.int16)
    d1 = np.zeros(n, np.float32); d1[1:] = np.abs(F[1:] - F[:-1]).reshape(n - 1, -1).mean(1)
    base = int(round(ta * fps))
    cuts = []
    for i in range(1, n):
        lo, hi = max(1, i - 10), min(n, i + 11)
        nb = np.concatenate([d1[lo:i], d1[i + 1:hi]])
        med = float(np.median(nb)) if len(nb) else 0.0
        if d1[i] >= 8 and d1[i] >= 4 * max(med, 0.5):
            cuts.append(base + i)
    clusters = []
    for i in cuts:     # spikes within 3 frames of each other are ONE transition (a dissolve or a fast move), as in check-final-frames
        if clusters and i - clusters[-1][1] <= 3:
            clusters[-1][1] = i
        else:
            clusters.append([i, i])
    return [tuple(c) for c in clusters]


# ---------------------------------------------------------------- the job's timing (blocks, words, scenes)
_PL = {}


def pro_look():
    if "m" not in _PL:
        spec = importlib.util.spec_from_file_location("pro_look", os.path.join(PRO, "pro-look.py"))
        m = importlib.util.module_from_spec(spec); sys.modules["pro_look"] = m; spec.loader.exec_module(m)
        _PL["m"] = m
    return _PL["m"]


def norm(w):
    return re.sub(r"[^a-z0-9]", "", str(w).lower())


class Ctx:
    """Everything `where` and the plan edits need about one output file: its kind, plan, Timing (word times of the script blocks), and the map from the narration's clock to the file's."""

    def __init__(self, job, rel, full):
        self.job, self.rel, self.full = job, rel, full
        self.clip = clip_of(rel)
        self.pr = probe(full)
        self.fps = self.pr["fps"]
        self.kind = "short" if self.clip else "long"
        self.tl_final = None; self.parts = []
        self._T = None; self._scenes = None
        if self.kind == "long":
            base = os.path.splitext(os.path.basename(rel))[0]
            self.tl_final = jload(os.path.join(job, "out", base + ".timeline.json"), {})
            self.parts = self.tl_final.get("parts", []) if isinstance(self.tl_final, dict) else []
            src = (self.tl_final or {}).get("source", {}).get("timeline") or "video-ours.timeline.json"
            self.name = src.replace(".timeline.json", "")
            self.plan_path = os.path.join(job, "pro-scenes.json")
            self.work = os.path.join(job, "work", "pro")
        else:
            self.name = self.clip
            self.plan_path = os.path.join(job, "pro-shorts-plan.json")
            self.work = os.path.join(job, "work", f"pro-{self.clip}")

    # ---- clocks
    def final_of_narr(self, t):
        if not self.parts:
            return t
        for g in self.parts:
            if g.get("type") == "block-group" and g["narration_from"] - 0.01 <= t <= g["narration_to"] + 0.01:
                return g["start"] + (t - g["narration_from"])
        return None

    def narr_of_final(self, t):
        if not self.parts:
            return t, None
        for g in self.parts:
            if g["start"] - 1e-6 <= t < g["end"] + 1e-6:
                if g.get("type") == "block-group":
                    return g["narration_from"] + (t - g["start"]), g
                return None, g
        return None, None

    # ---- timing
    def timing(self):
        if self._T is None:
            try:
                PL = pro_look()
                tl = jload(os.path.join(self.job, "out", f"{self.name}.timeline.json"))
                self._T = PL.Timing(self.job, self.name, len(tl["blocks"]) - 1, self.work)
            except SystemExit as e:
                die(f"could not build the word timing for {self.name}: {e}")
        return self._T

    def words(self):
        """[{b, i, w, t0, t1}] in THIS FILE's clock (words inside tape runs do not exist)."""
        T = self.timing(); out = []
        for b, ws in enumerate(T.by_block[: len(T.tl["blocks"])]):
            for i, (w, s, e) in enumerate(ws):
                f0, f1 = self.final_of_narr(s), self.final_of_narr(e)
                if f0 is None or f1 is None:
                    continue
                out.append({"b": b, "i": i, "w": w, "t0": f0, "t1": f1})
        return out

    def scenes(self):
        """[{id, t0, t1, scene}] of the plan in this file's clock; plate_b of a scene is its own shot 'ID:b'."""
        if self._scenes is not None:
            return self._scenes
        plan = jload(self.plan_path, {})
        raw = plan["clips"][self.clip]["scenes"] if self.kind == "short" else plan.get("scenes", [])
        T = self.timing(); rows = []
        for sc in raw:
            try:
                t0 = T.anchor_abs(sc["at"])
            except SystemExit:
                t0 = None
            rows.append({"id": sc["id"], "t0n": t0, "scene": sc})
            if "plate_b_at" in sc and isinstance(sc["plate_b_at"], dict):
                try:
                    rows.append({"id": sc["id"] + ":b", "t0n": T.anchor_abs(sc["plate_b_at"]), "scene": sc, "sub": True})
                except SystemExit:
                    pass
        rows = [r for r in rows if r["t0n"] is not None]
        rows.sort(key=lambda r: r["t0n"])
        total = float(self.pr.get("duration") or 0)
        for i, r in enumerate(rows):
            r["t0"] = self.final_of_narr(r["t0n"]) if self.kind == "long" else r["t0n"]
            nx = rows[i + 1]["t0n"] if i + 1 < len(rows) else None
            r["t1"] = (self.final_of_narr(nx) if self.kind == "long" else nx) if nx is not None else total
            if self.kind == "long" and r["t0"] is not None:      # a scene never runs on past the end of its narrator piece (tape runs sit between pieces)
                g = next((g for g in self.parts if g.get("type") == "block-group" and g["start"] - 1e-3 <= r["t0"] <= g["end"] + 1e-3), None)
                if g is not None and (r["t1"] is None or r["t1"] > g["end"]):
                    r["t1"] = g["end"]
        self._scenes = rows
        return rows

    def shot_range(self, sid):
        for r in self.scenes():
            if r["id"] == sid:
                return r
        if self.kind == "long":
            for g in self.parts:
                if g.get("id") == sid:
                    return {"id": sid, "t0": g["start"], "t1": g["end"], "tape": True}
        die(f"no shot '{sid}' in the plan or the tape runs; ids: " + ", ".join(r["id"] for r in self.scenes()[:40]) + " ...")

    def anchor_time(self, spec):
        spec = spec.strip()
        if spec.lower().startswith("shot:"):
            return self.shot_range(spec[5:])["t0"]
        m = re.fullmatch(r"word:(.+?)(?:@(\d+))?(?:#(\d+))?", spec, re.I)
        if not m:
            die(f"cannot read '{spec}' (word:NAME@BLOCK#N)")
        w, b, n = m.group(1), m.group(2), int(m.group(3) or 1)
        hits = [x for x in self.words() if norm(x["w"]) == norm(w) and (b is None or x["b"] == int(b))]
        if len(hits) < n:
            die(f"the word '{w}'" + (f" in block {b}" if b else "") + f" is not there {n} time(s) (found {len(hits)}; blocks: {sorted({x['b'] for x in hits})})")
        if b is None and len(hits) > 1 and n == 1:
            say(f"  note: '{w}' occurs {len(hits)} times (blocks {[x['b'] for x in hits]}); using the first. Add @BLOCK to choose.")
        return hits[n - 1]["t0"]


def where(job, rel, full, at, span, every, as_json):
    cx = Ctx(job, rel, full)
    fps = cx.fps
    t, fr = parse_t(at, fps, cx)
    info = {"file": rel, "size": f"{cx.pr['width']}x{cx.pr['height']}", "fps": fps, "t": round(t, 3), "tc": mmss(t), "frame": fr}
    say(f"{rel}  {cx.pr['width']}x{cx.pr['height']} @ {fps:g} fps, {float(cx.pr.get('duration') or 0):.2f} s")
    say(f"at {mmss(t)} = frame {fr} ({t:.3f} s)")
    cuts = detect_cuts(full, max(0, t - 6), t + 6, fps)
    before = [c[1] for c in cuts if c[1] <= fr]; after = [c[0] for c in cuts if c[0] > fr]
    cb = before[-1] if before else None; ca = after[0] if after else None
    inside = next((c for c in cuts if c[0] <= fr <= c[1]), None)
    info["cuts_near"] = [list(c) for c in cuts]
    say("cuts/transitions within +-6 s (frame, time): " + (", ".join((f"f{c[0]} {mmss(c[0] / fps)}" if c[0] == c[1] else f"f{c[0]}-f{c[1]} {mmss(c[0] / fps)} (a transition of {c[1] - c[0] + 1} frames)") for c in cuts) or "none"))
    if inside:
        say(f"this frame is INSIDE a transition (f{inside[0]}..f{inside[1]})")
    if cb is not None and ca is not None:
        say(f"this shot (pixels): f{cb}..f{ca - 1} = {(ca - cb) / fps:.2f} s ({fr - cb} frames in, {ca - fr} to the next cut)")
    elif cb is not None:
        say(f"this shot (pixels): started at f{cb} ({(fr - cb) / fps:.2f} s ago); no cut in the next 6 s")
    try:
        sc = [r for r in cx.scenes() if r["t0"] is not None and r["t0"] - 1e-3 <= t < (r["t1"] or 9e9)]
        if sc:
            r = sc[-1]; s = r["scene"]
            pl = s.get("plate_b") if r.get("sub") else s.get("plate")
            pl = pl or {}
            what = pl.get("img") or pl.get("file") or pl.get("kind")
            say(f"plan shot: {r['id']}  {mmss(r['t0'])}-{mmss(r['t1'])} ({r['t1'] - r['t0']:.2f} s)  plate {pl.get('kind')} {what}  type {s.get('type')}" + (f"  label '{s.get('label')}'" if s.get("label") else ""))
            info["plan_shot"] = {"id": r["id"], "t0": round(r["t0"], 3), "t1": round(r["t1"], 3), "plate": what}
            ids = [x["id"] for x in cx.scenes()]
            i = ids.index(r["id"])
            say(f"  neighbours: before {ids[i - 1] if i else '-'}  after {ids[i + 1] if i + 1 < len(ids) else '-'}")
    except SystemExit:
        raise
    except Exception as e:
        say(f"  (plan shot not resolved: {type(e).__name__}: {str(e)[:100]})")
    if cx.kind == "long" and cx.parts:
        nt, part = cx.narr_of_final(t)
        if part and part.get("type") == "run":
            run = next((x for x in (cx.tl_final.get("runs") or []) if x.get("id") == part.get("id")), {})
            off = t - part["start"]
            src_t = None
            acc = 0.0
            for a, b in run.get("segments", []):
                if off <= acc + (b - a):
                    src_t = a + (off - acc); break
                acc += b - a
            say(f"tape run: {part.get('id')} ({part.get('kind')}), {off:.2f} s into the run of {part['end'] - part['start']:.2f} s"
                + (f", source time {mmss(src_t)}" if src_t is not None else "") + (f", tag '{run.get('tag')}'" if run.get("tag") else ""))
            info["tape_run"] = {"id": part.get("id"), "offset_s": round(off, 3), "source_t": src_t}
        elif part:
            say(f"narrator piece (narration clock {nt:.2f} s)")
    try:
        ws = cx.words()
        near = [x for x in ws if x["t0"] <= t + 0.5]
        if near:
            cur = [x for x in ws if x["t0"] - 0.02 <= t <= x["t1"] + 0.02]
            w = cur[-1] if cur else near[-1]
            ix = ws.index(w)
            pv = ws[ix - 1]["w"] if ix else "-"; nx = ws[ix + 1]["w"] if ix + 1 < len(ws) else "-"
            n_occ = sum(1 for x in ws if x["b"] == w["b"] and norm(x["w"]) == norm(w["w"]) and x["i"] <= w["i"])
            say(f"block {w['b']}, word #{w['i'] + 1} '{w['w']}' (occurrence {n_occ} in the block) {mmss(w['t0'])}-{mmss(w['t1'])}" + ("" if cur else "  [between words: the last one said]") + f"   ...{pv} [{w['w']}] {nx}...")
            info["word"] = {"block": w["b"], "index": w["i"], "word": w["w"], "t0": round(w["t0"], 3), "t1": round(w["t1"], 3), "n": n_occ}
            nxt = ws[ix + 1] if ix + 1 < len(ws) else None
            if nxt and nxt["b"] == w["b"]:
                say(f"gap to the next word: {max(0, nxt['t0'] - w['t1']):.2f} s")
    except SystemExit:
        raise
    except Exception as e:
        say(f"  (words not resolved: {type(e).__name__}: {str(e)[:100]})")
    # strip: +-span s, every `every`th frame, plus the marked frame
    step = every or max(1, int(round(2 * span * fps / 24)))
    k = int(span * fps // step)
    f0 = fr - k * step
    if f0 < 0:
        f0 += step * int(math.ceil(-f0 / step))
    cnt = 2 * k + 1
    tile = 150 if cx.pr["height"] > cx.pr["width"] else 240
    imgs = extract_frames(full, f0, cnt, fps, tile, step=step)
    out = os.path.join(job, "work", "edit", f"where-{os.path.splitext(os.path.basename(rel))[0]}-{fr}.png")
    marks = {fr}
    strip_png([(f"{rel}  +-{span:g} s around {mmss(t)} (frame {fr}), every {step} frame(s)", f0, step, imgs)], out, fps, tile, cols=8 if tile > 200 else 12, marks=marks)
    say(f"frame strip: {out}")
    info["strip"] = out
    if as_json:
        print(json.dumps(info))
    return info


# ---------------------------------------------------------------- the fast picture path
def sniff_encoder(path):
    with open(path, "rb") as f:
        head = f.read(6_000_000)
    i = head.find(b"x264 - core")
    if i < 0:
        return {"enc": "unknown"}
    s = head[i: head.find(b"\x00", i)].decode("latin1")
    o = dict(kv.split("=", 1) for kv in s.split("options:")[-1].split() if "=" in kv)
    sub = int(o.get("subme", 7))
    preset = {0: "ultrafast", 1: "superfast", 2: "veryfast", 4: "faster", 6: "fast", 7: "medium", 8: "slow", 9: "slower", 10: "veryslow", 11: "placebo"}.get(sub, "medium")
    if o.get("rc") != "crf":
        return {"enc": "x264-other", "opts": o}
    return {"enc": "x264", "preset": preset, "crf": o.get("crf", "22.0"), "maxrate": o.get("vbv_maxrate"), "bufsize": o.get("vbv_bufsize"), "keyint": int(o.get("keyint", 250)), "opts": o}


def color_args(pr):
    a = []
    if pr.get("color_range") in ("tv", "pc"):
        a += ["-color_range", pr["color_range"]]
    for k, f in (("color_space", "-colorspace"), ("color_primaries", "-color_primaries"), ("color_transfer", "-color_trc")):
        if pr.get(k) and pr[k] != "unknown":
            a += [f, pr[k]]
    return a


def seg_encoder_args(path, pr, mode):
    """(args, label) to re-encode a segment so its SPS/PPS match the file's."""
    e = sniff_encoder(path)
    if e["enc"] == "x264":
        a = ["-c:v", "libx264", "-preset", e["preset"], "-crf", e["crf"]]
        if e.get("maxrate"):
            a += ["-maxrate", f"{e['maxrate']}k", "-bufsize", f"{e['bufsize']}k"]
        if e["keyint"] != 250:
            a += ["-g", str(e["keyint"])]
        return a, f"x264 {e['preset']} crf {e['crf']}"
    if e["enc"] == "unknown":     # not x264: most likely our own NVENC finish (vencode.py profiles). The SPS carries the rate cap, so try each profile on 3 frames and keep the one whose SPS/PPS equal the file's.
        ref = avcc(path)
        for name, cq, mx, bs in (("short-final", "24", "14M", "28M"), ("long-final", "27", "16M", "32M"), ("footage-final", "21", "20M", "40M"), ("piece", "24", "30M", "60M")):
            args = ["-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-b:v", "0", "-cq", cq, "-maxrate", mx, "-bufsize", bs, "-spatial-aq", "1", "-temporal-aq", "1", "-profile:v", "high"]
            tmp = os.path.join(os.path.dirname(path) if False else os.environ.get("TEMP", "."), f"edit-probe-{os.getpid()}.mp4")
            r = sh(["ffmpeg", "-v", "error", "-y", "-i", path, "-an", "-frames:v", "3", "-pix_fmt", "yuv420p"] + color_args(pr) + args + [tmp], capture_output=True)
            try:
                same = r.returncode == 0 and avcc(tmp) == ref
            finally:
                try: os.remove(tmp)
                except OSError: pass
            if same:
                return args, f"h264_nvenc p7 ({name} profile, SPS/PPS match)"
        return None, "nvenc-unmatched"
    return None, e["enc"]


def build_filter(seg_len, ops, W, H):
    """ops (frames relative to the segment): ("hold", a, b, j) frames [a,b] = copies of frame j; ("box", a, b, j, x, y, w, h, "with"|"blur"). Returns a -filter_complex string ending in [v]."""
    holds = sorted([o for o in ops if o[0] == "hold"], key=lambda o: o[1])
    boxes = [o for o in ops if o[0] == "box"]
    for x, y in zip(holds, holds[1:]):
        if y[1] <= x[2]:
            die(f"two edits overlap at frames {y[1]}..{x[2]} of the segment")
    pieces, pos = [], 0
    for _, a, b, j in holds:
        if a > pos:
            pieces.append(("run", pos, a))
        pieces.append(("hold", a, b + 1, j))
        pos = b + 1
    if pos < seg_len:
        pieces.append(("run", pos, seg_len))
    need_split = len(pieces) + len(boxes)
    parts = [f"[0:v]setpts=PTS-STARTPTS,split={need_split}" + "".join(f"[s{i}]" for i in range(need_split))]
    labels = []; si = 0
    for k, p in enumerate(pieces):
        if p[0] == "run":
            parts.append(f"[s{si}]trim=start_frame={p[1]}:end_frame={p[2]},setpts=PTS-STARTPTS[p{k}]")
        else:
            n = p[2] - p[1]
            parts.append(f"[s{si}]trim=start_frame={p[3]}:end_frame={p[3] + 1},setpts=PTS-STARTPTS,loop=loop={n - 1}:size=1:start=0,setpts=N/FRAME_RATE/TB[p{k}]")
        labels.append(f"[p{k}]"); si += 1
    cur = "vv"
    if len(labels) == 1:
        parts.append(f"{labels[0]}null[{cur}]")
    else:
        parts.append("".join(labels) + f"concat=n={len(labels)}:v=1:a=0,setpts=N/FRAME_RATE/TB[{cur}]")
    for bi, o in enumerate(boxes):
        _, a, b, j, x, y, w, h, mode = o
        ref = f"[s{si}]"; si += 1
        if mode == "blur":
            parts.append(f"{ref}crop={w}:{h}:{x}:{y},boxblur=24:3[bx{bi}]")
        else:
            parts.append(f"{ref}trim=start_frame={j}:end_frame={j + 1},setpts=PTS-STARTPTS,crop={w}:{h}:{x}:{y}[bx{bi}]")
        nxt = f"o{bi}"
        parts.append(f"[{cur}][bx{bi}]overlay={x}:{y}:enable='between(n,{a},{b})':eof_action=repeat[{nxt}]")
        cur = nxt
    parts.append(f"[{cur}]null[v]")
    return ";".join(parts)


def keyframes_info(pkts, fps):
    """display frame index -> decode index, list of keyframe display indexes."""
    disp = {}
    keys = []
    for di, (pts, k) in enumerate(pkts):
        fi = int(round(pts * fps))
        disp[fi] = di
        if k:
            keys.append(fi)
    return disp, sorted(keys)


def avcc(path):
    import av
    with av.open(path) as c:
        return bytes(c.streams.video[0].codec_context.extradata or b"")


def audio_sha(path):
    import av
    h = hashlib.sha1(); n = 0
    with av.open(path) as c:
        a = c.streams.audio[0]
        for p in c.demux(a):
            if p.size:
                h.update(bytes(p)); n += 1
    return h.hexdigest()[:16], n


def nal_has_idr(data, lsz):
    i, n = 0, len(data)
    while i + lsz < n:
        ln = int.from_bytes(data[i:i + lsz], "big")
        if ln <= 0 or i + lsz + ln > n:
            return False
        if data[i + lsz] & 0x1f == 5:
            return True
        i += lsz + ln
    return False


def splice_packets(src, dst, segs, pkts_src):
    """segs: [(decode_i0, decode_i1, seg_mp4)]. Copies every packet of src except the video packets [i0, i1) of each segment, which come from the segment file (timestamps moved onto the source's clock).
    Returns the number of video packets written."""
    import av
    segs = sorted(segs)
    ic = av.open(src); oc = av.open(dst, "w", options={"movflags": "faststart"})
    vin = ic.streams.video[0]
    ain = ic.streams.audio[0] if ic.streams.audio else None
    ed = bytes(vin.codec_context.extradata or b"")
    lsz = (ed[4] & 3) + 1 if len(ed) > 4 else 4
    vout = oc.add_stream_from_template(vin)
    aout = oc.add_stream_from_template(ain) if ain else None
    si = 0; vi = 0; written = 0; skip_until = -1

    def load_seg(path):
        c = av.open(path); st = c.streams.video[0]
        pk = [p for p in c.demux(st) if p.size]
        tb = st.time_base
        return c, pk, tb

    streams = [vin] + ([ain] if ain else [])
    for p in ic.demux(*streams):
        if p.size == 0:
            continue
        if p.stream.type == "audio":
            p.stream = aout; oc.mux(p); continue
        if si < len(segs) and vi == segs[si][0]:
            i0, i1, sp = segs[si]
            c, pk, stb = load_seg(sp)
            if len(pk) != i1 - i0:
                raise RuntimeError(f"segment has {len(pk)} packets, expected {i1 - i0}")
            if not (p.is_keyframe and nal_has_idr(bytes(p), lsz)):
                raise RuntimeError(f"source packet {i0} is not an IDR frame (open GOP): cannot cut there")
            if not nal_has_idr(bytes(pk[0]), lsz):
                raise RuntimeError("the new segment does not start with an IDR frame")
            first_pts = min(q.pts for q in pk)
            shift = Fraction(p.pts) * p.time_base - Fraction(first_pts) * stb
            for q in pk:
                q.pts = int(round(q.pts + shift / stb)); q.dts = int(round(q.dts + shift / stb))
                q.stream = vout; oc.mux(q); written += 1
            c.close()
            skip_until = i1
        if vi < skip_until:
            vi += 1
            continue
        if si < len(segs) and vi >= segs[si][1]:
            si += 1
        p.stream = vout; oc.mux(p); vi += 1; written += 1
    ic.close(); oc.close()
    return written


def pick_gate(job, f):
    """The check-final-frames --ok file of the job, if there is one."""
    p = os.path.join(job, "final-frames-ok.json")
    return ["--ok", p] if os.path.exists(p) else []


class PictureEdit:
    def __init__(self, job, rel, full, ops_abs, label, mode="auto", cq=23, tmpdir=None):
        """ops_abs: ("hold", a, b, j) or ("box", a, b, j, x, y, w, h, mode) in absolute frame numbers."""
        self.job, self.rel, self.full, self.ops, self.label, self.mode, self.cq = job, rel, full, ops_abs, label, mode, cq
        self.pr = probe(full); self.fps = self.pr["fps"]
        self.W, self.H = self.pr["width"], self.pr["height"]
        self.tmp = tmpdir or os.path.join(job, "work", "edit", "tmp")
        os.makedirs(self.tmp, exist_ok=True)
        self.timings = {}

    def plan_segments(self):
        t = time.time()
        pkts = video_packets(self.full)
        self.pkts = pkts
        disp, keys = keyframes_info(pkts, self.fps)
        self.disp, self.keys = disp, keys
        n = len(pkts)
        self.nframes = n
        lo_hi = []
        for op in self.ops:
            frames = [op[1], op[2], op[3]] if op[0] == "box" or op[0] == "hold" else [op[1], op[2]]
            lo_hi.append((min(frames), max(frames)))
        for lo, hi in lo_hi:
            if lo < 0 or hi >= n:
                die(f"frame out of range (the file has {n} frames: 0..{n - 1})")
        segs = []
        for lo, hi in sorted(lo_hi):
            k0 = max(k for k in keys if k <= lo)
            nxt = [k for k in keys if k > hi]
            k1 = nxt[0] if nxt else n
            if segs and k0 <= segs[-1][1]:
                segs[-1] = (segs[-1][0], max(segs[-1][1], k1))
            else:
                segs.append((k0, k1))
        self.segs = segs
        self.timings["probe_s"] = round(time.time() - t, 2)

    def encode_segments(self):
        t = time.time()
        enc, lab = seg_encoder_args(self.full, self.pr, self.mode)
        self.enc_label = lab
        self.seg_files = []
        for si, (k0, k1) in enumerate(self.segs):
            rel_ops = []
            for op in self.ops:
                if k0 <= min(op[1], op[2], op[3]) and max(op[1], op[2], op[3]) < k1:
                    if op[0] == "hold":
                        rel_ops.append(("hold", op[1] - k0, op[2] - k0, op[3] - k0))
                    else:
                        rel_ops.append(("box", op[1] - k0, op[2] - k0, op[3] - k0) + tuple(op[4:]))
            out = os.path.join(self.tmp, f"seg{si}.mp4")
            if enc is None:
                self.seg_files.append(None); continue
            fc = build_filter(k1 - k0, rel_ops, self.W, self.H)
            cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{(k0 - 0.5) / self.fps:.6f}", "-i", self.full, "-an", "-filter_complex", fc, "-map", "[v]", "-frames:v", str(k1 - k0),
                   "-pix_fmt", "yuv420p"] + color_args(self.pr) + enc + ["-an", out]
            r = sh(cmd, capture_output=True, text=True)
            if r.returncode or not os.path.exists(out):
                die("segment encode failed: " + r.stderr[-800:])
            self.seg_files.append(out)
        self.timings["segment_encode_s"] = round(time.time() - t, 2)

    def can_smart(self):
        if self.mode == "full" or any(s is None for s in self.seg_files):
            return False, "encoder of the file is not x264 (settings cannot be matched)" if self.mode != "full" else "mode full"
        ref = avcc(self.full)
        for s in self.seg_files:
            if avcc(s) != ref:
                return False, "the new segment's SPS/PPS differ from the file's"
        return True, ""

    def strips(self, tag):
        """Before / after strip around every op; the after comes from the segment file (or, in dry-run of full mode, is not available)."""
        out = []
        tile = 140 if self.H > self.W else 220
        for si, (k0, k1) in enumerate(self.segs):
            lo = min(min(o[1], o[2], o[3]) for o in self.ops if k0 <= min(o[1], o[2], o[3]) < k1)
            hi = max(max(o[1], o[2]) for o in self.ops if k0 <= min(o[1], o[2], o[3]) < k1)
            f0 = max(k0, lo - 3); f1 = min(k1 - 1, hi + 3)
            step = max(1, int(math.ceil((f1 - f0 + 1) / 16)))
            cnt = (f1 - f0) // step + 1
            before = extract_frames(self.full, f0, cnt, self.fps, tile, step=step)
            rows = [("BEFORE " + self.rel, f0, step, before)]
            if self.seg_files[si]:
                after = extract_frames(self.seg_files[si], f0 - k0, cnt, self.fps, tile, step=step)
                rows.append(("AFTER (the re-encoded segment)", f0, step, after))
            marks = {f for f in range(f0, f1 + 1) if any(o[1] <= f <= o[2] for o in self.ops)}
            p = os.path.join(self.job, "work", "edit", f"{tag}-{si + 1}.png")
            out.append(strip_png(rows, p, self.fps, tile, cols=min(8, max(4, cnt)), marks=marks))
        return out

    def apply(self, tmp_out):
        """Write the edited file to tmp_out (smart splice, or the whole-file GPU encode). Returns the method string."""
        t = time.time()
        ok, why = self.can_smart() if self.mode in ("auto", "smart") else (False, "mode full")
        if self.mode == "smart" and not ok:
            die("smart splice not possible: " + why)
        if ok:
            try:
                segs = []
                for (k0, k1), sf in zip(self.segs, self.seg_files):
                    i0 = self.disp[k0]; i1 = self.disp[k1] if k1 < self.nframes else self.nframes
                    segs.append((i0, i1, sf))
                n = splice_packets(self.full, tmp_out, segs, self.pkts)
                if n != self.nframes:
                    raise RuntimeError(f"wrote {n} video packets, expected {self.nframes}")
                self.timings["splice_s"] = round(time.time() - t, 2)
                return f"smart splice ({self.enc_label}; {len(self.segs)} segment(s) of {', '.join(str(k1 - k0) for k0, k1 in self.segs)} frames re-encoded, everything else copied)"
            except Exception as e:
                say(f"  smart splice failed ({type(e).__name__}: {str(e)[:200]}); falling back to the whole-file GPU encode")
                if os.path.exists(tmp_out):
                    os.remove(tmp_out)
        else:
            say(f"  smart splice not used: {why}")
        return self.full_encode(tmp_out, t)

    def full_filter(self):
        """Whole-file filter graph: one extra input of the same file per edit, freezeframes (hold) or overlay (box). Streams frame by frame (no split + trim + concat of the whole video)."""
        parts, cur, inputs = [], "0:v", 1
        for k, o in enumerate(sorted(self.ops, key=lambda o: o[1])):
            ref = f"{inputs}:v"; inputs += 1
            out = f"e{k}"
            if o[0] == "hold":
                parts.append(f"[{cur}][{ref}]freezeframes=first={o[1]}:last={o[2]}:replace={o[3]}[{out}]")
            else:
                _, a, b, j, x, y, w, h, mode = o
                if mode == "blur":
                    parts.append(f"[{ref}]trim=start_frame={a}:end_frame={a + 1},setpts=PTS-STARTPTS,crop={w}:{h}:{x}:{y}[r{k}]")
                    parts.append(f"[{cur}]split[m{k}][q{k}];[q{k}]crop={w}:{h}:{x}:{y},boxblur=24:3[bb{k}];[m{k}][bb{k}]overlay={x}:{y}:enable='between(n,{a},{b})'[{out}]")
                else:
                    parts.append(f"[{ref}]trim=start_frame={j}:end_frame={j + 1},setpts=PTS-STARTPTS,crop={w}:{h}:{x}:{y}[r{k}]")
                    parts.append(f"[{cur}][r{k}]overlay={x}:{y}:enable='between(n,{a},{b})':eof_action=repeat[{out}]")
            cur = out
        return ";".join(parts), cur, inputs - 1

    def full_encode(self, tmp_out, t0):
        fc, last, extra = self.full_filter()
        br = int(self.pr.get("bit_rate") or 8_000_000)
        mx = max(8_000_000, int(br * 1.6))
        gpu = ["-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-b:v", "0", "-cq", str(self.cq), "-maxrate", str(mx), "-bufsize", str(mx * 2), "-spatial-aq", "1", "-temporal-aq", "1", "-profile:v", "high"]
        ins = ["-i", self.full] * (1 + extra)
        base = ["ffmpeg", "-v", "error", "-y"] + ins + ["-filter_complex", fc, "-map", f"[{last}]", "-map", "0:a?", "-pix_fmt", "yuv420p"] + color_args(self.pr)
        r = sh(base + gpu + ["-c:a", "copy", "-movflags", "+faststart", tmp_out], capture_output=True, text=True)
        how = f"whole-file GPU encode (h264_nvenc p7 vbr cq {self.cq}), audio stream-copied"
        if r.returncode:
            say("  GPU encode failed (" + r.stderr[-200:].strip() + "); x264 fallback")
            r = sh(base + ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-c:a", "copy", "-movflags", "+faststart", tmp_out], capture_output=True, text=True)
            if r.returncode:
                die("whole-file encode failed: " + r.stderr[-500:])
            how = "whole-file x264 crf 20 (GPU encode failed), audio stream-copied"
        self.timings["full_encode_s"] = round(time.time() - t0, 2)
        return how

    def verify(self, tmp_out, method):
        """frame count + timestamps unchanged, audio bit-identical, the splice joins decode, every untouched frame outside the segments identical."""
        t = time.time()
        a0, an0 = audio_sha(self.full); a1, an1 = audio_sha(tmp_out)
        problems = []
        if a0 != a1 or an0 != an1:
            problems.append(f"audio changed ({an0} -> {an1} packets)")
        p1 = video_packets(tmp_out)
        if len(p1) != self.nframes:
            problems.append(f"frame count {self.nframes} -> {len(p1)}")
        else:
            bad = sum(1 for x, y in zip(sorted(q[0] for q in self.pkts), sorted(q[0] for q in p1)) if abs(x - y) > 1e-4)
            if bad:
                problems.append(f"{bad} video frame times moved")
            r = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=dts_time", "-of", "csv=p=0", tmp_out], capture_output=True, text=True)
            d = [float(x) for x in r.stdout.split() if x and x != "N/A"]
            if any(y <= x for x, y in zip(d, d[1:])):
                problems.append("decode timestamps are not strictly increasing")
        pr1 = probe(tmp_out)
        if abs(float(pr1.get("duration") or 0) - float(self.pr.get("duration") or 0)) > 0.05:
            problems.append(f"duration {self.pr.get('duration')} -> {pr1.get('duration')}")
        # decode each join: 1 s before the segment start to 1 s after its end, no decoder error
        for (k0, k1) in self.segs:
            a = max(0, k0 - int(self.fps)) / self.fps
            r = sh(["ffmpeg", "-v", "error", "-ss", f"{a:.4f}", "-i", tmp_out, "-t", f"{(k1 - k0) / self.fps + 2:.3f}", "-an", "-f", "null", "-"], capture_output=True, text=True)
            if r.stderr.strip():
                problems.append("decoder messages at the join: " + r.stderr.strip()[:200])
        # frames just after the last segment are copied bit for bit: their decoded hash must match
        for (k0, k1) in self.segs:
            if k1 + 1 < self.nframes and method.startswith("smart"):
                h = []
                for p in (self.full, tmp_out):
                    r = sh(["ffmpeg", "-v", "error", "-ss", f"{k1 / self.fps:.6f}", "-i", p, "-frames:v", "6", "-an", "-f", "framemd5", "-"], capture_output=True, text=True)
                    h.append([ln.split(",")[-1].strip() for ln in r.stdout.splitlines() if ln and not ln.startswith("#")])
                if h[0] != h[1] or not h[0]:
                    problems.append(f"frames after the segment ending at f{k1} differ from the original")
        self.timings["verify_s"] = round(time.time() - t, 2)
        return problems, a1


def next_n(job, rel):
    base = os.path.splitext(os.path.basename(rel))[0]
    d = os.path.join(job, os.path.dirname(rel))
    ns = [int(m.group(1)) for f in os.listdir(d) for m in [re.fullmatch(re.escape(base) + r"\.before-edit-(\d+)\.mp4", f)] if m]
    return (max(ns) + 1) if ns else 1


def log_edit(job, entry):
    p = os.path.join(job, "work", "edit", "edits.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    d = jload(p, {"edits": []})
    d["edits"].append(entry)
    jdump(p, d)


def save_version_copy(job, rel, backup_path):
    """out/versions/<name>.before-edit-<n>.mp4 as a hard link of the backup (instant, no extra disk) for the Review page's before/after (it lists versions from review-notes.json; Ty's note already saved this render there when he wrote it)."""
    d = os.path.join(job, os.path.dirname(rel), "versions")
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, os.path.basename(backup_path))
    if not os.path.exists(dst):
        try:
            os.link(backup_path, dst)
        except OSError:
            shutil.copy2(backup_path, dst)
    return os.path.relpath(dst, job).replace("\\", "/")


def run_gates(job, rel, scope, audio_changed, plan_edit, prev_key=None, prev_audio=None, new_audio=None, quiet=False):
    """The gates on the NEW file, recorded in JOB/gates.json. Returns (all_ok, [summary strings])."""
    import gates_ledger as GL
    full = os.path.join(job, rel)
    res = []; ok_all = True
    t = time.time()
    r = sh([PY, os.path.join(HERE, "check-final-frames.py"), full] + pick_gate(job, rel), capture_output=True, text=True)
    last = [ln for ln in r.stdout.splitlines() if ln.startswith("FINAL-FRAMES")]
    ok = r.returncode == 0
    ok_all &= ok
    res.append(f"final-frames {'PASS' if ok else 'FAIL'} ({time.time() - t:.0f} s)")
    if not ok:
        say("\n".join(ln for ln in r.stdout.splitlines() if "FAIL" in ln)[:1500])
    # names
    t = time.time()
    names_done = False
    if not audio_changed and prev_key and prev_audio and prev_audio == new_audio:
        old = GL.load(job)
        row = next((e for e in old["entries"] if e.get("file") == rel and e.get("gate") == "names" and e.get("key") == prev_key and e.get("result") == "PASS"), None)
        if row is not None:
            GL.record(job, rel, "names", "PASS", f"carried from {prev_key}: the audio stream is bit-identical (sha1 {new_audio}), only the picture was patched", extra={"carried_from": prev_key})
            res.append("names PASS (carried: audio bit-identical)")
            names_done = True
    try:      # voice-speed gate (Eagle, 17 Nov 2026): re-checked on every edit of a Short (a voice-fix retake/close-gap must not leave a stretched block)
        if scope != "long":
            import importlib.util
            sp_ = importlib.util.spec_from_file_location("cvs", os.path.join(HERE, "check-voice-speed.py")); cvs_ = importlib.util.module_from_spec(sp_); sp_.loader.exec_module(cvs_)
            n_, bad_ = cvs_.clip_check(job, scope, allow_shorter=0.20)
            GL.record(job, rel, "voice-speed", "PASS" if not bad_ else "FAIL", "; ".join(bad_) or f"{n_} blocks within 1% of their takes")
            res.append("voice-speed " + ("PASS" if not bad_ else "FAIL"))
            ok_all &= not bad_
    except Exception as ex_:
        res.append(f"voice-speed could not run ({ex_})")
    try:      # decoded-peak gate (Eagle, 18 Nov 2026): an edit must not leave a final that crackles
        import importlib.util
        sp_ = importlib.util.spec_from_file_location("cdp", os.path.join(HERE, "check-decoded-peak.py")); cdp_ = importlib.util.module_from_spec(sp_); sp_.loader.exec_module(cdp_)
        ok_, bad_, nums_ = cdp_.check(full) if "full" in dir() else cdp_.check(os.path.join(job, rel))
        GL.record(job, rel, "decoded-peak", "PASS" if ok_ else "FAIL", "; ".join(bad_) or str(nums_))
        res.append("decoded-peak " + ("PASS" if ok_ else "FAIL"))
        ok_all &= ok_
    except Exception as ex_:
        res.append(f"decoded-peak could not run ({ex_})")
    try:      # voice-scratch gate (Chip, 18 Nov 2026): re-checked on every edit of a long (an edit must not put an AAC generation or an untamed burst back into the voice)
        if scope == "long" and os.path.basename(rel).startswith(("pro-long", "evidence-long")):
            rs_ = sh([PY, os.path.join(HERE, "check-voice-scratch.py"), job, "--audio", rel, "--record", rel], capture_output=True, text=True)
            res.append("voice-scratch " + ("PASS" if rs_.returncode == 0 else "FAIL"))
            ok_all &= rs_.returncode == 0
            if rs_.returncode != 0:
                say(rs_.stdout[-600:])
    except Exception as ex_:
        res.append(f"voice-scratch could not run ({ex_})")
    if not names_done:
        cmd = [PY, os.path.join(HERE, "name_gate.py"), job, "--scope", scope, "--file", rel, "--record"] + (["--run-phones"] if audio_changed else [])
        r = sh(cmd, capture_output=True, text=True)
        okn = r.returncode == 0
        ok_all &= okn
        res.append(f"names {'PASS' if okn else 'FAIL'} ({time.time() - t:.0f} s)")
        if not okn:
            say(r.stdout[-1200:])
    if plan_edit or audio_changed:
        t = time.time()
        cmd = [PY, os.path.join(HERE, "viewer-pass.py"), job, "--quiet"] + (["--skip-long", "--shorts"] if scope.startswith("short") else ["--video", rel])
        r = sh(cmd, capture_output=True, text=True)
        okv = r.returncode == 0
        ok_all &= okv
        GL.record(job, rel, "viewer-pass", "PASS" if okv else "FAIL", (r.stdout or r.stderr)[-600:])
        res.append(f"viewer-pass {'PASS' if okv else 'FAIL'} ({time.time() - t:.0f} s)")
        if not okv:
            say(r.stdout[-1200:])
    return ok_all, res


def picture_edit_cli(a, ops_builder, op_name):
    job = job_dir(a.job); rel, full = resolve_file(job, a.file)
    cx = Ctx(job, rel, full)
    ops, desc = ops_builder(cx)
    pe = PictureEdit(job, rel, full, ops, op_name, mode=a.mode, cq=a.cq)
    t_all = time.time()
    pe.plan_segments(); pe.encode_segments()
    n = next_n(job, rel)
    tag = f"{os.path.splitext(os.path.basename(rel))[0]}-edit{n}-{'dry' if a.dry_run else 'apply'}"
    strips = pe.strips(tag)
    say(f"{op_name}: {desc}")
    say(f"  segment(s) to re-encode: " + ", ".join(f"f{k0}..f{k1 - 1} ({(k1 - k0) / pe.fps:.1f} s)" for k0, k1 in pe.segs) + f"   [{pe.timings.get('segment_encode_s')} s]")
    for s in strips:
        say(f"  before/after strip: {s}")
    ok_, why_ = pe.can_smart() if a.mode in ("auto", "smart") else (False, "mode full")
    say("  --apply will use: " + (f"the smart splice ({pe.enc_label}; every other packet copied bit for bit)" if ok_ else f"the whole-file GPU encode ({why_})"))
    if a.dry_run or not a.apply:
        say("DRY RUN: the file was not touched. Re-run with --apply to write it.")
        shutil.rmtree(pe.tmp, ignore_errors=True)
        return 0
    return finish_apply(a, job, rel, full, pe, op_name, desc, t_all, strips, n)


def finish_apply(a, job, rel, full, pe, op_name, desc, t_all, strips, n):
    import gates_ledger as GL
    base = os.path.splitext(os.path.basename(rel))[0]
    tmp_out = os.path.join(pe.tmp, base + ".edited.mp4")
    method = pe.apply(tmp_out)
    problems, new_audio = pe.verify(tmp_out, method)
    if problems:
        say("VERIFY FAILED, the file is not replaced: " + "; ".join(problems))
        return 1
    old_size, old_mt, old_key = GL.file_key(full)
    prev_audio, _ = audio_sha(full)
    backup = os.path.join(job, os.path.dirname(rel), f"{base}.before-edit-{n}.mp4")
    try:
        os.replace(full, backup)                   # same inode: size + mtime (the gate key) of the original are kept on the backup
    except PermissionError:
        die(f"{rel} is open in another program (the Studio or a player); close it and run again (nothing was changed)")
    shutil.move(tmp_out, full)
    ver = save_version_copy(job, rel, backup)
    t_g = time.time()
    scope = clip_of(rel) or "long"
    ok, res = run_gates(job, rel, scope, audio_changed=False, plan_edit=False, prev_key=old_key, prev_audio=prev_audio, new_audio=new_audio)
    t_total = time.time() - t_all
    gsize, gmt, gkey = GL.file_key(full)
    entry = {"n": n, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": op_name, "args": desc, "file": rel, "method": method, "seconds": round(t_total, 1),
             "timings": pe.timings, "before_key": old_key, "after_key": gkey, "backup": os.path.relpath(backup, job).replace("\\", "/"), "version_copy": ver,
             "size_before": old_size, "size_after": gsize, "gates": res, "strips": [os.path.relpath(s, job).replace("\\", "/") for s in strips]}
    log_edit(job, entry)
    GL.record(job, rel, "edit", "PASS" if ok else "FAIL", f"edit {n}: {op_name} {desc}; {method}", extra={"edit_n": n})
    shutil.rmtree(pe.tmp, ignore_errors=True)
    say(f"EDIT {n} {'OK' if ok else 'GATES FAILED'}: {rel} {op_name} {desc} | {method} | file {old_size / 1e6:.0f} -> {gsize / 1e6:.0f} MB | {t_total:.0f} s (gates {time.time() - t_g:.0f} s) | " + " ; ".join(res) + f" | backup {entry['backup']}")
    return 0 if ok else 1


# ---------------------------------------------------------------- picture-only commands
def cmd_replace_frames(a):
    def build(cx):
        fps = cx.fps
        f1 = pf(a.frm, fps, cx); f2 = pf(a.to, fps, cx) if a.to else f1
        if f2 < f1:
            die("--to is before --from")
        w = str(a.with_).strip().lower()
        j = f1 - 1 if w == "prev" else (f2 + 1 if w == "next" else pf(w, fps, cx))
        if j < 0:
            die("there is no frame before frame 0")
        return [("hold", f1, f2, j)], f"frames {f1}..{f2} ({f2 - f1 + 1}) <- frame {j} ({w})"
    if a.ops:
        ops = jload(a.ops, [])
        def build(cx):
            out = []
            for o in ops:
                f1 = pf(o["from"], cx.fps, cx); f2 = pf(o.get("to", o["from"]), cx.fps, cx)
                w = str(o["with"]).lower(); j = f1 - 1 if w == "prev" else (f2 + 1 if w == "next" else pf(w, cx.fps, cx))
                out.append(("hold", f1, f2, j))
            return out, f"{len(out)} range(s) from {a.ops}"
    return picture_edit_cli(a, build, "replace-frames")


def cmd_hold(a):
    def build(cx):
        f, fr = cx.fps, parse_t(a.at, cx.fps, cx)[1]
        n = int(round(a.for_ * cx.fps))
        if n < 2:
            die("--for is under 2 frames")
        return [("hold", fr + 1, fr + n - 1, fr)], f"frame {fr} held for {n} frames ({a.for_:g} s) over the next {n - 1} frames of picture"
    return picture_edit_cli(a, build, "hold")


def cmd_overlay_fix(a):
    def build(cx):
        fr1 = pf(a.frm, cx.fps, cx); fr2 = pf(a.to, cx.fps, cx)
        x, y, w, h = [int(float(v)) for v in a.box.split(",")]
        if not (a.with_ or a.blur):
            die("overlay-fix needs --with FRAME (a clean frame to copy the box from) or --blur")
        j = pf(a.with_, cx.fps, cx) if a.with_ else fr1
        if a.with_ is None:
            return [("box", fr1, fr2, j, x, y, w, h, "blur")], f"box {x},{y},{w},{h} blurred on frames {fr1}..{fr2}"
        return [("box", fr1, fr2, j, x, y, w, h, "with")], f"box {x},{y},{w},{h} on frames {fr1}..{fr2} copied from frame {j}"
    return picture_edit_cli(a, build, "overlay-fix")


def cmd_where(a):
    job = job_dir(a.job); rel, full = resolve_file(job, a.file)
    where(job, rel, full, a.at, a.span, a.every, a.json)
    return 0


def picture_same(path, fa, fb, fps, fx=None):
    """Is the shot between frames fa and fb a flash (A, X, A')? The picture before it (fa) and after it (fb) are close to each other and both far from the shot (fx, default the shot's middle): the same bridge test as check-final-frames."""
    import numpy as np
    def g(fn):
        raw = sh(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, fn / fps - 0.0001):.6f}", "-i", path, "-frames:v", "1", "-vf", "scale=160:90:flags=area,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
        return np.frombuffer(raw, np.uint8).astype(np.int16) if len(raw) == 160 * 90 else None
    fx = fx if fx is not None else (fa + 1 + fb) // 2
    A, B, X = g(fa), g(fb), g(fx)
    if A is None or B is None or X is None:
        return False
    d = lambda p, q: float(np.abs(p - q).mean())
    return d(A, B) < 0.5 * min(d(A, X), d(B, X))


def cmd_flashes(a):
    """Run the final-frames scan (no ledger write) and turn every FLASH-FRAME flag into a replace-frames range in an ops file; SHORT-SHOT flags are listed for a plan edit (trim / move-cut / drop-shot)."""
    job = job_dir(a.job); rel, full = resolve_file(job, a.file)
    fps = probe(full)["fps"]
    out = os.path.join(job, "work", "edit", "flashes.json"); os.makedirs(os.path.dirname(out), exist_ok=True)
    r = sh([PY, os.path.join(HERE, "check-final-frames.py"), full, "--no-record", "--no-repeat", "--json", out] + pick_gate(job, rel), capture_output=True, text=True)
    flags = (jload(out, {}) or {}).get("flags", [])
    ops = []
    for f in flags:
        fr = int(round(f["t"] * fps))
        if f["kind"] == "FLASH-FRAME":
            ops.append({"from": fr, "to": fr + int(f.get("frames", 1)) - 1, "with": "prev", "at": mmss(f["t"])})
            say(f"FLASH-FRAME at {mmss(f['t'])} (frame {fr}, {f.get('frames', 1)} frame(s)) -> replace-frames --from {fr} --to {fr + int(f.get('frames', 1)) - 1} --with prev")
        else:
            f0 = int(round(f["cuts"][0] * fps)); f1 = int(round(f["cuts"][1] * fps))
            same = picture_same(full, f0 - 1, f1, fps)
            if same:
                ops.append({"from": f0, "to": f1 - 1, "with": "prev", "at": mmss(f["t"])})
                say(f"SHORT-SHOT at {mmss(f['t'])} ({f['len_s']:.2f} s, frames {f0}..{f1 - 1}): the picture before and after it is the same, so it is a flash -> replace-frames --from {f0} --to {f1 - 1} --with prev")
            else:
                say(f"SHORT-SHOT at {mmss(f['t'])} (frame {f0}, {f['len_s']:.2f} s): a different picture on each side, not a frame fix; use `where` then trim / move-cut / drop-shot")
    if not flags:
        say("no flags: nothing to fix")
    if ops:
        p = os.path.join(job, "work", "edit", "flash-ops.json"); jdump(p, ops)
        say(f"ops file for one pass: {p}   ->   edit.py replace-frames {job} {rel} --ops {p} --dry-run")
    return 0


# ---------------------------------------------------------------- plan edits
def detect_indent(raw):
    m = re.search(r'\n( +)"', raw)
    return len(m.group(1)) if m else 1


def load_plan(cx):
    raw = open(cx.plan_path, encoding="utf-8").read()
    doc = json.loads(raw)
    indent = detect_indent(raw)
    scenes = doc["clips"][cx.clip]["scenes"] if cx.kind == "short" else doc["scenes"]
    return doc, scenes, indent


def find_scene(scenes, sid):
    base = sid[:-2] if sid.endswith(":b") else sid
    for i, s in enumerate(scenes):
        if s["id"] == base:
            return i, s, sid.endswith(":b")
    die(f"no scene '{sid}' in the plan (ids: " + ", ".join(s["id"] for s in scenes[:30]) + ")")


def backup_plan(cx, n):
    p = cx.plan_path
    b = p.replace(".json", f".before-edit-{n}.json")
    shutil.copy2(p, b)
    return b


def times_of(cx, ids):
    """{id: t0 in the file's clock} for the shots, read fresh from the plan on disk."""
    cx._scenes = None
    return {r["id"]: r["t0"] for r in cx.scenes() if r["id"] in ids}


def rebuild_file(job, cx, rel, args):
    """Render ONLY this file. Short: pro-short.py --clip; long: oneshot.py --only pro. ELEVEN_CONFIG is a missing file so no paid voice can ever run."""
    env = utf8_env(); env["ELEVEN_CONFIG"] = os.path.join(job, "work", "edit", "no-eleven-key.json")
    if cx.kind == "short":
        cmd = [PY, os.path.join(HERE, "heavy.py"), "--priority", "cpu", "--", PY, os.path.join(PRO, "pro-short.py"), job, "--clip", cx.clip, "--force-render", "--workers", str(args.workers)]
    else:
        cmd = [PY, os.path.join(HERE, "heavy.py"), "--priority", "cpu", "--", PY, os.path.join(HERE, "oneshot.py"), job, "--only", "pro"]
    if args.build_cmd:
        cmd = args.build_cmd.replace("{job}", job).replace("{clip}", cx.clip or "").split()
    t = time.time()
    say("  render: " + " ".join(os.path.basename(c) if os.path.exists(str(c)) else str(c) for c in cmd[3:] if c != "--"))
    log = os.path.join(job, "work", "edit", f"build-{int(t)}.log")
    started = None
    with open(log, "w", encoding="utf-8") as lf:
        pr = subprocess.Popen([str(c) for c in cmd], env=env, stdout=lf, stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW)
        while pr.poll() is None:
            time.sleep(2)
            if started is None:      # heavy.py prints only "[heavy] waiting for the cpu lock" until the lock is ours
                try:
                    txt = open(log, encoding="utf-8", errors="replace").read()
                    if any(ln.strip() and not ln.startswith("[heavy]") for ln in txt.splitlines()):
                        started = time.time()
                except OSError:
                    pass
    started = started or t
    waited = started - t
    work = time.time() - started
    say(f"  render {'done' if pr.returncode == 0 else 'FAILED (exit %d, see %s)' % (pr.returncode, log)}: {work:.0f} s of work" + (f" (+ {waited:.0f} s waiting for the PC lock held by another job)" if waited > 5 else ""))
    return pr.returncode, work, log


def plan_edit_cli(a, op_name, mutate):
    job = job_dir(a.job); rel, full = resolve_file(job, a.file)
    cx = Ctx(job, rel, full)
    doc, scenes, indent = load_plan(cx)
    ids_all = [r["id"] for r in cx.scenes()]
    before = {r["id"]: (r["t0"], r["t1"]) for r in cx.scenes()}
    summary = mutate(cx, doc, scenes)          # edits the loaded doc in place; returns (text, ids_to_report)
    desc, rep_ids = summary
    # new times with the edited plan (resolved from a temp copy)
    n = next_n(job, rel)
    tmp_plan = os.path.join(job, "work", "edit", "plan-after.json")
    os.makedirs(os.path.dirname(tmp_plan), exist_ok=True)
    jdump(tmp_plan, doc, indent)
    saved_path = cx.plan_path; cx.plan_path = tmp_plan; cx._scenes = None
    try:
        after = {r["id"]: (r["t0"], r["t1"]) for r in cx.scenes()}
    finally:
        cx.plan_path = saved_path; cx._scenes = None
    say(f"{op_name}: {desc}")
    ordered = sorted(after, key=lambda k: after[k][0])
    for i in list(rep_ids):      # the shot before a moved start changes length too
        if i in ordered and ordered.index(i) > 0 and ordered[ordered.index(i) - 1] not in rep_ids:
            rep_ids.append(ordered[ordered.index(i) - 1])
    rep_ids = sorted(set(rep_ids), key=lambda k: after.get(k, before.get(k, (0, 0)))[0])
    for i in rep_ids:
        b = before.get(i); f = after.get(i)
        say(f"  {i}: " + (f"{mmss(b[0])}-{mmss(b[1])}" if b else "-") + "  ->  " + (f"{mmss(f[0])}-{mmss(f[1])}" if f else "(gone)"))
    order = sorted((i for i in after), key=lambda k: after[k][0])
    for x, y in zip(order, order[1:]):
        if after[y][0] < after[x][0] + 0.04:
            die(f"the edit would put {y} at or before {x}")
    short = [(i, after[i][1] - after[i][0]) for i in rep_ids if i in after and after[i][1] - after[i][0] < 1.0]
    for i, d in short:
        say(f"  WARNING shot {i} would be only {d:.2f} s (no shot under 1.0 s)")
    # a strip of the CURRENT file around the first moved shot (the new picture cannot be shown before it is rendered)
    tc = (before.get(rep_ids[0]) or (0, 0))[0] if rep_ids else 0
    if tc:
        f0 = max(0, int(round((tc - 1.0) * cx.fps))); tile = 150 if cx.pr["height"] > cx.pr["width"] else 220
        step = max(1, int(round(cx.fps / 6)))
        strip = strip_png([(f"CURRENT {rel} around {mmss(tc)} (before the edit)", f0, step, extract_frames(full, f0, 14, cx.fps, tile, step=step))],
                          os.path.join(job, "work", "edit", f"{os.path.splitext(os.path.basename(rel))[0]}-edit{n}-before.png"), cx.fps, tile, cols=7)
        say(f"  current frames: {strip}")
    if a.dry_run or not a.apply:
        say("DRY RUN: the plan was not changed. Re-run with --apply.")
        return 0
    t_all = time.time()
    bak = backup_plan(cx, n)
    jdump(cx.plan_path, doc, indent)
    say(f"  plan written (backup {os.path.basename(bak)})")
    if a.no_build:
        say("EDIT: plan changed, render skipped (--no-build)")
        return 0
    return build_and_gate(a, job, cx, rel, full, op_name, desc, n, t_all, plan_edit=True, audio_changed=False, backups=[bak])


def build_and_gate(a, job, cx, rel, full, op_name, desc, n, t_all, plan_edit, audio_changed, backups):
    import gates_ledger as GL
    base = os.path.splitext(os.path.basename(rel))[0]
    backup = os.path.join(job, os.path.dirname(rel), f"{base}.before-edit-{n}.mp4")
    old_size, old_mt, old_key = GL.file_key(full)
    prev_audio, _ = audio_sha(full)
    shutil.copy2(full, backup)                      # a COPY: the builder overwrites the file in place
    ver = save_version_copy(job, rel, backup)
    code, secs, log = rebuild_file(job, cx, rel, a)
    if code:
        say("BUILD FAILED: the earlier file is still at " + rel + " (copy kept as " + os.path.basename(backup) + "); plan backups: " + ", ".join(os.path.basename(b) for b in backups))
        return 1
    new_size, new_mt, new_key = GL.file_key(full)
    if new_key == old_key:
        say("BUILD DID NOT CHANGE THE FILE (the builder judged it up to date?); not gated")
        return 1
    new_audio, _ = audio_sha(full)
    ok, res = run_gates(job, rel, clip_of(rel) or "long", audio_changed=audio_changed or new_audio != prev_audio, plan_edit=plan_edit, prev_key=old_key, prev_audio=prev_audio, new_audio=new_audio)
    entry = {"n": n, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": op_name, "args": desc, "file": rel, "method": "plan edit + render of this file only", "seconds": round(time.time() - t_all, 1),
             "render_s": round(secs, 1), "before_key": old_key, "after_key": new_key, "backup": os.path.relpath(backup, job).replace("\\", "/"), "version_copy": ver, "plan_backups": [os.path.basename(b) for b in backups],
             "gates": res, "size_before": old_size, "size_after": new_size}
    log_edit(job, entry)
    GL.record(job, rel, "edit", "PASS" if ok else "FAIL", f"edit {n}: {op_name} {desc}", extra={"edit_n": n})
    say(f"EDIT {n} {'OK' if ok else 'GATES FAILED'}: {rel} {op_name} {desc} | render {secs:.0f} s, total {time.time() - t_all:.0f} s | " + " ; ".join(res) + f" | backup {entry['backup']}")
    return 0 if ok else 1


def parse_word_spec(s):
    m = re.fullmatch(r"(.+?)(?:@(\d+))?(?:#(\d+))?", s.strip())
    return m.group(1), (int(m.group(2)) if m.group(2) else None), int(m.group(3) or 1)


def cmd_move_cut(a):
    def mutate(cx, doc, scenes):
        i, sc, is_b = find_scene(scenes, a.shot)
        w, b, n = parse_word_spec(a.to_word)
        T = cx.timing()
        cur = sc["plate_b_at"] if is_b else sc["at"]
        if b is None:
            b = cur.get("b") if isinstance(cur, dict) else None
        if b is None:
            die("give the block: --to-word 'Leongatha@12'")
        hits = [k for k, x in enumerate(T.by_block[b]) if norm(x[0]) == norm(w)] if b < len(T.by_block) else []
        if len(hits) < n:
            cand = [(bb, [x[0] for x in T.by_block[bb] if norm(x[0]) == norm(w)]) for bb in range(len(T.by_block)) if any(norm(x[0]) == norm(w) for x in T.by_block[bb])]
            die(f"'{w}' is not in block {b} {n} time(s); blocks that have it: {[c[0] for c in cand]}")
        new = {"b": b, "w": w, "off": round(-abs(a.lead), 3)}
        if len(hits) > 1:
            new["n"] = n
        keep = {k: v for k, v in cur.items() if k not in ("b", "w", "n", "off", "t", "gap", "edge")} if isinstance(cur, dict) else {}
        new.update(keep)
        if is_b:
            sc["plate_b_at"] = new
        else:
            if i == 0:
                die("the first scene always starts at 0")
            sc["at"] = new
        return f"{a.shot} now starts {abs(a.lead):g} s before the word '{w}' (block {b}" + (f", #{n}" if len(hits) > 1 else "") + ")", [a.shot]
    return plan_edit_cli(a, "move-cut", mutate)


def cmd_trim(a):
    def mutate(cx, doc, scenes):
        if not (a.head or a.tail):
            die("give --head N and/or --tail N (frames)")
        i, sc, is_b = find_scene(scenes, a.shot)
        sec = lambda n: n / cx.fps
        rep = [a.shot]; txt = []
        def shift(target, key, dt, what):
            at = dict(target[key]) if isinstance(target[key], dict) else {"b": 0, "t": "start"}
            at["off"] = round(float(at.get("off", 0.0)) + dt, 4)
            target[key] = at
        if a.head:
            if i == 0 and not is_b:
                die("the first shot starts at 0; trim its tail instead")
            shift(sc, "plate_b_at" if is_b else "at", sec(a.head), "head")
            txt.append(f"head {a.head} frame(s) later")
        if a.tail:
            if is_b:
                # the shot after plate_b is the next scene
                nxt = scenes[i + 1] if i + 1 < len(scenes) else None
            else:
                nxt = scenes[i + 1] if (i + 1 < len(scenes) and "plate_b_at" not in sc) else None
                if "plate_b_at" in sc and not is_b:
                    shift(sc, "plate_b_at", -sec(a.tail), "tail")
                    txt.append(f"tail {a.tail} frame(s) earlier (the second picture of the scene comes earlier)")
                    nxt = "done"
            if nxt == "done":
                pass
            elif nxt is None:
                die("this is the last shot: its tail is the end of the file; there is nothing after it to start earlier")
            else:
                shift(nxt, "at", -sec(a.tail), "tail"); rep.append(nxt["id"]); txt.append(f"tail {a.tail} frame(s) earlier ({nxt['id']} starts earlier)")
        return a.shot + ": " + ", ".join(txt), rep
    return plan_edit_cli(a, "trim", mutate)


def cmd_swap_shot(a):
    def mutate(cx, doc, scenes):
        i, sc, is_b = find_scene(scenes, a.shot)
        p = os.path.join(cx.job, a.with_)
        if not os.path.exists(p):
            die(f"{a.with_} is not in the job folder")
        key = "plate_b" if is_b else "plate"
        pl = dict(sc[key])
        ext = os.path.splitext(a.with_)[1].lower()
        if ext in (".jpg", ".jpeg", ".png", ".webp"):
            if "file" in pl and "img" not in pl:
                pl.pop("file"); pl.pop("start", None); pl.pop("speed", None); pl.pop("tape", None)
            pl["img"] = a.with_.replace("\\", "/"); pl["kind"] = pl["kind"] if pl.get("kind") in ("still", "parallax") else "still"
        elif ext in (".mp4", ".mov", ".webm"):
            pl.pop("img", None); pl["file"] = a.with_.replace("\\", "/"); pl["kind"] = "video"; pl.setdefault("start", 0.0)
        else:
            die("--with must be an image or a video")
        sc[key] = pl
        return f"{a.shot} plate -> {a.with_}", [a.shot]
    return plan_edit_cli(a, "swap-shot", mutate)


def cmd_drop_shot(a):
    def mutate(cx, doc, scenes):
        i, sc, is_b = find_scene(scenes, a.shot)
        if is_b:
            for k in ("plate_b", "plate_b_at", "plate_b_ov"):
                sc.pop(k, None)
            return f"{a.shot} (the second picture) dropped; the first picture of {sc['id']} stays up", [sc["id"]]
        if i == 0:
            die("the first scene cannot be dropped (it starts at 0)")
        rep = [scenes[i - 1]["id"]]
        scenes.pop(i)
        clipdoc = doc["clips"][cx.clip] if cx.kind == "short" else doc
        sfx = clipdoc.get("sfx") or []
        gone = [e for e in sfx if isinstance(e.get("at"), dict) and e["at"].get("scene") == a.shot]
        if gone:
            clipdoc["sfx"] = [e for e in sfx if e not in gone]
        return f"{a.shot} dropped; {scenes[i - 1]['id']} now runs on to the next shot" + (f" ({len(gone)} sound cue(s) tied to it removed)" if gone else ""), rep
    return plan_edit_cli(a, "drop-shot", mutate)


def cmd_retime_reveal(a):
    def mutate(cx, doc, scenes):
        if not a.to_words:
            die("--to-words is the only retime mode")
        i, sc, is_b = find_scene(scenes, a.card)
        T = cx.timing()
        p = sc.get("p") or {}
        lines = []
        for key in ("lines", "blocks"):
            for L in p.get(key, []) or []:
                if isinstance(L, dict) and "text" in L and isinstance(L.get("from"), dict):
                    lines.append(L)
        if not lines:
            die(f"scene {a.card} has no card lines with a 'from' anchor (p.lines / p.blocks)")
        changed = []
        pool = []
        b0 = lines[0]["from"]["b"]
        for bi in range(b0, len(T.by_block)):
            pool += [(bi, k, x) for k, x in enumerate(T.by_block[bi])]
        pos = 0
        for L in lines:
            toks = [norm(x) for x in re.split(r"\s+", L["text"].strip()) if norm(x)]
            if not toks:
                continue
            head = next((t for t in toks if len(t) > 2), toks[0])
            hit = next((q for q in range(pos, len(pool)) if norm(pool[q][2][0]) == head), None)
            if hit is None:
                continue
            bi, k, x = pool[hit]
            n_occ = sum(1 for kk, y in enumerate(T.by_block[bi]) if norm(y[0]) == norm(x[0]) and kk <= k)
            new = {"b": bi, "w": x[0], "off": L["from"].get("off", 0.0)}
            if n_occ > 1:
                new["n"] = n_occ
            if (new["b"], norm(new["w"]), new.get("n", 1)) != (L["from"].get("b"), norm(str(L["from"].get("w"))), L["from"].get("n", 1)):
                changed.append(f"'{L['text'][:30]}' {L['from'].get('w')} -> {x[0]}")
                L["from"] = {**{k2: v for k2, v in L["from"].items() if k2 not in ("b", "w", "n", "off")}, **new}
            pos = hit + 1
        if not changed:
            die("every line of the card already starts on its word; nothing to retime")
        return f"card {a.card}: " + "; ".join(changed), [a.card]
    return plan_edit_cli(a, "retime-reveal", mutate)


# ---------------------------------------------------------------- audio edits
def faceless_mod():
    spec = importlib.util.spec_from_file_location("faceless", os.path.join(HERE, "faceless.py"))
    m = importlib.util.module_from_spec(spec); sys.modules["faceless_edit"] = m; spec.loader.exec_module(m)
    return m


def short_take_path(fl, job, clip, bi, text_override=None):
    """(path, said) of the voice take that faceless.py would use for block bi of this Short (the in-use re-voice attempt included), without voicing anything."""
    fm, sections = fl.parse_script(os.path.join(job, "script.md"))
    blocks = fl.short_blocks(sections, clip)
    pj = jload(os.path.join(job, "pronounce.json"), {})
    sh_ = pj.get("shorts", {}); ov = pj.get("shorts_blocks", {}).get(clip, {})
    if sh_ or ov:
        for k, b in enumerate(blocks):
            b["pron"] = {**sh_, **ov.get(str(k), {})}
    narr = fl.narrator(jload(os.path.join(job, "job.json"), {}).get("narrator") or "adrian")
    blk = blocks[bi]
    if text_override is not None:
        blk["text"] = text_override
    t = blk["text"]
    for a_, b_ in (blk.get("pron") or {}).items():
        t = re.sub(r"\b" + re.escape(a_), b_, t)
    said = fl.say_text(t, narr.get("engine", "elevenlabs"))
    vdir = os.path.join(job, "voice")
    rv = fl.load_revoice(vdir)
    rk = fl.revoice_key(said)
    use = rk in rv and not rv[rk].get("orig")
    n, sd = (rv[rk]["n"], rv[rk]["seed"]) if use else (0, None)
    vi = f"{bi:03d}"
    return fl._take_path(vdir, clip + "-", vi, narr["id"], said, n, sd), said, blk, narr, blocks


def transcribe_words(wav, out_json, model="medium.en"):
    PL = pro_look()
    if not os.path.exists(out_json):
        r = sh([PY, PL.TRANSCRIBE, wav, "--output", out_json, "--model", model, "--language", "en", "--device", "cpu"], capture_output=True, text=True)
        if r.returncode or not os.path.exists(out_json):
            die("Whisper failed on the take: " + (r.stderr or r.stdout)[-400:])
    return [w for w in jload(out_json, {}).get("words", []) if w.get("type", "word") == "word"]


def align_words(script_words, heard):
    """Script word index -> (start, end) from the heard words (difflib on normalised tokens); None where not matched."""
    import difflib
    A = [norm(w) for w in script_words]; B = [norm(h["text"]) for h in heard]
    times = [None] * len(A)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, A, B, autojunk=False).get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                times[i1 + k] = (heard[j1 + k]["start"], heard[j1 + k]["end"])
    return times


def read_pcm(path, sr=48000):
    import numpy as np
    raw = sh(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"], capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def write_audio(x, out, sr=48000):
    import numpy as np
    pcm = np.clip(x, -1, 1).astype(np.float32).tobytes()
    ext = os.path.splitext(out)[1].lower()
    codec = ["-c:a", "libmp3lame", "-b:a", "320k"] if ext == ".mp3" else ["-c:a", "pcm_s16le"]
    r = sh(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-"] + codec + [out], input=pcm, capture_output=True)
    if r.returncode:
        die("writing the audio failed: " + r.stderr.decode()[-300:])


def join_with_gap(x, a_end, b_start, gap, sr=48000):
    """x[:a_end] + a `gap`-second pause + x[b_start:], the pause made of the take's own near-silent samples on both sides (a 10 ms crossfade at each seam), no new sound."""
    import numpy as np
    pre = x[:a_end]; post = x[b_start:]
    g = int(gap * sr)
    # the pause: the tail of whatever followed word A (up to half the gap) + the lead-in of what leads into word B
    half = g // 2
    avail_a = max(0, min(half, b_start - a_end)); avail_b = max(0, min(g - half, b_start - a_end))
    tail_a = x[a_end:a_end + avail_a]
    lead_b = x[b_start - avail_b:b_start] if avail_b else x[:0]
    floor = 10 ** (-72 / 20)
    mid = np.zeros(max(0, g - len(tail_a) - len(lead_b)), dtype=np.float32) + floor * 0
    cf = int(0.010 * sr)
    seg = np.concatenate([tail_a, mid, lead_b]) if (len(tail_a) + len(mid) + len(lead_b)) else np.zeros(0, np.float32)
    def xfade(left, right):
        n = min(cf, len(left), len(right))
        if n <= 1:
            return np.concatenate([left, right])
        w = np.linspace(0, 1, n, dtype=np.float32)
        return np.concatenate([left[:-n], left[-n:] * (1 - w) + right[:n] * w, right[n:]])
    return xfade(xfade(pre, seg) if len(seg) else pre, post)


def gap_limits(job, clip):
    """(lo, hi, label): Shorts 0.25-0.40 s (never over 0.45); long about 0.5 s (0.3-1.0)."""
    return (0.25, 0.40, "Short 0.25-0.40 s") if clip else (0.30, 1.0, "long 0.3-1.0 s")


def fix_plan_for_cut(clipdoc, bi, words, w1, w2):
    """After words w1..w2 (0-based) are cut from block bi: re-number every kept anchor of that block (occurrence n shifts), drop the scenes whose own start word was cut, drop a cut second picture
    (plate_b_at) and a cut sound cue. Anything else anchored inside the cut (a card line, a caption anchor) is returned as unresolved. -> (changes, unresolved)"""
    span = set(range(w1, w2 + 1)); size = w2 - w1 + 1
    nw = [norm(x) for x in words]
    changes, unresolved = [], []

    def retarget(a):
        w = a["w"]
        if isinstance(w, int):
            if w in span:
                return "drop", None
            new = dict(a); new["w"] = w - size if w > w2 else w
            return "keep", new
        n = a.get("n", 1)
        hits = [k for k, x in enumerate(nw) if x == norm(w)]
        if len(hits) < n:
            return "keep", a
        idx = hits[n - 1]
        if idx in span:
            return "drop", None
        n2 = [k for k in hits if k not in span].index(idx) + 1
        new = dict(a)
        if n2 > 1:
            new["n"] = n2
        else:
            new.pop("n", None)
        return "keep", new

    def is_anchor(a):
        return isinstance(a, dict) and a.get("b") == bi and "w" in a and not isinstance(a.get("w"), dict)

    scenes = clipdoc.get("scenes", [])
    keep = []
    for sc in scenes:
        a = sc.get("at")
        if is_anchor(a):
            act, new = retarget(a)
            if act == "drop":
                changes.append(f"scene '{sc['id']}' dropped (it started on a word that was cut)")
                continue
            sc["at"] = new
        for key in ("plate_b_at", "kat"):
            a = sc.get(key)
            if is_anchor(a):
                act, new = retarget(a)
                if act == "drop":
                    if key == "plate_b_at":
                        for k in ("plate_b", "plate_b_at", "plate_b_ov"):
                            sc.pop(k, None)
                        changes.append(f"scene '{sc['id']}': its second picture dropped (it started on a word that was cut)")
                    else:
                        unresolved.append(f"scene '{sc['id']}' {key} points at a cut word")
                else:
                    sc[key] = new
        def walk(o, path):
            if isinstance(o, dict):
                if is_anchor(o) and path not in ("at", "plate_b_at", "kat"):
                    act, new = retarget(o)
                    if act == "drop":
                        unresolved.append(f"scene '{sc['id']}' {path}: anchored on a cut word '{o.get('w')}'")
                    else:
                        o.clear(); o.update(new)
                    return
                for k, v in list(o.items()):
                    if path == "" and k in ("at", "plate_b_at", "kat"):
                        continue
                    walk(v, k if path == "" else path + "." + k)
            elif isinstance(o, list):
                for i, v in enumerate(o):
                    walk(v, f"{path}[{i}]")
        walk(sc, "")
        keep.append(sc)
    clipdoc["scenes"] = keep
    sfx = []
    for e in clipdoc.get("sfx", []) or []:
        a = e.get("at")
        if is_anchor(a):
            act, new = retarget(a)
            if act == "drop":
                changes.append(f"sound cue '{e.get('name')}' dropped (its word was cut)"); continue
            e["at"] = new
        sfx.append(e)
    if "sfx" in clipdoc:
        clipdoc["sfx"] = sfx
    return changes, unresolved


def cmd_cut_words(a):
    job = job_dir(a.job); rel, full = resolve_file(job, a.file)
    clip = clip_of(rel)
    if not clip:
        die("cut-words is wired for Shorts (out/pro-short-N.mp4). For the long video it edits the take and the script the same way; run it with the file of a Short, or ask Chip to extend it")
    fl = faceless_mod()
    vdir = os.path.join(job, "voice")
    bi = a.block
    old_path, old_said, blk, narr, blocks = short_take_path(fl, job, clip, bi)
    if not os.path.exists(old_path):
        die(f"the take for block {bi} is not on disk: {old_path}")
    words = fl.strip_tags(blk["text"]).split()
    def widx(spec):
        if spec.isdigit():
            return int(spec) - 1
        w, _, n = parse_word_spec(spec)
        hits = [k for k, x in enumerate(words) if norm(x) == norm(w)]
        if len(hits) < n:
            die(f"'{w}' is not in block {bi} {n} time(s) (words: {' '.join(words)})")
        return hits[n - 1]
    w1, w2 = widx(a.from_word), widx(a.to_word)
    if not (0 <= w1 <= w2 < len(words)):
        die(f"word range {w1 + 1}..{w2 + 1} is outside the block's {len(words)} words")
    cut_txt = " ".join(words[w1:w2 + 1])
    new_words = words[:w1] + words[w2 + 1:]
    if not new_words:
        die("that would remove the whole block; drop the block from the script instead")
    # the new script text: remove the span from the raw text (words + their punctuation), keep the rest as written
    raw = blk["text"]
    pat = r"\s+".join(re.escape(x) for x in words[w1:w2 + 1])
    m = re.search(pat + r"\s*", raw)
    if not m:
        die("could not find those words in the script text to remove them (they may carry tags between them)")
    new_text = (raw[:m.start()] + raw[m.end():]).strip()
    new_text = re.sub(r"\s{2,}", " ", new_text)
    if w1 > 0 and not re.search(r"[.!?\"'”)]$", raw[:m.start()].rstrip()):
        die("the word before the cut does not end a sentence; cut whole sentences (the join would not read right)")
    new_path, new_said, _, _, _ = short_take_path(fl, job, clip, bi, text_override=new_text)
    say(f"cut-words: Short {clip} block {bi}: remove words {w1 + 1}..{w2 + 1}: \"{cut_txt}\"")
    say(f"  block now reads: \"{new_text}\"")
    lo, hi, lab = gap_limits(job, clip)
    # take word times (Whisper on the raw take, local, free)
    t0 = time.time()
    work = os.path.join(job, "work", "edit", "cut"); os.makedirs(work, exist_ok=True)
    wav = os.path.join(work, f"{clip}-b{bi}-raw.wav")
    sh(["ffmpeg", "-v", "error", "-y", "-i", old_path, "-ac", "1", "-ar", "16000", wav])
    heard = transcribe_words(wav, os.path.join(work, f"{clip}-b{bi}-words.json"))
    times = align_words(words, heard)
    miss = [k for k in (w1 - 1, w1, w2, w2 + 1) if 0 <= k < len(words) and times[k] is None]
    if miss:
        die(f"Whisper did not hear the words at the cut boundary clearly ({[words[k] for k in miss]}); cannot place the cut safely")
    x = read_pcm(old_path); sr = 48000
    a_end = int(times[w1 - 1][1] * sr) if w1 > 0 else 0
    b_start = int(times[w2 + 1][0] * sr) if w2 + 1 < len(words) else len(x)
    if w1 == 0:         # the cut starts at the first word: drop the lead-in up to the next word's onset (the build trims a little lead anyway)
        out = x[max(0, b_start - int(0.06 * sr)):]
        gap = 0.0
    elif w2 + 1 >= len(words):   # the cut runs to the end of the take
        out = x[: a_end + int(0.12 * sr)]
        gap = 0.0
    else:
        nat_before = (int(times[w1][0] * sr) - a_end) / sr
        nat_after = (b_start - int(times[w2][1] * sr)) / sr
        gap = min(hi, max(lo, max(nat_before, nat_after)))
        out = join_with_gap(x, a_end, b_start, gap, sr)
    say(f"  cut at {a_end / sr:.2f} s .. {b_start / sr:.2f} s of the take; join gap {gap:.2f} s (rule: {lab}); take {len(x) / sr:.2f} s -> {len(out) / sr:.2f} s  [{time.time() - t0:.0f} s incl. Whisper]")
    if gap > 0.45 and clip:
        die("the sentence gap would be over 0.45 s on a Short")
    prev = os.path.join(work, f"{clip}-b{bi}-after.wav")
    write_audio(out, prev)
    say(f"  listen: {prev}")
    # word check of the NEW take against the NEW script text (every take is word-checked, Ty 13 Nov) and the longest pause in it
    w16 = os.path.join(work, f"{clip}-b{bi}-after16.wav")
    sh(["ffmpeg", "-v", "error", "-y", "-i", prev, "-ac", "1", "-ar", "16000", w16])
    heard2 = transcribe_words(w16, os.path.join(work, f"{clip}-b{bi}-after-words.json"))
    import difflib
    A_ = [norm(x) for x in new_words if norm(x)]; B_ = [norm(h["text"]) for h in heard2 if norm(h["text"])]
    ratio = difflib.SequenceMatcher(None, A_, B_, autojunk=False).ratio()
    say(f"  word check of the new take: {ratio * 100:.0f}% of the words match the new script" + ("" if ratio >= 0.93 else "  <-- TOO LOW"))
    if ratio < 0.93:
        die("the cut take does not read as the new script text; nothing was changed (open the 'listen' file)")
    gaps2 = [heard2[k + 1]["start"] - heard2[k]["end"] for k in range(len(heard2) - 1)]
    if gaps2:
        say(f"  longest pause inside the new take: {max(gaps2):.2f} s")
    n = next_n(job, rel)
    if a.dry_run or not a.apply:
        say("DRY RUN: the script and the voice folder were not touched. Re-run with --apply (it writes the new take under the new text's name, rebuilds this Short, renders it, gates it).")
        return 0
    t_all = time.time()
    script_path = os.path.join(job, "script.md")
    bak = os.path.join(job, f"script.before-edit-{n}.md")
    shutil.copy2(script_path, bak)
    txt = open(script_path, encoding="utf-8").read()
    # replace the block's raw text inside the Short's section only
    sec = re.search(r"^## Short\s*%s\b.*?$(.*?)(?=^## |\Z)" % re.escape(clip.split("-")[-1]), txt, re.S | re.M | re.I)
    seg = txt[sec.start(1):sec.end(1)]
    hits = [m_.start() for m_ in re.finditer(re.escape(raw[:60]), seg)]
    # the block text is the joined lines of a paragraph: find the paragraph that holds the first words and rewrite its text lines
    paras = re.split(r"(\n\s*\n)", seg)
    done = False
    for pi, para in enumerate(paras):
        flat = " ".join(l.strip() for l in para.splitlines() if l.strip() and not re.fullmatch(r"\[[^\[\]]*\]", l.strip()))
        flat = re.sub(r"\[VERIFY:[^\]]*\]", "", flat).strip()
        if flat == raw.strip() or flat.replace("  ", " ") == raw.strip():
            cue_lines = [l for l in para.splitlines() if re.fullmatch(r"\s*\[[^\[\]]*\]\s*", l)]
            paras[pi] = "\n".join(cue_lines + [new_text]) if cue_lines else new_text
            if para.startswith("\n"):
                paras[pi] = "\n" + paras[pi]
            done = True
            break
    if not done:
        die("could not find the block's paragraph in script.md to rewrite (nothing was changed)")
    txt = txt[:sec.start(1)] + "".join(paras) + txt[sec.end(1):]
    open(script_path, "w", encoding="utf-8").write(txt)
    ptxt, pk = short_take_path(fl, job, clip, bi)[:2]
    if ptxt != new_path:
        shutil.copy2(bak, script_path)
        die("internal check failed: the take path after the script edit differs from the planned one (script restored)")
    # the new take: encode under the name faceless.py will look for (no paid call: it only voices what is missing)
    write_audio(out, new_path)
    say(f"  new take written: {os.path.basename(new_path)} (old take kept: {os.path.basename(old_path)}); script backup {os.path.basename(bak)}")
    # the plan: anchors of this block keep pointing at the same words; scenes that started on a cut word go
    pp = os.path.join(job, "pro-shorts-plan.json")
    plan_bak = None
    if os.path.exists(pp):
        doc = jload(pp, {})
        if clip in doc.get("clips", {}):
            changes, unresolved = fix_plan_for_cut(doc["clips"][clip], bi, words, w1, w2)
            if unresolved:
                say("  plan anchors the tool cannot move (fix them with move-cut, then render): " + "; ".join(unresolved))
            if changes or True:
                plan_bak = os.path.join(job, f"pro-shorts-plan.before-edit-{n}.json")
                shutil.copy2(pp, plan_bak)
                raw_plan = open(pp, encoding="utf-8").read()
                jdump(pp, doc, detect_indent(raw_plan))
                for c in changes:
                    say("  plan: " + c)
    env = utf8_env(); env["ELEVEN_CONFIG"] = os.path.join(job, "work", "edit", "no-eleven-key.json")
    narrator = jload(os.path.join(job, "job.json"), {}).get("narrator") or "adrian"
    steps = [("rebuild the Short's voice + picture (cached takes only)", [PY, os.path.join(HERE, "faceless.py"), job, "--vertical", clip, "--narrator", narrator]),
             ("music", [PY, os.path.join(HERE, "short-music.py"), job, clip])]
    base = os.path.splitext(os.path.basename(rel))[0]
    backup = os.path.join(job, os.path.dirname(rel), f"{base}.before-edit-{n}.mp4")
    import gates_ledger as GL
    old_size, old_mt, old_key = GL.file_key(full)
    shutil.copy2(full, backup); save_version_copy(job, rel, backup)
    for lab_, cmd in steps:
        t = time.time()
        r = subprocess.run([str(c) for c in [PY, os.path.join(HERE, "heavy.py"), "--priority", "auto", "--"] + cmd], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW)
        say(f"  {lab_}: {'done' if r.returncode == 0 else 'FAILED'} in {time.time() - t:.0f} s")
        if r.returncode:
            say(r.stdout[-1500:] + r.stderr[-800:])
            say(f"STOPPED: the script is already edited (backup {os.path.basename(bak)}), the old take is untouched. Restore with: copy {bak} {script_path}")
            return 1
    cx = Ctx(job, rel, full)
    # the Short's plan anchors must still be valid for the new text
    r = sh([PY, os.path.join(PRO, "pro-short.py"), job, "--clip", clip, "--check"], capture_output=True, text=True)
    if r.returncode:
        say("PLAN ANCHORS BROKEN by the cut (words the plan points at are gone):\n" + (r.stdout + r.stderr)[-800:])
        say(f"The Short's voice is rebuilt but the picture was not re-rendered. Fix pro-shorts-plan.json (edit.py move-cut) then run: pro-short.py {job} --clip {clip} --force-render")
        return 1
    code, secs, log = rebuild_file(job, cx, rel, a)
    if code:
        say("BUILD FAILED: " + log); return 1
    new_audio, _ = audio_sha(full); prev_audio, _ = audio_sha(backup)
    ok, res = run_gates(job, rel, clip, audio_changed=True, plan_edit=False, prev_key=old_key, prev_audio=prev_audio, new_audio=new_audio)
    gsize, gmt, gkey = GL.file_key(full)
    entry = {"n": n, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": "cut-words", "args": f"block {bi} words {w1 + 1}..{w2 + 1} \"{cut_txt}\"", "file": rel, "method": "existing take cut at word boundaries, no new voice", "seconds": round(time.time() - t_all, 1),
             "before_key": old_key, "after_key": gkey, "backup": os.path.relpath(backup, job).replace("\\", "/"), "script_backup": os.path.basename(bak), "plan_backup": os.path.basename(plan_bak) if plan_bak else None, "new_take": os.path.basename(new_path), "gates": res}
    log_edit(job, entry)
    GL.record(job, rel, "edit", "PASS" if ok else "FAIL", f"edit {n}: cut-words block {bi} \"{cut_txt}\"", extra={"edit_n": n})
    say(f"EDIT {n} {'OK' if ok else 'GATES FAILED'}: {rel} cut-words block {bi} \"{cut_txt}\" | no new voice (0 credits) | total {time.time() - t_all:.0f} s | " + " ; ".join(res))
    return 0 if ok else 1


def close_gap_long(a, job, rel, full):
    """close-gap on the LONG narration (Ace 17 Nov 2026, Ty: "DB cooper is laggy need it fixed").
    Shorts rebuild the clip; the long keeps its timing. The quiet run at T (narration clock; a pro-long time is mapped back) is found in
    the narration, placed in the take that is actually used (the delivered .dl.wav, or the .tight.wav of an undelivered block) by
    cross-correlation, shrunk to --max, and the same time is added back at the END of that take with the take's own room tone (never
    digital silence). The block keeps its length, so every later word, picture anchor and chapter keeps its time; only the words between
    the pause and the end of the take move earlier. Then the voice-only narration is rebuilt from cached takes (no paid voice) and checked:
    same total length, same block starts. The picture is not rendered here (oneshot --from assemble carries it into the long)."""
    import numpy as np
    name = "video-ours"
    tlp = os.path.join(job, "out", name + ".timeline.json")
    narr_p = os.path.join(job, "out", "shots-" + name, "narration.wav")
    if not (os.path.exists(tlp) and os.path.exists(narr_p)):
        die("close-gap (long): needs out/" + name + ".timeline.json and out/shots-" + name + "/narration.wav")
    tl = jload(tlp, {})
    sr = 48000
    v = str(a.at)
    parts = v.split(":")
    try:
        t = float(parts[0]) * 60 + float(parts[1]) if len(parts) == 2 else float(v)
    except ValueError:
        die("close-gap (long): give --at as m:ss.ss or seconds")
    if os.path.basename(rel) != name + ".mp4":
        try:
            cx = Ctx(job, rel, full)
            tn = cx.narr_of_final(t)
            if tn is not None:
                t = tn
        except Exception as e:
            die("close-gap (long): could not map " + v + " in " + rel + " to the narration (" + str(e) + "); give the time in out/" + name + ".mp4")
    blocks = tl.get("blocks", [])
    bi = next((i for i, b in enumerate(blocks) if b["start"] - 0.05 <= t < b["start"] + b["dur"] + 0.05), None)
    if bi is None:
        die("close-gap (long): no narration block at " + mmss(t))
    narr = read_pcm(narr_p, sr)

    def db10(x):
        f = int(0.010 * sr)
        n = len(x) // f
        return 20 * np.log10(np.sqrt(np.mean(x[: n * f].reshape(n, f) ** 2, axis=1) + 1e-12)), f

    def floor_of(x):
        d, _ = db10(x)
        sp = d[d > -50]
        return min(-35.0, max(-55.0, (float(np.median(sp)) if len(sp) else -20.0) - 30.0))

    def runs(x, i0, i1, thr):
        i0 = max(0, i0)
        d, f = db10(x[i0:i1])
        out, st = [], None
        for k, val in enumerate(d):
            if val < thr and st is None:
                st = k
            elif val >= thr and st is not None:
                out.append((i0 + st * f, i0 + k * f))
                st = None
        if st is not None:
            out.append((i0 + st * f, i0 + len(d) * f))
        return out

    mn = getattr(a, "min", 0.10) or 0.10
    cand = [r for r in runs(narr, int((t - 0.35) * sr), int((t + 0.45) * sr), floor_of(narr)) if (r[1] - r[0]) / sr >= mn]
    if not cand:
        die("close-gap (long): no quiet run of %.2f s or more in the narration near %s; nothing to close" % (mn, mmss(t)))
    n0, n1 = min(cand, key=lambda r: abs((r[0] + r[1]) / 2 / sr - t))
    dl = {int(i["unit"]): i["audio"] for i in jload(os.path.join(job, "voice", "delivered-" + name + ".json"), {}).get("items", [])}
    if bi in dl:
        take = dl[bi]
    else:
        want = blocks[bi]["dur"]
        best = None
        for pth in glob.glob(os.path.join(job, "voice", "%03d-*.tight.wav" % bi)):
            if ".before-" in pth:
                continue
            dd = abs(len(read_pcm(pth, sr)) / sr - want)
            if best is None or dd < best[0]:
                best = (dd, pth)
        if not best or best[0] > 0.1:
            die("close-gap (long): could not tell which take block %d uses" % bi)
        take = best[1]
    x = read_pcm(take, sr)
    snip = narr[max(0, n0 - int(0.6 * sr)): n0]
    d3 = 3
    s_ = snip[::d3].astype(np.float64)
    y_ = x[::d3].astype(np.float64)
    nfft = 1 << int(np.ceil(np.log2(len(y_) + len(s_))))
    c = np.fft.irfft(np.fft.rfft(y_, nfft) * np.conj(np.fft.rfft(s_, nfft)), nfft)[: len(y_) - len(s_) + 1]
    e = np.sqrt(np.convolve(y_ ** 2, np.ones(len(s_)), "valid")) * np.sqrt(np.sum(s_ ** 2)) + 1e-9
    sc = c / e
    k = int(np.argmax(sc))
    score = float(sc[k])
    if score < 0.8:
        die("close-gap (long): could not place the spot in %s (match %.2f); the pause may be the build's own join" % (os.path.basename(take), score))
    a0 = k * d3 + len(snip)
    tr = [r for r in runs(x, a0 - int(0.05 * sr), a0 + int(0.6 * sr), floor_of(x)) if (r[1] - r[0]) / sr >= mn]
    if not tr:
        die("close-gap (long): the take has no quiet run at that spot (the pause is the build's own join, not inside the take)")
    r0, r1 = min(tr, key=lambda r: abs(r[0] - a0))
    gap = float(a.max)
    nat = (r1 - r0) / sr
    if nat <= gap + 0.01:
        die("close-gap (long): the pause in the take is only %.2f s" % nat)
    y = join_with_gap(x, r0, r1, gap, sr)
    removed = len(x) - len(y)
    f60 = int(0.060 * sr)
    best_i, best_v = 0, 1e9
    for i in range(0, len(x) - f60, int(0.010 * sr)):
        val = float(np.sqrt(np.mean(x[i:i + f60] ** 2)))
        if 1e-6 < val < best_v:
            best_v, best_i = val, i
    tone = x[best_i:best_i + f60].copy()
    cf = int(0.010 * sr)
    ramp = np.linspace(0, 1, cf, dtype=np.float32)
    pad = tone.copy()
    while len(pad) < removed + cf:
        pad[-cf:] = pad[-cf:] * (1 - ramp) + tone[:cf] * ramp
        pad = np.concatenate([pad, tone[cf:]])
    y = np.concatenate([y, pad[:removed]]).astype(np.float32)
    say("close-gap (long): block %d at %s: pause %.2f s -> %g s in %s (match %.2f); %.2f s of the take's own room tone added at its end, so the block keeps its length"
        % (bi, mmss(t), nat, gap, os.path.basename(take), score, removed / sr))
    work = os.path.join(job, "work", "edit", "cut")
    os.makedirs(work, exist_ok=True)
    prev = os.path.join(work, "long-b%d-gap-after.wav" % bi)
    write_audio(y, prev)
    say("  listen: " + prev)
    if a.dry_run or not a.apply:
        say("DRY RUN: nothing changed. Re-run with --apply.")
        return 0
    k_ = 1
    while os.path.exists(take[:-4] + ".before-gap-%d.wav" % k_):
        k_ += 1
    bak = take[:-4] + ".before-gap-%d.wav" % k_
    shutil.copy2(take, bak)
    write_audio(y, take)
    if getattr(a, "no_rebuild", False):
        say("EDIT OK (take only, --no-rebuild): block %d; rebuild the narration before checking" % bi)
        return 0
    starts_before = [round(b["start"], 3) for b in blocks]
    len_before = len(narr) / sr
    env = dict(os.environ)
    env["ELEVEN_CONFIG"] = os.path.join(job, "work", "edit", "no-eleven-key.json")
    narrator = jload(os.path.join(job, "job.json"), {}).get("narrator") or "adrian"
    cmd = [PY, os.path.join(HERE, "heavy.py"), "auto", "--", PY, os.path.join(HERE, "faceless.py"), job, "--narrator", narrator, "--name", name, "--voice-only"]
    r = subprocess.run([str(c_) for c_ in cmd], env=env, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
    if r.returncode:
        shutil.copy2(bak, take)
        say((r.stdout or "")[-1500:] + (r.stderr or "")[-600:])
        say("STOPPED: the voice-only rebuild failed; the take was restored")
        return 1
    tl2 = jload(tlp, {})
    narr2 = read_pcm(narr_p, sr)
    starts_after = [round(b["start"], 3) for b in tl2.get("blocks", [])]
    moved = [i for i, (p_, q_) in enumerate(zip(starts_before, starts_after)) if abs(p_ - q_) > 0.02]
    say("  narration %.2f s -> %.2f s; block starts moved: %s" % (len_before, len(narr2) / sr, moved or "none"))
    log_edit(job, {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": "close-gap-long", "args": "block %d %.2f->%g s at %s" % (bi, nat, gap, mmss(t)),
                   "file": "out/" + name + ".mp4", "take": os.path.basename(take), "take_backup": os.path.basename(bak), "starts_moved": moved})
    say("EDIT OK: out/%s.mp4 close-gap block %d | no new voice | carry it into the long with `oneshot.py JOB --from assemble` (block lengths unchanged)" % (name, bi))
    return 0


def cmd_close_gap(a):
    job = job_dir(a.job); rel, full = resolve_file(job, a.file)
    clip = clip_of(rel)
    if not clip:
        return close_gap_long(a, job, rel, full)
    cx = Ctx(job, rel, full)
    t, fr = parse_t(a.at, cx.fps, cx)
    ws = cx.words()
    pair = next(((x, y) for x, y in zip(ws, ws[1:]) if x["b"] == y["b"] and x["t1"] - 0.15 <= t <= y["t0"] + 0.15 and y["t0"] - x["t1"] > a.max), None)
    if not pair:
        die(f"no gap longer than {a.max:g} s between two words of one block near {mmss(t)}; use `where` to see the words around it")
    x, y = pair
    bi = x["b"]
    say(f"close-gap: Short {clip} block {bi}: gap of {y['t0'] - x['t1']:.2f} s between '{x['w']}' and '{y['w']}' at {mmss(x['t1'])}; shrink to {a.max:g} s")
    fl = faceless_mod()
    take, said, blk, narr, blocks = short_take_path(fl, job, clip, bi)
    cap_tag = ".short-turn" if re.search(r"\[turn\]", blk.get("text", ""), re.I) else ".short"
    tight = take.rsplit(".", 1)[0] + cap_tag + ".tight.wav"
    if not os.path.exists(tight):
        die(f"the tightened take is not on disk ({tight}); it is made by faceless.py")
    words = fl.strip_tags(blk["text"]).split()
    work = os.path.join(job, "work", "edit", "cut"); os.makedirs(work, exist_ok=True)
    wav = os.path.join(work, f"{clip}-b{bi}-tight16.wav")
    sh(["ffmpeg", "-v", "error", "-y", "-i", tight, "-ac", "1", "-ar", "16000", wav])
    heard = transcribe_words(wav, os.path.join(work, f"{clip}-b{bi}-tight-words.json"))
    times = align_words(words, heard)
    k = y["i"]
    if k == 0 or times[k] is None or times[k - 1] is None:
        die("Whisper did not place those two words in the take; cannot cut the gap safely")
    sr = 48000
    xs = read_pcm(tight)
    a_end = int(times[k - 1][1] * sr); b_start = int(times[k][0] * sr)
    nat = (b_start - a_end) / sr
    if nat <= a.max + 0.01:
        die(f"in the take the gap is only {nat:.2f} s (the rest of the {y['t0'] - x['t1']:.2f} s is the build's own join); nothing to close inside the take")
    out = join_with_gap(xs, a_end, b_start, a.max, sr)
    say(f"  gap in the take {nat:.2f} s -> {a.max:g} s; take {len(xs) / sr:.2f} s -> {len(out) / sr:.2f} s")
    prev = os.path.join(work, f"{clip}-b{bi}-gap-after.wav"); write_audio(out, prev); say(f"  listen: {prev}")
    n = next_n(job, rel)
    if a.dry_run or not a.apply:
        say("DRY RUN: nothing changed. Re-run with --apply.")
        return 0
    t_all = time.time()
    bak = tight.replace(".wav", f".before-edit-{n}.wav"); shutil.copy2(tight, bak)
    write_audio(out, tight)
    # same steps as cut-words from here: rebuild the Short, render, gate
    env = utf8_env(); env["ELEVEN_CONFIG"] = os.path.join(job, "work", "edit", "no-eleven-key.json")
    narrator = jload(os.path.join(job, "job.json"), {}).get("narrator") or "adrian"
    import gates_ledger as GL
    base = os.path.splitext(os.path.basename(rel))[0]
    backup = os.path.join(job, os.path.dirname(rel), f"{base}.before-edit-{n}.mp4")
    old_size, old_mt, old_key = GL.file_key(full)
    shutil.copy2(full, backup); save_version_copy(job, rel, backup)
    for lab_, cmd in [("rebuild the Short (cached takes only)", [PY, os.path.join(HERE, "faceless.py"), job, "--vertical", clip, "--narrator", narrator]),
                      ("music", [PY, os.path.join(HERE, "short-music.py"), job, clip])]:
        t0 = time.time()
        r = subprocess.run([str(c) for c in [PY, os.path.join(HERE, "heavy.py"), "--priority", "auto", "--"] + cmd], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW)
        say(f"  {lab_}: {'done' if r.returncode == 0 else 'FAILED'} in {time.time() - t0:.0f} s")
        if r.returncode:
            shutil.copy2(bak, tight); say(r.stdout[-1500:] + r.stderr[-600:]); say("STOPPED; the tightened take was restored"); return 1
    code, secs, log = rebuild_file(job, cx, rel, a)
    if code:
        say("BUILD FAILED: " + log); return 1
    new_audio, _ = audio_sha(full); prev_audio, _ = audio_sha(backup)
    ok, res = run_gates(job, rel, clip, audio_changed=True, plan_edit=False, prev_key=old_key, prev_audio=prev_audio, new_audio=new_audio)
    gsize, gmt, gkey = GL.file_key(full)
    log_edit(job, {"n": n, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "op": "close-gap", "args": f"block {bi} between '{x['w']}' and '{y['w']}' to {a.max:g} s", "file": rel, "seconds": round(time.time() - t_all, 1),
                   "before_key": old_key, "after_key": gkey, "backup": os.path.relpath(backup, job).replace("\\", "/"), "take_backup": os.path.basename(bak), "gates": res})
    GL.record(job, rel, "edit", "PASS" if ok else "FAIL", f"edit {n}: close-gap block {bi}", extra={"edit_n": n})
    say(f"EDIT {n} {'OK' if ok else 'GATES FAILED'}: {rel} close-gap block {bi} ('{x['w']}' | '{y['w']}') | no new voice | total {time.time() - t_all:.0f} s | " + " ; ".join(res))
    return 0 if ok else 1


# ---------------------------------------------------------------- cli
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, plan=False):
        p.add_argument("job"); p.add_argument("file")
        g = p.add_mutually_exclusive_group(); g.add_argument("--dry-run", action="store_true"); g.add_argument("--apply", action="store_true")
        p.add_argument("--mode", default="auto", choices=["auto", "smart", "full"], help="picture edits: auto = smart splice, whole-file GPU encode as the fallback")
        p.add_argument("--cq", type=int, default=23, help="whole-file GPU encode quality (only in the fallback)")
        p.add_argument("--workers", type=int, default=2); p.add_argument("--build-cmd", default=None, help="plan/audio edits: use this command instead (placeholders {job} {clip})")
        p.add_argument("--no-build", action="store_true", help="plan edits: change the plan only")
        p.add_argument("--force", action="store_true", help="write a job that is approved / locked / posted (Ty's note on it is the permission)")
    p = sub.add_parser("where"); p.add_argument("job"); p.add_argument("file"); p.add_argument("--at", required=True); p.add_argument("--span", type=float, default=1.0); p.add_argument("--every", type=int, default=0); p.add_argument("--json", action="store_true"); p.set_defaults(fn=cmd_where)
    p = sub.add_parser("flashes"); p.add_argument("job"); p.add_argument("file"); p.set_defaults(fn=cmd_flashes)
    p = sub.add_parser("replace-frames"); common(p); p.add_argument("--from", dest="frm"); p.add_argument("--to"); p.add_argument("--with", dest="with_", default="prev"); p.add_argument("--ops", help="JSON list of {from,to,with} for several ranges in one pass"); p.set_defaults(fn=cmd_replace_frames)
    p = sub.add_parser("hold"); common(p); p.add_argument("--at", required=True); p.add_argument("--for", dest="for_", type=float, required=True); p.set_defaults(fn=cmd_hold)
    p = sub.add_parser("overlay-fix"); common(p); p.add_argument("--from", dest="frm", required=True); p.add_argument("--to", required=True); p.add_argument("--box", required=True, help="x,y,w,h in pixels"); p.add_argument("--with", dest="with_", default=None); p.add_argument("--blur", action="store_true"); p.set_defaults(fn=cmd_overlay_fix)
    p = sub.add_parser("move-cut"); common(p); p.add_argument("--shot", required=True); p.add_argument("--to-word", required=True); p.add_argument("--lead", type=float, default=0.1); p.set_defaults(fn=cmd_move_cut)
    p = sub.add_parser("trim"); common(p); p.add_argument("--shot", required=True); p.add_argument("--head", type=int, default=0); p.add_argument("--tail", type=int, default=0); p.set_defaults(fn=cmd_trim)
    p = sub.add_parser("swap-shot"); common(p); p.add_argument("--shot", required=True); p.add_argument("--with", dest="with_", required=True); p.set_defaults(fn=cmd_swap_shot)
    p = sub.add_parser("drop-shot"); common(p); p.add_argument("--shot", required=True); p.set_defaults(fn=cmd_drop_shot)
    p = sub.add_parser("retime-reveal"); common(p); p.add_argument("--card", required=True); p.add_argument("--to-words", action="store_true"); p.set_defaults(fn=cmd_retime_reveal)
    p = sub.add_parser("cut-words"); common(p); p.add_argument("--block", type=int, required=True); p.add_argument("--from-word", required=True, help="word number (1-based) or word[@occurrence]"); p.add_argument("--to-word", required=True); p.set_defaults(fn=cmd_cut_words)
    p = sub.add_parser("close-gap"); common(p); p.add_argument("--at", required=True); p.add_argument("--max", type=float, default=0.12); p.add_argument("--min", type=float, default=0.10, help="long: smallest quiet run treated as the pause"); p.add_argument("--no-rebuild", action="store_true", help="long: patch the take only (batch several, then rebuild once)"); p.set_defaults(fn=cmd_close_gap)
    # Chip 17 Nov 2026 (Ty: "voice changes take a minute instead of ... 30 min"): a voice note is fixed in the VOICE ONLY (studio/tools/voicefix.py)
    p = sub.add_parser("voice-fix", help="fix one narration line in a finished file, sound only (picture bit-identical, ~1-2 min)")
    p.add_argument("job"); p.add_argument("file")
    g = p.add_mutually_exclusive_group(); g.add_argument("--dry-run", action="store_true"); g.add_argument("--apply", action="store_true")
    p.add_argument("--force", action="store_true", help="write a job that is approved / locked / posted (Ty's note on it is the permission)")
    p.add_argument("--at", required=True); p.add_argument("--mode", required=True, choices=["natural", "close-gap", "retake", "cut", "roomtone"])
    p.add_argument("--cut-from", "--from", dest="cut_from", type=float, default=None, help="cut: start of the span to remove (file seconds)"); p.add_argument("--cut-to", "--to", dest="cut_to", type=float, default=None); p.add_argument("--xfade", type=float, default=0.010, help="cut: crossfade (s)"); p.add_argument("--allow-overlap", action="store_true", help="roomtone: do not refuse a span that touches a word (the Cut tool: Ty's mark is made where he put it)")
    p.add_argument("--max", type=float, default=0.12, help="close-gap: the pause becomes this long"); p.add_argument("--min", type=float, default=0.10, help="close-gap: smallest pause looked at")
    p.add_argument("--takes", type=int, default=3, help="retake: at most this many new takes (cap 3)"); p.add_argument("--text", default=None, help="retake: the corrected sentence to voice instead of the old wording (wording or fact fixes)"); p.add_argument("--max-stretch", type=float, default=0.02, help="largest speech stretch allowed to fit the slot (0.02 = 2%%)")
    p.add_argument("--force-natural", action="store_true", help="natural: swap in the raw take even when the delivery only set pauses on the line")
    p.add_argument("--note", default=None, help="Review note id to mark fixed with a plain reply")
    p.set_defaults(fn=lambda a_: __import__("voicefix").cmd_voice_fix(a_))
    p = sub.add_parser("_voicefix-mix", help=argparse.SUPPRESS); p.add_argument("plan"); p.set_defaults(fn=lambda a_: __import__("voicefix").mix_child(a_.plan))
    a = ap.parse_args()
    if a.cmd == "_voicefix-mix":
        sys.exit(a.fn(a) or 0)
    if a.cmd != "where" and getattr(a, "apply", False) and not getattr(a, "force", False):
        why = lock_reason(job_dir(a.job))
        if why:
            die(f"this job is locked: {why}. If Ty's note on it is the reason for this edit, add --force (the original is kept as before-edit-N either way).")
    if a.cmd not in ("where", "flashes") and not (a.dry_run or a.apply):
        say("(neither --dry-run nor --apply given: dry run)")
        a.dry_run = True
    if a.cmd not in ("where", "flashes") and getattr(a, "apply", False):
        # Pixel 17 Nov 2026: one edit lock per job (work/.edit.lock), shared with tycut, the renders and every other mode, so two edits never write the same file
        import editlock
        editlock.take_or_exit(job_dir(a.job), "edit.py " + a.cmd, " ".join(sys.argv[2:6]))
    sys.exit(a.fn(a) or 0)


if __name__ == "__main__":
    main()
