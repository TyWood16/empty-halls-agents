#!/usr/bin/env python3
"""check-voice-scratch.py: a measured "scratchy voice" gate (Chip, 18 Nov 2026; Ty: "the voice has like scratching on some parts").

Why: Ty's scratch at Cooper 2:46 ("ever") passed every gate, because no gate looked at what the chain does to the voice. Two signatures, both measured per 10 ms frame:
  1. CODEC DAMAGE (needs the lossless takes): the 2-8 kHz band of the shipped voice against the same moment of the delivered take (voice/NNN-*.dl.wav), after best-fit gain.
     Band SNR under -4 dB for 30-200 ms inside loud speech = the codec replaced the take's texture with noise (the take is matched first; retaken spans, where the take and the file differ, are skipped).
     (18 Nov, Chip: a frame needs the take's own 2-8 kHz level above -65 dB to count; env EH_SCRATCH_BAND_FLOOR changes it.)
     Cooper v3.4: median 12-14 dB, 40 events under -1 dB, 30 under -4 dB (worst -14.5 dB). One AAC generation on the same material: median 29-32 dB.
  2. HF BURST (no reference needed): a loud, voiced 30 ms+ stretch whose 9-16 kHz energy is within 8 dB of its 80-1500 Hz energy (a healthy voiced frame sits near -20 dB).
     The take itself has these (ElevenLabs v3, also in pcm output); a burst is only a problem when it lands with a damage event (the 5 spots of Cooper: 0:42, 2:46, 2:56, 7:36, 8:34).
FAIL (exit 1) when any damage event is at or under -4 dB SNR, or any burst coincides with a damage event under -1 dB. Bursts alone are listed (warn).

  python studio/tools/check-voice-scratch.py JOB [--voice work/pro/voice48.wav] [--blocks timeline.json] [--json out.json] [--audio FINAL.mp4] [--record FINAL.mp4]
The voice stem must be 48 kHz and share the narration timeline (blocks[i].start); work/pro/voice48.wav does. Heavy parts use numpy/scipy only; ffmpeg decodes."""
import argparse, glob, json, os, subprocess, sys
import numpy as np
from scipy import signal

SR = 48000
SOS_BP = signal.butter(4, [2000, 8000], "bp", fs=SR, output="sos")
SOS_LF = signal.butter(4, 1000, "lp", fs=SR, output="sos")
BAND_FLOOR_DB = float(os.environ.get("EH_SCRATCH_BAND_FLOOR", "-65"))   # the take's own 2-8 kHz level a frame needs before a bad SNR counts: under -65 dB the band is empty (a word onset) and a music transient there is not a voice scratch (Wanderer 0:33.98 -73 dB, 4:43.06 -71 dB; the real Cooper v3.4 events sit at -25 to -61 dB)
FAIL_SNR, WARN_SNR, SEAM_SNR = -4.0, -1.0, -15.0   # under SEAM_SNR the two signals are not a copy and its noise any more (an SFX hit, an edit seam): listed as a warning, not counted as codec damage


def rd(path, ss=None, t=None):
    cmd = ["ffmpeg", "-v", "error"] + (["-ss", str(ss)] if ss is not None else []) + (["-t", str(t)] if t else []) + ["-i", path, "-f", "f32le", "-ar", str(SR), "-ac", "1", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True).stdout, np.float32).copy()


def ncorr(x, y):
    d = np.sqrt((x * x).sum() * (y * y).sum())
    return float((x * y).sum() / d) if d > 0 else 0.0


def frames(x, win, hop):
    n = 1 + max(0, (len(x) - win) // hop)
    return x[np.arange(win)[None, :] + hop * np.arange(n)[:, None]]


def burst_frames(x, win=1440, hop=480):
    fr = np.fft.rfftfreq(win, 1 / SR)
    F = frames(x, win, hop)
    rms = 10 * np.log10((F ** 2).mean(1) + 1e-12)
    P = np.abs(np.fft.rfft(F * np.hanning(win), axis=1)) ** 2 + 1e-14
    R = 10 * np.log10(P[:, (fr >= 9000) & (fr < 16000)].sum(1) / P[:, (fr >= 80) & (fr < 1500)].sum(1))
    lf = frames(signal.sosfilt(SOS_LF, x), win, hop)
    lf = lf - lf.mean(1, keepdims=True)
    Z = np.fft.rfft(lf, 2 * win, axis=1)
    ac = np.fft.irfft(Z * np.conj(Z), axis=1)[:, : win // 2]
    ac = ac / (ac[:, :1] + 1e-12)
    pk = ac[:, int(SR / 400): int(SR / 60)].max(1)
    t = (np.arange(len(rms)) * hop + win / 2) / SR
    return t, rms, R, pk


def runs(mask, gap=2, min_frames=3):
    idx = np.where(mask)[0]
    if not len(idx):
        return []
    out, s, p = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - p > gap:
            out.append((s, p)); s = i
        p = i
    out.append((s, p))
    return [(a, b) for a, b in out if b - a + 1 >= min_frames]


def matched_take(v, d, cands):
    """best delivered take for a block: refine its lag against the voice stem and return (file, take aligned to block start)."""
    best = None
    for f in cands:
        x0 = rd(f)
        mid = int(len(x0) * 0.55)
        seg = x0[mid: mid + SR * 3]
        lo = max(0, mid - SR)
        if len(v[lo: mid + SR * 5]) < len(seg) or len(seg) < SR:      # Chip 19 Nov 2026: a candidate take longer than the block (an older take of the same number) cannot be aligned: skipped, not a crash
            continue
        cc = signal.correlate(v[lo: mid + SR * 5], seg, mode="valid", method="fft")
        k = int(cc.argmax()) + lo - mid
        x = x0[-k:] if k < 0 else np.concatenate([np.zeros(k, np.float32), x0])
        n = min(len(x), len(v))
        sc = np.mean([ncorr(x[i: i + SR // 2], v[i: i + SR // 2]) > 0.8 for i in range(0, n - SR // 2, SR // 4)]) if n > SR else 0
        if best is None or sc > best[0]:
            best = (sc, f, x)
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--voice", default="work/pro/voice48.wav")
    ap.add_argument("--blocks", default="out/video-ours.timeline.json")
    ap.add_argument("--json")
    ap.add_argument("--audio", help="check the audio of a finished file (mp4/wav, music included) instead of the voice stem; the per-frame gain fit absorbs level and the 3.75 ms master delay")
    ap.add_argument("--record", help="write gate 'voice-scratch' for this file (path under the job) to JOB/gates.json")
    a = ap.parse_args()
    job = a.job if os.path.isabs(a.job) else os.path.join("<STUDIO_ROOT>/jobs", a.job)
    T = json.load(open(os.path.join(job, a.blocks), encoding="utf8"))
    V = rd(os.path.join(job, a.audio if a.audio else a.voice))
    W, H = int(0.03 * SR), int(0.01 * SR)
    damage = []
    for bi, b in enumerate(T["blocks"]):
        s, d = float(b["start"]), float(b["dur"])
        if d <= 0.1:
            continue                                # an empty block (a cut block kept as a zero-length placeholder so take numbers still match): nothing to compare
        cands = glob.glob(os.path.join(job, "voice", f"{bi:03d}-*.dl.wav"))
        if not cands:
            continue
        v = V[int(round(s * SR)): int(round(s * SR)) + int(d * SR) + SR // 2]
        m = matched_take(v, d, cands)
        if m is None or m[0] < 0.3:
            continue
        _, f, x = m
        n = min(len(x), len(v))
        FX, FV, FR = frames(signal.sosfilt(SOS_BP, x[:n]), W, H), frames(signal.sosfilt(SOS_BP, v[:n]), W, H), frames(x[:n], W, H)
        g = (FX * FV).sum(1) / ((FX * FX).sum(1) + 1e-12)
        snr = 10 * np.log10(((g[:, None] * FX) ** 2).sum(1) / (((FV - g[:, None] * FX) ** 2).sum(1) + 1e-14) + 1e-12)
        nc = (FX * FV).sum(1) / np.sqrt((FX * FX).sum(1) * (FV * FV).sum(1) + 1e-18)
        rms = 20 * np.log10(FR.std(1) + 1e-9)
        bandlvl = 20 * np.log10(FX.std(1) + 1e-9)       # the take's own 2-8 kHz level in the frame
        for i, j in runs((snr < WARN_SNR) & (rms > -26) & (bandlvl > BAND_FLOOR_DB), gap=1, min_frames=3):
            pre, post = nc[max(0, i - 20): max(0, i - 3)], nc[j + 4: j + 21]
            if (j - i + 1) <= 20 and len(pre) > 5 and len(post) > 5 and np.median(pre) > 0.9 and np.median(post) > 0.9:   # inside matched speech, not a retaken span
                damage.append(dict(t0=round(s + i * 0.01 + 0.015, 2), ms=int((j - i + 1) * 10), snr_db=round(float(snr[i: j + 1].min()), 1), band_db=round(float(bandlvl[i: j + 1].max()), 1), block=bi, take=os.path.basename(f)[:14]))
    t, rms, R, pk = burst_frames(V)
    bursts = [dict(t0=round(float(t[a]), 2), t1=round(float(t[b]), 2), ms=int((b - a + 1) * 10), R_mean_db=round(float(R[a: b + 1].mean()), 1)) for a, b in runs((R > -8) & (pk > 0.5) & (rms > -26), gap=2, min_frames=3)]
    seams = [dd for dd in damage if dd["snr_db"] <= SEAM_SNR]
    damage = [dd for dd in damage if dd["snr_db"] > SEAM_SNR]
    both = [dd for dd in damage if any(bb["t0"] < dd["t0"] + dd["ms"] / 1000 + 0.06 and bb["t1"] > dd["t0"] - 0.06 for bb in bursts)]
    fails = [dd for dd in damage if dd["snr_db"] <= FAIL_SNR]
    res = dict(seams_warn=seams, damage_events=len(damage), damage_fail=len(fails), bursts=len(bursts), both=both, worst=sorted(damage, key=lambda d: d["snr_db"])[:15], pass_=not fails and not both)
    print(f"damage events (2-8 kHz band SNR under {WARN_SNR} dB vs the delivered take): {len(damage)}; at or under {FAIL_SNR} dB: {len(fails)}; HF bursts: {len(bursts)}; bursts that coincide with damage: {len(both)}")
    for d in sorted(damage, key=lambda d: d["snr_db"])[:15]:
        print(f"  {int(d['t0'] // 60)}:{d['t0'] % 60:05.2f}  {d['ms']} ms  {d['snr_db']} dB  band {d.get('band_db')} dB  block {d['block']}")
    for d in seams:
        print(f"  WARN not codec (SNR <= {SEAM_SNR} dB: an SFX hit or an edit seam, check by ear) {int(d['t0'] // 60)}:{d['t0'] % 60:05.2f}  {d['ms']} ms  {d['snr_db']} dB  block {d['block']}")
    print("PASS" if res["pass_"] else "FAIL: the voice has scratch-type damage (re-master the voice from the lossless takes, see the Cooper scratch note)")
    if a.json:
        json.dump(res, open(a.json, "w"), indent=1)
    if a.record:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import gates_ledger as GL
        GL.record(job, a.record, "voice-scratch", "PASS" if res["pass_"] else "FAIL", f"{len(damage)} damage events ({len(fails)} at or under {FAIL_SNR} dB), {len(bursts)} HF bursts, {len(both)} coinciding")
    return 0 if res["pass_"] else 1


if __name__ == "__main__":
    sys.exit(main())
