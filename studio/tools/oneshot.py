"""One-shot pipeline for The Empty Halls: approved, checked script -> finished, checked long video and Shorts in one run.

  python studio/tools/oneshot.py <job> [--from STEP] [--only STEP] [--dry-run] [--force]
                                       [--narrator ours-personality] [--shorts short-1,short-3] [--pro-all-shorts]
                                       [--workers 2] [--wait-max 240] [--no-wait] [--log PATH]

Ty, 12 Nov 2026: "Ideally we wanna be able to just one-shot videos once we get the style we want down." Gardner took
about 8 rework rounds; every one of them is a default in the tools or a gate here (desk/one-shot.md has the table).

Steps, in order (each stops loudly on a failed gate and writes <job>/oneshot-log.md):
  text      script.md gates: voice-qc.py --text-only --strict on the narration and every Short (restatements, runs of
            short sentences with one [chain] allowed per long video, average sentence length, playbook v3 median gates
            (long: band 12-17, fails over 19; Shorts: band 12-16, fails over 17), no sentence over 40 words, Shorts: the
            first 5 s carry 12+ words and no plug/CTA last line, banned process / "the record" talk, stock callbacks,
            cliches, AI tells), `playbook: v3` + `format` in the front matter, job.json `format` = one of the six
            (evidence-led, narrated-long, narrated-short, footage-short, place-short, list-short), long formats: promise
            by 0:45 (front matter `promise`), payoff 60-85% (read), a turn line in every chapter (read: one per act
            change, playbook v3 row 3), a [VISUAL] cue on every paragraph, no [VERIFY], the long video's last line =
            its ONE comment question (Shorts: optional, per Loop's ending A/B), every clip in shorts-plan.json names its
            format and lane (read), scene-plan anchors
  voice     faceless.py --voice-only (our voice, flow) -> voice-qc.py -> re-voice flagged blocks with a new seed (3 tries
            per block) -> still flagged = <job>/listen-list.md (Ty), RESPELL = stop for pronounce.json
  assemble  music.py exactly once (fresh build -> out/video-ours-nomusic.mp4 clean voice; never music on music)
  pro       check-anchors.py must pass, then check-text-safe.py (plan: every text box inside the safe area, push rules), then pro-look.py; fails if it exits early, writes nothing, or the result is older
            than the voice or a different length than the timeline; then check-text-safe.py --video on the delivered file
  checks    loudness -16 LUFS / true peak, black and frozen picture, effects budget, AI clips, YouTube chapters
            recomputed from the final timeline and rewritten everywhere in packaging.json, .srt in sync (it is the CC
            track: long videos burn no captions, playbook v2 / Ty 13 Nov), pauses
  shorts    per Short: voice (shared lines reuse takes) -> voice-qc --vertical loop -> viz-sync (viz-spec.json) ->
            faceless --vertical -> short-music once -> pro-short.py (pro-shorts-plan.json, or --pro-all-shorts)
  final     <job>/oneshot-summary.md for Marshal and Ty: what passed, what to listen to, what agents still owe

Heavy steps run one at a time at below-normal priority: before each one the tool waits while another faceless.py,
pro-look.py, pro-short.py, chatterbox/kokoro voice, Whisper, music or viz process is running (--no-wait: stop instead).
A job that Ty approved, that has posted anything, or whose long video goes live within 24 hours (packaging.json
publish_at) is LOCKED: nothing that writes outputs runs without --force; read-only checks still run.
--dry-run runs nothing heavy and writes nothing in the job: it shows the plan, the lock, what is running, and the
text gates (read-only).
"""
import argparse
import datetime
import difflib
import glob
import hashlib
import importlib.util
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

if os.name == "nt":  # Ty, 11 Nov 2026: "my PC is so laggy rn". Children inherit BELOW_NORMAL.
    try:
        import ctypes
        (lambda k: (setattr(k.GetCurrentProcess, 'restype', ctypes.c_void_p), setattr(k.SetPriorityClass, 'argtypes', [ctypes.c_void_p, ctypes.c_uint32]), k.SetPriorityClass(k.GetCurrentProcess(), 0x00004000)))(ctypes.windll.kernel32)
    except Exception:
        pass

TOOLS = os.path.dirname(os.path.abspath(__file__))
TEAM = os.path.dirname(os.path.dirname(TOOLS))
PY = sys.executable
STEPS = ["text", "voice", "assemble", "pro", "checks", "shorts", "final"]
WRITES = {"voice", "assemble", "pro", "shorts"}  # steps that change outputs (checks writes only chapters/.srt, guarded too)
NAME = "video-ours"     # the long video's voiced build (Ty, 11 Nov 2026: "our voice wins")
PRO_OUT = "pro-long"    # the delivered long video (Ty, 11 Nov 2026: "you need to do all videos like this")
EVID_OUT = "evidence-long"  # evidence-led jobs (playbook v3 F1): pro-long.mp4 is the narration-only build; evidence.py splices the official runs in and out/evidence-long.mp4 is DELIVERED
STUDIO = "http://localhost:3060"
VENV_PY = os.environ.get("EH_VENV_PY", "<STUDIO_ROOT>/tts/venv/Scripts/python.exe")   # torch + transformers (name-phones.py, translate-subs.py)
NAME_ROUNDS = int(os.environ.get("ONESHOT_NAME_ROUNDS", "0"))   # Chip 15 Nov 2026 (Ty: no paid name re-voices on their own): DEFAULT 0. A paid re-voice for a name needs the explicit env ONESHOT_NAME_ROUNDS=N (desk/one-shot.md)
NAME_ROUNDS_OLD_DEFAULT = 3         # (env ONESHOT_NAME_ROUNDS=0: no paid name re-voices in this run, Chip 15 Nov 2026)  # Chip 15 Nov 2026: re-voice rounds per run for a name whose phonemes miss its reference (one block per round: Ty limits paid takes)
HEAVY = re.compile(r"(faceless\.py|pro-look\.py|pro-short\.py|chatterbox-voice\.py|kokoro-voice\.py|voice-qc\.py|music\.py|"
                   r"short-music\.py|viz\.py|viz-sync\.py|transcribe-local\.py|transcribe-words\.py|depth\.py|evidence\.py|evidence-short\.py|hyperframes)", re.I)
# oneshot.py itself is NOT heavy: it only waits and launches the tools above (which are counted). Counting it made
# three waiting oneshots wait on each other forever (12 Nov 2026: Perfect Neighbor, Brian Shaffer, Alcatraz).
LIGHT_FLAGS = re.compile(r"--(?:list|text-only|check|dry-run|help)\b")

# Every command the pipeline runs, as token lists. "{flow}" expands to --flow for a Chatterbox narrator; a token that
# formats to "" is dropped. Override any of them (or the paths) in <job>/oneshot.json or --config:
#   {"paths": {"pro": "D:/tools/pro"}, "commands": {"viz_sync": []}}   (an empty list skips that tool)
PATHS = {"tools": TOOLS, "pro": os.path.join(TOOLS, "pro"), "qc": os.path.join(TOOLS, "voice-qc.py")}
CMDS = {
    "text":            ["{py}", "{qc}", "{job}", "--text-only", "--strict", "--script", "{script}", "--json", "{json}", "{vflag}", "{short}"],
    "anchors":         ["{py}", "{pro}/check-anchors.py", "{job}", "--name", "{name}"],
    "voice":           ["{py}", "{tools}/faceless.py", "{job}", "--narrator", "{narrator}", "--name", "{name}", "--voice-only", "{flow}"],
    "revoice":         ["{py}", "{tools}/faceless.py", "{job}", "--narrator", "{narrator}", "--name", "{name}", "--voice-only", "{flow}", "--revoice", "{blocks}", "--seed-bump"],
    # Ty 14 Nov 2026 (pitch drift): the best take already on disk for these blocks (no voicing, no credits); voice-qc re-checks it
    "calmpick":        ["{py}", "{tools}/faceless.py", "{job}", "--narrator", "{narrator}", "--name", "{name}", "--voice-only", "{flow}", "--calm-pick", "{blocks}"],
    "voiceqc":         ["{py}", "{qc}", "{job}", "--name", "{name}"],
    "voiceqc_blocks":  ["{py}", "{qc}", "{job}", "--name", "{name}", "--blocks", "{blocks}"],
    # Ty 15 Nov 2026 ("he still mispronounced leongatha", "dr ... [name]"): every respelled name is cut out of the finished narration, read with the local phoneme model and tested
    # against its reference (Ty's recording, else Vault's broadcast clips); a miss re-voices that block only. Also lists any pause over 0.15 s inside a name (title + name, first + last).
    "name_phones":     ["{vpy}", "-I", "{tools}/name-phones.py", "{job}", "--name", "{name}", "--device", "cpu"],
    "short_name_phones": ["{vpy}", "-I", "{tools}/name-phones.py", "{job}", "--vertical", "{short}", "--device", "cpu"],
    "music":           ["{py}", "{tools}/music.py", "{job}", "--name", "{name}", "--mood", "drone"],
    # playbook v2 (C15, 0/7 long winners letterbox): full frame. pro-look.py burns no captions unless the plan asks (C16).
    "pro":             ["{py}", "{pro}/pro-look.py", "{job}", "--name", "{name}", "--out", "{pro_out}", "--workers", "{workers}", "--no-letterbox"],
    # evidence-led (F1): official runs rendered and spliced into the narration build (studio/tools/evidence.py, evidence-cuts.schema.md)
    "evidence_check":  ["{py}", "{tools}/evidence.py", "{job}", "--name", "{name}", "--narration", "{pro_out}", "--out", "{evid_out}", "--check"],
    "evidence":        ["{py}", "{tools}/evidence.py", "{job}", "--name", "{name}", "--narration", "{pro_out}", "--out", "{evid_out}"],
    "short_voice":     ["{py}", "{tools}/faceless.py", "{job}", "--vertical", "{short}", "--narrator", "{narrator}", "--voice-only", "{flow}"],
    "short_revoice":   ["{py}", "{tools}/faceless.py", "{job}", "--vertical", "{short}", "--narrator", "{narrator}", "--voice-only", "{flow}", "--revoice", "{blocks}", "--seed-bump"],
    "short_calmpick":  ["{py}", "{tools}/faceless.py", "{job}", "--vertical", "{short}", "--narrator", "{narrator}", "--voice-only", "{flow}", "--calm-pick", "{blocks}"],
    "short_qc":        ["{py}", "{qc}", "{job}", "--vertical", "{short}"],
    "short_qc_blocks": ["{py}", "{qc}", "{job}", "--vertical", "{short}", "--blocks", "{blocks}"],
    "viz_sync":        ["{py}", "{tools}/viz-sync.py", "{job}", "{short}", "{narrator}"],
    "short_build":     ["{py}", "{tools}/faceless.py", "{job}", "--vertical", "{short}", "--narrator", "{narrator}", "{flow}"],
    "short_music":     ["{py}", "{tools}/short-music.py", "{job}", "{short}"],
    "pro_short_check": ["{py}", "{pro}/pro-short.py", "{job}", "--clip", "{short}", "--check"],
    # footage Shorts (F4, Eagle 13 Nov 2026): official tape + a muted-beat narrator set-up, built by evidence-short.py from footage-shorts.json
    "footage_short":   ["{py}", "{tools}/evidence-short.py", "{job}", "{short}"],
    "pro_short":       ["{py}", "{pro}/pro-short.py", "{job}", "--clip", "{short}", "--skip-done", "--workers", "{workers}"],
    # Ty 14 Nov 2026 ("text cards must be fully readable, never cropped by a zoom"): every text graphic keeps all its words inside the safe area, no push over 5 percent on a text card, none on a split card
    "textsafe":        ["{py}", "{pro}/check-text-safe.py", "{job}", "--name", "{name}"],
    "textsafe_video":  ["{py}", "{pro}/check-text-safe.py", "{job}", "--name", "{name}", "--no-plan", "--video", "{video}"],
    "textsafe_short":  ["{py}", "{pro}/check-text-safe-vertical.py", "{job}", "{short}"],
    # Ty 15 Nov 2026 ("the actual footage is covered by the caption titles"): on every official-footage run, our overlay boxes are measured from the delivered file's own
    # geometry (sub.ass / engine page) and faces are found on the delivered frames; chapter card or title box on tape, a source tag over 4.2% tall or up over 4 s, any box over a face = FAIL
    "tape_long":       ["{py}", "{tools}/check-tape-overlays.py", "{job}", "--name", "{name}", "--only", "long", "--quiet"],
    "tape_shorts":     ["{py}", "{tools}/check-tape-overlays.py", "{job}", "--only", "shorts", "--quiet"],
    "tapeclock_short": ["{py}", "{tools}/tape_clock.py", "{job}", "--shorts", "--clip", "{short}"],
    # Ty 15 Nov 2026 (full watch + "no picture lag"): the delivered long video's timing: frame rate = the job's (25 for PAL tape), no repeated-frame cadence on tape, the picture never ahead of
    # the first word (cut-sync), no tape-to-tape dissolve, no dead air (the drone plays through silent tape), and a 20 s end screen with the question top-left and the zones clear
    "sync_long":       ["{py}", "{tools}/check-long-sync.py", "{job}", "--name", "{name}", "--video", "out/{evid_out}.mp4"],
    # Ty 15 Nov 2026 ("no team wording on screen, ever"): every string we draw (plans, map / card builders, engines, ASS subtitles) fails on a team name, 'script', 'confirm', 'TODO' or process phrasing
    "onscreen":        ["{py}", "{tools}/check-onscreen-text.py", "{job}", "--quiet"],
    # Marshal R3-1 (15 Nov 2026): an outlet's own graphic (headline box + logo) never reaches our picture: every use of a footage-src file is checked against footage-graphics.json
    "graphics":        ["{py}", "{tools}/footage_graphics.py", "{job}"],
    # the same file, plan-level, before any render: no tape still, no frozen card, no dissolve next to a chapter title (also part of sync_long on the delivered file)
    # Ty 15 Nov 2026 ("OHHH SO they are saying wonthaggi but showing leongatha?"): every map pin card / place label names a place the narrator says within +-1 s of the moment it appears (long and Shorts)
    "placematch":      ["{py}", "{pro}/check-place-match.py", "{job}", "--name", "{name}", "--long"],
    "placematch_short": ["{py}", "{pro}/check-place-match.py", "{job}", "--clip", "{short}"],
    "freeze_plan":     ["{py}", "{tools}/check-long-sync.py", "{job}", "--name", "{name}", "--only", "freezeplan,chapter,tapeplan", "--quiet"],
    # Chip 16 Nov 2026 (efficiency audit, desk/research/efficiency-audit-2026-11-15.md): everything that can be judged from the plan, the text or the SOUND runs before the 30-minute picture render.
    # American English of every DRAWN string (Ty 15 Nov: "in the hospital"); the .ass lines are the tape's own words and are not judged
    # Chip 16 Nov 2026 (Ty's watch of Patterson): the viewer pass: could a normal viewer read this and follow it? shots under 1 s, cards up too briefly for their words, text hanging off a box, the wrong
    # shot before the right one, a pause inside a phrase. Plan + voice before the render, the delivered pixels after, every Short; ANY flag fails.
    "viewer_plan":     ["{py}", "{tools}/viewer-pass.py", "{job}", "--name", "{name}", "--plan-only", "--quiet"],
    "viewer_long":     ["{py}", "{tools}/viewer-pass.py", "{job}", "--name", "{name}", "--video", "out/{evid_out}.mp4", "--quiet"],
    "viewer_shorts":   ["{py}", "{tools}/viewer-pass.py", "{job}", "--name", "{name}", "--skip-long", "--shorts", "--quiet"],
    # Chip 16 Nov 2026 (Ty/Ace: a 1-frame flash at 6:58.3 and a 0.20 s flash at 11:14.6 on the FINISHED Patterson file; the viewer pass is plan-only): every frame of the finished mp4, any shot of 0.5 s or less or a single-frame outlier fails (check-final-frames.py; JOB/final-frames-ok.json lists a source's own jump with its reason)
    "frames_file":     ["{py}", "{tools}/check-final-frames.py", "{file}", "--ok", "{job}/final-frames-ok.json"],
    "us_english":      ["{py}", "{tools}/check-onscreen-text.py", "{job}", "--us-english", "--quiet"],
    # the narration's mastered sound alone (pro-look --stage audio, about 45 s), the cached official runs, the sound-only splice (evidence.py --audio-only) and the checks that read it
    "audio_stage":     ["{py}", "{pro}/pro-look.py", "{job}", "--name", "{name}", "--out", "{pro_out}", "--stage", "audio", "--no-letterbox"],
    "runs_cached":     ["{py}", "{tools}/evidence.py", "{job}", "--name", "{name}", "--narration", "{pro_out}", "--out", "{evid_out}", "--runs-only"],
    "audio_splice":    ["{py}", "{tools}/evidence.py", "{job}", "--name", "{name}", "--narration", "{pro_out}-audio", "--out", "evidence-audioprobe", "--splice-only", "--audio-only"],
    "soft_probe":      ["{py}", "{tools}/evidence.py", "{job}", "--name", "{name}", "--narration", "{pro_out}-audio", "--out", "evidence-audioprobe", "--check-soft", "--audio", "evidence-audioprobe.wav"],
    "sync_probe":      ["{py}", "{tools}/check-long-sync.py", "{job}", "--name", "{name}", "--video", "out/evidence-audioprobe.wav", "--only", "deadair,endscreen", "--quiet"],
    "tape_plan":       ["{py}", "{tools}/check-tape-overlays.py", "{job}", "--name", "{name}", "--plan", "--video", "out/evidence-audioprobe.wav", "--quiet"],
}


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


F = load("faceless", os.path.join(TOOLS, "faceless.py"))
M = load("music", os.path.join(TOOLS, "music.py"))


class Gate(Exception):
    """A failed gate: the run stops here, loudly."""


# ---------------------------------------------------------------- small helpers
def jload(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def mtime(p):
    return os.path.getmtime(p) if os.path.exists(p) else 0.0


def dur(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def yt_time(t):
    t = int(t)
    h, m, s = t // 3600, (t % 3600) // 60, t % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Log:
    """Markdown log (<job>/oneshot-log.md) plus the console."""

    GUARD_HEAD = "## Voice-only guard (all runs)"      # Chip 17 Nov 2026: the guard's refusals and overrides are kept across runs (each run rewrites the rest)

    def __init__(self, path):
        self.path, self.lines, self.history = path, [], []
        if path and os.path.exists(path):
            try:
                old = open(path, encoding="utf-8").read().splitlines()
                if self.GUARD_HEAD in old:
                    self.history = [x for x in old[old.index(self.GUARD_HEAD) + 1:] if x.strip()]
            except OSError:
                pass

    def __call__(self, line=""):
        print(line, flush=True)
        self.lines.append(line)
        self.flush()

    def guard(self, line):
        """A voice-only guard event: in this run's log and in the kept history at the end of oneshot-log.md."""
        self.history.append(f"- {now()}: {line.strip()}")
        self(line)

    def flush(self):
        if self.path:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tail = (["", self.GUARD_HEAD] + self.history) if self.history else []
            open(self.path, "w", encoding="utf-8").write("\n".join(self.lines + tail) + "\n")


# ---------------------------------------------------------------- the job
class Job:
    def __init__(self, path, a):
        self.dir = os.path.abspath(path)
        self.id = os.path.basename(self.dir)
        self.a = a
        self.out = os.path.join(self.dir, "out")
        # a dry run writes nothing in the job: tool output goes to a temp folder
        self.work = tempfile.mkdtemp(prefix="oneshot-dry-") if a.dry_run else os.path.join(self.dir, "work", "oneshot")
        self.script = os.path.join(self.dir, "script.md")
        self.job = jload(os.path.join(self.dir, "job.json"), {}) or {}
        self.pack = jload(os.path.join(self.dir, "packaging.json"), {}) or {}
        self.results = []   # (step, status, note)
        self.listen = {}    # name -> [listen items]
        cfg = jload(a.config, {}) if a.config else (jload(os.path.join(self.dir, "oneshot.json"), {}) or {})
        self.cfg = cfg
        self.paths = {**PATHS, **(cfg.get("paths") or {})}
        self.cmds = {**CMDS, **(cfg.get("commands") or {})}
        self.todo = []      # things agents still owe (final summary)
        self.reads = []     # measured reads for the summary (delivery pass, payoff span ratio, rising-end share)

    def p(self, *parts):
        return os.path.join(self.dir, *parts)

    def evidence_led(self):
        """Playbook v3 F1: job.json format evidence-led (or the script front matter). Official footage with its own sound is spliced in after the pro step."""
        f = str(self.job.get("format") or "").strip().lower()
        if not f:
            try:
                f = str((self.parsed()[0] or {}).get("format") or "").strip().lower()
            except Exception:
                f = ""
        return f == "evidence-led"

    def delivered(self):
        """The file that is delivered, checked and described: evidence-long for F1, pro-long otherwise."""
        return EVID_OUT if self.evidence_led() else PRO_OUT

    def o(self, *parts):
        return os.path.join(self.out, *parts)

    # ---- the lock (rule 3 of the brief: never touch a live/approved job's outputs without --force)
    def lock_reason(self):
        j = self.job
        if j.get("approved_by_ty"):
            return f"Ty approved it (job.json approved_by_ty, {j.get('approved_at', '')})"
        if j.get("locked"):
            return "job.json says locked"
        posted = jload(self.p("posted.json"))
        if posted:
            return "something from this job is already posted (posted.json)"
        pa = self.pack.get("publish_at")
        if pa:
            try:
                t = datetime.datetime.fromisoformat(pa)
                n = datetime.datetime.now(t.tzinfo) if t.tzinfo else datetime.datetime.now()
                if n >= t - datetime.timedelta(hours=24):
                    return f"the long video is live or launches within 24 h (packaging.json publish_at {pa})"
            except ValueError:
                pass
        return None

    # ---- script parts
    def parsed(self):
        fm, sections = F.parse_script(self.script)
        return fm, sections

    def short_ids(self):
        _, sections = self.parsed()
        ids = re.findall(r"^## Short\s*([0-9]+[a-z]?)\b", sections.get("shorts", ""), re.M | re.I)
        ids = [f"short-{x.lower()}" for x in dict.fromkeys(ids)]
        if self.a.shorts:
            want = [x.strip() for x in self.a.shorts.split(",") if x.strip()]
            ids = [x for x in ids if x in want]
        return ids

    def narrator(self):
        if self.a.narrator:
            return self.a.narrator
        # Ace assigns the narrator from the log, never by habit (Ty 11 Nov); script front matter is often stale ("TBD")
        nj = jload(os.path.join(TEAM, "channel", "narrators.json"), {}) or {}
        logged = [e.get("narrator") for e in nj.get("log", []) if e.get("job") == self.id and e.get("narrator")]
        for v in (self.job.get("narrator"), logged[-1] if logged else None):
            if v and v.strip().lower() not in ("tbd", "none", ""):
                return v.strip()
        return (nj.get("rotation") or ["ours-personality"])[0]

    def C(self, key, **kw):
        """The command for one tool, from CMDS (or the job's oneshot.json). [] = this tool is switched off."""
        vals = {"py": PY, "job": self.dir, "script": self.script, "name": NAME, "pro_out": PRO_OUT, "evid_out": EVID_OUT, "workers": str(self.a.workers),
                "vflag": "", "short": "", "blocks": "", "json": "", "narrator": "", "vpy": VENV_PY, **self.paths, **kw}
        out = []
        for tok in self.cmds.get(key) or []:
            if tok == "{flow}":
                out += self.flow_flag(vals["narrator"]) if vals["narrator"] else []
                continue
            v = tok.format(**vals)
            if v != "":
                out.append(v)
        return out

    def flow_flag(self, narr):
        n = (jload(os.path.join(TEAM, "channel", "narrators.json"), {}) or {}).get("narrators", {}).get(narr, {})
        return ["--flow"] if n.get("engine") == "chatterbox" else []  # Ty picked B1 "our voice, flowing" (11 Nov)


# ---------------------------------------------------------------- processes
def heavy_running():
    """Other heavy team processes (faceless, pro-look, voices, Whisper...) running right now."""
    if os.name != "nt":
        r = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True)
        rows = [(int(l.split(None, 1)[0]), l.split(None, 1)[1]) for l in r.stdout.splitlines() if l.strip() and len(l.split(None, 1)) == 2]
    else:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine } | "
                            "Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        try:
            data = json.loads(r.stdout or "[]")
        except json.JSONDecodeError:
            data = []
        if isinstance(data, dict):
            data = [data]
        rows = [(int(d.get("ProcessId") or 0), d.get("CommandLine") or "") for d in data]
    me = os.getpid()
    out = []
    for pid, cmd in rows:
        if pid == me or not HEAVY.search(cmd) or LIGHT_FLAGS.search(cmd):
            continue
        exe = os.path.basename(re.match(r"\s*\"?([^\"]+?\.exe|\S+)", cmd).group(1)).lower() if cmd.strip() else ""
        if exe in ("bash.exe", "sh.exe", "bash", "sh", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "claude.exe"):
            continue  # a shell that started the tool: the tool itself is listed separately
        if not re.search(r"python|node|hyperframes|ffmpeg", exe + " " + cmd[:200], re.I):
            continue
        out.append((pid, re.sub(r"\s+", " ", cmd)[:200]))
    return out


GPU_WORK = re.compile(r"chatterbox|kokoro|transcribe-|whisper|voice-qc|depth\.py|--voice-only|--revoice", re.I)


def work_kind(cmd):
    """gpu (voices, Whisper, depth) or cpu (builds, renders, ffmpeg). Ty, 12 Nov 2026: "get this going as much as my PC
    can handle": one graphics job and one CPU job may run side by side; two of the same kind never do."""
    return "gpu" if GPU_WORK.search(cmd if isinstance(cmd, str) else " ".join(map(str, cmd))) else "cpu"


def wait_quiet(job, log, what, kind=None):
    a = job.a
    t0, shown = time.time(), None
    while True:
        busy = heavy_running()
        if kind:
            busy = [(p, c) for p, c in busy if work_kind(c) == kind]
        if not busy:
            if shown is not None:
                log(f"  other heavy jobs finished; starting {what}")
            return
        key = tuple(p for p, _ in busy)
        if a.no_wait:
            raise Gate(f"{what}: another heavy job is running and --no-wait is set:\n" + "\n".join(f"    pid {p}: {c}" for p, c in busy))
        if key != shown:
            log(f"  waiting before {what}: another heavy job is running (one at a time, Ty's PC first):")
            for p, c in busy:
                log(f"    pid {p}: {c}")
            shown = key
        if time.time() - t0 > a.wait_max * 60:
            raise Gate(f"{what}: still busy after {a.wait_max} min; not starting a second heavy job")
        time.sleep(30)


def run(job, log, step, cmd, heavy=True, ok_codes=(0,), quiet=False):
    """Run a tool, stream its output to the console and to work/oneshot/<step>-N.log. Returns (code, text)."""
    if job.a.dry_run and heavy:
        raise Gate(f"internal: a dry run tried to start a heavy tool ({' '.join(map(str, cmd))[:120]})")
    lock = None
    if heavy:
        kind = work_kind(cmd)
        wait_quiet(job, log, " ".join(os.path.basename(str(c)) for c in cmd[1:3]), kind=kind)
        lock = take_lock(kind, log, job)
    try:
        return _run_locked(job, log, step, cmd, ok_codes, quiet)
    finally:
        if lock:
            try:
                os.remove(lock)
            except OSError:
                pass


LOCK_DIR = r"<STUDIO_ROOT>\locks"


def take_lock(kind, log, job):
    """One GPU job and one CPU job across ALL builds and helpers (12 Nov 2026: two waiting builds started in the same
    second and both grabbed the graphics card). A lock is a file holding the owner's pid; a dead owner's lock is taken over.
    Also used by studio/tools/heavy.py for steps run outside oneshot."""
    os.makedirs(LOCK_DIR, exist_ok=True)
    path = os.path.join(LOCK_DIR, f"{kind}.lock")
    t0, said = time.time(), False
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode()); os.close(fd)
            return path
        except FileExistsError:
            try:
                owner = int(open(path).read().strip() or 0)
            except (OSError, ValueError):
                owner = 0
            if owner and not pid_alive(owner):
                try:
                    os.remove(path)
                except OSError:
                    pass
                continue
            if not said:
                log(f"  waiting for the {kind} lock (held by pid {owner})"); said = True
            if time.time() - t0 > job.a.wait_max * 60:
                raise Gate(f"the {kind} lock was busy for {job.a.wait_max} min")
            time.sleep(15)


def pid_alive(pid):
    if os.name == "nt":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, creationflags=0x08000000)
        return str(pid) in r.stdout
    try:
        os.kill(pid, 0); return True
    except OSError:
        return False


def _run_locked(job, log, step, cmd, ok_codes, quiet):
    os.makedirs(job.work, exist_ok=True)
    n = len([f for f in os.listdir(job.work) if f.startswith(step + "-")]) + 1
    lp = os.path.join(job.work, f"{step}-{n:02d}.log")
    shown = " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd)
    log(f"  $ {shown}")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", EH_LOCK_OWNER=str(os.getpid()))  # EH_LOCK_OWNER: deliver_pass.py knows the gpu.lock is ours
    flags = 0x00004000 if os.name == "nt" else 0  # BELOW_NORMAL_PRIORITY_CLASS
    t = time.time()
    with open(lp, "w", encoding="utf-8") as f:
        p = subprocess.Popen([str(c) for c in cmd], cwd=TEAM, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace", env=env, creationflags=flags)
        buf = []
        for line in p.stdout:
            f.write(line); buf.append(line)
            if not quiet:
                print("    " + line.rstrip(), flush=True)
        code = p.wait()
    text = "".join(buf)
    log(f"    exit {code} in {time.time() - t:.0f} s (output: {os.path.relpath(lp, job.dir)})")
    if code not in ok_codes:
        raise Gate(f"{os.path.basename(str(cmd[1]))} failed (exit {code}). Last lines:\n" + "".join(buf[-25:]))
    return code, text


# ---------------------------------------------------------------- step: text gates
# playbook v3 (13 Nov 2026, desk/notes.md "playbook v3 adopted"): the six formats; long ones carry the narration gates
FORMATS = ("evidence-led", "narrated-long", "narrated-short", "footage-short", "place-short", "list-short")
LONG_FORMATS = ("evidence-led", "narrated-long")
PROMISE_BY = 45            # s: the promise lands by 0:45 (34/48 long winners; median 0:24)
PAYOFF_BAND = (60, 85)     # % of runtime (median 75%, quartiles 58-83)
TURN_LINE = re.compile(r"^[\"'\u201c(]?(?:but|then|so|until|now|still|yet|instead)\b", re.I)


def mmss(v):
    """'0:24' / '00:24' / '24' -> seconds (None if unreadable)."""
    m = re.match(r"^\s*(?:(\d+):)?(\d{1,2}(?:\.\d+)?)\s*", str(v or ""))
    if not m:
        return None
    return int(m.group(1) or 0) * 60 + float(m.group(2))


def v3_checks(job, fm, sections):
    """Playbook v3 format and front-matter gates. Returns (fails, warns, fmt)."""
    fails, warns = [], []
    fmt = str(job.job.get("format") or "").strip().lower()
    if fmt not in FORMATS:
        fails.append(f"job.json has no valid \"format\" ({fmt or 'none'}): name one of {', '.join(FORMATS)} (Ty 13 Nov, playbook v3 "
                     "section 2; Ace sets it when the job starts, Scout's story-plan-v3.md says which)")
    sfmt = str(fm.get("format") or "").strip().strip('"').lower()
    if not sfmt:
        fails.append("script.md front matter has no `format:` (playbook v3 row 55: `playbook: v3` + `format`)")
    elif fmt in FORMATS and sfmt != fmt:
        fails.append(f"script.md says format: {sfmt} but job.json says {fmt}: one format per job")
    if fmt in LONG_FORMATS or (not fmt and sections.get("narration", "").strip()):
        pr = mmss(fm.get("promise"))
        if pr is None:
            fails.append("script.md front matter has no `promise: mm:ss` (playbook v3: the promise lands by 0:45; Quill)")
        elif pr > PROMISE_BY:
            fails.append(f"the promise lands at {fm.get('promise')}: playbook v3 says by 0:45 (34/48 long winners; Quill moves it up)")
        po = re.search(r"\((\d+(?:\.\d+)?)\s*%\)", str(fm.get("payoff") or ""))
        if not fm.get("payoff"):
            warns.append("no `payoff: mm:ss (nn%)` in the front matter (playbook v3: payoff at 60-85% of runtime, aim ~75%)")
        elif po and not PAYOFF_BAND[0] <= float(po.group(1)) <= PAYOFF_BAND[1]:
            warns.append(f"payoff at {po.group(1)}%: playbook v3 band {PAYOFF_BAND[0]}-{PAYOFF_BAND[1]}% (median 75%)")
        if not fm.get("turns"):
            warns.append("no `turns: [mm:ss, ...]` in the front matter (playbook v3 Quill 4: one turn line at each act change)")
        # a turn line in every chapter after the first (v3 row 3: at each act change, about every 4-6 min; no per-minute quota)
        chapters = re.split(r"^##\s+.*$", sections.get("narration", ""), flags=re.M)
        heads = re.findall(r"^##\s+(.*)$", sections.get("narration", ""), flags=re.M)
        missing = []
        for k, (head, body) in enumerate(zip(heads, chapters[1:])):
            if k == 0:
                continue
            text = " ".join(l for l in body.splitlines() if l.strip() and not re.match(r"^\s*\[VISUAL:", l, re.I))
            sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+", text) if x.strip()]
            if not any(re.search(r"\[turn\]", x, re.I) or (len(F.strip_tags(x).split()) <= 7 and TURN_LINE.match(F.strip_tags(x)))
                       for x in sents):
                missing.append(head.strip()[:40])
        if missing:
            warns.append(f"{len(missing)} chapter(s) with no turn line (playbook v3 row 3: a 2-7-word turn line, ideally marked [turn], "
                         f"at each act change): " + "; ".join(missing[:8]))
    plan = jload(job.p("shorts-plan.json"), {}) or {}
    clips = [c for c in (plan.get("clips") or []) if isinstance(c, dict)]
    nofmt = [c.get("id", "?") for c in clips if c.get("format") not in FORMATS]
    nolane = [c.get("id", "?") for c in clips if not c.get("lane")]
    if nofmt or nolane:
        warns.append("shorts-plan.json clips without a v3 `format` (" + (", ".join(nofmt[:10]) or "none") + ") or `lane` ("
                     + (", ".join(nolane[:10]) or "none") + "): Loop names both per clip (playbook v3 Loop 1, 6)")
    return fails, warns, fmt


ATTRIB = re.compile(r"\b(?:said|says|say|told|ruled|reported|reports|wrote|testified|according to|believes?|insists?|argued?|maintains?|claims?|concluded)\b", re.I)


def script_structure(job):
    """[VISUAL] on every paragraph, no [VERIFY], playbook v3 front matter + format, comment hook last. Returns (fails, warns)."""
    fails, warns = [], []
    fm, sections = job.parsed()
    # Ty 13 Nov 2026: every new or rewritten script names the playbook it follows (desk/notes.md "playbook v3 adopted")
    pb = str(fm.get("playbook") or "").strip().strip('"').lower()
    if pb != "v3":
        fails.append(f"script.md front matter says playbook: {pb or '(none)'}; scripts are written to desk/research/storytelling-playbook.md "
                     "v3 and say `playbook: v3` (Quill rewrites to v3; every video is rebuilt from zero, Ty 13 Nov)")
    f3, w3, fmt = v3_checks(job, fm, sections)
    fails += f3
    warns += w3
    body = sections.get("narration", "")
    if fmt and fmt not in LONG_FORMATS and fmt in FORMATS and not body.strip():
        return fails, warns  # a Shorts-only job (list franchise, place Short...): no long narration to check
    if not body.strip():
        return fails + [f"script.md has no '# Narration' section"], warns
    if re.search(r"\[VERIFY", open(job.script, encoding="utf-8").read(), re.I):
        fails.append("a [VERIFY: ...] is still in script.md (Atlas removes every one before voicing)")
    paras, cue_seen = [], False
    for chunk in re.split(r"\n\s*\n", body):
        lines = [l.strip() for l in chunk.strip().splitlines() if l.strip()]
        own = any(re.match(r"^\[VISUAL:", l, re.I) for l in lines)
        text = [l for l in lines if not l.startswith("## ") and not re.fullmatch(r"\[[^\[\]]*\]", l)]
        if text:
            paras.append((own, " ".join(text)))
    hook = (fm.get("comment_hook") or job.pack.get("comment_hook") or "").strip().strip('"')
    last = paras[-1][1] if paras else ""
    no_cue = [i for i, (own, t) in enumerate(paras) if not own and not (i == len(paras) - 1 and t.rstrip().endswith("?"))]
    if no_cue:
        fails.append(f"{len(no_cue)} paragraph(s) without their own [VISUAL] cue (picture and words in unison, Ty 11 Nov): "
                     + ", ".join(f"block {i} \"{paras[i][1][:50]}...\"" for i in no_cue[:8]))
    # playbook v2 (13 Nov 2026, Ace's call on C1): every LONG video ends on ONE question built from the record, both sides
    # attributed, never about whether an uncharged person did it. Shorts: the question is optional (Loop's ending A/B).
    last_q = re.sub(r"\"[^\"]*\"|“[^”]*”", "", F.strip_tags(last)).count("?") + (1 if re.search(r"\?[\"”]\s*$", last.strip()) else 0)  # a quoted question in the frame is the source's, not ours
    if not hook:
        fails.append("no comment_hook in script.md front matter or packaging.json (every long video ends on one question built from the record)")
    elif not last.rstrip().endswith("?"):
        fails.append(f"the last narration line is not the comment-hook question: \"{last[:90]}\"")
    elif last_q != 1:
        fails.append(f"the last narration paragraph asks {last_q} questions; the long video ends on ONE question (playbook v3, Ty's rule): \"{last[:90]}\"")
    else:
        if not ATTRIB.search(F.strip_tags(last)) and not ATTRIB.search(" ".join(t for _, t in paras[-2:-1])):
            warns.append("the closing question's frame names no source (playbook v3 Quill 12: both sides attributed, e.g. "
                         "\"Prosecutors said ... his family says ...\"); Quinn/Atlas read it")
        sim = difflib.SequenceMatcher(None, re.sub(r"\W+", " ", hook.lower()), re.sub(r"\W+", " ", F.strip_tags(last).lower())).ratio()
        if sim < 0.6:
            warns.append(f"the last line and comment_hook differ (similarity {sim:.2f}): \"{last[:80]}\" vs \"{hook[:80]}\"; the pinned comment must ask the same question")
    if job.pack.get("comment_hook") and fm.get("comment_hook") and job.pack["comment_hook"].strip() != fm["comment_hook"].strip().strip('"'):
        warns.append("comment_hook in packaging.json differs from script.md front matter")
    # Shorts plan shape (Ty 11 Nov: 5-8 different clips + 1-2 Visualized; lead with the biggest number)
    ids = job.short_ids()
    viz = set(((jload(job.p("viz-spec.json"), {}) or {}).get("shorts") or {}).keys())
    plain = [s for s in ids if not s.endswith("t")]
    story = [s for s in plain if s not in viz]
    if ids and not 5 <= len(story) <= 8:
        warns.append(f"{len(story)} story Shorts (plan says 5-8)")
    if ids and not 1 <= len([s for s in plain if s in viz]) <= 2:
        warns.append(f"{len([s for s in plain if s in viz])} Visualized Shorts (plan says 1-2)")
    if ids:
        first = F.short_blocks(sections, ids[0])
        lead = F.strip_tags(first[0]["text"]) if first else ""
        if len(re.split(r"(?<=[.!?])\s+", lead)[0].split()) < 8:
            warns.append(f"{ids[0]} (the lead post) opens on a fragment under 8 words; playbook v3 (row 14): the first 5 s carry 14-20 "
                         f"words over one or two sentences; a lead number opens a full sentence, no full stop after it: \"{lead[:70]}\"")
        if not re.search(r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thir|four|fif|six|seven|eigh|nine)teen\b|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|hundred|thousand|million|billion|half)\b", lead.split(".")[0], re.I):
            warns.append(f"{ids[0]} (the lead post) does not open on a number (Ty 11 Nov: 'starts with 500 million'): \"{lead[:70]}\"")
    return fails, warns


def step_text(job, log):
    fails, warns = script_structure(job)
    for w in warns:
        log(f"  read: {w}")
    names = [None] + job.short_ids()
    viz = set(((jload(job.p("viz-spec.json"), {}) or {}).get("shorts") or {}).keys())
    tmp = job.work
    os.makedirs(tmp, exist_ok=True)
    summary = []
    for nm in names:
        jp = os.path.join(tmp, f"text-{nm or NAME}.json")
        cmd = job.C("text", json=jp, vflag="--vertical" if nm else "", short=nm or "")
        code, _ = run(job, log, "text", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
        r = jload(jp, {}) or {}
        st = r.get("stats", {})
        summary.append(f"{nm or 'long video'}: {r.get('status', '?')} ({len(r.get('fails', []))} to fix, {len(r.get('warns', []))} to read; "
                       f"average {st.get('avg_words')} words, {st.get('short_sentences')} short)")
        for x in r.get("fails", []):
            line = f"{nm or 'narration'} block {x['block']}: {x['kind']}: {x['text'][:140]} ({x['why']})"
            if nm in viz and x["kind"] == "short run":
                # Decided for Ty (12 Nov 2026, he can overrule): a "Visualized" Short is one growing graphic with tiny
                # spoken labels ("Twenty thirteen. Thirty-six years."), so its short runs are read, not failed.
                job.todo.append(f"Quinn, read (Visualized label run): {line}")
            else:
                fails.append(line)
        pairs = [str(x["block"]) for x in r.get("warns", []) if x["kind"] == "two short"]
        if pairs:
            job.todo.append(f"Quinn, read: {nm or 'narration'}: {len(pairs)} pair(s) of short sentences that are not fact + turn line "
                            f"(blocks {', '.join(pairs)}): join them, or make the second the turn (playbook v2 C2)")
        for x in r.get("warns", []):
            if x["kind"] == "climax chain":
                job.todo.append(f"Ty's listen list: {nm or 'narration'} block {x['block']}: the marked climax chain \"{x['text'][:80]}\" (playbook v2 C3)")
            elif x["kind"] in ("first line", "we know", "short share", "connectors", "pre-label", "chain marker", "median length",
                               "long sentence") or (x["kind"] == "average length" and not nm):
                job.todo.append(f"Quinn, read: {nm or 'narration'} block {x['block']}: {x['kind']}: {x['text'][:100]}")
    for s in summary:
        log(f"  {s}")
    # 13 Nov 2026 (Ty: viewers' #1 "AI channel" trigger is mispronounced names): every spoken name/place has a checked
    # pronunciation in JOB/names.json (studio/tools/check-names.py; --init drafts the sheet for Atlas/Vault to fill)
    code, txt = run(job, log, "text", [sys.executable, os.path.join(TOOLS, "check-names.py"), job.dir], heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        fails.append("names without a checked pronunciation (Atlas/Vault: fill JOB/names.json from broadcast audio or an official source):\n"
                     + "\n".join(l for l in txt.splitlines() if l.strip().startswith("NAME") or "spoken names" in l)[:2500])
    # 17 Nov 2026 (Ty 15 Nov: "We don't give our own personal feelings, just facts"; mistakes-ledger row 25): any first-person
    # word in the narration outside quoted record speech fails the text step (studio/tools/check-first-person.py).
    code, txt = run(job, log, "text", [sys.executable, os.path.join(TOOLS, "check-first-person.py"), job.p("script.md")], heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        fails.append("first-person words in the narration (Quill/Quinn: the narrator gives facts, never feelings, no I / me / my / we / our / us outside a quote from the record; Ty 15 Nov):\n"
                     + "\n".join(l.split(" | ")[0] + " | " + l.split(" | ")[1][:110] if " | " in l else l for l in txt.splitlines() if "first person" in l)[:2500])
    try:
        onscreen_gate(job, log, "text step")
    except Gate as g:
        fails.append(str(g))
    if os.path.exists(job.p("pro-scenes.json")):
        code, txt = run(job, log, "text", job.C("anchors"), heavy=False, ok_codes=(0, 1), quiet=True)
        if code:
            fails.append("pro-scenes.json anchors missing from script.md (Chip):\n" + "\n".join(l for l in txt.splitlines() if "MISSING" in l or "block words" in l)[:2500])
    else:
        log("  pro-scenes.json not written yet (Chip): the anchor check runs again in the pro step")
    if fails:
        raise Gate("text gates failed: fix script.md (Quill/Quinn) and run again:\n" + "\n".join(f"  - {f}" for f in fails))
    return "all text gates pass"


# ---------------------------------------------------------------- voice QC loop (long video and Shorts)
def voiceqc_json(job, vertical):
    return jload(job.p(f"voice-qc-{vertical}.json" if vertical else "voice-qc.json"), {}) or {}


def name_phones_read(job, log, step, vertical=None):
    """Chip 15 Nov 2026: run name-phones.py (voice-qc's word times + the local wav2vec2 phoneme model) on the finished narration.
    Returns its json (instances, miss_blocks, join_flags) or None when the tool could not run (logged, and a todo for Ace)."""
    cmd = job.C("short_name_phones" if vertical else "name_phones", short=vertical or "")
    if not cmd:
        log("  name phonemes: switched off in this job's oneshot.json")
        return None
    if not os.path.exists(cmd[0]) or not os.path.exists(os.path.join(TOOLS, "name-phones.py")):
        log("  name phonemes: NOT RUN (venv python or name-phones.py missing)")
        job.todo.append("Ace: name-phones.py could not run (venv python missing): the respelled names were NOT machine-checked; Ty listens to every one")
        return None
    code, txt = run(job, log, step, cmd, heavy=False, ok_codes=(0, 1, 2), quiet=True)
    out = job.p("name-phones" + (f"-{vertical}" if vertical else "") + ".json")
    if code == 2 or not os.path.exists(out) or mtime(out) < job.t_start:
        log("  name phonemes: NOT RUN: " + (txt.strip().splitlines() or ["no output"])[-1][:200])
        job.todo.append(f"Ace: name-phones.py could not read {vertical or NAME} ({(txt.strip().splitlines() or ['no output'])[-1][:120]}): names not machine-checked")
        return None
    res = jload(out, {}) or {}
    for ln in txt.splitlines():
        if ln.startswith(("name-phones", "  pass", "  soft", "  FAIL", "  JOIN", "  WARNING", "MISS")):
            log("  " + ln.strip())
    return res


def name_overrides(job):
    """JOB/name-phones-overrides.json (Chip 15 Nov 2026, Ty: his ear overrides the machine name check): {"overrides": [{"scope": "long" | "short-N", "block": B, "name": "Leongatha",
    "status": "approved" (Ty's ear approved this instance) | "pending_ear" (on the listen list, Ty decides; does not stop the build), "approved_by", "date", "words"}]}.
    Returns {(scope, block, name): entry}."""
    d = jload(job.p("name-phones-overrides.json"), {}) or {}
    out = {}
    for e in d.get("overrides", []):
        out[(e.get("scope", "long"), int(e.get("block", -1)), e.get("name", ""))] = e
    return out


def name_status(job, x, scope, ov=None):
    """'pass' | 'ear-approved' | 'pending-ear' | 'FAIL' for one name-phones instance."""
    if x.get("verdict") != "FAIL":
        return x.get("verdict", "pass")
    e = (ov if ov is not None else name_overrides(job)).get((scope, int(x["block"]), x["name"]))
    if e and e.get("status") == "approved" and e.get("approved_by"):
        return "ear-approved"
    if e and e.get("status") == "pending_ear":
        return "pending-ear"
    return "FAIL"


def name_phones_gate(job, log, what, scopes=None):
    """Ty 15 Nov 2026 (evening): a name-phones FAIL is a HARD STOP: no assemble, no render while any name instance fails, except an instance listed in
    JOB/name-phones-overrides.json as approved by Ty's ear (or pending his ear: kept on the listen list, build goes on). Reads the name-phones*.json files on disk
    (the voice step writes them). Writes JOB/name-phones-status.md (every instance: pass / ear-approved by Ty / pending his ear / FAIL) for Marshal."""
    if job.a.dry_run:
        return None
    ov = name_overrides(job)
    files = [("long", job.p("name-phones.json"))] + [(f"short-{n}", job.p(f"name-phones-short-{n}.json")) for n in range(1, 31)]
    rows, bad, stale = [], [], []
    tlmt = mtime(job.o(f"{NAME}.timeline.json"))
    for scope, path in files:
        d = jload(path, None)
        if not d:
            continue
        for x in d.get("instances", []):
            st = name_status(job, x, scope, ov)
            rows.append((scope, x, st))
            if st == "FAIL" and (not scopes or scope in scopes):
                bad.append((scope, x))
        if scope == "long" and mtime(path) < tlmt - 1:
            stale.append(os.path.basename(path))
    lines = ["# Name phonemes: every instance (written by oneshot.py)", "",
             "Every instance is pass, ear-approved by Ty, or pending his ear. FAIL stops the build. Overrides: name-phones-overrides.json.", "",
             "| scope | block | name | status | phones | note |", "|---|---|---|---|---|---|"]
    for scope, x, st in rows:
        e = ov.get((scope, int(x["block"]), x["name"])) or {}
        note = (f"approved by {e.get('approved_by')} {e.get('date', '')}: {e.get('words', '')}" if st == "ear-approved" else ("on Ty's listen list, build continues" if st == "pending-ear" else ""))
        lines.append(f"| {scope} | {x['block']} | {x['name']} | {st} | {x.get('phones', '')} | {note} |")
    try:
        open(job.p("name-phones-status.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    except OSError:
        pass
    n_ok = sum(1 for _, _, st in rows if st not in ("ear-approved", "pending-ear", "FAIL"))
    n_ear = sum(1 for _, _, st in rows if st == "ear-approved")
    n_pend = sum(1 for _, _, st in rows if st == "pending-ear")
    if stale:
        log(f"  name phonemes ({what}): WARNING {', '.join(stale)} is older than the narration timeline (the voice changed since the last name read)")
    if bad:
        raise Gate(f"NAME-PHONEMES gate ({what}): {len(bad)} name instance(s) miss their reference and have no ear override (desk/notes.md 15 Nov evening: a name-phones FAIL is a hard stop):" + chr(10)
                   + chr(10).join(f"  - {sc} block {x['block']}: \"{x['name']}\" voiced \"{x.get('respell', '')}\" heard as [{x.get('phones', '')}]" for sc, x in bad)[:3000]
                   + chr(10) + "Fix: rewrite the sentence (one hard name per sentence, a short lead-in) and re-voice with an explicit paid-take flag (ONESHOT_NAME_ROUNDS=N), or Ty approves by ear: add the instance to "
                   + job.p("name-phones-overrides.json") + ' ("status": "approved", "approved_by": "Ty", "date", "words" = his words).')
    last = f"{len(rows)} instance(s): {n_ok} pass, {n_ear} ear-approved by Ty, {n_pend} pending Ty's ear (listen list), 0 FAIL"
    log(f"  name phonemes ({what}): {last}")
    return last


def place_gate(job, log, key, what, **kw):
    """check-place-match.py (Chip 15 Nov 2026, Ty: "OHHH SO they are saying wonthaggi but showing leongatha?"): every map pin card or place label names a place the narrator says within +-1 s."""
    cmd = job.C(key, **kw)
    if not cmd or job.a.dry_run:
        return None
    if not os.path.exists(job.p("places.json")):
        log(f"  place match ({what}): not run (no places.json in the job)")
        return None
    code, txt = run(job, log, "pro", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        lines = [l for l in txt.splitlines() if "FAIL" in l]
        raise Gate(f"PLACE-MATCH gate ({what}): a map card / place label names a place the narrator is not saying (desk/notes.md 15 Nov evening: the place on screen matches the place spoken, within 1 s):" + chr(10)
                   + chr(10).join(lines)[:3500]
                   + chr(10) + "Fix: show only the pin for the place said at that moment (one pin per map scene, the scene anchored on the word), or no place name. python studio/tools/pro/check-place-match.py JOB lists every label with its word time.")
    last = (txt.strip().splitlines() or ["PASS"])[-1]
    log(f"  place match ({what}): {last}")
    return last


def voice_loop(job, log, step, narr, vertical=None, names_round=0):
    """voice-qc -> re-voice flagged blocks with a new seed (voice-qc stops offering a block after 3 tries) -> full check."""
    base = job.C("short_qc" if vertical else "voiceqc", short=vertical or "")
    based = lambda bl: job.C("short_qc_blocks" if vertical else "voiceqc_blocks", short=vertical or "", blocks=bl)
    revoice = lambda bl: job.C("short_revoice" if vertical else "revoice", short=vertical or "", narrator=narr, blocks=bl)
    calmpick = lambda bl: job.C("short_calmpick" if vertical else "calmpick", short=vertical or "", narrator=narr, blocks=bl)
    run(job, log, step, base, ok_codes=(0, 1))
    qc, full, rounds = voiceqc_json(job, vertical), True, 0
    no_rv = job.cfg.get("no_revoice")   # Eagle 20 Nov: the job's oneshot.json {"no_revoice": "<reason>"} builds from the existing takes; flagged blocks go on Ty's listen list
    while qc.get("revoice_blocks") and rounds < 8 and not no_rv:
        if qc.get("pronunciation"):
            break
        bl = ",".join(map(str, qc["revoice_blocks"]))
        rounds += 1
        log(f"  re-voice round {rounds}: blocks {bl} (new seed)")
        run(job, log, step, revoice(bl))
        run(job, log, step, based(bl), ok_codes=(0, 1))
        qc, full = voiceqc_json(job, vertical), False
        if not qc.get("revoice_blocks"):
            run(job, log, step, base, ok_codes=(0, 1))  # one full pass after the fixes catches anything new
            qc, full = voiceqc_json(job, vertical), True
    if not full:
        run(job, log, step, base, ok_codes=(0, 1))
        qc = voiceqc_json(job, vertical)
    # Ty 14 Nov 2026 (pitch drift, "the narrators voice changes"): a block still +2.0 st over the narration median after its tries
    # gets the calmest take already on disk (best of the tries, free); voice-qc re-checks it. A +2.5 st block that survives is a hard FAIL below.
    pick_round, rv_path = 0, job.p("voice", "revoice.json")
    while qc.get("drift_blocks") and not qc.get("pronunciation") and pick_round < 3:
        bl = ",".join(map(str, qc["drift_blocks"]))
        pick_round += 1
        before = open(rv_path, encoding="utf-8").read() if os.path.exists(rv_path) else ""
        log(f"  pitch drift: calm-pick round {pick_round}: blocks {bl} (the calmest take already on disk, no new seed)")
        run(job, log, step, calmpick(bl))
        after = open(rv_path, encoding="utf-8").read() if os.path.exists(rv_path) else ""
        if after == before:
            log("  pitch drift: no calmer take on disk for these blocks")
            break
        run(job, log, step, based(bl), ok_codes=(0, 1))
        run(job, log, step, base, ok_codes=(0, 1))  # a full pass: the swap moved the timeline, and the word check re-runs
        qc, full = voiceqc_json(job, vertical), True
        while qc.get("revoice_blocks") and rounds < 8 and not no_rv:  # a swapped-in take that fails another gate is re-voiced as usual
            if qc.get("pronunciation"):
                break
            bl2 = ",".join(map(str, qc["revoice_blocks"]))
            rounds += 1
            log(f"  re-voice round {rounds}: blocks {bl2} (new seed)")
            run(job, log, step, revoice(bl2))
            run(job, log, step, based(bl2), ok_codes=(0, 1))
            run(job, log, step, base, ok_codes=(0, 1))
            qc = voiceqc_json(job, vertical)
    if qc.get("pronunciation"):
        raise Gate("RESPELL needed (a new seed won't fix a pronunciation): " + "; ".join(
            f"\"{p['word']}\" heard as \"{p['heard_as']}\" {p['count']}x in blocks {p['blocks']}" for p in qc["pronunciation"])
            + f".\n  Add a respelling to {job.p('pronounce.json')} ({'shorts / shorts_blocks' if vertical else 'blocks'}), or "
              "'heard_ok' once someone has listened and it sounds right, then run again with --from "
            + ("shorts" if vertical else "voice") + ". (desk/FACELESS-RUNBOOK.md 5a step 4)")
    to_ty = set(qc.get("listen_list_blocks_for_ty", []))
    if no_rv:
        to_ty |= set(qc.get("revoice_blocks") or []) | set(qc.get("drift_blocks") or [])
        log(f"  re-voice SKIPPED (not re-voiced: {no_rv}): blocks {sorted(to_ty)} go on Ty's listen list; voice-qc is NOT passed for them")
    hard = [it for it in qc.get("items", []) if it.get("severity") == "fail" and it.get("block") not in to_ty]
    if hard:
        raise Gate(f"voice-qc ({vertical or NAME}) still has open problems outside Ty's listen list: " +
                   "; ".join(f"block {it['block']} {it['type']} {it['words']}" for it in hard[:10]))
    # Chip 15 Nov 2026: a machine read of every respelled name in the finished takes (name-phones.py). A miss re-voices that block only
    # (NAME_ROUNDS tries a run, then the normal voice-qc loop above runs again on the new take); what is left goes on Ty's listen list.
    nres = name_phones_read(job, log, step, vertical)
    if nres and nres.get("miss_blocks") and names_round < NAME_ROUNDS:
        bl = ",".join(map(str, nres["miss_blocks"]))
        log(f"  name phonemes ({vertical or NAME}): {sum(1 for x in nres['instances'] if x['verdict'] == 'FAIL')} instance(s) miss their reference in blocks {bl}: "
            f"re-voicing those blocks only (round {names_round + 1} of {NAME_ROUNDS}; paid takes)")
        run(job, log, step, revoice(bl))
        return voice_loop(job, log, step, narr, vertical, names_round + 1)
    if nres and nres.get("miss_blocks"):
        # Chip 15 Nov 2026: a name that still fails after the (explicit, paid) rounds is a hard stop unless Ty's ear approved it or it is pending his ear
        ovv = name_overrides(job)
        if any(name_status(job, x, vertical or "long", ovv) == "FAIL" for x in nres.get("instances", [])):
            name_phones_gate(job, log, f"{vertical or NAME}, after the voice step", scopes=[vertical or "long"])
    tl = jload(job.o(f"{vertical or NAME}.timeline.json"), {}) or {}
    starts = {i: b.get("start", 0.0) for i, b in enumerate(tl.get("blocks", []))}
    items = []
    for b in sorted(to_ty):
        items.append({"t": starts.get(b, 0.0), "block": b, "what": (f"NOT RE-VOICED ({no_rv}): voice-qc flagged this block, listen and say if it sounds right" if no_rv else "re-voiced 3 times and still flagged by Whisper: listen and say if it sounds right")})
    for it in qc.get("items", []):
        if it.get("severity") != "fail":
            items.append({"t": it.get("t", 0.0), "block": it.get("block"), "what": f"{it['type']}: {it.get('words', '')} ({it.get('detail', '')})"})
    for i, b in enumerate(tl.get("blocks", [])):  # Ty 12 Nov: the sign-off line is on every listen list ("the hempty halls")
        if re.search(r"empty halls", b.get("text", ""), re.I):
            items.append({"t": b.get("start", 0.0), "block": i, "what": "the channel name: plain, not raised ('the hempty halls' note)"})
    ovl = name_overrides(job)
    for x in (nres or {}).get("instances", []):   # every respelled name, every instance, with its timestamp (Ty 15 Nov: names are judged by ear)
        stn = name_status(job, x, vertical or "long", ovl)
        shown = {"ear-approved": "EAR-APPROVED BY TY", "pending-ear": "PENDING TY'S EAR"}.get(stn, x['verdict'].upper())
        items.append({"t": x["t_build"], "block": x["block"], "what": f"name \"{x['name']}\" {shown} (voiced \"{x['respell']}\", phonemes {x['phones']}"
                                                                      + (f"; in the delivered cut about {mmss(x['t_cut'])}" if not vertical else "") + ")"})
        if stn == "FAIL":
            job.todo.append(f"Chip/Ace: {vertical or NAME} block {x['block']}: \"{x['name']}\" still misses its reference phonemes after {NAME_ROUNDS} re-voice round(s) "
                            f"([{x['phones']}]); Ty's ear decides, or add a better respelling to pronounce.json")
    for j in (nres or {}).get("join_flags", []):  # "Dr. ... Smith": a pause inside a name is a listen item, not a re-voice (deliver.py ABBREV fix)
        items.append({"t": j["t_build"], "block": j["block"], "what": f"pause inside a name: \"{j['pair']}\" {j['gap_s']:.2f} s (limit 0.15 s)"
                                                                      + (f"; in the delivered cut about {mmss(j['t_cut'])}" if not vertical else "")})
    job.listen[vertical or NAME] = sorted(items, key=lambda x: x["t"])
    write_listen(job)
    dn = qc.get("pitch_drift") or {}
    log(f"  voice-qc {vertical or NAME}: PASS for the pipeline ({len(to_ty)} block(s) on Ty's listen list, {rounds} re-voice round(s), "
        f"{pick_round} calm-pick round(s); pitch drift: {len(qc.get('drift_blocks', []))} block(s) still +2.0 st over the median {dn.get('ref_hz', '?')} Hz)")
    return qc


def _read_listen_sections(path):
    """{name: [raw lines of its section]} of an existing listen-list.md (a section starts at '## name' and ends at the next '## ' or the closing line)."""
    secs, cur = {}, None
    if not os.path.exists(path):
        return secs
    for ln in open(path, encoding="utf-8").read().splitlines():
        if ln.startswith("## "):
            cur = ln[3:].strip()
            secs[cur] = []
        elif ln.startswith("Also listen to the first 60 seconds"):
            cur = None
        elif cur is not None:
            secs[cur].append(ln)
    for k in secs:
        while secs[k] and not secs[k][-1].strip():
            secs[k].pop()
    return secs


def write_listen(job):
    """Writes listen-list.md. 15 Nov 2026 (Marshal, Patterson): a Shorts-only run overwrote the long video's 13 items. The list is now MERGED:
    a section for a step that ran this time is replaced, a section for a step that did not run is kept as it was (marked as from an earlier run)."""
    if job.a.dry_run:
        return
    path = job.p("listen-list.md")
    kept = {k: v for k, v in _read_listen_sections(path).items() if k not in job.listen}
    L = [f"# Listen list: {job.id}", "", f"Written by oneshot.py {now()}. Whisper is a proxy, not an ear: these are the only spots "
         "a person needs to hear. Everything else passed voice-qc. Times are in the voiced build (the pro cut keeps the same timing).", ""]
    for name, lines in kept.items():
        L += [f"## {name}", ""]
        body = [ln for ln in lines if not ln.startswith("(kept from an earlier run")]
        while body and not body[0].strip():
            body.pop(0)
        L += ["(kept from an earlier run: this run did not touch it)", ""] + body + [""]
    for name, items in job.listen.items():
        L += [f"## {name}", "", "| time | block | listen for |", "|---|---|---|"]
        L += [f"| {int(x['t'] // 60)}:{x['t'] % 60:04.1f} | {x['block']} | {x['what']} |" for x in items] or ["| - | - | nothing flagged |"]
        L.append("")
    L += ["Also listen to the first 60 seconds of the long video (the cold open flows, no list-reading)."]
    open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def delivery_summary(job, log):
    """13 Nov 2026 (Ace): faceless.py runs deliver.py (payoff brake, [turn] staircase) on the [payoff]/[turn] units of a long
    video and writes voice/delivered-<name>.json. Log how many units were delivered and where their reports are."""
    d = jload(job.p("voice", f"delivered-{NAME}.json"))
    if not d:
        log("  delivery pass: off or no summary written (formats other than narrated-long / evidence-led skip it)")
        return "no delivery pass"
    log(f"  delivery pass (deliver.py, playbook v3): {d['delivered']} of {d['units']} units delivered ({d['cached']} cached), "
        f"+{d['added_s']} s of narration, Whisper {d['whisper_s']} s + deliver {d['deliver_s']} s this run")
    for it in d.get("items", []):
        log(f"    unit {it['unit']}: {it['in_s']} s -> {it['out_s']} s, {len(it['marks'])} mark(s); report {os.path.relpath(it['report'], job.dir)}"
            + "".join(f"; NOTE {n}" for n in it.get("notes", [])))
    job.reads.append(f"Delivery pass: {d['delivered']} of {d['units']} voice units delivered by deliver.py ({d['cached']} cached), "
                     f"+{d['added_s']} s; reports `voice/*.dl.report.json`, list `voice/delivered-{NAME}.json`.")
    for it in d.get("items", []):
        for n in it.get("notes", []):
            job.todo.append(f"Quill, read: unit {it['unit']}: {n}")
    return f"{d['delivered']} unit(s) delivered by deliver.py"


def step_voice(job, log):
    names_audit_gate(job, log, "long", "long narration, before any paid take")
    narr = job.narrator()
    log(f"  narrator: {narr} (flow: {'yes' if job.flow_flag(narr) else 'no'})")
    run(job, log, "voice", job.C("voice", narrator=narr))
    tl = job.o(f"{NAME}.timeline.json")
    if mtime(tl) < job.t_start:
        raise Gate("faceless.py did not write a new timeline (exited early?)")
    voice_loop(job, log, "voice", narr)
    # Ace 15 Nov 2026: the loop can end on a partial (--blocks) check or a calm-pick rebuild, which made assemble stop
    # with "covers only some blocks" twice on Patterson. Finish with one full voice-qc so assemble always has a fresh,
    # complete voice-qc.json (its verdict was already settled by the loop; listen-list items stay listed).
    qc = voiceqc_json(job, None)
    if mtime(job.p("voice-qc.json")) < mtime(tl) or qc.get("blocks_checked") != "all":
        log("  voice-qc.json was partial or older than the narration: one full voice-qc pass for assemble")
        run(job, log, "voice", job.C("voiceqc"), ok_codes=(0, 1))
    dnote = delivery_summary(job, log)
    return f"voiced with {narr}; voice-qc passes; {dnote}"


# ---------------------------------------------------------------- step: assemble + music exactly once
def step_assemble(job, log):
    tlp = job.o(f"{NAME}.timeline.json")
    tl = jload(tlp)
    if not tl:
        raise Gate(f"no {tlp}: run the voice step first")
    qc = voiceqc_json(job, None)
    if mtime(job.p("voice-qc.json")) < mtime(tlp) or qc.get("blocks_checked") != "all":
        raise Gate("voice-qc.json is older than the narration or covers only some blocks: run --from voice")
    name_phones_gate(job, log, "assemble", scopes=["long"])
    run(job, log, "assemble", job.C("music"))
    clean, mixed = job.o(f"{NAME}-nomusic.mp4"), job.o(f"{NAME}.mp4")
    if not os.path.exists(clean):
        raise Gate(f"{clean} is missing after music.py")
    m, why = M.has_music(clean)
    if m:
        raise Gate(f"{clean} has music in it ({why}): never mix again; rebuild the voice (--from voice)")
    if M.MUSIC_TAG not in M.file_tag(mixed):
        raise Gate(f"{mixed} carries no music tag: music.py did not finish")
    d = dur(clean)
    if abs(d - tl["total"]) > 1.0:
        raise Gate(f"clean voice is {d:.2f} s, timeline {tl['total']:.2f} s: stale copy")
    if mtime(tlp) - mtime(clean) > 300:
        raise Gate("the clean voice is older than the timeline: stale copy; run --from voice")
    return f"clean voice {os.path.basename(clean)} ({d:.1f} s), music mixed once into {os.path.basename(mixed)}"


# ---------------------------------------------------------------- step: pro look
# ---------------------------------------------------------------- voice-only guard (Chip 17 Nov 2026)
# Ty, 17 Nov 2026: "voice changes take a minute instead of ... 30 min now" and "that should never happen, we are wasting so much usage".
# desk/notes.md 17 Nov, "a voice note is fixed in the voice only": a FINISHED video is never re-rendered for a voice change; the fix is
# `edit.py voice-fix` (sound only, picture bit-identical, about 1-2 min). Before `assemble` or `pro` would redo a finished video, this refuses
# when (a) every open Review note on the long video is a voice note, or (b, pro only) the only inputs newer than the finished file are voice
# files and the narration is still the same length (the picture plan, visuals and the render tools did not change). --picture-change overrides
# (a real picture fix, or a voice change that moved the timing); every refusal and every override is written to oneshot-log.md.
VOICE_NOTE = re.compile(r"\b(voice|voiced|narrat\w*|pitch\w*|pronounc\w*|mispronounc\w*|says?|said|saying|reads?|reading|drag\w*|lag|laggy|"
                        r"pauses?|paused|robot\w*|tone|accent|stutter\w*|mumbl\w*|breath\w*|words?|sounds?|audio|talk\w*|speak\w*|slow\w*|rush\w*|"
                        r"cooo+\w*|draw[sn]?\s+out|drawn)\b", re.I)
PICTURE_NOTE = re.compile(r"\b(picture|shots?|images?|photos?|pics?|frames?|maps?|cards?|text|captions?|titles?|zoom\w*|cuts?|flash\w*|blur\w*|"
                          r"faces?|crop\w*|show\w*|visuals?|graphics?|colou?rs?|dark\w*|bright\w*|footage|clips?|scenes?|screen|thumbnails?|fonts?|"
                          r"box\w*|arrows?|labels?|logo|watermark|sketch\w*|drawings?|3d|camera|pan\w*|blank|black)\b", re.I)
LONG_FILES = ("out/pro-long.mp4", "out/evidence-long.mp4", "out/video-ours.mp4")


def is_voice_note(n):
    t = str(n.get("text") or "")
    return bool(t.strip()) and not n.get("drawing") and bool(VOICE_NOTE.search(t)) and not PICTURE_NOTE.search(t)


def voice_only_guard(job, step):
    """None, or why re-doing this finished long video now would be a needless re-render (see the block above)."""
    fin = job.o((job.delivered() if step == "pro" else NAME) + ".mp4")
    if step == "pro" and not os.path.exists(fin):
        fin = job.o(PRO_OUT + ".mp4")
    if not os.path.exists(fin):
        return None                                      # a first build is never blocked
    clean, tlp, spec = job.o(f"{NAME}-nomusic.mp4"), job.o(f"{NAME}.timeline.json"), job.p("pro-scenes.json")
    if step == "pro":
        out = job.o(PRO_OUT + ".mp4")
        if os.path.exists(out) and mtime(out) > max(mtime(clean), mtime(spec), mtime(tlp), mtime(job.p("visuals.json"))) and not job.a.force_render:
            return None                                  # step_pro would not render anyway
    elif M.MUSIC_TAG in M.file_tag(fin) and mtime(clean) <= mtime(fin):
        return None                                      # music.py would do nothing (mixed once from this clean voice)
    notes = [n for n in ((jload(job.p("review-notes.json"), {}) or {}).get("notes") or [])
             if n.get("status") in ("open", "fixing") and n.get("file") in LONG_FILES]
    if notes and all(is_voice_note(n) for n in notes):
        return (f"every open Review note on the long video is a voice note ({len(notes)}: "
                + "; ".join(f"{n.get('tc', n.get('t'))} \"{str(n.get('text'))[:50]}\"" for n in notes[:4]) + ")")
    if step != "pro":
        return None
    t_fin = mtime(fin)
    pic_inputs = [spec, job.p("visuals.json"), job.p("evidence-cuts.json"), job.p("footage-graphics.json"), job.p("places.json"), job.p("viz-spec.json")]
    for d in ("visuals", "footage"):
        for root, _, files in os.walk(job.p(d)):
            pic_inputs += [os.path.join(root, f) for f in files]
    pic_inputs += glob.glob(os.path.join(TOOLS, "pro", "*.py")) + [os.path.join(TOOLS, "evidence.py")]
    newer_pic = [p for p in pic_inputs if mtime(p) > t_fin]
    voice_files = [clean, tlp, job.o(f"shots-{NAME}", "narration.wav")] + glob.glob(job.p("voice", "*.wav")) + glob.glob(job.p("voice", "*.mp3"))
    newer_voice = [p for p in voice_files if mtime(p) > t_fin]
    if newer_pic or not newer_voice:
        return None
    tl = jload(tlp, {}) or {}
    if not tl.get("blocks"):
        return None
    want = last_block_end(tl) + float((jload(spec, {}) or {}).get("end_hold_s") or 0.0)
    if abs(dur(fin) - want) > 0.1:
        return None                                      # the voice change moved the timing: the picture has to follow it
    return (f"only voice files changed since {os.path.basename(fin)} was rendered ({len(newer_voice)}, e.g. "
            + ", ".join(os.path.relpath(p, job.dir) for p in newer_voice[:3]) + ") and the narration is the same length")


def last_block_end(tl):
    b = tl["blocks"][-1]
    return b["start"] + b["dur"]


def text_safe_gate(job, log, key, what, **kw):
    """Ty 14 Nov 2026: a text card pushed in so far that its words ran off both edges. check-text-safe.py reads every text box of every
    graphic (card image geometry through the plate's real camera move, engine HTML layout in headless Chrome, and on the delivered
    file the card's zoom recovered from the pictures); any word outside the title-safe area, a push over 5% on a text card or any
    push on a split / two-panel / compare card stops the run."""
    cmd = job.C(key, **kw)
    if not cmd:
        return
    code, txt = run(job, log, "pro", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        lines = [l for l in txt.splitlines() if "FAIL" in l or l.strip().startswith("->")]
        raise Gate(f"TEXT-SAFE gate ({what}): words outside the safe area, or a card pushed too far (desk/notes.md 14 Nov, text cards must be fully readable):" + chr(10)
                   + chr(10).join(lines)[:3500]
                   + chr(10) + "Fix the plan (reflow or shrink the text, plate push 0 on split / compare cards) or the card; never crop. Full list: work/textsafe/report.json")
    log(f"  text-safe ({what}): " + (txt.strip().splitlines()[-1] if txt.strip() else "PASS"))


def onscreen_gate(job, log, what):
    """check-onscreen-text.py (Chip 15 Nov 2026; desk/notes.md 'No team wording on screen, ever'): raises Gate with every hit, returns the PASS line."""
    cmd = job.C("onscreen")
    if not cmd or job.a.dry_run:
        return None
    code, txt = run(job, log, "text", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        raise Gate(f"ON-SCREEN TEXT gate ({what}): team wording on a frame (desk/notes.md 15 Nov: viewer words only, one source line per frame):" + chr(10)
                   + chr(10).join(l for l in txt.splitlines() if "FAIL" in l)[:3500]
                   + chr(10) + "Fix the string in the map / card builder or the plan (work/make-maps.py, make-pro-assets.py, pro-scenes.json); python studio/tools/check-onscreen-text.py JOB lists every hit.")
    last = (txt.strip().splitlines() or ["PASS"])[-1]
    log(f"  on-screen text ({what}): {last}")
    return last


def graphics_gate(job, log, what):
    """footage_graphics.py (Chip 15 Nov 2026, Marshal R3-1): no plate, run or Short piece plays a stretch of an outlet copy that carries the outlet's own graphic."""
    cmd = job.C("graphics")
    if not cmd or job.a.dry_run or not os.path.exists(job.p("footage-graphics.json")):
        return None
    code, txt = run(job, log, "pro", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        raise Gate(f"OUTLET-GRAPHICS gate ({what}): our picture would show a news outlet's own headline box / logo (CLAUDE.md: footage without the copier's graphics):" + chr(10)
                   + chr(10).join(l for l in txt.splitlines() if "FAIL" in l)[:3500]
                   + chr(10) + "Start the plate / segment after the graphic span (footage-graphics.json), or add the span when a new source is used: python studio/tools/footage_graphics.py JOB --scan")
    last = (txt.strip().splitlines() or ["PASS"])[-1]
    log(f"  outlet graphics ({what}): {last}")
    return last


def freeze_plan_gate(job, log, what):
    """check-long-sync.py --only freezeplan,chapter (Chip 15 Nov 2026): no tape still, no frozen card, no dissolve into or out of a chapter beat, checked on the plan before the render."""
    cmd = job.C("freeze_plan")
    if not cmd or job.a.dry_run:
        return None
    code, txt = run(job, log, "pro", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        lines = [l for l in txt.splitlines() if l.startswith("  - ") or "FAIL" in l]
        raise Gate(f"FREEZE/CHAPTER gate ({what}): a still under narration over 1 s, or a dissolve next to a chapter title (desk/notes.md 15 Nov):" + chr(10) + chr(10).join(lines)[:3500]
                   + chr(10) + "Tape stills become clips (work/chip-r15-plan.py), cards wipe in (plate.card_reveal, automatic), chapter beats are hard cuts (pro-look chapter_cut_rules, automatic).")
    last = (txt.strip().splitlines() or ["PASS"])[-1]
    log(f"  freeze/chapter plan ({what}): {last}")
    return last


def tape_clock_gate(job, log, short):
    """tape_clock.py --shorts (Chip 16 Nov 2026, judge long-r7): a muted tape plate never runs out of tape and holds its last frame under the narrator (plan, exact; plate.py / pro-short.py also raise)."""
    cmd = job.C("tapeclock_short", short=short)
    if not cmd or job.a.dry_run:
        return None
    code, txt = run(job, log, "shorts", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        lines = [l for l in txt.splitlines() if l.startswith("  - ") or "FAIL" in l]
        raise Gate(f"TAPE-CLOCK gate ({short}): a tape plate runs out of tape and would hold its last frame under the narrator (Ty 15 Nov: no still over 1.0 s):" + chr(10) + chr(10).join(lines)[:3000]
                   + chr(10) + "Fix: a later or earlier `start` inside the clip, or a longer clip.")
    last = (txt.strip().splitlines() or ["PASS"])[-1]
    log(f"  tape clock ({short}): {last}")
    return last


def tape_gate(job, log, key, what):
    """check-tape-overlays.py (Chip 15 Nov 2026): titles and labels never cover the official footage. Returns the PASS line; raises Gate with the failing rows."""
    cmd = job.C(key)
    if not cmd or job.a.dry_run:
        return None
    code, txt = run(job, log, "checks", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        lines = [l for l in txt.splitlines() if l.startswith("FAIL") or "FAIL ->" in l]
        raise Gate(f"TAPE-OVERLAYS gate ({what}): our titles / tags cover the official footage (desk/notes.md 15 Nov, titles and labels never cover the official footage):"
                   + chr(10) + chr(10).join(lines)[:3500]
                   + chr(10) + "Chapter titles go on narration, never on tape; the source tag is one small corner line for its first 3-4 s; nothing over a face. Full rows: work/tape-overlays.json")
    last = (txt.strip().splitlines() or ["PASS"])[-1]
    log(f"  tape overlays ({what}): {last}")
    return last


def sync_gate(job, log, what):
    """check-long-sync.py (Chip 15 Nov 2026): fps, cadence, cut-sync, ghosting, dead air / the drone under silent tape, end screen. Raises Gate with the failing rows; returns the PASS line."""
    cmd = job.C("sync_long")
    if not cmd or job.a.dry_run:
        return None
    if not job.evidence_led():      # Chip 17 Nov 2026 (Marshal A3): narrated-long delivers out/pro-long.mp4; check-long-sync builds its timeline from the narration's
        cmd = [f"out/{PRO_OUT}.mp4" if c == f"out/{EVID_OUT}.mp4" else c for c in cmd]
    cmd = cmd + ["--json", job.p("work", "long-sync", "report.json")]
    code, txt = run(job, log, "checks", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        lines = [l for l in txt.splitlines() if l.startswith("  - ") or l.startswith("CHECK-LONG-SYNC")]
        raise Gate(f"LONG-SYNC gate ({what}): the delivered picture or sound timing is wrong (desk/notes.md 15 Nov: no picture lag, tape at its own frame rate, hard cuts between tape, the drone under silent tape, the end screen):"
                   + chr(10) + chr(10).join(lines)[:3500]
                   + chr(10) + "Rows: work/long-sync/report.json (python studio/tools/check-long-sync.py JOB --json ...). Fix: job.json fps, evidence.py / pro-look cut rules, evidence-cuts.json end_screen, deadair-ok.json for a logged beat.")
    last = (txt.strip().splitlines() or ["PASS"])[-1]
    log(f"  long sync ({what}): {last}")
    return last


def anchors_gate(job, log):
    code, txt = run(job, log, "pro", job.C("anchors"), heavy=False, ok_codes=(0, 1), quiet=True)
    if code or "only the OLD voiced text" in txt:
        raise Gate("scene-plan anchors are missing (pro-look would stop or mis-time):\n" + "\n".join(
            l for l in txt.splitlines() if "MISSING" in l or "block words" in l or "OLD voiced" in l)[:3000])


def us_english_gate(job, log, what):
    """check-onscreen-text.py --us-english (Chip 16 Nov 2026): every string we DRAW reads as American English (Ty 15 Nov: "in the hospital"). A quote from the record, or a string that must stay,
    goes in JOB/us-english-ok.json."""
    cmd = job.C("us_english")
    if not cmd or job.a.dry_run:
        return None
    code, txt = run(job, log, "pro", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        raise Gate(f"US-ENGLISH gate ({what}): drawn text is not American English (Ty 15 Nov):" + chr(10) + chr(10).join(l for l in txt.splitlines() if "FAIL" in l)[:3000]
                   + chr(10) + "Fix the string in the plan / card builder (work/make-pro-assets.py, make-maps.py, pro-scenes.json); python studio/tools/check-onscreen-text.py JOB --us-english lists every hit; a deliberate one goes in JOB/us-english-ok.json.")
    last = (txt.strip().splitlines() or ["PASS"])[-1]
    log(f"  US English ({what}): {last}")
    return last


def names_audit_gate(job, log, scope, what):
    """Chip 16 Nov 2026 (Ty: "the mispronunciation should never happen again and never be shown to me"): the NAME AUDIT before any voice is paid for (name_gate.py part a).
    A proper noun with no checked names.json entry, a respelling that does not reach the voice, or an unfamiliar name Ty has not picked stops the run HERE; a needs_ty entry
    in job.json makes the Studio push Ty."""
    if job.a.dry_run:
        return None
    sys.path.insert(0, TOOLS)
    import name_gate
    r = name_gate.audit(job.dir.replace(chr(92), "/"), scope, needs=True)
    if not r["ok"]:
        raise Gate(f"NAME AUDIT ({what}): stopped BEFORE voicing, no ElevenLabs credits spent (desk/notes.md 16 Nov: a name needs a checked pronunciation, a respelling that reaches the voice, and Ty's pick if unfamiliar):" + chr(10)
                   + chr(10).join("  - " + p_ for p_ in r["problems"])[:3000] + chr(10) + "Fix names.json / pronounce.json (Atlas, Chip) or wait for Ty's pick on Say it right (a needs_ty entry was added: the Studio pushes him).")
    log(f"  name audit ({what}): {r['names']} proper nouns, all checked / respelled / picked")
    return f"{r['names']} names"


def ledger_gates(job, log, files, what):
    """Chip 16 Nov 2026: after the final-frame scan, record the NAME gate for each finished file in JOB/gates.json (the Studio shows a file only when final-frames AND names are PASS on it;
    schedule.py refuses a file with a missing or failed entry). A FAIL here does not raise (the build is done); it is the reason the file stays 'Being checked' and it is listed for Ace."""
    if job.a.dry_run:
        return None
    sys.path.insert(0, TOOLS)
    import name_gate, gates_ledger as GL
    res = []
    for f in files:
        rel = os.path.relpath(f, job.dir).replace(chr(92), "/")
        bn = os.path.basename(f)
        m_ = re.match(r"(?:pro-)?(short-\d+)", bn)
        scope = m_.group(1) if m_ else "long"
        r = name_gate.evaluate(job.dir.replace(chr(92), "/"), scope, rerun=False, needs=False)
        GL.record(job.dir, rel, "names", "PASS" if r["ok"] else "FAIL", {"summary": r["summary"], "problems": r["problems"], "soft": r["phones"].get("soft_list", [])})
        log(f"  gate ledger ({what}): {rel} names {'PASS' if r['ok'] else 'FAIL'}: {r['summary']}")
        if scope != "long":      # voice-speed gate (Eagle, 17 Nov 2026): a block stretched after voicing fails the file
            try:
                import importlib.util
                sp_ = importlib.util.spec_from_file_location("cvs", os.path.join(TOOLS, "check-voice-speed.py")); cvs_ = importlib.util.module_from_spec(sp_); sp_.loader.exec_module(cvs_)
                n_, bad_ = cvs_.clip_check(job.dir, scope)
                GL.record(job.dir, rel, "voice-speed", "PASS" if not bad_ else "FAIL", "; ".join(bad_) or f"{n_} blocks within 1% of their takes")
                log(f"  gate ledger ({what}): {rel} voice-speed {'PASS' if not bad_ else 'FAIL'}")
                if bad_:
                    job.todo.append(f"Ace: {rel} stays 'Being checked': voice speed changed: " + "; ".join(bad_)[:300])
            except Exception as ex_:
                log(f"  voice-speed gate could not run for {rel}: {ex_}")
        try:      # decoded-peak gate (Eagle, 18 Nov 2026; Ty: "staticy ... too loud"): decoded peak <= -1 dBFS and no 20 s stretch > 1.5 LU over the whole
            import importlib.util
            sp_ = importlib.util.spec_from_file_location("cdp", os.path.join(TOOLS, "check-decoded-peak.py")); cdp_ = importlib.util.module_from_spec(sp_); sp_.loader.exec_module(cdp_)
            ok_, bad_, nums_ = cdp_.check(f)
            GL.record(job.dir, rel, "decoded-peak", "PASS" if ok_ else "FAIL", "; ".join(bad_) or str(nums_))
            log(f"  gate ledger ({what}): {rel} decoded-peak {'PASS' if ok_ else 'FAIL'} {nums_}")
            if not ok_:
                job.todo.append(f"Ace: {rel} stays 'Being checked': decoded-peak FAIL: " + "; ".join(bad_)[:300] + " (python studio/tools/remaster-peak.py SRC OUT)")
        except Exception as ex_:
            log(f"  decoded-peak gate could not run for {rel}: {ex_}")
        if scope == "long" and os.path.basename(rel).startswith(("pro-long", "evidence-long")):      # voice-scratch gate (Chip, 18 Nov 2026; Ty: "scratching in the voice"): the voice stays lossless, tamed, and the 2-8 kHz band matches the delivered takes
            try:
                import subprocess as sp_x
                rr_ = sp_x.run([sys.executable, os.path.join(TOOLS, "check-voice-scratch.py"), job.dir, "--audio", rel, "--record", rel], capture_output=True, text=True)
                log(f"  gate ledger ({what}): {rel} voice-scratch {'PASS' if rr_.returncode == 0 else 'FAIL'}: " + (rr_.stdout.strip().splitlines() or ["?"])[0][:200])
                if rr_.returncode != 0:
                    job.todo.append(f"Ace: {rel} stays 'Being checked': voice-scratch FAIL (the voice went through a lossy generation or an HF burst is untamed): " + rr_.stdout[-300:])
            except Exception as ex_:
                log(f"  voice-scratch gate could not run for {rel}: {ex_}")
        if not r["ok"]:
            job.todo.append(f"Ace: {rel} stays 'Being checked' in the Studio: name gate FAIL: " + "; ".join(r["problems"])[:300])
        st = GL.status(job.dir, rel)
        res.append(f"{bn} {st['state']}")
    return ", ".join(res)


def frames_gate(job, log, files, what):
    """check-final-frames.py (Chip 16 Nov 2026): the finished file(s), every frame at full frame rate. Any flag fails; rows give the final-video time."""
    if job.a.dry_run:
        return None
    base = job.C("frames_file", file="{file}")  # Ace 17 Nov 2026: keep the {file} placeholder; it is filled per file below (was KeyError: 'file')
    if not base:
        return None
    bad, lasts = [], []
    for f in files:
        cmd = [x.replace("{file}", f.replace(chr(92), "/")).replace("{job}", job.dir.replace(chr(92), "/")) if isinstance(x, str) else x for x in base]
        code, txt = run(job, log, "checks", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
        lasts.append((txt.strip().splitlines() or ["PASS"])[-1])
        if code:
            bad.append(os.path.basename(f) + chr(10) + chr(10).join(l for l in txt.splitlines() if "FAIL" in l)[:1800])
    if bad:
        raise Gate(f"FINAL-FRAMES gate ({what}): a shot of 0.5 s or less, or a single frame that is not part of either neighbouring picture, in the FINISHED file (Ty 16 Nov: the flash at 6:58.3 and 11:14.6):" + chr(10)
                   + (chr(10) + chr(10)).join(bad) + chr(10) + "Trim the piece's tail / the stray insert at that join, or list a source's own jump with a reason in JOB/final-frames-ok.json.")
    log(f"  final frames ({what}): {lasts[-1] if lasts else 'no file'}")
    return lasts[-1] if lasts else None


def viewer_gate(job, log, key, what):
    """viewer-pass.py (Chip 16 Nov 2026): any flag fails; the rows say where (final-video time) and what to change (viewer-fix.py applies the plan fixes)."""
    cmd = job.C(key)
    if not cmd or job.a.dry_run:
        return None
    code, txt = run(job, log, "pro" if key == "viewer_plan" else "checks", cmd, heavy=False, ok_codes=(0, 1), quiet=True)
    if code:
        raise Gate(f"VIEWER-PASS gate ({what}): a normal viewer could not read or follow this (Ty 16 Nov: a card up for 1 s cannot be read; no flash shots; text that fits; no gap inside a phrase):" + chr(10)
                   + chr(10).join(l for l in txt.splitlines() if "FAIL" in l)[:3500] + chr(10) + "Plan fixes: python studio/tools/viewer-fix.py JOB --apply (lengthens or cuts cards, takes out flash shots; lists every change).")
    last = (txt.strip().splitlines() or ["PASS"])[-1]
    log(f"  viewer pass ({what}): {last}")
    return last


def chapters_probe_gate(job, log, evid):
    """Read-only chapter check on the sound-only splice's timeline (what chapters_fix would find after the render): at least 3 chapters, none under 10 s, as many as packaging.json lists."""
    tl = jload(job.o(evid + ".timeline.json"), {}) or {}
    tch = tl.get("chapters", [])
    end = float(tl.get("total") or 0)
    if len(tch) < 3:
        raise Gate(f"only {len(tch)} chapters in the spliced timeline: YouTube needs at least 3 ('## Chapter' headings, Quill)")
    times = [0.0] + [float(c["time"]) for c in tch[1:]]
    short = [(tch[i]["title"], round(b - a, 1)) for i, (a, b) in enumerate(zip(times, times[1:] + [end])) if b - a < 10.0]
    if short:
        raise Gate(f"chapters shorter than 10 s (YouTube drops them all): {short}")
    pchap = job.pack.get("chapters")
    if pchap and len(pchap) != len(tch):
        raise Gate(f"packaging.json has {len(pchap)} chapters, the video will have {len(tch)} ({', '.join(c['title'] for c in tch)}): Caddie re-maps the titles BEFORE the render")
    log(f"  chapters: {len(tch)} in the spliced timeline" + (f", packaging.json lists {len(pchap)}" if pchap else ""))
    return f"{len(tch)} chapters"


def run_gate_cmd(job, log, key, title, fail_re=r"FAIL|^  - ", ok_codes=(0, 1), heavy=False, what=""):
    """Run one probe tool; a non-zero exit is a Gate whose message is the tool's own FAIL lines."""
    cmd = job.C(key)
    if not cmd:
        return "switched off"
    code, txt = run(job, log, "pro", cmd, heavy=heavy, ok_codes=ok_codes, quiet=True)
    if code:
        lines = [l for l in txt.splitlines() if re.search(fail_re, l)]
        raise Gate(f"{title}:" + chr(10) + chr(10).join(lines)[:3000])
    return (txt.strip().splitlines() or ["PASS"])[-1]


def audio_probe_gates(job, log):
    """Tier 3 (Chip 16 Nov 2026, efficiency audit: 5 of 25 Patterson runs failed AFTER a 45-66 min render on checks that read only the SOUND or the timeline). pro-look --stage audio builds and masters the
    narration's sound (about 45 s, no picture), evidence.py --audio-only splices the cached tape runs into it (about 1-3 min, no picture piece is cut) and every check that reads sound or timeline runs on
    THAT: check-soft hand-offs, the .srt end and last caption, the chapter count, dead air and the drone under silent tape, the end screen's length, and the plan-mode tape-overlay geometry.
    On Patterson the probe's timeline equals the delivered one (parts, chapters, .srt byte for byte) and check-soft reads the same numbers within 0.2 dB."""
    fails = []

    def go(label, fn):
        t0 = time.time()
        try:
            r = fn()
            log(f"  [probe] {label}: PASS ({time.time() - t0:.0f} s) {r or ''}")
        except Gate as g:
            log(f"  [probe] {label}: FAIL ({time.time() - t0:.0f} s)")
            fails.append(f"[{label}] {g}")

    if not os.path.exists(job.p("evidence-cuts.json")):
        return
    t0 = time.time()
    run(job, log, "pro", job.C("audio_stage"), quiet=True)                       # the narration's sound alone (words are cached by audio hash)
    run(job, log, "pro", job.C("runs_cached"), quiet=True)                       # the official runs (cached by their own signature: seconds; the first time a job runs them they are needed anyway)
    run(job, log, "pro", job.C("audio_splice"), quiet=True)
    log(f"  [probe] sound-only splice built in {time.time() - t0:.0f} s -> out/evidence-audioprobe.wav (+ .timeline.json, .srt)")
    go("check-soft hand-offs", lambda: run_gate_cmd(job, log, "soft_probe", "a narrator<->tape switch is abrupt or clips his last word (evidence.py --check-soft, on the sound-only splice)"))
    go(".srt end + last caption", lambda: srt_check_evidence(job, log, evid="evidence-audioprobe", probe=True))
    go("chapter count", lambda: chapters_probe_gate(job, log, "evidence-audioprobe"))
    go("dead air + end screen sound", lambda: run_gate_cmd(job, log, "sync_probe", "dead air, the drone under silent tape or the end screen's length (check-long-sync deadair,endscreen, on the sound-only splice)"))
    go("tape overlays (plan mode)", lambda: run_gate_cmd(job, log, "tape_plan", "our titles / tags / labels cover the official footage or sit on the tape's own stamp (check-tape-overlays --plan)", fail_re=r"^FAIL|FAIL ->|^\s+FAIL"))
    if fails:
        raise Gate("PRE-RENDER AUDIO/TIMELINE gates failed (found in seconds, not after the picture render):" + chr(10) + chr(10).join(fails))


def prerender_gates(job, log, probe=True):
    """EVERY check that needs only the plan, the text, the sound or the timeline, before the picture render (Ty 15 Nov: "this video has taken like a day and a half"; the audit counted 5 runs that failed
    only after a 45-66 min render). Cheapest first; a tier that fails stops the run before the next, slower tier starts, and reports ALL of its own failures at once (Marshal found several per round).
      tier 1 (seconds)   scene-plan anchors, name phonemes, place on screen = place spoken, team words on screen, American English of drawn text, outlet graphics in the plan
      tier 2 (to a few minutes, cached to seconds)  freeze / chapter / tape-still plan, text-safe + overlaps + map-heading crop (engine page in headless Chrome)
      tier 3 (about 3 min)   the sound-only probe (audio_probe_gates) for evidence-led jobs
    The gate table (seconds per gate) goes to the log."""
    rows = []

    def tier(name, gates):
        fails, first = [], len(rows)
        for label, fn in gates:
            t0 = time.time()
            try:
                fn()
                rows.append((label, "pass", time.time() - t0))
            except Gate as g:
                rows.append((label, "FAIL", time.time() - t0))
                fails.append(f"[{label}] {g}")
        log(f"  pre-render {name}: " + ", ".join(f"{l} {s} {sec:.0f} s" for l, s, sec in rows[first:]))
        if fails:
            raise Gate(f"PRE-RENDER gates failed in {name} ({sum(r[2] for r in rows):.0f} s in, nothing rendered; fix, then run again):" + chr(10) + chr(10).join(fails))

    tier("tier 1 (plan and text, seconds)", [
        ("anchors", lambda: anchors_gate(job, log)),
        ("name-phones", lambda: name_phones_gate(job, log, "pro step, before the render", scopes=["long"])),
        ("place match", lambda: place_gate(job, log, "placematch", "long plan, before the render")),
        ("team words", lambda: onscreen_gate(job, log, "pro step, before the render")),
        ("US English", lambda: us_english_gate(job, log, "pro step, before the render")),
        ("outlet graphics", lambda: graphics_gate(job, log, "pro step, before the render"))])
    tier("tier 2 (plan geometry)", [
        ("freeze/chapter/tape plan", lambda: freeze_plan_gate(job, log, "plan, before the render")),
        ("text-safe + overlaps + map headings", lambda: text_safe_gate(job, log, "textsafe", "plan, before the render")),
        ("viewer pass (plan + voice)", lambda: viewer_gate(job, log, "viewer_plan", "plan and voice, before the render"))])
    if probe:
        t0 = time.time()
        try:
            audio_probe_gates(job, log)
            rows.append(("audio probe", "pass", time.time() - t0))
        except Gate:
            rows.append(("audio probe", "FAIL", time.time() - t0))
            log("  pre-render gate times: " + ", ".join(f"{l} {s} {sec:.0f} s" for l, s, sec in rows))
            raise
    log("  pre-render gate times: " + ", ".join(f"{l} {s} {sec:.0f} s" for l, s, sec in rows) + f" (total {sum(r[2] for r in rows):.0f} s)")


def step_pro(job, log):
    spec = job.p("pro-scenes.json")
    if not os.path.exists(spec):
        raise Gate("pro-scenes.json is missing: Chip writes the scene plan (desk/team/chip.md 'Pro look') before the render")
    clean, tlp = job.o(f"{NAME}-nomusic.mp4"), job.o(f"{NAME}.timeline.json")
    if not os.path.exists(clean):
        raise Gate("no clean voice: run --from assemble")
    out = job.o(PRO_OUT + ".mp4")
    newest_input = max(mtime(clean), mtime(spec), mtime(tlp), mtime(job.p("visuals.json")))
    up_to_date = os.path.exists(out) and mtime(out) > newest_input and not job.a.force_render
    prerender_gates(job, log, probe=job.evidence_led() and not up_to_date)
    if job.a.gates_only:
        return "gates only: every pre-render gate passes; nothing rendered (--gates-only)"
    if up_to_date:
        log(f"  {PRO_OUT}.mp4 is newer than the voice, the scene plan and the timeline: up to date, not re-rendered")
    else:
        t0 = time.time()
        _, txt = run(job, log, "pro", job.C("pro"), quiet=False)
        # Lesson 12 Nov 2026: pro-look once printed nothing and exited, and the chain thought it was done.
        if not os.path.exists(out) or mtime(out) < t0:
            raise Gate(f"pro-look.py exited without writing {out} (it stopped early). Read work/oneshot/pro-*.log")
        if not re.search(r"finish \d+s; total", txt):
            raise Gate("pro-look.py did not print its finish line: the render did not complete")
        if mtime(job.p("work", "pro", "last-build.json")) < t0:
            raise Gate("work/pro/last-build.json was not rewritten: the render did not complete")
    tl = jload(tlp)
    want, got = last_block_end(tl), dur(out)
    want += float((jload(spec, {}) or {}).get("end_hold_s") or 0.0)      # Chip 17 Nov 2026: the narrated-long end screen (plan end_hold_s) runs on after the last word
    if abs(got - want) > 0.6:
        raise Gate(f"{PRO_OUT}.mp4 is {got:.2f} s but the timeline ends at {want:.2f} s: built from another voice")
    if mtime(out) < mtime(clean):
        raise Gate(f"{PRO_OUT}.mp4 is older than the voice")
    lb = jload(job.p("work", "pro", "last-build.json"), {}) or {}
    if lb.get("budget_flags"):
        raise Gate("effects budget flags (Ty 11 Nov, 'happy medium'): " + "; ".join(map(str, lb["budget_flags"])))
    note = f"{PRO_OUT}.mp4 {got:.1f} s, budget flags none, audio {lb.get('audio', {})}"
    if job.evidence_led():
        note += "; " + step_evidence(job, log)
        text_safe_gate(job, log, "textsafe_video", f"delivered file {EVID_OUT}.mp4", video=job.o(EVID_OUT + ".mp4"))
    else:
        text_safe_gate(job, log, "textsafe_video", f"delivered file {PRO_OUT}.mp4", video=out)
    return note


def step_evidence(job, log):
    """Playbook v3 F1 (evidence-led): after the narration build is rendered (pro-long.mp4), evidence.py renders every official
    run (own sound, subtitles, bleeps, bug cover, blur) and splices them between the narrator blocks. out/evidence-long.mp4
    (+ .srt, .timeline.json) is the DELIVERED file: every later check reads it. Gates: the cuts file fits the script's
    EVIDENCE slots; the file was written this run and is as long as its own timeline; evidence 60-70% and narration 30%+
    of the runtime (evidence-plan.md budget); no official run under 15 s (unless the cuts file marks it short_ok, e.g. a replay) or over 8 min."""
    cuts = job.p("evidence-cuts.json")
    if not os.path.exists(cuts):
        raise Gate("evidence-cuts.json is missing: Chip writes the cut list from the transcripts (studio/tools/evidence-cuts.schema.md) before the splice")
    code, txt = run(job, log, "pro", job.C("evidence_check"), heavy=False, ok_codes=(0, 1, 2), quiet=True)
    if code:
        raise Gate("evidence-cuts.json does not fit the script (evidence.py --check):\n" + ("\n".join(
            l for l in txt.splitlines() if l.startswith(("ERROR", "evidence.py")))[:3000] or txt[-1500:]))
    narr, out, tlp = job.o(PRO_OUT + ".mp4"), job.o(EVID_OUT + ".mp4"), job.o(f"{NAME}.timeline.json")
    import glob
    newest = max([mtime(narr), mtime(tlp), mtime(cuts)] + [mtime(f) for f in glob.glob(job.p("work", "words-*.json"))])
    if os.path.exists(out) and mtime(out) > newest and not job.a.force_render:
        log(f"  {EVID_OUT}.mp4 is newer than the narration build, the cut list and the transcripts: up to date, not re-spliced")
    else:
        t0 = time.time()
        run(job, log, "pro", job.C("evidence"), quiet=False)
        if not os.path.exists(out) or mtime(out) < t0:
            raise Gate(f"evidence.py exited without writing {out}. Read work/oneshot/pro-*.log")
    etl = jload(job.o(EVID_OUT + ".timeline.json"), {}) or {}
    total = float(etl.get("total") or 0)
    got = dur(out)
    if not total or abs(got - total) > 0.6:
        raise Gate(f"{EVID_OUT}.mp4 is {got:.2f} s but its timeline says {total:.2f} s: re-splice (--force-render)")
    sh = etl.get("shares") or {}
    ev, nar = float(sh.get("evidence") or 0), float(sh.get("narration") or 0)
    # Echo/Quinn 13 Nov 2026: a run marked "short_ok" in evidence-cuts.json (a 4-5 s replay of the hook line) is exempt from the 15-s floor
    short_ok = {r.get("id") for r in (jload(cuts, {}) or {}).get("runs", []) if r.get("short_ok")}
    odd = [(r["id"], r["duration"]) for r in etl.get("runs", []) if (r["duration"] < 15 and r["id"] not in short_ok) or r["duration"] > 480]
    bad = []
    if nar < 0.30:
        bad.append(f"narration is {nar:.0%} of the runtime (the floor is 30%): trim the clips, never the narration")
    if ev > 0.70:
        bad.append(f"evidence is {ev:.0%} of the runtime (plan 60-70%)")
    if odd:
        bad.append("runs under 15 s or over 8 min: " + ", ".join(f"{i} ({d:.0f} s)" for i, d in odd))
    if bad:
        raise Gate("evidence splice out of plan:\n" + "\n".join("  - " + b for b in bad))
    if ev < 0.60:
        job.todo.append(f"Chip: evidence is {ev:.0%} of the runtime (plan 60-70%); more tape or fewer narrator minutes")
    job.reads.append(f"Evidence splice: {total / 60:.1f} min, evidence {ev:.0%} / narration {nar:.0%} / holds {1 - ev - nar:.1%}; "
                     f"{len(etl.get('runs', []))} runs ({', '.join(str(round(r['duration'])) + ' s' for r in etl.get('runs', []))}); "
                     f"loudness {(etl.get('loudness') or {}).get('lufs')} LUFS (evidence.py).")
    return f"{EVID_OUT}.mp4 {got:.1f} s, evidence {ev:.0%} / narration {nar:.0%}, {len(etl.get('runs', []))} runs"


# ---------------------------------------------------------------- step: checks
def loudness(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    s = r.stderr[r.stderr.rfind("Summary:"):]
    i = re.search(r"I:\s+(-?[\d.]+) LUFS", s)
    tp = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", s)
    return (float(i.group(1)) if i else None), (float(tp.group(1)) if tp and tp.group(1) != "-inf" else None)


def picture_scan(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-an", "-vf",
                        "scale=480:-2,blackdetect=d=0.5:pic_th=0.98,freezedetect=n=0.003:d=4", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    blacks = [(float(a), float(b)) for a, b in re.findall(r"black_start:(-?[\d.]+) black_end:(-?[\d.]+)", r.stderr)]
    fr = re.findall(r"freeze_start: (-?[\d.]+)|freeze_duration: (-?[\d.]+)", r.stderr)
    starts = [float(a) for a, _ in fr if a]
    durs = [float(b) for _, b in fr if b]
    return blacks, list(zip(starts, durs))


def ai_clips(job):
    """Generated (AI) video in the job's plans: recon-*.mp4 (the old RunPod text-to-video clips) or ai_generated."""
    ok = set(job.job.get("ai_clips_approved", []))
    found = set()
    def walk(o):
        if isinstance(o, dict):
            if o.get("ai_generated") is True:
                found.add(str(o.get("video") or o.get("clip") or o.get("image") or o.get("src") or o))
            if re.search(r"generated with", str(o.get("credit", "")), re.I):
                found.add(str(o.get("video") or o.get("image") or o.get("credit")))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and re.search(r"(?:^|/)recon-[^/]*\.(?:mp4|mov|webm)$", o, re.I):
            found.add(o)
    for f in ("visuals.json", "pro-scenes.json", "pro-shorts-plan.json"):
        walk(jload(job.p(f), {}))
    return sorted(x for x in found if os.path.basename(x) not in ok and x not in ok)


def chapters_fix(job, log, locked):
    """Ty 12 Nov 2026 ("chapter marks"): YouTube chapters computed from the final timeline, rewritten everywhere
    they appear in packaging.json (the chapters list, chapters_text and every chapter line in the descriptions)."""
    ev_led = job.evidence_led()
    tl = jload(job.o(f"{EVID_OUT if ev_led else NAME}.timeline.json"), {}) or {}   # F1: chapters from evidence-long.timeline.json (runs + blocks)
    tch = tl.get("chapters", [])
    end = (tl.get("total") or 0) if ev_led else (last_block_end(tl) if tl.get("blocks") else 0)
    if len(tch) < 3:
        raise Gate(f"only {len(tch)} chapters in the script: YouTube needs at least 3 ('## Chapter' headings, Quill)")
    times = [0.0] + [float(c["time"]) for c in tch[1:]]
    lens = [b - a for a, b in zip(times, times[1:] + [end])]
    short = [(tch[i]["title"], round(l, 1)) for i, l in enumerate(lens) if l < 10.0]
    if short:
        raise Gate(f"chapters shorter than 10 s (YouTube drops them all): {short}")
    pk = job.pack
    pchap = pk.get("chapters")
    if not pchap:
        new_list = [{"time": yt_time(t), "title": c["title"]} for t, c in zip(times, tch)]
        job.todo.append("Caddie: packaging.json had no chapters; oneshot wrote the script's chapter names, rewrite them to tease (Ty 12 Nov)")
    else:
        if len(pchap) != len(tch):
            raise Gate(f"packaging.json has {len(pchap)} chapters, the video has {len(tch)}: Caddie re-maps the titles, then run again")
        new_list = [{**c, "time": yt_time(t)} for t, c in zip(times, pchap)]
    old_by_title = {c["title"]: c.get("time") for c in (pchap or [])}
    changed = [(c["title"], old_by_title.get(c["title"]), c["time"]) for c in new_list if old_by_title.get(c["title"]) != c["time"]]
    newpk = dict(pk)
    newpk["chapters"] = new_list
    lines = "\n".join(f"{c['time']} {c['title']}" for c in new_list)
    def fix_text(s):
        n = 0
        for c in new_list:
            # Ace 20 Nov 2026: [ \t]*$ not \s*$ (\s* ate the newline and a following blank line in the Wanderer description)
            pat = re.compile(r"^(\d{1,2}:)?\d{1,2}:\d{2}([ \t]+)" + re.escape(c["title"]) + r"[ \t]*$", re.M)
            s, k = pat.subn(lambda m: c["time"] + m.group(2) + c["title"], s)
            n += k
        return s, n
    in_text = {}
    for k, v in pk.items():
        if isinstance(v, str) and re.search(r"^0:00\s", v, re.M):
            newpk[k], n = fix_text(v)
            in_text[k] = n
            if n != len(new_list):
                job.todo.append(f"Caddie: packaging.json '{k}' has {n} of {len(new_list)} chapter lines matching the chapter titles; check it by hand")
    if "chapters_text" in pk:
        newpk["chapters_text"] = lines
    if newpk != pk:
        newpk["chapters_status"] = f"times from out/{EVID_OUT if ev_led else NAME}.timeline.json (= out/{job.delivered()}.mp4 timing) by oneshot.py {now()}"
    log(f"  chapters: {len(new_list)} (" + ", ".join(f"{c['time']}" for c in new_list) + ")" +
        (f"; in text fields: {in_text}" if in_text else ""))
    if not changed and newpk.get("chapters_text", lines) == pk.get("chapters_text", lines) and all(newpk[k] == pk[k] for k in in_text):
        log("  chapters already match the final timeline")
        return "chapters match"
    for t, a_, b_ in changed:
        log(f"    {t}: {a_} -> {b_}")
    if locked and not job.a.force:
        raise Gate(f"chapters are stale in packaging.json ({len(changed)} change(s) listed above) but the job is locked; "
                   "Caddie fixes them by hand, or run with --force")
    if job.a.dry_run:
        return f"would rewrite {len(changed)} chapter time(s)"
    if not os.path.exists(job.p("packaging.json")):      # Chip 18 Nov 2026: no packaging.json yet (Caddie makes it): nothing to rewrite, and the step must not crash
        log("  no packaging.json yet: chapters not written (Caddie)")
        return "no packaging.json yet"
    bak = job.p(f"packaging.before-oneshot-{datetime.datetime.now().strftime('%Y%m%d-%H%M')}.json")
    shutil.copy(job.p("packaging.json"), bak)
    # Ace 20 Nov 2026: re-read packaging.json NOW and write only the chapter keys on top. The run loaded it at start
    # (job.pack), and on the Wanderer a 17:37 run wrote that stale copy back at 17:55, wiping Caddie's 17:54 edits.
    disk = jload(job.p("packaging.json"), {}) or {}
    merged = dict(disk)
    merged["chapters"] = new_list
    if "chapters_text" in disk:
        merged["chapters_text"] = lines
    for k in in_text:
        if isinstance(disk.get(k), str):
            merged[k] = fix_text(disk[k])[0]
    if merged != disk:
        merged["chapters_status"] = newpk.get("chapters_status", disk.get("chapters_status"))
    json.dump(merged, open(job.p("packaging.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    newpk = merged
    job.pack = newpk
    log(f"  packaging.json chapters rewritten (backup {os.path.basename(bak)})")
    return f"rewrote {len(changed)} chapter time(s)"


def srt_check_evidence(job, log, evid=None, probe=False):
    """F1: out/evidence-long.srt is written by evidence.py (narrator lines + official-audio lines with the speaker named in
    [brackets]). Checks it exists, ends at the video's end, that the only [..] are speaker labels at a line start, and that no
    word the cuts file lists under `forbidden_words` (a name that must never appear) is in it."""
    evid = evid or EVID_OUT      # probe=True (Chip 16 Nov 2026): the sound-only splice's own .srt + timeline, checked BEFORE the picture render
    srt, tlp = job.o(evid + ".srt"), job.o(evid + ".timeline.json")
    if not os.path.exists(srt) or not os.path.exists(tlp):
        raise Gate(f"{evid}.srt or its timeline is missing: run --from pro")
    txt = open(srt, encoding="utf-8").read()
    etl_ = jload(tlp, {}) or {}
    total = float(etl_.get("total") or 0)
    # Chip 15 Nov 2026: the end screen (cuts defaults end_hold_s, about 20 s after the closing question) has no caption: the question is TEXT on screen and
    # nothing is spoken. The last caption must end where the end screen starts (the timeline's end_screen.starts_s) and be the closing question's last words.
    # (The old test, video end less (hold - 5 s) within 6 s, passed or failed on the hold's length and hid a last caption cut 1 s short.) Backup: oneshot.before-chip-lastblock.py.
    es_ = next((p_.get("end_screen") for p_ in reversed(etl_.get("parts") or []) if p_.get("end_screen")), None)
    ends = [h * 3600 + m * 60 + s_ + ms / 1000 for h, m, s_, ms in map(lambda x: tuple(map(int, x)), re.findall(r"--> (\d+):(\d+):(\d+),(\d+)", txt))]
    if es_ and es_.get("starts_s") is not None:
        want_ = float(es_["starts_s"])
        if not ends or abs(max(ends) - want_) > 1.0:
            raise Gate(f"{evid}.srt ends at {max(ends) if ends else 0:.1f} s, the end screen starts at {want_:.1f} s (the voice's last word): out of sync")
        qw_ = re.findall(r"[a-z0-9']+", str(es_.get("question") or "").lower())
        cap_ = re.split(r"\n\s*\n", txt.strip())[-1].splitlines()[2:]
        cw_ = re.findall(r"[a-z0-9']+", " ".join(cap_).lower())
        if qw_ and (not cw_ or cw_[-1] != qw_[-1]):
            raise Gate(f"{evid}.srt's last caption ({' '.join(cap_)[:60]!r}) does not end on the closing question's last word ({qw_[-1]!r})")
    else:
        total -= max(0.0, float((((jload(job.p("evidence-cuts.json"), {}) or {}).get("defaults") or {}).get("end_hold_s")) or 0.0) - 5.0)
        if not ends or abs(max(ends) - total) > 6.0:
            raise Gate(f"{evid}.srt ends at {max(ends) if ends else 0:.1f} s, the video at {total:.1f} s: out of sync")
    stray = [l for l in txt.splitlines() if "[" in l and not re.match(r"^\[[^\]]+\] ", l)]
    if stray:
        raise Gate(f"{evid}.srt shows a [tag] or [cue] inside a caption: {stray[0][:80]}")
    cj = jload(job.p("evidence-cuts.json"), {}) or {}
    low = txt.lower()
    hit = [w for w in cj.get("forbidden_words", []) if re.search(r"\b" + re.escape(str(w).lower()) + r"\b", low)]
    if hit:
        raise Gate(f"{evid}.srt contains {len(hit)} word(s) the cuts file forbids (a name that must never appear)")
    if probe:      # the burned-subtitle name scan and check-soft have their own probe gates (and read the delivered file's names, not this splice's)
        return f"{evid}.srt in sync (last caption {max(ends):.1f} s of {total:.1f} s), no forbidden words"
    # Marshal 14 Nov 2026: every burned subtitle and the .srt spell each name as JOB/names.json does (no "Sherry" for Sherri), no Whisper hyphen fragments
    rn = subprocess.run([PY, os.path.join(TOOLS, "evidence.py"), job.dir, "--check-names"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if rn.returncode != 0:
        raise Gate("burned subtitles / .srt carry a heard-variant of a names.json spelling or a stray hyphen (evidence.py --check-names):" + chr(10)
                   + chr(10).join(l for l in rn.stdout.splitlines() if l.startswith("NAMES FAIL"))[:1500]
                   + chr(10) + "re-render: oneshot.py JOB --only pro (evidence.py re-renders the runs whose subtitle text changed)")
    names_note = (rn.stdout.strip().splitlines() or [""])[-1]
    # Ty 14 Nov 2026 (soft hand-off between Adrian and the tape): no level jump over ~6 dB (limit 8) inside 50 ms at any switch, his last word not clipped
    soft_note = ""
    if "tape_audio" in (open(job.o(EVID_OUT + ".timeline.json"), encoding="utf-8").read() if os.path.exists(job.o(EVID_OUT + ".timeline.json")) else ""):
        rs = subprocess.run([PY, os.path.join(TOOLS, "evidence.py"), job.dir, "--check-soft"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if rs.returncode != 0:
            raise Gate("a narrator<->tape switch is abrupt or clips his last word (evidence.py --check-soft):" + chr(10)
                       + chr(10).join(l for l in rs.stdout.splitlines() if "FAIL" in l)[:1500])
        soft_note = "; " + (rs.stdout.strip().splitlines() or [""])[-1]
    return f"{EVID_OUT}.srt in sync (last caption {max(ends):.1f} s of {total:.1f} s), no forbidden words; {names_note}{soft_note}"


def evidence_picture_reads(job, log, video):
    """picture-stats --targets in evidence-aware mode: the whole file against the v3 bands (a FAIL line, and dark frames over 10%,
    are the GATE), then the narrator parts and the official runs apart (from out/evidence-long.timeline.json): picture changes a
    minute are read on narrator parts only (official footage plays at its own pace, 1-3 cuts a minute); each run's brightness and
    contrast are listed. Windows are measured by picture-stats.py --start/--len."""
    ps = os.path.join(TOOLS, "picture-stats.py")
    tl = jload(job.o(EVID_OUT + ".timeline.json"), {}) or {}
    whole_json = job.p("work", "oneshot", "picture-stats-whole.json")
    os.makedirs(os.path.dirname(whole_json), exist_ok=True)
    r = subprocess.run([PY, "-I", ps, video, "--json", whole_json, "--targets"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [l for l in r.stdout.splitlines() if l.startswith(("PASS", "MISS", "FAIL"))]
    res = jload(whole_json, {}) or {}
    for l in lines:
        log("  picture-stats: " + l)
    fails = [l for l in lines if l.startswith("FAIL")]
    narr = [p for p in tl.get("parts", []) if p.get("type") == "block-group"]
    run_parts = [p for p in tl.get("parts", []) if p.get("type") == "run"]

    def window(p):
        j = job.p("work", "oneshot", "picture-stats-win.json")
        subprocess.run([PY, "-I", ps, video, "--start", f"{p['start']:.2f}", "--len", f"{max(1.0, p['end'] - p['start']):.2f}", "--json", j],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
        return jload(j, {}) or {}

    tot_s = chg = 0.0
    for p in narr:
        w = window(p)
        if w.get("seconds"):
            tot_s += w["seconds"]
            chg += w["changes_per_min"] * w["seconds"] / 60.0
    rb = []
    for p in run_parts:
        w = window(p)
        rb.append(f"{p.get('id')} {w.get('avg_brightness')}/{w.get('contrast')}")
    cpm = chg / (tot_s / 60.0) if tot_s else 0.0
    job.reads.append(f"Evidence-aware picture read: whole file avg brightness {res.get('avg_brightness')}, contrast {res.get('contrast')}, dark frames "
                     f"{res.get('dark_share_lt40')}, first 12 s {res.get('first12_avg_brightness')}; narrator parts {cpm:.1f} changes a minute over {tot_s:.0f} s "
                     f"(v3 band 7-11); official runs exempt from cadence (brightness/contrast per run: {', '.join(rb)}).")
    log(f"  evidence picture: narrator parts {cpm:.1f} changes/min over {tot_s:.0f} s; runs brightness/contrast: {', '.join(rb)}")
    if not 7 <= cpm <= 11 and tot_s:
        job.todo.append(f"Chip, read: narrator parts change picture {cpm:.1f} times a minute (v3 7-11; footage runs are exempt)")
    if fails:
        raise Gate("picture-stats GATE: " + "; ".join(fails))
    if (res.get("dark_share_lt40") or 0) > 0.10:
        raise Gate(f"dark frames {res.get('dark_share_lt40')} over the 10% gate: lift the runs (evidence-cuts.json grade.target)")
    return f"picture read: dark {res.get('dark_share_lt40')}, narrator parts {cpm:.1f}/min"


def srt_check(job, log, locked):
    if job.evidence_led():
        return srt_check_evidence(job, log)
    src, dst = job.o(f"{NAME}.srt"), job.o(f"{PRO_OUT}.srt")
    tlp = job.o(f"{NAME}.timeline.json")
    if not os.path.exists(src) or mtime(tlp) - mtime(src) > 300:
        raise Gate(f"{src} is missing or older than the narration: rebuild the voice (--from voice)")
    if not os.path.exists(dst) or open(dst, encoding="utf-8").read() != open(src, encoding="utf-8").read():
        if locked and not job.a.force:
            raise Gate(f"{os.path.basename(dst)} is missing or stale and the job is locked")
        if not job.a.dry_run:
            shutil.copy(src, dst)  # the pro cut keeps the narration timing exactly, so the voiced build's captions fit it
            log(f"  {os.path.basename(dst)} written from {os.path.basename(src)}")
        else:
            log(f"  would write {os.path.basename(dst)} from {os.path.basename(src)} (missing or different)")
    txt = open(src, encoding="utf-8").read()
    if "[" in txt:
        raise Gate(f"{os.path.basename(src)} shows a [tag] or [cue] in a caption")
    ends = [h * 3600 + m * 60 + s + ms / 1000 for h, m, s, ms in map(lambda x: tuple(map(int, x)), re.findall(r"--> (\d+):(\d+):(\d+),(\d+)", txt))]
    want = last_block_end(jload(tlp))
    if not ends or abs(max(ends) - want) > 2.0:
        raise Gate(f".srt ends at {max(ends) if ends else 0:.1f} s, the narration at {want:.1f} s: out of sync")
    return f".srt in sync (last caption {max(ends):.1f} s)"


def pause_check(job, log):
    """Ty 11 Nov: no dead air (no pause over 1.0 s except at a chapter change or a public-record clip), breaths varied."""
    clean = job.o(f"{NAME}-nomusic.mp4")
    tl = jload(job.o(f"{NAME}.timeline.json"))
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", clean, "-vn", "-af", "silencedetect=n=-40dB:d=0.2", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    sil = [(float(e) - float(d), float(d)) for e, d in re.findall(r"silence_end: (-?[\d.]+) \| silence_duration: ([\d.]+)", r.stderr)]
    chap = [c["time"] for c in tl.get("chapters", [])]
    clips = [(g["t"] - 0.6, g["t"] + g["dur"] + 0.6) for b in tl["blocks"] for g in b.get("gaps", []) if "t" in g]
    beats = [b["start"] for b in tl["blocks"] if b.get("beat")]
    end = last_block_end(tl)
    bad, gaps = [], []
    for s, d in sil:
        if s < 0.5 or s > end - 0.3:
            continue
        excused = any(abs(s + d - c) < 1.6 for c in chap) or any(a <= s <= b for a, b in clips) or any(abs(s + d - x) < 1.2 for x in beats)
        if d > 1.0 and not excused:
            bad.append((round(s, 2), round(d, 2)))
        if d <= 1.0:
            gaps.append(d)
    sd = statistics.pstdev(gaps) if len(gaps) > 2 else 0.0
    if bad:
        raise Gate("dead air over 1.0 s (Ty 11 Nov 'no dead space'): " + ", ".join(f"{yt_time(s)} ({d} s)" for s, d in bad[:12]))
    if sd <= 0.1:
        job.todo.append(f"Chip: pause lengths barely vary (std {sd:.2f} s; Ty's flow rule wants > 0.1): was --flow used?")
    return f"no dead air; {len(gaps)} pauses, std {sd:.2f} s"


def cadence_reads(job, log):
    """Playbook v3 reads for the long video (never a gate here): the payoff span ratio (each [payoff] brake, target 0.85-0.90 of
    the video's own average words/s) and the long rising-end share (gate 20%, stretch 15%), measured on the clean voice with
    the newest full Whisper words of this narration. Needs cadence.py; skips with a note when it or the words are missing."""
    cp = os.path.join(TOOLS, "cadence.py")
    clean, tlp = job.o(f"{NAME}-nomusic.mp4"), job.o(f"{NAME}.timeline.json")
    if not (os.path.exists(cp) and os.path.exists(clean) and os.path.exists(tlp)):
        job.reads.append("Cadence reads skipped (cadence.py, the clean voice or the timeline is missing).")
        return "cadence reads skipped"
    import glob
    cands = [f for f in glob.glob(job.p("work", "voice-qc", f"words-{NAME}-*.json")) + [job.p("work", "pro", "words.json")]
             if os.path.exists(f) and mtime(f) >= mtime(tlp)]
    if not cands:
        job.reads.append("Cadence reads skipped: no full Whisper words newer than the timeline (voice-qc/pro words not found).")
        return "cadence reads skipped (no words)"
    wj = max(cands, key=mtime)
    C = load("cadence", cp)
    tl = jload(tlp, {}) or {}
    fmt = str(job.job.get("format") or "narrated-long")
    r = C.analyse(clean, wj, 0.0, NAME)
    v3 = C.v3_report(r, fmt)
    rs = v3["rising_share"]
    verdict = "PASS" if rs["value"] is not None and rs["value"] <= rs["gate"] else "OVER the gate"
    log(f"  cadence: rising ends {rs['value']:.0%} (gate {rs['gate']:.0%}, stretch {rs['stretch']:.0%}): {verdict}; words/s "
        f"{v3['words_per_sec']['value']} ({v3['words_per_sec']['check']}); sentence gap median {v3['gap_median_s']['value']} s ({v3['gap_median_s']['check']})")
    job.reads.append(f"Long rising-end share: {rs['value']:.0%} of sentence ends rise (v3 long gate {rs['gate']:.0%}, stretch {rs['stretch']:.0%}): {verdict}. "
                     f"Words/s {v3['words_per_sec']['value']} (band 2.5-3.0: {v3['words_per_sec']['check']}); median sentence gap {v3['gap_median_s']['value']} s "
                     f"(band 0.45-0.80: {v3['gap_median_s']['check']}). Measured by cadence.py on `{os.path.basename(wj)}`.")
    if verdict != "PASS":
        job.todo.append(f"Chip: the long video's rising-end share is {rs['value']:.0%} (gate {rs['gate']:.0%}); voice-qc re-voices key lines +1.5 st, "
                        "a full pass needs more re-voice rounds or Ty's ear")
    # the payoff brake: each stretch mark of the delivered units, measured against the whole narration's own average
    d = jload(job.p("voice", f"delivered-{NAME}.json"), {}) or {}
    ws = C.load_words(wj)
    avg = len(ws) / (ws[-1][1] - ws[0][0]) if ws else 0
    dspec = importlib.util.spec_from_file_location("deliver", os.path.join(TOOLS, "deliver.py"))
    D = importlib.util.module_from_spec(dspec)
    dspec.loader.exec_module(D)
    rows = []
    for it in d.get("items", []):
        bi = int(re.match(r"\d+", it["unit"]).group(0))
        blk = tl["blocks"][bi] if bi < len(tl.get("blocks", [])) else None
        if not blk:
            continue
        win = [w for w in ws if blk["start"] - 0.3 <= w[0] <= blk["start"] + blk["dur"] + 0.3]
        for m in it["marks"]:
            if m.get("op") != "stretch":
                continue
            try:
                i, j, _ = D.find(win, m["phrase"], m.get("nth", 1))
            except SystemExit:
                rows.append((m["phrase"], None, None))
                continue
            span = (j - i + 1) / (win[j][1] - win[i][0])
            rows.append((" ".join(w[2] for w in win[i:j + 1]), round(span / avg, 2), round(win[i][0], 1)))
    if rows:
        ok = [x for x in rows if x[1] is not None and 0.85 <= x[1] <= 0.90]
        job.reads.append(f"Payoff span ratio (target 0.85-0.90 of the narration's own {avg:.2f} words/s): {len(ok)} of {len(rows)} in band: "
                         + "; ".join(f'"{t}" at {tt}s = {r_}' if r_ is not None else f'"{t}" not found in the words' for t, r_, tt in rows)
                         + ". (A phrase the narrator already said slower than 0.875x is left alone: deliver.py never speeds up.)")
        log(f"  payoff spans: {len(ok)} of {len(rows)} in 0.85-0.90: " + ", ".join(str(x[1]) for x in rows))
        for t, r_, tt in rows:
            if r_ is not None and not 0.85 <= r_ <= 0.90:
                job.todo.append(f'Chip, read: payoff "{t}" at {tt}s runs at {r_} of the average (target 0.85-0.90): ear check')
    else:
        job.reads.append("Payoff span ratio: no [payoff] unit was delivered, nothing to measure (check the script's [payoff] markers).")
    return f"cadence: rising ends {rs['value']:.0%}, {len(rows)} payoff span(s) measured"


def step_checks(job, log, locked):
    out = job.o(job.delivered() + ".mp4")
    if not os.path.exists(out):
        raise Gate(f"{out} is missing: run --from pro")
    notes, fails = [], []
    if job.a.dry_run:
        log("  (dry run: would measure loudness, black/frozen picture, pauses; chapters and .srt are compared read-only)")
    else:
        wait_quiet(job, log, "the picture and loudness scan")
        i, tp = loudness(out)
        log(f"  loudness {i} LUFS, true peak {tp} dBTP")
        if i is None or not -17.0 <= i <= -15.0:
            fails.append(f"loudness {i} LUFS (must be -16 +-1)")
        if tp is None or tp > -1.0:
            fails.append(f"true peak {tp} dBTP (must be -1.0 or lower)")
        blacks, freezes = picture_scan(out)
        d = dur(out)
        bad_black = [(a, b) for a, b in blacks if not (a < 0.05 and b - a <= 1.3) and not a > d - 3 and b - a > 1.0]
        # plan "black_ok_blocks": [24] = blocks the plan holds on pure black on purpose (a death line, Chip 12 Nov 2026); black inside them is allowed
        try:
            _ps = jload(job.p("pro-scenes.json"), {}) or {}
            _ok = set(_ps.get("black_ok_blocks") or [])
            if _ok:
                _tl = jload(job.p("out", NAME + ".timeline.json"), {}) or {}
                _win = [(bl["start"] - 0.5, bl["start"] + bl["dur"] + 1.5) for i, bl in enumerate(_tl.get("blocks", [])) if i in _ok]
                _keep = [(x, y) for x, y in bad_black if any(w0 <= x and y <= w1 for w0, w1 in _win)]
                if _keep:
                    log("  black picture allowed by the plan (black_ok_blocks): " + ", ".join(f"{yt_time(x)} ({y - x:.1f} s)" for x, y in _keep))
                bad_black = [t for t in bad_black if t not in _keep]
        except Exception as e:
            log(f"  (black_ok_blocks not read: {e})")
        if bad_black:
            fails.append("black picture over 1 s at " + ", ".join(f"{yt_time(a)} ({b - a:.1f} s)" for a, b in bad_black))
        if freezes:
            job.todo.append("Marshal, look at frozen stretches (4 s+): " + ", ".join(f"{yt_time(s)} ({x:.0f} s)" for s, x in freezes[:10]))
        log(f"  picture: {len(blacks)} black stretch(es), {len(freezes)} frozen 4 s+ stretch(es)")
        try:
            notes.append(pause_check(job, log))
        except Gate as g:
            fails.append(str(g))
    spec = jload(job.p("pro-scenes.json"), {}) or {}
    # Ty 13 Nov 2026 / playbook v3 (P1, row 28): long videos carry NO burned-in narration captions (64/70 winners); the
    # .srt goes up as CC. Subtitles on OFFICIAL audio (911, bodycam, interview room) are allowed and expected: the plan
    # marks them "official_subtitles": true (never the narrator). (Until 13 Nov this gate failed the opposite way.)
    if spec.get("burn_captions") and not spec.get("no_captions"):
        fails.append("pro-scenes.json has burn_captions: long videos burn no narration captions (Ty 13 Nov, playbook v3); the .srt is "
                     "the CC track. Subtitles on official audio only: \"official_subtitles\": true")
    ai = ai_clips(job)
    if ai:
        fails.append("generated (AI) video clips not approved by Ty (job.json ai_clips_approved): " + ", ".join(ai))
    qc = voiceqc_json(job, None)
    if mtime(job.p("voice-qc.json")) < mtime(job.o(f"{NAME}.timeline.json")):
        fails.append("voice-qc.json is older than the narration")
    if job.evidence_led():
        try:
            notes.append(evidence_picture_reads(job, log, out))
        except Gate as g:
            fails.append(str(g))
        except Exception as e:   # reads, except the gates named inside
            job.reads.append(f"Evidence picture reads failed: {str(e)[:200]}")
            log(f"  evidence picture reads failed ({str(e)[:120]}); not a gate")
    if job.evidence_led():      # Chip 15 Nov 2026: the long video's official-footage runs and tape plates (the Shorts are gated in the shorts step)
        try:
            tape_gate(job, log, "tape_long", f"{job.delivered()}.mp4")
        except Gate as g:
            fails.append(str(g))
        try:      # Chip 15 Nov 2026: cut-sync, cadence, ghosting, dead air, end screen on the delivered file
            sync_gate(job, log, f"{job.delivered()}.mp4")
        except Gate as g:
            fails.append(str(g))
    if not job.evidence_led():      # Chip 17 Nov 2026: check-long-sync on a narrated-long file too (fps, cut-sync, ghost, freeze, dead air, the end screen)
        try:
            sync_gate(job, log, f"{job.delivered()}.mp4")
        except Gate as g:
            fails.append(str(g))
    if job.evidence_led() or True:      # Chip 16 Nov 2026: the viewer pass on the delivered file (every cut, every card, every word join)
        try:
            viewer_gate(job, log, "viewer_long", f"{job.delivered()}.mp4")
        except Gate as g:
            fails.append(str(g))
    try:      # Chip 16 Nov 2026: every frame of the finished long file, before the judge
        frames_gate(job, log, [os.path.join(job.dir, "out", f"{job.delivered()}.mp4")], f"{job.delivered()}.mp4")
    except Gate as g:
        fails.append(str(g))
    try:      # Chip 16 Nov 2026: the gate ledger: the name gate on the same file (final-frames wrote its own row)
        ledger_gates(job, log, [os.path.join(job.dir, "out", f"{job.delivered()}.mp4")], "checks")
    except Exception as e:
        fails.append(f"gate ledger: could not record the name gate ({type(e).__name__}: {str(e)[:160]})")
    for fn in (lambda: chapters_fix(job, log, locked), lambda: srt_check(job, log, locked)):
        try:
            notes.append(fn())
        except Gate as g:
            fails.append(str(g))
    if not job.a.dry_run:
        try:
            notes.append(cadence_reads(job, log))
        except Exception as e:   # a read, never a gate
            job.reads.append(f"Cadence reads failed: {str(e)[:200]}")
            log(f"  cadence reads failed ({str(e)[:120]}); not a gate")
    if fails:
        raise Gate("checks failed:\n" + "\n".join(f"  - {f}" for f in fails))
    return "; ".join(notes)


# ---------------------------------------------------------------- step: shorts
def footage_set(job):
    """Clips built by evidence-short.py: shorts-plan.json says footage-short AND footage-shorts.json has the cut spec."""
    plan = jload(job.p("shorts-plan.json"), {}) or {}
    spec = (jload(job.p("footage-shorts.json"), {}) or {}).get("clips") or {}
    return {c.get("id") for c in plan.get("clips", []) if c.get("format") == "footage-short" and c.get("id") in spec}


def short_sig_v1(job, s, narr):
    """The signature the first one-shot runs wrote (work/oneshot/<short>.sig). Kept only to ADOPT a finished build written by an older run."""
    _, sections = job.parsed()
    blocks = F.short_blocks(sections, s)
    vis = _vis_entry(job, s)
    extra = [jload(job.p(f), None) for f in ("vertical.json", "pronounce.json", "music-dips.json", "viz-spec.json")]
    return hashlib.md5(json.dumps([blocks, vis, narr, extra], sort_keys=True, default=str).encode()).hexdigest()


def short_sig(job, s, narr):
    """Input hash of one Short's voice + picture (Chip 16 Nov 2026, efficiency audit): its own script blocks, its own visuals entry, the narrator, and only
    ITS part of the shared files (pronounce.json: the Shorts' respellings, not the long video's blocks; viz-spec.json: its own entry). A change to another
    clip or to the long video no longer rebuilds this Short."""
    _, sections = job.parsed()
    blocks = F.short_blocks(sections, s)
    vis = _vis_entry(job, s)
    pr = jload(job.p("pronounce.json"), {}) or {}
    pron = {k: pr.get(k) for k in ("shorts", "shorts_blocks", "heard_ok") if k in pr}
    vz = jload(job.p("viz-spec.json"), None)
    if isinstance(vz, dict):
        vz = {k: (({s: v.get(s)} if isinstance(v, dict) else v) if k == "shorts" else v) for k, v in vz.items()}
    extra = [jload(job.p("vertical.json"), None), pron, jload(job.p("music-dips.json"), None), vz]
    return hashlib.md5(json.dumps(["v2", blocks, vis, narr, extra], sort_keys=True, default=str).encode()).hexdigest()


def _vis_entry(job, s):
    """visuals.json is a dict keyed by clip; a daily footage job keeps Vault's credit list (a list): no per-clip entry (Eagle 20 Nov 2026)."""
    v = jload(job.p("visuals.json"), {}) or {}
    return v.get(s) if isinstance(v, dict) else None


def md5_file(p):
    """md5 of a file's bytes (None when it is missing). Reads in 4 MB pieces: a Short's narration is 8 MB, so about 20 ms."""
    if not os.path.exists(p):
        return None
    h = hashlib.md5()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(4 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def md5_json(o):
    return hashlib.md5(json.dumps(o, sort_keys=True, default=str).encode()).hexdigest()


def upto_path(job, s, kind):
    # job.work is a temp folder in a dry run; the records always live in the job
    return os.path.join(job.dir, "work", "oneshot", f"{s}.{kind}.upto.json")


def upto_write(job, s, kind, rec):
    p = upto_path(job, s, kind)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump({**rec, "written": now()}, open(p, "w", encoding="utf-8"), indent=1)


def short_audio_md5(job, s):
    """The narration the voice-qc checked: out/shots-<short>/narration.wav (voice-qc-<short>.json 'audio')."""
    return md5_file(job.o(f"shots-{s}", "narration.wav"))


def short_upto(job, s, kind, sig, legacy=None, need=(), tagged=None):
    """Chip 16 Nov 2026 (efficiency audit, 'Shorts are never up to date'): is this Short's voice + picture (+ music) finished for EXACTLY these inputs?
    Keyed on input HASHES, never on file times. The old test `voice-qc json >= out/<short>.timeline.json` could never hold: the voice-qc runs about 50 s
    BEFORE the picture build rewrites the timeline, so every run rebuilt every Short (about 16 min each, 2.5 h on Patterson).
    The record work/oneshot/<short>.<kind>.upto.json holds the input signature + the md5 of the narration.wav that voice-qc checked; it is written when the
    build finishes. Up to date when: voice-qc covers every block and lists nothing to re-voice, the signature matches, the narration is byte-identical, the
    outputs exist (and the music tag is on the plain cut). A job with no record yet adopts the finished build an older run left (its .sig file equals
    `legacy`, voice-qc is whole and clean). Returns (up_to_date, why)."""
    qc = voiceqc_json(job, s)
    if not qc or qc.get("blocks_checked") != "all":
        return False, "voice-qc json is missing or covers only some blocks"
    if qc.get("revoice_blocks") or qc.get("pronunciation"):
        return False, "voice-qc still lists blocks to re-voice"
    for f in need:
        if not os.path.exists(f):
            return False, f"{os.path.basename(f)} is missing"
    if tagged and M.MUSIC_TAG not in M.file_tag(tagged):
        return False, f"{os.path.basename(tagged)} carries no music tag"
    aud = short_audio_md5(job, s)
    if not aud:
        return False, f"out/shots-{s}/narration.wav is missing"
    rec = jload(upto_path(job, s, kind))
    if rec:
        if rec.get("sig") != sig:
            return False, "script, visuals, pronunciation, narrator or cut spec changed"
        if rec.get("audio") != aud:
            return False, "the narration audio changed (re-voiced) since the build"
        return True, "same input hashes as the finished build"
    old = os.path.join(job.dir, "work", "oneshot", f"{s}.footage.sig" if kind == "footage" else f"{s}.sig")
    if legacy is not None and os.path.exists(old) and open(old).read() == legacy:
        upto_write(job, s, kind, {"sig": sig, "audio": aud, "adopted_from": os.path.basename(old)})
        return True, f"adopted the finished build recorded in {os.path.basename(old)}"
    return False, "no record of a finished build for these inputs"


def short_mark(job, s, kind, sig, legacy=None):
    """The build finished: record the inputs it was made from (and keep the old .sig file written for tools that still read it)."""
    upto_write(job, s, kind, {"sig": sig, "audio": short_audio_md5(job, s)})
    if legacy is not None:
        os.makedirs(job.work, exist_ok=True)
        open(os.path.join(job.work, f"{s}.footage.sig" if kind == "footage" else f"{s}.sig"), "w").write(legacy)


PRO_SHORT_TOOLS = ("pro/pro-short.py", "pro/engine-short.html", "pro/shot-short.mjs", "pro/shorts_plan_lib.py", "pro/sfx.py", "pro/text_overlap.py",
                   "pro/tape_faces.py", "callout.py", "jobfps.py")
_PRO_FILE = re.compile(r"[\w ./\\-]+\.(?:png|jpe?g|webp|mp4|mov|webm|wav|mp3|json|ass|srt)\b", re.I)


def pro_short_key(job, s, plan, hook):
    """Input hash of one Short's pro render: its own plan entry, its hook, the voiced build it reads (the narration audio, the clean mp4 and the voice
    timeline), every file the plan names (size + time), the job's frame rate and the tools that draw it. Everything else (another Short's plan, job.json
    status writes, the long video) does not touch it. The old test (`pro-short.py --skip-done`: out newer than the clean build, the WHOLE plan file and
    job.json) re-rendered every Short whenever the Studio wrote the job's status."""
    files = {}
    for m in set(_PRO_FILE.findall(json.dumps(plan, ensure_ascii=False, default=str))) | set(_PRO_FILE.findall(json.dumps(_vis_entry(job, s), default=str))):
        p = job.p(m.replace("\\", "/").lstrip("/"))
        if os.path.isfile(p):
            st = os.stat(p)
            files[m] = [st.st_size, st.st_mtime_ns]
    tools = {t: md5_file(os.path.join(TOOLS, t)) for t in PRO_SHORT_TOOLS}
    fps = (jload(job.p("job.json"), {}) or {}).get("fps")
    return md5_json({"plan": plan, "hook": hook, "audio": short_audio_md5(job, s), "clean": md5_file(job.o(f"{s}-nomusic.mp4")),
                     "timeline": md5_file(job.o(f"{s}.timeline.json")), "files": files, "tools": tools, "fps": fps,
                     "visuals": _vis_entry(job, s)})


def tape_short_key(job, s, fname, plan):
    """The tape-overlay verdict of one delivered Short depends on its file, its plan entry, the outlet-graphics and stamp lists, the cuts it was cut from and the checker."""
    tools = {t: md5_file(os.path.join(TOOLS, t)) for t in ("check-tape-overlays.py", "footage_graphics.py", "pro/engine-short.html", "pro/text_overlap.py", "pro/check-text-safe-vertical.py", "pro/tape_faces.py")}
    return md5_json({"file": md5_file(job.o(fname)), "plan": plan, "fg": md5_file(job.p("footage-graphics.json")), "cuts": md5_file(job.p("evidence-cuts.json")),
                     "foot": (jload(job.p("footage-shorts.json"), {}) or {}).get("clips", {}).get(s), "tools": tools})


def pro_short_upto(job, s, key, pro, clean):
    """(up_to_date, why) for out/pro-<short>.mp4. No record yet: adopt an existing cut that is newer than its voiced build and the plan file."""
    if not os.path.exists(pro):
        return False, f"{os.path.basename(pro)} does not exist"
    rec = jload(upto_path(job, s, "pro"))
    if rec:
        return (True, "same input hashes as the finished render") if rec.get("key") == key else (False, "its plan, voice, pictures or the pro-short tools changed")
    if mtime(pro) > max(mtime(clean), mtime(job.p("pro-shorts-plan.json"))):
        upto_write(job, s, "pro", {"key": key, "adopted": "cut newer than its voiced build and the plan file"})
        return True, "adopted: the cut is newer than its voiced build and the plan file"
    return False, "no record, and the cut is older than its voiced build or the plan"


def step_shorts(job, log):
    narr = job.narrator()
    ids = job.short_ids()
    if not ids:
        raise Gate("no '## Short N' sections in script.md")
    viz = ((jload(job.p("viz-spec.json"), {}) or {}).get("shorts") or {})
    plans = ((jload(job.p("pro-shorts-plan.json"), {}) or {}).get("clips") or {})
    sj = jload(job.p("shorts.json"), {}) or {}
    clips_meta = sj if isinstance(sj, list) else (sj.get("clips") or sj.get("shorts") or [])  # 13 Nov: shorts.json may be a plain list
    hooks = {os.path.splitext(os.path.basename(c.get("file", "")))[0]: (c.get("onscreen_hook") or c.get("hook")) for c in clips_meta if isinstance(c, dict)}
    done = []
    foot = footage_set(job)
    for s in ids:
        log(f"  --- {s}")
        if s in foot:
            # footage-short (F4): the narrator says one set-up line (voice + voice-qc as for any Short); the picture is the official
            # tape, built by evidence-short.py (no faceless picture build, no music bed under official voices, no HyperFrames pass)
            # Chip 16 Nov 2026 (efficiency audit): up to date = the input HASHES match the finished build (short_upto); never file times
            sig = short_sig(job, s, narr) + "|" + md5_json((jload(job.p("footage-shorts.json"), {}) or {}).get("clips", {}).get(s)) + "|" + (md5_file(job.p("evidence-cuts.json")) or "")
            legacy = short_sig_v1(job, s, narr) + "|" + str(mtime(job.p("footage-shorts.json"))) + "|" + str(mtime(job.p("evidence-cuts.json")))
            outp = job.o(f"pro-{s}.mp4")
            up, why = short_upto(job, s, "footage", sig, legacy=legacy, need=(outp,))
            if up and not job.a.force_render:
                log(f"  {s}: footage Short up to date ({why})")
            else:
                log(f"  {s}: footage Short rebuilds: {why if not up else 'forced'}")
                run(job, log, "shorts", job.C("short_voice", short=s, narrator=narr))
                voice_loop(job, log, "shorts", narr, s)
                t0 = time.time()
                run(job, log, "shorts", job.C("footage_short", short=s))
                if not os.path.exists(outp) or mtime(outp) < t0:
                    raise Gate(f"evidence-short.py did not write {outp}")
                short_mark(job, s, "footage", sig, legacy)
            if not job.a.dry_run:
                i, tp = loudness(outp)
                if i is None or not -17.0 <= i <= -15.0 or tp is None or tp > -1.0:
                    raise Gate(f"{s}: {os.path.basename(outp)} loudness {i} LUFS / {tp} dBTP")
                log(f"  {s}: {os.path.basename(outp)} {dur(outp):.1f} s, {i} LUFS, {tp} dBTP (footage Short)")
            done.append(os.path.basename(outp))
            continue
        if not hooks.get(s) and not hooks.get("pro-" + s):
            job.todo.append(f"Birdie/Loop: {s} has no onscreen_hook/hook in shorts.json (frame 0 must show the hook)")
        sig = short_sig(job, s, narr)
        plain, clean = job.o(f"{s}.mp4"), job.o(f"{s}-nomusic.mp4")
        up, why = short_upto(job, s, "narr", sig, legacy=short_sig_v1(job, s, narr), need=(clean,), tagged=plain)
        if up and not job.a.force_render:
            log(f"  {s}: voice, picture and music up to date ({why})")
        else:
            log(f"  {s}: rebuilds voice + picture: {why if not up else 'forced'}")
            names_audit_gate(job, log, s, f"{s}, before any paid take")
            run(job, log, "shorts", job.C("short_voice", short=s, narrator=narr))
            voice_loop(job, log, "shorts", narr, s)
            if s in viz and job.C("viz_sync", short=s, narrator=narr):
                run(job, log, "shorts", job.C("viz_sync", short=s, narrator=narr))
            t0 = time.time()
            run(job, log, "shorts", job.C("short_build", short=s, narrator=narr))
            if mtime(plain) < t0:
                raise Gate(f"faceless.py --vertical {s} did not write {plain}")
            run(job, log, "shorts", job.C("short_music", short=s))
            m, why2 = M.has_music(clean)
            if m or M.MUSIC_TAG not in M.file_tag(plain):
                raise Gate(f"{s}: music state wrong after short-music.py (clean copy has music: {m}, {why2})")
            short_mark(job, s, "narr", sig, short_sig_v1(job, s, narr))
        deliver = plain
        if s in plans or job.a.pro_all_shorts:
            code, txt = run(job, log, "shorts", job.C("pro_short_check", short=s), heavy=False, ok_codes=(0, 1), quiet=True)
            if code:
                raise Gate(f"{s}: pro-shorts-plan.json anchors don't match the Short's text:\n{txt[-1500:]}")
            name_phones_gate(job, log, f"{s}, before the render", scopes=[s])
            place_gate(job, log, "placematch_short", f"{s}, plan, before the render", short=s)
            text_safe_gate(job, log, "textsafe_short", f"{s}, plan, before the render", short=s)
            tape_clock_gate(job, log, s)
            pro = job.o(f"pro-{s}.mp4")
            # Chip 16 Nov 2026 (efficiency audit): the pro render is skipped on input HASHES (its plan entry, its voice, the pictures the plan names, the tools),
            # not on `--skip-done` file times (the whole plan file and job.json status writes made every Short re-render).
            pkey = pro_short_key(job, s, plans.get(s), hooks.get(s) or hooks.get("pro-" + s))
            pup, pwhy = pro_short_upto(job, s, pkey, pro, clean)
            t0 = time.time()
            if pup and not job.a.force_render:
                log(f"  {s}: pro cut up to date ({pwhy})")
            else:
                log(f"  {s}: pro cut renders: {pwhy if not pup else 'forced'}")
                run(job, log, "shorts", [c for c in job.C("pro_short", short=s) if c != "--skip-done"])   # oneshot decided; pro-short must not second-guess it by file times
                if not os.path.exists(pro) or mtime(pro) < mtime(clean):
                    raise Gate(f"{s}: pro-short.py did not write a fresh {pro} (stopped early?)")
                upto_write(job, s, "pro", {"key": pro_short_key(job, s, plans.get(s), hooks.get(s) or hooks.get("pro-" + s))})
            tl = jload(job.o(f"{s}.timeline.json"))
            if abs(dur(pro) - tl["total"]) > 0.8 and abs(dur(pro) - last_block_end(tl)) > 0.8:
                raise Gate(f"{s}: pro cut is {dur(pro):.2f} s, the voice {tl['total']:.2f} s")
            bj = jload(job.p("work", f"pro-{s}", "budget.json"), {}) or {}
            if bj.get("flags"):
                raise Gate(f"{s}: effects budget flags {bj['flags']}")
            deliver = pro
        else:
            job.todo.append(f"Eagle: {s} has no pro-shorts-plan.json entry (plain cut only; add a plan or run with --pro-all-shorts)")
        if not job.a.dry_run:
            i, tp = loudness(deliver)
            if i is None or not -17.0 <= i <= -15.0 or tp is None or tp > -1.0:
                raise Gate(f"{s}: {os.path.basename(deliver)} loudness {i} LUFS / {tp} dBTP")
            log(f"  {s}: {os.path.basename(deliver)} {dur(deliver):.1f} s, {i} LUFS, {tp} dBTP")
        done.append(os.path.basename(deliver))
    if done:      # Chip 15 Nov 2026: every Short's official-footage stretches (footage Shorts via all.ass, narrated Shorts via the engine page)
        # Chip 16 Nov 2026 (efficiency audit): the face check is 350 s for 8 Shorts; a Short whose delivered file and rules are byte-identical to the last PASS is not looked at again
        todo_tape, keys = [], {}
        for fn in done:
            s_ = re.sub(r"^pro-|\.mp4$", "", fn)
            keys[s_] = tape_short_key(job, s_, fn, plans.get(s_))
            rec = jload(upto_path(job, s_, "tape"))
            if rec and rec.get("key") == keys[s_] and not job.a.force_render:
                log(f"  {s_}: tape overlays already passed for this exact file and rules")
            else:
                todo_tape.append(s_)
        viewer_gate(job, log, "viewer_shorts", "Shorts")
        import glob as _glob
        _shorts_files = sorted(f for f in _glob.glob(os.path.join(job.dir, "out", "pro-short-*.mp4")) if re.fullmatch(r"pro-short-\d+\.mp4", os.path.basename(f)))
        frames_gate(job, log, _shorts_files, "Shorts")
        ledger_gates(job, log, _shorts_files, "Shorts")
        if todo_tape:
            base = job.C("tape_shorts")
            cmd = base + [x for s_ in todo_tape for x in ("--clip", s_)] if base else base
            if cmd:
                job.cmds["_tape_subset"] = cmd
            tape_gate(job, log, "_tape_subset" if cmd else "tape_shorts", "Shorts " + ", ".join(todo_tape))
            for s_ in todo_tape:
                upto_write(job, s_, "tape", {"key": keys[s_]})
    return f"{len(done)} Shorts: " + ", ".join(done)


# ---------------------------------------------------------------- step: final summary
def delivery_reads_from_disk(job):
    """A run that starts at --from final has no reads in memory: say what the last voice run delivered."""
    d = jload(job.p("voice", f"delivered-{NAME}.json"))
    return [f"Delivery pass (last voice run): {d['delivered']} of {d['units']} units delivered by deliver.py, +{d['added_s']} s; "
            f"list `voice/delivered-{NAME}.json`."] if d else []


def step_final(job, log):
    pk, jj = job.pack, job.job
    rows = []
    def chk(ok, what, who):
        rows.append(f"| {'yes' if ok else '**no**'} | {what} | {who} |")
        if not ok:
            job.todo.append(f"{who}: {what}")
    chk(bool(pk.get("title_choice")), "packaging.json title_choice with a reason (Ty 11 Nov: the team picks the title)", "Caddie")
    chk(bool(pk.get("comment_hook")), "packaging.json comment_hook = the last line, also pinned", "Caddie")
    chk(bool(pk.get("publish_at")), "packaging.json publish_at", "Loop")
    chk(os.path.exists(job.p("posting-calendar.md")), "posting-calendar.md", "Loop")
    chk(os.path.exists(job.p("shorts-plan.json")), "shorts-plan.json (Loop plans every clip with the editors first)", "Loop")
    chk(bool(jj.get("story")) and bool(jj.get("slot")), "job.json story + slot (Shorts are labeled by story)", "Ace")
    chk(os.path.exists(job.p("social-extras.json")) or os.path.exists(job.p("shorts.json")), "social copy for every platform", "Birdie")
    chk(os.path.exists(job.p("music-license.md")), "music-license.md", "music.py")
    chk(os.path.exists(job.p("visuals-credits.md")), "visuals-credits.md (every photo credited in the description)", "Vault")
    thumbs = [f for f in os.listdir(job.p("thumbnails"))] if os.path.isdir(job.p("thumbnails")) else []
    chk(len(thumbs) >= 3, f"3 thumbnail options ({len(thumbs)} found)", "Flag")
    nj = jload(os.path.join(TEAM, "channel", "narrators.json"), {}) or {}
    chk(any(e.get("job") == job.id for e in nj.get("log", [])), "narrator logged in channel/narrators.json", "Ace")
    sj = jload(job.p("shorts.json"), {}) or {}
    clips = sj.get("clips", []) if isinstance(sj, dict) else sj
    chk(bool(clips) and all(c.get("post") or c.get("held_out") for c in clips if isinstance(c, dict)), "every clip in shorts.json has its post hours", "Loop")
    credits = open(job.p("visuals-credits.md"), encoding="utf-8").read() if os.path.exists(job.p("visuals-credits.md")) else ""
    used = set()
    for f in ("visuals.json", "pro-scenes.json"):
        used |= set(re.findall(r"visuals/[^\"'\s]+\.(?:jpe?g|png|webp|mp4|mov)", json.dumps(jload(job.p(f), {}))))
    missing = sorted(u for u in used if os.path.basename(u) not in credits)
    chk(not missing, f"every visual in visuals-credits.md ({len(missing)} missing: {', '.join(missing[:6])})", "Vault")
    # Ty 14 Nov 2026: the description credit reads "Narration: Adrian", never "Narration: AI voice" (platform AI labels stay on).
    # Scans every public copy field: packaging descriptions, every Short's captions, the social extras. Backup: oneshot.before-narrcredit.py.
    pub = json.dumps({k: pk.get(k) for k in ("description", "description_final", "pinned_comment", "localizations")}, ensure_ascii=False)
    pub += json.dumps(jload(job.p("shorts.json"), {}), ensure_ascii=False) + json.dumps(jload(job.p("social-extras.json"), {}), ensure_ascii=False)
    bad_ai = len(re.findall(r"Narration:\s*AI voice", pub, flags=re.I))
    has_adrian = "Narration: Adrian" in str(pk.get("description_final") or pk.get("description") or "")
    chk(not bad_ai and has_adrian, f"narration credit reads 'Narration: Adrian' (Ty 14 Nov; {bad_ai} 'Narration: AI voice' left; long description {'has' if has_adrian else 'LACKS'} it)", "Caddie/Birdie")
    # Ty 14 Nov 2026: every narrator<->tape hand-off must make sense. seams.py rewrites work/seams.md from the delivered file
    # (keeping a reader's verdict while the seam's words are unchanged); every seam needs a PASS from Quill/Quinn, the judge or Marshal.
    seams = os.path.join(TOOLS, "seams.py")
    if os.path.exists(seams):
        subprocess.run([sys.executable, "-I", seams, job.dir, "--name", job.delivered()], capture_output=True, text=True)
        sm = open(job.p("work", "seams.md"), encoding="utf-8").read() if os.path.exists(job.p("work", "seams.md")) else ""
        vs = [l for l in sm.splitlines() if "VERDICT (reader)" in l]
        blank = sum(1 for l in vs if "PASS / FAIL + why" in l)
        fail = sum(1 for l in vs if re.search(r"VERDICT \(reader\):\s*FAIL", l))
        chk(bool(vs) and not blank and not fail, f"every narrator<->tape seam read and PASS in work/seams.md ({len(vs)} seams, {blank} unread, {fail} FAIL)", "Quill/Quinn, Marshal")
    # free local translated subtitles + localizations (es/pt/hi); never blocks the video, never touches packaging.json
    tsubs = os.path.join(TOOLS, "translate-subs.py")
    vpy = os.environ.get("EH_VENV_PY", "<STUDIO_ROOT>/tts/venv/Scripts/python.exe")
    # 15 Nov 2026 (Marshal, Patterson): translate-subs.py skips a track that already exists, so a rebuilt English .srt left es/pt/hi
    # up to 9.6 s off. Re-run (with --force, old tracks backed up) whenever any copy is missing or older than the delivered English .srt.
    src_srt = job.o(job.delivered() + ".srt")
    if os.path.exists(src_srt) and os.path.exists(tsubs) and os.path.exists(vpy):
        langs = ("es", "pt", "hi")
        copies = {lg: job.o(f"{job.delivered()}.{lg}.srt") for lg in langs}
        stale = [lg for lg, cp in copies.items() if not os.path.exists(cp) or mtime(cp) < mtime(src_srt)]
        if not stale:
            log(f"  translate-subs: es/pt/hi are newer than {os.path.basename(src_srt)}: kept")
        else:
            try:
                stamp = time.strftime("%Y%m%d-%H%M")
                for lg in stale:
                    if os.path.exists(copies[lg]):   # a hand-corrected track is never lost: the old file is kept beside it
                        shutil.copy2(copies[lg], copies[lg][:-4] + f".before-oneshot-{stamp}.srt")
                log(f"  translate-subs: {', '.join(stale)} missing or older than {os.path.basename(src_srt)}: translating again (--force)")
                r = subprocess.run([vpy, tsubs, job.dir, "--name", job.delivered(), "--device", "cpu", "--force"], capture_output=True, text=True, timeout=3 * 3600)
                tail = (r.stdout or r.stderr or "").strip().splitlines()[-1:] or [""]
                log(f"  translate-subs: exit {r.returncode}; {tail[0][:120]}")
                if r.returncode:
                    job.todo.append("Ace: translate-subs.py failed (see oneshot log); es/pt/hi captions not made")
                old = [lg for lg, cp in copies.items() if not os.path.exists(cp) or mtime(cp) < mtime(src_srt)]
                if old:
                    job.todo.append(f"Ace: es/pt/hi tracks still missing or older than the English .srt after translate-subs ({', '.join(old)}): they drift")
            except Exception as e:
                job.todo.append(f"Ace: translate-subs.py did not run ({e})")
    # 15 Nov 2026 (Caddie, Marshal R3-4): the es/pt/hi YouTube descriptions in localizations.json must carry the narration credit,
    # stay under YouTube's 5000-byte limit (the API counts bytes; Hindi is 3 bytes a letter) with margin, and use the English chapter times.
    # A hand-translated localizations-hand.json (applied by translate-subs.py) must match the current English title + description.
    try:
        locp = job.p("localizations.json")
        if os.path.exists(locp):
            en_desc = pk.get("description_final") or pk.get("description") or ""
            chap_re = r"^(\d+:\d{2}(?::\d{2})?)\s"
            en_times = re.findall(chap_re, en_desc, re.M)
            for lg, v in (jload(locp, {}) or {}).items():
                d = (v or {}).get("description", "")
                nb = len(d.encode("utf-8"))
                bad = []
                if "Adrian" not in d:
                    bad.append("no 'Adrian' narration credit")
                if nb > 4900:
                    bad.append(f"{nb} bytes (YouTube limit 5000; keep under 4900)")
                if re.findall(chap_re, d, re.M) != en_times:
                    bad.append("chapter times differ from the English description")
                chk(not bad, f"localizations.json {lg}: narration credit, under 4900 bytes ({nb}), English chapter times" + (f" [{'; '.join(bad)}]" if bad else ""), "Caddie")
        handp = job.p("localizations-hand.json")
        if os.path.exists(handp):
            want = hashlib.sha256(((pk.get("title") or "") + chr(10) + (pk.get("description_final") or pk.get("description") or "")).encode("utf-8")).hexdigest()
            chk((jload(handp, {}) or {}).get("_src_sha256") == want,
                "localizations-hand.json matches the current English title + description_final (else re-translate by hand and update _src_sha256)", "Caddie")
    except Exception as e:
        job.todo.append(f"Caddie: localizations check did not run ({e})")
    lock = job.lock_reason()
    L = [f"# One-shot summary: {job.id}", "", f"{now()}. Story: {jj.get('story', '')}. Narrator: {job.narrator()}." +
         (f" LOCKED: {lock}." if lock else ""), "", "## Steps", "", "| step | result | note |", "|---|---|---|"]
    L += [f"| {s} | {st} | {n.replace(chr(10), ' ')[:300]} |" for s, st, n in job.results]
    L += ["", "## For Ty", "",
          f"- Long video: `{job.o(job.delivered() + '.mp4')}` (Studio: {STUDIO}, story page)",
          f"- Listen list: `{job.p('listen-list.md')}` (the only spots a person needs to hear; plus the first 60 s)",
          "- Whisper is a proxy for an ear: nobody on the team can listen the way Ty does.", "",
          "## Agent checklist (not run by this tool)", "", "| done | item | who |", "|---|---|---|"] + rows
    reads = job.reads or delivery_reads_from_disk(job)
    if reads:
        L += ["", "## Reads (measured, playbook v3)", ""] + [f"- {t}" for t in dict.fromkeys(reads)]
    if job.todo:
        L += ["", "## To read or fix", ""] + [f"- {t}" for t in dict.fromkeys(job.todo)]
    L += ["", "Marshal: run the review on top of this (desk/team/marshal.md); this file is evidence, not the verdict."]
    if not job.a.dry_run and not (lock and not job.a.force):
        open(job.p("oneshot-summary.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
        log(f"  -> {job.p('oneshot-summary.md')}")
    else:
        log("  (summary not written: dry run or locked job)")
        for l in L[L.index("## Agent checklist (not run by this tool)"):]:
            log("  " + l)
    return f"{sum(1 for r in rows if r.startswith('| yes'))}/{len(rows)} agent items done"


# ---------------------------------------------------------------- dry run plan
def plan_line(job, step):
    narr = job.narrator()
    t = lambda *x: " ".join(str(y) for y in x)
    J = job.dir
    if step == "voice":
        return [t("faceless.py", J, "--narrator", narr, "--name", NAME, "--voice-only", *job.flow_flag(narr), "  (long video: deliver.py on [payoff]/[turn] units, --deliver off to skip)"),
                t("voice-qc.py", J, "--name", NAME, " -> faceless --revoice <blocks> --seed-bump (up to 3 per block) -> full voice-qc -> listen-list.md")]
    if step == "assemble":
        return [t("music.py", J, "--name", NAME, "--mood drone   (exactly once; refuses music on music)")]
    if step == "pro":
        out = job.o(PRO_OUT + ".mp4")
        newest = max(mtime(job.o(f"{NAME}-nomusic.mp4")), mtime(job.p("pro-scenes.json")), mtime(job.o(f"{NAME}.timeline.json")), mtime(job.p("visuals.json")))
        state = "up to date, would skip" if os.path.exists(out) and mtime(out) > newest else "would render"
        extra = [t("evidence.py", J, "--name", NAME, "--narration", PRO_OUT, "--out", EVID_OUT, "  (evidence-led: official runs spliced in; out/evidence-long.mp4 is delivered)")] if job.evidence_led() else []
        return [t("check-anchors.py", J, "--name", NAME), t("pro-look.py", J, "--name", NAME, "--out", PRO_OUT, "--workers", job.a.workers, f"   ({state})")] + extra
    if step == "checks":
        return ["ebur128 loudness/true peak, blackdetect+freezedetect, silencedetect pauses, effects budget, AI clips, chapters -> packaging.json, .srt"]
    if step == "shorts":
        viz = ((jload(job.p("viz-spec.json"), {}) or {}).get("shorts") or {})
        plans = ((jload(job.p("pro-shorts-plan.json"), {}) or {}).get("clips") or {})
        return [f"{s}: faceless --voice-only, voice-qc loop" + (", viz-sync" if s in viz else "") + ", faceless --vertical, short-music"
                + (", pro-short" if s in plans or job.a.pro_all_shorts else " (no pro plan: plain cut)") for s in job.short_ids()]
    return []


# ---------------------------------------------------------------- main
def main():
    for _s in (sys.stdout, sys.stderr):      # Chip 15 Nov 2026: a redirected log (cp1252) crashed the run on a phoneme character (U+0259) printed from name-phones output
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="The Empty Halls one-shot pipeline (desk/one-shot.md)")
    ap.add_argument("job")
    ap.add_argument("--from", dest="frm", choices=STEPS, default=None, help="start at this step")
    ap.add_argument("--only", choices=STEPS, default=None, help="run just this step")
    ap.add_argument("--dry-run", action="store_true", help="plan only: nothing heavy runs and nothing is written in the job")
    ap.add_argument("--force", action="store_true", help="allow writing outputs of a locked (approved / posted / launching) job")
    ap.add_argument("--force-render", action="store_true", help="re-render the pro cut and Shorts even when up to date")
    ap.add_argument("--picture-change", action="store_true", help="the picture really changes: let assemble/pro redo a finished long video even when the guard sees a voice-only change (logged)")
    ap.add_argument("--gates-only", action="store_true", help="the pro step runs every pre-render gate (plan, text, sound probe) and stops before any render (Chip 16 Nov 2026)")
    ap.add_argument("--narrator", default=None, help="narrator id (default: job.json, script front matter, then narrators.json rotation)")
    ap.add_argument("--shorts", default=None, help="only these Shorts, e.g. short-1,short-3")
    ap.add_argument("--pro-all-shorts", action="store_true", help="pro look for every Short (clips without a plan get the automatic plan)")
    ap.add_argument("--workers", type=int, default=2, help="HyperFrames workers (2 while Ty uses the PC)")
    ap.add_argument("--wait-max", type=int, default=240, help="minutes to wait for other heavy jobs before giving up")
    ap.add_argument("--no-wait", action="store_true", help="stop instead of waiting when another heavy job runs")
    ap.add_argument("--config", default=None, help="JSON with 'paths' and 'commands' overrides (default <job>/oneshot.json if present)")
    ap.add_argument("--log", default=None, help="write the log here (default <job>/oneshot-log.md; a dry run of a locked job writes none)")
    a = ap.parse_args()
    job = Job(a.job, a)
    if not a.dry_run:      # Pixel 17 Nov 2026: the job's edit lock (work/.edit.lock); children (pro-look, edit.py ...) inherit it
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import editlock
        editlock.take_or_exit(job.dir, "oneshot " + (a.only or a.frm or "all"))
    if not os.path.exists(job.script):
        sys.exit(f"oneshot: {job.script} is missing")
    lock = job.lock_reason()
    log_path = a.log or (None if a.dry_run and lock else job.p("oneshot-log.md"))
    log = Log(log_path)
    steps = [a.only] if a.only else STEPS[STEPS.index(a.frm):] if a.frm else list(STEPS)
    log(f"# oneshot {job.id}" + (" (DRY RUN)" if a.dry_run else ""))
    log("")
    log(f"{now()}; steps: {', '.join(steps)}; narrator: {job.narrator()}; "
        + (f"LOCKED: {lock}" + (" (--force given)" if a.force else "") if lock else "not locked"))
    busy = heavy_running()
    if busy:
        log(f"heavy jobs running now ({len(busy)}): heavy steps wait for them (one at a time):")
        for p, c in busy:
            log(f"  pid {p}: {c}")
    job.t_start = time.time()
    code = 0
    for step in steps:
        log("")
        log(f"## {step}")
        if step in WRITES and lock and not a.force:
            if a.dry_run:
                log(f"  LOCKED, would not run without --force ({lock})")
                for line in plan_line(job, step):
                    log(f"  (plan) {line}")
                job.results.append((step, "locked", lock))
                continue
            msg = f"the job is locked ({lock}); {step} writes outputs. Use --force only if Ty asked for this change."
            log(f"  STOPPED: {msg}")
            job.results.append((step, "STOPPED", msg))
            code = 2
            break
        if a.dry_run and step in WRITES:
            for line in plan_line(job, step):
                log(f"  (plan) {line}")
            job.results.append((step, "planned", "dry run"))
            continue
        if step in ("assemble", "pro") and not a.dry_run:
            why = voice_only_guard(job, step)
            if why and not a.picture_change:
                log.guard(f"  REFUSED {step}: voice-only change: use edit.py voice-fix ({why})")
                log(f"  ({why}. A voice note is fixed in the voice only (Ty, 17 Nov 2026): python studio/tools/edit.py voice-fix {job.id} <file> --at <time> "
                    "--mode natural|close-gap|retake --apply. Re-run with --picture-change only if the picture really changes.)")
                print("voice-only change: use edit.py voice-fix", file=sys.stderr, flush=True)
                job.results.append((step, "REFUSED", "voice-only change: use edit.py voice-fix"))
                code = 3
                break
            if why:
                log.guard(f"  OVERRIDE {step} (--picture-change): the guard saw a voice-only change ({why}); {step} runs anyway")
        try:
            t = time.time()
            if step == "text":
                note = step_text(job, log)
            elif step == "voice":
                note = step_voice(job, log)
            elif step == "assemble":
                note = step_assemble(job, log)
            elif step == "pro":
                note = step_pro(job, log)
            elif step == "checks":
                if a.dry_run:
                    for line in plan_line(job, step):
                        log(f"  (plan) {line}")
                note = step_checks(job, log, bool(lock))
            elif step == "shorts":
                note = step_shorts(job, log)
            else:
                note = step_final(job, log)
            log(f"  PASS ({time.time() - t:.0f} s): {note}")
            job.results.append((step, "PASS", note))
        except Gate as g:
            log("")
            log("!" * 78)
            log(f"STOPPED at '{step}': {g}")
            log("!" * 78)
            job.results.append((step, "STOPPED", str(g)))
            code = 2
            if not a.dry_run:
                break
    log("")
    log("## Result")
    for s, st, n in job.results:
        log(f"- {s}: {st}" + (f" ({n.splitlines()[0][:160]})" if n else ""))
    if job.todo:
        log("")
        log("## To read or fix (agents)")
        for t_ in dict.fromkeys(job.todo):
            log(f"- {t_}")
    if code == 0 and not a.dry_run:
        log("")
        log(f"Next: --from {STEPS[STEPS.index(steps[-1]) + 1]}" if steps[-1] != "final" else "Done: hand oneshot-summary.md to Marshal.")
    return code


if __name__ == "__main__":
    sys.exit(main())
