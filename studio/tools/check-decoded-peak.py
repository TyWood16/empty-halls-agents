#!/usr/bin/env python
"""check-decoded-peak.py: the "no crackle" gate (Eagle, 18 Nov 2026; Ty: "some of the voice are like staticy ... tis too loud").

Decodes the FINAL file's audio exactly as a player does (float, 48 kHz, stereo) and FAILS if
  1. any decoded sample is above -1.0 dBFS (the AAC encoder pushes a limiter's peaks back over full scale), or
  2. any 20 s stretch is more than 1.5 LU louder than the whole programme (a block mixed at the wrong level; the Cooper long's 5:45-6:03 sat 3 LU high).
  python studio/tools/check-decoded-peak.py FILE [FILE ...] [--record]     --record writes gate "decoded-peak" to the file's job gates.json (gates_ledger)
Note: measure STEREO. A mono fold-down with ffmpeg's -ac 1 adds the channels at 0.707 each, which shows a centred voice 3 dB too hot and false "overs".
Exit 1 on any FAIL."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import peaklib as P

PEAK_MAX = -1.0
WINDOW_S, WINDOW_OVER = 20.0, 1.5


def check(path):
    """(ok, problems, numbers)"""
    x = P.decode(path)
    pk = P.sample_peak_db(x)
    lufs = P.integrated_lufs(x)
    bad = []
    if pk > PEAK_MAX + 1e-6:
        import numpy as np
        i = int(np.abs(x).max(1).argmax())
        n_over = int((np.abs(x).max(1) > 10 ** (PEAK_MAX / 20)).sum())
        bad.append(f"decoded peak {pk:+.2f} dBFS at {int(i / P.SR // 60)}:{i / P.SR % 60:05.2f} (limit {PEAK_MAX:+.1f}); {n_over} samples over the limit")
    hot = [(t, v) for t, v in P.window_loudness(x, WINDOW_S, 1.0) if v - lufs > WINDOW_OVER]
    worst = None
    if hot:
        t0 = hot[0][0]
        t1 = hot[-1][0] + WINDOW_S
        worst = max(hot, key=lambda a: a[1])
        bad.append(f"{len(hot)} twenty-second stretches more than {WINDOW_OVER} LU above the programme ({lufs:.2f} LUFS): hottest {worst[1]:.2f} LUFS at {int(worst[0] // 60)}:{worst[0] % 60:04.1f} (+{worst[1] - lufs:.1f} LU); hot span about {int(t0 // 60)}:{t0 % 60:04.1f}-{int(t1 // 60)}:{t1 % 60:04.1f}")
    best = max(P.window_loudness(x, WINDOW_S, 1.0), key=lambda a: a[1]) if len(x) / P.SR >= WINDOW_S else (0, lufs)
    return not bad, bad, {"decoded_peak_dbfs": round(float(pk), 2), "lufs": round(float(lufs), 2), "hottest_20s_lufs": round(float(best[1]), 2), "hottest_20s_over_lu": round(float(best[1] - lufs), 2)}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    record = "--record" in sys.argv
    if not args:
        print(__doc__)
        sys.exit(2)
    rc = 0
    for f in args:
        ok, bad, nums = check(f)
        print(f"{'PASS' if ok else 'FAIL'}  {f}  {nums}")
        for b in bad:
            print("   - " + b)
        rc |= 0 if ok else 1
        if record:
            import gates_ledger as GL
            jd = GL.job_dir_of(f)
            if jd:
                GL.record(jd, os.path.relpath(os.path.abspath(f), jd).replace("\\", "/"), "decoded-peak", "PASS" if ok else "FAIL", "; ".join(bad) or str(nums))
            else:
                print("   (no job folder found; not recorded)")
    sys.exit(rc)


if __name__ == "__main__":
    main()
