"""check-srt-overlap.py: no two caption cues on screen at once, and no cue longer than MAX_S.

Ace, 20 Nov 2026 (Marshal, Gilgo fix20 item 2): the narrator cue "and appeared to mouth the word yes."
ran 502.97-519.26 (16.3 s) on top of the judge's subtitles, and it had already shipped to Ty once.

Usage:
  python check-srt-overlap.py FILE.srt [FILE2.srt ...] [--max 7.0] [--json]
Exit 0 = PASS, 1 = FAIL. Checks every file given (pass the .es/.pt/.hi tracks too).
"""
import argparse
import json
import re
import sys

TS = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
OVERLAP_TOL = 0.04  # about one frame at 25-30 fps


def secs(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")[:3]) / 1000.0


def read_cues(path):
    cues = []
    blocks = re.split(r"\r?\n\s*\r?\n", open(path, encoding="utf-8-sig").read().strip())
    for b in blocks:
        lines = [l for l in b.splitlines() if l.strip()]
        for i, l in enumerate(lines):
            m = TS.search(l)
            if m:
                g = m.groups()
                cues.append({"n": lines[0].strip() if i else "?", "t0": secs(*g[:4]), "t1": secs(*g[4:]),
                             "text": " / ".join(lines[i + 1:])[:90]})
                break
    return cues


def check(path, max_s):
    cues = sorted(read_cues(path), key=lambda c: c["t0"])
    fails = []
    for c in cues:
        if c["t1"] - c["t0"] > max_s:
            fails.append({"kind": "long", "cue": c["n"], "t0": c["t0"], "t1": c["t1"],
                          "dur": round(c["t1"] - c["t0"], 2), "text": c["text"]})
    for a, b in zip(cues, cues[1:]):
        if b["t0"] < a["t1"] - OVERLAP_TOL:
            fails.append({"kind": "overlap", "cue": a["n"], "next": b["n"], "t0": a["t0"], "t1": a["t1"],
                          "next_t0": b["t0"], "over": round(a["t1"] - b["t0"], 2), "text": a["text"], "next_text": b["text"]})
    return {"file": path, "cues": len(cues), "fails": fails, "status": "FAIL" if fails else "PASS"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--max", type=float, default=7.0)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    res = [check(f, a.max) for f in a.files]
    if a.json:
        print(json.dumps(res, indent=1, ensure_ascii=False))
    else:
        for r in res:
            print(f"{r['status']}  {r['file']}  ({r['cues']} cues, {len(r['fails'])} problems)")
            for f in r["fails"][:40]:
                if f["kind"] == "long":
                    print(f"  LONG    cue {f['cue']} {f['t0']:.2f}-{f['t1']:.2f} ({f['dur']} s > {a.max}): {f['text']}")
                else:
                    print(f"  OVERLAP cue {f['cue']} ends {f['t1']:.2f}, cue {f['next']} starts {f['next_t0']:.2f} ({f['over']} s): {f['text']} || {f['next_text']}")
    sys.exit(1 if any(r["status"] == "FAIL" for r in res) else 0)


if __name__ == "__main__":
    main()
