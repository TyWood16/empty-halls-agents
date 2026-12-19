"""Run one heavy step under the shared PC lock (12 Nov 2026: only one GPU job and one CPU job at a time across every
build, so Ty's PC is never choked). Same lock files as oneshot.py (<STUDIO_ROOT>/locks/<kind>.lock).

  python studio/tools/heavy.py gpu -- python studio/tools/faceless.py JOB --vertical short-1 --voice-only ...
  python studio/tools/heavy.py cpu -- python studio/tools/pro/pro-short.py JOB --clip short-1 --suffix v5
  python studio/tools/heavy.py auto -- <cmd>     (gpu for voices/Whisper/voice-qc/depth, else cpu)
  python studio/tools/heavy.py yt -- python -m yt_dlp ...   (13 Nov 2026: ONE YouTube fetch at a time across every
      agent, because parallel research runs got 429 / bot-check blocks; add --sleep-requests 1.5 --sleep-interval 2
      --max-sleep-interval 6, back off 10 min on a 429, never use cookies or bot-check workarounds)

STALL WATCHDOG (Chip 19 Nov 2026, Ty: a frozen ffmpeg held the cpu lock 2.5 h while the CPU looked busy): every 60 s the running child tree is
sampled for PROGRESS = bytes written by the whole process tree (psutil write_bytes = Windows WriteTransferCount) or any file under the job
folder (found in the command: a .../jobs/<id> path or a YYYY-MM-DD-slug id) or HEAVY_WATCH dirs growing or appearing. CPU time never counts.
  no progress 10 min  -> Studio alert in <media>/alerts.json (kind "stall": job, what, pid, since when); cleared when it moves again
  no progress 20 min  -> the child tree is killed, the lock freed, a line goes to <media>/heavy-watchdog.log, exit code 125
  gpu (Blender frames, voices, Whisper): 30 min alert / 45 min stop.   yt: its own 20 min cap still applies.
  HEAVY_STALL_MIN=N   per-call override of the STOP minutes (alert at half; 0 turns the watchdog off); for jobs known to be quiet.
  (test hooks: HEAVY_POLL_S sample seconds, HEAVY_LOCK_DIR, STUDIO_ALERTS, HEAVY_WATCHDOG_LOG, HEAVY_WATCH)
Backup: heavy.before-chip-watchdog-19nov.py

Waits for the lock (prints once), runs the command at below-normal priority, passes its exit code through.

PRIORITY LANE (Chip 16 Nov 2026, Ace: Ty's note fixes sat 31-55 minutes behind long renders): `heavy.py --priority cpu -- ...` (or env HEAVY_PRIORITY=1; edit.py and the autofix runs set it) goes to the front of the
waiting line. It NEVER preempts a running job: it only goes next. Waiters now queue by ticket (priority first, then arrival) and poll every 2 s (was 15 s, a lottery that long jobs and Vault's small jobs kept winning),
so the oldest waiter of the highest priority takes the lock the moment it is free. Tickets of dead waiters are dropped. Old-style waiters (an older heavy.py already running) poll slowly and keep racing; they lose to a ticket.
"""
import json, os, re, subprocess, sys, time

MEDIA = r"<STUDIO_ROOT>"
LOCK_DIR = os.environ.get("HEAVY_LOCK_DIR") or os.path.join(MEDIA, "locks")
GPU_WORK = re.compile(r"chatterbox|kokoro|transcribe-|whisper|voice-qc|depth\.py|--voice-only|--revoice", re.I)


_ALIVE = {}      # pid -> (checked at, alive): the queue is looked at every 2 s, a tasklist per ticket each time would be wasteful


def alive(pid):
    c = _ALIVE.get(pid)
    if c and time.time() - c[0] < 8:
        return c[1]
    ok = _alive(pid)
    _ALIVE[pid] = (time.time(), ok)
    return ok


def _alive(pid):
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, creationflags=0x08000000)
    return str(pid) in r.stdout


POLL_S = 2.0


def _tickets(kind):
    d = os.path.join(LOCK_DIR, f"{kind}.queue")
    os.makedirs(d, exist_ok=True)
    return d


def take(kind, priority=False):
    """Take the kind's lock. Waiters hold a ticket file `<0|1>-<arrival ns>-<pid>` (0 = priority); only the first live ticket may take a free lock."""
    os.makedirs(LOCK_DIR, exist_ok=True)
    path = os.path.join(LOCK_DIR, f"{kind}.lock")
    qdir = _tickets(kind)
    mine = f"{0 if priority else 1}-{time.time_ns()}-{os.getpid()}"
    open(os.path.join(qdir, mine), "w").close()
    said = False
    try:
        while True:
            live = []
            for t in sorted(os.listdir(qdir)):
                try:
                    pid = int(t.rsplit("-", 1)[1])
                except (ValueError, IndexError):
                    continue
                if t == mine or alive(pid):
                    live.append(t)
                else:
                    try:
                        os.remove(os.path.join(qdir, t))
                    except OSError:
                        pass
            if live and live[0] == mine:
                try:
                    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    os.write(fd, str(os.getpid()).encode()); os.close(fd)
                    return path
                except FileExistsError:
                    try:
                        owner = int(open(path).read().strip() or 0)
                    except (OSError, ValueError):
                        owner = 0
                    if owner and not alive(owner):
                        try:
                            os.remove(path)
                        except OSError:
                            pass
                        continue
                    if not said:
                        print(f"[heavy] waiting for the {kind} lock (pid {owner})" + (" [priority: next in line]" if priority else ""), flush=True); said = True
            elif not said:
                print(f"[heavy] waiting for the {kind} lock (in line behind {live.index(mine) if mine in live else '?'})", flush=True); said = True
            time.sleep(POLL_S)
    finally:
        try:
            os.remove(os.path.join(qdir, mine))      # the ticket goes the moment the lock is ours (or we give up)
        except OSError:
            pass


# ---------------------------------------------------------------- stall watchdog
def _log(msg):
    try:
        with open(os.environ.get("HEAVY_WATCHDOG_LOG") or os.path.join(MEDIA, "heavy-watchdog.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def _watch_dirs(cmd):
    """Folders whose growth counts as progress: the job folder named in the command, plus HEAVY_WATCH (os.pathsep list)."""
    out = []
    text = " ".join(cmd)
    for m in re.finditer(r"[A-Za-z]:[\\/][^\"'\s]*?[\\/]jobs[\\/][^\\/\"'\s]+", text):
        out.append(m.group(0))
    for m in re.finditer(r"\b(20\d\d-\d\d-\d\d-[A-Za-z0-9][\w-]*)", text):
        out.append(os.path.join(MEDIA, "jobs", m.group(1)))
    out += [d for d in os.environ.get("HEAVY_WATCH", "").split(os.pathsep) if d]
    seen, res = set(), []
    for d in out:
        d = os.path.normpath(d)
        if os.path.isdir(d) and d.lower() not in seen:
            seen.add(d.lower()); res.append(d)
    return res


def _folder_sig(dirs):
    """(files, total bytes) under the dirs; a growing or new file changes it (ffmpeg writes straight into out/ and work/)."""
    n = tot = 0
    for d in dirs:
        for root, _, files in os.walk(d):
            for f in files:
                try:
                    tot += os.stat(os.path.join(root, f)).st_size; n += 1
                except OSError:
                    pass
    return n, tot


def _tree_writes(root_pid, seen):
    """Bytes written by the child tree (Windows WriteTransferCount). `seen` keeps each pid's last count so an exiting process cannot lower the total."""
    try:
        import psutil
        root = psutil.Process(root_pid)
        procs = [root] + root.children(recursive=True)
    except Exception:
        return sum(seen.values())
    for pr in procs:
        try:
            seen[pr.pid] = max(seen.get(pr.pid, 0), pr.io_counters().write_bytes)
        except Exception:
            pass
    return sum(seen.values())


def _alert(key, add, job, problem, pid, since):
    path = os.environ.get("STUDIO_ALERTS") or os.path.join(MEDIA, "alerts.json")
    for _ in range(5):
        try:
            try:
                with open(path, encoding="utf-8") as f:
                    arr = json.load(f)
            except (OSError, ValueError):
                arr = []
            if not isinstance(arr, list):
                arr = []
            arr = [a for a in arr if not (isinstance(a, dict) and a.get("key") == key)]
            if add:
                arr.append({"key": key, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "job": job, "platform": "", "file": "", "slot": since,
                            "problem": problem, "reason": "no progress", "kind": "stall", "label": "Stalled job", "pid": pid, "since": since})
            tmp = path + f".{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(arr, f, indent=2)
            os.replace(tmp, path)
            return
        except OSError:
            time.sleep(0.5)


def _kill_tree(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=0x08000000)


def run_watched(p, kind, cmd, limit=None):
    """Wait for p. Returns its exit code, 124 on the yt time cap, 125 when the stall watchdog stopped it."""
    default_stop = 45.0 if kind == "gpu" else 20.0
    # Ace 19 Nov: speech-to-text and phoneme passes (Whisper, wav2vec) can run quietly for a long time and write only at the end,
    # so they get 90 min before a stop unless the call sets HEAVY_STALL_MIN itself.
    import re as _re
    if _re.search(r"whisper|faster_whisper|wordtimes|transcri|namesheard|phones|phoneprobe|voice-qc|name_gate|stt", " ".join(map(str, cmd)), _re.I):
        default_stop = max(default_stop, 90.0)
    try:
        stop_min = float(os.environ.get("HEAVY_STALL_MIN", default_stop))
    except ValueError:
        stop_min = default_stop
    poll = float(os.environ.get("HEAVY_POLL_S", 60))
    start = time.time()
    if stop_min <= 0:
        try:
            return p.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            print(f"[heavy] {kind} job ran over {limit}s: stopping it so the queue moves on", flush=True)
            _kill_tree(p.pid); return 124
    alert_min = stop_min / 2 if ("HEAVY_STALL_MIN" in os.environ or default_stop >= 90.0) else (30.0 if kind == "gpu" else 10.0)
    dirs = _watch_dirs(cmd)
    jobs = [os.path.basename(d) for d in dirs if os.path.basename(os.path.dirname(d)).lower() == "jobs"]
    job = jobs[0] if jobs else ""
    what = " ".join(cmd)[:160]
    key = f"stall|{kind}|{p.pid}"
    writes = {}
    last = (_tree_writes(p.pid, writes), _folder_sig(dirs))
    last_move, alerted = time.time(), False
    while True:
        try:
            return p.wait(timeout=poll if limit is None else min(poll, max(0.1, limit - (time.time() - start))))
        except subprocess.TimeoutExpired:
            pass
        if limit is not None and time.time() - start >= limit:
            print(f"[heavy] {kind} job ran over {limit}s: stopping it so the queue moves on", flush=True)
            _kill_tree(p.pid); return 124
        cur = (_tree_writes(p.pid, writes), _folder_sig(dirs))
        now = time.time()
        if cur != last:
            last, last_move = cur, now
            if alerted:
                _alert(key, False, job, "", p.pid, ""); alerted = False; _log(f"{kind} pid {p.pid} moving again ({what})")
            continue
        idle = (now - last_move) / 60
        since = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(last_move))
        if idle >= stop_min:
            msg = f"STOPPED stalled {kind} job pid {p.pid} (no output or bytes written for {idle:.1f} min since {since}): {what}"
            print(f"[heavy] {msg}", flush=True); _log(msg)
            _alert(key, True, job, f"Stopped a stalled {kind} job after {idle:.1f} min with no progress (pid {p.pid}, since {since}). The lock is free. {what}", p.pid, since)
            _kill_tree(p.pid)
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
            return 125
        if idle >= alert_min and not alerted:
            msg = f"ALERT {kind} job pid {p.pid} no progress for {idle:.1f} min since {since}: {what}"
            print(f"[heavy] {msg}", flush=True); _log(msg)
            _alert(key, True, job, f"A {kind} job has made no progress for {idle:.1f} min (pid {p.pid}, since {since}). It holds the {kind} lock and is stopped at {stop_min:.0f} min. {what}", p.pid, since)
            alerted = True


def main():
    argv = sys.argv[1:]
    priority = os.environ.get("HEAVY_PRIORITY", "") in ("1", "true", "yes")
    if argv and argv[0] == "--priority":
        priority = True; argv = argv[1:]
    if len(argv) < 3 or argv[1] != "--":
        sys.exit(__doc__)
    kind, cmd = argv[0], argv[2:]
    if kind == "auto":
        kind = "gpu" if GPU_WORK.search(" ".join(cmd)) else "cpu"
    lock = take(kind, priority)
    # 13 Nov 2026 (Ty: "make sure they download and don't get stuck again"): a YouTube fetch may hold the yt lock at
    # most YT_MAX_HOLD seconds (default 20 min); then it is killed and the lock released so the queue keeps moving.
    limit = int(os.environ.get("YT_MAX_HOLD", 1200)) if kind == "yt" else None
    try:
        p = subprocess.Popen(cmd, creationflags=0x00004000 if os.name == "nt" else 0)
        sys.exit(run_watched(p, kind, cmd, limit))
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


if __name__ == "__main__":
    main()
