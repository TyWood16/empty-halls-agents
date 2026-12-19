#!/usr/bin/env python
"""viewer-pass.py: a full-length pass over the WHOLE video, as a normal viewer at normal speed (Chip, 16 Nov 2026; Ty's watch of Patterson).

Ty: "it's common sense if the card is up for 1 second no one can read it." / "a flash or bad transition at the 7 minute mark where it shows something for a second and then goes to
the interview" / "the never recovered graphic is not centered, the words are hanging off" / "the word next did the laggy thing". The judge scored three windows (open, middle, end);
this pass reads every cut and every card of the whole video. It is a machine pass first (seconds); the model judge then looks at contact frames ONLY around what it flags
(--sheet PREFIX writes one frame strip per flag). ANY flag fails the round (exit 1).

At every cut and every card it asks: could a normal viewer read this and follow it? It flags
  SHOT     a shot under 1.0 s. Plan: scenes that show the same picture are one shot; a shot (or a tape run piece) shorter than 1.0 s. Pixels (the delivered file): two hard cuts under 1.0 s
           apart, i.e. a frame or two of the wrong thing before the right one (the 7:00 / 11:15 flashes), found with a scene-change scan of every frame.
  CARD     a card or graphic up for less than max(2.5 s, words / 3 + 1 s): a designed card (visuals/cards/X.png: words from X.png.text.json, written by card_text_log.py), a label, a pull quote,
           a compare card (words from the plan). The card must be lengthened (a longer scene) or cut: never flashed.
  LAYOUT   text that hangs off: a word box outside its container shape, outside the frame's title-safe area (5 percent), or a text in a container that is not centred in it.
  FLASH    (plan) a scene under 1.0 s between two longer ones that shows a different picture from both.
  GAP      a pause inside a phrase on the narration-only track: a join of two words with no punctuation between them where the clean voice is quiet (under -42 dB) for 0.15 s or more.
Usage: python studio/tools/viewer-pass.py JOB [--video out/evidence-long.mp4] [--plan-only] [--no-pixels] [--shorts] [--sheet PREFIX] [--json OUT]
  --plan-only   no delivered file needed: plan checks (SHOT, FLASH, CARD, LAYOUT) and GAP on the voiced build; this is the pre-render gate in oneshot.
  --shorts      also every out/pro-short-N.mp4: pixel SHOT scan + GAP on each Short's own narration (card hold of a Short = its plan scenes with text).
Exit 1 on any flag; the rows say where (final-video time) and what to change.
"""
import argparse, glob, importlib.util, json, os, re, subprocess, sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PRO = os.path.join(HERE, "pro")
MIN_SHOT = 1.0
MIN_HOLD = 2.5
WPS = 3.0
GAP_DB = -42.0
GAP_S = 0.15
SAFE = 0.05
LABEL_S = 4.2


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


def need_hold(words):
    return max(MIN_HOLD, words / WPS + 1.0)


def mmss(t):
    return f"{int(t // 60)}:{t % 60:05.2f}"


def n_words(*parts):
    return sum(len(re.findall(r"[A-Za-z0-9'$%.,:-]+", str(p))) for p in parts if p)


# ---------------------------------------------------------------------------------------------- plan: shots, cards, layout
def plan_rows(job, name, final_map):
    rows = []
    cts = load("check_text_safe_vp", os.path.join(PRO, "check-text-safe.py"))
    PL = cts.load_pro()
    wk = os.path.join(job, "work", "textsafe")
    cts.borrow_work(job, wk)
    spec, T, scenes, t_end, ws, chunks = cts.compile_plan(PL, job, name, "pro-scenes.json", wk)

    def fin(t):
        f = final_map(t)
        return t if f is None else f
    # ---- shots: scenes with the same picture are one shot
    shots = []
    for s in scenes:
        segs = [(s["t0"], float(s["plate_b_at"]) if "plate_b" in s and s.get("plate_b_at") is not None else s["t1"], s["plate"])]
        if "plate_b" in s and s.get("plate_b_at") is not None:
            segs.append((float(s["plate_b_at"]), s["t1"], s["plate_b"]))
        for a, b, pl in segs:
            key = str(pl.get("img") or pl.get("file") or pl.get("kind"))
            if shots and shots[-1]["key"] == key and abs(shots[-1]["t1"] - a) < 0.05:
                shots[-1]["t1"] = b; shots[-1]["ids"].append(s["id"])
            else:
                shots.append({"key": key, "t0": a, "t1": b, "ids": [s["id"]], "kind": pl.get("kind")})
    for i, sh in enumerate(shots):
        d = sh["t1"] - sh["t0"]
        if d < MIN_SHOT - 1e-6 and i + 1 < len(shots):
            flash = 0 < i and shots[i - 1]["key"] != sh["key"] != shots[i + 1]["key"]
            rows.append({"kind": "FLASH" if flash else "SHOT", "t": round(fin(sh["t0"]), 2), "scene": sh["ids"][0], "what": f"{sh['key']} is up for {d:.2f} s (shots must be 1.0 s or more)",
                         "fix": f"give scene {sh['ids'][0]} a longer beat, or take it out so the cut goes straight into the next picture"})
    # ---- the wrong shot before the right one (Ty: 7:00 and 11:15): the last picture before an official-footage run must be the run's own opening, never another moment of the same tape
    for ev in ("evidence-audioprobe", "evidence-long"):
        etl = jload(os.path.join(job, "out", ev + ".timeline.json"))
        if etl:
            break
    cuts = jload(os.path.join(job, "evidence-cuts.json"), {}) or {}
    byrun = {r["id"]: r for r in cuts.get("runs", [])}
    fg = jload(os.path.join(job, "footage-graphics.json"), {}) or {}
    derived = fg.get("derived") or {}
    parts = (etl or {}).get("parts") or []
    for i, pt in enumerate(parts[:-1]):
        nx = parts[i + 1]
        if pt.get("type") != "block-group" or nx.get("type") != "run":
            continue
        run = byrun.get(nx.get("id")) or {}
        if not run.get("segments"):
            continue
        last = [s for s in scenes if pt["narration_from"] - 0.01 <= s["t0"] <= pt["narration_to"] + 0.01]
        if not last:
            continue
        s = last[-1]
        pl = s.get("plate") or {}
        f = str(pl.get("file") or pl.get("img") or "").replace("\\", "/")
        dv = derived.get(f)
        if not dv:
            continue
        src_t = float(dv.get("t0", 0)) + float(pl.get("start", 0) or 0)
        run_t = float(run["segments"][0][0])
        same_src = os.path.basename(dv.get("src", "")) == os.path.basename((cuts.get("sources", {}).get(run.get("source"), {}) or {}).get("file", ""))
        if same_src and abs(src_t - run_t) > 3.0 and (s['t1'] - s['t0']) <= 3.0:      # a short lead-in of another moment of the tape; a long scene is a picture of its own, not a flash
            rows.append({"kind": "FLASH", "t": round(fin(s["t0"]), 2), "scene": s["id"], "what": f"the last picture before run {nx['id']} is the same tape at {src_t:.0f} s, the run opens at {run_t:.0f} s (a different moment: the wrong shot before the right one)",
                         "fix": f"take scene {s['id']} out so the picture before the tape is the block's own previous picture, or point it at the run's first second"})
    # ---- cards and graphics: hold time against reading time
    for s in scenes:
        p = s.get("p") or {}
        img = str((s.get("plate") or {}).get("img") or "")
        d_scene = s["t1"] - s["t0"]
        words, hold, what = None, None, None
        if (s.get("plate") or {}).get("read_ok"):      # Chip 19 Nov 2026: a card whose words are the ones the narrator reads aloud (plan "read_ok": true, listed in the hand-back for the Architect) is not held to the reading-time rule
            continue
        if "/cards/" in img.replace("\\", "/") and img.endswith(".png"):
            sc = jload(os.path.join(job, img + ".text.json"))
            if sc:
                words = n_words(*[t["text"] for t in sc["texts"]])
            else:
                rows.append({"kind": "CARD", "t": round(fin(s["t0"]), 2), "scene": s["id"], "what": f"card {os.path.basename(img)} has no {os.path.basename(img)}.text.json: its words are unknown",
                             "fix": "rebuild the cards with card_text_log.install() in the card builder"})
                continue
            hold, what = d_scene, f"card {os.path.basename(img)}"
        elif s.get("type") in ("label", "pullquote", "compare", "levels", "region") and not p.get("_drop") and not (s.get("type") == "label" and not str(p.get("title", "x")).strip()):   # Chip 20 Nov 2026: a blank-title label is a ring or stem, not a card
            words = n_words(p.get("title"), p.get("kicker"), p.get("sub"), p.get("quote"), p.get("text"), p.get("who"), p.get("left"), p.get("right"), p.get("head"))
            at = p.get("at") if isinstance(p.get("at"), (int, float)) else s["t0"]
            end = min(s["t1"], at + LABEL_S) if s.get("type") == "label" else s["t1"]
            if isinstance(p.get("hold_s"), (int, float)): end = max(at, s["t0"]) + float(p["hold_s"])      # Chip 19 Nov 2026: the plan states the measured hold (out anchor minus in anchor); the engine holds a label to its own outAt
            hold, what = max(0.0, end - max(at, s["t0"])), f"{s['type']} \"{str(p.get('title') or p.get('quote') or p.get('text') or '')[:40]}\""
        if words is None:
            continue
        need = need_hold(words)
        if hold < need - 1e-6:
            rows.append({"kind": "CARD", "t": round(fin(s["t0"]), 2), "scene": s["id"], "what": f"{what}: {words} words need {need:.1f} s, up for {hold:.1f} s",
                         "fix": f"hold it {need:.1f} s (a longer beat: anchor the next scene later) or cut the card", "have_s": round(hold, 2), "need_s": round(need, 2), "words": words})
    # ---- layout from the sidecars
    seen = set()
    for s in scenes:
        img = str((s.get("plate") or {}).get("img") or "")
        if "/cards/" not in img.replace("\\", "/") or img in seen:
            continue
        seen.add(img)
        sc = jload(os.path.join(job, img + ".text.json"))
        if not sc:
            continue
        W, H = sc["size"]
        for t in sc["texts"]:
            x0, y0, x1, y1 = t["box"]
            if x0 < W * SAFE or x1 > W * (1 - SAFE) or y0 < H * SAFE or y1 > H * (1 - SAFE):
                rows.append({"kind": "LAYOUT", "t": round(fin(s["t0"]), 2), "scene": s["id"], "what": f"{os.path.basename(img)}: \"{t['text'][:30]}\" leaves the title-safe area {[round(v) for v in t['box']]}", "fix": "fit or reflow the words"})
            c = t.get("container")
            if c:
                over = max(c[0] - x0, x1 - c[2], c[1] - y0, y1 - c[3])
                off = abs((x0 + x1) / 2 - (c[0] + c[2]) / 2)
                if over > 0.5:
                    rows.append({"kind": "LAYOUT", "t": round(fin(s["t0"]), 2), "scene": s["id"], "what": f"{os.path.basename(img)}: \"{t['text'][:30]}\" hangs {over:.0f}px outside its box {[round(v) for v in c]}", "fix": "smaller type, two lines, or a bigger box"})
                elif (c[2] - c[0]) <= 520 and (x1 - x0) > 0.6 * (c[2] - c[0]) and off > 0.04 * (c[2] - c[0]):      # a line meant to fill its box is centred in it (a short label in a column is left-aligned by design)
                    rows.append({"kind": "LAYOUT", "t": round(fin(s["t0"]), 2), "scene": s["id"], "what": f"{os.path.basename(img)}: \"{t['text'][:30]}\" is {off:.0f}px off the centre of its box", "fix": "centre it in the box"})
    return rows


# ---------------------------------------------------------------------------------------------- pixels: two hard cuts under 1 s apart
def pixel_rows(video, label="", fps_hint=None):
    cs = load("check_long_sync_vp", os.path.join(HERE, "check-long-sync.py"))
    job = os.path.dirname(os.path.dirname(os.path.abspath(video)))
    cache = os.path.join(job, "work", "long-sync")
    os.makedirs(cache, exist_ok=True)
    d1, small = cs.signature(video, cache)
    fps = cs.probe_fps(video)
    d1 = np.asarray(d1, dtype=np.float32)
    cuts = []
    for i in range(2, len(d1) - 2):
        lo, hi = max(0, i - 15), min(len(d1), i + 16)
        med = float(np.median(d1[lo:hi])) + 0.5
        if d1[i] > max(14.0, 6.0 * med) and d1[i] >= d1[i - 1] and d1[i] >= d1[i + 1]:
            cuts.append(i)
    rows = []
    for a, b in zip(cuts, cuts[1:]):
        dur = (b - a) / fps
        if dur < MIN_SHOT - 1e-6:
            rows.append({"kind": "SHOT", "t": round(a / fps, 2), "what": f"{label}two hard cuts {dur:.2f} s apart at {mmss(a / fps)} and {mmss(b / fps)}: a picture shows for {dur:.2f} s (the wrong thing before the right one)",
                         "fix": "find the scene or piece that shows for under 1 s (plan scene length, a spliced piece) and remove it or give it a beat", "src": "pixels"})
    return rows, len(cuts)


# ---------------------------------------------------------------------------------------------- sound: a pause inside a phrase on the narration track
def gap_rows(job, name, final_map, vertical=None):
    qcp = os.path.join(job, f"voice-qc-{vertical}.json" if vertical else "voice-qc.json")
    qc = jload(qcp)
    if not qc or not qc.get("words_source") or not os.path.exists(qc["words_source"]):
        return [], 0
    words = [w for w in jload(qc["words_source"]).get("words", []) if w.get("type", "word") == "word"]
    clean = os.path.join(job, "out", f"{vertical + '-nomusic' if vertical else name + '-nomusic'}.mp4")
    if not os.path.exists(clean):
        clean = os.path.join(job, "out", f"{vertical or name}.mp4")
    if not os.path.exists(clean):
        return [], 0
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", clean, "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True)
    x = np.frombuffer(r.stdout, "<i2").astype(np.float32) / 32768
    hop = 160
    n = len(x) // hop
    E = 20 * np.log10(np.sqrt(np.mean(x[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9)
    rows, joins = [], 0
    # Ace 17 Nov 2026: a join that spans the start of a narration block is the paragraph pause between two takes, never a pause
    # inside a phrase. Whisper sometimes pins a block's first word into that pause (D.B. Cooper 1:46 "He'd | left": "He'd" ended at
    # 106.18 s, block 8's audio starts at 106.53 s), which read as a 180 ms in-phrase gap.
    tlp = os.path.join(job, "out", f"{vertical or name}.timeline.json")
    bstarts = [bl.get("start") for bl in (jload(tlp) or {}).get("blocks", []) if bl.get("start") is not None] if not vertical else []
    # Chip 17 Nov 2026: Whisper's own punctuation is not stable (a fresh word file dropped the period after "dredging", "later", "money", "jump"
    # and four sentence ends read as in-phrase gaps). The script's punctuation decides: a word whose matching script token ends in . ! ? , ; : is a pause.
    script_punct = set()
    try:
        import difflib
        tl_ = jload(tlp) or {}
        stoks = [t_ for bl in tl_.get("blocks", []) for t_ in re.sub(r"\[[^\]]*\]", " ", bl.get("text", "")).split()]
        nz = lambda t_: re.sub(r"[^a-z0-9]", "", t_.lower())
        sm_ = difflib.SequenceMatcher(None, [nz(t_) for t_ in stoks], [nz(w_["text"]) for w_ in words], autojunk=False)
        for blk in sm_.get_matching_blocks():
            for k_ in range(blk.size):
                if re.search(r"[.!?,;:—–][\"')\]]*$", stoks[blk.a + k_]):
                    script_punct.add(blk.b + k_)
    except Exception:
        script_punct = set()
    for ia_, (a, b) in enumerate(zip(words, words[1:])):
        if re.search(r"[.!?,;:—–]$", a["text"]) or ia_ in script_punct or b["start"] - a["end"] > 0.6:
            continue
        if any(a["start"] < s_ <= b["end"] for s_ in bstarts):  # Chip 17 Nov: Whisper can pin BOTH words before the block start (He 110.24, left 110.38, block 110.41)
            continue
        joins += 1
        i0, i1 = int((a["end"] - 0.04) * 100), int((b["start"] + 0.04) * 100)
        run = best = 0
        for v in E[i0:i1 + 1]:
            run = run + 1 if v < GAP_DB else 0
            best = max(best, run)
        gap = max(best * 0.01, b["start"] - a["end"])
        okp = jload(os.path.join(job, "viewer-pass-ok.json"), {}) or {}      # Chip 18 Nov 2026: a gap the Architect looked at and ruled a clause break, not a gap inside a phrase: {"gaps": [{"words": "all because", "t": 492.5, "why": "..."}]}
        if any(g_.get("words", "").lower() == f"{a['text']} {b['text']}".lower().strip(".,;:!?\"") and abs(float(g_.get("t", -9e9)) - a["end"]) < 1.0 for g_ in okp.get("gaps", [])):
            continue
        if best * 0.01 > GAP_S + 1e-9 or (b["start"] - a["end"]) > GAP_S + 1e-9:  # Chip 17 Nov: rule says "over ~0.15 s"; a run of exactly 150 ms (10 ms frames, true pause 0.12 s at 3:47) is not over
            t = a["end"]
            f = final_map(t) if final_map else t
            rows.append({"kind": "GAP", "t": round(t if f is None else f, 2), "what": f"{vertical or 'long'}: {gap * 1000:.0f} ms of quiet inside the phrase \"{a['text']} {b['text']}\" (limit {GAP_S * 1000:.0f} ms)",
                         "fix": "re-deliver the block from the same audio (deliver.py closes within-sentence gaps); no new take"})
    return rows, joins


def timeline_final_map(job, name):
    tlp = os.path.join(job, "out", "evidence-long.timeline.json")
    if not os.path.exists(tlp):
        return lambda t: None
    parts = [p for p in jload(tlp)["parts"] if p.get("type") == "block-group"]

    def f(t):
        for p in parts:
            if p["narration_from"] - 0.01 <= t <= p["narration_to"] + 0.01:
                return p["start"] + (t - p["narration_from"])
        return None
    return f


def sheet(video, rows, prefix):
    for k, r in enumerate(rows[:40]):
        t = float(r["t"])
        out = f"{prefix}-{k:02d}-{r['kind']}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0, t - 1.0):.2f}", "-t", "3", "-i", video, "-vf", "fps=3,scale=480:-2,tile=9x1", "-frames:v", "1", out], capture_output=True)
        r["sheet"] = out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("job"); ap.add_argument("--name", default="video-ours"); ap.add_argument("--video", default="out/evidence-long.mp4")
    ap.add_argument("--plan-only", action="store_true"); ap.add_argument("--skip-long", action="store_true", help="only the Shorts (with --shorts)"); ap.add_argument("--no-pixels", action="store_true"); ap.add_argument("--shorts", action="store_true")
    ap.add_argument("--sheet", default=None); ap.add_argument("--json", default=None); ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    job = os.path.abspath(a.job).replace("\\", "/")
    video = a.video if os.path.isabs(a.video) else os.path.join(job, a.video)
    fm = timeline_final_map(job, a.name)
    rows, joins = [], 0
    if not a.skip_long:
        rows += plan_rows(job, a.name, fm)
        g, joins = gap_rows(job, a.name, fm)
        rows += g
    ncuts = None
    if not a.skip_long and not a.plan_only and not a.no_pixels and os.path.exists(video):
        pr, ncuts = pixel_rows(video)
        rows += pr
    shorts = {}
    if a.shorts:
        _latest = {}      # Eagle 18 Nov 2026: pro-short-N-vK.mp4 versions are matched too; the highest K of each Short is the one scanned (older versions stay on disk)
        for f in sorted(glob.glob(os.path.join(job, "out", "pro-short-*.mp4"))):
            m_sid = re.match(r"pro-(short-\w+?)(?:-v(\d+))?\.mp4$", os.path.basename(f))
            if not m_sid:
                continue   # Eagle 16 Nov 2026: backups like pro-short-5.before-x.mp4 crashed the pass
            k_ = int(m_sid.group(2) or 0)
            if m_sid.group(1) not in _latest or k_ >= _latest[m_sid.group(1)][0]:
                _latest[m_sid.group(1)] = (k_, f)
        for sid, (_k, f) in sorted(_latest.items()):
            sr = []
            if not a.no_pixels:
                pr, nc = pixel_rows(f, label=f"{sid}: ")
                sr += [dict(r, short=sid) for r in pr]
            gr, _ = gap_rows(job, a.name, None, vertical=sid)
            sr += [dict(r, short=sid) for r in gr]
            shorts[sid] = sr
            rows += sr
    if a.sheet and os.path.exists(video):
        sheet(video, [r for r in rows if not r.get("short")], a.sheet)
    order = {"FLASH": 0, "SHOT": 1, "CARD": 2, "LAYOUT": 3, "GAP": 4}
    rows.sort(key=lambda r: (order.get(r["kind"], 9), r.get("short", ""), r["t"]))
    if not a.quiet:
        print(f"VIEWER-PASS {job.split('/')[-1]}: {len(rows)} flag(s); {joins} word joins heard" + (f", {ncuts} hard cuts seen in the pixels" if ncuts is not None else ", plan only"))
    for r in rows:
        print(f"  FAIL {r['kind']:6s} {mmss(float(r['t'])) if not r.get('short') else r['short'] + ' ' + str(r['t']) + ' s':>12s}  {r['what']}  -> {r['fix']}")
    print(f"VIEWER-PASS: {'FAIL' if rows else 'PASS'} ({len(rows)} flag(s): " + ", ".join(f"{k} {sum(1 for r in rows if r['kind'] == k)}" for k in order if any(r['kind'] == k for r in rows)) + ")" if rows else "VIEWER-PASS: PASS (0 flags)")
    if a.json:
        json.dump({"flags": rows}, open(a.json, "w", encoding="utf-8"), indent=1)
    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main())
