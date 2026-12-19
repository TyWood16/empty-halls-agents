#!/usr/bin/env python3
"""check-audio-regress.py: whole-file audio regression gate (Chip, 19 Nov 2026).

Why (Ty, 19 Nov, on Cooper v3.5t: "the new cooper audio added the tes in paracuts back into the video so i cut it again, did it take out any of our other edits?"):
the lossless rebuild picked its take per half second by correlation, its own check sampled three 20 s spans, and two old fixes (3:14 "a place for it, a place
for it", 4:38 "current, and rivers") plus Ty's stray-"ts" cut came back unnoticed. Any audio rebuild of a long file must keep every earlier fix.

It compares a NEW file against a REFERENCE (the last approved or shown version) over the WHOLE narration:
  1. a 0.25 s scan of the decoded audio (16 kHz mono, aligned to the reference by cross-correlation): a window differs when its correlation is under 0.80 while
     the sound is above -40 dBFS and the residual is within 12 dB of the window, when its level differs by 2 dB or more, or when the new file has 4 kHz+ sound at least
     6 dB above the reference and above -48 dBFS (a stray hiss between sentences, "ts"); small quiet differences (the burst tamer, a seam) are listed as notes, not failures;
  2. a Whisper word diff of the full narration (faster-whisper small.en, CPU int8, numpy audio: the av package rejects the file path with a metadata_errors TypeError).
Every differing span and word is listed. It FAILS (exit 1) on any difference that no allow-list entry covers. An allow entry is an intended change:
  {"allow": [{"label": "stray ts after parachutes removed", "t0": 79.55, "t1": 80.2, "why": "Ty 17 Nov cut"}]}   (times in the NEW file; spans and words within 0.15 s count)
Allow entries that match nothing are listed as warnings (an intended fix that did not show up).

  python studio/tools/check-audio-regress.py JOB REFERENCE NEW [--allow allow.json] [--json report.json] [--record] [--no-whisper] [--cache DIR]
REFERENCE / NEW: files (mp4, wav) or paths relative to the job. --record writes gate "audio-regress" for NEW in JOB/gates.json (gates_ledger).
Required by gates_ledger on every versioned long file an audio rebuild makes (pro-long-v*.mp4, evidence-long-v*.mp4), recorded with --record."""
import argparse, difflib, hashlib, json, os, re, subprocess, sys
import numpy as np
from scipy import signal

SR = 16000
WIN = int(0.25 * SR)
PAD = 0.15
SOS_HP = signal.butter(4, 4000, "hp", fs=SR, output="sos")


LOCAL = 0        # --local-lag in samples (0 = off: one global lag)
SHIFTED = []     # (t, ms) windows matched only after a local re-fit; listed in the report
AF = None        # optional ffmpeg audio filter applied to both files before comparing (set by --bandpass)


def rd(path, ss=0.0):
    """decode to 16 kHz mono; ss = start second, cut by ffmpeg BEFORE resampling (cutting the 16 kHz array at int(ss*16000) leaves a sub-sample offset that wrecks the correlation of sibilant windows: 1 sample at 16 kHz turns corr 0.72 into -0.82)"""
    r = subprocess.run(["ffmpeg", "-v", "error"] + (["-ss", f"{ss:.6f}"] if ss else []) + ["-i", path] + (["-af", AF] if AF else []) + ["-f", "f32le", "-ar", str(SR), "-ac", "1", "-"], capture_output=True)
    if r.returncode or not r.stdout:
        sys.exit(f"cannot decode {path}: {r.stderr.decode(errors='replace')[:200]}")
    return np.frombuffer(r.stdout, np.float32).copy()


def db(x):
    return 20 * np.log10(float(np.sqrt((x.astype(np.float64) ** 2).mean())) + 1e-9)


def align(ref, new):
    """global lag (samples; new[i + lag] ~ ref[i]) from the loudest 20 s of the reference."""
    n = 20 * SR
    c = np.concatenate([[0], np.cumsum(ref.astype(np.float64) ** 2)])
    starts = np.arange(0, len(ref) - n, SR)
    s = int(starts[int((c[starts + n] - c[starts]).argmax())])
    x = ref[s:s + n]; lo = max(0, s - 2 * SR)
    y = new[lo:s + n + 2 * SR]
    cc = signal.correlate(y, x, mode="valid", method="fft")
    return int(cc.argmax()) + lo - s


def scan(ref, new):
    lag = align(ref, new)
    if lag > 0:
        new = new[lag:]
    elif lag < 0:
        ref = ref[-lag:]
    n = min(len(ref), len(new)); ref, new = ref[:n], new[:n]
    spans = []; notes = []; wins = []
    for i in range(0, n - WIN, WIN):
        a, b = ref[i:i + WIN], new[i:i + WIN]
        c0 = float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-12))
        if LOCAL and c0 < 0.80:                         # only a window that fails at the global lag; --local-lag: re-fit this window by whole samples within +-LOCAL (a rebuild whose segments sit 1 ms apart)
            best = (-2.0, 0)
            for d in range(-LOCAL, LOCAL + 1):
                if i + d < 0 or i + d + WIN > len(new): continue
                bb = new[i + d:i + d + WIN]
                cc = float((a * bb).sum() / (np.sqrt((a * a).sum() * (bb * bb).sum()) + 1e-12))
                if cc > best[0]: best = (cc, d)
            if best[1]:
                b = new[i + best[1]:i + best[1] + WIN]; SHIFTED.append((i / SR, best[1] * 1000 / SR))
        ra, rb = db(a), db(b); rr = db(b - a)
        c = float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-12))
        why = None; note = None
        wins.append((i / SR, c, max(ra, rb)))
        hf = lambda x: db(signal.sosfilt(SOS_HP, x))
        if max(ra, rb) > -40 and c < 0.80 and rr > ra - 12:
            why = f"different sound (corr {c:.2f}, residual {rr - ra:+.0f} dB)"
        elif max(ra, rb) > -40 and abs(ra - rb) >= 2.0:
            why = f"level {rb - ra:+.1f} dB"
        elif hf(b) > -48 and hf(b) - hf(a) >= 6.0:
            why = f"extra high-frequency sound (hiss/ts): 4 kHz+ {hf(a):.0f} -> {hf(b):.0f} dBFS"
        elif rr > -45 and rr > ra - 7.5 and c < 0.97:
            note = f"minor: quiet sound differs (residual {rr:.0f} dBFS vs {ra:.0f}, corr {c:.2f})"
        if note:
            notes.append((i / SR, note))
        if why:
            t = i / SR
            if spans and t - spans[-1]["t1"] <= 0.3:
                spans[-1]["t1"] = t + 0.25; spans[-1]["why"].append(why)
            else:
                spans.append(dict(t0=t, t1=t + 0.25, why=[why]))
    return spans, lag / SR, notes, wins


def transcribe(audio, tag, cache):
    path = os.path.join(cache, f"words-{tag}.json")
    if os.path.exists(path):
        return json.load(open(path, encoding="utf8"))
    from faster_whisper import WhisperModel
    m = WhisperModel("small.en", device="cpu", compute_type="int8")
    segs, _ = m.transcribe(audio, word_timestamps=True, beam_size=5, language="en", condition_on_previous_text=False)
    words = [dict(w=w.word.strip(), s=round(w.start, 3), e=round(w.end, 3)) for sg in segs for w in sg.words]
    os.makedirs(cache, exist_ok=True)
    json.dump(words, open(path, "w", encoding="utf8"))
    return words


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def word_diff(wr, wn):
    A = [norm(x["w"]) for x in wr]; B = [norm(x["w"]) for x in wn]
    out = []
    for op, i0, i1, j0, j1 in difflib.SequenceMatcher(None, A, B, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        ref_t = (wr[i0]["s"], wr[i1 - 1]["e"]) if i1 > i0 else None
        new_t = (wn[j0]["s"], wn[j1 - 1]["e"]) if j1 > j0 else None
        near = new_t or ((wn[min(j0, len(wn) - 1)]["s"],) * 2)
        out.append(dict(op=op, ref=" ".join(x["w"] for x in wr[i0:i1]), new=" ".join(x["w"] for x in wn[j0:j1]), ref_t=ref_t, new_t=new_t, t=near))
    return out


def audio_same(wins, t0, t1, thr=0.90):
    """True when the decoded audio of the two files is the same sound over [t0, t1] (every loud 0.25 s window overlapping it correlates at thr or better):
    a word difference there is Whisper's own wobble between two encodes of one sound (DB / D.B., 20 / 20s, a last word dropped), not a different recording."""
    ov = [(c, lv) for t, c, lv in wins if t + 0.25 >= t0 - 0.05 and t <= t1 + 0.05]
    return bool(ov) and all(c >= thr or lv < -40 for c, lv in ov)


def covered(allow, t0, t1):
    hits = [k for k, a in enumerate(allow) if t1 >= a["t0"] - PAD and t0 <= a["t1"] + PAD]
    return hits


def tc(t):
    return f"{int(t // 60)}:{t % 60:05.2f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job"); ap.add_argument("reference"); ap.add_argument("new")
    ap.add_argument("--allow"); ap.add_argument("--json"); ap.add_argument("--record", action="store_true")
    ap.add_argument("--no-whisper", action="store_true"); ap.add_argument("--cache")
    ap.add_argument("--bandpass", nargs=2, type=float, metavar=("LO", "HI"), help="compare only this band (Hz) of both files, e.g. 300 3400: the voice without the drone bed. Needed when the bed moved against the voice (a timeline shift: the bed is continuous, its phase moves)")
    ap.add_argument("--record-as", metavar="FILE", help="with --record: write the gate for FILE (the delivered file) instead of NEW, when NEW is a stem or other stand-in (the method goes into the details)")
    ap.add_argument("--method", default="", help="plain statement of what was compared, stored in the ledger details")
    ap.add_argument("--local-lag-ms", type=float, default=0.0, help="re-fit each 0.25 s window by whole samples within +-this many ms (max 3) after the global lag. For a rebuild whose segments landed a sample-rounded 1 ms apart (Ace 23 Nov, a kidnapping case: 266.000 vs 266.998 ms). Different sound still fails: no shift of a few ms makes other words correlate. Every re-fitted window is listed and the method is stored in the ledger")
    ap.add_argument("--ref-start", type=float, default=0.0, help="compare the reference from this second on (a rebuild that cut or added the opening: the old file from where its kept material starts)")
    ap.add_argument("--new-start", type=float, default=0.0, help="compare the new file from this second on (e.g. after a new pre-roll); the part before is new material and is not compared. Allow-list times stay in NEW-file seconds")
    a = ap.parse_args()
    job = os.path.abspath(a.job)
    P = lambda p: p if os.path.isabs(p) or os.path.exists(p) else os.path.join(job, p)
    ref_p, new_p = P(a.reference), P(a.new)
    allow = json.load(open(a.allow, encoding="utf8"))["allow"] if a.allow else []
    for e in allow:
        e.setdefault("label", "intended change"); e["_used"] = False
    cache = a.cache or os.path.join(job, "work", "audio-regress-cache")
    global AF, LOCAL
    if a.local_lag_ms:
        LOCAL = int(round(min(a.local_lag_ms, 3.0) * SR / 1000))
    if a.bandpass:
        AF = f"highpass=f={a.bandpass[0]:g},lowpass=f={a.bandpass[1]:g}"
    TOFF = a.new_start
    ref, new = rd(ref_p, a.ref_start), rd(new_p, a.new_start)
    for e in allow:
        e["t0"] -= TOFF; e["t1"] -= TOFF               # internal clock = compared part; shown times add TOFF back
    if TOFF or a.ref_start:
        print(f"comparing the reference from {a.ref_start:.3f} s with the new file from {a.new_start:.3f} s (the new file's first {a.new_start:.3f} s are new material, not compared)")
    print(f"reference {os.path.basename(ref_p)} ({len(ref) / SR:.1f} s)  new {os.path.basename(new_p)} ({len(new) / SR:.1f} s)")
    spans, lag, notes, wins = scan(ref, new)
    print(f"0.25 s scan: lag {lag * 1000:+.2f} ms, {len(spans)} differing span(s)")
    if LOCAL:
        ms = sorted({round(m, 3) for _, m in SHIFTED})
        print(f"  local re-fit (+-{LOCAL * 1000 / SR:g} ms): {len(SHIFTED)} window(s) matched at a local shift {ms} ms" + (f", {tc(SHIFTED[0][0] + TOFF)} to {tc(SHIFTED[-1][0] + TOFF)}" if SHIFTED else ""))
        a.method = (a.method + "; " if a.method else "") + f"local re-fit +-{LOCAL * 1000 / SR:g} ms ({len(SHIFTED)} windows re-fitted, shifts {ms} ms)"
    bad = []
    for s in spans:
        hit = covered(allow, s["t0"], s["t1"])
        for k in hit: allow[k]["_used"] = True
        s["allowed"] = [allow[k]["label"] for k in hit]
        print(f"  {'ALLOWED' if hit else 'DIFF   '} {tc(s['t0'] + TOFF)}-{tc(s['t1'] + TOFF)}  {'; '.join(sorted(set(s['why'])))}" + (f"   [{', '.join(s['allowed'])}]" if hit else ""))
        if not hit: bad.append(s)
    if notes:
        for t, _ in notes:
            for k in covered(allow, t, t + 0.25):
                allow[k]["_used"] = True                    # a quiet intended change (a hiss removed) shows up as a note
        print(f"  ({len(notes)} minor quiet-sound note(s), listed not failed: " + ", ".join(tc(t + TOFF) + ("*" if covered(allow, t, t + 0.25) else "") for t, _ in notes) + "; * = inside an allowed change)")
    wd = []
    if not a.no_whisper:
        def key(p):
            st = os.stat(p); return hashlib.sha1(f"{os.path.abspath(p)}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:12]
        print("Whisper small.en (CPU int8) on the full narration, both files ...", flush=True)
        wr = transcribe(ref, key(ref_p) + f"-{a.ref_start:g}-{AF}", cache); wn = transcribe(new, key(new_p) + f"-{a.new_start:g}-{AF}", cache)
        wd = word_diff(wr, wn)
        print(f"word diff: {len(wr)} reference words, {len(wn)} new words, {len(wd)} raw difference(s) (a difference where the audio itself is the same sound counts as Whisper wobble: listed, not failed)")
        noise = []
        for d in wd:
            t0, t1 = (d["new_t"] or d["ref_t"] or d["t"])[0], (d["new_t"] or d["ref_t"] or d["t"])[-1]
            ts = [t for t in (d["new_t"], d["ref_t"]) if t]
            same_text = re.sub(r"[^a-z0-9]", "", d["ref"].lower()) == re.sub(r"[^a-z0-9]", "", d["new"].lower())
            lo = min(t[0] for t in ts) if ts else t0; hi = max(t[1] for t in ts) if ts else t1
            if same_text or audio_same(wins, lo, hi):
                d["allowed"] = ["asr wobble"]; d["asr_wobble"] = True; noise.append(d); continue
            hit = sorted({k for t in ts for k in covered(allow, t[0], t[1])} or covered(allow, d["t"][0], d["t"][-1]))
            for k in hit: allow[k]["_used"] = True
            d["allowed"] = [allow[k]["label"] for k in hit]
            print(f"  {'ALLOWED' if hit else 'DIFF   '} {tc(t0 + TOFF)}  {d['op']}: ref \"{d['ref']}\" -> new \"{d['new']}\"" + (f"   [{', '.join(d['allowed'])}]" if hit else ""))
            if not hit: bad.append(d)
    if not a.no_whisper and noise:
        print(f"  ({len(noise)} Whisper wobble item(s), audio identical there: " + "; ".join(f"{tc((d['new_t'] or d['ref_t'] or d['t'])[0] + TOFF)} \"{d['ref']}\"/\"{d['new']}\"" for d in noise) + ")")
    unused = [e["label"] for e in allow if not e["_used"]]
    for u in unused:
        print(f"  WARNING allowed change never showed up: {u}")
    ok = not bad
    summary = f"{len(spans)} scan span(s), {len([d for d in wd if not d.get('asr_wobble')])} real word difference(s) ({len([d for d in wd if d.get('asr_wobble')])} Whisper wobble), {len(bad)} not allowed" + (f", {len(unused)} allowed change(s) not seen" if unused else "")
    print(("PASS" if ok else "FAIL") + ": " + summary)
    if a.json:
        json.dump(dict(reference=ref_p, new=new_p, lag_s=lag, spans=spans, words=wd, unused_allow=unused, result="PASS" if ok else "FAIL"), open(a.json, "w", encoding="utf8"), indent=1, default=str)
    if a.record:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import gates_ledger as GL
        GL.record(job, P(a.record_as) if a.record_as else new_p, "audio-regress", "PASS" if ok else "FAIL", (a.method + " | " if a.method else "") + f"vs {os.path.basename(ref_p)}: {summary}", extra={"reference": os.path.basename(ref_p), "compared": os.path.basename(new_p)})
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
