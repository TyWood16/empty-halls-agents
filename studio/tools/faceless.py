"""Build a faceless documentary video for The Empty Halls from a narration script + licensed visuals.

  python studio/tools/faceless.py <job_dir> [--narrator phil] [--vertical short-1] [--preview] [--job <id>]

<job_dir> must contain:
  script.md      the narration script (format: content/scripts/*.md, "# Narration" with "## Chapter",
                 "[VISUAL: ...]" cue lines and paragraphs)
  visuals.json   {"blocks": {"<block index>": [shot, ...]}, "default": [shot, ...]}
                 a shot is {"image": "visuals/x.jpg", "credit": "Photo: Name, CC BY 4.0", "motion": "in|out|left|right|up|down"}
                 or {"card": "title|chapter|timeline|quote|map|doc", "title": "...", "sub": "...", "kicker": "..."}
                 Block indexes come from `--list` (each narration paragraph is one block).
Writes to <job_dir>/out/: video.mp4 (1920x1080, 30 fps), video.srt, timeline.json (block and chapter times),
and caches narration in <job_dir>/voice/ (one mp3 per paragraph, reused if the text didn't change).
--vertical short-N builds the "## Short N" section of the script as a 1080x1920 clip with burned-in captions
(out/short-N.mp4). --list prints the blocks so visuals.json can be written.
--revoice 13,21 --seed-bump voices only those blocks again with a new seed (after studio/tools/voice-qc.py flags a
hitch, misread or stutter in them); every other block stays cached. Attempts and seeds: voice/revoice.json.
Narrator ids come from channel/narrators.json. Loudness is finished at -16 LUFS by a sibling project's finish.mjs.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap

# Ty, 11 Nov 2026: "my PC is so laggy rn". Heavy team jobs run at below-normal priority on Windows; every ffmpeg,
# Whisper and voice process started from here inherits it, so Ty's own apps always come first.
if os.name == "nt":
    try:
        import ctypes
        (lambda k: (setattr(k.GetCurrentProcess, 'restype', ctypes.c_void_p), setattr(k.SetPriorityClass, 'argtypes', [ctypes.c_void_p, ctypes.c_uint32]), k.SetPriorityClass(k.GetCurrentProcess(), 0x00004000)))(ctypes.windll.kernel32)  # BELOW_NORMAL
    except Exception:
        pass

TEAM = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS = os.path.join(TEAM, "studio", "tools")
FONTS = os.path.join(TEAM, "studio", "assets", "fonts")
FINISH = "<VIDEO_TOOLS>/finish.mjs"
FPS = 30
# Ty, 11 Nov 2026, on the Forest Haven cut: "there is some dead spaces in the video". Every voiced line is
# trimmed (no lead/tail silence, pauses inside a sentence capped), and the gaps below stay short.
# Tightened again after Ty's "it brought it to an end in early 2017, it pauses for some reason at the end".
GAP = 0.20          # silence between paragraphs (s)
CHAPTER_GAP = 0.45  # extra silence before a new chapter (s)
TTS_PY = os.environ.get("TTS_PY", "<STUDIO_ROOT>/tts/venv/Scripts/python.exe")
# Silence trim per voiced line (ffmpeg 8's silenceremove only trimmed the start, so this measures it directly):
LEAD_KEEP = 0.04    # silence kept before the first word (s)
TAIL_KEEP = 0.10    # silence kept after the last word (s)
PAUSE_MAX = 0.40    # any pause inside a line longer than this is shortened to it (s). Was 0.18, which ran sentences
                    # together (Ty: "run-on sentences instead of pausing"); the voice tools now set the gaps themselves:
                    # ~0.12-0.16 s inside a sentence, ~0.30-0.38 s between sentences.
SILENT_DB = -45.0   # 10 ms windows quieter than this count as silence...
SILENT_REL = 30.0   # ...and so do windows this far below the line's typical speech level (slow word fade-outs)
# FLOW MODE (opt-in with --flow; 11 Nov 2026, Ty: "I need it flowing like a human, sometimes it just sounds
# robot-like"). Chatterbox voices 2-3 sentences per take with gaps chosen from the text, tighten() keeps pauses up to
# FLOW_PAUSE_MAX, and paragraphs are joined with flow_gap() instead of one fixed GAP. Without --flow nothing changes.
FLOW_PAUSE_MAX = 0.65
FLOW_EDGES = 0.12   # lead + tail tighten() already keeps at a join (s); subtracted so the heard gap matches flow_gap()
TURN_WORDS = ("but ", "so ", "yet ", "then ", "still ", "until ")


# PLAYBOOK v3 GAP PROFILES (13 Nov 2026, desk/notes.md "playbook v3 adopted", row 16 + D2). The profile follows the
# job's format (job.json "format"; FORMAT_GAP_PROFILE below), or --gap-profile.
#   short  (narrated-short, list-short, footage-short set-up lines; default for --vertical): 0.25-0.40 s between
#          sentences and paragraphs, never over 0.45 (22 faceless narrated winners: median 0.32; 43/48 Shorts under
#          0.45). Paragraph joins 0.28-0.36 s (0.38 before a turn or after a question); every pause inside a take is
#          capped at SHORT_PAUSE_MAX for every engine.
#   long   (narrated-long, evidence-led narrator blocks): 0.45-0.8 s varied by meaning, up to 0.9-1.0 s at a chapter
#          (16/43 winners at 0.45-0.8; median 0.52). Paragraph joins come from flow_gap() for EVERY engine (v2 used
#          them only in Chatterbox flow mode, so ElevenLabs long builds joined at ~0.34 s); pauses inside a take are
#          capped at LONG_PAUSE_MAX.
# A block with a "[turn]" line may hold its pauses up to TURN_PAUSE_MAX (long) / SHORT_TURN_PAUSE_MAX (Shorts): the
# growing staircase into a turn (v3: only on [turn]-marked lines). Markers [turn] [payoff] [chain] are never voiced.
SHORT_PAUSE_MAX = 0.35       # Ace 20 Nov 2026: was 0.40; shorts.md (Ty 19 Nov, no long pauses) caps every line gap at 0.35 s and check-shorts-bar fails over it
SHORT_TURN_PAUSE_MAX = 0.35  # Ace 20 Nov 2026: was 0.45; the same 0.35 dead-air limit applies at a turn
LONG_PAUSE_MAX = 0.65
TURN_PAUSE_MAX = 0.80
FORMATS = ("evidence-led", "narrated-long", "narrated-short", "footage-short", "place-short", "list-short")
FORMAT_GAP_PROFILE = {"evidence-led": "long", "narrated-long": "long", "narrated-short": "short",
                      "footage-short": "short", "place-short": "short", "list-short": "short"}
KEY_TAG = re.compile(r"\s*\[(?:turn|payoff|chain|near-miss|near_miss)\]\s*", re.I)   # 17 Nov: [near-miss] is a plan marker, never voiced


def short_gap(prev_text, next_text):
    """Heard silence between two Short paragraphs (playbook v3: 0.25-0.40 s, never over 0.45): 0.38 s before a turn or
    after a question, else about 0.32 s (+-0.04, so no two joins are machine-identical)."""
    if prev_text.rstrip().endswith("?") or strip_tags(next_text).lower().startswith(TURN_WORDS) or "[turn]" in (next_text or "").lower():
        return 0.33   # Eagle 23 Nov 2026 (Ace; Ty 19 Nov limit): was 0.38, which measured 0.38 s heard at a turn, over the 0.35 s cap
    return min(0.34, round(0.32 + (int(hashlib.sha1((prev_text + "|" + next_text).encode()).hexdigest()[:4], 16) / 65535 - 0.5) * 0.08, 3))   # Eagle 23 Nov 2026 (Marshal saw a 0.36 s join): never over 0.34 s, inside the 0.35 s cap


def flow_gap(prev_text, next_text, chapter_change):
    """Heard silence between two long-video paragraphs. 13 Nov 2026 ("sound human", desk/notes.md): the SAME table and
    bands deliver.py's vary_gaps uses inside a take (deliver.GAPS["long"]), a deterministic point inside the band: 0.95-1.00 s
    at a chapter, 0.80-1.00 after a [payoff] line, 0.72-0.90 before a [turn] line, 0.55-0.75 after a question, 0.42-0.68
    before But/So/Still/Yet/Now (joins use 0.40+ of the band), 0.15-0.38 when the next paragraph opens And/Then (or two
    short lines meet), else 0.40-0.65.
    Was: 0.90 chapter / 0.62 turn or question / 0.52 +-0.05 (v3 agent); backup faceless.before-human.py."""
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    from deliver import GAPS, gap_kind, jittered
    if chapter_change:
        return jittered(GAPS["long"]["chapter"], (prev_text or "")[-40:] + "|" + (next_text or "")[:40])
    split = lambda t: [x for x in re.split(r"(?<=[.!?])[\"'”’]?\s+", (t or "").strip()) if x.strip()]
    ps, ns = split(prev_text) or [""], split(next_text) or [""]
    tags = lambda x: [m.group(1).lower() for m in re.finditer(r"\[(turn|payoff|chain)\]", x, re.I)]
    pl, nf = ps[-1], ns[0]
    pc, nc = strip_tags(pl), strip_tags(nf)
    kind = gap_kind(pc, nc, tags(pl), tags(nf), len(pc.split()), len(nc.split()))
    lo, hi = GAPS["long"][kind]
    if kind in ("normal", "connect"):
        lo = max(lo, 0.40)   # a new paragraph is a new thought: joins sit in the upper part of the band (0.40+)
    return jittered((lo, hi), pc[-40:] + "|" + nc[:40], "long")


def gap_profile_for(job, choice, vertical):
    """Playbook v3: --gap-profile short/long as given; a format name maps through FORMAT_GAP_PROFILE; auto = short for a
    Short, else the job.json format's profile (long when the job names none)."""
    if choice in ("short", "long"):
        return choice
    if choice in FORMAT_GAP_PROFILE:
        return FORMAT_GAP_PROFILE[choice]
    if vertical:
        return "short"
    try:
        fmt = (json.load(open(os.path.join(job, "job.json"), encoding="utf-8")) or {}).get("format")
    except Exception:
        fmt = None
    return FORMAT_GAP_PROFILE.get(fmt, "long")


def tighten(src, dst, pause_max=None):
    """Trim a voiced line: short lead-in and tail, and no pause inside it longer than PAUSE_MAX (or pause_max)."""
    import numpy as np
    sr = 48000
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(pcm, dtype=np.float32)
    win = sr // 100
    n = len(x) // win
    if n == 0:
        shutil.copy(src, dst); return
    rms = np.sqrt(np.mean(x[: n * win].reshape(n, win) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    speech = db[db > SILENT_DB]
    floor = max(SILENT_DB, float(np.median(speech)) - SILENT_REL) if len(speech) else SILENT_DB
    loud = db > floor
    if not loud.any():
        shutil.copy(src, dst); return
    first, last = int(np.argmax(loud)), int(n - 1 - np.argmax(loud[::-1]))
    keep = []  # list of (start_sample, end_sample)
    a = max(0, first - int(LEAD_KEEP * 100)) * win
    i = first
    max_w, end_pad = int((pause_max or PAUSE_MAX) * 100), int(TAIL_KEEP * 100)
    while i <= last:
        if loud[i]:
            i += 1; continue
        j = i
        while j <= last and not loud[j]:
            j += 1
        if j - i > max_w:  # long pause: keep half the allowance on each side of the cut
            keep.append((a, (i + max_w // 2) * win)); a = (j - max_w // 2) * win
        i = j
    keep.append((a, min(len(x), (last + 1 + end_pad) * win)))
    y = np.concatenate([x[s:e] for s, e in keep])
    tmp = dst + ".part.f32"
    open(tmp, "wb").write(y.astype(np.float32).tobytes())
    run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", tmp, dst])
    os.remove(tmp)


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def dur(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]).stdout.strip())


# ---------------- script parsing ----------------
def parse_script(path):
    md = open(path, encoding="utf-8").read().replace("\r", "")
    fm = {}
    m = re.match(r"^---\n(.*?)\n---\n", md, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line and not line.startswith(" "):
                k, v = line.split(":", 1)
                fm[k.strip()] = v.strip()
        md = md[m.end():]
    sections = {}
    for part in re.split(r"^# ", md, flags=re.M):
        if part.strip():
            head, _, body = part.partition("\n")
            sections[head.strip().lower()] = body
    return fm, sections


def narration_blocks(body):
    """Paragraph blocks: [{chapter, cue, text}] in order. A cue applies to the paragraphs after it."""
    blocks, chapter, cue, beat, slots = [], "", "", 0.0, []
    for chunk in re.split(r"\n\s*\n", body):
        lines = [l.strip() for l in chunk.strip().splitlines() if l.strip()]
        text_lines = []
        for l in lines:
            if l.startswith("## "):
                chapter = l[3:].strip()
            elif re.match(r"^\[VISUAL:\s*EVIDENCE\b", l, re.I):
                # Evidence-led (Chip, 13 Nov 2026): a standalone EVIDENCE cue is a SLOT, not a picture cue. An official run
                # (its own sound, studio/tools/evidence.py) plays here, between the narrator block before and the one
                # after. It is not voiced and is not a block; it rides on the next block as `slots` (or on the last block
                # as `slots_after`), and timeline.json lists every slot.
                slots.append({"cue": l, "chapter": chapter,
                              "label": re.sub(r"^\[VISUAL:\s*EVIDENCE\s*", "", l, flags=re.I).split("|")[0].strip(" ]")})
            elif re.match(r"^\[VISUAL:", l, re.I):
                cue = l
            elif re.fullmatch(r"\[beat\]", l, re.I):
                beat += BEAT  # deliberate silence before the next paragraph (voice-direction playbook)
            elif re.fullmatch(r"\[[^\[\]]*\]", l):
                continue  # a note on its own line, e.g. [VERIFY: ...]; inline audio tags like "[whispers] The..." stay
            else:
                text_lines.append(l)
        if text_lines:
            text = " ".join(text_lines)
            text = re.sub(r"\[VERIFY:[^\]]*\]", "", text).strip()
            blocks.append({"chapter": chapter, "cue": cue, "text": text, "beat": beat})
            if slots:
                blocks[-1]["slots"] = slots
                slots = []
            beat = 0.0
    if slots and blocks:
        blocks[-1]["slots_after"] = slots
    return blocks


def slot_list(blocks):
    """Evidence slots in play order: [{k, before_block (index of the narrator block that follows, or null at the end),
    after_block (index of the block before it, or null at the start), label, chapter, cue}]. studio/tools/evidence.py
    reads this to splice each official run in at its cue (evidence-led format)."""
    out = []
    for i, b in enumerate(blocks):
        for s in b.get("slots", []):
            out.append({"k": len(out), "after_block": i - 1 if i > 0 else None, "before_block": i, **s})
        for s in b.get("slots_after", []):
            out.append({"k": len(out), "after_block": i, "before_block": None, **s})
    return out


def short_blocks(sections, name):
    body = sections.get("shorts", "")
    m = re.search(r"^## Short\s*%s\b.*?$(.*?)(?=^## |\Z)" % re.escape(name.split("-")[-1]), body, re.S | re.M | re.I)
    if not m:
        sys.exit(f"no '## Short {name}' section in the script")
    paras = [p.strip() for p in re.split(r"\n\s*\n", m.group(1)) if p.strip()]
    out, cue, beat = [], "", 0.0
    for p in paras:
        lines = [l.strip() for l in p.splitlines() if l.strip()]
        if any(re.fullmatch(r"\[beat\]", l, re.I) for l in lines):
            beat += BEAT
        txt = [re.sub(r"\[VERIFY:[^\]]*\]", "", l).strip() for l in lines if not re.fullmatch(r"\[[^\[\]]*\]", l)]
        txt = [l for l in txt if l]
        for l in lines:
            if re.match(r"^\[VISUAL:", l, re.I):
                cue = l
        if txt:
            out.append({"chapter": "Short", "cue": cue, "text": " ".join(txt), "beat": beat})
            beat = 0.0
    return out


# ---------------- narration ----------------
def narrator(name):
    j = json.load(open(os.path.join(TEAM, "channel", "narrators.json"), encoding="utf-8"))
    name = name or j["rotation"][0]
    n = j["narrators"].get(name)
    if not n:
        sys.exit(f"unknown narrator {name}; options: {', '.join(j['narrators'])}")
    return {"key": name, **n}


def tts_text(t):
    """What the voice reads (captions keep the original). Ty, 11 Nov 2026: "on words that should read straight
    there is a pause, like Washington ... DC". Commas that aren't real pauses come out."""
    t = re.sub(r",\s+(D\.?C\.?)(?=\W|$)", lambda m: " " + m.group(1), t)
    # Dates read straight through (Ty: "February 23rd ... 1976 ... the pause is between 23rd and 1976 and
    # then another pause after 76"): no comma after "Month day" or after a spelled-out year.
    months = "January|February|March|April|May|June|July|August|September|October|November|December"
    t = re.sub(r"\b((?:%s) [a-z]+(?:-[a-z]+)?)," % months, lambda m: m.group(1), t)
    num = ("and|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
           "seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand")
    t = re.sub(r"\b((?:nineteen|twenty|two thousand)(?:[ -](?:%s))+),(?=\s+(?!(?:%s)\b)\w)" % (num, num), lambda m: m.group(1), t)
    # Ty, 12 Nov 2026: the channel name came out raised and as "the HEMPTY Halls". Capitals make Chatterbox stress
    # it like a shouted title, so the voice reads it as plain lowercase words (captions keep the capitals).
    t = re.sub(r"\bthe empty halls\b", "the empty halls", t, flags=re.I)
    return t


# ElevenLabs v3 audio tags (desk/research/voice-direction-2026-11-11.md): "[serious tone] The guard let them in."
# The voice gets them (ElevenLabs only); captions, .srt and Shorts word captions never show them.
AUDIO_TAG = re.compile(r"\s*\[(?!VISUAL:|VERIFY:)[^\[\]()]{1,40}\](?!\()\s*", re.I)
PRON = re.compile(r"\[([^\[\]]+)\]\(/[^)]*/\)")  # Kokoro pronunciation links: [word](/phonemes/)
BEAT = 0.30  # seconds of silence for a [beat] line


def strip_tags(t):
    """Caption text: no audio tags, pronunciation links shown as the plain word."""
    t = PRON.sub(lambda m: m.group(1), t)
    t = AUDIO_TAG.sub(" ", t)
    return re.sub(r"\s{2,}", " ", t).strip()


def say_text(t, engine):
    """What the voice reads: tts_text fixes, and tags kept only for ElevenLabs (Kokoro would read them aloud).
    Playbook v2 script markers ([turn], [payoff], [chain]) are for the checks, never for any voice."""
    t = KEY_TAG.sub(" ", t).strip()
    t = tts_text(t)
    if engine != "elevenlabs":
        t = AUDIO_TAG.sub(" ", t)
        t = re.sub(r"\s{2,}", " ", t).strip()
    return t


def split_sentences(text):
    """Sentences of a paragraph (a sentence ends at . ! ? with an optional closing quote, before a capital, quote or tag)."""
    toks, out, cur = text.split(" "), [], []
    for k, t in enumerate(toks):
        cur.append(t)
        nxt = toks[k + 1] if k + 1 < len(toks) else ""
        if re.search(r'[.!?]["”]?$', t) and (not nxt or re.match(r'^[A-Z\["“]', nxt)):
            out.append(" ".join(cur)); cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def load_clip_gaps(job):
    """clip-gaps.json (Chip, 11 Nov 2026): public-record clips whose own sound plays while the narrator is silent.
    {"<block>": [{"after": <sentences read before the clip> | "end", "clip": "FEB-2.mp4", "pre": 0.3, "post": 0.3}]}
    The block is voiced in pieces and the clip's length is left as silence between them; timeline.json then carries
    the clip start time (blocks[i].gaps[k].t) so pro-look.py can mix the clip sound and show its picture there."""
    p = os.path.join(job, "clip-gaps.json")
    if not os.path.exists(p):
        return {}
    cfg = json.load(open(p, encoding="utf-8"))
    return {k: v for k, v in cfg.items() if not k.startswith("_")}


def plan_gap_parts(b, gaps, job):
    """Split a block's text at its clip gaps -> parts (text) and, for each gap, how many parts precede it."""
    sents = split_sentences(b["text"])
    cuts = []
    for g in gaps:
        n = len(sents) if g["after"] == "end" else int(g["after"])
        if not 0 < n <= len(sents):
            sys.exit(f"clip-gaps: block text has {len(sents)} sentences, gap says after {g['after']}: {b['text'][:60]}")
        cuts.append(n)
    if cuts != sorted(set(cuts)):
        sys.exit("clip-gaps: gaps of one block must be in order, one per sentence boundary")
    parts, last = [], 0
    for n in cuts + ([len(sents)] if cuts[-1] < len(sents) else []):
        parts.append(" ".join(sents[last:n])); last = n
    for g in gaps:
        f = os.path.join(job, "footage", "cuts", g["clip"])
        if not os.path.exists(f):
            sys.exit(f"clip-gaps: missing clip file {f}")
        g["_dur"] = dur(f)
    return parts, cuts


def assemble_gapped(b, gaps, cuts, parts_audio, out_wav):
    """Narration pieces with silence (the clip's length plus a short breath either side) between them -> one wav.
    Fills b['gaps'] with each clip's start offset inside the block."""
    import numpy as np
    sr = 48000
    def pcm(path):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, dtype=np.float32)
    chunks, t, b["gaps"], pi = [], 0.0, [], 0
    for gi, g in enumerate(gaps):
        x = pcm(parts_audio[pi]); pi += 1
        chunks.append(x); t += len(x) / sr
        trailing = (gi == len(gaps) - 1 and pi == len(parts_audio))
        pre = float(g.get("pre", 0.30)); post = float(g.get("post", 0.0 if trailing else 0.30))
        chunks.append(np.zeros(int(pre * sr), np.float32)); t += pre
        b["gaps"].append({"clip": g["clip"], "off": round(t, 3), "dur": round(g["_dur"], 3)})
        chunks.append(np.zeros(int((g["_dur"] + post) * sr), np.float32)); t += g["_dur"] + post
    if pi < len(parts_audio):
        x = pcm(parts_audio[pi]); chunks.append(x); t += len(x) / sr
    y = np.concatenate(chunks)
    tmp = out_wav + ".part.f32"
    open(tmp, "wb").write(y.astype(np.float32).tobytes())
    run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", tmp, out_wav])
    os.remove(tmp)


REVOICE_FILE = "revoice.json"  # <job>/voice/revoice.json: which texts were re-voiced with which seed (voice-qc loop)
FLOW_SEED = 11                 # the seed flow mode always used; a re-voice moves it by 100 per attempt


def revoice_key(said):
    """Key of a voiced text in voice/revoice.json (the exact text the voice reads, so Shorts with the same text
    reuse the re-voiced take too)."""
    return hashlib.sha1(said.encode("utf-8")).hexdigest()[:12]


def load_revoice(vdir):
    p = os.path.join(vdir, REVOICE_FILE)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def _take_path(vdir, prefix, vi, narr_id, said, n, seed):
    """Where the ElevenLabs take for (text, revoice attempt n, seed) lives (the same hash voice_blocks uses)."""
    tag = "" if (n == 0 and seed is None) else f"|rv{n}|seed{seed}"
    h = hashlib.sha1((narr_id + "|" + said + tag).encode()).hexdigest()[:10]
    return os.path.join(vdir, f"{prefix}{vi}-{h}.mp3")


def cached_takes(vdir, prefix, vi, narr_id, said, extra_seeds=()):
    """Every take of this exact text already on disk: the original (n 0, no seed) and (n, seed) pairs from the usual seed
    ladder 11, 111, 211 ... plus any seed in revoice.json. [{"n", "seed", "path"}]. No voicing, no credits."""
    seeds = sorted({11 + 100 * m for m in range(13)} | {int(x) for x in extra_seeds if x is not None})
    out, seen = [], set()
    for n, sd in [(0, None)] + [(n_, sd_) for n_ in range(1, 13) for sd_ in seeds]:
        p = _take_path(vdir, prefix, vi, narr_id, said, n, sd)
        if p not in seen and os.path.exists(p) and os.path.getsize(p) > 1000:
            seen.add(p)
            out.append({"n": n, "seed": sd, "path": p})
    return out


def pitch_ref_for(job, label):
    """The narration median (Hz) voice-qc measured on the last full run (voice/pitch-ref.json, or pitch-ref-short-N.json)."""
    p = os.path.join(job, "voice", "pitch-ref-%s.json" % label if str(label).startswith("short-") else "pitch-ref.json")
    try:
        return float(json.load(open(p, encoding="utf-8"))["median_hz"])
    except Exception:
        return None


def needs_falling(job, label, bi):
    """True when voice-qc's last run flagged a rising key line (hook, payoff, turn, closing; any Short line) in this block."""
    p = os.path.join(job, "voice-qc-%s.json" % label if str(label).startswith("short-") else "voice-qc.json")
    try:
        items = json.load(open(p, encoding="utf-8")).get("items", [])
    except Exception:
        return False
    return any(it.get("type") == "rising-key-line" and it.get("block") == bi for it in items)


def calmest_cached(job, vdir, prefix, vi, narr_id, said, cur, skip, label, bi, extra_seeds=(), pick_mode=False):
    """The calmest take of this text that is already on disk (Ty, 14 Nov 2026: the narrator's voice must stay the same pitch).
    Ranked by the worst 4 s window against the narration median (pitch_drift.take_score); never the take in use (cur) or one in
    skip. Re-voice mode: only a take within +-1.5 st in every window that (when voice-qc flagged a rising key line in this block)
    also ends falling; the swap is free. Pick mode (--calm-pick, best of the tries): the best take on disk, but only when it is
    at least 0.3 st calmer than the one in use. voice-qc re-checks every swapped-in take (word check, rising ends); a swap is not
    an attempt (it costs nothing), and a flagged swapped-in take goes into the entry's rejected list so it is never swapped in again.
    Returns {"n","seed","path","score","up","down"} or None."""
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    import pitch_drift as pd
    ref = pitch_ref_for(job, label)
    if not ref:
        return None
    cache = os.path.join(vdir, "pitch-cache.json")
    falling = needs_falling(job, label, bi)
    cur_score = None
    if pick_mode:
        cp = _take_path(vdir, prefix, vi, narr_id, said, cur[0], cur[1])
        if os.path.exists(cp):
            cur_score = pd.take_score(pd.take_profile(cp, cache), ref)
    best = None
    for c in cached_takes(vdir, prefix, vi, narr_id, said, extra_seeds):
        key = [c["n"], c["seed"]]
        if key == cur or key in skip:
            continue
        try:
            ent = pd.take_profile(c["path"], cache)
        except Exception:
            continue
        sc = pd.take_score(ent, ref)
        if sc is None:
            continue
        up, dn = pd.take_drift(ent, ref)
        if pick_mode:
            if cur_score is not None and sc > cur_score - 0.3:
                continue
        elif up > pd.CALM or dn <= -pd.UP_REVOICE or (falling and ent.get("end_move") is not None and ent["end_move"] >= RISE_KEY_ST):
            continue
        if best is None or sc < best["score"]:
            best = {**c, "score": round(sc, 2), "up": round(up, 2), "down": round(dn, 2)}
    return best


RISE_KEY_ST = 1.5  # voice-qc's key-line rise gate (semitones)


def voice_blocks(blocks, job, narr, prefix, flow=False, revoice=None, seed=None, label="", gap_profile="long", deliver=False,
                 calm_cached=True, calm_pick=None):
    """revoice: block indexes to voice again with a new seed (12 Nov 2026, Ty: "we need to catch stuff like that
    when going through all the timing of the videos"; studio/tools/voice-qc.py lists them). Each re-voiced text
    is recorded in voice/revoice.json with its attempt number and seed, and from then on its cache key carries
    that seed, so later builds keep the new take and every other block stays cached. No --revoice and no
    revoice.json = exactly the old behaviour.
    calm_cached (14 Nov 2026, Ty: "the narrators voice changes"): a re-voice first looks for a take of the same text that is
    already on disk, was never flagged and is calm (within +-1.5 st of the narration median in every 4 s window); it uses
    that one (free) and only voices a new seed when none exists. calm_pick: block numbers to set to the calmest take on
    disk, flagged or not (best of the tries; no voicing, no new attempt)."""
    vdir = os.path.join(job, "voice")
    os.makedirs(vdir, exist_ok=True)
    engine = narr.get("engine", "elevenlabs")
    todo = []
    rv = load_revoice(vdir)
    revoice = set(revoice or [])
    pickset = set(calm_pick or [])
    rv_changed = False
    # units: one per block, or one per piece for a block that has clip gaps
    units = []
    def sayfix(blk, t):  # what the voice reads for this block (pronounce.json, per block); captions keep the real spelling
        for a_, b_ in (blk.get("pron") or {}).items():
            t = re.sub(r"\b" + re.escape(a_), b_, t)
        return t
    for i, b in enumerate(blocks):
        if b.get("gapcfg"):
            parts, cuts = plan_gap_parts(b, b["gapcfg"], job)
            b["_cuts"] = cuts
            for j, ptxt in enumerate(parts):
                units.append({"text": ptxt, "say": sayfix(b, ptxt), "vi": f"{i:03d}p{j}", "owner": b, "j": j})
        else:
            units.append({"text": b["text"], "say": sayfix(b, b["text"]), "vi": f"{i:03d}", "owner": b, "j": None})
    bumped = {}  # revoice_key -> entry, so a text shared by two units is bumped once per run
    for u in units:
        b, i = u, u["vi"]
        said = say_text(b.get("say", b["text"]), engine)
        rk = revoice_key(said)
        bi = blocks.index(u["owner"])
        if bi in revoice or bi in pickset:
            if rk not in bumped:
                old = rv.get(rk, {})
                attempts = int(old.get("attempts", old.get("n", 0)))
                cur = [0, None] if (not old or old.get("orig")) else [int(old["n"]), old.get("seed")]
                rej = [list(x) for x in old.get("rejected", [])]  # takes voice-qc flagged while in use (entries before 14 Nov 2026 have none:
                                                                  # their earlier takes may be reused, voice-qc re-checks every swap)
                picked = [list(x) for x in old.get("picked", [])]
                if bi in revoice and cur not in rej:
                    rej.append(cur)  # voice-qc asked for a re-voice: the take in use was flagged
                pick = None
                if engine == "elevenlabs" and seed is None and (bi in pickset or calm_cached):
                    try:
                        pick = calmest_cached(job, vdir, prefix, u["vi"], narr["id"], said, cur, picked if bi in pickset else rej, label, bi,
                                              extra_seeds=[v.get("seed") for v in rv.values()], pick_mode=(bi in pickset))
                    except Exception as e:
                        print(f"  (calm-cached look failed for block {bi}: {type(e).__name__}: {e}; voicing a new seed)")
                where = sorted(set(old.get("where", [])) | {f"{label}#{bi}"})
                if pick:
                    ent = {"n": pick["n"], "seed": pick["seed"], "attempts": attempts, "rejected": rej,
                           "picked": picked + ([cur] if (bi in pickset and cur not in picked) else []),
                           "where": where, "text": said[:80],
                           "how": f"calmest take already on disk (worst window {pick['up']:+.1f}/{pick['down']:+.1f} st)"}
                    if pick["n"] == 0 and pick["seed"] is None:
                        ent["orig"] = True
                    bumped[rk] = rv[rk] = ent
                    rv_changed = True
                    print(f"  {'re-voice' if bi in revoice else 'calm-pick'} block {bi} ({u['vi']}): reused a calmer take already on disk "
                          f"(attempt {pick['n']}, seed {pick['seed']}, worst window {pick['up']:+.1f}/{pick['down']:+.1f} st): no credits spent")
                elif bi in pickset:
                    bumped[rk] = rv.get(rk) or {"unchanged": True}
                    print(f"  calm-pick block {bi} ({u['vi']}): no calmer take on disk (or no voice/pitch-ref.json yet: run voice-qc first)")
                else:
                    n = attempts + 1
                    while seed is None and os.path.exists(_take_path(vdir, prefix, u["vi"], narr["id"], said, n, FLOW_SEED + 100 * n)):
                        n += 1  # never "voice" a seed that is already on disk
                    s = seed if seed is not None else FLOW_SEED + 100 * n
                    bumped[rk] = rv[rk] = {"n": n, "seed": s, "attempts": attempts + 1, "rejected": rej, "picked": picked,
                                           "where": where, "text": said[:80]}
                    rv_changed = True
                    print(f"  re-voice block {bi} ({u['vi']}): attempt {attempts + 1}, seed {s}")
            else:
                if rk in rv:
                    rv[rk]["where"] = sorted(set(rv[rk].get("where", [])) | {f"{label}#{bi}"})
        in_use = rk in rv and not rv[rk].get("orig")
        u["seed"] = rv[rk]["seed"] if in_use else None
        rv_tag = f"|rv{rv[rk]['n']}|seed{rv[rk]['seed']}" if in_use else ""  # empty unless this text was re-voiced
        if engine == "kokoro":
            h = hashlib.sha1(f"kokoro2|{narr['voice']}|{narr.get('speed', 0.95)}|{said}{rv_tag}".encode()).hexdigest()[:10]
            f = os.path.join(vdir, f"{prefix}{i}-{h}.wav")
        elif engine == "chatterbox":  # our own voice with personality (Ty, 11 Nov 2026: "do a video with our new voice")
            key = f"cb2|{narr.get('ref')}|{narr.get('exaggeration', 0.8)}|{narr.get('cfg_weight', 0.35)}|{narr.get('post', '')}|{said}"
            if flow:
                key += "|flow1"
            key += rv_tag
            f = os.path.join(vdir, f"{prefix}{i}-{hashlib.sha1(key.encode()).hexdigest()[:10]}.wav")
        else:
            h = hashlib.sha1((narr["id"] + "|" + said + rv_tag).encode()).hexdigest()[:10]
            f = os.path.join(vdir, f"{prefix}{i}-{h}.mp3")
        b["raw"] = f
        if not os.path.exists(f) and engine == "chatterbox":
            # the same voice + settings + text is the same take: reuse it from the long video or another Short
            # (the hash covers the voice, the settings and the exact text; only the file-name prefix differs)
            import glob
            hh = os.path.basename(f).rsplit("-", 1)[1]
            for cand in glob.glob(os.path.join(vdir, "*-" + hh)):
                if os.path.getsize(cand) > 1000:
                    shutil.copyfile(cand, f)
                    print(f"  reused an identical take: {os.path.basename(cand)}")
                    break
        if not os.path.exists(f):
            todo.append({"text": said, "out": f, "seed": u["seed"]})
    if rv_changed:
        json.dump(rv, open(os.path.join(vdir, REVOICE_FILE), "w", encoding="utf-8"), indent=1)
        if engine == "kokoro":
            print("  note: Kokoro has no seed, so a re-voice reads the same way; respell or reword the line instead")
    seeds = sorted({t["seed"] for t in todo}, key=lambda x: -1 if x is None else x)
    todo = [{k: v for k, v in t.items() if k != "seed"} | {"_seed": t["seed"]} for t in todo]
    if todo and engine == "kokoro":
        todo = [{k: v for k, v in t.items() if k != "_seed"} for t in todo]
        jl = os.path.join(vdir, f"_todo-{os.getpid()}.json")  # one file per run: two voice jobs in one story collided on a shared _todo.json (12 Nov 2026)
        json.dump(todo, open(jl, "w", encoding="utf-8"))
        print(f"  narration: {len(todo)} lines with {narr.get('name', narr['key'])} (free, on this PC)")
        vpath = narr["voice"] if not narr["voice"].endswith(".pt") else os.path.join(TEAM, narr["voice"])
        run([TTS_PY, os.path.join(TOOLS, "kokoro-voice.py"), jl, "--voice", vpath, "--speed", str(narr.get("speed", 0.95)), "--lang", narr.get("lang", "a")])
        os.remove(jl)
    elif todo and engine == "chatterbox":
        for sd in seeds:  # one run per seed: normal lines keep the usual seed, re-voiced lines get theirs
            batch = [{k: v for k, v in t.items() if k != "_seed"} for t in todo if t["_seed"] == sd]
            jl = os.path.join(vdir, f"_todo-{os.getpid()}.json")  # one file per run: two voice jobs in one story collided on a shared _todo.json (12 Nov 2026)
            json.dump(batch, open(jl, "w", encoding="utf-8"))
            print(f"  narration: {len(batch)} lines with {narr.get('name', narr['key'])} (Chatterbox, free, on this PC; ~30-60 s a line)"
                  + (f", seed {sd}" if sd is not None else ""))
            cmd = [TTS_PY, os.path.join(TOOLS, "chatterbox-voice.py"), jl, "--exaggeration", str(narr.get("exaggeration", 0.8)),
                   "--cfg-weight", str(narr.get("cfg_weight", 0.35))]
            if narr.get("ref"):
                cmd += ["--ref", narr["ref"] if os.path.isabs(narr["ref"]) else os.path.join(TEAM, narr["ref"])]
            if narr.get("post"):
                cmd += ["--post", narr["post"]]
            if flow:
                cmd += ["--chunk-sentences", "3", "--chunk-chars", "220", "--pause-in", "0.45", "--gaps", "natural",
                        "--seed", str(sd if sd is not None else FLOW_SEED)]
                if narr.get("post"):
                    cmd += ["--post-light"]
            elif sd is not None:
                cmd += ["--seed", str(sd)]
            run(cmd)
            os.remove(jl)
    elif todo:
        for n, it in enumerate(todo, 1):
            print(f"  narration {n}/{len(todo)} (ElevenLabs)")
            cmd = ["node", os.path.join(TOOLS, "voice.mjs"), it["text"], it["out"], "--voice", narr["id"]]
            if narr.get("stability") is not None:
                cmd += ["--stability", str(narr["stability"])]
            if it.get("_seed") is not None:  # 13 Nov 2026 (Ace): a re-voiced ElevenLabs line gets its own seed (voice.mjs --seed)
                cmd += ["--seed", str(it["_seed"])]
            run(cmd)
    for u in units:
        turn = bool(re.search(r"\[turn\]", u["owner"].get("text", ""), re.I))
        if gap_profile == "short":
            cap, tag = (SHORT_TURN_PAUSE_MAX if turn else SHORT_PAUSE_MAX), (".short-turn" if turn else ".short")
        else:  # playbook v3: the long profile caps every engine at LONG_PAUSE_MAX (v2 left non-flow takes at PAUSE_MAX 0.40)
            cap, tag = (TURN_PAUSE_MAX if turn else (FLOW_PAUSE_MAX if flow else LONG_PAUSE_MAX)), (".turn" if turn else ("" if flow else ".v3long"))
        tight = u["raw"].rsplit(".", 1)[0] + (".flow" if flow else "") + tag + ".tight.wav"
        if not os.path.exists(tight):
            tighten(u["raw"], tight, cap)
        u["audio"] = tight
        if deliver:
            # 13 Nov 2026 (Ace): playbook v3 delivery on [payoff] / [turn] units of long videos (deliver_pass.py -> deliver.py).
            # Units without a marker are untouched; a failure stops the build (no silent fallback to the undelivered take).
            if TOOLS not in sys.path:
                sys.path.insert(0, TOOLS)
            import deliver_pass
            try:
                d = deliver_pass.deliver_unit(tight, u.get("say", u["text"]), label=f"{label}#{u['vi']}")
            except deliver_pass.DeliverError as e:
                sys.exit(f"deliver pass failed (unit {u['vi']}): {e}")
            if d:
                u["audio"] = d["audio"]
                u["delivered"] = d
                print(f"  delivered unit {u['vi']}: {len(d['marks'])} mark(s), {d['in_s']} s -> {d['out_s']} s"
                      f"{' (cached)' if d['cached'] else ' (Whisper %.0f s, deliver %.0f s)' % (d['whisper_s'], d['deliver_s'])}")
        u["dur"] = dur(u["audio"])
    if deliver:
        dl = [u["delivered"] for u in units if u.get("delivered")]
        summ = {"label": label, "gap_profile": gap_profile, "units": len(units), "delivered": len(dl),
                "cached": sum(1 for d in dl if d["cached"]), "whisper_s": round(sum(d["whisper_s"] or 0 for d in dl), 1),
                "deliver_s": round(sum(d["deliver_s"] or 0 for d in dl), 1),
                "added_s": round(sum((d["out_s"] or 0) - (d["in_s"] or 0) for d in dl), 2),
                "items": [{"unit": u["vi"], "audio": u["delivered"]["audio"], "report": u["delivered"]["report"], "cached": u["delivered"]["cached"],
                           "in_s": u["delivered"]["in_s"], "out_s": u["delivered"]["out_s"], "marks": u["delivered"]["marks"],
                           "notes": u["delivered"]["notes"]} for u in units if u.get("delivered")]}
        json.dump(summ, open(os.path.join(vdir, f"delivered-{label}.json"), "w", encoding="utf-8"), indent=1)
        print(f"  delivery pass: {summ['delivered']} of {summ['units']} units delivered ({summ['cached']} cached), "
              f"Whisper {summ['whisper_s']} s, deliver {summ['deliver_s']} s, +{summ['added_s']} s of narration -> voice/delivered-{label}.json")
    for b in blocks:
        mine = [u for u in units if u["owner"] is b]
        if b.get("gapcfg"):
            pieces = [u["audio"] for u in sorted(mine, key=lambda u: u["j"])]
            out_wav = os.path.join(vdir, f"{prefix}{os.path.basename(pieces[0]).split('p0')[0]}-gapped-" + hashlib.sha1("|".join(os.path.basename(x) for x in pieces).encode()).hexdigest()[:8] + ".wav")
            assemble_gapped(b, b["gapcfg"], b["_cuts"], pieces, out_wav)
            b["audio"] = out_wav
            b["dur"] = dur(out_wav)
            b["raw"] = pieces[0]
        else:
            b["audio"], b["dur"], b["raw"] = mine[0]["audio"], mine[0]["dur"], mine[0]["raw"]


# ---------------- cards ----------------
CARD_HTML = """<!doctype html><html><head><meta charset="utf-8"><style>
@font-face {{ font-family: Cormorant; src: url("file:///{fonts}/CormorantGaramond.ttf"); }}
html,body {{ margin:0; width:{w}px; height:{h}px; overflow:hidden; background:#0b120f; }}
body {{ display:flex; flex-direction:column; justify-content:center; align-items:center; text-align:center; color:#eef4e6; font-family:Cormorant, Georgia, serif;
  background: radial-gradient(ellipse 60% 55% at 50% 45%, rgba(214,235,214,.10), transparent 70%), #0b120f; }}
.k {{ font-size:{k}px; letter-spacing:.35em; text-transform:uppercase; color:#9db3a3; margin-bottom:{gap}px; max-width:86%; line-height:1.4; }}
.t {{ font-size:{t}px; line-height:1.05; font-weight:600; max-width:85%; }}
.bar {{ width:{bar}px; height:4px; background:#b5522f; margin:{gap}px auto; }}
.s {{ font-size:{s}px; font-style:italic; color:#c9d6c6; max-width:78%; line-height:1.3; }}
.doc {{ font-family: 'Courier New', monospace; font-size:{s}px; color:#e9e2cf; background:#1a1c17; border:1px solid #3b4237; padding:{gap}px {gap2}px; max-width:75%; line-height:1.45; text-align:left; }}
</style></head><body>{inner}</body></html>"""


def card_png(shot, out, w, h):
    v = w < h
    sz = dict(w=w, h=h, k=34 if not v else 40, t=118 if not v else 104, s=46 if not v else 50, gap=28, gap2=40, bar=120,
              fonts=FONTS.replace("\\", "/"))
    kind = shot.get("card", "title")
    esc = lambda x: (x or "").replace("&", "&amp;").replace("<", "&lt;")
    if kind == "doc":
        inner = (f'<div class="k">{esc(shot.get("kicker", "From the record"))}</div>'
                 f'<div class="doc">{esc(shot.get("title", ""))}</div>'
                 + (f'<div class="s" style="margin-top:28px">{esc(shot.get("sub"))}</div>' if shot.get("sub") else ""))
    else:
        inner = ((f'<div class="k">{esc(shot.get("kicker"))}</div>' if shot.get("kicker") else "")
                 + f'<div class="t">{esc(shot.get("title", ""))}</div>'
                 + ('<div class="bar"></div>' if shot.get("sub") else "")
                 + (f'<div class="s">{esc(shot.get("sub"))}</div>' if shot.get("sub") else ""))
    html = out[:-4] + ".html"
    open(html, "w", encoding="utf-8").write(CARD_HTML.format(inner=inner, **sz))
    run(["node", os.path.join(TOOLS, "render-html.mjs"), html, out, str(w), str(h)])
    return out


# Ty, 11 Nov 2026: "you don't need to give credit in the video to the pictures, only in the bio" (the description).
# So photographer credits stay in visuals.json / the description only. What still shows on screen is an honesty
# label when a picture is NOT the real place/person, or is generated: "Illustrative", "Reconstruction", etc.
LABEL_WORDS = ("illustrative", "reconstruction", "ai-generated", "ai generated", "comparable", "not the actual", "dramatization")


def screen_label(credit):
    """The part of a credit that must stay on screen (honesty label), or '' for a plain photo credit."""
    c = (credit or "").strip()
    if not any(w in c.lower() for w in LABEL_WORDS):
        return ""
    first = re.split(r"\.\s+|\s+Photo:", c)[0].strip().rstrip(".")  # just the label sentence, e.g. "Illustrative, not Forest Haven"
    return first


def credit_png(text, out, w):
    """On-screen photo credit, bottom-right. Wraps to two lines when it would not fit the frame width
    (Shorts render shots at 1440x1080, so a long credit used to run off the edge)."""
    from PIL import Image, ImageDraw, ImageFont
    f = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 22 if w >= 1920 else 30)
    maxw = w - 48 - 24
    lines, cur = [], ""
    for wd in text.split():
        t = (cur + " " + wd).strip()
        if cur and f.getlength(t) > maxw:
            lines.append(cur); cur = wd
        else:
            cur = t
    lines.append(cur)
    lh = f.size + 6
    tw = int(max(f.getlength(l) for l in lines)) + 24
    im = Image.new("RGBA", (tw, lh * len(lines) + 12), (0, 0, 0, 120))
    d = ImageDraw.Draw(im)
    for i, l in enumerate(lines):
        d.text((12, 6 + i * lh), l, font=f, fill=(235, 235, 225, 230))
    im.save(out)
    return out


# ---------------- shots ----------------
MOTIONS = ["in", "right", "out", "left", "in", "up"]


def render_clip(shot, seconds, out, w, h, job):
    """A moving-footage shot: {"video": "visuals/x.mp4", "start": 3.0, "credit": "...", "speed": 1.0}.
    Fills the frame (cover crop), loops if the clip is shorter than the shot, plays at `speed`
    (0.5 = half speed, nice for drone/fly-over footage). No audio is used from clips."""
    frames = max(1, round(seconds * FPS))
    src = shot["video"] if os.path.isabs(shot["video"]) else os.path.join(job, shot["video"])
    sp = float(shot.get("speed", 1.0))
    vf = (f"setpts=PTS/{sp},scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},fps={FPS},format=yuv420p")
    inputs = ["-stream_loop", "-1", "-ss", str(shot.get("start", 0)), "-i", src]
    if screen_label(shot.get("credit")):
        cp = credit_png(screen_label(shot["credit"]), out[:-4] + "-credit.png", w)
        cmd = ["ffmpeg", "-v", "error", "-y", *inputs, "-i", cp, "-filter_complex", f"[0:v]{vf}[b];[b][1:v]overlay=W-w-24:H-h-24[v]", "-map", "[v]"]
    else:
        cmd = ["ffmpeg", "-v", "error", "-y", *inputs, "-vf", vf]
    cmd += ["-an", "-frames:v", str(frames), "-r", str(FPS), "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "20", "-pix_fmt", "yuv420p", out]
    run(cmd)
    return frames / FPS


def render_shot(shot, seconds, out, w, h, idx, job):
    if shot.get("video"):
        return render_clip(shot, seconds, out, w, h, job)
    frames = max(1, round(seconds * FPS))
    src = shot.get("image")
    if shot.get("card"):
        src = card_png(shot, out[:-4] + "-card.png", w, h)
        motion = shot.get("motion", "in")
        zmax = 1.04
    else:
        src = src if os.path.isabs(src) else os.path.join(job, src)
        motion = shot.get("motion", MOTIONS[idx % len(MOTIONS)])
        zmax = 1.15
    # Cover the frame at 2x, then a slow zoompan (2x canvas keeps the motion smooth).
    W2, H2 = w * 2, h * 2
    z_in = f"min(1+({zmax}-1)*on/{frames},{zmax})"
    z_out = f"max({zmax}-({zmax}-1)*on/{frames},1)"
    pan = f"{zmax}"
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if motion == "in":
        z, x, y = z_in, cx, cy
    elif motion == "out":
        z, x, y = z_out, cx, cy
    elif motion in ("left", "right"):
        z, y = pan, cy
        x = f"(iw-iw/zoom)*on/{frames}" if motion == "right" else f"(iw-iw/zoom)*(1-on/{frames})"
    else:
        z, x = pan, cx
        y = f"(ih-ih/zoom)*on/{frames}" if motion == "down" else f"(ih-ih/zoom)*(1-on/{frames})"
    vf = (f"scale={W2}:{H2}:force_original_aspect_ratio=increase:flags=lanczos,crop={W2}:{H2},"
          f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={FPS},format=yuv420p")
    inputs = ["-loop", "1", "-framerate", str(FPS), "-t", f"{frames / FPS:.3f}", "-i", src]
    if screen_label(shot.get("credit")):
        cp = credit_png(screen_label(shot["credit"]), out[:-4] + "-credit.png", w)
        inputs += ["-i", cp]
        fc = f"[0:v]{vf}[b];[b][1:v]overlay=W-w-24:H-h-24[v]"
        cmd = ["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", fc, "-map", "[v]"]
    else:
        cmd = ["ffmpeg", "-v", "error", "-y", *inputs, "-vf", vf]
    cmd += ["-frames:v", str(frames), "-r", str(FPS), "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "20", "-pix_fmt", "yuv420p", out]
    run(cmd)
    return frames / FPS


PIC_OFF = -160  # vertical: picture centre offset from the middle of the frame (job's vertical.json "pic_off" overrides)
HOOK_MARGIN_V = 120  # vertical: hook box distance from the top (job's vertical.json "hook_margin_v" overrides)


def vertical_wrap(shot_mp4, out):
    """Turn a 16:9 shot into 9:16: blurred fill behind, the picture centred (shots are rendered 1920x1080 first)."""
    fc = (f"[0:v]split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=30,eq=brightness=-0.15[bg];"
          "[b]crop=ih*4/3:ih,scale=1080:-2[fg];[bg][fg]" + f"overlay=0:(H-h)/2{PIC_OFF:+d}[v]")
    run(["ffmpeg", "-v", "error", "-y", "-i", shot_mp4, "-filter_complex", fc, "-map", "[v]", "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "20", out])


# ---------------- captions ----------------
def srt_time(t):
    h, r = divmod(max(0, t), 3600)
    m, s = divmod(r, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int(round((s % 1) * 1000)):03d}"


def caption_chunks(blocks, max_chars):
    """Split each block's text into caption lines timed by character share of the block's audio.
    Breaks at sentence ends (and commas once a line is half full); a phrase longer than one line is
    split into even parts, so no lone word like "Haven." flashes by on its own."""
    import math
    out = []
    for b in blocks:
        phrases, cur = [], []
        for wd in strip_tags(b["text"]).split():
            cur.append(wd)
            if re.search(r"[.!?]$", wd) or (re.search(r"[,;:]$", wd) and len(" ".join(cur)) >= max_chars * 0.5):
                phrases.append(cur); cur = []
        if cur:
            phrases.append(cur)
        chunks = []
        for ph in phrases:
            text = " ".join(ph)
            n = math.ceil(len(text) / max_chars)
            if n <= 1:
                chunks.append(text); continue
            target, part = len(text) / n, []
            for wd in ph:
                if part and len(" ".join(part)) >= target * 0.92 and len(chunks) < 10**6:
                    chunks.append(" ".join(part)); part = []
                part.append(wd)
            if part:
                chunks.append(" ".join(part))
        # fold tiny leftovers ("DC.", "May.") into the line before (or after) so nothing flashes by
        merged = []
        for c in chunks:
            if merged and len(c) < 14 and len(merged[-1]) + 1 + len(c) <= max_chars * 1.25:
                merged[-1] += " " + c
            else:
                merged.append(c)
        if len(merged) > 1 and len(merged[0]) < 14 and len(merged[0]) + 1 + len(merged[1]) <= max_chars * 1.25:
            merged[1] = merged[0] + " " + merged[1]
            merged.pop(0)
        chunks = merged
        total = sum(len(c) for c in chunks) or 1
        t = b["start"]
        for c in chunks:
            d = b["dur"] * len(c) / total
            out.append((t, t + d, c))
            t += d
    return out


# Caption looks. Shorts: big, mid-screen. Long videos (Ty, 11 Nov 2026: "We need captions?"):
# one line, bottom center, sitting above the photo credit strip.
SHORT_CAPTION = "Style: C,Montserrat,64,&H00F0F4EE,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,5,2,2,70,70,520,1"
LONG_CAPTION = "Style: C,Montserrat,58,&H00F4F6F2,&H00FFFFFF,&H00000000,&HA0000000,1,0,0,0,100,100,0.5,0,1,4,2,2,160,160,74,1"
LONG_CAPTION_CHARS = 44


def ass_file(chunks, path, w, h, style=SHORT_CAPTION):
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "", "[V4+ Styles]",
             "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
             style,
             "", "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text"]
    at = lambda t: f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"
    for a, b, t in chunks:
        lines.append(f"Dialogue: 0,{at(a)},{at(b)},C,,0,0,0,,{t}")
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")


def ffp(p):
    return p.replace("\\", "/").replace(":", "\\:")


def burn_captions(job):
    """Burn long-video captions into an already finished out/video.mp4, using its timeline. Audio is copied untouched."""
    out = os.path.join(job, "out")
    tl = json.load(open(os.path.join(out, "video.timeline.json"), encoding="utf-8"))
    src, clean = os.path.join(out, "video.mp4"), os.path.join(out, "video-clean.mp4")
    if not os.path.exists(clean):
        os.replace(src, clean)
    ass = os.path.join(out, "captions.ass")
    ass_file(caption_chunks(tl["blocks"], LONG_CAPTION_CHARS), ass, 1920, 1080, LONG_CAPTION)
    tmpv = os.path.join(out, "video.captioning.mp4")
    run(["ffmpeg", "-v", "error", "-y", "-i", clean, "-vf", f"subtitles='{ffp(ass)}':fontsdir='{ffp(FONTS)}'",
         "-map", "0:v", "-map", "0:a", "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19", "-c:a", "copy", "-movflags", "+faststart", tmpv])
    os.replace(tmpv, src)
    print(f"captions burned -> {src} (clean copy: {clean})")
    return 0


# ---------------- Shorts captions + hook (Ty, 11 Nov 2026) ----------------
# "Make sure the shorts have really attractive captions, search only the best TikTok captions, and then make sure
# it has a hook as well, I don't see a hook." What wins on TikTok/Shorts (2026 caption-tool roundups, see notes):
# word-by-word captions with the spoken word highlighted, bold, high contrast, 1-3 words at a time, lower-middle
# of the frame; plus an on-screen text hook from the first frame.
# Layout (vertical_wrap puts the 4:3 picture at y 395-1205): hook box in the top band, captions just under the picture.
HOOK_STYLE = "Style: Hook,Anton,116,&H00101010,&H00FFFFFF,&H00FFFFFF,&H64000000,0,0,0,0,100,100,1,0,3,24,0,8,60,60,120,1"
CAP_STYLE = "Style: Cap,Montserrat,104,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,100,100,1,0,1,8,3,2,50,50,610,1"  # baseline ~68% down (hooks research: top Shorts put captions 55-72% down)
HILITE = "&H0000D4FF&"   # yellow (#FFD400) for the word being spoken
CAP_MAX_WORDS, CAP_MAX_CHARS = 3, 18
NO_ACCENT = {"shot", "shoot", "shoots", "shooting", "shootings", "kill", "killed", "killing", "killer", "died", "dead", "death", "murder", "murdered", "gun", "bomb", "bombs", "explosion", "exploded", "blast"}


def _norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def word_times(voice_wav, blocks, tmp):
    """[(word, start, end)] for every script word. Times come from local Whisper (word timestamps) aligned to the
    script, so the captions show the script's spelling; words Whisper wrote differently (numbers) are interpolated."""
    script = []  # (word, block index)
    for bi, b in enumerate(blocks):
        script += [(w, bi) for w in strip_tags(b["text"]).split()]
    out_json = os.path.join(tmp, "words.json")
    heard = []
    try:
        import hashlib as _hl  # 13 Nov 2026: the voice-only pass and the full build make the same narration: transcribe it once
        _sha = _hl.sha1(open(voice_wav, "rb").read()).hexdigest()
        _side = out_json + ".sha"
        if os.path.exists(out_json) and os.path.exists(_side) and open(_side).read().strip() == _sha:
            print("  word timing: reusing the transcript of the identical narration")
        else:
            run([sys.executable, "<VIDEO_TOOLS>/transcribe-local.py", voice_wav, "--output", out_json,
                 "--model", "large-v3", "--language", "en"])
            open(_side, "w").write(_sha)
        heard = [w for w in json.load(open(out_json, encoding="utf-8")).get("words", []) if w.get("type", "word") == "word"]
    except Exception as e:  # no Whisper: fall back to timing by word length
        print(f"  word timing: Whisper unavailable ({str(e)[:80]}), spreading words by length")
        heard = []
    import difflib
    times = [None] * len(script)
    if heard:
        A, B = [_norm(w) for w, _ in script], [_norm(h["text"]) for h in heard]
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, A, B, autojunk=False).get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    times[i1 + k] = (heard[j1 + k]["start"], heard[j1 + k]["end"])
    # fill gaps: within each block, spread unknown words between the known neighbours (or the block's edges) by length
    for bi, b in enumerate(blocks):
        idx = [i for i, (_, x) in enumerate(script) if x == bi]
        if not idx:
            continue
        lo_t, hi_t = b["start"], b["start"] + b["dur"]
        k = 0
        while k < len(idx):
            if times[idx[k]] is not None:
                k += 1; continue
            j = k
            while j < len(idx) and times[idx[j]] is None:
                j += 1
            t0 = times[idx[k - 1]][1] if k > 0 else lo_t
            t1 = times[idx[j]][0] if j < len(idx) else hi_t
            run_words = idx[k:j]
            total = sum(len(script[i][0]) + 1 for i in run_words) or 1
            t = t0
            for i in run_words:
                d = (t1 - t0) * (len(script[i][0]) + 1) / total
                times[i] = (t, t + d); t += d
            k = j
    return [(w, s, e) for (w, _), (s, e) in zip(script, times)]


def short_hook(job, name):
    """The on-screen hook for this Short, from shorts.json (Birdie/Eagle): 'onscreen_hook' or 'hook'."""
    p = os.path.join(job, "shorts.json")
    if not os.path.exists(p):
        return ""
    data = json.load(open(p, encoding="utf-8"))
    items = data if isinstance(data, list) else data.get("shorts", [])
    for it in items:
        stem = re.sub(r"-v\d+$", "", re.sub(r"^pro-", "", os.path.basename(str(it.get("file", "")).replace("\\", "/"))[:-4])) if str(it.get("file", "")).endswith(".mp4") else ""
        if stem == name or it.get("id") == name:   # also finds the swapped-in cut (pro-short-N-v2.mp4)
            return (it.get("onscreen_hook") or it.get("hook") or "").strip()
    return ""


_ONES = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
         "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
         "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9,
        "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14, "fifteenth": 15, "sixteenth": 16,
        "seventeenth": 17, "eighteenth": 18, "nineteenth": 19, "twentieth": 20, "thirtieth": 30}
_SCALE = {"hundred": 100, "thousand": 1000, "million": 1000000, "billion": 1000000000}


def _numparts(word):
    """'seventy-six,' -> (['seventy','six'], ','); None if not a number word."""
    m = re.match(r"^([A-Za-z-]+)([^A-Za-z]*)$", word)
    if not m:
        return None
    parts = m.group(1).lower().split("-")
    ok = all(x in _ONES or x in _TENS or x in _ORD or x in _SCALE or x == "and" for x in parts)
    return (parts, m.group(2)) if ok else None


def _to_number(tokens):
    """Spoken number words -> digits. Years like 'nineteen seventy-six' -> '1976'; 'twenty-third' -> '23rd'."""
    t = [x for x in tokens if x != "and"]
    ordinal = t[-1] in _ORD
    def val(xs):
        total, cur = 0, 0
        for x in xs:
            if x in _ONES: cur += _ONES[x]
            elif x in _TENS: cur += _TENS[x]
            elif x in _ORD: cur += _ORD[x]
            elif x == "hundred": cur = max(cur, 1) * 100
            else: total += max(cur, 1) * _SCALE[x]; cur = 0
        return total + cur
    # clock time: an hour word (one..twelve) followed by minutes 20-59 -> "1:24", "12:49" (Loop, 11 Nov 2026:
    # "one twenty-four" used to show as "25"). Years never start with one..twelve, so they don't collide.
    hours = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]
    if (not ordinal and not any(x in _SCALE for x in t) and 2 <= len(t) <= 3 and t[0] in hours
            and t[1] in _TENS and _TENS[t[1]] <= 50 and (len(t) == 2 or (t[2] in _ONES and _ONES[t[2]] < 10))):
        return f"{hours.index(t[0]) + 1}:{val(t[1:]):02d}"
    # "four fifteen" -> 4:15 (Marshal, 14 Nov 2026: the caption read "AT 19"); an hour word plus a teen, no scale word
    if (not ordinal and len(t) == 2 and t[0] in hours and t[1] in _ONES and 10 <= _ONES[t[1]] <= 19):
        return f"{hours.index(t[0]) + 1}:{_ONES[t[1]]:02d}"
    # year pattern: 'nineteen'..'ninety-nine' followed by a 1-99 pair, no scale words
    if not ordinal and not any(x in _SCALE for x in t) and len(t) >= 2 and t[0] in _ONES and t[0] not in ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "zero", "ten") and t[1] in _TENS:
        n = val(t[:1]) * 100 + val(t[1:])
    elif not ordinal and not any(x in _SCALE for x in t) and len(t) >= 2 and t[0] == "twenty" and t[1] in _TENS:
        n = val(t[:1]) * 100 + val(t[1:])  # 'twenty twenty-four' -> 2024 (was shown as 44; found by the skills-kit tests)
    elif not ordinal and len(t) >= 2 and t[0] in _TENS and len(t) >= 3 and t[1] in _ONES and t[2] in _TENS:
        n = val(t[:2]) * 100 + val(t[2:])  # 'twenty sixteen' style is t[0] tens + t[1] teen
    elif not ordinal and len(t) == 2 and t[0] in _TENS and t[1] in _ONES and _ONES[t[1]] >= 10:
        n = _TENS[t[0]] * 100 + _ONES[t[1]]  # 'twenty seventeen' -> 2017
    else:
        n = val(t)
    if t[-1] in ("million", "billion") and not ordinal:
        unit = 1000000 if t[-1] == "million" else 1000000000
        return f"{n / unit:g} {t[-1].upper()}"
    s = f"{n:,}" if n >= 10000 else str(n)
    if ordinal:
        s += "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return s


def digits_for_captions(words):
    """Merge runs of spoken number words into one caption token shown as digits, keeping their timing."""
    out, i = [], 0
    while i < len(words):
        np_ = _numparts(words[i][0])
        if not np_ or np_[0] == ["and"]:
            out.append(words[i]); i += 1; continue
        toks, j, tail = [], i, ""
        while j < len(words):
            q = _numparts(words[j][0])
            if not q:
                break
            # 'and' only joins inside one number after a scale word ('two thousand and one'), never two numbers
            if q[0] == ["and"] and not (toks and toks[-1] in _SCALE and j + 1 < len(words) and _numparts(words[j + 1][0])):
                break
            if toks and toks[-1] in _ORD:  # an ordinal ends a number: 'twenty-third | nineteen seventy-six'
                break
            toks += q[0]; tail = q[1]; j += 1
            if tail:  # punctuation ends the number
                break
        if toks == ["nine", "one", "one"]:  # 'nine-one-one' is 911, not 11 (found building The Perfect Neighbor Shorts, 11 Nov 2026)
            out.append(("911" + tail, words[i][1], words[j - 1][2]))
            i = j
            continue
        if len(toks) == 1 and (toks[0] in _SCALE or (toks[0] in _ONES and _ONES[toks[0]] < 10)):  # 'no one.' / 'Remember that one.' stay words (a trailing . used to make them '1')
            out.append(words[i]); i += 1; continue  # leave small words like 'one', 'two' as words
        out.append((_to_number(toks) + tail, words[i][1], words[j - 1][2]))
        i = j
    return out


def short_ass(words, hook, total, path, w, h):
    at = lambda t: f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{max(0, t) % 60:05.2f}"
    clean = lambda s: re.sub(r"[,.;:\"“”]+$|^[\"“”]+", "", s).upper()
    hook_style = HOOK_STYLE.rsplit(",120,1", 1)[0] + f",{HOOK_MARGIN_V},1"
    lines = ["[Script Info]", "ScriptType: v4.00+", "WrapStyle: 0", f"PlayResX: {w}", f"PlayResY: {h}", "", "[V4+ Styles]",
             "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
             hook_style, CAP_STYLE, "", "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text"]
    if hook:
        hw = hook.upper().split()
        if len(hook) > 14 and len(hw) > 1:  # two balanced lines
            best = min(range(1, len(hw)), key=lambda i: abs(len(" ".join(hw[:i])) - len(" ".join(hw[i:]))))
            text = " ".join(hw[:best]) + r"\N" + " ".join(hw[best:])
        else:
            text = " ".join(hw)
        lines.append(f"Dialogue: 1,{at(0)},{at(total)},Hook,,0,0,0,,{{\\fscx80\\fscy80\\t(0,160,\\fscx100\\fscy100)}}{text}")
    # group words: up to 3 words / 18 chars, break after punctuation
    groups, cur = [], []
    words = digits_for_captions(words)
    for wd in words:
        if cur and (len(cur) >= CAP_MAX_WORDS or len(" ".join(clean(x[0]) for x in cur + [wd])) > CAP_MAX_CHARS):
            groups.append(cur); cur = []
        cur.append(wd)
        if re.search(r"[.!?,;:]$", wd[0]):
            groups.append(cur); cur = []
    if cur:
        groups.append(cur)
    for gi, g in enumerate(groups):
        g_end = groups[gi + 1][0][1] if gi + 1 < len(groups) else min(total, g[-1][2] + 0.4)
        for i, (wd, s, e) in enumerate(g):
            a = g[0][1] if i == 0 else s
            b = g[i + 1][1] if i + 1 < len(g) else g_end
            if b <= a:
                continue
            # spoken word in the accent colour; numbers, times and dates keep it even when not spoken yet (hooks research,
            # section 6); a death/violence word is never accented (Loop's ad-safe rule for The Perfect Neighbor: the colour
            # goes on numbers and dates, not on "shot" or "killed"), it still pops in white as it is spoken
            def _col(j, x, i=i):
                if re.search(r"\d", x[0]):
                    return True
                return j == i and re.sub(r"[^a-z]", "", x[0].lower()) not in NO_ACCENT
            parts = [(f"{{\\c{HILITE}}}{clean(x[0])}{{\\c&HFFFFFF&}}" if _col(j, x) else clean(x[0])) for j, x in enumerate(g)]
            pop = "{\\fscx88\\fscy88\\t(0,90,\\fscx100\\fscy100)}" if i == 0 else ""
            lines.append(f"Dialogue: 0,{at(a)},{at(b)},Cap,,0,0,0,,{pop}{' '.join(parts)}")
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")


# ---------------- main ----------------
def main():
    global FPS
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--narrator", default=None)
    ap.add_argument("--vertical", default=None, help="short-1, short-2 ... builds that Short as 1080x1920")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--no-captions", action="store_true", help="long video without burned-in captions")
    ap.add_argument("--burn-captions", action="store_true",
                    help="add captions to an existing out/video.mp4 (keeps the old one as video-clean.mp4); no re-voice, no rebuild")
    ap.add_argument("--job-id", default=os.environ.get("STUDIO_JOB", ""))
    ap.add_argument("--name", default=None, help="long video output name (default 'video'); e.g. video-ours for a second narrator version")
    ap.add_argument("--voice-only", action="store_true",
                    help="voice + timeline + .srt only: the picture is a tiny black placeholder and no captions are burned (the pro-look pass makes the real picture)")
    ap.add_argument("--flow", action="store_true",
                    help="opt-in human-flow narration (Chatterbox 2-3 sentences per take, varied gaps, lighter EQ). "
                         "Only after Ty picks it in the 11 Nov flow test (voices.html)")
    ap.add_argument("--revoice", default="",
                    help="comma-separated block numbers (as in --list / voice-qc.md) to voice again with a new seed; "
                         "every other block stays cached. Recorded in voice/revoice.json, so later builds keep the new take")
    ap.add_argument("--seed-bump", action="store_true",
                    help="with --revoice: use the next seed for those blocks (11 -> 111 -> 211 ...). This is what --revoice "
                         "does anyway; the flag just makes the command say it")
    ap.add_argument("--seed", type=int, default=None, help="with --revoice: use this exact seed instead of the next one")
    ap.add_argument("--no-calm-cached", action="store_true",
                    help="with --revoice: always voice a new seed (default: first reuse a never-flagged take already on disk that sits "
                         "within +-1.5 st of the narration median in every 4 s window, which costs no credits; pitch drift, Ty 14 Nov 2026)")
    ap.add_argument("--calm-pick", default="",
                    help="comma-separated block numbers: set each to the calmest take already on disk (flagged or not; best of the tries), "
                         "no voicing and no new attempt. Needs voice/pitch-ref.json (written by voice-qc). Rebuilds the timeline from cached takes")
    ap.add_argument("--deliver", choices=["auto", "on", "off"], default="auto",
                    help="deliver.py on units that carry [payoff] / [turn] markers (playbook v3 rows 8-10: payoff brake 0.85-0.90x, "
                         "staircase on [turn] lines, no name pauses). auto = on for the long profile (narrated-long, evidence-led), "
                         "off for Shorts; on = also for a Short; off = never")
    ap.add_argument("--gap-profile", choices=["auto", "short", "long", *FORMATS], default="auto",
                    help="playbook v3 (13 Nov 2026): 'short' = 0.25-0.40 s between sentences and paragraphs, never over 0.45 "
                         "(narrated/list/footage Shorts), 'long' = 0.45-0.8 s varied, up to 0.9-1.0 at a chapter (narrated-long, "
                         "evidence-led). A format name picks its profile. auto = short for --vertical, else job.json format, else long")
    a = ap.parse_args()
    revoice = sorted({int(x) for x in re.split(r"[,\s]+", a.revoice.strip()) if x}) if a.revoice else []
    calm_pick = sorted({int(x) for x in re.split(r"[,\s]+", a.calm_pick.strip()) if x}) if a.calm_pick else []
    if (a.seed_bump or a.seed is not None) and not revoice:
        sys.exit("--seed-bump / --seed only make sense with --revoice <blocks>")
    job = os.path.abspath(a.job)
    if a.burn_captions:
        return burn_captions(job)
    fm, sections = parse_script(os.path.join(job, "script.md"))
    vertical = bool(a.vertical)
    if not vertical:      # Chip 15 Nov 2026: the long video's frame rate is the job's (job.json "fps", jobfps.py; 25 for PAL tape); Shorts stay at 30
        sys.path.insert(0, TOOLS)
        import jobfps
        FPS = jobfps.job_fps(job)
    blocks = short_blocks(sections, a.vertical) if vertical else narration_blocks(sections.get("narration", ""))
    if a.list:
        for i, b in enumerate(blocks):
            print(f"{i:3d} | {b['chapter'][:28]:28s} | {b['cue'][:70]:70s} | {b['text'][:60]}")
        return 0
    narr = narrator(a.narrator)
    if not vertical:  # public-record clips with their own sound: the narrator is silent while they play (clip-gaps.json)
        for k, g in load_clip_gaps(job).items():
            blocks[int(k)]["gapcfg"] = g
        pj = os.path.join(job, "pronounce.json")  # {"blocks": {"8": {"Lorincz": "Lorintz"}}}: respell a word for the voice in some blocks only
        if os.path.exists(pj):
            for k, m in json.load(open(pj, encoding="utf-8")).get("blocks", {}).items():
                blocks[int(k)]["pron"] = m
    if vertical:
        vj = os.path.join(job, "vertical.json")  # per-job layout tweaks: {"pic_off": -110, "hook_margin_v": 170}
        if os.path.exists(vj):
            lay = json.load(open(vj, encoding="utf-8"))
            global PIC_OFF, HOOK_MARGIN_V
            PIC_OFF = int(lay.get("pic_off", PIC_OFF))
            HOOK_MARGIN_V = int(lay.get("hook_margin_v", HOOK_MARGIN_V))
    if vertical:  # pronounce.json "shorts": {"Lorincz": "Lorintz"} respells a word for the voice in every Short block
        pj = os.path.join(job, "pronounce.json")
        if os.path.exists(pj):
            sh = json.load(open(pj, encoding="utf-8")).get("shorts", {})
            ov = json.load(open(pj, encoding="utf-8")).get("shorts_blocks", {}).get(a.vertical, {})  # {"short-1": {"3": {"Lorincz": "Lor-ints"}}}
            if sh:
                for bi, b in enumerate(blocks):
                    b["pron"] = {**sh, **ov.get(str(bi), {})}
    W, H = (1080, 1920) if vertical else (1920, 1080)
    prefix = (a.vertical + "-") if vertical else ""
    print(f"{len(blocks)} blocks, narrator {narr['key']}")
    # Ty picked B1 "our voice, flowing" (11 Nov 2026): a narrator marked "flow": true in narrators.json always uses it
    flow = (a.flow or bool(narr.get("flow"))) and narr.get("engine") == "chatterbox"
    bad = [x for x in revoice + calm_pick if not 0 <= x < len(blocks)]
    if bad:
        sys.exit(f"--revoice / --calm-pick: no block {bad} (this build has blocks 0-{len(blocks) - 1})")
    gap_profile = gap_profile_for(job, a.gap_profile, vertical)
    print(f"gap profile: {gap_profile} (playbook v3: Shorts 0.25-0.40 s, never over 0.45; long 0.45-0.8 s, chapter 0.9)")
    do_deliver = a.deliver == "on" or (a.deliver == "auto" and gap_profile == "long" and not vertical)
    print(f"delivery pass (deliver.py on [payoff]/[turn] units): {'on' if do_deliver else 'off'}")
    # Chip 16 Nov 2026 (Ty: "the mispronunciation should never happen again"): the NAME AUDIT runs BEFORE any voice is paid for. Every proper noun in this scope's lines must be a common
    # word or a checked names.json entry; a respelling must reach the voice (pronounce.json); an unfamiliar name needs Ty's pick on Say it right. A miss stops here, with a needs_ty entry
    # in job.json so the Studio pushes Ty. (studio/tools/name_gate.py; EH_SKIP_NAME_AUDIT=1 is for the voice lab only.)
    if not os.environ.get("EH_SKIP_NAME_AUDIT") and not a.calm_pick:
        try:
            jj_ = json.load(open(os.path.join(job, "job.json"), encoding="utf-8-sig"))
        except Exception:
            jj_ = {}
        if jj_.get("channel") == "The Empty Halls" and jj_.get("kind") == "faceless":
            sys.path.insert(0, TOOLS)
            import name_gate
            ng = name_gate.audit(job, a.vertical if vertical else "long", needs=True)
            if not ng["ok"]:
                for p_ in ng["problems"]:
                    print("  NAME AUDIT FAIL: " + p_)
                sys.exit("NAME AUDIT: stopped BEFORE voicing (no ElevenLabs credits spent). Fix names.json / pronounce.json, or get Ty's pick on Say it right (a needs_ty entry was added so the Studio pushes him).")
            print(f"  name audit: {ng['names']} proper nouns in {a.vertical or 'the narration'}, all checked, respelled where needed, picked by Ty where unfamiliar")
    voice_blocks(blocks, job, narr, prefix, flow, revoice=revoice, seed=a.seed,
                 label=a.vertical if vertical else (a.name or "video"), gap_profile=gap_profile, deliver=do_deliver,
                 calm_cached=not a.no_calm_cached, calm_pick=calm_pick)

    # Timeline: paragraph audio with gaps; chapters get a little extra air.
    t, prev_ch, prev_text = 0.0, None, None
    joined = True  # playbook v3: joins chosen from the text for every engine and format (no fixed GAP after every block)
    for b in blocks:
        if gap_profile == "short" and prev_text is not None:  # playbook v3: Shorts 0.25-0.40 s
            t += max(0.06, short_gap(prev_text, b["text"]) - FLOW_EDGES)
        elif prev_text is not None:  # playbook v3: varied, meaning-led long joins (0.45-0.8 s) for every engine
            t += max(0.10, flow_gap(prev_text, b["text"], b["chapter"] != prev_ch) - FLOW_EDGES)
        elif prev_ch is not None and b["chapter"] != prev_ch:
            t += CHAPTER_GAP
        t += b.get("beat", 0.0)
        b["start"] = t
        t += b["dur"] + (0.0 if joined else GAP)
        prev_ch, prev_text = b["chapter"], b["text"]
        for g in b.get("gaps", []):
            g["t"] = round(b["start"] + g["off"], 3)
    total = t + (GAP if joined else 0.0)

    vis = json.load(open(os.path.join(job, "visuals.json"), encoding="utf-8")) if os.path.exists(os.path.join(job, "visuals.json")) else {}
    if isinstance(vis, list):  # Vault's credits list (Eagle 20 Nov), not a block plan
        vis = {}
    vblocks = vis.get(prefix.rstrip("-") or "blocks", vis.get("blocks", {})) if vertical else vis.get("blocks", {})
    tmp = os.path.join(job, "out", "shots" + ("-" + a.vertical if vertical else ("-" + a.name if a.name else "")))
    os.makedirs(tmp, exist_ok=True)
    shots_list, k = [], 0
    for i, b in enumerate(blocks if not a.voice_only else []):
        span_end = blocks[i + 1]["start"] if i + 1 < len(blocks) else total
        span = span_end - b["start"]
        shots = vblocks.get(str(i)) or vis.get("default") or [{"card": "chapter", "title": b["chapter"] or fm.get("title", "")}]
        each = span / len(shots)
        for s in shots:
            out = os.path.join(tmp, f"shot-{k:03d}.mp4")
            # Shorts: vertical_wrap shows only the middle 4:3 of a 16:9 shot, so render the shot at 4:3 (1440x1080)
            # and card text, photo credits and pans all stay inside what the viewer sees.
            render_shot(s, each, out, 1440 if vertical else 1920, 1080, k, job)
            if vertical:
                vout = out[:-4] + "-v.mp4"
                vertical_wrap(out, vout)
                out = vout
            shots_list.append(out)
            k += 1
        print(f"  visuals {i + 1}/{len(blocks)}")

    # Picture: concat the shots. Sound: paragraphs placed at their start times.
    outdir = os.path.join(job, "out")
    name = a.vertical if vertical else (a.name or "video")
    pic = os.path.join(tmp, "picture.mp4")
    if a.voice_only:
        run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s=320x180:r=30:d={total + 1:.2f}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", pic])
        shots_list = [pic]
        a.no_captions = True
    else:
        lst = os.path.join(tmp, "list.txt")
        open(lst, "w").write("\n".join(f"file '{p.replace(os.sep, '/')}'" for p in shots_list))
        run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", pic])
    inputs, mix = [], []
    for i, b in enumerate(blocks):
        inputs += ["-i", b["audio"]]
        ms = int(b["start"] * 1000)
        mix.append(f"[{i}:a]aresample=48000,adelay={ms}|{ms}[a{i}]")
    fc = ";".join(mix) + ";" + "".join(f"[a{i}]" for i in range(len(blocks))) + f"amix=inputs={len(blocks)}:normalize=0:duration=longest,apad,atrim=0:{total:.3f}[aout]"
    voice_wav = os.path.join(tmp, "narration.wav")
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", fc, "-map", "[aout]", "-ac", "2", voice_wav])
    # Chip 18 Nov 2026: narration.wav is the build's lossless voice stem (48 kHz stereo pcm). pro-look.py reads it for the mix; the AAC encodes below are for the preview / nomusic file only.

    chunks = caption_chunks(blocks, 42 if vertical else 60)
    srt = os.path.join(outdir, name + ".srt")
    with open(srt, "w", encoding="utf-8") as f:
        for n, (s, e, txt) in enumerate(chunks, 1):
            f.write(f"{n}\n{srt_time(s)} --> {srt_time(e)}\n{txt}\n\n")
    pre = os.path.join(tmp, "pre-finish.mp4")
    vmap = ["-map", "0:v"]
    if vertical:
        # Shorts: big burned-in captions. Long videos get their own caption style below (Ty, 11 Nov 2026).
        ass = os.path.join(tmp, "captions.ass")
        short_ass(word_times(voice_wav, blocks, tmp), short_hook(job, a.vertical), total, ass, W, H)
        run(["ffmpeg", "-v", "error", "-y", "-i", pic, "-i", voice_wav, "-vf", f"subtitles='{ffp(ass)}':fontsdir='{ffp(FONTS)}'",
             "-map", "0:v", "-map", "1:a", "-t", f"{total:.3f}", "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "20", "-c:a", "aac", "-b:a", "192k", pre])
    elif not a.no_captions:
        ass = os.path.join(tmp, "captions.ass")
        ass_file(caption_chunks(blocks, LONG_CAPTION_CHARS), ass, W, H, LONG_CAPTION)
        run(["ffmpeg", "-v", "error", "-y", "-i", pic, "-i", voice_wav, "-vf", f"subtitles='{ffp(ass)}':fontsdir='{ffp(FONTS)}'",
             "-map", "0:v", "-map", "1:a", "-t", f"{total:.3f}", "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19", "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", pre])
    else:
        run(["ffmpeg", "-v", "error", "-y", "-i", pic, "-i", voice_wav, *vmap, "-map", "1:a", "-t", f"{total:.3f}",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", pre])
    final = os.path.join(outdir, name + ".mp4")
    r = subprocess.run(["node", FINISH, pre, final, "--lufs", "-16"], capture_output=True, text=True)
    if r.returncode != 0:
        r = subprocess.run(["node", FINISH, pre, final, "--lufs", "-16", "--tp", "-2"], capture_output=True, text=True)
        if r.returncode != 0:
            # Ace 14 Nov 2026 (Patterson): hot ElevenLabs speech (sample peaks ~-0.7 dBFS spread through the take, no click)
            # made loudnorm's linear pass overshoot to -0.1 dBTP. Gentle peak limiter at -4 dBFS (fast attack, speech
            # untouched below it), then the same finish. Backup: faceless.before-peaklimit.py.
            lim = pre.replace(".mp4", ".lim.mp4")
            run(["ffmpeg", "-v", "error", "-y", "-i", pre, "-map", "0:v", "-map", "0:a", "-c:v", "copy",
                 "-af", "alimiter=limit=0.63:attack=2:release=40:level=false", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", lim])
            r = subprocess.run(["node", FINISH, lim, final, "--lufs", "-16", "--tp", "-2"], capture_output=True, text=True)
            if r.returncode != 0:
                sys.exit("loudness finish failed (also after the peak limiter):\n" + r.stdout[-800:] + r.stderr[-800:])
            print("  loudness: peak limiter at -4 dBFS used before the finish (hot speech peaks)")
    # Timeline for chapters (long video only)
    chapters, last = [], None
    for b in blocks:
        if b["chapter"] != last:
            chapters.append({"time": b["start"], "title": b["chapter"]})
            last = b["chapter"]
    json.dump({"total": total, "narrator": narr["key"], "blocks": [{k: v for k, v in b.items() if k not in ("audio", "raw", "gapcfg", "_cuts", "pron")} for b in blocks], "chapters": chapters,
               "slots": slot_list(blocks)},
              open(os.path.join(outdir, name + ".timeline.json"), "w", encoding="utf-8"), indent=1)
    print(f"done -> {final} ({total / 60:.1f} min, {len(shots_list)} shots)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
