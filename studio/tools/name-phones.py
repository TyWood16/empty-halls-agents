#!/usr/bin/env python
"""name-phones.py: did every respelled name actually SOUND right in the finished takes? (Chip, 15 Nov 2026)

Ty (15 Nov 2026): "he still mispronounced leongatha at 59 seconds ... 7:49 dr [name] is STILL lagging". Two reads on the
voiced narration, per instance (every place a name is said), because a machine check on one test clip is not enough:

  1. NAME PHONEMES. Each name that pronounce.json respells is cut out of the final narration by Whisper word times
     (anchored on the matched words either side, so a Whisper misspelling of the name does not matter), read with the local
     wav2vec2 espeak phoneme model (facebook/wav2vec2-lv-60-espeak-cv-ft, cached by Vault), and tested against a pass
     pattern. The reference for a name is Ty's own recording when there is one (JOB/work/names-pick/<Name>-ty-*.wav), else
     Vault's broadcast clips (JOB/names-audio/<Name>__*.wav). Verdict per instance: pass / soft (a near sound, listen) / FAIL.
     A FAIL lists that instance's block so oneshot.py re-voices that block only.
  2. NAME JOINS. A pause of more than 0.15 s between a title (Doctor, Dr., Detective, Sergeant, Justice, Mr., Mrs., Ms.) and the
     name after it, or between a first and a last name, is listed for Ty's ear ("Dr. ... Smith"). Not a re-voice (deliver.py's
     ABBREV fix removes the stretched gap); it goes on the listen list with its timestamp.

Usage (the venv has torch + transformers):
  <STUDIO_ROOT>/tts/venv/Scripts/python.exe -I studio/tools/name-phones.py JOB [--vertical short-N] [--name video-ours]
        [--device cpu|cuda] [--json OUT.json] [--md OUT.md]
  ... name-phones.py JOB --rank "Wonthaggi" [--sentence-dir work/names-pick]   rank names-pick variants against the reference
  ... name-phones.py --say "<phones text>"                                      (debug) not used
Writes JOB/name-phones.json + name-phones.md (Shorts: name-phones-short-N.*). Exit 0 = no FAIL, 1 = at least one FAIL (see
"miss_blocks" in the json), 2 = could not run (no narration / words yet).
"""
import argparse
import glob
import json
import os
import re
import sys
import time
from difflib import SequenceMatcher

sys.stdout.reconfigure(encoding="utf-8")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("TQDM_DISABLE", "1")

HF_REPO = "models--facebook--wav2vec2-lv-60-espeak-cv-ft"
JOIN_GAP_MAX = 0.15          # s: Ty 15 Nov 2026, "no pause inside a name"
TITLES = {"doctor", "dr", "detective", "det", "sergeant", "sgt", "justice", "mr", "mister", "mrs", "ms", "miss"}
ALIAS = {"dr": "doctor", "det": "detective", "sgt": "sergeant", "mister": "mr", "missus": "mrs"}

# Pass patterns on the model's phoneme string (tokens separated by one space). "pass" = the sounds Vault's broadcast
# clips and Ty's own recording share; "soft" = a near sound the model often swaps, listen but do not spend a take.
# Leongatha is Ace's spec (15 Nov): l iː ɪ (ŋ|n) ɡ (ɑː|æ|a) θ (ə|ɚ); a "t" for "θ" or an "on" in the middle fails.
# Ty's own recording reads the "th" as f on the model (it is his accent and the model's habit), so f passes; ð is soft.
PATTERNS = {
    "Leongatha": {"pass": r"l iː (?:ɪ|ᵻ) (?:ŋ|n) ɡ (?:ɑː|æ|a) (?:θ|f) (?:ə|ɚ|ɐ)",
                  "soft": r"l iː (?:ɪ|ᵻ) (?:ŋ|n) ɡ (?:ɑː|æ|a|ɐ) (?:θ|f|ð) (?:ə|ɚ|ɐ)",
                  "ref_hint": "l iː ɪ ŋ ɡ æ θ ə"},
    "Wonthaggi": {"pass": r"w (?:ʌ|ɐ|ə) n θ (?:æ|a|ɛ) ɡ (?:i|iː|ɪ)",
                  "soft": r"w (?:ʌ|ɐ|ə|ɑː) n (?:θ|ð|f) (?:æ|a|ɛ|ɐ) ɡ (?:i|iː|ɪ)",
                  "ref_hint": "w ʌ n θ æ ɡ i"},
    "Koonwarra": {"pass": r"k uː n w (?:ɑː|ɒ|ɔː|ɑ|ʌ|ɐ) (?:ɹ|r|ɾ) (?:ə|ɐ|ɚ|əɜ)",
                  "soft": r"k (?:uː|ʊ|u) n w (?:ɑː|ɒ|ɔː|ɑ|ʌ|ɐ|ɔ) (?:ɹ|r|ɾ) (?:ə|ɐ|ɚ|a|əɜ)",
                  "ref_hint": "k uː n w ɑː ɹ ə"},
    "Outtrim": {"pass": r"aʊ t ɹ (?:ə|ɪ|ᵻ) m",
                "soft": r"(?:aʊ|a) (?:t|ʔ) ɹ (?:ə|ɪ|ᵻ|ɐ) m",
                "ref_hint": "aʊ t ɹ ə m"},
    "Loch": {"pass": r"l (?:ɑː|ɒ|ɑ|ɔː|ɔ) k",
             "soft": r"l (?:ɑː|ɒ|ɑ|ɔː|ɔ|ʌ) (?:k|ɡ)",
             "ref_hint": "l ɑː k"},
}

TOOLS = os.path.dirname(os.path.abspath(__file__))


def load_extra_patterns(job=None):
    """Chip 16 Nov 2026 (name gate): patterns for names beyond the built-in dict live in studio/tools/name-patterns.json and JOB/name-patterns.json
    ({"Name": {"pass": regex, "soft": regex, "ref_hint": "..."}}); they are merged into PATTERNS so EVERY respelled name is checked (Lorincz had none)."""
    for p_ in [os.path.join(TOOLS, "name-patterns.json")] + ([os.path.join(job, "name-patterns.json")] if job else []):
        try:
            d = json.load(open(p_, encoding="utf-8"))
        except Exception:
            continue
        for k, v in d.items():
            if not k.startswith("_") and isinstance(v, dict) and v.get("pass"):
                PATTERNS[k] = {"pass": v["pass"], "soft": v.get("soft") or v["pass"], "ref_hint": v.get("ref_hint", "")}


load_extra_patterns()


# ------------------------------------------------------------------ model
_MODEL = None


def model_and_vocab(device):
    global _MODEL
    if _MODEL is None:
        import torch
        from transformers import Wav2Vec2ForCTC
        base = os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub", HF_REPO, "snapshots")
        snap = sorted(glob.glob(os.path.join(base, "*")))[-1]
        inv = {v: k for k, v in json.load(open(os.path.join(snap, "vocab.json"), encoding="utf-8")).items()}
        dev = device if device != "auto" else ("cuda" if torch.cuda.is_available() else "cpu")
        m = Wav2Vec2ForCTC.from_pretrained(snap).eval().to(dev)
        _MODEL = (m, inv, dev)
    return _MODEL


def load_audio(path, t0=None, t1=None):
    import subprocess
    import numpy as np
    cmd = ["ffmpeg", "-v", "error"] + (["-ss", f"{max(0.0, t0):.3f}", "-to", f"{t1:.3f}"] if t0 is not None else []) + \
          ["-i", path, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True).stdout, dtype=np.float32)


def phones(a, device):
    """The model's phoneme tokens for audio `a` (16 kHz mono float32)."""
    import torch
    m, inv, dev = model_and_vocab(device)
    if len(a) < 1600:
        return []
    a = (a - a.mean()) / (a.std() + 1e-7)
    with torch.no_grad():
        ids = m(torch.tensor(a)[None].to(dev)).logits.argmax(-1)[0].tolist()
    out, prev = [], None
    for i in ids:
        if i != prev and inv.get(i) not in ("<pad>", "<s>", "</s>", None):
            out.append(inv[i])
        prev = i
    return out


def find(pattern, toks):
    """First match of a token pattern in a phoneme token list: (matched string, start token index) or (None, None)."""
    s = " " + " ".join(toks) + " "
    m = re.search(r"(?<=\s)" + pattern + r"(?=\s)", s)
    if not m:
        return None, None
    return m.group(0), len(s[:m.start()].split())


# ---------------------------------------------------------------- phone distance (for ranking)
def _norm(p):
    p = p.replace("ː", "")
    return {"ɚ": "ə", "ɐ": "ə", "ᵻ": "ɪ", "ɹ": "r", "ɾ": "r", "ɒ": "ɑ", "ɔ": "ɑ", "ɜ": "ə", "ᵿ": "ʊ", "i": "i"}.get(p, p)


VOWELS = set("aeiouəɪʊɛɑæʌɜɔɒ") | {"aʊ", "aɪ", "eɪ", "oʊ", "ɔɪ", "əʊ"}


def _sub(a, b):
    a, b = _norm(a), _norm(b)
    if a == b:
        return 0.0
    if a in VOWELS and b in VOWELS:
        return 0.5
    return 1.0


def best_sub_distance(pat, toks):
    """Smallest edit distance between the phoneme list `pat` and ANY stretch of `toks` (semi-global alignment), and that stretch."""
    n, m = len(pat), len(toks)
    D = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        D[i][0] = float(i)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i][j] = min(D[i - 1][j] + 1.0, D[i][j - 1] + 1.0, D[i - 1][j - 1] + _sub(pat[i - 1], toks[j - 1]))
    # free start: row 0 is zero for every column (alignment may start anywhere); the best end is the min of the last row
    best = min(range(m + 1), key=lambda j: D[n][j])
    return D[n][best]


# ------------------------------------------------------------------ text and alignment
PRON_MD = re.compile(r"\[([^\[\]]+)\]\(/[^)]*/\)")
TAG = re.compile(r"\[[^\[\]]*\]")


def clean_text(t):
    t = PRON_MD.sub(lambda m: m.group(1), t)
    t = TAG.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def tok_norm(w):
    w = re.sub(r"[^a-z0-9]", "", w.lower().replace("'", "").replace("\u2019", ""))
    return ALIAS.get(w, w)


def script_tokens(text):
    """[(raw token, norm, attached_punct)] of the spoken text; hyphenated words split like Whisper writes them."""
    out = []
    for raw in clean_text(text).split(" "):
        parts = [p for p in re.split(r"(?<=\w)[-\u2013\u2014](?=\w)", raw) if p]
        for k, p in enumerate(parts):
            n = tok_norm(p)
            if n:
                out.append((p, n, k == len(parts) - 1 and bool(re.search(r"[.,;:!?\u2014\u2013)\"]$", p))))
    return out


def load_words(path):
    d = json.load(open(path, encoding="utf-8"))
    ws = d["words"] if isinstance(d, dict) else d
    out = []
    for w in ws:
        if w.get("type", "word") != "word" or "start" not in w:
            continue
        txt = w.get("text", w.get("word", ""))
        n = tok_norm(txt)
        if n:
            out.append({"text": txt, "n": n, "start": float(w["start"]), "end": float(w.get("end", w["start"]))})
    return out


def align_block(stoks, heard):
    """script token index -> heard word index, for the tokens both sides agree on (difflib on normalised words)."""
    a, b = [t[1] for t in stoks], [h["n"] for h in heard]
    sm = SequenceMatcher(None, a, b, autojunk=False)
    m = {}
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            m[blk.a + k] = blk.b + k
    return m


# ------------------------------------------------------------------ job inputs
def job_inputs(job, vertical, name):
    tlp = os.path.join(job, "out", f"{vertical or name}.timeline.json")
    qcp = os.path.join(job, f"voice-qc-{vertical}.json" if vertical else "voice-qc.json")
    if not os.path.exists(tlp):
        return None, f"no timeline {tlp} (voice the narration first)"
    if not os.path.exists(qcp):
        return None, f"no {os.path.basename(qcp)} (run voice-qc first: it writes the word times this check reads)"
    qc = json.load(open(qcp, encoding="utf-8"))
    wp, ap = qc.get("words_source"), qc.get("audio")
    if not wp or not os.path.exists(wp) or not ap or not os.path.exists(ap):
        return None, f"{os.path.basename(qcp)} names no words file / narration.wav on disk"
    tl = json.load(open(tlp, encoding="utf-8"))
    ap = os.environ.get("NAME_PHONES_AUDIO") or ap
    return {"timeline": tl, "tl_path": tlp, "qc": qc, "qc_path": qcp, "words": load_words(wp), "audio": ap}, None


def pron_for_block(pj, vertical, bi):
    if not pj:
        return {}
    if vertical:
        base = dict(pj.get("shorts", {}))
        base.update((pj.get("shorts_blocks", {}).get(vertical, {}) or {}).get(str(bi), {}))
        return base
    return dict(pj.get("blocks", {}).get(str(bi), {}))


def references(job, name):
    """(source label, [clip paths]) for a name: Ty's own recording first, else Vault's broadcast clips."""
    ty = sorted(glob.glob(os.path.join(job, "work", "names-pick", f"{name}-ty-*.wav")), key=os.path.getmtime)
    if ty:
        return "Ty's recording", [ty[-1]]
    cl = sorted(glob.glob(os.path.join(job, "names-audio", f"{name}__*.wav")))
    return ("Vault broadcast clips" if cl else "none"), cl


_REF_CACHE = {}


def reference_phones(job, name, device):
    if name in _REF_CACHE:
        return _REF_CACHE[name]
    src, clips = references(job, name)
    pat = PATTERNS.get(name, {})
    rows = []
    for c in clips:
        toks = phones(load_audio(c), device)
        matched, _ = find(pat["soft"], toks) if pat else (None, None)
        rows.append({"clip": os.path.basename(c), "all": " ".join(toks), "name_phones": matched})
    _REF_CACHE[name] = {"source": src, "clips": rows}
    return _REF_CACHE[name]



def energy_pause(audio_path, e1, s2):
    """The pause you can HEAR between two words: the longest run of 10 ms frames, in the stretch from the first word's end to the second word's
    start (plus 80 ms each side), that sits 25 dB or more under the speech level there. Whisper word times run generous (a 0.16 s word gap
    can be 0.07 s of real quiet), so the flag reads the audio, and the Whisper gap is kept beside it."""
    import numpy as np
    t0, t1 = max(0.0, e1 - 0.25), s2 + 0.25
    a = load_audio(audio_path, t0, t1)
    fr = 160
    n = len(a) // fr
    if n < 5:
        return 0.0
    db = 20 * np.log10(np.sqrt((a[:n * fr].reshape(n, fr) ** 2).mean(1) + 1e-12) + 1e-9)
    thr = float(np.percentile(db, 75)) - 25.0
    lo, hi = int((e1 - 0.08 - t0) / 0.01), int((s2 + 0.08 - t0) / 0.01) + 1
    best = run = 0
    for v in db[max(0, lo):max(0, hi)]:
        run = run + 1 if v < thr else 0
        best = max(best, run)
    return best * 0.01

# ------------------------------------------------------------------ the check
def mmss(t):
    return f"{int(t // 60)}:{t % 60:04.1f}"


LEAD_PAD_SPELLED = 0.22   # seconds before Whisper's start of a correctly spelled name (its onset times run late)
TAIL_PAD = 0.22   # seconds added after the name's window; --tail-pad widens it when Whisper misspells the name and the window clips the last sound (Eagle 16 Nov)


def run_check(job, vertical, name, device):
    inp, err = job_inputs(job, vertical, name)
    if err:
        return None, err
    pjp = os.path.join(job, "pronounce.json")
    pj = json.load(open(pjp, encoding="utf-8")) if os.path.exists(pjp) else {}
    load_extra_patterns(job)
    unpatterned = []
    tl, words = inp["timeline"], inp["words"]
    warns = []
    for p_, what in ((pjp, "pronounce.json"), (os.path.join(job, "names.json"), "names.json")):
        if os.path.exists(p_) and os.path.getmtime(p_) > os.path.getmtime(inp["tl_path"]):
            warns.append(f"{what} is newer than {os.path.basename(inp['tl_path'])}: the voice may not have read the latest spelling (run the voice step)")
    if os.path.getmtime(inp["qc_path"]) < os.path.getmtime(inp["tl_path"]):
        warns.append(f"{os.path.basename(inp['qc_path'])} is older than the timeline: word times may be stale (run voice-qc)")
    cut_tl = None
    cutp = os.path.join(job, "out", "evidence-long.timeline.json")
    if not vertical and os.path.exists(cutp):
        cut_tl = json.load(open(cutp, encoding="utf-8"))
    inst, joins = [], []
    for bi, b in enumerate(tl["blocks"]):
        text = b.get("text", "")
        stoks = script_tokens(text)
        if not stoks:
            continue
        b0, b1 = float(b["start"]), float(b["start"]) + float(b["dur"])
        heard = [w for w in words if b0 - 0.4 <= w["start"] <= b1 + 0.4]
        amap = align_block(stoks, heard)
        pmap = pron_for_block(pj, vertical, bi)

        def cut_time(t):
            if cut_tl and bi < len(cut_tl.get("blocks", [])) and "start" in cut_tl["blocks"][bi]:
                return cut_tl["blocks"][bi]["start"] + (t - b0)
            return t

        # ---- names respelled for the voice that have NO pattern: nothing can check them (the name gate fails them unless Ty ear-approves each instance)
        for k_, v_ in pmap.items():
            if k_[:1].isupper() and k_ not in PATTERNS and any(n.startswith(k_.lower()) for _, n, _ in stoks):
                unpatterned.append({"name": k_, "block": bi, "respell": v_})
        # ---- names
        for nm in PATTERNS:
            if nm not in pmap:
                continue
            for p, (raw, n, _) in enumerate(stoks):
                if not n.startswith(nm.lower()):
                    continue
                prev = max([i for i in amap if i < p], default=None)
                nxt = min([i for i in amap if i > p], default=None)
                t0 = heard[amap[prev]]["end"] if prev is not None else b0
                t1 = heard[amap[nxt]]["start"] if nxt is not None else b1
                lead = 0.08
                if p in amap:        # Whisper spelled it right: its own times are the tightest
                    t0, t1 = heard[amap[p]]["start"], heard[amap[p]]["end"]
                    lead = LEAD_PAD_SPELLED     # Whisper word STARTS run late too (Chip 18 Nov: "Washougal" lost its w at 0.08 s; the name started 0.15-0.2 s earlier)
                t0, t1 = max(b0 - 0.1, t0 - lead), min(b1 + 0.1, t1 + TAIL_PAD)   # Whisper word ends run early: the tail needs room
                if t1 - t0 > 2.2:    # lost the anchors: the block's own stretch around the name's position, never the whole block
                    mid = t0 + (t1 - t0) * (p / max(1, len(stoks)))
                    t0, t1 = mid - 0.8, mid + 1.0
                toks = phones(load_audio(inp["audio"], t0, t1), device)
                pat = PATTERNS[nm]
                got, _ = find(pat["pass"], toks)
                soft, _ = find(pat["soft"], toks)
                verdict = "pass" if got else ("soft" if soft else "FAIL")
                heard_txt = " ".join(h["text"] for h in heard if t0 - 0.02 <= h["start"] and h["end"] <= t1 + 0.12)
                inst.append({"name": nm, "block": bi, "word": raw, "t_build": round(t0 + 0.08, 2), "t_cut": round(cut_time(t0 + 0.08), 2),
                             "window": [round(t0, 2), round(t1, 2)], "whisper_wrote": heard_txt,
                             "phones": got or soft or " ".join(toks), "all_phones": " ".join(toks), "verdict": verdict,
                             "respell": pmap[nm]})
        # ---- joins: title + name, first + last name
        for p in range(len(stoks) - 1):
            r1, n1, punct1 = stoks[p]
            r2, n2, _ = stoks[p + 1]
            if punct1 or not (r2[:1].isupper() and (r1[:1].isupper())):
                continue
            title = n1 in TITLES
            if not title and (p == 0 or stoks[p - 1][2]):
                continue                            # a sentence-initial word is not a first name by position
            if p in amap and (p + 1) in amap and amap[p + 1] == amap[p] + 1:
                e1, s2 = heard[amap[p]]["end"], heard[amap[p + 1]]["start"]
                g = energy_pause(inp["audio"], e1, s2)
                joins.append({"pair": re.sub(r"[^\w' ]", "", f"{r1} {r2}"), "kind": "title+name" if title else "first+last", "block": bi,
                              "t_build": round(e1, 2), "t_cut": round(cut_time(e1), 2), "gap_s": round(g, 3),
                              "whisper_gap_s": round(s2 - e1, 3), "flag": g > JOIN_GAP_MAX})
            elif title and (p + 1) in amap and amap[p + 1] > 0 and heard[amap[p + 1] - 1]["n"] in TITLES | set(ALIAS.values()):
                j = amap[p + 1]                      # Whisper wrote the title another way: its word sits right before the name
                e1, s2 = heard[j - 1]["end"], heard[j]["start"]
                g = energy_pause(inp["audio"], e1, s2)
                joins.append({"pair": re.sub(r"[^\w' ]", "", f"{r1} {r2}"), "kind": "title+name", "block": bi, "t_build": round(e1, 2),
                              "t_cut": round(cut_time(e1), 2), "gap_s": round(g, 3), "whisper_gap_s": round(s2 - e1, 3), "flag": g > JOIN_GAP_MAX})
    miss = sorted({x["block"] for x in inst if x["verdict"] == "FAIL"})
    refs = {nm: reference_phones(job, nm, device) for nm in sorted({x["name"] for x in inst})}
    res = {"job": os.path.basename(job), "vertical": vertical or None, "made": time.strftime("%Y-%m-%d %H:%M:%S"),
           "device": _MODEL[2] if _MODEL else device, "instances": inst, "miss_blocks": miss, "joins": joins,
           "join_flags": [j for j in joins if j["flag"]], "references": refs, "warnings": warns, "unpatterned": unpatterned,
           "patterns": {k: v["pass"] for k, v in PATTERNS.items()}}
    return res, None


def write_md(res, path):
    L = [f"# Name phonemes and joins: {res['job']}{' / ' + res['vertical'] if res['vertical'] else ''}", "",
         f"Made {res['made']} by studio/tools/name-phones.py (wav2vec2 espeak phoneme model, {res['device']}). Whisper is not an ear and neither "
         "is this: a pass means the sounds match the reference pattern, a FAIL gets that block re-voiced, and EVERY row is on Ty's listen list.", ""]
    for w in res["warnings"]:
        L.append(f"- WARNING: {w}")
    if res["warnings"]:
        L.append("")
    L += ["## Names (per instance)", "", "| name | block | build time | cut time | Whisper wrote | phonemes | verdict |", "|---|---|---|---|---|---|---|"]
    for x in res["instances"]:
        L.append(f"| {x['name']} (voiced \"{x['respell']}\") | {x['block']} | {mmss(x['t_build'])} | {mmss(x['t_cut'])} | {x['whisper_wrote'] or '-'} | {x['phones']} | **{x['verdict']}** |")
    if not res["instances"]:
        L.append("| (no respelled name in this text) | | | | | | |")
    L += ["", "Pass patterns: " + "; ".join(f"{k}: `{v}`" for k, v in res["patterns"].items()), "", "## References", ""]
    for nm, r in res["references"].items():
        L.append(f"- **{nm}**: {r['source']}")
        for c in r["clips"]:
            L.append(f"  - {c['clip']}: name phonemes `{c['name_phones'] or 'pattern not found in this clip'}` (whole clip: {c['all'][:120]})")
    L += ["", "## Name joins (title + name, first + last; limit 0.15 s)", "", "| pair | kind | block | build time | cut time | pause heard | Whisper word gap | |", "|---|---|---|---|---|---|---|---|"]
    for j in res["joins"]:
        L.append(f"| {j['pair']} | {j['kind']} | {j['block']} | {mmss(j['t_build'])} | {mmss(j['t_cut'])} | {j['gap_s']:.2f} s | {j['whisper_gap_s']:.2f} s | {'**FLAG, listen**' if j['flag'] else 'ok'} |")
    L += ["", "## Listen-list lines", ""] + [f"- {s}" for s in listen_lines(res)]
    open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def listen_lines(res):
    out = []
    for x in res["instances"]:
        out.append(f"{mmss(x['t_cut'])} (block {x['block']}, voiced build {mmss(x['t_build'])}): \"{x['name']}\" {x['verdict'].upper()} "
                   f"[{x['phones']}] (Whisper wrote \"{x['whisper_wrote'] or '?'}\")")
    for j in res["join_flags"]:
        out.append(f"{mmss(j['t_cut'])} (block {j['block']}): \"{j['pair']}\" has a {j['gap_s']:.2f} s gap inside the name (limit 0.15 s): listen")
    return out


# ------------------------------------------------------------------ rank names-pick variants
def rank(job, name, device, sentence=None):
    npj = os.path.join(job, "names-pick.json")
    ent = next((n for n in json.load(open(npj, encoding="utf-8"))["names"] if n["name"] == name), None)
    if not ent:
        sys.exit(f"{name} is not in names-pick.json")
    pat = PATTERNS[name]
    ref = reference_phones(job, name, device)
    ref_pats = [c["name_phones"].split() for c in ref["clips"] if c["name_phones"]] or [pat["ref_hint"].split()]
    rows = []
    for v in ent["variants"]:
        clip = os.path.join(job, v["clip"]) if not os.path.isabs(v["clip"]) else v["clip"]
        toks = phones(load_audio(clip), device)
        got, _ = find(pat["pass"], toks)
        soft, _ = find(pat["soft"], toks)
        d = min(best_sub_distance(rp, toks) for rp in ref_pats)
        rows.append({"id": v["id"], "respell": v["respell"], "phones": " ".join(toks), "pass": bool(got), "soft": bool(soft), "dist": round(d, 2),
                     "matched": got or soft or ""})
    rows.sort(key=lambda r: (not r["pass"], not r["soft"], r["dist"]))
    return {"name": name, "reference": ref, "ranked": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--vertical", default=None, help="short-N")
    ap.add_argument("--name", default="video-ours")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--tail-pad", type=float, default=None, help="seconds after the name window (default 0.22)")
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    ap.add_argument("--audio", default=None, help="check this audio (e.g. out/<name>-nomusic.mp4, the voice as delivered) instead of the voice-qc narration.wav, which a voice-fix does not rewrite (17 Nov)")
    ap.add_argument("--rank", default=None, help="a name in names-pick.json: rank its variants against the reference")
    a = ap.parse_args()
    job = os.path.abspath(a.job)
    if a.rank:
        r = rank(job, a.rank, a.device)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    if a.tail_pad is not None:
        globals()["TAIL_PAD"] = a.tail_pad
    if a.audio:
        os.environ["NAME_PHONES_AUDIO"] = os.path.abspath(a.audio)
    res, err = run_check(job, a.vertical, a.name, a.device)
    if err:
        print(f"name-phones: cannot run: {err}")
        return 2
    suffix = f"-{a.vertical}" if a.vertical else ""
    jp = a.json or os.path.join(job, f"name-phones{suffix}.json")
    mp = a.md or os.path.join(job, f"name-phones{suffix}.md")
    json.dump(res, open(jp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(res, mp)
    n_f = sum(1 for x in res["instances"] if x["verdict"] == "FAIL")
    n_s = sum(1 for x in res["instances"] if x["verdict"] == "soft")
    print(f"name-phones {a.vertical or a.name}: {len(res['instances'])} name instance(s): "
          f"{len(res['instances']) - n_f - n_s} pass, {n_s} soft, {n_f} FAIL; {len(res['join_flags'])} name join(s) over {JOIN_GAP_MAX} s of {len(res['joins'])}")
    for x in res["instances"]:
        print(f"  {x['verdict']:4s} {x['name']:12s} block {x['block']:>2} {mmss(x['t_build'])} [{x['phones']}] Whisper \"{x['whisper_wrote']}\"")
    for j in res["join_flags"]:
        print(f"  JOIN {j['pair']!r} block {j['block']} {mmss(j['t_build'])} gap {j['gap_s']:.2f} s")
    for w in res["warnings"]:
        print(f"  WARNING {w}")
    if res["miss_blocks"]:
        print("MISS blocks: " + ",".join(map(str, res["miss_blocks"])))
    print(f"wrote {jp} and {mp}")
    return 1 if res["miss_blocks"] else 0


if __name__ == "__main__":
    sys.exit(main())
