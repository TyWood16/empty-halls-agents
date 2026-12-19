"""Background music for The Empty Halls, made on Ty's PC: our own dark ambient bed, so there is no license,
no cost and no Content ID claim. (Ty, 11 Nov 2026: "background music in this?")

Per desk/research/storytelling-2026-11-11.md: a quiet room-tone bed plus a low drone, ducked under the voice,
a gentle swell at each new chapter. It stays out of the way: no beats, no melody that competes with the narrator.

  python studio/tools/music.py <job dir> --mood drone|cold|pulse [--preview 75] [--name video-ours] [--again]
      --preview N  writes out/music-preview-<mood>.mp4 (first N seconds of out/video.mp4 with the bed mixed in)
      (no --preview) mixes the bed into the whole out/video.mp4 (keeps out/video-nomusic.mp4) at -16 LUFS

Safe to run more than once (12 Nov 2026): a fresh voiced build in out/<name>.mp4 becomes out/<name>-nomusic.mp4,
a file that already has music is never used as a source (tag check + measured quiet floor), a stale clean copy
(length differs from the timeline) stops the run, and a second run with the same clean voice does nothing.
"""
import argparse, json, os, subprocess, sys
import numpy as np

# Ty, 11 Nov 2026: "my PC is so laggy rn". Heavy team jobs run at below-normal priority on Windows; every ffmpeg,
# Whisper and voice process started from here inherits it, so Ty's own apps always come first.
if os.name == "nt":
    try:
        import ctypes
        (lambda k: (setattr(k.GetCurrentProcess, 'restype', ctypes.c_void_p), setattr(k.SetPriorityClass, 'argtypes', [ctypes.c_void_p, ctypes.c_uint32]), k.SetPriorityClass(k.GetCurrentProcess(), 0x00004000)))(ctypes.windll.kernel32)  # BELOW_NORMAL
    except Exception:
        pass

SR = 48000
FINISH = "<VIDEO_TOOLS>/finish.mjs"

# Each mood: drone partials (Hz, level), pad chord (Hz), noise colour/level, optional slow pulse.
MOODS = {
    # low D minor drone, warm and heavy
    "drone": {"drone": [(73.42, 1.0), (110.0, 0.55), (146.83, 0.35), (220.0, 0.12)], "pad": [146.83, 174.61, 220.0],
              "noise": ("brown", 0.06), "pulse": None},
    # higher, colder, airy: open fifths with a high shimmer
    "cold":  {"drone": [(98.0, 0.7), (146.83, 0.5), (196.0, 0.3)], "pad": [293.66, 392.0, 440.0, 587.33],
              "noise": ("pink", 0.035), "pulse": None},
    # drone plus a slow, soft low heartbeat (about 52 per minute) for tension
    "pulse": {"drone": [(65.41, 0.9), (98.0, 0.45), (130.81, 0.3)], "pad": [130.81, 155.56, 196.0],
              "noise": ("brown", 0.05), "pulse": 52},
}


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"failed: {' '.join(cmd[:4])}...\n{r.stderr[-1500:]}")
    return r


def dur(p):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p]).stdout.strip())


def tones(seconds, mood, swells, seed=7):
    """Stereo float32 array of the tonal part (drone + pad + pulse), built in chunks to keep memory low."""
    m = MOODS[mood]
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    out = np.zeros((n, 2), dtype=np.float32)
    lfo_periods = rng.uniform(13, 31, size=len(m["pad"]))
    phases = rng.uniform(0, 2 * np.pi, size=len(m["pad"]))
    step = SR * 30
    for s in range(0, n, step):
        t = np.arange(s, min(n, s + step)) / SR
        L = np.zeros_like(t); R = np.zeros_like(t)
        for f, lv in m["drone"]:  # slightly detuned left/right so it breathes
            L += lv * np.sin(2 * np.pi * (f - 0.15) * t)
            R += lv * np.sin(2 * np.pi * (f + 0.15) * t + 0.7)
        for k, f in enumerate(m["pad"]):  # pad tones fade in and out slowly, out of step with each other
            env = 0.5 + 0.5 * np.sin(2 * np.pi * t / lfo_periods[k] + phases[k])
            tone = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * 2 * f * t)
            L += 0.22 * env ** 2 * tone
            R += 0.22 * env ** 2 * np.sin(2 * np.pi * f * 1.002 * t + 1.3)
        if m["pulse"]:
            beat = 60.0 / m["pulse"]
            ph = (t % beat) / beat
            thump = np.exp(-ph * 18) * np.sin(2 * np.pi * 52 * t) + 0.6 * np.exp(-((ph - 0.22) % 1) * 22) * np.sin(2 * np.pi * 48 * t)
            L += 0.5 * thump; R += 0.5 * thump
        # chapter swells: +4 dB over 3 s, back down over 5 s
        g = np.ones_like(t)
        for sw in swells:
            up = (t >= sw - 3) & (t < sw); dn = (t >= sw) & (t < sw + 5)
            g[up] *= 1 + 0.6 * (t[up] - (sw - 3)) / 3
            g[dn] *= 1 + 0.6 * (1 - (t[dn] - sw) / 5)
        out[s:s + len(t), 0] = (L * g).astype(np.float32)
        out[s:s + len(t), 1] = (R * g).astype(np.float32)
    out /= max(1e-6, np.abs(out).max())
    fade_in, fade_out = int(3 * SR), int(4 * SR)
    out[:fade_in] *= np.linspace(0, 1, fade_in)[:, None]
    out[-fade_out:] *= np.linspace(1, 0, fade_out)[:, None]
    return out


def make_bed(seconds, mood, swells, path):
    tmp = path + ".tones.f32"
    open(tmp, "wb").write(tones(seconds, mood, swells).tobytes())
    colour, lv = MOODS[mood]["noise"]
    # tones + soft filtered noise (room tone / wind), gentle lowpass so it sits under the voice
    run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", tmp,
         "-f", "lavfi", "-i", f"anoisesrc=color={colour}:amplitude={lv}:sample_rate={SR}:duration={seconds:.2f}",
         "-filter_complex", "[1]lowpass=f=700,aformat=channel_layouts=stereo[n];[0][n]amix=inputs=2:normalize=0,lowpass=f=2400,highpass=f=40[a]",
         "-map", "[a]", "-ar", str(SR), path])
    os.remove(tmp)


def mix(video, bed, out, start=0.0, length=None, level_db=-22.0):
    """Voice from the video + bed ducked under it, then loudness-finished to -16 LUFS. Picture is copied."""
    cut = ["-ss", str(start), "-t", str(length)] if length else []
    pre = out + ".pre.mp4"
    fc = (f"[1:a]volume={level_db}dB[bed];"
          "[0:a]asplit=2[v][sc];"
          "[bed][sc]sidechaincompress=threshold=0.015:ratio=6:attack=40:release=600:makeup=1[duck];"
          "[v][duck]amix=inputs=2:normalize=0:duration=first[a]")
    run(["ffmpeg", "-v", "error", "-y", *cut, "-i", video, *cut, "-i", bed, "-filter_complex", fc,
         "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", pre])
    r = subprocess.run(["node", FINISH, pre, out, "--lufs", "-16"], capture_output=True, text=True)
    if r.returncode != 0:
        r = subprocess.run(["node", FINISH, pre, out, "--lufs", "-16", "--tp", "-2"], capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit("loudness finish failed:\n" + r.stdout[-800:] + r.stderr[-800:])
    os.remove(pre)


# ---------------------------------------------------------------- music exactly once (12 Nov 2026)
# Lesson from Gardner, 12 Nov 2026: running music.py twice, or deleting/renaming the -nomusic file by hand, mixed the
# bed onto a file that already had it (music on music), and a stale -nomusic copy could be mixed instead of a fresh
# voice build. Now: every mixed file carries a tag, every source is measured before mixing, and a mix that already
# exists for this exact clean voice is not redone.
MUSIC_TAG = "TheEmptyHalls music bed"
BED_FLOOR_DB = -52.0  # 5th-percentile level of 50 ms windows. Files with the drone bed measure -35 to -48 dB (Gardner,
                      # Perfect Neighbor, 12 Nov 2026). Was -62 until 14 Nov 2026 (Ace): clean Adrian ElevenLabs Shorts
                      # with tight gaps measure about -60 dB with no music at all (Papini short-4), a false positive.


def file_tag(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags=comment", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    return (r.stdout or "").strip()


def bed_floor(path, seconds=90):
    """Quiet-floor level (dBFS) of the first ~90 s of a file's audio, skipping the first 2 s."""
    sr = 8000
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "2", "-t", str(seconds), "-i", path, "-vn", "-ac", "1", "-ar", str(sr),
                          "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32)
    w = sr // 20
    n = len(x) // w
    if n < 20:
        return -120.0
    r = np.sqrt((x[: n * w].reshape(n, w) ** 2).mean(1) + 1e-12)
    return float(np.percentile(20 * np.log10(r), 5))


def has_music(path):
    """(True/False, why). A file has music if it carries our tag or its quiet floor is far above digital silence."""
    if MUSIC_TAG in file_tag(path):
        return True, "tagged by music.py"
    fl = bed_floor(path)
    return (fl > BED_FLOOR_DB), f"quiet floor {fl:.1f} dB (bed if above {BED_FLOOR_DB:g})"


def tag_music(path, mood, src):
    tmp = path + ".tag.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-i", path, "-map", "0", "-c", "copy", "-movflags", "+faststart",
         "-metadata", f"comment={MUSIC_TAG}: {mood}, mixed from {os.path.basename(src)}", tmp])
    os.replace(tmp, path)


def fingerprint(p):
    return {"size": os.path.getsize(p), "mtime": round(os.path.getmtime(p), 2)} if os.path.exists(p) else None


def clean_source(outd, name, total=None):
    """Find the clean (music-free) voice for out/<name>.mp4 and keep it as out/<name>-nomusic.mp4.
    Returns (clean, out). Exits loudly instead of ever mixing music onto music."""
    out, keep = os.path.join(outd, f"{name}.mp4"), os.path.join(outd, f"{name}-nomusic.mp4")
    if os.path.exists(out):
        m, why = has_music(out)
        if not m:  # a fresh voiced build from faceless.py: it becomes the clean voice (an older clean copy is replaced)
            os.replace(out, keep)
            print(f"  {name}.mp4 is a fresh voiced build ({why}): kept as {name}-nomusic.mp4")
        elif not os.path.exists(keep):
            sys.exit(f"music: {out} already has music ({why}) and the clean voice {keep} is missing. "
                     f"Never mix it again: rebuild the voice (faceless.py) and run music.py once.")
        else:
            print(f"  {name}.mp4 already has music ({why}); the clean voice is {name}-nomusic.mp4")
    elif not os.path.exists(keep):
        sys.exit(f"music: neither {out} nor {keep} exists: build the voice first (faceless.py)")
    m, why = has_music(keep)
    if m:
        sys.exit(f"music: the 'clean' voice {keep} already has music in it ({why}). It was renamed or overwritten by hand. "
                 f"Rebuild the voice with faceless.py (cached takes make it quick); never mix music onto music.")
    if total is not None and abs(dur(keep) - total) > 1.0:
        sys.exit(f"music: {keep} is {dur(keep):.2f} s but the timeline says {total:.2f} s: it is a stale copy of an older "
                 f"voice build. Rebuild the voice with faceless.py.")
    return keep, out


def already_mixed(outd, name, clean, out, mood, level, extra=None):
    sp = os.path.join(outd, f"{name}.music.json")
    if not (os.path.exists(sp) and os.path.exists(out)):
        return False
    s = json.load(open(sp, encoding="utf-8"))
    return (s.get("clean") == fingerprint(clean) and s.get("out") == fingerprint(out) and s.get("mood") == mood
            and s.get("level") == level and s.get("extra") == extra)


def note_mixed(outd, name, clean, out, mood, level, extra=None):
    json.dump({"clean": fingerprint(clean), "out": fingerprint(out), "mood": mood, "level": level, "extra": extra,
               "note": "written by music.py: out was mixed once from clean; a re-run with the same inputs does nothing"},
              open(os.path.join(outd, f"{name}.music.json"), "w", encoding="utf-8"), indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--mood", default="drone", choices=list(MOODS))
    ap.add_argument("--preview", type=float, default=0)
    ap.add_argument("--level", type=float, default=-22.0, help="bed level in dB before ducking")
    ap.add_argument("--name", default="video", help="which long video: video (default) or e.g. video-ours")
    ap.add_argument("--again", action="store_true", help="mix again even if this exact clean voice was already mixed (always from the clean copy)")
    a = ap.parse_args()
    outd = os.path.join(a.job, "out")
    tl = json.load(open(os.path.join(outd, f"{a.name}.timeline.json"), encoding="utf-8"))
    swells = [c["time"] for c in tl.get("chapters", [])[1:]]
    if a.preview:
        keep, plain = os.path.join(outd, f"{a.name}-nomusic.mp4"), os.path.join(outd, f"{a.name}.mp4")
        src = next((p for p in (keep, plain) if os.path.exists(p) and not has_music(p)[0]), None)
        if not src:
            sys.exit("music --preview: no music-free voice build found")
    else:
        src, out = clean_source(outd, a.name, tl.get("total"))
        if not a.again and already_mixed(outd, a.name, src, out, a.mood, a.level):
            print(f"already mixed once from this exact voice ({os.path.basename(src)}): nothing to do -> {out}")
            return
    total = dur(src)
    seconds = min(total, a.preview) if a.preview else total
    bed = os.path.join(outd, f"music-{a.mood}-{a.name}.wav")
    make_bed(seconds + 0.5, a.mood, [s for s in swells if s < seconds], bed)
    if a.preview:
        out = os.path.join(outd, f"music-preview-{a.mood}.mp4")
        mix(src, bed, out, 0, seconds, a.level)
    else:
        mix(src, bed, out, 0, None, a.level)
        tag_music(out, a.mood, src)
        note_mixed(outd, a.name, src, out, a.mood, a.level)
        log = os.path.join(a.job, "music-license.md")
        open(log, "w", encoding="utf-8").write(
            f"# Music\n\nBackground bed: '{a.mood}', generated by studio/tools/music.py on Ty's PC (original, owned by The Empty Halls).\n"
            "No third-party music, samples or loops. No license needed; safe for YouTube, TikTok, Instagram, X and Facebook.\n")
    print("done ->", out)


if __name__ == "__main__":
    main()
