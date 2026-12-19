"""Voice timing QC: find the narration problems a listener hears, without listening to the whole video.

  python studio/tools/voice-qc.py <job> [--name video-ours] [--vertical short-N] [--blocks 13,21]
                                        [--words words.json --audio voice.wav] [--script script.md]
                                        [--device auto|cpu|cuda] [--model large-v3] [--no-recheck] [--out-dir DIR]

Ty, 12 Nov 2026, after hearing "one stayed in the Dutch... [lag] ...Room" and a sentence that only restated the
one before it: "yeah we need to catch stuff like that when going through all the timing of the videos".

What it checks (Whisper word times mapped back onto the SCRIPT, because Whisper's own punctuation is unreliable):
  1. hitches     a pause of 0.15 s or more where the script has no punctuation ("Dutch | Room"), found two ways:
                 the gap between Whisper's word times, and silence measured in the audio itself (catches a pause
                 Whisper hid inside a word's time). Plus drawn-out words (listen list only).
  2. misreads    words Whisper hears differently from the script after normalising numbers, contractions and
                 case ("Monet" for "Manet", a name read wrong), dropped words and extra words.
  3. stutters    a word said twice, or an "um/uh", that is not in the script.
  4. endings     sentences that end rising (pitch of the last ~0.3 s against the low point of the last second);
                 listen list only. Playbook v2 (13 Nov 2026): the hook, the closing line, [payoff] lines and turn lines
                 ([turn] / [chain], or a short line opening on But/Then/So...) FAIL when the last word sits +1.5 st or more
                 over the rest of the sentence (cadence.py's measure), so oneshot re-voices them; the overall rising
                 share is reported against a 15% target.
                 Playbook v3 (13 Nov 2026, desk/notes.md "playbook v3 adopted", rows 13 + 20): the rising share is a GATE
                 per format: Shorts 15% or less is the FIRST voice gate and ANY Short line rising +1.5 st is re-voiced
                 (best of 3 seeds); long 20% or less (15% stretch), key lines re-voiced as before. Over the gate after
                 the re-voice rounds = a "rising-share" FAIL (Ty's listen list / re-direct the take).
  4b. pitch drift (Ty, 14 Nov 2026: "when they are talking about the dehydrator his voice gets kinda high pitched"): the
                 narration is cut into 4-second windows (step 1 s) per block and each window's median pitch is measured against
                 the narration median (studio/tools/pitch_drift.py), in semitones. A block with any window +2.0 st or more goes
                 on the RE-VOICE list (best of 3 seeds; faceless.py first swaps in a calmer take it already has on disk);
                 +2.5 st or more after the tries is a hard FAIL (stays out of Ty's listen list, oneshot stops). Drops of the same
                 size are listed (listen list). The per-block drift table is in voice-qc.md/.json ("pitch_drift").
                 Also (15 Nov 2026, Marshal on Patterson): 4 s windows that STRADDLE a block join, slid in 0.25 s steps across
                 every join on the assembled narration (a high ending meeting a high start never sits inside one block). A
                 cross-join window +2.0 st or more puts the block whose side of the window sits higher on the same RE-VOICE
                 list (same +2.5 hard rule after 3 tries, same calm-take picker). Joins with official tape between are skipped.
                 Table: voice-qc.md "Windows across block joins", json pitch_drift.joins.
  4c. artifact scan (Ty, 15 Nov 2026: "robot voice", about 4 s at 14:42 and 17:03 of the Patterson video): 1 s windows (0.5 s step)
                 of the narration's TEXTURE (harmonics-to-noise, cepstral peak prominence, 2-8 kHz harmonicity; spectral flatness is
                 measured but did not separate Ty's spots) against the narration's own robust median (pitch_drift.py "artifact scan").
                 FAIL (re-voice) = 3+ windows at raw >= 1.2 peaking at 1.6+, or a whole block whose median hnr / cpp sit 3 / 2 robust z
                 under the other blocks. Weaker runs (worst 8) and every rubberband-processed span (deliver.py stretch / tempo /
                 staircase; the only thing that rewrites texture) go on Ty's listen list with the texture before and after. Table:
                 voice-qc.md "Voice texture scan", json artifact_scan. --no-artifacts skips it. Shorts are scored against the job's long
                 narration (voice/artifact-ref.json, written by a full long run). Calibration and how well it separates: pitch_drift.py.
  4d. --takes 25,34: no voicing, no Whisper. Every take of those blocks already on disk (voice/NNN-*.mp3) with the word check from
                 the take's own word times, pitch drift, texture, the rising last word of every key line, which take is IN USE and what
                 revoice.json says (REJECTED / current). Writes <job>/voice-takes.md and .json: "Clean on every measure" is the free pick.
  5. restatement back-to-back script sentences that say the same thing (shared key number, a "that time" that
                 points back at a duration, or high content-word overlap). Text only, for Quinn; never fails.
Every hard flag (misread, stutter, dropped word) is heard a second time: the spot is cut out and transcribed again
(large-v3 by default). If the second pass hears the script, the flag drops to the listen list (Whisper, not voice).

Writes <job>/voice-qc.md + voice-qc.json (Shorts: voice-qc-short-N.md/.json). Exit code 1 if any hitch,
misread or stutter is open, and prints the blocks to re-voice:
  python studio/tools/faceless.py <job> --narrator <id> [--name video-ours] --voice-only --revoice 13,21 --seed-bump
Blocks are faceless.py's block numbers (`faceless.py <job> --list`, or within the Short for --vertical).

Inputs it finds on its own (newest that matches the narration):
  long video  out/<name>.timeline.json; words: work/pro/words.json (+ work/pro/voice.wav) when newer than the
              timeline, else its own Whisper run on out/shots-<name>/narration.wav (cached in work/voice-qc/)
  Short       out/<short-N>.timeline.json; words: out/shots-<short-N>/words.json (+ narration.wav)
--blocks re-checks only those blocks (and transcribes only their stretch: fast after a --revoice).
--text-only --script <job>/script.md runs just the restatement check on a script before it is voiced (Quinn).
pronounce.json respellings are understood (the voice read "Lorintz" for "Lorincz"); a name Whisper always writes
another way can be accepted with pronounce.json {"heard_ok": {"Lorincz": ["Lorentz", "Lorenz"]}} or --accept.
Runs on CPU with numpy only (plus faster-whisper when it has to transcribe).
"""
import argparse
import datetime
import difflib
import hashlib
import importlib.util
import itertools
import json
import os
import re
import subprocess
import sys

if os.name == "nt":  # never lag Ty's PC (11 Nov 2026)
    try:
        import ctypes
        (lambda k: (setattr(k.GetCurrentProcess, 'restype', ctypes.c_void_p), setattr(k.SetPriorityClass, 'argtypes', [ctypes.c_void_p, ctypes.c_uint32]), k.SetPriorityClass(k.GetCurrentProcess(), 0x00004000)))(ctypes.windll.kernel32)
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
DEFERRED_NAMES = []          # misreads on names that the phoneme gate judges (Whisper's spelling is not an ear)


def name_has_pattern(word):
    """True when name-phones.py has a pass pattern for this name (its built-in PATTERNS, studio/tools/name-patterns.json): then the phonemes decide, not Whisper's spelling."""
    base = re.sub(r"(['’]s|s)?$", "", word.strip(".,;:!?\"'()")) if word else ""
    try:
        d = json.load(open(os.path.join(HERE, "name-patterns.json"), encoding="utf-8"))
    except Exception:
        d = {}
    known = {k.lower() for k in d if not k.startswith("_")} | {"leongatha", "wonthaggi", "koonwarra", "outtrim", "loch"}
    return word.strip(".,;:!?\"'()").lower().removesuffix("’s").removesuffix("'s") in known or base.lower() in known
if HERE not in sys.path:
    sys.path.insert(0, HERE)
TRANSCRIBE_CANDIDATES = [os.environ.get("VOICEQC_TRANSCRIBE", ""), os.path.join(HERE, "transcribe-local.py"),
                         os.path.join(HERE, "transcribe-words.py"), "<VIDEO_TOOLS>/transcribe-local.py"]

# thresholds (seconds / semitones); the 0.15 s hitch gate is Ty's rule from desk/notes.md, 12 Nov 2026
HITCH = 0.15          # mid-phrase pause that fails
QUIET_CONFIRM = 0.12  # a Whisper gap >= HITCH needs at least this much measured silence to fail (else listen list)
PUNCT_NEAR = 0.25     # a measured silence this close to a punctuated boundary belongs to that boundary
STRETCH = 2.6         # drawn-out word: this many times the typical duration for its length...
STRETCH_MIN = 0.75    # ...and at least this long (s)
RISE = 5.0            # rising ending (semitones over the low point of the last second). Chatterbox at exaggeration
                      # 0.8 ends most statements 0-3 st up (Gardner median 1.5), so only clear rises are listed
RISE_MAX = 11.0       # above this the pitch tracker probably jumped an octave: ignored
RISE_KEY = 1.5        # playbook v2 (C4, 13 Nov 2026): a hook, payoff, turn or closing-question line whose last word sits this
                      # many semitones over the rest of its sentence (cadence.py's measure; winners rise on 8-26% of endings,
                      # ours 36%) is re-voiced with a new seed (up to 3 tries, then Ty's listen list)
RISE_SHARE_TARGET = 0.15  # v2's reported target (kept for old readers of voice-qc.json)
# playbook v3 (rows 13, 20): the overall share of sentence ends rising RISE_KEY+ is a gate per format. Shorts: the
# strongest view signal measured (rho -0.50, faceless -0.65; lowest third 5.3M vs 1.5M median views). Long: median 20%.
RISE_SHARE_GATE = {"short": 0.15, "long": 0.20}
RISE_SHARE_STRETCH = {"short": 0.11, "long": 0.15}
RISE_LIST = 12        # at most this many endings in the listen list (worst first)

STOP = set("""a an the and or but so of to in on at by for from with as is was were be been are am it its it's this that
these those there their they them he him his she her we our you your i me my not no do did does done has have had
than then into onto out up down over off about after before when where who whom whose which what while if
just very also too only all any each one some such own same can could would should will shall may might must
been being""".split())
FILLERS = {"um", "uh", "uhm", "er", "erm", "ah", "eh", "hmm", "mm", "mhm"}
EQUIV = {"mr": "mister", "mrs": "missus", "dr": "doctor", "st": "saint", "ok": "okay", "vs": "versus",
         "grey": "gray", "theatre": "theater", "centre": "center", "programme": "program", "colour": "color"}
CONTRACTIONS = [("n't", " not"), ("'re", " are"), ("'ve", " have"), ("'ll", " will"), ("'d", " would"), ("'d", " had"),
                ("'m", " am"), ("'s", " is"), ("'s", " has")]


# ------------------------------------------------------------------ text normalising
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
ORD = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}


def int_words(n):
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else " " + ONES[n % 10])
    for div, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= div:
            hi, lo = divmod(n, div)
            return int_words(hi) + " " + name + ("" if lo == 0 else " " + int_words(lo))
    return str(n)


def year_words(n):
    if 2000 <= n <= 2009:
        return "two thousand" + ("" if n == 2000 else " " + int_words(n - 2000))
    hi, lo = divmod(n, 100)
    if lo == 0:
        return int_words(hi) + " hundred"
    return int_words(hi) + (" oh " if lo < 10 else " ") + int_words(lo)


def ordinal(words):
    *head, last = words.split(" ")
    if last in ORD:
        last = ORD[last]
    elif last.endswith("y"):
        last = last[:-1] + "ieth"
    else:
        last += "th"
    return " ".join(head + [last])


def letters(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def token_alts(raw):
    """Spoken forms of one written token, as letter-only strings. First = the form used for alignment."""
    t = raw.strip().lower().replace("\u2019", "'").replace("\u2018", "'")
    t = re.sub(r"^[\"'(\[\u201c]+|[\"')\]\u201d,.;:!?\u2026]+$", "", t)
    t = t.strip("-\u2014\u2013")
    if not t:
        return [""]
    alts = []
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(am|pm|a\.m|p\.m)?", t)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        alts.append(int_words(h) + ("" if mi == 0 else (" oh " if mi < 10 else " ") + int_words(mi)))
        alts.append(int_words(h) + " " + int_words(mi))
    m = re.fullmatch(r"[.:](\d{2})", t)  # Whisper splits a clock time "one twenty" into "1" + ".20"
    if m and not alts:
        mi = int(m.group(1))
        alts += [("oh " if mi < 10 else "") + int_words(mi), "point " + " ".join(ONES[int(c)] for c in m.group(1))]
    m = re.fullmatch(r"(\$?)(\d[\d,]*)(\.\d+)?(%|st|nd|rd|th|s|am|pm)?", t)
    if m and not alts:
        dollar, num, dec, suf = m.group(1), int(m.group(2).replace(",", "")), m.group(3), m.group(4) or ""
        forms = []
        if 1100 <= num <= 2099 and not dollar and not dec and "," not in m.group(2):
            forms.append(year_words(num))
        forms.append(int_words(num))
        if 100 <= num <= 999 and not dollar and not dec and not suf:
            hh_, mm_ = divmod(num, 100)  # a clock time without the colon (151 = "one fifty-one"), a statute (776 = "seven seventy-six")
            forms.append(int_words(hh_) + ("" if mm_ == 0 else (" oh " if mm_ < 10 else " ") + int_words(mm_)))
        if num < 10000 and not dec:
            forms.append(" ".join(ONES[int(c)] for c in m.group(2).replace(",", "")))  # 911 -> nine one one
        if dec:
            forms = [f + " point " + " ".join(ONES[int(c)] for c in dec[1:]) for f in forms]
            if len(dec) == 3 and num <= 12:  # Whisper writes a clock time "one thirty-five" as 1.35
                mi = int(dec[1:])
                forms.append(int_words(num) + (" oh " if mi < 10 else " ") + int_words(mi))
        if suf in ("st", "nd", "rd", "th"):
            forms = [ordinal(f) for f in forms]
        elif suf == "s":
            forms = [f + "s" if not f.endswith("y") else f[:-1] + "ies" for f in forms]
        elif suf == "%":
            forms = [f + " percent" for f in forms]
        elif suf in ("am", "pm"):
            forms = [f + " " + suf for f in forms]
        if dollar:  # "$500" also stands for "five hundred" when "million dollars" follows as words
            forms = [f + " dollars" for f in forms] + forms
        alts += forms
    if not alts:
        alts.append(t)
        for a, b in CONTRACTIONS:
            if t.endswith(a):
                base = t[: -len(a)]
                if a == "n't":
                    base = {"wo": "will", "ca": "can", "sha": "shall"}.get(base, base)
                alts.append(base + b)
    out = []
    for x in alts:
        x = letters(x)
        x = EQUIV.get(x, x)
        if x not in out:
            out.append(x)
    return out or [""]


def phrase_variants(tokens, limit=64):
    """Letter-only spellings of a run of tokens (every combination of token alternatives, then without 'and' and
    'dollars', and 'a hundred' = 'one hundred')."""
    lists = [token_alts(t) for t in tokens]
    out = set()
    for combo in itertools.islice(itertools.product(*lists), limit):
        s = " ".join(combo)
        s = re.sub(r"\ba (hundred|thousand|million|billion)", r"one \1", s)
        for v in (s, re.sub(r"\b(and|dollars?)\b", " ", s)):
            out.add(letters(v))
    return out


def sound_key(w):
    """Rough 'sounds the same' key that keeps vowels: Dias = Diaz, knew = new, but Manet != Monet."""
    s = letters(w)
    for a, b in (("ph", "f"), ("ck", "k"), ("kn", "n"), ("wr", "r"), ("gh", ""), ("q", "k"), ("x", "ks"), ("z", "s"),
                 ("ee", "i"), ("ea", "i"), ("ie", "i"), ("ey", "i"), ("y", "i")):
        s = s.replace(a, b)
    s = re.sub(r"c(?=[eiy])", "s", s).replace("c", "k")
    s = re.sub(r"(.)\1+", r"\1", s)
    s = s[:-1] if len(s) > 3 and s.endswith("e") else s
    return s[:-1] + "t" if s.endswith("d") else s  # "let inside" / "led inside": a flapped t sounds like d


def stem(w):
    w = letters(w)
    for suf in ("ings", "ing", "ies", "ied", "es", "ed", "ly", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf in ("ies", "ied") else "")
    return w


# ------------------------------------------------------------------ inputs
def load_faceless():
    for p in (os.path.join(HERE, "faceless.py"),):
        if os.path.exists(p):
            spec = importlib.util.spec_from_file_location("faceless_qc", p)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            return m
    return None


AUDIO_TAG = re.compile(r"\s*\[(?!VISUAL:|VERIFY:)[^\[\]()]{1,40}\](?!\()\s*", re.I)
PRON = re.compile(r"\[([^\[\]]+)\]\(/[^)]*/\)")


# Playbook v2 (13 Nov 2026) script markers: "[turn]" a turn line, "[payoff]" a payoff line, "[chain]" the one marked
# climax chain of up to 3 short sentences in a long video. Never voiced or captioned (faceless.py strips them for every
# engine); voice-qc uses them for the short-run gate and the +1.5 st rising-ending check on key lines.
KEY_TAG = re.compile(r"\[(turn|payoff|chain)\]", re.I)
KEY_MARK = "\u2063"  # invisible separator: stands in for a key marker while the words are split
TURN_START = re.compile(r"^[\"'\u201c(]?(?:but|then|so|until|now|still|yet|and then|instead|except)\b", re.I)
CONNECTOR = re.compile(r"^[\"'\u201c(]?(so|and|but|then|now|until)\b", re.I)


def marked_words(text):
    """(words, tags per word) of a block as the voice reads it; a key marker tags the word after it."""
    t = PRON.sub(lambda m: m.group(1), text)
    t = KEY_TAG.sub(lambda m: " " + KEY_MARK + m.group(1).lower() + " ", t)
    t = AUDIO_TAG.sub(" ", t)
    words, tags, pending = [], [], set()
    for w in t.split():
        if w.startswith(KEY_MARK):
            pending.add(w[1:]); continue
        if not (letters(w) or re.search(r"\d", w)):
            continue
        words.append(w); tags.append(sorted(pending)); pending = set()
    return words, tags


def strip_tags(t):
    t = PRON.sub(lambda m: m.group(1), t)
    t = AUDIO_TAG.sub(" ", t)
    return re.sub(r"\s{2,}", " ", t).strip()


def ends_punct(raw):
    t = raw.rstrip("\"'\u201d\u2019)]")
    return bool(re.search(r"([,.;:!?\u2026\u2014\u2013]|--)$", t))


def sentence_end(raw, nxt):
    t = raw.rstrip("\"'\u201d\u2019)]")
    if t.endswith("...") or t.endswith("\u2026"):
        return nxt is None or bool(re.match(r"^[\"'\u201c(]?[A-Z]", nxt or ""))
    return bool(re.search(r"[.!?]$", t)) and (nxt is None or bool(re.match(r"^[\"'\u201c(\[]?[A-Z]", nxt)))


def mtime(p):
    return os.path.getmtime(p) if p and os.path.exists(p) else 0.0


def find_transcriber():
    for p in TRANSCRIBE_CANDIDATES:
        if p and os.path.exists(p):
            return p
    sys.exit("voice-qc: no transcriber found (set VOICEQC_TRANSCRIBE to transcribe-local.py)")


def transcribe(audio, out_json, model, device):
    cmd = [sys.executable, find_transcriber(), audio, "--output", out_json, "--model", model, "--language", "en"]
    if device:
        cmd += ["--device", device]
    print(f"  Whisper {model} on {device or 'auto'}: {os.path.basename(audio)}", flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(out_json):
        sys.exit("voice-qc: Whisper failed:\n" + (r.stdout[-600:] + r.stderr[-1200:]))
    return json.load(open(out_json, encoding="utf-8"))


def read_audio(path, sr=16000):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32), sr


def write_wav(path, x, sr):
    import numpy as np
    tmp = path + ".f32"
    open(tmp, "wb").write(np.asarray(x, dtype=np.float32).tobytes())
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", tmp, path], check=True)
    os.remove(tmp)


def crops_transcribe(x, sr, spans, work, model, device, tag):
    """Transcribe several stretches of the audio in one Whisper run (joined with 1.2 s of silence), times mapped back."""
    import numpy as np
    if not spans:
        return []
    gap = np.zeros(int(1.2 * sr), np.float32)
    parts, offs, pos = [], [], 0.0
    for t0, t1 in spans:
        a, b = max(0, int(t0 * sr)), min(len(x), int(t1 * sr))
        parts += [gap, x[a:b]]
        offs.append((pos + len(gap) / sr, a / sr, (b - a) / sr))
        pos += (len(gap) + (b - a)) / sr
    parts.append(gap)
    y = np.concatenate(parts)
    key = hashlib.sha1(y[:: max(1, len(y) // 200000)].tobytes() + f"{model}|{tag}".encode()).hexdigest()[:10]
    wav = os.path.join(work, f"crops-{tag}-{key}.wav")
    wj = os.path.join(work, f"crops-{tag}-{key}.json")
    if not os.path.exists(wj):
        write_wav(wav, y, sr)
        transcribe(wav, wj, model, device)
    words = [w for w in json.load(open(wj, encoding="utf-8")).get("words", []) if w.get("type", "word") == "word"]
    out = [[] for _ in spans]
    for w in words:
        for k, (cs, src, d) in enumerate(offs):
            if cs - 0.05 <= w["start"] <= cs + d + 0.05:
                out[k].append({**w, "start": w["start"] - cs + src, "end": w["end"] - cs + src})
                break
    return out


# ------------------------------------------------------------------ audio measures
class Audio:
    def __init__(self, x, sr):
        import numpy as np
        self.x, self.sr = x, sr
        self.win = sr // 100
        n = len(x) // self.win
        rms = np.sqrt(np.mean(x[: n * self.win].reshape(n, self.win) ** 2, axis=1) + 1e-12)
        self.db = 20 * np.log10(rms)
        speech = self.db[self.db > -50]
        med = float(np.median(speech)) if len(speech) else -20.0
        self.floor = min(-35.0, max(-55.0, med - 30.0))
        self.quiet = self.db < self.floor

    def runs(self, min_len):
        """[(t0, t1)] of quiet stretches at least min_len long."""
        out, i, q, n = [], 0, self.quiet, len(self.quiet)
        while i < n:
            if q[i]:
                j = i
                while j < n and q[j]:
                    j += 1
                if (j - i) / 100 >= min_len:
                    out.append((i / 100, j / 100))
                i = j
            else:
                i += 1
        return out

    def longest_quiet(self, t0, t1):
        a, b = max(0, int(t0 * 100)), min(len(self.quiet), int(t1 * 100))
        best = run = 0
        for v in self.quiet[a:b]:
            run = run + 1 if v else 0
            best = max(best, run)
        return best / 100

    def longest_zero(self, t0, t1):
        """Longest stretch of exact digital silence (inserted by a tool; a model's own pause still has a noise floor)."""
        a, b = max(0, int(t0 * 100)), min(len(self.db), int(t1 * 100))
        best = run = 0
        for v in self.db[a:b] < -90:
            run = run + 1 if v else 0
            best = max(best, run)
        return best / 100

    def quiet_share(self, t0, t1):
        a, b = max(0, int(t0 * 100)), min(len(self.quiet), int(t1 * 100))
        return float(self.quiet[a:b].mean()) if b > a else 1.0

    def f0(self, t0, t1):
        """Pitch track (Hz, NaN when unvoiced) every 10 ms: normalised autocorrelation, 65-300 Hz."""
        import numpy as np
        sr, x = self.sr, self.x
        fl = int(0.04 * sr)
        lo, hi = int(sr / 300), int(sr / 65)
        out = []
        for c in np.arange(t0, t1, 0.01):
            a = int(c * sr) - fl // 2
            if a < 0 or a + fl > len(x):
                out.append(np.nan); continue
            fr = x[a:a + fl] - x[a:a + fl].mean()
            e = float(np.dot(fr, fr))
            if e <= 1e-8 or 10 * np.log10(e / fl + 1e-12) < self.floor + 12:
                out.append(np.nan); continue
            spec = np.fft.rfft(fr, 2 * fl)
            ac = np.fft.irfft(spec * np.conj(spec))[: fl]
            ac = ac / (ac[0] + 1e-12)
            k = lo + int(np.argmax(ac[lo:hi]))
            out.append(sr / k if ac[k] >= 0.45 else np.nan)
        f = np.array(out)
        # median smoothing over 5 frames against octave jumps
        g = f.copy()
        for i in range(len(f)):
            w = f[max(0, i - 2): i + 3]
            w = w[~np.isnan(w)]
            g[i] = np.median(w) if len(w) and not np.isnan(f[i]) else np.nan
        return g

    def last_word_move(self, t0, t_last0, t_last1):
        """cadence.py's sentence-end measure: semitones from the body (t0 to the last word) to the last word."""
        import numpy as np
        def med(a, b):
            f = self.f0(a, b)
            f = f[~np.isnan(f)]
            return float(np.median(f)) if len(f) >= 3 else None
        body, last = med(t0, t_last0), med(t_last0, t_last1)
        if not body or not last:
            return None
        return float(12 * np.log2(last / body))

    def ending_rise(self, t_end):
        """Semitones the last ~0.3 s of voicing sits above the low point (15th pct) of the last second."""
        import numpy as np
        f = self.f0(t_end - 1.3, t_end + 0.15)
        v = np.where(~np.isnan(f))[0]
        if len(v) < 12:
            return None
        last = v[-1]
        tail = f[v[v >= last - 30]]
        window = f[v[v >= last - 100]]
        return float(12 * np.log2(np.median(tail) / np.percentile(window, 15)))


# ------------------------------------------------------------------ the check
def build_script(blocks, pron_for):
    toks = []
    sent = 0
    for bi, b in enumerate(blocks):
        words, wtags = marked_words(b["text"])
        pron = pron_for(bi)
        first = True
        for k, w in enumerate(words):
            nxt = words[k + 1] if k + 1 < len(words) else None
            say = None
            for a_, b_ in pron.items():
                if re.match(r"^\W*" + re.escape(a_), w):
                    say = b_
            canon = token_alts(w)
            toks.append({"w": w, "b": bi, "s": sent, "punct": ends_punct(w) or nxt is None, "end": sentence_end(w, nxt),
                         "first": first, "canon": canon[0], "alts": canon, "say": say, "tags": wtags[k],
                         "stop": canon[0] in STOP or len(canon[0]) <= 2 or
                                 bool(re.fullmatch(r"(?i)[\"'“(]?(i|you|we|they|he|she|it|that|there|what|who)['’](ll|re|ve|d|m|s)\W*", w)),
                         "name": bool(re.match(r"^[\"'\u201c(]?[A-Z]", w)) and not first and canon[0] not in STOP})
            first = False
            if toks[-1]["end"]:
                sent += 1
                first = True
        if toks and not toks[-1]["end"]:
            sent += 1
    # a word written with a capital somewhere mid-sentence is a name everywhere (also "Manet's" opening a sentence)
    names = {t["canon"].removesuffix("s") for t in toks if t["name"]} | {t["canon"] for t in toks if t["name"]}
    for t in toks:
        if not t["name"] and not t["stop"] and re.match(r"^[\"'“(]?[A-Z]", t["w"]) and \
                (t["canon"] in names or t["canon"].removesuffix("s") in names or re.search(r"[a-z][A-Z]", t["w"])):
            t["name"] = True
    return toks


def run_check(job, a):
    import numpy as np
    out_dir = a.out_dir or job
    vertical = a.vertical
    name = vertical or a.name or ("video-ours" if os.path.exists(os.path.join(job, "out", "video-ours.timeline.json")) else "video")
    tl_path = os.path.join(job, "out", f"{name}.timeline.json")
    tl = json.load(open(a.timeline or tl_path, encoding="utf-8")) if os.path.exists(a.timeline or tl_path) else None
    work = os.path.join(job, "work", "voice-qc")
    if a.out_dir:
        work = os.path.join(a.out_dir, "work")
    os.makedirs(work, exist_ok=True)

    # ---- the text that was voiced
    if a.script:
        fl = load_faceless()
        fm, sections = fl.parse_script(a.script)
        blocks = fl.short_blocks(sections, vertical) if vertical else fl.narration_blocks(sections.get("narration", ""))
        text_src = a.script
    elif tl:
        blocks, text_src = tl["blocks"], os.path.basename(tl_path)
    else:
        fl = load_faceless()
        fm, sections = fl.parse_script(os.path.join(job, "script.md"))
        blocks = fl.short_blocks(sections, vertical) if vertical else fl.narration_blocks(sections.get("narration", ""))
        text_src = "script.md"
    narrator = (tl or {}).get("narrator", "<narrator>")
    if a.text_only:  # Quinn and oneshot.py, before voicing: the text gates (restatements, short runs, length, banned talk)
        res = restatements(blocks)
        # restatements the team has read and kept on purpose: <job>/text-qc-ok.json {"restatements": ["words of the 2nd sentence"]}
        okp = os.path.join(job, "text-qc-ok.json")
        oks = json.load(open(okp, encoding="utf-8")).get("restatements", []) if os.path.exists(okp) else []
        open_res = [x for x in res if not any(o and o.lower() in x["second"].lower() for o in oks)]
        if vertical and blocks:  # a Short that opens on its number alone ("Twenty-five years.") and then tells it is the
            first = (sentences_of(blocks[:1]) or [(0, "")])[0][1]  # lead-number hook (Ty 11 Nov, "starts with 500 million")
            if len(first.split()) <= 4:
                open_res = [x for x in open_res if x["first"] != first]
        cues = []
        if a.script:  # quoted on-screen text inside [VISUAL] cues of this part of the script (narration, or this Short)
            _, secs = load_faceless().parse_script(a.script)
            raw = secs.get("narration", "")
            if vertical:
                ms = re.search(r"^## Short\s*%s\b.*?$(.*?)(?=^## |\Z)" % re.escape(vertical.split("-")[-1]), secs.get("shorts", ""), re.S | re.M | re.I)
                raw = ms.group(1) if ms else ""
            for m in re.finditer(r"^\[VISUAL:(.*)\]\s*$", raw, re.M):
                for q in re.findall(r"\"([^\"]{4,})\"|“([^”]{4,})”", m.group(1)):
                    cues.append(("cue", q[0] or q[1]))
        fails, warns, stats = text_gates(blocks, vertical, cues, fmt=clip_format(job, vertical, a.format))
        fails += [{"kind": "restatement", "block": x["blocks"][-1], "text": f"\"{x['first']}\" / \"{x['second']}\"",
                   "why": x["why"] + " (cut the repeat, or list it in text-qc-ok.json if it is a deliberate contrast)"} for x in open_res]
        status = "FAIL" if fails else "PASS"
        print(f"voice-qc --text-only {os.path.basename(job)} / {name}: {status}, {len(fails)} to fix, {len(warns)} to read "
              f"({stats['sentences']} sentences, average {stats['avg_words']} words, {stats['short_sentences']} under {SHORT_WORDS}) in {text_src}")
        for x in fails:
            print(f"  FIX  {x['kind']:15s} block {x['block']}: {x['text'][:160]}\n       ({x['why']})")
        for x in warns:
            print(f"  read {x['kind']:15s} block {x['block']}: {x['text'][:160]}\n       ({x['why']})")
        if a.json:
            json.dump({"name": name, "status": status, "fails": fails, "warns": warns, "stats": stats,
                       "restatements_acknowledged": len(res) - len(open_res), "text": text_src},
                      open(a.json, "w", encoding="utf-8"), indent=1)
        return 1 if (fails and a.strict) else 0

    # ---- respellings and accepted hearings
    pj = os.path.join(job, "pronounce.json")
    pdata = json.load(open(pj, encoding="utf-8")) if os.path.exists(pj) else {}
    def pron_for(bi):
        if vertical:
            return {**pdata.get("shorts", {}), **pdata.get("shorts_blocks", {}).get(vertical, {}).get(str(bi), {})}
        return pdata.get("blocks", {}).get(str(bi), {})
    accept = {}
    for k, v in pdata.get("heard_ok", {}).items():
        accept.setdefault(letters(k), set()).update(letters(x) for x in v)
    for spec in a.accept or []:
        k, _, v = spec.partition("=")
        accept.setdefault(letters(k), set()).update(letters(x) for x in v.split(","))

    toks = build_script(blocks, pron_for)
    sel = None
    if a.blocks:
        sel = {int(x) for x in re.split(r"[,\s]+", a.blocks) if x}
    clip_spans = [(g["t"] - 0.2, g["t"] + g["dur"] + 0.2) for b in (tl or {}).get("blocks", []) for g in b.get("gaps", []) if "t" in g]

    # ---- words + audio (the pair must come from the same narration)
    words_src = audio_src = None
    if a.words:
        words_src, audio_src = a.words, a.audio
    else:
        narr_wav = os.path.join(job, "out", f"shots-{name}", "narration.wav")
        if vertical:
            sw = os.path.join(job, "out", f"shots-{name}", "words.json")
            if os.path.exists(sw) and mtime(sw) >= mtime(narr_wav) - 1:
                words_src, audio_src = sw, narr_wav
        else:
            pw, pv = os.path.join(job, "work", "pro", "words.json"), os.path.join(job, "work", "pro", "voice.wav")
            if os.path.exists(pw) and os.path.exists(pv) and mtime(pw) >= mtime(tl_path) and mtime(pv) >= mtime(tl_path):
                words_src, audio_src = pw, pv
        if not words_src:
            audio_src = a.audio or (narr_wav if os.path.exists(narr_wav) else os.path.join(job, "out", f"{name}-nomusic.mp4"))
            if not os.path.exists(audio_src):
                sys.exit(f"voice-qc: no narration audio found ({narr_wav}); build the voice first")
    if not audio_src and a.audio:
        audio_src = a.audio
    print(f"voice-qc {os.path.basename(job)} / {name}: text {text_src}, audio {audio_src}", flush=True)
    au = None
    if audio_src and os.path.exists(audio_src):
        x, sr = read_audio(audio_src)
        au = Audio(x, sr)
    if words_src:
        heard_all = [w for w in json.load(open(words_src, encoding="utf-8")).get("words", []) if w.get("type", "word") == "word"]
    else:
        if au is None:
            sys.exit("voice-qc: need audio to transcribe")
        if sel and tl:
            spans = [(max(0, blocks[i]["start"] - 0.3), blocks[i]["start"] + blocks[i]["dur"] + 0.3) for i in sorted(sel)]
            heard_all = [w for part in crops_transcribe(au.x, au.sr, spans, work, a.model, a.device, f"{name}-blocks") for w in part]
            words_src = f"Whisper {a.model} on blocks {sorted(sel)}"
        else:
            key = hashlib.sha1(f"{audio_src}|{mtime(audio_src)}|{os.path.getsize(audio_src)}|{a.model}".encode()).hexdigest()[:10]
            wj = os.path.join(work, f"words-{name}-{key}.json")
            if not os.path.exists(wj):
                tmpwav = os.path.join(work, f"voice-{name}.wav")
                write_wav(tmpwav, au.x, au.sr)
                transcribe(tmpwav, wj, a.model, a.device)
            heard_all = [w for w in json.load(open(wj, encoding="utf-8")).get("words", []) if w.get("type", "word") == "word"]
            words_src = wj
    for w in heard_all:
        w["text"] = w["text"].strip()
    # Eagle 19 Nov 2026: Whisper writes "4,300" as "4" + ",300" (a space before the comma): join them so the digits read as one number
    _j = []
    for w in heard_all:
        if _j and re.match(r"^,\d{3}", w["text"]) and re.match(r"^\$?\d[\d,]*$", _j[-1]["text"]):
            _j[-1] = {**_j[-1], "text": _j[-1]["text"] + w["text"], "end": w["end"]}
        else:
            _j.append(w)
    heard_all = _j
    for w in heard_all:
        alts = token_alts(w["text"])
        w["canon"], w["alts"] = alts[0], alts
    heard_all = [w for w in heard_all if w["canon"]]

    # ---- which script words / heard words take part
    if sel is not None:
        idx = [i for i, t in enumerate(toks) if t["b"] in sel]
        if tl:
            spans = [(blocks[i]["start"] - 0.3, blocks[i]["start"] + blocks[i]["dur"] + 0.3) for i in sel]
            heard = [w for w in heard_all if any(s0 <= w["start"] <= s1 for s0, s1 in spans)]
        else:
            heard = heard_all
    else:
        idx = list(range(len(toks)))
        heard = heard_all
    S = [toks[i] for i in idx]

    # ---- align script to what Whisper heard
    for t in S:
        t.update(start=None, endt=None, sx=False, ex=False)
    items = []
    def add(kind, sev, t, b, words, detail, **kw):
        items.append({"type": kind, "severity": sev, "t": round(float(t), 2) if t is not None else None, "block": b,
                      "words": words, "detail": detail, **kw})
    def ok_pair(s, h):
        if set(s["alts"]) & set(h["alts"]):
            return True
        bare = lambda c: c[:-1] if c.endswith("s") and len(c) > 3 else c  # possessive: Lorincz's / Lorenz'
        okset = accept.get(s["canon"], set()) | accept.get(bare(s["canon"]), set())
        if s["say"]:
            okset = okset | set(token_alts(s["say"])) | accept.get(letters(s["say"]), set())
        return bool({bare(x) for x in h["alts"]} & {bare(x) for x in okset} | set(h["alts"]) & okset)
    sm = difflib.SequenceMatcher(None, [t["canon"] for t in S], [h["canon"] for h in heard], autojunk=False)
    ops = sm.get_opcodes()
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            for k in range(i2 - i1):
                S[i1 + k].update(start=heard[j1 + k]["start"], endt=heard[j1 + k]["end"], sx=True, ex=True)
            continue
        ss, hh = S[i1:i2], heard[j1:j2]
        if tag == "replace":
            sv = phrase_variants([t["w"] if not t["say"] else t["w"] for t in ss])
            if ss and any(t["say"] for t in ss):
                sv |= phrase_variants([t["say"] or t["w"] for t in ss])
            hv = phrase_variants([h["text"] for h in hh])
            if sv & hv or (len(ss) == len(hh) and all(ok_pair(s, h) for s, h in zip(ss, hh))):
                t0, t1 = hh[0]["start"], hh[-1]["end"]
                tot = sum(len(t["canon"]) + 1 for t in ss) or 1
                c = t0
                for k, t in enumerate(ss):
                    d = (t1 - t0) * (len(t["canon"]) + 1) / tot
                    t.update(start=c, endt=c + d, sx=(k == 0), ex=(k == len(ss) - 1)); c += d
                continue
            if len(ss) == len(hh):
                pairs = [(s, h) for s, h in zip(ss, hh)]
                for s, h in pairs:
                    if ok_pair(s, h):
                        s.update(start=h["start"], endt=h["end"], sx=True, ex=True)
                        continue
                    s.update(start=h["start"], endt=h["end"], sx=False, ex=False)
                    plural = s["canon"].rstrip("s") == h["canon"].rstrip("s") or \
                        any(s["canon"] == h["canon"] + e or h["canon"] == s["canon"] + e for e in ("d", "ed"))  # "talked their" heard "talk their"
                    same_sound = sound_key(s["canon"]) == sound_key(h["canon"]) or \
                        (s["say"] and sound_key(letters(s["say"])) == sound_key(h["canon"]))
                    sev = "check" if (s["stop"] and not s["name"]) or plural or same_sound else "fail"
                    if s["name"] and name_has_pattern(s["w"]):
                        # Ty/Ace 16 Nov 2026: Whisper hears "Lorincz" as "Lawrence". For a name that has a phoneme pattern the verdict is the
                        # phonemes against Ty's pick (name-gate / name-phones.py), never Whisper's spelling: no re-voice, no listen-list row.
                        DEFERRED_NAMES.append({"block": s["b"], "word": s["w"], "heard": h["text"], "t": round(float(h["start"]), 2)})
                        continue
                    add("misread", sev, h["start"], s["b"], f"script \"{s['w']}\" / heard \"{h['text']}\"",
                        ("word ending only (-s/-ed; usually Whisper)" if plural else "spelling only, sounds the same" if same_sound else
                         ("name" if s["name"] else "word")) +
                        (f"; the voice reads it as \"{s['say']}\"" if s["say"] else ""), si=S.index(s),
                        sw=s["w"], hw=h["canon"], said_as=s["say"])
            else:
                content = [t for t in ss if not t["stop"] or t["name"]]
                bad_content = [t for t in content if not any(ok_pair(t, h) for h in hh)]
                sev = "fail" if bad_content else "check"
                add("misread", sev, hh[0]["start"] if hh else None, ss[0]["b"],
                    f"script \"{' '.join(t['w'] for t in ss)}\" / heard \"{' '.join(h['text'] for h in hh)}\"",
                    "words changed", si=S.index(ss[0]))
        elif tag == "delete":
            near = " ".join(h["text"] for h in heard[max(0, j1 - 4):j1 + 1])
            for t in ss:
                if (t["canon"] in ("dollars", "dollar") and "$" in near) or (t["canon"] == "percent" and "%" in near):
                    continue  # Whisper wrote "$500 million" for "five hundred million dollars"
                prev_t = S[i1 - 1]["endt"] if i1 > 0 and S[i1 - 1].get("endt") else None
                sev = "check" if t["stop"] and not t["name"] else "fail"
                add("dropped", sev, prev_t, t["b"], f"\"{t['w']}\" not heard", "dropped word" if sev == "fail" else "small word not heard (often Whisper)",
                    si=S.index(t))
        elif tag == "insert":
            prev_s = S[i1 - 1] if i1 > 0 else None
            next_s = S[i1] if i1 < len(S) else None
            for h in hh:
                b = (prev_s or next_s or {"b": None})["b"]
                if any(c0 <= h["start"] <= c1 for c0, c1 in clip_spans):
                    continue
                if h["canon"] in FILLERS:
                    add("stutter", "fail", h["start"], b, f"\"{h['text']}\"", "hesitation sound", h=h)
                elif (prev_s and h["canon"] in prev_s["alts"]) or (next_s and h["canon"] in next_s["alts"]):
                    add("stutter", "fail", h["start"], b, f"\"{h['text']}\" twice", "repeated word", h=h)
                elif h["canon"] in STOP or len(h["canon"]) <= 2:
                    add("extra", "check", h["start"], b, f"\"{h['text']}\" heard, not in the script", "extra small word (often Whisper)", h=h)
                else:
                    add("extra", "fail", h["start"], b, f"\"{h['text']}\" heard, not in the script", "extra word", h=h)
    # a repeat Whisper hears inside silence is Whisper, not the voice
    if au is not None:
        for it in items:
            h = it.get("h")
            if h and it["severity"] == "fail" and au.quiet_share(h["start"], h["end"]) > 0.6:
                it["severity"], it["detail"] = "check", it["detail"] + " (no voice under it: likely Whisper)"

    # ---- fill unknown times by interpolation inside each block (for locating audio silences)
    for bi in sorted({t["b"] for t in S}):
        ids = [k for k, t in enumerate(S) if t["b"] == bi]
        lo = blocks[bi]["start"] if tl and "start" in blocks[bi] else None
        hi = (blocks[bi]["start"] + blocks[bi]["dur"]) if lo is not None else None
        k = 0
        while k < len(ids):
            if S[ids[k]]["start"] is not None:
                k += 1; continue
            j = k
            while j < len(ids) and S[ids[j]]["start"] is None:
                j += 1
            t0 = S[ids[k - 1]]["endt"] if k > 0 else (lo if lo is not None else (S[ids[j]]["start"] if j < len(ids) else None))
            t1 = S[ids[j]]["start"] if j < len(ids) else (hi if hi is not None else t0)
            if t0 is None or t1 is None:
                k = j; continue
            run = ids[k:j]
            tot = sum(len(S[i]["canon"]) + 1 for i in run) or 1
            c = t0
            for i in run:
                d = max(0.0, t1 - t0) * (len(S[i]["canon"]) + 1) / tot
                S[i].update(start=c, endt=c + d); c += d
            k = j

    # ---- hitches
    hitch_at = {}
    def hitch(k, t, gap, quiet, how, sev="fail"):
        if k in hitch_at:
            return
        a_, b_ = S[k], S[k + 1]
        hitch_at[k] = True
        if sev == "fail" and re.match(r"^[\"“(]", b_["w"]):
            sev, how = "check", how + " before a quote (often fine)"
        zero = au.longest_zero(t - 0.5, t + 0.6) if au is not None else 0.0
        if zero >= 0.12:
            how += f"; {zero:.2f} s of exact digital silence = silence our tools inserted (chatterbox-voice.py sentence-break padding)"
        add("hitch", sev, t, a_["b"], f"\"{a_['w']} | {b_['w']}\"",
            f"{how}: Whisper gap {gap:.2f} s" + (f", measured silence {quiet:.2f} s" if quiet is not None else ""),
            gap=round(gap, 3), quiet=None if quiet is None else round(quiet, 3), inserted_silence=round(zero, 2))
    # (a) Whisper gaps at exact boundaries
    for k in range(len(S) - 1):
        a_, b_ = S[k], S[k + 1]
        if a_["punct"] or a_["b"] != b_["b"] or not (a_["ex"] and b_["sx"]):
            continue
        gap = b_["start"] - a_["endt"]
        if gap < HITCH:
            continue
        quiet = au.longest_quiet((a_["start"] + a_["endt"]) / 2, (b_["start"] + b_["endt"]) / 2) if au else None
        if quiet is None or quiet >= QUIET_CONFIRM:
            hitch(k, a_["endt"], gap, quiet, "pause mid-phrase")
        else:
            hitch(k, a_["endt"], gap, quiet, "Whisper gap but little silence (a dragged sound?)", sev="check")
    # (b) silences measured in the audio that sit at an unpunctuated boundary
    if au is not None:
        bounds = []  # (k, t_end_of_k, t_start_of_k+1)
        for k in range(len(S) - 1):
            if S[k]["start"] is not None and S[k + 1]["start"] is not None:
                bounds.append((k, S[k]["endt"], S[k + 1]["start"]))
        if S:
            t_lo, t_hi = min(t["start"] for t in S if t["start"] is not None), max(t["endt"] for t in S if t["endt"] is not None)
            for r0, r1 in au.runs(HITCH):
                if r1 <= t_lo or r0 >= t_hi or any(c0 <= r0 and r1 <= c1 for c0, c1 in clip_spans):
                    continue
                # which boundary is the silence at? Inside a word's Whisper time: before that word if it starts in
                # the word's first half (Whisper began the word early), else after it. Between words: that gap.
                mid, k = (r0 + r1) / 2, None
                for j, t in enumerate(S):
                    if t["start"] is not None and t["start"] <= mid <= t["endt"]:
                        k = j - 1 if (r0 - t["start"]) / max(0.01, t["endt"] - t["start"]) < 0.5 else j
                        break
                if k is None:
                    k = next((bd[0] for bd in bounds if bd[1] <= mid <= bd[2]), None)
                if k is None or k < 0 or k + 1 >= len(S) or S[k]["punct"] or S[k]["b"] != S[k + 1]["b"]:
                    continue
                # a silence that touches a real punctuation pause is that pause (Whisper's word edges are fuzzy)
                if any(S[p]["punct"] and e_ - 0.05 <= r1 and s_ + 0.05 >= r0 for p, e_, s_ in bounds if abs(p - k) <= 2):
                    continue
                gap = S[k + 1]["start"] - S[k]["endt"]
                hitch(k, r0, gap, r1 - r0, "pause mid-phrase" if gap >= HITCH else "hidden pause (inside a word's Whisper time)")
    # (c) drawn-out words (listen list)
    rates = [(t["endt"] - t["start"]) / (len(t["canon"]) + 2) for t in S if t["sx"] and t["ex"] and not t["punct"] and not t["first"]]
    if rates:
        r = float(np.median(rates))
        for k, t in enumerate(S):
            if not (t["sx"] and t["ex"]) or t["punct"] or t["first"]:
                continue
            d = t["endt"] - t["start"]
            if d >= STRETCH_MIN and d >= STRETCH * r * (len(t["canon"]) + 2) and k not in hitch_at and (k == 0 or k - 1 not in hitch_at):
                add("drawn-out", "check", t["start"], t["b"], f"\"{t['w']}\" lasts {d:.2f} s",
                    f"about {d / (r * (len(t['canon']) + 2)):.1f}x the usual length for a word this size")

    # ---- second hearing of every hard flag (a cut of the spot, transcribed again)
    recheck_note = "off"
    hard = [it for it in items if it["severity"] == "fail" and it["type"] in ("misread", "dropped", "stutter", "extra") and it["t"] is not None]
    if hard and au is not None and not a.no_recheck:
        spans = [(max(0, it["t"] - 1.6), it["t"] + 1.6) for it in hard]
        try:
            res = crops_transcribe(au.x, au.sr, spans, work, a.recheck_model, a.device, f"{name}-recheck")
            recheck_note = f"{len(hard)} spots heard again with Whisper {a.recheck_model}"
        except SystemExit as e:
            res, recheck_note = None, f"failed ({str(e)[:120]})"
        if res is not None:
            for it, ws in zip(hard, res):
                got = letters(" ".join(" ".join([w["text"]]) for w in ws))
                gotv = phrase_variants([w["text"] for w in ws], limit=256) | {got}
                si = it.get("si")
                if it["type"] in ("misread", "dropped") and si is not None:
                    lo, hi = max(0, si - 1), min(len(S), si + 2)
                    if it["type"] == "misread":
                        n_words = max(1, len(it["words"].split("/")[0].split()) - 1)
                        hi = min(len(S), si + n_words + 1)
                    tokens = [(S[q]["say"] if S[q]["say"] else S[q]["w"]) for q in range(lo, hi)]
                    want = phrase_variants(tokens, limit=256) | phrase_variants([S[q]["w"] for q in range(lo, hi)], limit=256)
                    okv = set()
                    for q in range(lo, hi):
                        for acc in accept.get(S[q]["canon"], set()):
                            okv |= phrase_variants([acc if r_ == q else (S[r_]["say"] or S[r_]["w"]) for r_ in range(lo, hi)])
                    if any(wv in g for wv in (want | okv) for g in gotv):
                        it["severity"] = "check"
                        it["detail"] += "; a second Whisper pass on the spot heard the script (likely Whisper, listen once)"
                        if any(S[q]["name"] for q in range(si, hi)):
                            it["detail"] = "NAME, listen first: " + it["detail"]
                    else:
                        heard2 = " ".join(w["text"] for w in ws)
                        it["detail"] += f"; second pass heard: \"{heard2[:90]}\""
                elif it["type"] in ("stutter", "extra"):
                    h = it["h"]
                    twice = h["canon"] + h["canon"]
                    if it["type"] == "stutter" and it["detail"] == "repeated word" and not any(twice in g for g in gotv):
                        it["severity"] = "check"
                        it["detail"] += "; the second pass heard it once (likely Whisper)"
                    elif it["type"] != "stutter" and h["canon"] not in [letters(w["text"]) for w in ws]:
                        it["severity"] = "check"
                        it["detail"] += "; the second pass did not hear it (likely Whisper)"

    # ---- rising endings (listen list)
    endings, rising, rising_share, moves = [], [], None, []
    if au is not None and not a.no_endings:
        for k, t in enumerate(S):
            if not t["end"] or t["endt"] is None:
                continue
            if t["w"].rstrip("\"'\u201d)").endswith("?"):
                continue
            rise = au.ending_rise(t["endt"])
            if rise is None or rise > RISE_MAX:
                continue
            endings.append(rise)
            if rise >= RISE:
                rising.append((rise, k, t))
        # playbook v2 (C4): key lines at +1.5 st, last word vs the rest of the sentence (cadence.py's measure)
        last_s = max((t["s"] for t in toks), default=0)
        by_s = {}
        for k, t in enumerate(S):
            by_s.setdefault(t["s"], []).append(k)
        moves, key_rises = [], set()
        for sn, ks in sorted(by_s.items()):
            ws = [S[k] for k in ks]
            if len(ws) < 3 or any(w["start"] is None or w["endt"] is None for w in ws):
                continue
            tags = {tg for w in ws for tg in (w.get("tags") or [])}
            words = [w["w"] for w in ws]
            why = ("hook" if sn == 0 else "closing" if sn == last_s else "payoff" if "payoff" in tags else
                   "turn" if ("turn" in tags or "chain" in tags or (len(words) < 8 and TURN_START.match(" ".join(words)))) else
                   ("Short" if vertical else None))  # playbook v3 row 20: ANY Short line rising +1.5 st is re-voiced
            mv = au.last_word_move(ws[0]["start"], ws[-1]["start"], ws[-1]["endt"])
            if mv is None or abs(mv) > RISE_MAX:
                continue
            if len(ws) >= 4:
                moves.append(mv)
            if why and mv >= RISE_KEY:
                key_rises.add(ks[-1])
                add("rising-key-line", "fail", ws[-1]["endt"], ws[-1]["b"], f"\"...{' '.join(words[-5:])}\"",
                    f"{why} line ends {mv:+.1f} st on its last word (playbook v3: " +
                    ("every Short line lands falling, the first voice gate" if vertical else "hook, payoff, turn and closing lines land falling")
                    + "; re-voice with a new seed)")
        rising_share = round(sum(1 for m in moves if m >= RISE_KEY) / len(moves), 2) if moves else None
        prof = "short" if vertical else "long"
        if rising_share is not None and len(moves) >= 5 and rising_share > RISE_SHARE_GATE[prof] and not sel:
            add("rising-share", "fail", None, None, f"{round(100 * rising_share)}% of {len(moves)} sentence ends rise +{RISE_KEY} st",
                f"playbook v3 gate: {round(100 * RISE_SHARE_GATE[prof])}% or less on {'Shorts (the FIRST voice gate)' if vertical else 'long videos'}"
                f" (stretch {round(100 * RISE_SHARE_STRETCH[prof])}%). The rising lines are re-voiced first; if the share is still over "
                "after 3 seeds, re-direct the take (falling delivery tags) or put it on Ty's listen list")
        for rise, k, t in sorted(rising, key=lambda r_: -r_[0])[:RISE_LIST]:
            if k in key_rises:
                continue
            add("rising-ending", "check", t["endt"], t["b"], f"\"...{' '.join(x['w'] for x in S[max(0, k - 4):k + 1])}\"",
                f"ends {rise:.1f} semitones above the low point of the last second")

    # ---- pitch drift (Ty, 14 Nov 2026): 4 s windows against the narration median, per block
    drift = None
    drift_up = {}
    join_blamed = set()   # blocks put on the list by a cross-join window (they get a fresh set of tries, see below)
    if au is not None and tl and not a.no_drift and audio_src and os.path.exists(audio_src):
        try:
            import pitch_drift as pd
            f0n = pd.cached_f0(audio_src, work)
            spans = [(b["start"], b["start"] + b["dur"]) for b in tl["blocks"] if "start" in b and "dur" in b]
            ref_name = "pitch-ref" + (f"-{vertical}" if vertical else "") + ".json"
            ref_p = os.path.join(job, "voice", ref_name)
            ref_hz = None
            if sel is not None and os.path.exists(ref_p):  # a partial re-check keeps the reference of the last full run
                ref_hz = float(json.load(open(ref_p, encoding="utf-8"))["median_hz"])
            if ref_hz is None:
                ref_hz = pd.narration_median(f0n, spans)
                if ref_hz and sel is None:
                    os.makedirs(os.path.dirname(ref_p), exist_ok=True)
                    json.dump({"median_hz": round(ref_hz, 2), "name": name}, open(ref_p, "w", encoding="utf-8"), indent=1)
            if ref_hz:
                rows = pd.window_table(f0n, tl["blocks"], ref_hz, only=sel)
                drift = {"ref_hz": round(ref_hz, 1), "window_s": pd.WIN, "gate_revoice_st": pd.UP_REVOICE, "gate_fail_st": pd.UP_FAIL,
                         "rows": rows}
                for r_ in rows:
                    if r_["up"] is not None and r_["up"] >= pd.UP_REVOICE:
                        drift_up[r_["block"]] = r_["up"]
                        add("pitch-drift", "fail", r_["up_t"], r_["block"],
                            f"window {fmt(r_['up_t'])}-{fmt(r_['up_t'] + pd.WIN)} sits {r_['up']:+.1f} st",
                            f"the voice climbs {r_['up']:+.1f} st over the narration median ({ref_hz:.0f} Hz); gate +{pd.UP_REVOICE} st "
                            f"(hard FAIL at +{pd.UP_FAIL} st after 3 tries). faceless.py swaps in a calmer cached take first, else a new seed")
                    if r_["down"] is not None and r_["down"] <= -pd.UP_REVOICE:
                        add("pitch-drop", "check", r_["down_t"], r_["block"], f"window {fmt(r_['down_t'])} sits {r_['down']:+.1f} st",
                            f"the voice drops {r_['down']:+.1f} st under the narration median (listed, never a re-voice)")
                # cross-join windows (Ty 14 Nov 2026, Marshal 15 Nov): 4 s windows that straddle a block join, measured on the
                # assembled narration; the block whose side of the window sits higher goes on the re-voice list (same +2.0 / +2.5 rules).
                # A join with official tape between its blocks is skipped (the narrator never runs on across the tape).
                joins = pd.join_table(f0n, tl["blocks"], ref_hz, only=sel, tape_after=pd.tape_joins(tl))
                drift["joins"] = joins
                drift["gate_joins_st"] = pd.UP_REVOICE
                for j_ in joins:
                    if j_["up"] is not None and j_["up"] >= pd.UP_REVOICE and j_["blame"] is not None:
                        bl_ = j_["blame"]
                        join_blamed.add(bl_)
                        drift_up[bl_] = max(drift_up.get(bl_, 0.0), j_["up"])
                        sd = lambda v_: "-" if v_ is None else f"{v_:+.1f}"
                        add("pitch-drift", "fail", j_["up_t"], bl_,
                            f"window {fmt(j_['up_t'])}-{fmt(j_['up_t'] + pd.WIN)} across the join of blocks {j_['a']}/{j_['b']} sits {j_['up']:+.1f} st",
                            f"a high ending meets a high start: block {j_['a']} side {sd(j_['a_st'])} st, block {j_['b']} side {sd(j_['b_st'])} st; "
                            f"block {bl_} sits higher, so it is re-voiced (gate +{pd.UP_REVOICE} st, hard FAIL at +{pd.UP_FAIL} st after 3 tries)")
        except Exception as e:  # never let the drift measure break the other gates
            print(f"  pitch drift: not measured ({type(e).__name__}: {e})")

    # ---- artifact scan (Ty, 15 Nov 2026: "robot voice", about 4 s at 14:42 and 17:03): 1 s windows of the narration's texture
    # (harmonics-to-noise, cepstral peak prominence, 2-8 kHz harmonicity) against the narration's own robust median
    # (studio/tools/pitch_drift.py, "artifact scan"). A run of 3+ windows at raw >= 1.2 (2 s) is clearly beyond the norm:
    # re-voice. Weaker runs, and every span deliver.py time-stretched, go on Ty's listen list (a read, never a fail).
    art = None
    art_fail = {}
    if au is not None and tl and not a.no_artifacts and audio_src and os.path.exists(audio_src):
        try:
            import pitch_drift as pd
            feat_t = pd.tex_cached(audio_src, work)
            wins_t = pd.tex_windows(feat_t)
            own_ref = pd.tex_reference(wins_t)
            own_p = pd.ref_tex_path(job, vertical)
            long_p = pd.ref_tex_path(job)
            ref_t, ref_from = own_ref, "this narration"
            if vertical and os.path.exists(long_p):   # a Short is too short for a stable median: use the long narration's (same voice)
                ref_t, ref_from = json.load(open(long_p, encoding="utf-8")), "the job's long narration (voice/artifact-ref.json)"
            elif sel is not None and os.path.exists(own_p):  # a partial re-check keeps the reference of the last full run
                ref_t, ref_from = json.load(open(own_p, encoding="utf-8")), "the last full run (voice/" + os.path.basename(own_p) + ")"
            elif own_ref and sel is None and not vertical:
                own_ref["blocks"] = pd.tex_block_reference(pd.tex_blocks(pd.tex_scores(list(map(dict, wins_t)), own_ref), tl["blocks"]))
                os.makedirs(os.path.dirname(own_p), exist_ok=True)
                json.dump(own_ref, open(own_p, "w", encoding="utf-8"), indent=1)
            if ref_t:
                pd.tex_scores(wins_t, ref_t)
                rows_t = pd.tex_blocks(wins_t, tl["blocks"], only=sel)
                bref_t = ref_t.get("blocks") or pd.tex_block_reference(pd.tex_blocks(wins_t, tl["blocks"]))
                words_in = lambda t0, t1: " ".join(t_["w"] for t_ in S if t_.get("start") is not None and t0 - 0.05 <= t_["start"] <= t1)
                flagged = []
                for r_ in rows_t:
                    for run in r_["fail_runs"]:
                        art_fail[r_["block"]] = max(art_fail.get(r_["block"], 0.0), run["peak"])
                        add("voice-texture", "fail", run["peak_t"], r_["block"], f"\"{words_in(run['t0'], run['t1'])}\"",
                            f"{run['t0']:.1f}-{run['t1']:.1f} s: the voice loses its harmonic texture for {run['t1'] - run['t0']:.1f} s "
                            f"(rough / doubled / metallic read; score {run['peak']:+.1f} robust z over the narration median, gate +{pd.TEX_FAIL_Z} "
                            f"for {pd.TEX_FAIL_RUN * pd.TEX_STEP + 0.5:.1f} s with a peak of +{pd.TEX_FAIL_PEAK} or more). Re-voice; faceless.py swaps in a cleaner cached take first")
                        flagged.append({"block": r_["block"], "t0": run["t0"], "t1": run["t1"], "peak": run["peak"], "level": "fail"})
                # a whole block that sits far under the other blocks (median hnr 3+ MAD and cpp 2+ MAD lower): the take itself is rough
                for r_ in rows_t:
                    zh, zc = pd.tex_block_z(r_["hnr"], r_["cpp"], bref_t)
                    r_["z_hnr"], r_["z_cpp"] = (None if zh is None else round(zh, 1)), (None if zc is None else round(zc, 1))
                    if zh is not None and zh <= pd.TEX_BLOCK_Z_HNR and zc <= pd.TEX_BLOCK_Z_CPP and r_["block"] not in art_fail:
                        art_fail[r_["block"]] = max(art_fail.get(r_["block"], 0.0), -zh)
                        add("voice-texture", "fail", r_["start"], r_["block"], "(the whole block)",
                            f"the block's median harmonics-to-noise is {r_['hnr']} dB and cepstral peak {r_['cpp']} dB, {-zh:.1f} and {-zc:.1f} robust z under the "
                            f"other blocks' (gate {-pd.TEX_BLOCK_Z_HNR:g} and {-pd.TEX_BLOCK_Z_CPP:g}): the whole take reads rough / metallic. Re-voice; "
                            f"faceless.py swaps in a cleaner cached take first")
                        flagged.append({"block": r_["block"], "t0": r_["start"], "t1": r_["start"], "peak": round(-zh, 2), "level": "fail"})
                # listen list: weaker runs, merged across the two scores, never over a fail run, worst first (at most TEX_LIST_MAX)
                cand = []
                for r_ in rows_t:
                    for run in sorted(r_["listen_runs"], key=lambda q: -q["peak"]):
                        if any(not (run["t1"] <= f_["t0"] or run["t0"] >= f_["t1"]) for f_ in flagged if f_["block"] == r_["block"]):
                            continue
                        if any(c_["block"] == r_["block"] and not (run["t1"] <= c_["t0"] or run["t0"] >= c_["t1"]) for c_ in cand):
                            continue
                        cand.append({"block": r_["block"], "t0": run["t0"], "t1": run["t1"], "peak": run["peak"], "score": run["score"], "level": "listen"})
                cand.sort(key=lambda c_: -c_["peak"])
                for c_ in cand[:pd.TEX_LIST_MAX]:
                    add("voice-texture", "check", c_["t0"], c_["block"], f"\"{words_in(c_['t0'], c_['t1'])}\"",
                        f"{c_['t0']:.1f}-{c_['t1']:.1f} s: texture {c_['peak']:+.1f} z under the narration's norm ({'after allowing for pitch' if c_['score'] == 'res' else 'raw'}); "
                        f"under the re-voice gate (+{pd.TEX_FAIL_Z}); one listen")
                    flagged.append({**c_})
                proc = [p_ for p_ in pd.tex_processed(job, name, tl["blocks"], work) if sel is None or p_["block"] in sel]
                for p_ in proc:
                    pre, post = p_.get("pre"), p_.get("post")
                    cmp_ = ""
                    if pre and post:
                        cmp_ = (f"; texture before / after the processing: harmonicity 2-8 kHz {pre['hhf']:.3f} -> {post['hhf']:.3f}, "
                                f"cepstral peak {pre['cpp']:.1f} -> {post['cpp']:.1f} dB, harmonics-to-noise {pre['hnr']:.1f} -> {post['hnr']:.1f} dB")
                    add("processed-span", "check", p_["narr_t"], p_["block"], f"\"{p_['words']}\"",
                        f"deliver.py {p_['op']} {p_.get('speed')}x (rubberband) on this span{cmp_}. The only processing that rewrites the voice's texture; "
                        f"Ty heard 'robot voice' on exactly such a span (14:42, 15 Nov 2026). One listen")
                art = {"window_s": pd.TEX_WIN, "step_s": pd.TEX_STEP, "reference": ref_from, "ref": ref_t, "windows": len(wins_t),
                       "gate_fail": {"raw_z": pd.TEX_FAIL_Z, "windows": pd.TEX_FAIL_RUN, "peak": pd.TEX_FAIL_PEAK, "block_z_hnr": pd.TEX_BLOCK_Z_HNR, "block_z_cpp": pd.TEX_BLOCK_Z_CPP}, "gate_listen": {"z": pd.TEX_LISTEN_Z, "windows": pd.TEX_LISTEN_RUN,
                                                                                                         "max_listed": pd.TEX_LIST_MAX},
                       "rows": [{k_: v_ for k_, v_ in r_.items() if k_ not in ("fail_runs", "listen_runs")} for r_ in rows_t],
                       "flagged": flagged[:40], "processed": proc}
        except Exception as e:  # never let the texture scan break the other gates
            print(f"  artifact scan: not measured ({type(e).__name__}: {e})")

    # ---- stray hiss (Ty, 17 Nov 2026, "extra tsss after parachutes ... have that not happen again"): the gap after every sentence end, 10 ms sound map.
    # A hiss run of 60 ms+ that is not the next word's onset FAILS the take; the stretch is replaced by the take's own room tone (stray_hiss.py, the
    # same operation as edit.py voice-fix --mode roomtone) in the narration wav and the take, and the gap is re-scanned. Whatever is left is a fail item.
    hiss = None
    if tl and not a.no_hiss and (words_src or heard_all):
        try:
            import stray_hiss as SH
            narr_w = os.path.join(job, "out", f"shots-{name}", "narration.wav")
            h_src = narr_w if (os.path.exists(narr_w) and (not os.path.exists(tl_path) or mtime(narr_w) >= mtime(tl_path) - 1)) else audio_src      # a narration.wav older than the timeline is a stale build: scan the audio the words came from, patch nothing
            if h_src and os.path.exists(h_src):
                in_sel = lambda t_: (sel is None) or any(blocks[i_]["start"] - 0.1 <= t_ <= blocks[i_]["start"] + blocks[i_]["dur"] + 0.4 for i_ in sel)
                blk_of = lambda t_: next((i_ for i_, b_ in enumerate(blocks) if b_["start"] - 0.05 <= t_ <= b_["start"] + b_["dur"] + 0.5), None)
                x48 = SH.read_mono(h_src)
                found = [h_ for h_ in SH.scan(x48, heard_all) if in_sel(h_["t0"])]
                fixed = []
                if any(h_["level"] == "fail" for h_ in found) and not a.no_hiss_fix and h_src == narr_w:
                    todo = [h_ for h_ in found if h_["level"] == "fail"]
                    try:
                        fixed = SH.fix_narration(job, narr_w, blocks, todo, heard_all, vertical=vertical)
                        x48 = SH.read_mono(h_src)
                        found = [h_ for h_ in SH.scan(x48, heard_all) if in_sel(h_["t0"])]
                    except Exception as e:
                        print(f"  stray hiss: auto room-tone fix failed ({type(e).__name__}: {e})")
                for h_ in found:
                    b_ = blk_of(h_["t0"])
                    add("stray-hiss", "fail" if h_["level"] == "fail" else "check", h_["t0"], b_, f"\"{h_['after']}\" ... \"{h_['before']}\"",
                        f"{h_['t0']:.2f}-{h_['t1']:.2f} s: {h_['kind']} in the gap after the sentence ({h_['hiss_s']} s of hiss, {h_['mumble_s']} s of low mumble) that is not the next word's onset. "
                        f"Replace with room tone: edit.py voice-fix --mode roomtone --from {h_['t0']:.2f} --to {h_['t1']:.2f}" + ("; auto-fix did not clear it" if fixed else ""))
                hiss = {"source": os.path.basename(h_src), "found_before_fix": len(fixed) + sum(1 for h_ in found if h_["level"] == "fail"), "auto_fixed": [{"t0": a_, "t1": b2_} for a_, b2_ in fixed],
                        "remaining": [{k_: v_ for k_, v_ in h_.items()} for h_ in found], "rule": "hiss run >= 60 ms after a sentence end, not the next word's onset"}
                if fixed:
                    print(f"  stray hiss: {len(fixed)} span(s) replaced with room tone ({', '.join(f'{a_:.2f}-{b2_:.2f}' for a_, b2_ in fixed)}); re-scan: {sum(1 for h_ in found if h_['level'] == 'fail')} left")
                else:
                    print(f"  stray hiss: {sum(1 for h_ in found if h_['level'] == 'fail')} fail, {sum(1 for h_ in found if h_['level'] != 'fail')} listen")
        except Exception as e:      # never let the hiss scan break the other gates
            print(f"  stray hiss: not measured ({type(e).__name__}: {e})")

    # ---- text: back-to-back restatements (Quinn)
    restate = restatements(blocks, sel)

    # ---- carry forward a take Ty approved (Eagle, 20 Nov 2026; Marshal round 2: Green Vault short-2-tight block 4 is Ty's approved closing take, re-flagged only because Whisper split its words differently)
    # a spoken number Whisper writes as digits ("four thousand three hundred" heard "4,300"): accepted when pronounce.json heard_ok lists those digits for it (Eagle 20 Nov 2026)
    _ones = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
    _tens = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
    def _num(ws):
        tot, cur = 0, 0
        for w in ws:
            if w in _ones: cur += _ones[w]
            elif w in _tens: cur += _tens[w]
            elif w == "hundred": cur = max(cur, 1) * 100
            elif w == "thousand": tot += max(cur, 1) * 1000; cur = 0
            else: return None
        return tot + cur
    _okdig = {letters(x) for v in pdata.get("heard_ok", {}).values() for x in v}
    for it in items:
        mm = re.match(r'script "([a-z\- ]+)" / heard "([0-9,.]+)', it.get("words") or "") if it["type"] == "misread" else None
        if mm and it["severity"] == "fail":
            n_ = _num(mm.group(1).replace("-", " ").split())
            if n_ is not None and str(n_) == mm.group(2).replace(",", "").strip(".") and letters(mm.group(2)) in _okdig:
                it["severity"] = "approved"
                it["detail"] += " | number heard as digits, accepted by pronounce.json heard_ok"
    carried = carry_forward_approved(job, au, blocks, items, name)
    # ---- results
    for it in items:
        it.pop("h", None); it.pop("si", None)
    items.sort(key=lambda it: (it["t"] if it["t"] is not None else 1e9))
    fails = [it for it in items if it["severity"] == "fail"]
    counts = {k: sum(1 for it in fails if it["type"] in ks) for k, ks in
              (("hitches", ("hitch",)), ("misreads", ("misread", "dropped", "extra")), ("stutters", ("stutter",)),
               ("rising", ("rising-key-line",)), ("rising_share", ("rising-share",)), ("pitch_drift", ("pitch-drift",)),
               ("texture", ("voice-texture",)), ("stray_hiss", ("stray-hiss",)))}
    revoice_blocks = sorted({it["block"] for it in fails if it["block"] is not None})
    attempts = {}
    rvp = os.path.join(job, "voice", "revoice.json")
    if os.path.exists(rvp):
        for ent in json.load(open(rvp, encoding="utf-8")).values():
            for wh in ent.get("where", []):
                lab, _, bnum = wh.rpartition("#")
                if lab == name and bnum.isdigit():
                    attempts[int(bnum)] = max(attempts.get(int(bnum), 0), int(ent.get("attempts", ent.get("n", 0))))
    # A block first blamed by a cross-join window (15 Nov 2026) starts a fresh count of tries for the pitch gate: its earlier
    # re-voices were spent on hitches and misreads, long before this gate looked across the join. The base is kept in
    # work/voice-qc/join-budget-<name>.json (written when it is first blamed); tries = attempts now - attempts then.
    raw_attempts = dict(attempts)  # Ace 16 Nov 2026: real paid re-voices per block, before the join budget (voice credit cap)
    if join_blamed:
        jbp = os.path.join(work, f"join-budget-{name}.json")
        try:
            jb = json.load(open(jbp, encoding="utf-8")) if os.path.exists(jbp) else {}
        except Exception:
            jb = {}
        changed = False
        for b in join_blamed:
            if str(b) not in jb:
                jb[str(b)] = attempts.get(b, 0)
                changed = True
        if changed:
            os.makedirs(work, exist_ok=True)
            json.dump(jb, open(jbp, "w", encoding="utf-8"), indent=1)
        for b in join_blamed:
            attempts[b] = max(0, attempts.get(b, 0) - int(jb.get(str(b), 0)))
    to_ty = [b for b in revoice_blocks if attempts.get(b, 0) >= 3]
    # Voice credit cap (desk/notes.md 16 Nov 2026: "at most 3 takes per block"; pitch +2.0 to +2.5 st after 3 takes goes to Ty's
    # listen list; only a hard fail, +2.5 st, a misread or a hitch, earns up to 2 more). Takes = the first take + paid re-voices
    # (raw_attempts, never reset by the join budget above, which let D.B. Cooper block 26 reach 7 takes on 16 Nov).
    _hard_types = {"hitch", "misread", "dropped", "extra", "stutter", "rising-key-line", "voice-texture"}
    for b in revoice_blocks:
        if b in to_ty:
            continue
        raw = raw_attempts.get(b, 0)
        hard = any(it["block"] == b and it["type"] in _hard_types for it in fails) or drift_up.get(b, 0) >= 2.5
        if raw >= 4 or (not hard and raw >= 2):
            to_ty.append(b)
    revoice_blocks = [b for b in revoice_blocks if b not in to_ty]
    # pitch drift of +2.5 st or more that survived the tries is a hard FAIL, never a listen-list item (Ty, 14 Nov 2026)
    drift_hard = [b for b in to_ty if drift_up.get(b, 0) >= 2.5]
    to_ty = [b for b in to_ty if b not in drift_hard]
    # the same word misheard the same way in 3+ places is how the voice pronounces it: a new seed won't fix that,
    # a respelling in pronounce.json will (and changing the text re-voices those blocks by itself)
    from collections import defaultdict
    groups = defaultdict(list)
    for it in fails:
        if it["type"] == "misread" and it.get("sw"):
            groups[(letters(it["sw"]).removesuffix("s"), it["hw"].removesuffix("s"), it.get("said_as") or "")].append(it)
    pronunciation = []
    for (sw, hw, said), its in groups.items():
        if len(its) >= 3:
            bl = sorted({it["block"] for it in its})
            pronunciation.append({"word": its[0]["sw"].strip("\"',.;:!?"), "heard_as": hw, "voice_read": said or None,
                                  "count": len(its), "blocks": bl})
            for it in its:
                it["detail"] += "; same mishearing elsewhere: respell it (pronounce.json), a new seed won't fix it"
    respell_only = set()
    for p in pronunciation:
        respell_only |= set(p["blocks"])
    for b in list(revoice_blocks):
        others = [it for it in fails if it["block"] == b and not any(it in groups[k] for k in groups if len(groups[k]) >= 3)]
        if b in respell_only and not others:
            revoice_blocks.remove(b)  # fixed by the respelling, which re-voices the block anyway
    for it in items:
        for k in ("sw", "hw", "said_as"):
            it.pop(k, None)
    words_total = len(S)
    result = {
        "job": os.path.basename(job), "name": name, "vertical": bool(vertical), "checked": datetime.datetime.now().isoformat(timespec="seconds"),
        "text": text_src, "words_source": words_src, "audio": audio_src, "blocks_checked": sorted(sel) if sel else "all",
        "deferred_names": list(DEFERRED_NAMES),
        "script_words": words_total, "heard_words": len(heard), "recheck": recheck_note,
        "status": "FAIL" if fails else "PASS", "open": counts,
        "open_hitches": counts["hitches"], "revoice_blocks": revoice_blocks, "listen_list_blocks_for_ty": to_ty,
        "revoice_attempts": {str(k): v for k, v in sorted(attempts.items())}, "carried_forward_approved": carried, "pronunciation": pronunciation,
        "endings_measured": len(endings), "endings_median_rise": round(float(np.median(endings)), 2) if endings else None,
        "rising_share": rising_share, "rising_share_target": RISE_SHARE_GATE["short" if vertical else "long"],
        "rising_share_gate": RISE_SHARE_GATE["short" if vertical else "long"],
        "rising_share_stretch": RISE_SHARE_STRETCH["short" if vertical else "long"], "playbook": "v3",
        "sentence_ends_measured": len(moves),
        "pitch_drift": drift, "drift_hard_blocks": drift_hard, "artifact_scan": art, "stray_hiss": hiss,
        "drift_blocks": sorted(drift_up),
        "items": items, "restatements": restate,
        "cannot_check": "Whisper is a proxy for an ear: it can miss a hitch that is only a dragged vowel, mishear a "
                        "correct name, and it says nothing about tone. Listen to every flagged spot and the first 60 s.",
    }
    base = "voice-qc" + (f"-{vertical}" if vertical else "")
    os.makedirs(out_dir, exist_ok=True)
    json.dump(result, open(os.path.join(out_dir, base + ".json"), "w", encoding="utf-8"), indent=1)
    open(os.path.join(out_dir, base + ".md"), "w", encoding="utf-8").write(markdown(result, narrator))
    # console
    print(f"  {words_total} script words, {len(heard)} heard; recheck: {recheck_note}")
    print(f"  {result['status']}: {counts['hitches']} hitches, {counts['misreads']} misreads/drops, {counts['stutters']} stutters, "
          f"{counts['rising']} rising key lines open; {len(items) - len(fails)} to listen to; {len(restate)} possible restatements (Quinn)")
    if rising_share is not None:
        g = RISE_SHARE_GATE["short" if vertical else "long"]
        print(f"  rising sentence ends: {round(100 * rising_share)}% of {len(moves)} (playbook v3 gate {round(100 * g)}% or less"
              + (", the FIRST voice gate on Shorts)" if vertical else ")"))
    if drift:
        n_dn = sum(1 for r_ in drift["rows"] if r_["down"] is not None and r_["down"] <= -2.0)
        print(f"  pitch drift (4 s windows vs the narration median {drift['ref_hz']} Hz): {len(drift_up)} block(s) up +2.0 st or more "
              f"({sum(1 for j_ in drift.get('joins', []) if j_['up'] is not None and j_['up'] >= 2.0)} cross-join window(s) among them), "
              f"{n_dn} drop(s) -2.0 st or more, {len(drift_hard)} hard FAIL(s) (+2.5 st after the tries)")
    if art:
        n_l = sum(1 for it in items if it["type"] == "voice-texture" and it["severity"] == "check")
        n_p = sum(1 for it in items if it["type"] == "processed-span")
        print(f"  voice texture scan (1 s windows vs {art['reference']}): {len(art_fail)} block(s) with a clearly rough / metallic run "
              f"(re-voice), {n_l} weaker run(s) and {n_p} processed span(s) on Ty's listen list")
    for it in fails:
        print(f"    {fmt(it['t'])}  block {it['block']:>3}  {it['type']:8s} {it['words']}  ({it['detail']})")
    if drift_hard:
        print(f"  PITCH DRIFT hard FAIL (+2.5 st after 3 tries): blocks {', '.join(map(str, drift_hard))}. Re-direct the take or rewrite the line")
    if revoice_blocks:
        cmd = f"python studio/tools/faceless.py {job} --narrator {narrator}" + ("" if vertical else f" --name {name} --voice-only") + \
              (f" --vertical {vertical}" if vertical else "") + f" --revoice {','.join(map(str, revoice_blocks))} --seed-bump"
        print(f"  RE-VOICE blocks: {', '.join(map(str, revoice_blocks))}\n    {cmd}")
    for p in pronunciation:
        print(f"  RESPELL \"{p['word']}\": heard as \"{p['heard_as']}\" {p['count']} times (blocks {', '.join(map(str, p['blocks']))})"
              + (f"; the voice already reads \"{p['voice_read']}\"" if p["voice_read"] else "")
              + ". Add a respelling to pronounce.json for those blocks, or accept it with \"heard_ok\" if it sounds right.")
    if to_ty:
        print(f"  re-voiced 3 times and still flagged, Ty's listen list: blocks {', '.join(map(str, to_ty))}")
    print(f"  -> {os.path.join(out_dir, base + '.md')}")
    return 1 if fails else 0


NUMWORD = re.compile(r"\b(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
                     r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|"
                     r"billion|half|a)[ -]?)+(?:minutes?|hours?|seconds?|days?|weeks?|months?|years?|works?|dollars?|men|people|"
                     r"guards?|shots?|calls?|reports?|times?|percent)\b|\b\d[\d,.:]*\s*\w*", re.I)
BACKREF = re.compile(r"\b(?:in|during|for|over|through|within) (?:that|this|those|these) (?:time|minutes?|hours?|period|stretch|"
                     r"span|window|gap|night|days?)\b|\bthose \w+[ -]?\w* (?:minutes|hours|days)\b|\bin other words\b|"
                     r"\bput simply\b|\bthat is to say\b|\bonce again\b", re.I)
GAP_WORDS = re.compile(r"\b(?:no one knows|nobody knows|(?:doesn't|does not|didn't|did not|can't|cannot) (?:say|show|tell|record)|"
                       r"isn't known|not known|unknown|no record|nothing (?:was|is) (?:recorded|known))\b", re.I)


def restatements(blocks, sel=None):
    """Back-to-back script sentences that say the same thing. Text only; a list for Quinn, never a failure."""
    sents = []
    for bi, b in enumerate(blocks):
        txt = strip_tags(b["text"])
        for s in re.split(r"(?<=[.!?])\s+(?=[\"'\u201c(]?[A-Z])", txt):
            if s.strip():
                sents.append((bi, s.strip()))
    out = []
    numw = set(ONES) | set(TENS) | {"hundred", "thousand", "million", "billion", "half"}
    def content(s):
        return {stem(w) for w in re.findall(r"[A-Za-z']+", s)
                if letters(w) not in STOP and len(letters(w)) > 2 and not set(w.lower().split("-")) <= numw}
    neg = re.compile(r"\b(?:not|never|no|none|nothing|hadn't|hasn't|didn't|doesn't|don't|wasn't|weren't|isn't|aren't|won't|can't|couldn't)\b", re.I)
    def nums(s):
        return {re.sub(r"\s+", " ", m.group(0).lower().replace("-", " ")).strip() for m in NUMWORD.finditer(s)
                if not re.fullmatch(r"(a|half)\s.*", m.group(0).lower())}
    for k in range(len(sents) - 1):
        for d in (1, 2):
            if k + d >= len(sents):
                continue
            (b1, s1), (b2, s2) = sents[k], sents[k + d]
            if abs(b2 - b1) > 1 or (sel and b1 not in sel and b2 not in sel):
                continue
            c1, c2 = content(s1), content(s2)
            shared = c1 & c2
            jacc = len(shared) / max(1, len(c1 | c2))
            contrast = bool(neg.search(s1)) != bool(neg.search(s2))  # "took the tapes" / "hadn't taken the tape": a turn, not a repeat
            why = []
            if len(shared) >= 3 and jacc >= 0.45 and not contrast:
                why.append(f"{len(shared)} shared words ({', '.join(sorted(shared)[:6])})")
            n_shared = {n for n in nums(s1) & nums(s2) if len(n.split()) >= 2}
            if n_shared:
                why.append(f"same number: {', '.join(sorted(n_shared))}")
            if d == 1:
                window = " ".join(x for _, x in sents[max(0, k - 1):k + 1])
                if BACKREF.search(s2) and nums(window):
                    m = BACKREF.search(s2).group(0)
                    why.append(f"\"{m}\" points back at {', '.join(sorted(nums(window)))[:60]}")
                if GAP_WORDS.search(s2) and re.search(r"\b(no|none|nothing|never|no one)\b", window, re.I) and (BACKREF.search(s2) or shared):
                    why.append("says again that nothing is known/recorded")
            if why and (d == 1 or len(why) >= 2 or n_shared):
                out.append({"blocks": sorted({b1, b2}), "first": s1, "second": s2, "why": "; ".join(why), "apart": d})
    return out


# ------------------------------------------------------------------ text gates (--text-only), one-shot pipeline 12 Nov 2026
# Every line here is one of Ty's notes turned into a check (desk/notes.md; desk/one-shot.md has the full table).
SHORT_WORDS = 8        # a "short" sentence has fewer words than this (Ty 12 Nov: "reading one sentence at a time")
SHORT_RUN_FAIL = 3     # this many short sentences in a row fails, cold open included, except ONE "[chain]"-marked climax
                       # chain of up to CHAIN_MAX in a long video (playbook v2, C3; Shorts have no chains)
CHAIN_MAX = 3
AVG_MIN = 12.0         # long narration: average words per sentence below this fails (Ty 12 Nov: "the AI voice stops after each period")
# playbook v3 (13 Nov 2026, desk/notes.md "playbook v3 adopted"; 59 long + 74 Shorts winners, rows 1-4, 14, 17-18, 24)
MEDIAN_BAND = {"long": (12, 17), "short": (12, 16)}   # read outside the band (long 40/59 at 8-17; faceless Shorts 13.3)
MEDIAN_GATE = {"long": 19, "short": 17}               # a median over this FAILS (Quinn fail list 1-2)
MEDIAN_MAX = MEDIAN_GATE["long"]                      # (old name, kept for readers)
SENT_MAX = 40          # fail: no sentence over 40 words (5/59 winners have none over 30; process chains of 20-40 are fine)
SENT_READ = 30         # read: a 31-40-word sentence that isn't a process chain
SHORT_SHARE_BAND = {"long": (0.08, 0.25), "short": (0.0, 0.20)}  # long 8-25% under 8 words; Shorts at most 1 in 5 (read)
SHORT_SHARE = SHORT_SHARE_BAND["long"]
CONNECTOR_BAND = {"long": (0.08, 0.15), "short": None}  # long 8-15% (rho -0.31); Shorts: no share target, a But/So/Then per turn
FIRST5 = (14, 20)      # a narrated Short's first 5 s carry 14-20 words over one or two sentences (42/49)
FIRST5_FAIL = 12       # under this many words in the first 5 s fails
FIRST_LINE = FIRST5
SHORT_PACE, SHORT_GAP = 3.1, 0.32   # how the first-5-s estimate reads a Short (faceless winners: 3.12 w/s, 0.32 s gaps)
SPOKEN_SHORT = {"narrated-short", "list-short", "footage-short"}  # place-short has nothing spoken
# a plug/CTA last line on a Short (6/49 winners, the lowest-view ending group, median 1.5M): fails
PLUG = re.compile(r"\b(?:full story|whole story|full video|full case|rest of the story|part (?:2|two)|on (?:the|our|my) channel|"
                  r"link in (?:the )?(?:bio|description)|subscribe|follow (?:for|us|me|the channel)|like and|hit the|"
                  r"comment (?:below|down)|let (?:me|us) know|tell (?:me|us) in the comments|watch (?:the|our) (?:full|long))\b", re.I)
BANNED = [
    # Ty 12 Nov 2026: "no narration about our own process, ever" (quinn.md "Banned process talk")
    ("process talk", r"\bwe (?:won't|will not|wouldn't|would not) (?:guess|name|speculate|point)"),
    ("process talk", r"\bwe (?:couldn't|could not|can't|cannot|didn't|did not) (?:check|search|find|confirm|verify|open|reach)"),
    ("process talk", r"\bwe (?:found|checked|searched|verified|confirmed|always check|never guess)\b"),
    ("process talk", r"\bwe (?:never|don't|do not) guess\b|\bnothing we could find\b|\bwe know only from\b"),
    ("process talk", r"\bevery (?:report|source|record|document) we (?:found|read|checked|could find)\b"),
    ("process talk", r"\bnor will this (?:film|video)\b|\bthis (?:film|video|channel) (?:leaves|won't|will not|doesn't|does not|didn't|did not)\b"),
    ("process talk", r"\ba theory named on screen\b|\bthe sources are in the description\b|\beverything (?:here|in this video) comes from\b"),
    ("process talk", r"\bour (?:rule|rules|sources|research|policy|checks)\b|\busing the [\w' ]{1,30} own case file\b"),
    # "the record" as a stand-in for the narrator (Ty 12 Nov: "the record doesn't say what the thieves did ... sounds repetitive")
    ("record talk", r"\bthe record (?:says|said|shows|showed|supports|can't|cannot|can not|doesn't|does not|didn't|did not|is silent|goes quiet|tells|is clear|stops|ends)\b"),
    ("record talk", r"\bhere(?:'s| is) what the record\b|\bas far as the record (?:goes|shows)\b|\b(?:on|in|per) the record\b"),
    # Ty 11 Nov 2026: stock narrator callbacks
    ("stock callback", r"\bhold on ?to that\b|\bremember that one\b|\bkeep that in mind\b|\bhere(?:'s| is) the thing\b|\blet that sink in\b"),
    # Ty 12 Nov 2026: "Reports say ... broke museum protocol. The men asked, in uniform, and the door opened. That sounds AI."
    # A hedged opener with no named source, and "In a moment X would..." foreshadowing. Name the source ("the AP says").
    ("hedged opener", r"(?:^|[.!?]\s+)(?:reports|sources|officials|some say|it is said)\b.{0,12}\b(?:say|says|suggest|suggests|claim|claims)\b"),
    ("hedged opener", r"\baccording to (?:reports|sources)\b"),
    ("AI tell", r"\bin a moment\b[^.]{0,20}\b(?:would|will)\b"),
    # Ty 12 Nov 2026: "You say 'It said', like who said? You need to say who said it." Name the speaker every time.
    ("bare attribution", r"(?:^|[.!?]\s+)(?:It|They)(?: also| later)? (?:said|says|told|added|stated|claimed|reported|called)\b"),
    # Ty 12 Nov 2026: "not IT, it should be THEY, they are not an IT" (organizations take they/their).
    ("org as it", r"\b(?:FBI|museum|office|department|court|police|agency|prosecutors?|service|bureau|government|company|"
                  r"sheriff's office|release)\s+(?:also\s+|later\s+)?(?:said|says|told|added|reported|announced)\s+(?:that\s+)?it\s+"
                  r"(?:had|has|have|would|will|knew|knows|believed|believes|didn't|did|does|doesn't|named|identified|could|can|"
                  r"was (?:confident|highly confident|working|looking))\b"),
    ("repeated attribution", r"\b(?:said|says)\b[^.!?]*[.!?]\s+(?:He|She|It|They|And (?:he|she|it|they))(?: also)? (?:said|says)\b"),
    # playbook v2 (13 Nov 2026, Quinn rule 4; viewers' trigger 5 "wordy cliches", 22 AI-suspected videos): stock phrases
    ("cliche (v2)", r"\blittle (?:did|does|do) (?:he|she|they|anyone|we|you) know\b|\btook a dark turn\b|\bsinister secrets?\b|"
                    r"\byou won'?t believe\b|\bwildest story\b|\bstrap in\b|\bbuckle up\b|\blet'?s get into it\b|"
                    r"\bchanged everything\b|\bshocked the (?:whole )?(?:town|state|nation|country|world|community)\b|"
                    r"\ba town forever changed\b|\bhaunting reminder\b|\bsymbol of\b|\bechoes to this day\b|\bharrowing\b|"
                    r"\bfateful\b|\baffectionately known\b"),
    ("hype word (v2)", r"(?-i:\b(?:crazy|insane|BAM)\b)(?! (?:asylum|hospital|ward))"),
    ("hype opener (v2)", r"\bthe (?:single )?most (?:disturbing|shocking|terrifying|horrifying|bizarre|chilling|insane) "
                         r"(?:case|story|crime|mystery|murder|disappearance)\b"),
    # 13 Nov 2026, "sound human, words first" (desk/notes.md; story-study/2026-11-13-human-cadence.md): phrases the
    # AI-voiced channels use 2-3x more than human winners (justice/closure 0.77 vs 0.17 per 1,000 words, quiet town
    # 0.34 vs 0.11, "the truth" 0.39 vs 0.17, "one question remains" 0.14 vs 0). Kept before the last two entries so
    # BANNED[:-2] (the on-screen check) includes them.
    ("AI ending (human study)", r"\bjustice (?:was|is|has been|had been|would be) (?:finally )?served\b|"
                                r"\b(?:pursuit|quest|fight|search) (?:of|for) justice\b|\bfinally got (?:their|her|his) day\b"),
    ("AI cliche (human study)", r"\b(?:quiet|sleepy|peaceful|tight-knit|close-knit) (?:town|community|village|suburb|neighbou?rhood)\b"),
    ("AI cliche (human study)", r"\b(?:learn(?:ed|s)?|uncover(?:ed|s)?|discover(?:ed|s)?) the truth\b|"
                                r"\bthe truth (?:had )?(?:finally )?(?:caught up|came out)\b"),
    ("AI ending (human study)", r"\b(?:one|the) question (?:still )?remains\b|\bleaves? (?:us )?with (?:one|a) question\b"),
    ("AI ending (human study)", r"\b(?:taken|gone) (?:far )?too soon\b|\bforever (?:scarred|altered)\b|"
                                r"\b(?:a )?li(?:fe|ves) (?:tragically )?cut short\b|\bconstant companion\b|\blives on in the hearts\b"),
    # a sibling project carry-over (25 Oct 2026): AI tells
    ("AI tell", r"\bdelve|\belevate|\bgame[- ]changer|\blet(?:'s| us) dive in\b|\bin this video\b|—"),
    ("AI tell", r"(?:^|[.!?]\s+)(?:The|And the|So the) (?:result|answer|truth|catch|twist|kicker|verdict)\?"),
]
# 13 Nov 2026, "sound human, words first": six read checks (warnings) with bands from the human winners' matched windows
# (37 videos; medians: dates 4.7/1,000 words, numbers 18.6, "The" openers 5%, date-led openers 2.0%, speaker tags 0.26,
# everyday words 7.1; AI-voiced channels 8.6 / 25.8 / 9% / 2.1% / 0.19 / 3.1; our old scripts 17 / 41 / 19% / 8.1% /
# 1.6 / 1.1). Rates need enough text, so they run from HUMAN_MIN_WORDS spoken words up (long scripts, not single Shorts).
HUMAN_MIN_WORDS = 300
DATES_PER_K_MAX = 9.0
NUMBERS_PER_K_MAX = 26.0
THE_OPEN_MAX = 0.10
DATE_OPEN_MAX = 0.04
TAGS_PER_K_MAX = 0.6
EVERYDAY_PER_K_MIN = 3.0
_NUMW = (r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
         r"eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion)")
_MONTHS = r"(?:january|february|march|april|june|july|august|september|october|november|december)"
H_NUMBERS = re.compile(rf"\b\d[\d,.:]*\b|\b{_NUMW}\w*(?:(?:[ -]|\s+and\s+){_NUMW}\w*)*\b", re.I)
H_DATES = re.compile(rf"\b{_MONTHS}\b|\bmay(?= \d| the| of| nineteen| twenty| two)|(?<=in )may\b|\b(?:1[89]\d\d|20\d\d)s?\b|"
                     rf"\b(?:nineteen|twenty) {_NUMW}|\btwo thousand(?: and)? (?:one|two|three|four|five|six|seven|eight|nine|ten)\b(?! hundred| thousand)|"
                     r"\bthe (?:\w+-)?(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|\w+teenth|\w+tieth) of\b", re.I)
H_DATE_OPEN = re.compile(rf"^[\"'“(]?(?:(?:so|and|but|now|then),? )?(?:in|on|at|by|during) (?:the )?(?:\w+ ){{0,3}}?"
                         rf"(?:{_MONTHS}|may|\d{{4}}|nineteen|twenty|two thousand|night|morning|evening|afternoon|early hours|summer|"
                         r"winter|spring|fall|autumn)\b", re.I)
H_TAGS = re.compile(r"\b(?:he|she|they) (?:said|says|told|added)\b|\btold (?:police|investigators|detectives|officers|reporters|the court|the jury)\b", re.I)
H_EVERYDAY = re.compile(r"\b(?:really|actually|pretty|just)\b", re.I)


def human_reads(sents):
    """The six 'sound human' read checks over the spoken sentences. Returns (warns, stats)."""
    warns, txt = [], " ".join(s for _, s in sents)
    words = len(re.findall(r"[A-Za-z0-9']+", txt))
    st = {"words": words}
    if words < HUMAN_MIN_WORDS or not sents:
        return warns, st
    k = 1000.0 / words
    dates, nums = len(H_DATES.findall(txt)) * k, len(H_NUMBERS.findall(txt)) * k
    the_open = sum(1 for _, s in sents if re.match(r"[\"'“(]?The\b", s)) / len(sents)
    date_open = sum(1 for _, s in sents if H_DATE_OPEN.match(s)) / len(sents)
    tags, everyday = len(H_TAGS.findall(re.sub(r"\"[^\"]*\"|“[^”]*”", "", txt))) * k, len(H_EVERYDAY.findall(txt)) * k
    st.update({"dates_per_k": round(dates, 1), "numbers_per_k": round(nums, 1), "the_open_share": round(the_open, 3),
               "date_open_share": round(date_open, 3), "speaker_tags_per_k": round(tags, 2), "everyday_per_k": round(everyday, 1)})
    src = "human winners' median"
    if dates > DATES_PER_K_MAX:
        warns.append({"kind": "human: dates", "block": None, "text": f"{dates:.1f} date mentions per 1,000 words",
                      "why": f"over {DATES_PER_K_MAX:g} ({src} 4.7, AI channels 8.6): one anchor date per scene, then 'that night', 'two days later'"})
    if nums > NUMBERS_PER_K_MAX:
        warns.append({"kind": "human: numbers", "block": None, "text": f"{nums:.1f} number mentions per 1,000 words",
                      "why": f"over {NUMBERS_PER_K_MAX:g} ({src} 18.6, AI 25.8): keep the payoff number exact, round or drop the minor ones"})
    if the_open > THE_OPEN_MAX:
        warns.append({"kind": "human: 'The' openers", "block": None, "text": f"{round(100 * the_open)}% of sentences open with 'The'",
                      "why": f"over {round(100 * THE_OPEN_MAX)}% ({src} 5%, AI 9%): start with the person, the action or So/But/And"})
    if date_open > DATE_OPEN_MAX:
        warns.append({"kind": "human: date-led openers", "block": None, "text": f"{round(100 * date_open, 1)}% of sentences open 'In/On + a date or time'",
                      "why": f"over {round(100 * DATE_OPEN_MAX)}% ({src} 2.0%): it reads like a case file and pulls the stress onto 'In'/'On'"})
    if tags > TAGS_PER_K_MAX:
        warns.append({"kind": "human: speaker tags", "block": None, "text": f"{tags:.2f} 'he/she said / told police' per 1,000 words",
                      "why": f"over {TAGS_PER_K_MAX:g} ({src} 0.26): credit each source once per passage, then let the facts and quotes run"})
    if everyday < EVERYDAY_PER_K_MIN:
        warns.append({"kind": "human: everyday words", "block": None, "text": f"{everyday:.1f} really/actually/pretty/just per 1,000 words",
                      "why": f"under {EVERYDAY_PER_K_MIN:g} ({src} 7.1, AI 3.1): talk like a person telling a friend (never as filler)"})
    return warns, st


WE_KNOW = re.compile(r"\b(?:what )?we (?:know|don't know|do not know)\b", re.I)
UNCONTRACTED = re.compile(r"\b(?:did not|does not|do not|is not|was not|were not|are not|could not|would not|should not|has not|have not|"
                          r"had not|will not|cannot|it is|there is|we will|we are|they are|he is|she is|you are|I am|let us)\b")
SENT_SPLIT = re.compile(r"(?<=[.!?])[\"'”’]?\s+(?=[\"'“(]?[A-Z0-9])")


SENT_SPLIT_T = re.compile(r"(?<=[.!?])[\"'\u201d\u2019]?\s+(?=(?:\[[^\[\]()]{1,40}\]\s*)*[\"'\u201c(]?[A-Z0-9])")
PRELABEL = re.compile(r"(?:^|[.!?]\s+)(?:Tragically|Shockingly|Incredibly|Sadly|Horrifyingly|Chillingly|Unbelievably),|"
                      r"\bin a (?:shocking|stunning|bizarre|chilling|tragic) twist\b", re.I)


def sentences_marked(blocks):
    """[(block, sentence, tags)] where tags are the playbook v2 markers ([turn], [payoff], [chain]) in that sentence."""
    out = []
    for bi, b in enumerate(blocks):
        raw = PRON.sub(lambda m: m.group(1), b["text"])
        for s in SENT_SPLIT_T.split(raw):
            tags = sorted({m.group(1).lower() for m in KEY_TAG.finditer(s)})
            clean = re.sub(r"\s{2,}", " ", AUDIO_TAG.sub(" ", s)).strip()
            if clean:
                out.append((bi, clean, tags))
    return out


def sentences_of(blocks):
    return [(bi, s) for bi, s, _ in sentences_marked(blocks)]


def is_turn(sentence, tags=()):
    """A turn line (playbook v2 W3): marked [turn], or opens on But / Then / So / Until / Now / Still / Yet."""
    return "turn" in tags or bool(TURN_START.match(sentence))



def carry_forward_approved(job, au, blocks, items, name):
    """JOB/voice/approved-voice.json {"by": "Ty", "file": "out/pro-short-2.mp4", "narration": "<the approved build's narration.wav>", "timeline": "<its timeline json>"}.
    A block whose audio is the same take as the block with the same text in that approved file (normalised cross-correlation of the two 16 kHz crops, best lag within 0.5 s, 0.98 or more;
    a re-voiced take scores far lower) keeps Ty's approval: its fail items become severity "approved" (listed, never re-voiced, never counted) and the block is returned.
    Never forgives a block whose audio differs: a re-take is a new take and is judged on its own."""
    ap = os.path.join(job, "voice", "approved-voice.json")
    if au is None or not os.path.exists(ap):
        return []
    import subprocess
    from scipy import signal as sg
    import numpy as np
    rec = json.load(open(ap, encoding="utf-8"))
    def rd(path):
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True)
        return np.frombuffer(r.stdout, np.float32)
    cur = rd(os.path.join(job, rec["narration"])) if False else None
    flagged = sorted({it["block"] for it in items if it["severity"] == "fail" and it.get("block") is not None})
    if not flagged:
        return []
    tmp = os.path.join(job, "work", "voice-qc"); os.makedirs(tmp, exist_ok=True)
    curwav = os.path.join(tmp, f"approved-cmp-{name}.wav")
    write_wav(curwav, au.x, au.sr)
    X, A = rd(curwav), rd(os.path.join(job, rec["narration"]))
    atl = json.load(open(os.path.join(job, rec["timeline"]), encoding="utf-8"))["blocks"]
    norm = lambda t: re.sub(r"\W+", " ", t.lower()).strip()
    done = []
    for bi in flagged:
        if bi >= len(blocks) or "start" not in blocks[bi]:
            continue
        ab = next((b for b in atl if norm(b["text"]) == norm(blocks[bi]["text"])), None)
        if ab is None:
            continue
        x = X[int(blocks[bi]["start"] * 16000): int((blocks[bi]["start"] + blocks[bi]["dur"]) * 16000)]
        y = A[int(ab["start"] * 16000): int((ab["start"] + ab["dur"]) * 16000)]
        n = min(len(x), len(y))
        if n < 16000:
            continue
        x0, y0 = x[:n] - x[:n].mean(), y[:n] - y[:n].mean()
        cc = sg.correlate(x0, y0, mode="full", method="fft")
        mid = n - 1
        lo, hi = mid - 8000, mid + 8000
        k = int(np.argmax(cc[lo:hi])) + lo - mid
        xs, ys = (x0[k:], y0) if k >= 0 else (x0, y0[-k:])
        m = min(len(xs), len(ys))
        sc = float((xs[:m] * ys[:m]).sum() / (np.sqrt((xs[:m] ** 2).sum() * (ys[:m] ** 2).sum()) + 1e-12))
        if sc >= 0.98:
            for it in items:
                if it["severity"] == "fail" and it.get("block") == bi:
                    it["severity"] = "approved"
                    it["detail"] = (it.get("detail") or "") + f" | APPROVED BY {rec.get('by', 'Ty')}, carried forward: the same take as block {atl.index(ab)} of {rec['file']} (sound match {sc:.3f}); not re-voiced"
            done.append({"block": bi, "approved_file": rec["file"], "match": round(sc, 3)})
    return done


def text_gates(blocks, vertical=None, cue_texts=None, fmt=None):
    """Sentence-level gates on the text the voice will read. Returns (fails, warns, stats).
    fails stop the one-shot pipeline (oneshot.py) and Quinn fixes them; warns are a list for Quinn's judgment.
    fmt (playbook v3): the clip's or video's format; footage-short is one set-up line (no first-5-s rule), place-short
    has nothing spoken (only the banned list applies to its text)."""
    fails, warns = [], []
    fmt = fmt or ("narrated-short" if vertical else "narrated-long")
    spoken = fmt != "place-short" and not (vertical and fmt == "footage-short")
    marked = sentences_marked(blocks)
    sents = [(bi, s) for bi, s, _ in marked]
    n = [len(s.split()) for _, s in sents]
    # runs of short sentences, across paragraph breaks too (the voice flows across them). Playbook v2 (13 Nov 2026):
    # a pair is fine as fact + turn line (C2); one "[chain]"-marked climax chain of up to 3 per long video (C3).
    run, chains = [], []
    def close_run():
        if len(run) >= SHORT_RUN_FAIL:
            text = " ".join(s for _, s, _ in run)
            marked_chain = any("chain" in tg for _, _, tg in run)
            if marked_chain and not vertical and len(run) <= CHAIN_MAX and not chains:
                chains.append(run[0][0])
                warns.append({"kind": "climax chain", "block": run[0][0], "text": text,
                              "why": "the one marked climax chain (playbook v2 C3): Ty hears it on the listen list"})
            else:
                why = f"{len(run)} sentences under {SHORT_WORDS} words in a row: join them into one or two flowing sentences"
                if marked_chain:
                    why += (" ([chain] is for long videos only)" if vertical else
                            f" ([chain] allows one chain of up to {CHAIN_MAX} per long video" + (", and this video already has one)" if chains else ")"))
                fails.append({"kind": "short run", "block": run[0][0], "text": text, "why": why})
        elif len(run) == 2 and not is_turn(run[1][1], run[1][2]):
            warns.append({"kind": "two short", "block": run[0][0], "text": " ".join(s for _, s, _ in run),
                          "why": "two short sentences that are not fact + turn line (playbook v2 C2): join them, or make the second the turn"})
    for (bi, s, tg), k in zip(marked, n):
        if k < SHORT_WORDS:
            run.append((bi, s, tg))
        else:
            if "chain" in tg:
                warns.append({"kind": "chain marker", "block": bi, "text": s, "why": "[chain] on a sentence that is not short: the marker does nothing here"})
            close_run(); run = []
    close_run()
    # playbook v3 sentence shape (rows 1-4, 17-18): median, longest, short share, connectors
    prof = "short" if vertical else "long"
    med = sorted(n)[len(n) // 2] if n else 0
    lo, hi = MEDIAN_BAND[prof]
    if n and spoken and med > MEDIAN_GATE[prof]:
        fails.append({"kind": "median length", "block": None, "text": f"median {med} words per sentence over {len(n)} sentences",
                      "why": f"playbook v3: {'Shorts' if vertical else 'long'} median {lo}-{hi} words, gate {MEDIAN_GATE[prof]} "
                             f"({'faceless Shorts winners 13.3' if vertical else '40/59 long winners at 8-17'}): split the long ones"})
    elif n and spoken and len(n) >= 4 and not lo <= med <= hi:
        warns.append({"kind": "median length", "block": None, "text": f"median {med} words per sentence over {len(n)} sentences",
                      "why": f"playbook v3 band {lo}-{hi} ({'Shorts' if vertical else 'long'}); gate {MEDIAN_GATE[prof]}"})
    for (bi, s), k in zip(sents, n):
        if k > SENT_MAX:
            fails.append({"kind": "long sentence", "block": bi, "text": s, "why": f"{k} words (playbook v3: none over {SENT_MAX}); split it"})
        elif k > SENT_READ:
            warns.append({"kind": "long sentence", "block": bi, "text": s,
                          "why": f"{k} words: fine as a process chain (a montage of steps), otherwise split it (playbook v3 Quinn 5)"})
    short_share = (sum(1 for k in n if k < SHORT_WORDS) / len(n)) if n else 0.0
    slo, shi = SHORT_SHARE_BAND[prof]
    if n and len(n) >= 8 and not slo <= short_share <= shi:
        warns.append({"kind": "short share", "block": None, "text": f"{round(100 * short_share)}% of sentences under {SHORT_WORDS} words",
                      "why": ("playbook v3: at most 1 in 5 on Shorts (none required)" if vertical else
                              "playbook v3: 8-25% on long videos (median 16%), used for turns, name reveals and punches")})
    conn = [CONNECTOR.match(s) for _, s in sents]
    conn_share = (sum(1 for m in conn if m) / len(n)) if n else 0.0
    cband = CONNECTOR_BAND[prof]
    if cband and n and len(n) >= 8 and not cband[0] <= conn_share <= cband[1]:
        warns.append({"kind": "connectors", "block": None, "text": f"{round(100 * conn_share)}% of sentences open on So/And/But/Then/Now/Until",
                      "why": f"playbook v3: {round(100 * cband[0])}-{round(100 * cband[1])}% on long videos (median 11%; fewer connectors "
                             "went with more views per subscriber); most of them at the turns"})
    for k in range(1, len(conn)):
        if conn[k] and conn[k - 1] and conn[k].group(1).lower() == conn[k - 1].group(1).lower():
            warns.append({"kind": "connectors", "block": sents[k][0], "text": sents[k][1],
                          "why": f"two sentences in a row open on \"{conn[k].group(1)}\" (playbook v3: never the same one twice in a row)"})
    for bi, s in sents:
        m = PRELABEL.search(s)
        if m:
            warns.append({"kind": "pre-label", "block": bi, "text": s, "why": f"\"{m.group(0).strip()}\" labels the payoff before it lands (playbook v2 Quill 10): cut it"})
    avg = round(sum(n) / len(n), 1) if n else 0.0
    if n and avg < AVG_MIN:
        item = {"kind": "average length", "block": None, "text": f"{avg} words per sentence over {len(n)} sentences",
                "why": f"aim for most sentences 12-25 words; average under {AVG_MIN:g} means the voice stops too often (join sentences)"}
        (warns if vertical else fails).append(item)
    for bi, s0 in sents:
        s = re.sub(r"\"[^\"]*\"|“[^”]*”", "\"\"", s0)  # a source's own quoted words are theirs, not the narrator's
        for kind, pat in BANNED:
            m = re.search(pat, s, re.I)
            if m:
                fails.append({"kind": kind, "block": bi, "text": s0, "why": f"\"{m.group(0)}\" (banned, desk/team/quinn.md)"})
                break
        else:
            m = WE_KNOW.search(s)
            if m:
                warns.append({"kind": "we know", "block": bi, "text": s0, "why": f"\"{m.group(0)}\": fine as narrator plus viewer, not as research talk"})
    # Eagle 19 Nov 2026 (Quinn found it): "repeated attribution" needs TWO sentences ("...he said maybe he'd let her go. She said he ..."), and the loop above tests one sentence at a time, so the
    # pattern could never fire. Test every adjacent pair (across paragraph breaks too: the voice flows across them), same pattern, same wording of the fail.
    _ra = next((pt for kd, pt in BANNED if kd == "repeated attribution"), None)
    if _ra:
        _unq = lambda t_: re.sub(r"\"[^\"]*\"|“[^”]*”", "\"\"", t_)      # a source's own quoted words are theirs, not the narrator's
        for (bi_a, s_a), (bi_b, s_b) in zip(sents, sents[1:]):
            pair_ = _unq(s_a) + " " + _unq(s_b)
            m = re.search(_ra, pair_, re.I)
            if m:
                fails.append({"kind": "repeated attribution", "block": bi_b, "text": s_a + " " + s_b,
                              "why": f"\"{m.group(0)}\" (banned, desk/team/quinn.md): a said-sentence followed by He/She/They said; name the speaker or join the two"})
    for where, txt in (cue_texts or []):  # on-screen card text quoted inside [VISUAL] cues / scene plans
        for kind, pat in BANNED[:-2]:
            m = re.search(pat, txt, re.I)
            if m:
                fails.append({"kind": kind + " (on screen)", "block": where, "text": txt, "why": f"\"{m.group(0)}\""})
                break
    unc = [(bi, m.group(0)) for bi, s in sents for m in UNCONTRACTED.finditer(s)]
    if unc:
        warns.append({"kind": "contractions", "block": None, "text": ", ".join(f"{w} (b{b})" for b, w in unc[:20]) + (" ..." if len(unc) > 20 else ""),
                      "why": f"{len(unc)} uncontracted forms: write for the ear (Ty 11 Nov, 'flowing like a human') unless it is emphasis"})
    hwarns, hstats = human_reads(sents) if spoken else ([], {})
    warns.extend(hwarns)
    if vertical and sents and fmt in ("narrated-short", "list-short"):
        first = sents[0][1]
        w5, t = 0.0, 0.0  # words spoken in the first 5 s at the Shorts pace (3.1 w/s, 0.32 s between sentences)
        for _, snt in sents:
            k = len(snt.split())
            room = max(0.0, 5.0 - t)
            w5 += min(k, room * SHORT_PACE)
            t += k / SHORT_PACE + SHORT_GAP
            if t >= 5.0:
                break
        w5 = int(round(w5))
        head = " ".join(snt for _, snt in sents[:2])
        if w5 < FIRST5_FAIL:
            fails.append({"kind": "first 5 s", "block": 0, "text": head[:160],
                          "why": f"about {w5} words in the first 5 s (playbook v3: 14-20 over one or two sentences carrying who, the act "
                                 f"and the twist; under {FIRST5_FAIL} fails). Join the opening fragments"})
        else:
            n1 = len(first.split())
            n2 = n1 + (len(sents[1][1].split()) if len(sents) > 1 else 0)
            if not (FIRST5[0] <= n1 <= FIRST5[1] or (n1 < FIRST5[0] and FIRST5[0] <= n2 <= FIRST5[1] + 4)):
                warns.append({"kind": "first line", "block": 0, "text": head[:160],
                              "why": f"the opening pitch runs {n1} words (two sentences: {n2}); playbook v3: the first 5 s carry 14-20 words "
                                     "over one or two sentences (a lead number opens a full sentence, no full stop after it)"})
        if first.rstrip().endswith("?"):
            warns.append({"kind": "first line", "block": 0, "text": first, "why": "a Short opens on a flat fact, not a question (hooks research)"})
    if vertical and sents and spoken:
        last = sents[-1][1]
        m = PLUG.search(re.sub(r"\"[^\"]*\"|“[^”]*”", "", last))
        if m:
            fails.append({"kind": "plug ending", "block": sents[-1][0], "text": last,
                          "why": f"\"{m.group(0)}\": a Short never ends on a plug or CTA (playbook v3 row 24: 6/49 winners, the lowest-view "
                                 "ending group); end flat on the record, or on the question if Loop's A/B assigns it"})
    stats = {"sentences": len(n), "avg_words": avg, "median_words": sorted(n)[len(n) // 2] if n else 0,
             "short_sentences": sum(1 for k in n if k < SHORT_WORDS), "pct_12_25": round(100 * sum(1 for k in n if 12 <= k <= 25) / len(n)) if n else 0,
             "uncontracted": len(unc), "short_share": round(short_share, 2), "connector_share": round(conn_share, 2),
             "over_30": sum(1 for k in n if k > SENT_READ), "over_40": sum(1 for k in n if k > SENT_MAX), "chains": len(chains),
             "format": fmt, "playbook": "v3", "human": hstats}
    return fails, warns, stats


def clip_format(job, vertical, given=None):
    """Playbook v3 format for this check: --format, else the clip's "format" in (pro-)shorts-plan.json, else job.json."""
    if given:
        return given
    def jl(p):
        try:
            return json.load(open(os.path.join(job, p), encoding="utf-8"))
        except Exception:
            return {}
    if vertical:
        for plan in ("shorts-plan.json", "pro-shorts-plan.json"):
            for c in (jl(plan) or {}).get("clips", []) or []:
                if isinstance(c, dict) and c.get("id") == vertical and c.get("format"):
                    return c["format"]
        return "narrated-short"
    f = (jl("job.json") or {}).get("format")
    return f if f in ("narrated-long", "evidence-led") else "narrated-long"


def takes_report(job, a):
    """--takes 25,34: compare every take of a block that is already on disk (no voicing, no credits, no Whisper): the word check
    (the take's own ElevenLabs word times against the script), the pitch drift, the voice-texture scan, the rising last word,
    which take is in use and what revoice.json says about it. Writes <job>/voice-takes.md and .json."""
    import glob
    import numpy as np
    import pitch_drift as pd
    name = a.name or ("video-ours" if os.path.exists(os.path.join(job, "out", "video-ours.timeline.json")) else "video")
    tl = json.load(open(os.path.join(job, "out", f"{name}.timeline.json"), encoding="utf-8"))
    vdir = os.path.join(job, "voice")
    work = os.path.join(job, "work", "voice-qc")
    os.makedirs(work, exist_ok=True)
    want = [int(x) for x in re.split(r"[,\s]+", a.takes.strip()) if x]
    ref_hz = pd.load_ref(job)
    refp = pd.ref_tex_path(job)
    if os.path.exists(refp):
        tref = json.load(open(refp, encoding="utf-8"))
    else:
        nw = os.path.join(job, "out", f"shots-{name}", "narration.wav")
        wins = pd.tex_windows(pd.tex_cached(nw, work))
        tref = pd.tex_reference(wins)
        tref["blocks"] = pd.tex_block_reference(pd.tex_blocks(pd.tex_scores(list(map(dict, wins)), tref), tl["blocks"]))
        json.dump(tref, open(refp, "w", encoding="utf-8"), indent=1)
    bref = tref.get("blocks") or {}
    fl = load_faceless()
    narr_id = tl.get("narrator", "adrian")
    try:  # the take cache key uses the narrator's voice id (channel/narrators.json)
        narr_id = json.load(open(os.path.join(HERE, "..", "..", "channel", "narrators.json"), encoding="utf-8"))["narrators"][narr_id]["id"]
    except Exception:
        pass
    used = {}
    dp = os.path.join(vdir, f"delivered-{name}.json")
    if os.path.exists(dp):
        for it in json.load(open(dp, encoding="utf-8")).get("items", []):
            used[os.path.basename(it["audio"]).split(".")[0]] = it["unit"]
    rv = json.load(open(os.path.join(vdir, "revoice.json"), encoding="utf-8")) if os.path.exists(os.path.join(vdir, "revoice.json")) else {}
    seeds = [v.get("seed") for v in rv.values()]
    out = {"job": os.path.basename(job), "name": name, "checked": datetime.datetime.now().isoformat(timespec="seconds"),
           "pitch_ref_hz": ref_hz, "blocks": {}}
    L = [f"# Takes on disk: {os.path.basename(job)} / {name}", "",
         "Every cached take of each block's text, scanned with no voicing and no credits: the word check (the take's own word times "
         "against the script), pitch drift (4 s windows vs the narration median), the voice-texture scan (1 s windows, whole-take "
         "median against the other blocks) and the last word's rise. **IN USE** = the take in the delivered narration. Times are inside the take "
         "(after delivery: the payoff stretch, gap edits).", ""]
    for bi in want:
        files = sorted(glob.glob(os.path.join(vdir, f"{bi:03d}-*.mp3")), key=os.path.getmtime)
        groups = {}
        for f in files:
            stem = os.path.basename(f)[:-4]
            reps = glob.glob(os.path.join(vdir, stem + ".*.dl.report.json"))
            say = None
            if reps:
                try:
                    say = json.load(open(reps[0], encoding="utf-8")).get("say")
                except Exception:
                    say = None
            groups.setdefault(say or "(no report)", []).append((f, stem, reps[0] if reps else None))
        out["blocks"][str(bi)] = []
        for say, takes in groups.items():
            L += [f"## Block {bi}: \"{say[:110]}{'...' if len(say) > 110 else ''}\"", "",
                  "| take | made | in use | revoice.json | words (script -> heard) | pitch up / down (st) | texture: worst raw, runs, hnr / cpp (block z) | key-line last word (st) | processed |",
                  "|---|---|---|---|---|---|---|---|---|"]
            say_clean = strip_tags(say)
            key_line = bool(KEY_TAG.search(say))
            for f, stem, rep in takes:
                rec = {"take": stem, "say": say[:80], "mtime": datetime.datetime.fromtimestamp(os.path.getmtime(f)).strftime("%d %b %H:%M"),
                       "in_use": stem in used}
                # which (n, seed) is this take
                nn = None
                if fl is not None:
                    for n_, sd_ in [(0, None)] + [(n2, s2) for n2 in range(1, 13) for s2 in sorted({11 + 100 * m for m in range(13)} | {int(x) for x in seeds if x is not None})]:
                        if os.path.basename(fl._take_path(vdir, "", f"{bi:03d}", narr_id, fl.say_text(say, "elevenlabs"), n_, sd_)) == os.path.basename(f):
                            nn = (n_, sd_)
                            break
                rec["attempt"] = nn
                ent_rv = rv.get(fl.revoice_key(fl.say_text(say, "elevenlabs"))) if fl is not None else None
                st_txt = "-"
                if ent_rv and nn:
                    st_txt = ("REJECTED" if list(nn) in [list(x) for x in ent_rv.get("rejected", [])] else "picked before" if list(nn) in [list(x) for x in ent_rv.get("picked", [])] else "-")
                    if [ent_rv.get("n"), ent_rv.get("seed")] == list(nn) and ent_rv.get("n"):
                        st_txt = "current entry"
                rec["revoice_status"] = st_txt
                dl = glob.glob(os.path.join(vdir, stem + ".*.dl.wav"))
                wj = glob.glob(os.path.join(vdir, stem + ".*.dl.words.json"))
                # word check
                wtxt = "-"
                if wj:
                    heard = [w for w in json.load(open(wj[0], encoding="utf-8")).get("words", []) if w.get("type", "word") == "word"]
                    sw = [w for w in strip_tags(say_clean).split() if letters(w) or re.search(r"\d", w)]
                    sa = [token_alts(w) for w in sw]
                    ha = [token_alts(w["text"]) for w in heard]
                    sm = difflib.SequenceMatcher(None, [x[0] if x else "" for x in sa], [x[0] if x else "" for x in ha], autojunk=False)
                    diffs = []
                    for tag, i1, i2, j1, j2 in sm.get_opcodes():
                        if tag == "equal":
                            continue
                        if tag == "replace" and (i2 - i1) == (j2 - j1) and all(set(sa[i1 + k]) & set(ha[j1 + k]) for k in range(i2 - i1)):
                            continue
                        diffs.append(f"{' '.join(sw[i1:i2]) or '-'} -> {' '.join(w['text'] for w in heard[j1:j2]) or '-'}")
                    rec["word_diffs"] = diffs
                    wtxt = "ok" if not diffs else "; ".join(diffs)
                # pitch
                ptxt = "-"
                if ref_hz:
                    try:
                        ent = pd.take_profile(f, os.path.join(vdir, "pitch-cache.json"))
                        up, dn = pd.take_drift(ent, ref_hz)
                        rec["pitch_up"], rec["pitch_down"], rec["end_move"] = (None if up is None else round(up, 2)), (None if dn is None else round(dn, 2)), ent.get("end_move")
                        ptxt = "-" if up is None else f"{up:+.1f} / {dn:+.1f}"
                    except Exception as e:
                        ptxt = f"? ({type(e).__name__})"
                # texture (the delivered wav = what Ty hears)
                xtxt, last_txt = "-", "-"
                if dl:
                    tx = pd.tex_take(dl[0], tref, work)
                    if tx:
                        zh, zc = pd.tex_block_z(tx["hnr"], tx["cpp"], bref)
                        blk_bad = zh is not None and zh <= pd.TEX_BLOCK_Z_HNR and zc <= pd.TEX_BLOCK_Z_CPP
                        rec["texture"] = {"raw": tx["raw"], "raw_t": tx["raw_t"], "res": tx["res"], "hnr": tx["hnr"], "cpp": tx["cpp"], "hhf": tx["hhf"],
                                          "z_hnr": None if zh is None else round(zh, 1), "z_cpp": None if zc is None else round(zc, 1),
                                          "fail_runs": tx["fail_runs"], "whole_block_rough": bool(blk_bad),
                                          "listen_runs": len(tx["listen_runs"])}
                        xtxt = (f"raw {tx['raw']:+.1f} @ {tx['raw_t']:.1f} s; " + (f"RE-VOICE run {tx['fail_runs'][0]['t0']:.1f}-{tx['fail_runs'][0]['t1']:.1f} s; " if tx["fail_runs"] else "")
                                + ("WHOLE TAKE ROUGH; " if blk_bad else "") + f"{tx['hnr']} / {tx['cpp']}" + ("" if zh is None else f" ({zh:+.1f}, {zc:+.1f})"))
                    # rising last word of every key sentence (payoff / turn / hook, any marked line) on the delivered take
                    if wj:
                        try:
                            tight = [q_ for q_ in glob.glob(os.path.join(vdir, stem + ".*.tight.wav")) if not q_.endswith(".dl.wav")]
                            x_, sr_ = read_audio(tight[0] if tight else dl[0])   # the words.json times are of the take before the delivery edits
                            au_ = Audio(x_, sr_)
                            hw = [w for w in json.load(open(wj[0], encoding="utf-8")).get("words", []) if w.get("type", "word") == "word"]
                            ha_ = [token_alts(w["text"]) for w in hw]
                            sents = sentences_marked([{"text": say}])
                            ptr, prev_end, moves_ = 0, -1, []
                            for si_, (_, sent, tags) in enumerate(sents):
                                toks_ = [w for w in strip_tags(sent).split() if letters(w) or re.search(r"\d", w)]
                                if not toks_:
                                    continue
                                last_alts = set(token_alts(toks_[-1]))
                                k_ = next((q for q in range(max(ptr, prev_end + 1), len(hw)) if set(ha_[q]) & last_alts), None)
                                if k_ is None:
                                    continue
                                ptr, key_ = k_ + 1, (tags or is_turn(sent, tags) or bool(KEY_TAG.search(say)) and False)
                                if (tags or is_turn(sent, tags)) and k_ >= prev_end + 2:
                                    mv = au_.last_word_move(hw[prev_end + 1]["start"], hw[k_]["start"], hw[k_]["end"])
                                    if mv is not None:
                                        moves_.append((sent[-40:], round(mv, 2)))
                                prev_end = k_
                            rec["key_line_moves"] = moves_
                            worst = max((m for _, m in moves_), default=None)
                            rec["last_word_move"] = worst
                            last_txt = "-" if not moves_ else ", ".join(f"{m:+.1f}" for _, m in moves_) + " st" + (" RISING" if worst is not None and worst >= RISE_KEY else "")
                        except Exception as e:
                            last_txt = f"? ({type(e).__name__})"
                # processed
                proc = "-"
                if rep:
                    try:
                        ops = [o for o in json.load(open(rep, encoding="utf-8")).get("deliver", {}).get("done", []) if o.get("op") in ("stretch", "tempo", "staircase")]
                        rec["processed"] = [f"{o['op']} {o.get('speed')}x @ {o.get('t')} s" for o in ops]
                        proc = "; ".join(rec["processed"]) or "-"
                    except Exception:
                        pass
                clean = (not rec.get("word_diffs") and (rec.get("pitch_up") is None or rec["pitch_up"] < pd.UP_REVOICE)
                         and not (rec.get("texture", {}).get("fail_runs") or rec.get("texture", {}).get("whole_block_rough"))
                         and not ((rec.get("last_word_move") or -99) >= RISE_KEY))
                rec["clean"] = bool(clean)
                out["blocks"][str(bi)].append(rec)
                L.append(f"| `{stem}` | {rec['mtime']} | {'**IN USE**' if rec['in_use'] else ''} | {rec['attempt'] and 'n=%s seed=%s' % rec['attempt'] or '?'} {st_txt} | "
                         f"{cell_(wtxt)} | {ptxt} | {cell_(xtxt)} | {last_txt} | {cell_(proc)} |")
            L.append("")
            cl = [r for r in out["blocks"][str(bi)] if r["clean"] and r["say"] == say[:80]]
            L.append("Clean on every measure: " + (", ".join(f"`{r['take']}`" for r in cl) if cl else "none") + "\n")
    open(os.path.join(job, "voice-takes.md"), "w", encoding="utf-8").write("\n".join(L))
    json.dump(out, open(os.path.join(job, "voice-takes.json"), "w", encoding="utf-8"), indent=1)
    print("\n".join(L))
    print(f"-> {os.path.join(job, 'voice-takes.md')}")
    return 0


def cell_(s):
    return str(s).replace("|", "\\|")


def fmt(t):
    return "  ?  " if t is None else f"{int(t // 60)}:{t % 60:05.2f}"


def markdown(r, narrator):
    cell = lambda s: str(s).replace("|", "\\|")
    L = [f"# Voice QC: {r['job']} / {r['name']}", "",
         f"**{r['status']}**: {r['open']['hitches']} hitches, {r['open']['misreads']} misreads or dropped words, "
         f"{r['open']['stutters']} stutters, {r['open'].get('rising', 0)} rising key lines open. Checked {r['checked']} ({r['script_words']} script words, "
         f"blocks: {r['blocks_checked']}).", ""]
    if r.get("rising_share") is not None:  # playbook v3: on Shorts the rising share is the FIRST voice gate, so it is read first
        L.insert(2, f"**Rising sentence ends: {round(100 * r['rising_share'])}%** of {r.get('sentence_ends_measured')} "
                    f"(gate {round(100 * r.get('rising_share_gate', 0.2))}%, stretch {round(100 * r.get('rising_share_stretch', 0.15))}%"
                    + ("; the FIRST voice gate on Shorts" if r.get("vertical") else "") + ")")
        L.insert(3, "")
    if r["revoice_blocks"]:
        L += [f"**Re-voice blocks {', '.join(map(str, r['revoice_blocks']))}** "
              f"(`faceless.py ... --revoice {','.join(map(str, r['revoice_blocks']))} --seed-bump`, then run voice-qc again "
              f"with `--blocks {','.join(map(str, r['revoice_blocks']))}`; up to 3 rounds).", ""]
    for p in r.get("pronunciation", []):
        L += [f"**Respell \"{p['word']}\"**: Whisper hears \"{p['heard_as']}\" {p['count']} times (blocks "
              f"{', '.join(map(str, p['blocks']))})" + (f"; the voice reads \"{p['voice_read']}\" there" if p["voice_read"] else "")
              + ". A new seed won't change how the voice says it: add a respelling to pronounce.json (captions keep the real "
              "spelling), or, if it sounds right to Ty, accept it with pronounce.json `heard_ok`.", ""]
    if r["listen_list_blocks_for_ty"]:
        L += [f"**Ty's listen list**: blocks {', '.join(map(str, r['listen_list_blocks_for_ty']))} were re-voiced 3 times "
              "and are still flagged.", ""]
    fails = [it for it in r["items"] if it["severity"] == "fail"]
    checks = sorted([it for it in r["items"] if it["severity"] == "check" and it["type"] != "rising-ending"],
                    key=lambda it: (not it["detail"].startswith("NAME"), it["t"] if it["t"] is not None else 1e9))
    rises = [it for it in r["items"] if it["type"] == "rising-ending"]
    if fails:
        L += ["## Must fix (re-voice)", "", "| time | block | what | words | detail |", "|---|---|---|---|---|"]
        L += [f"| {fmt(it['t'])} | {it['block']} | {it['type']} | {cell(it['words'])} | {cell(it['detail'])} |" for it in fails]
        L.append("")
    if checks:
        L += ["## Listen list (probably fine, one listen each)", "", "| time | block | what | words | detail |", "|---|---|---|---|---|"]
        L += [f"| {fmt(it['t'])} | {it['block']} | {it['type']} | {cell(it['words'])} | {cell(it['detail'])} |" for it in checks]
        L.append("")
    if rises:
        L += [f"## Rising endings (worst {len(rises)}; a statement that ends going up can sound like a question)", "",
              "| time | block | sentence end | rise |", "|---|---|---|---|"]
        L += [f"| {fmt(it['t'])} | {it['block']} | {cell(it['words'])} | {cell(it['detail'])} |" for it in sorted(rises, key=lambda i: i["t"])]
        L.append("")
    pdr = r.get("pitch_drift")
    if pdr:
        L += [f"## Pitch drift (4 s windows against the narration median {pdr['ref_hz']} Hz; re-voice at +{pdr['gate_revoice_st']} st, "
              f"hard FAIL at +{pdr['gate_fail_st']} st after 3 tries; Ty 14 Nov 2026)", "",
              "| block | start | block median | worst up (window start) | worst down | |", "|---|---|---|---|---|---|"]
        for x in pdr["rows"]:
            flag = ("RE-VOICE" if (x["up"] or 0) >= pdr["gate_revoice_st"] else "") + (" drop" if (x["down"] or 0) <= -pdr["gate_revoice_st"] else "")
            med = "-" if x["median_st"] is None else format(x["median_st"], "+.1f") + " st"
            up = "-" if x["up"] is None else format(x["up"], "+.1f") + " st @ " + fmt(x["up_t"])
            dn = "-" if x["down"] is None else format(x["down"], "+.1f") + " st"
            L.append(f"| {x['block']} | {fmt(x['start'])} | {med} | {up} | {dn} | {flag.strip()} |")
        L.append("")
        jn = [x for x in pdr.get("joins", []) if x["up"] is not None]
        if pdr.get("joins") is not None:
            L += [f"### Windows across block joins (4 s windows that straddle the join of two blocks; re-voice the higher side at +{pdr['gate_revoice_st']} st; "
                  f"{sum(1 for x in pdr['joins'] if x['tape'])} joins with tape between are not measured)", "",
                  "| join | at | worst window | up | side A | side B | re-voice |", "|---|---|---|---|---|---|---|"]
            sd = lambda v_: "-" if v_ is None else format(v_, "+.1f")
            for x in jn:
                if x["up"] >= 1.0:
                    L.append(f"| {x['a']}/{x['b']} | {fmt(x['at'])} | {fmt(x['up_t'])} | {x['up']:+.1f} st | {sd(x['a_st'])} | {sd(x['b_st'])} | "
                             f"{('block ' + str(x['blame'])) if x['up'] >= pdr['gate_revoice_st'] else ''} |")
            L.append("")
    ar = r.get("artifact_scan")
    if ar:
        g = ar["gate_fail"]
        L += [f"## Voice texture scan (robot / metallic voice; Ty 15 Nov 2026: 14:42 and 17:03). 1 s windows, 0.5 s step, against {ar['reference']}", "",
              f"Per window: harmonics-to-noise (hnr, dB), cepstral peak prominence (cpp, dB), 2-8 kHz harmonicity (hhf); spectral flatness (flat x1000) "
              f"is shown but not scored (it did not separate Ty's two spots). `raw` = how far the window sits under the narration's norm on the three "
              f"(robust z); `res` = the same after allowing for the window's pitch. **Re-voice** a run of {g['windows']}+ windows at raw >= {g['raw_z']} "
              f"(2 s) peaking at +{g.get('peak', 1.6)} or more, or a whole block whose median hnr and cpp sit 3 and 2 robust z under the other blocks; weaker runs ({ar['gate_listen']['z']}+ for {ar['gate_listen']['windows']}+ windows, worst {ar['gate_listen']['max_listed']}) and every "
              f"rubberband-processed span are on the listen list above (a read, not a fail). Calibrated on the Patterson narration; it is a proxy for an "
              f"ear and it does not replace Ty's listen.", "",
              "| block | start | windows | worst raw (at) | worst res (at) | hnr | cpp | hhf | flat | block z (hnr, cpp) | |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for x in ar["rows"]:
            flag = "RE-VOICE" if x["block"] in {f_["block"] for f_ in ar["flagged"] if f_["level"] == "fail"} else (
                "listen" if any(f_["block"] == x["block"] and f_["level"] == "listen" for f_ in ar["flagged"]) else "")
            L.append(f"| {x['block']} | {fmt(x['start'])} | {x['windows']} | {x['raw']:+.1f} @ {fmt(x['raw_t'])} | {x['res']:+.1f} @ {fmt(x['res_t'])} | "
                     f"{x['hnr']} | {x['cpp']} | {x['hhf']} | {x['flat']} | "
                     f"{'-' if x.get('z_hnr') is None else format(x['z_hnr'], '+.1f') + ', ' + format(x['z_cpp'], '+.1f')} | {flag} |")
        L.append("")
        if ar.get("processed"):
            L += ["### Processed spans (deliver.py rubberband; texture before -> after, same take)", "",
                  "| block | at | op | words | hhf | cpp | hnr |", "|---|---|---|---|---|---|---|"]
            for p_ in ar["processed"]:
                pre, post = p_.get("pre"), p_.get("post")
                f3 = (lambda k, d: f"{pre[k]:.{d}f} -> {post[k]:.{d}f}") if pre and post else (lambda k, d: "-")
                L.append(f"| {p_['block']} | {fmt(p_['narr_t'])} | {p_['op']} {p_.get('speed')}x | {cell(p_['words'])} | {f3('hhf', 3)} | "
                         f"{f3('cpp', 1)} | {f3('hnr', 1)} |")
            L.append("")
    if r["restatements"]:
        L += ["## Possible restatements (Quinn: cut a sentence that only repeats the one before)", ""]
        for x in r["restatements"]:
            L.append(f"- blocks {', '.join(map(str, x['blocks']))}: \"{x['first']}\" / \"{x['second']}\" ({x['why']})")
        L.append("")
    L += ["## Sources", "", f"- text: {r['text']}", f"- words: {r['words_source']}", f"- audio: {r['audio']}",
          f"- second hearing: {r['recheck']}",
          f"- endings measured: {r['endings_measured']} (median rise {r['endings_median_rise']} st)",
          f"- rising sentence ends (last word +1.5 st over its sentence): {r.get('rising_share')} of {r.get('sentence_ends_measured')} "
          f"(playbook v3 gate {r.get('rising_share_gate', r.get('rising_share_target'))} or less)", "",
          f"What this cannot check: {r['cannot_check']}", ""]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("job")
    ap.add_argument("--name", default=None, help="long video name (default video-ours if it exists, else video)")
    ap.add_argument("--vertical", default=None, help="short-N: check that Short's narration")
    ap.add_argument("--blocks", default=None, help="only these blocks, e.g. 13,21 (after a --revoice)")
    ap.add_argument("--words", default=None, help="Whisper words.json to use (with --audio from the same narration)")
    ap.add_argument("--audio", default=None, help="the voice-only narration the words came from")
    ap.add_argument("--timeline", default=None, help="timeline.json (default out/<name>.timeline.json)")
    ap.add_argument("--script", default=None, help="take the block text from this script instead of the timeline")
    ap.add_argument("--accept", action="append", help="Name=Heard1,Heard2: hearings that count as right")
    ap.add_argument("--model", default="large-v3", help="Whisper model when it has to transcribe")
    ap.add_argument("--recheck-model", default="large-v3", help="Whisper model for the second hearing of flagged spots")
    ap.add_argument("--device", default="auto", help="auto, cuda or cpu (cpu when a GPU job is running)")
    ap.add_argument("--no-recheck", action="store_true", help="skip the second hearing (no Whisper run at all with --words)")
    ap.add_argument("--no-endings", action="store_true", help="skip the rising-ending pitch check")
    ap.add_argument("--takes", default=None, help="e.g. 25,34: compare every take of those blocks already on disk (word check, pitch drift, voice texture, rising last word); no voicing, no Whisper")
    ap.add_argument("--no-artifacts", action="store_true", help="skip the voice-texture (robot / metallic voice) scan")
    ap.add_argument("--no-hiss", action="store_true", help="skip the stray-hiss scan of the gaps after sentence ends")
    ap.add_argument("--no-hiss-fix", action="store_true", help="stray hiss: report only, do not replace the span with room tone")
    ap.add_argument("--no-drift", action="store_true", help="skip the pitch-drift gate (4 s windows vs the narration median)")
    ap.add_argument("--out-dir", default=None, help="write voice-qc.md/.json here instead of the job folder")
    ap.add_argument("--text-only", action="store_true",
                    help="only the text gates on the script (Quinn and oneshot.py, before voicing; use with --script): "
                         "restatements, runs of 3+ short sentences (one [chain] of up to 3 allowed per long video), average and "
                         "median sentence length, sentences over 30 words, banned process/record talk, stock callbacks, v2 cliches, "
                         "AI tells; contractions, short pairs that are not fact + turn, short share, connectors and line 1 are listed to read")
    ap.add_argument("--strict", action="store_true", help="with --text-only: exit 1 when anything must be fixed (oneshot.py uses it)")
    ap.add_argument("--json", default=None, help="with --text-only: write the result here")
    ap.add_argument("--format", default=None, help="playbook v3 format (narrated-short, list-short, footage-short, place-short, "
                    "narrated-long, evidence-led); default: the clip's format in shorts-plan.json, else job.json, else narrated")
    a = ap.parse_args()
    job = os.path.abspath(a.job)
    if a.takes:
        return takes_report(job, a)
    return run_check(job, a)


if __name__ == "__main__":
    sys.exit(main())
