"""Gauntlet loop helper: blind side-by-side judging of video looks (free, local).

Makes one contact sheet per candidate video, gives them shuffled neutral names
(sheet-A.jpg, sheet-B.jpg ...) in a judge folder, keeps the answer key in a
separate folder the judge never sees, and measures each video with numbers a
judge can't argue with: average brightness, share of near-black frames, and
cuts/changes per 10 s (a proxy for "moving parts").

Usage:
  python studio/tools/gauntlet.py ROUND_DIR --cand NAME=PATH[@START] [--cand ...]
         [--every 1.5] [--len 56]

  ROUND_DIR gets:  judge/sheet-X.jpg   (give ONLY this folder to the judge)
                   key.json            (letter -> name, path, numbers)
Or let the API judge it blind in one go (uses ANTHROPIC_API_KEY, or "anthropicKey" in a private config file outside the repo; Fable 5.2 by default):
  python studio/tools/gauntlet.py ROUND_DIR --cand ... --judge

Playbook v3 (13 Nov 2026): the rubric is picked PER FORMAT. Each candidate's format comes from --format, else from the
job: a vertical clip's entry in JOB/shorts-plan.json (clips[].format), else JOB/job.json "format", else the default
(vertical = narrated-short, horizontal = narrated-long).
  evidence-led, narrated-long   -> desk/research/long-rubric-judge.md
  narrated-short, list-short    -> desk/research/shorts-rubric-judge.md
  footage-short                 -> desk/research/footage-short-rubric-judge.md
  place-short                   -> desk/research/place-short-rubric-judge.md
  --format narrated-long            (all candidates)      --format NAME=footage-short   (one candidate)
  --rubric FILE                     (force one rubric file for every sheet; calibration only)
  --story NAME=FILE.json            (calibration: window position, spoken lines and whole-video facts for a clip
                                     that is not in a job folder; in a job these are read from the .srt next to the
                                     video, JOB/script.md front matter and JOB/pro-scenes.json)
A verdict has three parts, all computed here (never by the judge):
  score        the judge's medians against the rubric, calibrated on winners: every criterion 7+ and the mean at or
               above THAT RUBRIC'S pass line (PASS_LINES: the 25th-percentile winner score; narrated-long 7.30,
               evidence-led 7.38, narrated-short 7.75)
  gates        FAIL lines measured by our tools (long: a frozen window, motion under 0.5 or still share over 0.85;
               v3's 2.5 / 0.35 line is a READ because 37% of winner windows are past it;
               Shorts: over 90 s (place: over 60 s), voice later than 0.15 s; the default length band is a note)
  house rules  v3 / Ty lines that not every winner follows (one record-based closing question on a long video, no
               burned narration captions, subtitles on official audio, no hook box on a narrated Short, a title box
               on a footage Short, no first-person claim on a place Short, no plug or CTA ending)
PASS needs all three. ADVISORY rubrics (footage-short, place-short, list-short) show the score and every read but
never fail: their line does not sit clear of the weak cuts yet (desk/research/judge-calibration.md).
The log shows the score on the winner scale: each rubric's own pass line reads 9.2, so one scale fits every format.
Or record an answer from an agent judge with:
  python studio/tools/gauntlet.py ROUND_DIR --record judge.json
which writes results.json and appends a line to ../scores.jsonl (for a
score-over-rounds plot: restart a fresh loop when scores stall).
"""
import argparse, json, os, random, re, string, subprocess, sys, time
from pathlib import Path

NOWIN = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW: no console flashes on Ty's PC


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, creationflags=NOWIN)


def probe(path):
    r = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height:format=duration", "-of", "json", str(path)])
    j = json.loads(r.stdout)
    s = j["streams"][0]
    return int(s["width"]), int(s["height"]), float(j["format"]["duration"])


def measure(path, start, length):
    """Average luma (0-255), share of frames darker than 40, and visual changes per 10 s."""
    r = run(["ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(length), "-i", str(path),
             "-vf", "fps=4,scale=270:-2,signalstats,metadata=print",
             "-f", "null", "-"])
    ys = [float(v) for v in re.findall(r"signalstats\.YAVG=([\d.]+)", r.stderr)]
    lo = [float(v) for v in re.findall(r"signalstats\.YLOW=([\d.]+)", r.stderr)]
    hi = [float(v) for v in re.findall(r"signalstats\.YHIGH=([\d.]+)", r.stderr)]
    r2 = run(["ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(length), "-i", str(path),
              "-vf", "fps=8,scale=270:-2,select='gt(scene,0.06)',metadata=print",
              "-f", "null", "-"])
    changes = len(re.findall(r"lavfi.scene_score", r2.stderr))
    # motion inside shots: mean frame-to-frame difference, cuts (big jumps) left out
    r3 = run(["ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(length), "-i", str(path),
              "-vf", "fps=8,scale=270:-2,format=gray,tblend=all_mode=difference,signalstats,"
                     "metadata=print:key=lavfi.signalstats.YAVG", "-f", "null", "-"])
    diffs = [float(v) for v in re.findall(r"YAVG=([\d.]+)", r3.stderr)]
    calm = [d for d in diffs if d < 25]
    still = sum(1 for d in calm if d < 0.6) / len(calm) if calm else None
    return {
        "motion": round(sum(calm) / len(calm), 2) if calm else None,
        "still_share": round(still, 2) if still is not None else None,
        "avg_brightness": round(sum(ys) / len(ys), 1) if ys else None,
        "dark_frame_share": round(sum(1 for y in ys if y < 40) / len(ys), 2) if ys else None,
        "changes_per_10s": round(changes / length * 10, 1),
        "contrast": round(sum(h - l for h, l in zip(hi, lo)) / len(hi), 1) if hi and len(hi) == len(lo) else None,
    }


PICSTATS = Path(__file__).resolve().parent / "picture-stats.py"


def picture_stats(path, start, length):
    """The long engine's own numbers for this window (picture-stats.py, the tool behind --targets): contrast, picture
    changes a minute, holds, saturation and, when the window starts at 0, the first 12 s and frame 0 brightness."""
    import tempfile
    tmp = Path(tempfile.gettempdir()) / f"gauntlet-ps-{os.getpid()}-{abs(hash((str(path), start))) % 10**8}.json"
    try:
        run([sys.executable, "-I", str(PICSTATS), str(path), "--start", str(start), "--len", str(length), "--json", str(tmp)])
        d = json.loads(tmp.read_text(encoding="utf-8"))
    except Exception:
        return {}
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    keep = ("contrast", "saturation", "changes_per_min", "hold_median_s", "hold_max_s", "first12_avg_brightness", "frame0_brightness")
    return {k: d[k] for k in keep if d.get(k) is not None}


def video_brightness(path):
    """Whole-file average brightness from keyframes only (fast), to tell whether the first 12 s are the brightest stretch."""
    r = run(["ffmpeg", "-hide_banner", "-skip_frame", "nokey", "-i", str(path), "-an", "-vf",
             "scale=160:-2,signalstats,metadata=print:key=lavfi.signalstats.YAVG", "-fps_mode", "vfr", "-f", "null", "-"])
    ys = [float(v) for v in re.findall(r"YAVG=([\d.]+)", r.stderr)]
    return round(sum(ys) / len(ys), 1) if len(ys) >= 5 else None


# ---------------------------------------------------------------- playbook v3: formats, rubrics, story facts
ROOT = Path(__file__).resolve().parents[2]
RUBRIC_DIR = ROOT / "desk" / "research"
RUBRICS = {"evidence-led": "long-rubric-judge.md", "narrated-long": "long-rubric-judge.md",
           "narrated-short": "shorts-rubric-judge.md", "list-short": "shorts-rubric-judge.md",
           "footage-short": "footage-short-rubric-judge.md", "place-short": "place-short-rubric-judge.md"}
LONG_FORMATS = ("evidence-led", "narrated-long")


def rubric_path(fmt):
    """The rubric file for a format (playbook v3, live since 13 Nov 2026)."""
    return RUBRIC_DIR / RUBRICS[fmt]


def find_job(path):
    p = Path(path).resolve()
    for d in [p, *p.parents][:7]:
        if (d / "job.json").exists():
            return d
    return None


def _json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return None


def clip_ids(path, rd):
    """Clip ids to look up in the plan, the file's own name first, then the round folder's clip name."""
    stem = Path(path).stem
    own = [stem, re.sub(r"[-.]v\d+[\w-]*$", "", stem)]
    own += [re.sub(r"^pro-", "", i) for i in own]
    return list(dict.fromkeys(own + [Path(rd).parent.name]))


def pick_format(a, name, path, vertical, rd):
    """Format of one candidate: --format, else the job (shorts-plan.json clip, job.json), else the default."""
    one = dict(f.split("=", 1) for f in a.format if "=" in f)
    every = [f for f in a.format if "=" not in f]
    fmt, src = (one[name], "--format") if name in one else ((every[-1], "--format") if every else (None, None))
    if not fmt:
        job = find_job(path) or find_job(rd)
        jf = (_json(job / "job.json") or {}).get("format") if job else None
        if vertical:
            for planf in ("shorts-plan.json", "pro-shorts-plan.json") if job else ():
                plan = _json(job / planf) or {}
                clips = {c.get("id"): c for c in ((plan.get("clips") if isinstance(plan, dict) else plan) or []) if isinstance(c, dict)}
                for cid in clip_ids(path, rd):
                    if clips.get(cid, {}).get("format") in RUBRICS:
                        fmt, src = clips[cid]["format"], f"{planf} ({cid})"
                        break
                if fmt:
                    break
            if not fmt and jf in RUBRICS and jf not in LONG_FORMATS:
                fmt, src = jf, "job.json"
            if not fmt:
                fmt, src = "narrated-short", "default (vertical clip, no format in shorts-plan.json)"
        elif jf in LONG_FORMATS:
            fmt, src = jf, "job.json"
        else:
            fmt, src = "narrated-long", "default (horizontal video, no long format in job.json)"
    if fmt not in RUBRICS:
        sys.exit(f"unknown format '{fmt}' for {name}; use one of: {', '.join(RUBRICS)}")
    return fmt, src


def _tokens(file):
    """(start, end, text) from an .srt (cues) or a Whisper words JSON ({"words": [{"text", "start", "end"}]})."""
    p = Path(file)
    if p.suffix.lower() == ".srt":
        out = []
        for m in re.finditer(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)[^\n]*\n(.*?)(?=\n\s*\n|\Z)",
                             p.read_text(encoding="utf-8-sig", errors="replace"), re.S):
            g = m.groups()
            t0 = int(g[0]) * 3600 + int(g[1]) * 60 + int(g[2]) + int(g[3]) / 1000
            t1 = int(g[4]) * 3600 + int(g[5]) * 60 + int(g[6]) + int(g[7]) / 1000
            out.append((t0, t1, " ".join(g[8].split())))
        return out
    if p.suffix.lower() == ".ass":      # Eagle 20 Nov 2026: a footage-built Short's own all.ass. Narrator caption chunks mark the spoken word in yellow (that event's start and end are the word's time); the typed closing question and
        # the official subtitles carry no per-word mark, so their words are spread evenly over the event.
        def _ts(x):
            h, m, sec = x.split(":"); return int(h) * 3600 + int(m) * 60 + float(sec)
        out = []
        for ln in p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            m = re.match(r"Dialogue: \d+,([\d:.]+),([\d:.]+),(Cap|Sub),[^,]*,\d+,\d+,\d+,[^,]*,(.*)", ln)
            if not m:
                continue
            a, b, sty, body = _ts(m.group(1)), _ts(m.group(2)), m.group(3), m.group(4)
            hl = re.search(r"\{[^}]*c&H0000D4FF&[^}]*\}([^{]+)\{", body)
            plain = " ".join(re.sub(r"\{[^}]*\}", "", body.replace(chr(92) + "N", " ")).split())
            if sty == "Cap" and hl:
                out.append((a, b, hl.group(1).strip().capitalize() if hl.group(1).isupper() else hl.group(1).strip()))
            elif plain and (sty == "Sub" or (sty == "Cap" and not hl and len(plain.split()) >= 4)):
                ws = plain.split()
                if sty == "Cap":      # the typed closing question comes up with its first spoken word
                    pass
                if sty == "Cap":      # the typed closing question: spoken at about 3 words a second from the event's start (the card stays up to the end of the clip)
                    b = min(b, a + 0.33 * len(ws))
                for k, w in enumerate(ws):
                    out.append((a + (b - a) * k / len(ws), a + (b - a) * (k + 1) / len(ws), w))
        out.sort(key=lambda t: t[0])
        return out
    d = _json(p) or {}
    return [(float(w["start"]), float(w["end"]), str(w.get("text") or w.get("word") or "").strip())
            for w in (d.get("words") or []) if w.get("start") is not None and str(w.get("text") or w.get("word") or "").strip()]


def _lines(tokens, lo, hi):
    """Sentence-like lines [[start, text], ...] from the tokens that start inside [lo, hi)."""
    out, cur, t0 = [], [], None
    for a, b, txt in tokens:
        if a < lo or a >= hi:
            continue
        if t0 is None:
            t0 = a
        cur.append(txt)
        n = sum(len(c.split()) for c in cur)
        if re.search(r"[.?!][\"')\]]*$", txt) or n >= 34:
            out.append([round(t0, 1), " ".join(cur)]); cur, t0 = [], None
    if cur:
        out.append([round(t0, 1), " ".join(cur)])
    return out


CLOSING_QUESTION_NOTE = ("\n\nNOTE FOR THE JUDGE (Ty's rule, desk/notes.md 16 Nov 2026): every Short ends with ONE closing viewer question built from the record. It is REQUIRED, so never mark a Short down "
                         "for having one. Judge only its execution: how big it shows, where it sits, whether it covers the subject, the tail after the last word, and whether it genuinely splits people.\n")


def _rubric_text(path):
    return Path(path).read_text(encoding="utf-8") + CLOSING_QUESTION_NOTE      # Eagle 20 Nov 2026


def _transcript_for(path):
    p = Path(path)
    # Eagle 20 Nov 2026 (blind judge on Samuel Little): a footage-built Short (out/pro-short-N.mp4 with work/footage-short-N/all.ass) has no narrated-Short transcript; out/short-N.srt is the plain narration
    # build's subtitles, not this file's. Skip the transcript so the story facts (spoken lines, first word, tail) are not invented.
    m_ = re.match(r"pro-(short-\d+(?:-[a-z]+)?)", p.stem)
    if m_ and (p.parent.parent / "work" / ("footage-" + m_.group(1)) / "all.ass").exists():
        return p.parent.parent / "work" / ("footage-" + m_.group(1)) / "all.ass"      # Eagle 20 Nov 2026: READ the spoken lines from the Short's own burned-in all.ass (footage-short-N or footage-short-N-tight)
    stems = [p.stem, re.sub(r"[-.]v\d+[\w-]*$", "", p.stem)]
    stems += [re.sub(r"^pro-", "", x) for x in stems] + ["pro-long" if p.stem.startswith("pro-long") else p.stem]
    for st in dict.fromkeys(stems):
        for ext in (".srt", ".words.json"):
            if (p.parent / (st + ext)).exists():
                return p.parent / (st + ext)
    return None


def window_name(start, length, dur):
    if length >= dur - 1.5:
        return "whole clip"
    if start < 3:
        return "opening"
    if start + length >= dur - 3:
        return "end"
    return "middle"


def story_for(path, start, length, dur, fmt, extra=None):
    """What the judge cannot see on a sheet: where this window sits, the spoken lines in it, and whole-video facts
    (payoff position from the script, lead picture kind from the plan). `extra` (a --story JSON) overrides any of it."""
    st = {"window": window_name(start, length, dur), "video_seconds": round(dur, 1), "window_start_s": round(start, 1)}
    tf = _transcript_for(path)
    if tf:
        tk = _tokens(tf)
        if tk:
            st["source"] = tf.name
            st["lines"] = _lines(tk, start, start + length)
            inside = [t for t in tk if start <= t[0] < start + length]
            if inside and st["window"] == "whole clip":
                st["first_word_s"] = round(inside[0][0] - start, 2)
            if inside and st["window"] in ("whole clip", "end"):
                st["tail_after_last_word_s"] = round(start + length - inside[-1][1], 2)
                if tf.suffix.lower() == ".ass":      # Eagle 20 Nov 2026: the build measured its own end tail on the voice-and-tape track (summary.json dead_air); that is the real number, not the card's reading rate
                    sj_ = _json(tf.parent / "summary.json") or {}
                    et_ = [r_["len"] for r_ in (sj_.get("dead_air") or {}).get("runs", []) if r_.get("kind") == "end tail"]
                    if et_:
                        st["tail_after_last_word_s"] = round(et_[-1], 2)
    job = find_job(path)
    if job and fmt in LONG_FORMATS:
        try:
            head = "\n".join((job / "script.md").read_text(encoding="utf-8-sig", errors="replace").splitlines()[:80])
            m = re.search(r"^payoff:.*?\(\s*(\d+(?:\.\d+)?)\s*%", head, re.M)
            if m:
                st["payoff_pct"] = float(m.group(1))
        except OSError:
            pass
        sc = [str(x.get("pic_kind")).lower() for x in ((_json(job / "pro-scenes.json") or {}).get("scenes") or [])
              if isinstance(x, dict) and x.get("pic_kind")]
        if sc:
            from collections import Counter
            c = Counter(sc); lead, n = c.most_common(1)[0]
            real = sum(v for k, v in c.items() if k in ("photo", "footage", "document", "map")) / len(sc)
            st["lead_kind"] = lead; st["lead_kind_pct"] = round(100 * n / len(sc))
            st["real_pct"] = round(100 * real); st["stock_pct"] = round(100 * c.get("stock", 0) / len(sc))
    if extra:
        st.update(extra)
    return st


def sheet(path, start, length, every, out):
    w, h, _ = probe(path)
    vertical = h > w
    n = max(1, int(length / every))
    cols = 8 if vertical else 5
    rows = -(-n // cols)
    scale = "scale=-2:420" if vertical else "scale=520:-2"
    r = run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(start), "-t", str(length), "-i", str(path),
             "-vf", f"fps=1/{every},{scale},tile={cols}x{rows}:padding=6:color=white",
             "-frames:v", "1", "-q:v", "3", str(out)])
    if r.returncode:
        sys.exit(f"sheet failed for {path}: {r.stderr[-400:]}")


def make_round(a):
    rd = Path(a.round_dir)
    (rd / "judge").mkdir(parents=True, exist_ok=True)
    cands = []
    for c in a.cand:
        name, rest = c.split("=", 1)
        path, _, start = rest.partition("@")
        cands.append((name, path, float(start or 0)))
    stories = {}
    for s in a.story:
        n, f = s.split("=", 1)
        stories[n] = _json(f)
        if stories[n] is None:
            sys.exit(f"--story file not readable: {f}")
    letters = list(string.ascii_uppercase[:len(cands)])
    random.shuffle(letters)
    key = {}
    for (name, path, start), L in zip(cands, letters):
        w, h, dur = probe(path)
        # 13 Nov (Eagle): the old fixed 56 s cut hid the ending of longer Shorts from the judge.
        # Default now = the whole clip when it is a Short (<= 120 s), else 56 s windows for long videos.
        want = a.len if a.len else (dur - start if dur - start <= 120 else 56)
        length = min(want, dur - start)
        sheet(path, start, length, a.every, rd / "judge" / f"sheet-{L}.jpg")
        fmt, src = pick_format(a, name, path, h > w, rd)
        _st = Path(path).stat()  # Ace 20 Nov 2026 (Marshal): record the exact judged file, so "the judge passed THAT file" is a check
        key[L] = {"name": name, "path": path, "file_size": _st.st_size, "file_mtime": int(_st.st_mtime), "start": start, "length": round(length, 1),
                  "format": fmt, "format_from": src, "clip_seconds": round(dur, 1),
                  **measure(path, start, length)}
        if fmt in LONG_FORMATS:
            key[L].update(picture_stats(path, start, length))
            if start < 3 and dur > start + length + 60:
                key[L]["video_avg_brightness"] = video_brightness(path)
        key[L]["story"] = story_for(path, start, length, dur, fmt, stories.get(name))
        print(f"sheet-{L}: done ({fmt}, from {src})")
    (rd / "key.json").write_text(json.dumps(dict(sorted(key.items())), indent=1), encoding="utf-8")
    print(f"judge folder: {rd / 'judge'}  (key kept in {rd / 'key.json'})")


CONFIG = r"<PRIVATE_KEYS_FILE>"  # a private config file outside the repo: read in place, never copied or printed
JUDGE_PROMPT = """You are a blind judge of video editing quality for a faceless true-crime channel. You own this verdict.
Each attached image is a contact sheet of one video (the whole clip, or a ~56 s window of a long video; one frame every {every} s, left to right, top to bottom), named by its letter.
Some may be vertical 9:16 and some horizontal 16:9: ignore aspect ratio itself and judge the editing.
Score every sheet with this rubric (written by our short-form strategist):

{rubric}

Point to frame positions (e.g. "row 2, frame 3"). Be harsh: 7+ means it holds up next to a top channel.
For EVERY criterion of EVERY sheet, say in one or two plain sentences why it got that score (what you see, where)
and where it can get better (one concrete change). For anything scoring 8+, say exactly what makes it work, so the
team can repeat it.
Reply with ONLY this JSON:
{{"scores": {{"<letter>": <overall 1-10>, ...}},
 "criteria": {{"<letter>": {{"<criterion>": {{"score": <1-10>, "why": "...", "better": "..."}}, ...}}, ...}},
 "ranking": ["<best letter>", ...],
 "per_sheet": {{"<letter>": {{"strengths": "...", "what_works": "what earns its best scores, to repeat", "biggest_gap": "...", "fix": "..."}}, ...}},
 "confidence": "low|medium|high"}}"""
LOG = Path(__file__).resolve().parents[2] / "desk" / "research" / "gauntlet-log.md"


def explained(verdict):
    """Every criterion of every sheet must carry a score, a why and a better (Ty, 12 Nov 2026)."""
    missing = []
    for L, crit in (verdict.get("criteria") or {}).items():
        for name, c in crit.items():
            if not isinstance(c, dict) or not c.get("why") or not c.get("better"):
                missing.append(f"{L}/{name}")
    return missing


SOLO_PROMPT = """You are a blind judge of video editing quality for a faceless true-crime channel. You own this verdict.
The image is a contact sheet of ONE video, or one window of a long video (one frame every {every} s, left to right, top to bottom).
Judge it ON ITS OWN against the rubric's anchors below. There is no curve: do not imagine other versions.
Measured by our tools on the actual video file (exact numbers; trust them over your impression of brightness), plus what
a sheet cannot show (where the window sits, the spoken lines, whole-video facts). Our FAIL lines on measured numbers are
applied by the tool afterwards: do not lower a score for them unless the rubric tells you to.
{facts}

Rubric:

{rubric}

Work in this order, and be consistent: the same sheet must always get the same scores.
Where the rubric defines a term or a rule (a hold, text load, a card, what counts as a change), the rubric's definition wins over
the generic counting words below.
1. EVIDENCE first. Count from the sheet: total frames; frames that are mostly dark; the longest run of adjacent
   frames that show the same picture with no new element once you cover the hook box and captions (the cover test);
   frames carrying 3 or more text layers; number of distinct pictures; kinds of animated elements; how many frames
   the top hook box is on; what the last two frames show.
2. SCORE each criterion from that evidence and the rubric's anchors (the score levels it gives). When it sits between two anchors,
   pick the lower one unless the evidence clearly meets the higher. Every score must be explainable by the evidence.
3. For every criterion: why (what you counted and where, e.g. "row 2, frames 5-8") and better (one concrete change).
   For any 8+: what exactly makes it work, so the team can repeat it.
4. CHECKS: plain facts our tool reads afterwards (they are not scores; answer exactly in the words asked for):
{checks}
Reply with ONLY this JSON (valid JSON: never put a double quote inside a text value; quote on-screen words with single quotes):
{{"evidence": {{"frames": n, "dark_frames": n, "longest_hold_frames": n, "frames_3plus_text_layers": n,
  "distinct_pictures": n, "animated_kinds": ["..."], "hook_box_frames": n, "last_frames": "..."}},
 "checks": {{"<check>": "<answer>", ...}},
 "criteria": {{"<criterion>": {{"score": <1-10>, "why": "...", "better": "..."}}, ...}},
 "strengths": "...", "what_works": "...", "biggest_gap": "...", "fix": "...", "confidence": "low|medium|high"}}"""
PASS_MIN, PASS_MEAN, UNSTABLE = 7, 7.5, 1  # every criterion 7+; a criterion whose runs differ by more than 1 is unstable
# Per-rubric pass line (Ace, 13 Nov 2026): the 25th-percentile winner score of that rubric in the v3 calibration
# (desk/research/judge-calibration.md lists every score behind each line). A line gates only when it sits above every
# weak cut judged with that rubric; otherwise the rubric is ADVISORY: it shows the score and the reads, and never fails.
# PASS_MEAN (7.5) is only the fallback for a format with no entry.
# A line gates when it clears the best weak cut by 0.3 or more (the judge's own run-to-run noise on a whole sheet).
PASS_LINES = {
    "narrated-long": {"line": 7.30, "gate": True},    # 18 winner windows (p25 7.295); known-weak cut tops out at 5.83
    "evidence-led": {"line": 7.38, "gate": True},     # 12 windows of 4 footage-led winners (p25 7.375); only weak long cut 5.83
    "narrated-short": {"line": 7.75, "gate": True},   # 7 faceless narrated winners (p25 7.75); weak cuts top out at 6.83
    "list-short": {"line": 7.75, "gate": False},      # ADVISORY: one list winner judged (7.0); shown against the narrated line
    "footage-short": {"line": 7.38, "gate": False},   # ADVISORY: 7 winners (p25 7.375) but two real low-view cuts score 7.42 and 7.5
    "place-short": {"line": 7.34, "gate": False},     # ADVISORY: 7 winners (p25 7.335); best low-view cut 7.17, a 0.17 margin, inside the noise
}


def pass_line(fmt):
    return PASS_LINES.get(fmt, {"line": PASS_MEAN, "gate": True})


def _api_allowed():
    """Ty, 14 Nov 2026: the API credits were running low; judge inside Claude Code instead.
    The paid API judge runs only when Ty turns it back on: set GAUNTLET_API=1 or create <STUDIO_ROOT>/API-JUDGE-ON."""
    if os.environ.get("GAUNTLET_API") == "1" or os.path.exists("<STUDIO_ROOT>/API-JUDGE-ON"):
        return
    sys.exit("API judge is OFF (Ty, 14 Nov: credits nearly used up). Judge the sheets with a Claude Code review agent instead, "
             "or ask Ty to turn the API judge back on.")


def _client():
    _api_allowed()
    import anthropic
    key = os.environ.get("ANTHROPIC_API_KEY") or json.load(open(CONFIG, encoding="utf-8-sig")).get("anthropicKey")
    return anthropic.Anthropic(api_key=key)


def _ask(client, model, content):
    """One judge call; if the top model declines, retry once on Opus. Returns (verdict dict, message)."""
    for mdl in (model, "claude-opus-5-5"):
        with client.messages.stream(model=mdl, max_tokens=32000, output_config={"effort": "high"},
                                    cache_control={"type": "ephemeral"},  # repeat runs of the same sheet read the cache
                                    messages=[{"role": "user", "content": content}]) as st:
            msg = st.get_final_message()
        if msg.stop_reason != "refusal":
            break
    text = "".join(b.text for b in msg.content if b.type == "text")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("judge gave no JSON: " + text[:400])
    return json.loads(m.group(0)), msg


def rubric_keys(text):
    """Fixed criterion keys from the rubric's numbered bold headings ("**1. First 3 seconds (...)**" -> first_3_seconds).
    Every run must use exactly these, so runs can be compared (12 Nov: free-form names broke the median)."""
    keys = []
    for _, name in re.findall(r"^\s*\*\*(\d+)\.\s*([^(*\n]+)", text, re.M):
        keys.append(re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_"))
    return keys


def _fix_keys(v, keys):
    """Map a run's criteria onto the fixed keys: exact name, else by position when the count matches."""
    crit = v.get("criteria") or {}
    if all(k in crit for k in keys):
        v["criteria"] = {k: crit[k] for k in keys}
        return True
    if len(crit) == len(keys):
        v["criteria"] = dict(zip(keys, crit.values()))
        return True
    return False


FAMILY = {"evidence-led": "long", "narrated-long": "long", "narrated-short": "short", "list-short": "short",
          "footage-short": "footage", "place-short": "place"}
_PLUG = ("'yes' if the last spoken line or the last frames are a plug or call to action (subscribe, follow, like, full story "
         "on the channel or in the description, part 2, link below, an outro or end card); else 'no'")
CHECKS = {
    "long": {
        "what_it_is_at": "opening window with spoken lines given: the time (m:ss) of the first plain sentence that says what the case or place is; 'missing' if there is none in the window; otherwise 'n/a'",
        "promise_at": "opening window with spoken lines given: the time (m:ss) of the first line that promises or clearly sets up what the viewer will find out; 'missing' if none in the window; otherwise 'n/a'",
        "closing_question": "end window with spoken lines given: 'yes' if the last spoken story line is ONE question built from the record; 'missing' if it is not; otherwise 'n/a'",
        "asks_after_story_s": "end window with spoken lines given: seconds of channel asks, plugs, sponsor or sign-off after the last story line (0 if none); otherwise 'n/a'",
        "narration_captions": "'yes' if the NARRATOR's words are burned in as captions on most frames (they run over photos, maps and stock as well as footage); else 'no'. Subtitles of official audio alone are 'no'",
        "official_audio_subtitled": "'yes' if official audio (911, bodycam, interview room, court) plays in this window and its words are subtitled on screen; 'missing' if it plays with no subtitles; 'none playing' if there is none",
        "lead_picture_kind": "the picture kind that fills the most frames of this sheet: photo, footage, document, map, 3d, board, stock, host or card",
        "lead_kind_frames": "how many frames that kind fills (a number)",
    },
    "short": {
        "hook_box": "'none', 'first seconds' or 'whole clip': a hook or title text box near the top, besides the captions",
        "caption_band_pct": "about how far down the frame the captions sit, in percent (0 = top, 100 = bottom); 'none' if there are no captions",
        "voice_from_frame_1": "'yes' if frame 1 already carries a caption word or the spoken lines start by 0.15 s; 'no' if the first frames are silent or an intro; 'cannot tell'",
        "plug_or_cta_ending": _PLUG,
        "item_counter": "list-short only: 'yes' or 'no' (an on-screen item counter such as 1/3); any other format: 'n/a'",
    },
    "footage": {
        "title_box": "'none', 'first seconds' or 'whole clip': a title text box at the top that names the situation",
        "unsubtitled_speech": "'yes' if several frames where people speak (or where the spoken lines given fall) carry no subtitle; 'no'; 'cannot tell'",
        "source_tag": "'yes' if a small tag or the footage's own overlay names its source (an agency, a bodycam stamp, 'Actual footage'); else 'no'",
        "plug_or_cta_ending": _PLUG,
    },
    "place": {
        "first_person_claim": "'yes' if the on-screen text claims the makers were there (We found, I explored, my visit, the places I've explored); else 'no'",
        "text_lines": "how many different text lines appear over the clip (a number)",
        "spoken_captions": "'yes' if word-by-word captions of a voice appear; else 'no'",
        "credit_on_screen": "'yes' if a small photo or footage credit is visible; else 'no'",
        "plug_or_cta_ending": _PLUG,
    },
}
LENGTH_BAND = {"narrated-short": (40, 75, "v3 band 40-75 s by default, 60-90 s only with a real second turn, never over 90 s"),
               "list-short": (50, 75, "v3 band 50-75 s, about 15-20 s an item"),
               "footage-short": (30, 75, "v3 band 30-75 s, aim 45-65"),
               "place-short": (15, 35, "v3 band 15-35 s")}


def _mmss(t):
    t = max(0, float(t))
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def _band(v, lo, hi):
    return "IN BAND" if lo <= v <= hi else ("BELOW the band" if v < lo else "ABOVE the band")


def _facts(meas):
    """The measured numbers and the unseen context for one sheet, in plain lines, each next to its v3 band."""
    if not meas:
        return "(none)"
    m, st, fmt, out = meas, meas.get("story") or {}, meas.get("format"), []
    dark = round(100 * (m.get("dark_frame_share") or 0))
    if fmt in LONG_FORMATS:
        ws, vs, ln = st.get("window_start_s", m.get("start", 0)), st.get("video_seconds"), m.get("length", 56)
        out.append(f"- format: {fmt}. This sheet is the {str(st.get('window', 'whole clip')).upper()} window"
                   + (f" ({_mmss(ws)} to {_mmss(ws + ln)} of a {_mmss(vs)} video)" if vs else ""))
        if m.get("avg_brightness") is not None:
            out.append(f"- average brightness: {m['avg_brightness']} of 255 (v3 band 90-120, aim 105-115; winners' middle half 76-110) -> {_band(m['avg_brightness'], 90, 120)}")
        if m.get("contrast") is not None:
            out.append(f"- contrast: {m['contrast']} (v3 band 100-120; winners' middle half 90-121; under 78 is flatter than 9 in 10 winners) -> {_band(m['contrast'], 100, 120)}")
        out.append(f"- frames darker than 40: {dark}% (v3 gate, whole video: 10% or less) -> {'OK' if dark <= 10 else 'OVER in this window'}")
        if m.get("first12_avg_brightness") is not None and st.get("window") in ("opening", "whole clip"):
            va = st.get("video_avg_brightness", m.get("video_avg_brightness"))
            out.append(f"- first 12 s: average brightness {m['first12_avg_brightness']} (v3: 90+ and the brightest stretch"
                       + (f"; the whole video averages {va}" if va is not None else "") + f"); frame 0: {m.get('frame0_brightness')} (v3: 60+)")
        if m.get("changes_per_min") is not None:
            out.append(f"- picture changes: {m['changes_per_min']} a minute (v3 band 7-11: about 10 in minutes 1-2, about 8 after; never over 12 sustained; "
                       f"winners' usual range 4.5-13) -> {_band(m['changes_per_min'], 7, 11)}; median hold {m.get('hold_median_s')} s, longest hold {m.get('hold_max_s')} s "
                       "(stills 12 s max; footage that plays or one evolving board up to 60 s)")
        out.append(f"- motion inside shots: {m.get('motion')} (target 4+; under 2.5 is a warning, under 0.5 is frozen); still share: {m.get('still_share')} "
                   "(target under 0.25; over 0.35 is a warning, over 0.85 is frozen). More than a third of winner windows sit past the warning line, "
                   "so it is not a flaw by itself: check the sheet for frozen stills")
        out.append(f"- small visual changes per 10 s: {m.get('changes_per_10s')} (counts small changes too; not a target)")
        if st.get("lead_kind"):
            out.append(f"- lead picture kind over the whole video (from the plan): {st['lead_kind']}, {st.get('lead_kind_pct')}% of scenes (v3: 40-65%); "
                       f"real pictures {st.get('real_pct')}% (v3: 50%+); labelled stock {st.get('stock_pct')}% (v3: 30% or less)")
        if st.get("payoff_pct") is not None:
            out.append(f"- payoff position (hand-marked in the script or study): {st['payoff_pct']}% of the runtime (v3: 60-85%, aim about 75%)")
    else:
        lo, hi, words = LENGTH_BAND.get(fmt, (0, 9999, ""))
        L = m.get("clip_seconds")
        out.append(f"- format: {fmt}. Clip length: {L} s ({words}) -> {_band(L, lo, hi) if L else 'unknown'}")
        if st.get("first_word_s") is not None:
            out.append(f"- first spoken word at {st['first_word_s']} s (v3: voice by 0.15 s on narrated and list Shorts)")
        if st.get("tail_after_last_word_s") is not None:
            out.append(f"- the clip ends {st['tail_after_last_word_s']} s after the last spoken word (v3: narrated 0.1-0.7 s; footage may hold 0.5-2 s on the reaction)")
        out.append(f"- average brightness: {m.get('avg_brightness')} of 255; frames darker than 40: {dark}%")
        out.append(f"- motion inside shots: {m.get('motion')}; still share: {m.get('still_share')} (v3: 0.05 or less, something moves every second)")
        out.append(f"- visual changes per 10 s: {m.get('changes_per_10s')} (no cut-rate target: more is not better)")
    if st.get("tail_after_last_word_s") is not None and fmt in LONG_FORMATS:
        out.append(f"- the video ends {st['tail_after_last_word_s']} s after the last spoken word in this window")
    if st.get("lines"):
        out.append("- spoken lines in this window (time in the video, then the words; from a transcript, so small errors are possible):")
        out += [f"    {_mmss(t)}  {txt}" for t, txt in st["lines"]]
    elif fmt == "place-short":
        out.append("- this format has no voice: nothing is spoken, so there are no spoken lines")
    else:
        out.append("- no spoken lines were given for this sheet: judge story, voice and ending from the pictures and on-screen text only, and say so")
    return "\n".join(out)


def _checks_text(fmt):
    return "\n".join(f"   - {k}: {v}" for k, v in CHECKS[FAMILY.get(fmt, "short")].items())


MOVE_READ = (2.5, 0.35)   # v3 row 34: a read (37% of winner windows are under it)
MOVE_FAIL = (0.5, 0.85)   # the level winner windows clear (4% are under it)


def gates(fmt, meas):
    """v3 FAIL lines on measured numbers (computed here, never by the judge). Returns (fails, notes)."""
    m, st, fails, notes = meas or {}, (meas or {}).get("story") or {}, [], []
    mot, sts, L = m.get("motion"), m.get("still_share"), m.get("clip_seconds")
    if fmt in LONG_FORMATS:
        # 13 Nov (Ace, after calibration): v3's movement line (motion 2.5 / still share 0.35) trips 37% of winner windows
        # (86 of 231 faceless/hybrid windows), so it is a READ, not a fail. The FAIL is the level winners clear:
        # 19 in 20 winner windows measure motion 0.5+ and still share 0.85 or less.
        if mot is not None and mot < MOVE_FAIL[0]:
            (fails if fmt == "narrated-long" else notes).append(f"motion {mot} is under {MOVE_FAIL[0]} in this window (frozen: 19 in 20 winner windows clear this)")
        elif mot is not None and mot < MOVE_READ[0]:
            notes.append(f"READ: motion {mot} is under the v3 line of {MOVE_READ[0]} in this window (target 4+); look at the sheet for frozen stills")
        if sts is not None and sts > MOVE_FAIL[1]:
            (fails if fmt == "narrated-long" else notes).append(f"still share {sts} is over {MOVE_FAIL[1]} in this window (frozen: 19 in 20 winner windows clear this)")
        elif sts is not None and sts > MOVE_READ[1]:
            notes.append(f"READ: still share {sts} is over the v3 line of {MOVE_READ[1]} in this window (target under 0.25); look at the sheet for frozen stills")
        if (m.get("dark_frame_share") or 0) > 0.10:
            notes.append(f"{round(100 * m['dark_frame_share'])}% of this window's frames are darker than 40 (the 10% dark gate is on the whole video: picture-stats.py --targets)")
    else:
        lo, hi, words = LENGTH_BAND.get(fmt, (0, 9999, ""))
        # Hard maximum = what v3 rules out and no winner format does (narrated/list/footage over 90 s, place over 60 s).
        # The default band itself is a note here: 6 of 22 faceless narrated winners run under 40 s and 3 of 8 place
        # winners run 58-60 s (calibration, 13 Nov). check-shorts-bar.py owns the band check for our own clips.
        top = 60 if fmt == "place-short" else 90
        if L and L > top:
            fails.append(f"length {L} s is over {top} s (v3 {fmt}: {words})")
        elif L and not lo <= L <= hi:
            notes.append(f"length {L} s is outside the v3 default band ({words}); check-shorts-bar.py decides")
        fw = st.get("first_word_s")
        slack = 0.15 if str(st.get("source", "")).lower().endswith(".srt") else 0.4   # Whisper word times jitter by ~0.2 s
        if fmt in ("narrated-short", "list-short") and fw is not None and fw > slack:
            fails.append(f"the voice starts at {fw} s (v3: by 0.15 s)")
        if sts is not None and sts > 0.05:
            notes.append(f"still share {sts} is over the v3 Shorts target of 0.05")
    return fails, notes


def _secs(v):
    mm = re.match(r"^\s*(\d+):(\d{1,2})", str(v))
    return int(mm.group(1)) * 60 + int(mm.group(2)) if mm else None


def house_rules(fmt, checks, meas):
    """v3 / Ty lines that not every winner follows, read from the judge's plain checks. They fail OUR work without
    touching the winner-calibrated score."""
    c = lambda k: str((checks or {}).get(k, "")).strip().lower()
    st, out, fam = (meas or {}).get("story") or {}, [], FAMILY.get(fmt, "short")
    if fam == "long":
        if st.get("lines") and st.get("window") == "opening":
            w, pr = c("what_it_is_at"), c("promise_at")
            if w == "missing" or (_secs(w) or 0) > 30:
                out.append(f"'what it is' not said by 0:30 (judge: {w or 'no answer'})")
            if pr == "missing" or (_secs(pr) or 0) > 45:
                out.append(f"no promise by 0:45 (judge: {pr or 'no answer'})")
        if st.get("lines") and st.get("window") == "end" and c("closing_question") == "missing":
            out.append("no record-based closing question (Ty: every long video ends on ONE question built from the record)")
        if c("narration_captions") == "yes":
            out.append("narration captions are burned in (v3: none on long videos; the CC track carries them)")
        if c("official_audio_subtitled") == "missing":
            out.append("official audio plays without on-screen subtitles (v3: subtitle official audio, never the narrator)")
    elif fam == "short":
        if fmt == "narrated-short" and c("hook_box") == "whole clip":
            out.append("a hook box stays up for the whole clip (v3: none on narrated Shorts)")
        if fmt == "list-short" and c("hook_box") == "none":
            out.append("no title box (v3: a list Short carries the list's promise at the top)")
        if fmt == "list-short" and c("item_counter") == "no":
            out.append("no item counter (v3: 1/3, 2/3, 3/3 on a list Short)")
    elif fam == "footage":
        if c("title_box") == "none":
            out.append("no title box (v3: at the top of a footage Short, 3-8 words naming the situation)")
        if c("unsubtitled_speech") == "yes":
            out.append("official audio is not fully subtitled (v3: every word, boxed or speaker-coloured)")
    elif fam == "place":
        if c("first_person_claim") == "yes":
            out.append("the text claims we were there (v3: never; use an attributed quote from the record or a plain true hook)")
    if fam != "long" and c("plug_or_cta_ending") == "yes":
        out.append("the clip ends on a plug or call to action (v3: never)")
    return out


def judge_solo_sheet(client, a, sheet, rubric, meas):
    """Judge one sheet a.runs times in parallel; median per criterion; re-run if a criterion is unstable."""
    import base64
    from concurrent.futures import ThreadPoolExecutor
    from statistics import median
    keys = rubric_keys(rubric)
    fmt = (meas or {}).get("format") or "narrated-short"
    prompt = SOLO_PROMPT.format(every=a.every, rubric=rubric, facts=_facts(meas), checks=_checks_text(fmt))
    if keys:
        prompt += "\nIn \"criteria\", use exactly these keys, in this order: " + ", ".join(keys) + "."
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.b64encode(sheet.read_bytes()).decode()}},
               {"type": "text", "text": prompt}]

    def one(_):
        last = None
        for attempt in range(3):
            try:
                v, msg = _ask(client, a.model, content)
            except Exception as e:  # malformed answer: retry
                last = e
                continue
            if (not keys or _fix_keys(v, keys)) and not explained({"X": v.get("criteria") or {}}):
                return v, msg
            last = ValueError("answer missing criteria keys or a why/better")
        raise RuntimeError(f"judge failed 3 times on {sheet.name}: {last}")

    runs, usage, model = [], [0, 0], a.model
    # The first run writes the prompt cache; the other runs then read it (same sheet, same prompt, about 10% of the input price).
    first = [one(0)]
    with ThreadPoolExecutor(max_workers=max(1, a.runs - 1)) as ex:
        for v, msg in first + list(ex.map(one, range(1, a.runs))):
            runs.append(v); usage[0] += msg.usage.input_tokens; usage[1] += msg.usage.output_tokens; model = msg.model
            cached = getattr(msg.usage, "cache_read_input_tokens", 0) or 0
            if cached: print(f"  cache read {cached} tokens", flush=True)

    def aggregate(runs):
        names = keys or list((runs[0].get("criteria") or {}).keys())
        crit, unstable = {}, []
        for n in names:
            scores = [float((r.get("criteria") or {}).get(n, {}).get("score", 0)) for r in runs]
            med = median(scores)
            pick = min(runs, key=lambda r: abs(float((r.get("criteria") or {}).get(n, {}).get("score", 0)) - med))
            c = dict((pick.get("criteria") or {}).get(n, {}))
            c.update(score=med, runs=scores, spread=max(scores) - min(scores))
            crit[n] = c
            if c["spread"] > UNSTABLE:
                unstable.append(n)
        return crit, unstable

    crit, unstable = aggregate(runs)
    if unstable:  # two more runs for an unstable sheet, then the median of all
        with ThreadPoolExecutor(max_workers=2) as ex:
            for v, msg in ex.map(one, range(2)):
                runs.append(v); usage[0] += msg.usage.input_tokens; usage[1] += msg.usage.output_tokens
        crit, unstable = aggregate(runs)
    meds = [c["score"] for c in crit.values()]
    overall = round(sum(meds) / len(meds), 2) if meds else 0
    # narrative from the run whose criteria are closest to the medians
    best = min(runs, key=lambda r: sum(abs(float((r.get("criteria") or {}).get(n, {}).get("score", 0)) - c["score"]) for n, c in crit.items()))
    pl = pass_line(fmt)
    score_ok = all(m >= PASS_MIN for m in meds) and overall >= pl["line"]
    gate_fails, notes = gates(fmt, meas)
    house = house_rules(fmt, best.get("checks"), meas)
    advisory = not pl["gate"]   # an advisory rubric shows everything and never fails
    return {"overall": overall, "criteria": crit, "unstable": unstable, "runs": len(runs),
            "format": fmt, "pass_line": pl["line"], "advisory": advisory,
            "score_passes": score_ok, "gates": gate_fails, "house_rules": house, "notes": notes,
            "passes": True if advisory else (score_ok and not gate_fails and not house), "checks": best.get("checks"),
            "evidence": best.get("evidence"), "per_sheet": {k: best.get(k) for k in ("strengths", "what_works", "biggest_gap", "fix")},
            "confidence": best.get("confidence"), "model": model, "usage": usage, "raw": runs}


def judge(a):
    """Blind judge via the Claude API (Ty's API credits). Sees only the judge/ sheets, never the names in key.json.
    Ty, 12 Nov 2026 ("hold the judge accountable"): each sheet is judged on its own, evidence first, a.runs times;
    the median counts and pass/fail is computed here, not by the judge."""
    if a.mode == "together":
        return judge_together(a)
    from concurrent.futures import ThreadPoolExecutor
    rd = Path(a.round_dir)
    sheets = sorted((rd / "judge").glob("sheet-*.jpg"))
    if not sheets:
        sys.exit("no sheets in judge/")
    keyf = rd / "key.json"
    meas = json.loads(keyf.read_text(encoding="utf-8")) if keyf.exists() else {}  # numbers and lines only go to the judge
    letters = [s.stem.replace("sheet-", "") for s in sheets]
    rubrics = {}
    for L in letters:  # playbook v3: one rubric per format (key.json holds each candidate's format)
        m = meas.setdefault(L, {})
        if not m.get("format"):
            m["format"] = next((f for f in a.format if "=" not in f), "narrated-short")
        rubrics[L] = _rubric_text(a.rubric or rubric_path(m["format"]))
    client = _client()
    with ThreadPoolExecutor(max_workers=len(sheets)) as ex:
        res = dict(zip(letters, ex.map(lambda s: judge_solo_sheet(client, a, s, rubrics[s.stem.replace("sheet-", "")],
                                                                   meas.get(s.stem.replace("sheet-", ""))), sheets)))
    verdict = {"mode": "solo", "runs_per_sheet": a.runs, "model": next(iter(res.values()))["model"],
               "scores": {L: r["overall"] for L, r in res.items()},
               "criteria": {L: r["criteria"] for L, r in res.items()},
               "format": {L: r["format"] for L, r in res.items()},
               "rubric": {L: (Path(a.rubric).name if a.rubric else rubric_path(r["format"]).name) for L, r in res.items()},
               "passes": {L: r["passes"] for L, r in res.items()},
               "pass_line": {L: r["pass_line"] for L, r in res.items()},
               "advisory": {L: r["advisory"] for L, r in res.items()},
               "score_passes": {L: r["score_passes"] for L, r in res.items()},
               "gates": {L: r["gates"] for L, r in res.items() if r["gates"]},
               "house_rules": {L: r["house_rules"] for L, r in res.items() if r["house_rules"]},
               "notes": {L: r["notes"] for L, r in res.items() if r["notes"]},
               "checks": {L: r["checks"] for L, r in res.items()},
               "unstable": {L: r["unstable"] for L, r in res.items() if r["unstable"]},
               "evidence": {L: r["evidence"] for L, r in res.items()},
               "per_sheet": {L: r["per_sheet"] for L, r in res.items()},
               "confidence": ",".join(sorted({str(r["confidence"]) for r in res.values()})),
               "ranking": sorted(res, key=lambda L: -res[L]["overall"]),
               "usage": {"in": sum(r["usage"][0] for r in res.values()), "out": sum(r["usage"][1] for r in res.values())}}
    # every raw answer is kept, so any score can be traced (Ty: hold the judge accountable)
    (rd / "judge" / "raw-runs.json").write_text(json.dumps({L: r["raw"] for L, r in res.items()}, indent=1), encoding="utf-8")
    out = rd / "judge" / "judge.json"
    out.write_text(json.dumps(verdict, indent=1), encoding="utf-8")
    print(f"judged by {verdict['model']}, {a.runs}+ runs per sheet ({verdict['usage']['in']} in / {verdict['usage']['out']} out tokens)")
    if verdict["unstable"]:
        print("UNSTABLE after extra runs (judge disagrees with itself by more than 1 point):", verdict["unstable"])
    a.record = str(out)
    record(a)


def judge_together(a):
    """Old mode: all sheets in one call (scores drift with the comparison set; kept for reference only)."""
    import base64
    import anthropic
    rd = Path(a.round_dir)
    sheets = sorted((rd / "judge").glob("sheet-*.jpg"))
    if not sheets:
        sys.exit("no sheets in judge/")
    keyf = rd / "key.json"
    fmts = [v.get("format") for v in (json.loads(keyf.read_text(encoding="utf-8")) if keyf.exists() else {}).values() if v.get("format")]
    rubric = _rubric_text(a.rubric or rubric_path(fmts[0] if fmts else "narrated-short"))
    content = []
    for s in sheets:
        content.append({"type": "text", "text": s.stem.replace("sheet-", "Sheet ")})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                    "data": base64.b64encode(s.read_bytes()).decode()}})
    content.append({"type": "text", "text": JUDGE_PROMPT.format(every=a.every, rubric=rubric)})
    _api_allowed()
    key = os.environ.get("ANTHROPIC_API_KEY") or json.load(open(CONFIG, encoding="utf-8-sig")).get("anthropicKey")
    client = anthropic.Anthropic(api_key=key)
    for model in (a.model, "claude-opus-5-5"):  # if the top model declines, retry once on Opus
        with client.messages.stream(model=model, max_tokens=32000, output_config={"effort": "high"},
                                    cache_control={"type": "ephemeral"},
                                    messages=[{"role": "user", "content": content}]) as st:
            msg = st.get_final_message()
        if msg.stop_reason != "refusal":
            break
        print(f"{model} declined; retrying on claude-opus-5-5")
    text = "".join(b.text for b in msg.content if b.type == "text")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        sys.exit("judge gave no JSON:\n" + text[:1500])
    verdict = json.loads(m.group(0))
    gaps = explained(verdict)
    if gaps:
        sys.exit(f"judge answer is missing a why/better for: {', '.join(gaps)}. Re-run the round.")
    verdict["model"] = msg.model
    verdict["usage"] = {"in": msg.usage.input_tokens, "out": msg.usage.output_tokens}
    out = rd / "judge" / "judge.json"
    out.write_text(json.dumps(verdict, indent=1), encoding="utf-8")
    print(f"judged by {msg.model} ({msg.usage.input_tokens} in / {msg.usage.output_tokens} out tokens)")
    a.record = str(out)
    record(a)


def record(a):
    rd = Path(a.round_dir)
    key = json.loads((rd / "key.json").read_text(encoding="utf-8"))
    judge = json.loads(Path(a.record).read_text(encoding="utf-8"))
    res = {"round": rd.name, "judge": judge, "key": key,
           "scores": {key[L]["name"]: s for L, s in judge.get("scores", {}).items() if L in key}}
    (rd / "results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    with open(rd.parent / "scores.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"round": rd.name, "scores": res["scores"],
                            "format": {key[L]["name"]: f for L, f in (judge.get("format") or {}).items() if L in key},
                            "passes": {key[L]["name"]: v for L, v in (judge.get("passes") or {}).items() if L in key and isinstance(judge.get("passes"), dict)},
                            "numbers": {v["name"]: {k: v.get(k) for k in ("motion", "still_share", "avg_brightness", "dark_frame_share", "changes_per_10s")}
                                        for v in key.values()}}) + "\n")
    write_log(rd, judge, key)
    print(json.dumps(res["scores"], indent=1))
    if isinstance(judge.get("passes"), dict):
        for L, ok in judge["passes"].items():
            if L not in key:
                continue
            raw = judge["scores"].get(L)
            line = (judge.get("pass_line") or {}).get(L, PASS_MEAN)
            why = (judge.get("gates") or {}).get(L, []) + (judge.get("house_rules") or {}).get(L, [])
            if not (judge.get("score_passes") or {}).get(L, True):
                why = [f"score under the bar (every criterion 7+, mean {line}+)"] + why
            if (judge.get("advisory") or {}).get(L):
                verdict = "ADVISORY (this rubric never fails)" + (": reads: " + "; ".join(why) if why else "")
            else:
                verdict = "PASS" if ok else "FAIL: " + "; ".join(why)
            print(f"{key[L]['name']}: {(judge.get('format') or {}).get(L, '?')}, {winner_scale(raw, line)}/10 on the winner scale "
                  f"(raw {raw}, this rubric's pass line {line}) -> {verdict}")


def winner_scale(raw, line=PASS_MEAN):
    """Ty, 13 Nov 2026: "it should be on a scale of 1-10" where a real winner scores about 10. Display only.
    Each rubric's own pass line (the 25th-percentile winner score) shows as 9.2, raw 5 as 5; so Ty reads one scale
    whatever the format. With the old 7.5 line this is the earlier mapping (raw 8.0 -> 10, raw 7.5 -> 9.2)."""
    try:
        r, ln = float(raw), float(line)
    except (TypeError, ValueError):
        return None
    return round(max(1.0, min(10.0, 5 + (r - 5) * 4.2 / max(ln - 5, 0.5))), 1)


def write_log(rd, judge, key):
    """Append the round, unblinded, in plain words to desk/research/gauntlet-log.md."""
    job = rd.parents[2].name if len(rd.parents) > 2 else ""
    clip = rd.parent.name
    order = sorted(key, key=lambda L: -float((judge.get("scores") or {}).get(L, 0) or 0))
    out = [f"\n## {job} / {clip} / {rd.name}  ({time.strftime('%d %b %Y %H:%M')}, judge {judge.get('model', '?')}, confidence {judge.get('confidence', '?')})\n"]
    for L in order:
        name = key[L]["name"]
        score = (judge.get("scores") or {}).get(L)
        line = (judge.get("pass_line") or {}).get(L, PASS_MEAN) if isinstance(judge.get("pass_line"), dict) else PASS_MEAN
        adv = isinstance(judge.get("advisory"), dict) and judge["advisory"].get(L)
        wsc = winner_scale(score, line)
        tag = " **GREAT**" if wsc is not None and wsc >= 10 else (" PASS" if score is not None and float(score) >= line else "")
        ps = (judge.get("per_sheet") or {}).get(L, {})
        fmt = (judge.get("format") or {}).get(L)
        g, hr, nt = [(judge.get(k) or {}).get(L, []) if isinstance(judge.get(k), dict) else [] for k in ("gates", "house_rules", "notes")]
        if adv:
            tag = " ADVISORY (this rubric shows a score and never fails)"
        elif g or hr:
            tag += " **but FAIL (v3 line)**" if tag else " FAIL"
        out.append(f"### {name}: {wsc}/10 on the winner scale (raw {score}, pass line {line}){tag}" + (f"  [{fmt}]" if fmt else "") + "\n")
        if g:
            out.append(("- Read (measured): " if adv else "- **Gate FAIL (measured):** ") + "; ".join(g))
        if hr:
            out.append(("- Read (house rule): " if adv else "- **House rule FAIL:** ") + "; ".join(hr))
        if nt:
            out.append("- Notes: " + "; ".join(nt))
        if ps.get("what_works") or ps.get("strengths"):
            out.append(f"- **What works:** {ps.get('what_works') or ps.get('strengths')}")
        out.append(f"- **Biggest gap:** {ps.get('biggest_gap', '')}  **Fix:** {ps.get('fix', '')}")
        for cname, c in ((judge.get("criteria") or {}).get(L) or {}).items():
            if isinstance(c, dict):
                out.append(f"- {cname}: **{c.get('score')}**. Why: {c.get('why', '')} Better: {c.get('better', '')}")
            else:
                out.append(f"- {cname}: **{c}**")
        out.append("")
    if not LOG.exists():
        LOG.write_text("# Gauntlet log\n\nEvery blind round, unblinded after scoring: score, why, and where it can get better. "
                       "8+ is marked GREAT: copy what works. Written by studio/tools/gauntlet.py.\n", encoding="utf-8")
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("round_dir")
    p.add_argument("--cand", action="append", default=[])
    p.add_argument("--every", type=float, default=1.5)
    p.add_argument("--len", type=float, default=None)
    p.add_argument("--record")
    p.add_argument("--judge", action="store_true", help="make sheets (if --cand given) then judge blind via the API")
    p.add_argument("--rubric", default=None, help="force one rubric file for every sheet (default: picked per format, playbook v3)")
    p.add_argument("--format", action="append", default=[],
                   help="format for every candidate, or NAME=FORMAT for one (" + ", ".join(RUBRICS) + "); default: from the job")
    p.add_argument("--story", action="append", default=[],
                   help="NAME=FILE.json: window position, spoken lines and whole-video facts for a clip outside a job folder")
    p.add_argument("--model", default="claude-fable-5-2")
    p.add_argument("--runs", type=int, default=3, help="judge runs per sheet; the median counts (Ty: hold the judge accountable)")
    p.add_argument("--mode", choices=["solo", "together"], default="solo",
                   help="solo: each sheet judged on its own (default); together: old one-call mode")
    p.add_argument("--viewer-pass", metavar="JOB", default=None,
                   help="Chip 16 Nov 2026 (Ty: 'if the card is up for 1 second no one can read it'): the FULL-LENGTH viewer pass (studio/tools/viewer-pass.py): every cut and every card of the WHOLE video "
                        "(and with --viewer-shorts every Short), machine pass first; one contact strip per flagged spot goes to round_dir/viewer-flags for the model judge. ANY flag fails the round (exit 1).")
    p.add_argument("--viewer-shorts", action="store_true")
    p.add_argument("--viewer-video", default="out/evidence-long.mp4")
    a = p.parse_args()
    if a.viewer_pass:
        vp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "viewer-pass.py")
        os.makedirs(os.path.join(a.round_dir, "viewer-flags"), exist_ok=True)
        cmd = [sys.executable, vp, a.viewer_pass, "--video", a.viewer_video, "--json", os.path.join(a.round_dir, "viewer-pass.json"),
               "--sheet", os.path.join(a.round_dir, "viewer-flags", "flag")] + (["--shorts"] if a.viewer_shorts else [])
        r = subprocess.run(cmd, text=True, encoding="utf-8", errors="replace")
        print("viewer pass: " + ("FAIL: the round fails; contact strips of every flagged spot are in " + os.path.join(a.round_dir, "viewer-flags") if r.returncode else "PASS (0 flags)"))
        sys.exit(r.returncode)
    if a.record:
        record(a)
    else:
        if a.cand:
            make_round(a)
        if a.judge:
            judge(a)
