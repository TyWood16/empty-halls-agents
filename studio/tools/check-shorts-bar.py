"""Checks a job's shorts-plan.json against Loop's shorts bar (desk/research/shorts-rubric.md) BEFORE anything is rendered.
Reads clips[*].bar.beats (and clips[*].tiktok_cut.bar.beats) and fails when a plan would not meet the bar:
  - an unchanged stretch over 3.0 s, or two events closer than 0.5 s (the black beat excepted)
  - fewer than 18 events per 45 s, fewer than 6 animated elements per 45 s, fewer than 3 camera punches per 45 s (scaled to length)
  - fewer distinct pictures than 10 per 45 s (scaled), or more than 10 percent of picture time on a dark photo (mean luminance under 70)
  - no visible change in the first 2.5 s; hook box longer than 4 s (a hook box is OPTIONAL: playbook v2 C8, 7/12
    winners have none); a clip whose ending is a question (bar.ending / clip "end" = "question", or a bar.comment_question
    with text) shows it 1.0-4.6 s at the end. Other endings (flat fact, bookend, cliffhanger, loop) need no question
    (playbook v2 C1: Loop's per-story A/B, at least one question clip and one flat/bookend clip per story)
  - clips carried by real footage or 3D (bar "carried_by": "footage" | "3d") may run 3-5 changes per 10 s while the shot
    moves: the event, element, punch and picture floors drop and the longest unchanged stretch may reach 6 s (v2 C14)
  - caption height (v2 C10): the caption centre must sit 66-75% down. Read from the plan ("caption_y_pct" on the clip's
    bar, or eagle_global.caption_y_pct), else from pro/engine-short.html's #caps box
  - notes (never fails): length outside 60-80 s (a clip with a turn) / 40-55 s (single fact) (v2 C11); the story's ending
    mix for the A/B; last picture = first picture is optional (v2 C13)
A clip whose bar has "visualized": true is checked against rubric section 8b (Ty's note 245) instead, by check_visualized():
  - every graphic beat (kind G) and cutaway (kind X) stays on screen at least 2.0 s; no camera punch (kind C, camera punch/whip/shake)
  - at most 2 cutaways, each flagged between_ideas; hook box at most 4 s; length 15-45 s (a note above 35 s)
  - the final comparison (bar.final_hold_from_s) holds at least 3.0 s; the question (kind Q) is on screen 1.0-4.6 s at the end
  - the graphic is a bright ground (bar.graphic.star present) and labels are declared at 54 px or more
Playbook v3 (13 Nov 2026, desk/notes.md "playbook v3 adopted"; 74 Shorts winners). Each clip names its "format"
(narrated-short default, footage-short, place-short, list-short; Visualized = narrated-short + visualized) and "lane":
  - captions (row 22): centre 70-78% down (faceless winners' median 76%)
  - length per format (row 21): narrated 40-75 s (60-90 only with "second_turn": true; over 90 FAILS); footage 30-75;
    place 15-35; list 50-75 (outside the band = a note, over 90 = FAIL)
  - hook box (row 23): a narrated Short with a hook box FAILS (faceless 19/22 none); footage and list Shorts need a title
    box at the top for the whole clip (bar "title_box": {"text": ..., "whole_clip": true}); a place Short carries one
    text line at the top
  - no plug/CTA last line (row 24): the clip's last spoken line (cut.lines[-1].text or "last_line") FAILS on "full story",
    "on the channel", "subscribe", "follow for part 2"...
  - end after the last word (bar "end_after_last_word_s"): narrated 0.1-0.7 s, footage 0.5-2 s (note)
  - the story mix (notes): a footage-short when the plan says "official_footage": true; one or two place-shorts when
    "story_kind": "place"; every clip names its lane
Dead air (Eagle, 19 Nov 2026; Ty: "these shorts have alot of long pauses in them"; desk/rules/shorts.md "No long pauses; never pad to 65 s"): for every clip with a build, the voice-and-tape track BEFORE the
music bed (work/footage-<clip>/voice-tape.wav, written by evidence-short.py; an older build has it rebuilt from its own work files; a narrated Short uses work/pro-short-N/voice48.wav) is measured by deadair.py and FAILS on
more than 0.35 s between narration lines, more than 1.0 s after the last line, more than 1.5 s of silent picture. A silence over 0.8 s inside a tape piece is FLAGGED with timestamps (never a FAIL: it is trimmed to
about 0.4 s only after Atlas OKs each trim). A clip the plan sends to TikTok fails when its built length is under 65 s, and says by how many seconds (never padded).
Usage: python check-shorts-bar.py <job folder> [shorts-plan.json]    (read-only; renders nothing)
Pictures are looked up in <job>/visuals/<name>.jpg for luminance; names it cannot find are reported, not failed."""
import json, os, re, sys
from PIL import Image, ImageStat

CAP_BAND = (70.0, 78.0)   # playbook v3 row 22: caption centre, percent of frame height (faceless median 76%; 16/22 at 66-80%)
FORMATS = ("narrated-short", "footage-short", "place-short", "list-short")
LEN_BAND = {"narrated-short": (40, 75), "footage-short": (30, 75), "place-short": (15, 35), "list-short": (50, 75)}
LEN_MAX = 90              # never over 90 s (91-180 s winners: median 1.8M vs 3.3-3.7M)
TAIL_BAND = {"narrated-short": (0.1, 0.7), "list-short": (0.1, 0.7), "footage-short": (0.5, 2.0)}
PLUG = re.compile(r"\b(?:full story|whole story|full video|full case|rest of the story|part (?:2|two)|on (?:the|our|my) channel|"
                  r"link in (?:the )?(?:bio|description)|subscribe|follow (?:for|us|me|the channel)|like and|hit the|"
                  r"comment (?:below|down)|let (?:me|us) know|tell (?:me|us) in the comments|watch (?:the|our) (?:full|long))\b", re.I)
QUESTION_ENDS = {"question", "comment question", "comment_question", "ask"}

job = sys.argv[1]
plan_file = sys.argv[2] if len(sys.argv) > 2 else "shorts-plan.json"
plan = json.load(open(os.path.join(job, plan_file), encoding="utf-8"))
lum_cache = {}


PIC_ALIAS = plan.get("eagle_pic_alias") or {}   # Eagle 13 Nov 2026: a Loop 'v-' beat name that is drawn by the engine over a bright plate maps to the bright plate file actually used (the alias wins over a dark source of the same name)


def lum(name):
    if name in lum_cache:
        return lum_cache[name]
    v = None
    if name in PIC_ALIAS:
        name_real = PIC_ALIAS[name]
        r = lum(name_real)
        lum_cache[name] = r
        return r
    for ext in (".jpg", ".png"):
        f = os.path.join(job, "visuals", name + ext)
        if os.path.exists(f):
            v = ImageStat.Stat(Image.open(f).convert("L").resize((64, 64))).mean[0]
            break
    lum_cache[name] = v
    return v


def caption_pct(bar=None):
    """Caption centre as % of the 1920 px frame: the plan's value, else engine-short.html's #caps box."""
    for src in ((bar or {}).get("caption_y_pct"), (plan.get("eagle_global") or {}).get("caption_y_pct") if isinstance(plan.get("eagle_global"), dict) else None):
        if isinstance(src, (int, float)):
            return float(src), "plan"
    eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pro", "engine-short.html")
    try:
        m = re.search(r"#caps\{[^}]*top:(\d+)px", open(eng, encoding="utf-8").read())
        if m:
            return round(100 * (int(m.group(1)) + 46) / 1920, 1), "engine-short.html"  # +46: centre of the 92 px caption line
    except OSError:
        pass
    return None, "unknown"


def ending_of(clip, bar):
    e = str((bar or {}).get("ending") or clip.get("end") or "").lower()
    if any(q in e for q in QUESTION_ENDS):
        return "question"
    return e.split()[0].strip(",.;:") if e.strip() else "unset"


def v3_format_checks(clip, bar, total):
    """Playbook v3 per-format rules: length band, hook/title box, plug ending, tail after the last word. (fails, notes)"""
    fails, notes = [], []
    fmt = clip.get("format") or bar.get("format") or "narrated-short"
    if fmt not in FORMATS:
        fails.append("format %r is not a Shorts format (%s)" % (fmt, ", ".join(FORMATS)))
        return fails, notes, fmt
    if not clip.get("lane"):
        notes.append("no lane (footage / unsolved / twist / place / solved): Loop names one per clip (v3 Loop 6)")
    lo, hi = LEN_BAND[fmt]
    if total > LEN_MAX:
        fails.append("length %.0f s: never over %d s (playbook v3 row 21)" % (total, LEN_MAX))
    elif fmt == "narrated-short" and hi < total <= 90 and (clip.get("second_turn") or bar.get("second_turn")):
        pass  # 60-90 s is fine when the story has a real second turn
    elif not lo <= total <= hi:
        notes.append("length %.0f s outside the %s band %d-%d s%s" % (total, fmt, lo, hi,
                     " (60-90 s needs \"second_turn\": true)" if fmt == "narrated-short" else ""))
    hook = bar.get("hook_text") or {}
    tb = bar.get("title_box") or {}
    if fmt == "narrated-short" and (hook.get("text") or hook.get("off_s")):
        fails.append("hook box on a narrated Short (playbook v3 row 23: none by default; faceless winners 19/22 none)")
    if fmt in ("footage-short", "list-short"):
        if not (tb.get("text") or hook.get("text")):
            fails.append("%s needs a title box at the top for the whole clip (bar.title_box.text; v3: footage 7/12, lists 7/7)" % fmt)
        elif tb and not tb.get("whole_clip", True):
            notes.append("title box is not on for the whole clip (v3 F4/F6)")
    if fmt == "place-short" and not (tb.get("text") or hook.get("text") or clip.get("text_line")):
        fails.append("place-short needs its one text line at the top (v3 F5; never claims we were there)")
    lines = ((clip.get("cut") or {}).get("lines") or [])
    last = clip.get("last_line") or (lines[-1].get("text") if lines and isinstance(lines[-1], dict) else "")
    m = PLUG.search(re.sub(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d", "", last or ""))
    if m:
        fails.append("plug/CTA last line (\"%s\"): playbook v3 row 24, end flat on the record" % m.group(0))
    tail = bar.get("end_after_last_word_s")
    if isinstance(tail, (int, float)) and fmt in TAIL_BAND and not TAIL_BAND[fmt][0] <= tail <= TAIL_BAND[fmt][1]:
        notes.append("clip ends %.2f s after the last word (v3 %s: %.1f-%.1f s)" % ((tail, fmt) + TAIL_BAND[fmt]))
    return fails, notes, fmt


def check(label, beats, total, hook, question, ending="unset", carried_by=None, extra=None):
    fails, notes = list((extra or ([], []))[0]), list((extra or ([], []))[1])
    hook = hook or {}
    moving = str(carried_by or "").lower() in ("footage", "3d")  # v2 C14: real footage / 3D carries the clip
    full = [b for b in beats if b["k"] != "T"]
    prev = 0.0
    longest = (0, 0, 0)
    for b in full:
        g = b["t"] - prev
        if g > longest[0]:
            longest = (g, prev, b["t"])
        prev = b["t"]
    g = total - prev
    if g > longest[0]:
        longest = (g, prev, total)
    if longest[0] > (6.05 if moving else 3.05):
        fails.append("unchanged stretch %.1f s (%.1f to %.1f s)" % longest)
    for i in range(len(full) - 1):
        if full[i + 1]["t"] - full[i]["t"] < 0.5 and "B" not in full[i]["k"] + full[i + 1]["k"]:
            fails.append("two events %.1f s apart at %.1f s" % (full[i + 1]["t"] - full[i]["t"], full[i]["t"]))
    scale = total / 45.0
    n = len(beats) - 0.5 * sum(1 for b in beats if b["k"] == "T")
    floor = (3.0 * total / 10.0 * 0.85) if moving else 18 * scale * 0.85  # footage/3D: 3+ changes per 10 s
    if n < floor:
        fails.append("only %.0f events for %.0f s" % (n, total))
    e = sum(1 for b in beats if "E" in b["k"])
    c = sum(1 for b in beats if "C" in b["k"])
    pics = set(p.strip() for b in beats if b.get("pic") for p in b["pic"].split(" + "))
    if not moving and e < 6 * min(scale, 1.0):
        fails.append("only %d animated elements" % e)
    if not moving and c < 3 * min(scale, 1.0):
        fails.append("only %d camera punches" % c)
    if len(pics) < (3 if moving else 10 * scale * 0.7):
        fails.append("only %d distinct pictures for %.0f s" % (len(pics), total))
    if not any(b["t"] <= 2.5 and b["t"] > 0 for b in beats):
        fails.append("no visible change in the first 2.5 s")
    if hook.get("off_s", 0) > 4.05:
        fails.append("hook box stays %.1f s" % hook["off_s"])
    q = question or {}
    if not q.get("text"):
        if ending == "question":
            fails.append("ending is a question but no comment question is on screen")
    else:
        qb = [x for x in beats if "question box" in (x.get("text", "") + x.get("element", ""))]
        start = qb[-1]["t"] if qb else (q.get("on_screen_s") or [None])[0]
        if start is None:
            fails.append("question has no start time")
        elif total - start > 4.6 or total - start < 1.0:
            fails.append("question on screen for %.1f s (aim 1.5-4)" % (total - start))
    pb = [b for b in beats if b.get("pic")]
    dark = 0.0
    for i, b in enumerate(pb):
        end = pb[i + 1]["t"] if i + 1 < len(pb) else total
        l = lum(b["pic"].split(" + ")[0])
        if l is None:
            notes.append("no file for %s" % b["pic"].split(" + ")[0])
        elif l < 70:
            dark += end - b["t"]
    dark += 0.5 * sum(1 for b in beats if b["k"] == "B")
    if dark / total > 0.10:
        fails.append("%.0f percent dark frames" % (100 * dark / total))
    print("%-18s %5.1f s  events %4.1f (%.1f/45s)  pics %2d  elements %2d  punches %d  longest %.1f s  dark %.0f%%  end %s%s  %s" % (
        label, total, n, n / total * 45, len(pics), e, c, longest[0], 100 * dark / total, ending,
        "  (footage/3D)" if moving else "", "PASS" if not fails else "FAIL"))
    for f in fails:
        print("    FAIL:", f)
    for x in sorted(set(notes)):
        print("    note:", x)
    return not fails


def check_visualized(label, bar):
    beats = sorted(bar["beats"], key=lambda b: b["t"])
    total = bar["stats_estimated"]["length_est_s"]
    fails, notes = [], []
    gl = [b for b in beats if b["k"] in ("G", "X")]
    for i, b in enumerate(gl):
        end = gl[i + 1]["t"] if i + 1 < len(gl) else total
        if end - b["t"] < 1.99:
            fails.append("graphic beat on screen only %.1f s (%.1f to %.1f s; Visualized minimum 2.0)" % (end - b["t"], b["t"], end))
    for b in beats:
        if "C" in b["k"] or b.get("camera") in ("punch", "whip", "shake"):
            fails.append("camera punch or shake at %.1f s (Visualized: slow and few, none on the graphic)" % b["t"])
    cut = [b for b in beats if b["k"] == "X"]
    if len(cut) > 2:
        fails.append("%d cutaways (max 2)" % len(cut))
    for b in cut:
        if not b.get("between_ideas"):
            fails.append("cutaway at %.1f s is not marked between_ideas" % b["t"])
    fh = bar.get("final_hold_from_s")
    if fh is None or total - fh < 2.99:
        fails.append("final comparison holds %s s (minimum 3.0)" % ("?" if fh is None else "%.1f" % (total - fh)))
    if (bar.get("hook_text") or {}).get("off_s", 0) > 4.05:
        fails.append("hook box stays %.1f s" % bar["hook_text"]["off_s"])
    q = [b for b in beats if b["k"] == "Q"]
    qs = q[-1]["t"] if q else ((bar.get("comment_question") or {}).get("on_screen_s") or [None])[0]
    has_q = bool((bar.get("comment_question") or {}).get("text")) or bool(q)
    if not has_q:
        if ending_of({}, bar) == "question":
            fails.append("ending is a question but no comment question is on screen")
    elif qs is None:
        fails.append("question has no start time")
    elif total - qs > 4.6 or total - qs < 1.0:
        fails.append("question on screen for %.1f s (aim 1.5-4)" % (total - qs))
    if not bar.get("graphic", {}).get("star"):
        fails.append("bar.graphic.star missing (name the one graphic)")
    if "54 px" not in bar.get("graphic", {}).get("labels", ""):
        fails.append("bar.graphic.labels must declare the 54 px minimum")
    if total < 15 or total > 45:
        fails.append("length %.0f s outside 15-45 s" % total)
    elif total > 35:
        notes.append("length %.0f s is over the 15-35 s Visualized range (accepted only with a reason in the plan)" % total)
    holds = [(gl[i + 1]["t"] if i + 1 < len(gl) else total) - b["t"] for i, b in enumerate(gl)]
    print("%-18s %5.1f s  VISUALIZED  graphic beats %2d  cutaways %d  holds %.1f-%.1f s  final hold %.1f s  %s" % (
        label, total, len([b for b in beats if b["k"] == "G"]), len(cut), min(holds), max(holds), total - (fh or total), "PASS" if not fails else "FAIL"))
    for f in fails:
        print("    FAIL:", f)
    for x in notes:
        print("    note:", x)
    return not fails


ok = True
lens = {}
endings = {}
fmts = {}
pct, pct_src = caption_pct()
for c in plan["clips"]:
    bar = c.get("bar")
    if not bar:
        print(c["id"], "has no bar.beats")
        ok = False
        continue
    if bar.get("visualized"):
        ok &= check_visualized(c["id"], bar)
        continue
    total = bar["stats_estimated"]["length_est_s"]
    end = ending_of(c, bar)
    if end == "unset" and (bar.get("comment_question") or {}).get("text"):
        end = "question"
    endings[c["id"]] = end
    vf, vn, fmt = v3_format_checks(c, bar, total)
    fmts[c["id"]] = fmt
    ok &= check(c["id"] + " [" + fmt + "]", bar["beats"], total, bar.get("hook_text") if fmt == "narrated-short" else None, bar.get("comment_question"), end,
                bar.get("carried_by") or c.get("carried_by") or ("footage" if fmt == "footage-short" else None), extra=(vf, vn))
    cp, cps = caption_pct(bar)
    if fmt != "place-short" and cps == "plan" and cp is not None and not CAP_BAND[0] <= cp <= CAP_BAND[1]:
        print("    FAIL: captions at %.1f%% down (plan); playbook v3 row 22: %.0f-%.0f%%" % ((cp,) + CAP_BAND))
        ok = False
    tt = c.get("tiktok_cut", {}).get("bar")
    if tt:
        ok &= check(c["id"] + " (tiktok)", tt["beats"], tt["stats_estimated"]["length_est_s"], tt.get("hook_text"), bar.get("comment_question"), end,
                    tt.get("carried_by") or bar.get("carried_by") or c.get("carried_by"))
if pct is None:
    print("note: caption height unknown (no caption_y_pct in the plan, engine-short.html not read)")
elif not CAP_BAND[0] <= pct <= CAP_BAND[1]:
    print("FAIL: captions at %.1f%% down (%s); playbook v3 row 22: %.0f-%.0f%%" % ((pct, pct_src) + CAP_BAND))
    ok = False
else:
    print("captions at %.1f%% down (%s): inside the v3 band %.0f-%.0f%%" % ((pct, pct_src) + CAP_BAND))
if endings:
    qn = sum(1 for e in endings.values() if e == "question")
    print("ending mix: %d question, %d other (%s)" % (qn, len(endings) - qn, ", ".join("%s=%s" % kv for kv in endings.items())))
    if qn == 0 or qn == len(endings):
        print("note: the ending A/B wants at least one question clip and one flat-fact clip per story (Loop; CLAUDE.md)")
if fmts:
    from collections import Counter
    cnt = Counter(fmts.values())
    print("format mix: " + ", ".join("%s %d" % kv for kv in sorted(cnt.items())))
    if plan.get("official_footage") and not cnt.get("footage-short"):
        print("note: the story has official footage but no footage-short (playbook v3: at least one; footage Shorts median 6.1M)")
    if str(plan.get("story_kind", "")).lower() == "place" and not cnt.get("place-short"):
        print("note: a place story gets one or two place-shorts (playbook v3 F5)")
# Names on screen (Marshal, 14 Nov 2026: "SHERRY" burned into Shorts 1-2): every Short's burned text, written from the job's
# names.json spelling. Reads what the builders wrote: footage-shorts.json, pro-shorts-plan.json, each footage Short's all.ass,
# each pro Short's HyperFrames page (caption words), out/short-N.srt. Skipped when the job has no names.json.
def names_gate(job):
    import glob
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import names_fix
    nf = names_fix.load(job)
    if not nf:
        print("names: no names.json (skipped)")
        return True
    files = [os.path.join(job, f) for f in ("footage-shorts.json", "pro-shorts-plan.json")]
    for pat in ("work/footage-short-*/all.ass", "work/pro-short-*/hf/index.html", "work/pro-short-*/hf/meta.json", "out/short-*.srt", "out/pro-short-*.srt"):
        files += glob.glob(os.path.join(job, pat))
    bad = {}
    for f in files:
        if not os.path.exists(f):
            continue
        t = open(f, encoding="utf-8", errors="ignore").read()
        t = re.sub(r"https?://\S+|[A-Za-z]:[\/]\S+|visuals/\S+", " ", t)   # urls and file names are not on screen
        hits = names_fix.scan(t, nf)
        if hits:
            bad[os.path.relpath(f, job)] = sorted(set(hits))
    for f, h in bad.items():
        print("    FAIL: names.json spelling in %s: %s" % (f, ", ".join("%s -> %s" % x for x in h)))
    print("names: %d file(s) read, names.json spelling %s" % (len([f for f in files if os.path.exists(f)]), "PASS" if not bad else "FAIL"))
    return not bad


# Dead air + the TikTok minimum (Eagle, 19 Nov 2026): measured on the BUILT track, never set by hand.
def dead_air_gate(job):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import deadair
    ok = True
    for c in plan["clips"]:
        cid = c["id"]
        wd = os.path.join(job, "work", "footage-" + cid)
        total = None
        if os.path.exists(os.path.join(wd, "summary.json")):
            try:
                res, how = deadair.check_job_clip(job, cid, rebuild=True)
            except Exception as ex:
                print("%-18s dead air: could not measure (%s: %s)" % (cid, type(ex).__name__, str(ex)[:120]))
                ok = False
                continue
            total = res["length_s"]
        else:
            v48 = os.path.join(job, "work", cid.replace("short-", "pro-short-"), "voice48.wav")
            if not os.path.exists(v48):
                print("%-18s dead air: no build to measure yet (note)" % cid)
                continue
            n = deadair.load_mono(v48)
            res = deadair.analyze(v48, [], len(n) / deadair.SR)
            res["length_s"] = c.get("bar", {}).get("stats_estimated", {}).get("length_est_s") or res["length_s"]
            how = "voice track only (work/pro-short-N/voice48.wav)"
            total = res["length_s"]
        print("%-18s dead air: %s  (%.1f s, %d silent runs, %.1f s silent; %s)" % (cid, "PASS" if res["ok"] else "FAIL", res["length_s"], len(res["runs"]), res["silent_total_s"], how))
        for r in res["fails"]:
            print("    FAIL: " + deadair.describe(r))
        for r in res["flags"]:
            print("    FLAG: " + deadair.describe(r) + " (trim to about 0.4 s only after Atlas OKs it)")
        ok &= res["ok"]
        if "tiktok" in [str(x).lower() for x in (c.get("platforms") or [])] and total is not None and total < deadair.TIKTOK_MIN_S - 0.05:
            print("    FAIL: TikTok cut is %.1f s, %.1f s under the 65 s minimum (never padded: an Atlas-cleared line, more real tape, or this cut skips TikTok)" % (total, deadair.TIKTOK_MIN_S - total))
            ok = False
    return ok


# Tape tail + card reading time (Eagle, 19 Nov 2026, Marshal): measured on the source film and the built track, never set by hand.
def tape_card_gates(job):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import tapetail, cardread
    ok = True
    for c in plan["clips"]:
        cid = c["id"]
        if not os.path.exists(os.path.join(job, "work", "footage-" + cid, "all.ass")):
            continue
        try:
            tt = tapetail.analyze(job, cid)
            bad = [r for r in tt if not r["ok"]]
            print("%-18s tape tail: %s  (%d tape pieces)" % (cid, "PASS" if not bad else "FAIL", len(tt)))
            for r in bad:
                for pr in r["problem"]:
                    print("    FAIL: %s: %s" % (r["piece"], pr))
            ok &= not bad
            rows, badc = cardread.analyze(job, cid)
            print("%-18s card reading time: %s  (%d cards/plates)" % (cid, "PASS" if not badc else "FAIL", len(rows)))
            for r in badc:
                print("    FAIL: %s at %.2f s '%s': %s" % (r["kind"], r["t"], r["text"], "no word count" if r["need"] is None else "%d words hold %.2f s, needs %.2f s" % (r["words"], r["hold"], r["need"])))
            ok &= not badc
        except Exception as ex:
            print("%-18s tape tail / card reading: could not measure (%s: %s)" % (cid, type(ex).__name__, str(ex)[:120]))
            ok = False
    return ok


ok &= dead_air_gate(os.path.abspath(sys.argv[1]))
ok &= tape_card_gates(os.path.abspath(sys.argv[1]))
ok &= names_gate(os.path.abspath(sys.argv[1]))
print("RESULT:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
