"""Mix the generated background bed (studio/tools/music.py) under finished Shorts, finishing at -16 LUFS.

  python -I studio/tools/short-music.py <job dir> short-2 short-4 ... [--mood drone]

For each out/short-N.mp4: the music-free copy is kept as out/short-N-nomusic.mp4, the bed is built in
<job>/voice/bed-short-N.wav (never out/music-*.wav, which belongs to the long video), and out/short-N.mp4 is
replaced by the mixed version. Own generated bed, no license needed.
Safe to re-run (12 Nov 2026): a Short is mixed once from its measured music-free voice; a file that already has
music is never mixed again (music.py clean_source); --again re-mixes from the clean copy.
"""
import json
import os
import re
import subprocess
import sys

# Ty, 11 Nov 2026: "my PC is so laggy rn". Heavy team jobs run at below-normal priority on Windows; every ffmpeg,
# Whisper and voice process started from here inherits it, so Ty's own apps always come first.
if os.name == "nt":
    try:
        import ctypes
        (lambda k: (setattr(k.GetCurrentProcess, 'restype', ctypes.c_void_p), setattr(k.SetPriorityClass, 'argtypes', [ctypes.c_void_p, ctypes.c_uint32]), k.SetPriorityClass(k.GetCurrentProcess(), 0x00004000)))(ctypes.windll.kernel32)  # BELOW_NORMAL
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import music as M  # noqa: E402


def dip_windows(job, name):
    """Windows where the bed drops out completely (Loop's ad-safe rule for The Perfect Neighbor: one beat of silence at the shot).
    <job>/music-dips.json: {"short-3": [{"from": ["one", "shot"], "to": "door", "lead": 0.3, "tail": 0.7}]}. The words are found
    in out/shots-<name>/words.json (the Whisper word times faceless.py saved while captioning), so the window follows the voice."""
    p = os.path.join(job, "music-dips.json")
    if not os.path.exists(p):
        return []
    spec = json.load(open(p, encoding="utf-8")).get(name, [])
    wj = os.path.join(job, "out", "shots-" + name, "words.json")
    if not spec or not os.path.exists(wj):
        return []
    norm = lambda x: re.sub(r"[^a-z0-9]", "", str(x).lower())
    words = [w for w in json.load(open(wj, encoding="utf-8")).get("words", []) if w.get("type", "word") == "word"]
    toks = [norm(w["text"]) for w in words]
    out = []
    for d in spec:
        seq = [norm(x) for x in d["from"]]
        for i in range(len(toks) - len(seq) + 1):
            if toks[i:i + len(seq)] == seq:
                j = next((k for k in range(i + len(seq) - 1, len(toks)) if toks[k] == norm(d["to"])), None)
                if j is not None:
                    out.append((max(0.0, words[i]["start"] - d.get("lead", 0.3)), words[j]["end"] + d.get("tail", 0.7)))
                break
    return out


def apply_dips(bed, dips, fade=0.25):
    """Silence the bed inside each (a, b) window with short fades, in place."""
    if not dips:
        return
    expr = "1"
    for a, b in dips:
        expr = (f"if(lt(t,{a - fade:.3f}),{expr},if(lt(t,{a:.3f}),1-(t-{a - fade:.3f})/{fade},"
                f"if(lt(t,{b:.3f}),0,if(lt(t,{b + 0.5:.3f}),(t-{b:.3f})/0.5,1))))")
    tmp = bed + ".dip.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", bed, "-af", f"volume='{expr}':eval=frame", tmp], check=True)
    os.replace(tmp, bed)

args = sys.argv[1:]
mood = "drone"
if "--mood" in args:
    i = args.index("--mood")
    mood = args[i + 1]
    del args[i:i + 2]
again = "--again" in args
if again:
    args.remove("--again")
job, shorts = os.path.abspath(args[0]), args[1:]
outd = os.path.join(job, "out")
for s in shorts:
    # Music exactly once (12 Nov 2026). The old rule "short-N.mp4 newer than the clean copy = fresh render" made a
    # second run move the MIXED file over the clean copy and mix the bed onto itself. Now the files are measured:
    # a music-free short-N.mp4 becomes the clean copy; a mixed one is never a source (music.py clean_source).
    tlp = os.path.join(outd, s + ".timeline.json")
    total = json.load(open(tlp, encoding="utf-8")).get("total") if os.path.exists(tlp) else None
    src, out = M.clean_source(outd, s, total)
    dips = dip_windows(job, s)
    extra = [[round(a, 2), round(b, 2)] for a, b in dips] or None
    if not again and M.already_mixed(outd, s, src, out, mood, -22.0, extra):
        print(s, "already mixed once from this exact voice: nothing to do")
        continue
    bed = os.path.join(job, "voice", f"bed-{s}.wav")
    M.make_bed(M.dur(src) + 0.5, mood, [], bed)
    apply_dips(bed, dips)
    if dips:
        print(s, "bed silent at", [(round(a, 2), round(b, 2)) for a, b in dips])
    M.mix(src, bed, out, 0, None, -22.0)
    M.tag_music(out, mood, src)
    M.note_mixed(outd, s, src, out, mood, -22.0, extra)
    print(s, "-> mixed with", mood)
