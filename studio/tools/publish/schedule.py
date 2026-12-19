"""Posts a finished job's videos and Shorts at their planned times, only after the owner approved the job.

Reads <job>/job.json, packaging.json (publish_at, title, description, tags, thumbnail) and shorts.json (each clip's
"post" list: platform, at, file, plus its captions). For every planned post it either
  (a) pushes native scheduling now: YouTube (private + publishAt) and Facebook Reels (scheduled_publish_time), or
  (b) waits in the local queue and posts when due: Instagram, X and TikTok (their APIs have no scheduling).
Two Windows Task Scheduler entries run `schedule.py run --all` (Ty, 16 Nov 2026: "we need it running for the minutes it needs to go out"):
  - "Social uploader": every 30 minutes, housekeeping (live slot checks, playlist backfill, retries, new approvals).
  - "Social uploader (next)": ONE one-time task, re-pointed at the end of every run to the exact minute of the next
    due moment (a post's slot, a Short's 24 h upload lead, a live check). See next_wake() / sync_next_task().
    A moment less than a minute away is waited for in the same process. The Studio also starts a run when Ty approves.

Slot check (15 Nov 2026: a natively scheduled Facebook Reel vanished at its publish time and nobody noticed until Ty
did). After posting, every run checks each post ONCE, about 10 minutes after its slot (or after it actually posted,
if later), against the live platform: YouTube must be public, Facebook / Instagram / X must exist. The answer is kept
in posted.json (live_checked_at, live_state, live_detail) so it is never asked again; X bills each read (~$0.01).
TikTok inbox drafts can't be read back: they are noted as "inbox draft: Ty posts", not a problem. Any post that is
not live, and any slot in the last 36 h that passed with nothing posted (blocked, missed, failed, waiting), becomes
an alert in <media>/alerts.json, shown on the Studio's Home under "Needs you". Nothing is ever reposted automatically.

Playlists (Ty, 16 Nov 2026: "Erin Patterson wasn't put in a playlist"): after a LONG video is scheduled/posted, and on every
later run for any long video without a record, it is added to every playlist named in packaging.json "playlists" (keys
into channel/playlists.json). The result is kept on the item in posted.json ({"playlists": {key: "added" | "error ..."}}).
3 tries per playlist, then an alert "add to playlist by hand"; an unknown key is an alert at once. A playlist is never created.

Safety rules, in code:
  - Nothing is posted unless job.json has "approved_by_ty": true (the owner's Approve & schedule button sets it;
    the flag name can be changed with PUBLISH_APPROVAL_FLAG).
  - Nothing is posted if a file it would post (or packaging.json / shorts.json) changed after the approval time.
  - Nothing is posted unless <job>/gates.json has a PASS for BOTH gates (final-frames, names) on the file's current size + mtime (Ty, 16 Nov 2026; gate_problems()).
  - Nothing is posted unless publish.json has "live": true and that platform's section has "enabled": true.
  - Every post is logged to <job>/posted.json (platform, file, time, returned post id or error).
  - Idempotent: a post is recorded as "started" before any upload; anything recorded is never posted again. A crash
    mid-upload leaves "started", which is reported for a human to check, never retried. Failures that cannot have
    created a post are retried up to max_attempts times.
  - One run at a time (a lock file); late posts within grace_hours go out, older ones are marked "missed".

Usage:
  python schedule.py run --job <job-id> --dry-run     # prints exactly what would be posted, writes nothing
  python schedule.py run --job <job-id> --dry-run --assume-approved   # preview a job that is not approved yet
  python schedule.py run --all                        # what the scheduled task runs
  python schedule.py status --job <job-id>            # what has been posted so far
  python schedule.py verify --job <job-id>            # read-only: re-check posted/scheduled/deleted items against the live API
                                                      # (X posts show the one recorded read; X is never re-read)
  python schedule.py confirm-deleted --job <id> --key <key>   # after deleting by hand: mark deleted only if the platform confirms
"""
import argparse, json, os, re, sys, time
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (PublishError, NotConfigured, Secrets, load_secrets, redact, low_priority, utf8_console, parse_iso,
                    now_utc, save_json_atomic, load_json, probe, spec_problems, JOBS, MEDIA, LOG_DIR, SECRETS_FILE)
from common import strip_credits, SOCIAL_NO_CREDITS   # Ty 17 Nov: no credits in TikTok / Instagram / Facebook captions

SECTION = {"youtube": "youtube", "youtube_shorts": "youtube", "instagram": "meta", "facebook": "meta", "x": "x", "tiktok": "tiktok"}
NAMES = {"youtube": "YouTube", "youtube_shorts": "YouTube Shorts", "instagram": "Instagram Reels", "facebook": "Facebook Reels", "x": "X", "tiktok": "TikTok"}
DONE = {"posted", "scheduled", "started", "uncertain", "missed", "gave_up", "deleted", "delete_unconfirmed"}  # deleted: removed on the platform by Ty; never re-posted
NOT_A_CAPTION = re.compile(r"^\s*(DO NOT|Not used)", re.I)
LEAD = timedelta(minutes=15)
APPROVAL_FLAG = os.environ.get("PUBLISH_APPROVAL_FLAG", "approved_by_ty")
FB_MAX_AHEAD = timedelta(days=28)  # Facebook allows up to 29 days; keep a day of margin
SHORT_UPLOAD_AHEAD = timedelta(hours=24)  # Shorts upload to YouTube/Facebook at most 24 h before they post (12 Nov 2026)
YT_DAILY_UPLOADS = int(os.environ.get("YT_DAILY_UPLOADS", 6))  # YouTube uploads per rolling 24 h (12 Nov 2026: hit "uploadLimitExceeded"); env override for a run Ty asks for
# Slot check (15 Nov 2026), see the top of this file.
CHECK_AFTER = timedelta(minutes=10)            # check a post once, this long after its slot / its real post time
LIVE_LOOKBACK = timedelta(days=14)             # posts older than this are not live-checked (keeps the check cheap)
ALERT_LOOKBACK = timedelta(hours=float(os.environ.get("PUBLISH_ALERT_LOOKBACK_H", 36)))  # "nothing posted" alerts only for recent slots
LIVE_TRIES = 3                                 # free platforms: a check that got no clear answer is asked again on up to 3 runs
ALERTS_FILE = Path(os.environ.get("PUBLISH_ALERTS") or (MEDIA / "alerts.json"))
ALERT_KEEP = timedelta(days=30)                # dismissed / resolved alerts are dropped after this
PLAYLISTS_FILE = Path(os.environ.get("PUBLISH_PLAYLISTS") or (Path(__file__).resolve().parents[3] / "channel" / "playlists.json"))
PLAYLIST_TRIES = 3                             # Ty, 16 Nov 2026: 3 tries per playlist, then an alert "add to playlist by hand"
STUDIO_ARCHIVE = Path(os.environ.get("STUDIO_ARCHIVE") or (Path(__file__).resolve().parents[3] / "desk" / "studio-archive.json"))


def job_archived(jid):
    """True when the job is in the Studio's Archive (desk/studio-archive.json "jobs")."""
    try:
        return jid in ((load_json(STUDIO_ARCHIVE) or {}).get("jobs") or {})
    except (ValueError, OSError, AttributeError):
        return False


def youtube_uploads_last_24h(now):
    """Every YouTube upload the uploader started in the last 24 h, across all jobs (deleted ones count too)."""
    n = 0
    for pj in JOBS.glob("*/posted.json"):
        d = load_json(pj) or {}
        for v in (d.get("items") or {}).values():
            if not isinstance(v, dict) or v.get("platform") not in ("youtube", "youtube_shorts") or v.get("mode") != "native":
                continue
            t = v.get("started_at") or v.get("finished_at")
            if t and v.get("status") in ("scheduled", "posted", "started", "uncertain", "deleted"):
                try:
                    if now - parse_iso(t) < timedelta(hours=24):
                        n += 1
                except Exception:
                    pass
    return n


# ---------- reading a job ----------
def load_job(job_dir):
    job = load_json(job_dir / "job.json") or {}
    pack = load_json(job_dir / "packaging.json") or {}
    sj = load_json(job_dir / "shorts.json") or []
    shorts = sj if isinstance(sj, list) else (sj.get("shorts") or sj.get("clips") or [])
    return job, pack, shorts


def job_synthetic(job_dir, pack):
    """AI-generated / altered-or-synthetic disclosure. packaging.json can say it outright (true/false); otherwise it is
    YES only when the job's pictures include generative-AI footage (a shot marked "ai_generated": true, or credited
    "Generated with ..."). Our own 3D renders (Blender graphics) are NOT AI: Ty, 11 Nov 2026: "The 3D reconstructions
    were rendered, not AI ... it was Blender." Clearly-graphic 3D needs no label."""
    for k in ("contains_synthetic_media", "synthetic_media", "altered_content"):
        if pack.get(k) is not None:
            return bool(pack[k])
    try:
        v = (job_dir / "visuals.json").read_text(encoding="utf-8")
    except OSError:
        return False
    return bool(re.search(r'"ai_generated"\s*:\s*true|Generated with', v))


def build_items(job_dir, job, pack, shorts):
    items = []
    out = job.get("outputs") or {}
    syn = job_synthetic(job_dir, pack)
    # 13 Nov 2026 (desk/notes.md "the playbook beats our earlier ideas" (3)): the YouTube altered/synthetic box follows
    # the PICTURES (syn), but TikTok's AI-generated label and Meta's AI-audio mark are ON for every post with our AI
    # narration. packaging.json "ai_label": false turns them off only for a clip with no AI voice at all.
    ai_label = bool(pack.get("ai_label", True))
    if pack.get("publish_at") and out.get("video"):
        video = out["video"]
        srt = out.get("captions") or (str(Path(video).with_suffix(".srt")).replace("\\", "/"))
        title = pack.get("title") or (pack.get("title_choice") or {}).get("title") or job.get("title")
        desc = pack.get("description_final") or pack.get("description") or ""
        if pack.get("chapters_text") and "0:00" not in desc:
            ch = pack["chapters_text"]
            desc = desc.rstrip() + "\n\n" + ("\n".join(ch) if isinstance(ch, list) else str(ch))
        items.append({"platform": "youtube", "kind": "long", "at": pack["publish_at"], "file": video,
                      "title": title, "description": desc, "tags": pack.get("tags") or [],
                      "category_id": pack.get("categoryId") or pack.get("category_id"),
                      "thumbnail": pack.get("thumbnail") or out.get("thumbnail"),
                      "srt": srt if (job_dir / srt).exists() else None, "synthetic": syn, "ai_label": ai_label, "paid": bool(pack.get("paid_promotion")), "label": "Long video"})
    for n, clip in enumerate(shorts, 1):
        for p in clip.get("post") or []:
            if p.get("skip"):
                continue
            items.append({"platform": p.get("platform"), "kind": "short", "at": p.get("at"), "file": p.get("file") or clip.get("file"),
                          "clip": clip, "synthetic": bool(clip.get("synthetic", syn)),
                          "ai_label": bool(clip.get("ai_label", ai_label)),
                          "long_title": pack.get("title") or (pack.get("title_choice") or {}).get("title"),
                          "label": clip.get("onscreen_hook") or clip.get("hook") or clip.get("file")})
    for it in items:
        it["key"] = f"{it['platform']}|{it['file']}|{it['at']}"
    return items


def caption_for(it, settings, link, link_live):
    """Returns (text, problem). Fills [LINK] with the long video's address when it is public; X strips it by default
    (posts with a URL cost more on X's pay-per-use price list)."""
    plat, clip = it["platform"], it.get("clip") or {}
    if plat == "youtube":
        return it.get("description", ""), None
    keys = {"tiktok": ["tiktok_caption"], "instagram": ["instagram_caption"], "facebook": ["facebook_caption", "instagram_caption"],
            "x": ["x_post"], "youtube_shorts": ["youtube_description"]}.get(plat)
    if keys is None:
        return "", f"unknown platform '{plat}'"
    text = next((clip[k] for k in keys if clip.get(k) and not NOT_A_CAPTION.match(clip[k])), "")
    if plat == "youtube_shorts" and not text:
        bits = []
        if clip.get("related_video") or it.get("long_title"):
            bits.append(f"Full story: {clip.get('related_video') or it.get('long_title')}")
        if clip.get("hashtags"):
            bits.append(" ".join(clip["hashtags"]))
        text = "\n\n".join(bits)
    if not text and plat != "youtube_shorts":
        return "", f"no {NAMES[plat]} caption in shorts.json"
    if plat in SOCIAL_NO_CREDITS:   # Ty, 17 Nov 2026: credits only on YouTube (common.strip_credits)
        text = strip_credits(text)
    if "[LINK]" in text:
        if plat == "x" and (settings.get("x") or {}).get("link_mode", "strip") == "strip":
            text = re.sub(r"\s*\[LINK\]", "", text).rstrip()
            text = re.sub(r"(?:(?<=[.!?])|^)\s*[^.!?\n]*:$", "", text).rstrip()  # drop a dangling "Full story:"
        elif link and link_live:
            text = text.replace("[LINK]", link)
        elif link:
            return text, "caption has [LINK] but the long video is not public yet at this post's time"
        else:
            return text, "caption has [LINK] but the long video's address is unknown (not uploaded by the uploader)"
    return text, None


def decide(it, now, grace):
    """('native', when) push platform scheduling now; ('now', None) post now; ('wait', when); ('missed', None)."""
    at = parse_iso(it["at"])
    late = now - at
    plat = it["platform"]
    # Ty, 12 Nov 2026: Shorts go up to YouTube/Facebook no earlier than 24 h before they post, so a late fix to a clip
    # never means deleting and re-uploading it (that used up YouTube's daily upload limit).
    # Ty, 15 Nov 2026: Facebook silently dropped a natively scheduled Reel (Papini Short 1, 9:30 AM). Facebook now posts
    # from OUR queue at the slot time, like Instagram and X; its own scheduler is never used. Backup: schedule.before-fbqueue.py
    if plat == "facebook":
        if at > now:
            return "wait", at
        return ("now", None) if late <= grace else ("missed", None)
    if plat == "youtube_shorts" and at - now > SHORT_UPLOAD_AHEAD:
        return "wait", at - SHORT_UPLOAD_AHEAD
    if plat in ("youtube", "youtube_shorts"):
        if at > now + LEAD:
            return "native", at
        return ("native", now + LEAD) if late <= grace else ("missed", None)
    if plat == "facebook":
        if at - now > FB_MAX_AHEAD:
            return "wait", at - FB_MAX_AHEAD
        if at > now + LEAD:
            return "native", at
        return ("now", None) if late <= grace else ("missed", None)
    if at > now:
        return "wait", at
    return ("now", None) if late <= grace else ("missed", None)


def gate_problems(job_dir, it):
    """Chip 16 Nov 2026 (Ty: "The flashes, the mispronunciation should never happen again and never be shown to me"): a file posts only when JOB/gates.json has a PASS for BOTH gates
    (final-frames: the frame-by-frame flash scan; names: the name check) on its CURRENT size + mtime. A missing entry, a FAIL, or a file re-rendered since the PASS blocks the post.
    The ledger is written by check-final-frames.py and name_gate.py (studio/tools/gates_ledger.py)."""
    try:
        tools = str(Path(__file__).resolve().parent.parent)
        if tools not in sys.path:
            sys.path.insert(0, tools)
        import gates_ledger as GL
        st = GL.status(str(job_dir), it["file"])
    except Exception as e:  # the ledger cannot be read: never post blind
        return [f"gate ledger unreadable ({type(e).__name__}): not posted"]
    if st["state"] != "pass":
        return [f"gate ledger: {'; '.join(st['problems']) or st['state']} (the frame scan and the name check must both PASS on this exact file: gates.json)"]
    # Ace 19 Nov 2026 (Ty 18 Nov "no crackle"; core.md): files written before PEAK_SINCE carry no decoded-peak row, and the
    # approved Cavalcante v6 would have posted at -0.54 dBFS. With no row, measure the decoded peak here and block over -1.0 dBFS.
    if "decoded-peak" not in (st.get("gates") or {}):
        try:
            import peaklib as P
            pk = float(P.sample_peak_db(P.decode(str(Path(job_dir) / it["file"]))))
        except Exception as e:  # cannot measure: never post blind
            return [f"decoded peak could not be measured ({type(e).__name__}): not posted"]
        ok = pk <= -1.0 + 1e-6
        try:  # record it once, so the next 30-minute run reads the ledger instead of decoding again
            GL.record(str(job_dir), it["file"], "decoded-peak", "PASS" if ok else "FAIL", f"measured at post time by schedule.py: decoded peak {pk:+.2f} dBFS")
        except Exception:
            pass
        if not ok:
            return [f"decoded peak {pk:+.2f} dBFS is over -1.0 (no crackle rule, 18 Nov): run check-decoded-peak / remaster-peak.py on this file, then re-approve"]
    return []


CLIP_SNAPSHOT_SKIP = {"post", "status", "replaced", "duration_s"}  # 13 Nov: a re-measured length is bookkeeping, not a change Ty must re-approve


def clip_snapshot(clip):
    """What Ty approves for one Short: its captions/copy plus its planned (platform, time) list. Must match the
    Studio server's clipSnapshot() exactly (studio/server.mjs)."""
    s = {k: v for k, v in clip.items() if k not in CLIP_SNAPSHOT_SKIP}
    s["post_times"] = sorted(f"{p.get('platform')}|{p.get('at')}" for p in clip.get("post", []) if not p.get("skip"))
    return s


def clip_approval_problems(job_dir, job, it):
    """Ty, 12 Nov 2026: "you can create individual approvals". A Short posts only if its own file was approved in the
    Studio, the file hasn't changed since, and its captions and post times are the ones he approved."""
    rec = (job.get("approved_clips") or {}).get(it["file"])
    if not rec:
        return ["not approved yet: approve this clip in the Studio"]
    probs = []
    ts = parse_iso(rec["at"]).timestamp()
    f = job_dir / it["file"]
    if f.exists() and f.stat().st_mtime > ts + 2:
        probs.append("the clip file changed after you approved it: approve it again")
    if {k: v for k, v in (rec.get("snapshot") or {}).items() if k not in CLIP_SNAPSHOT_SKIP} != clip_snapshot(it.get("clip") or {}):
        probs.append("its captions or post times changed after you approved it: approve it again")
    return probs


def changed_after_approval(job_dir, it, approved_ts):
    # Ty, 14 Nov 2026: the long video has its own approval; edits to the Shorts (shorts.json) must not hold it back.
    files = (["packaging.json"] if it.get("kind") == "long" else ["packaging.json", "shorts.json"]) + [it["file"]] + [f for f in (it.get("thumbnail"), it.get("srt")) if f]
    late = [f for f in files if (job_dir / f).exists() and (job_dir / f).stat().st_mtime > approved_ts + 2]
    return late


# ---------- posted.json ----------
def load_posted(job_dir, job_id):
    d = load_json(job_dir / "posted.json") or {}
    d.setdefault("job", job_id)
    d.setdefault("items", {})
    d.setdefault("log", [])
    return d

def record(job_dir, posted, key, **fields):
    rec = posted["items"].setdefault(key, {})
    rec.update(fields)
    posted["updated"] = now_utc().isoformat()
    ev = {"at": posted["updated"], "key": key}
    ev.update({k: v for k, v in fields.items() if k in ("status", "id", "url", "error", "warnings", "mode")})
    posted["log"].append(ev)
    save_json_atomic(job_dir / "posted.json", posted)

def long_video_link(posted, pack):
    for k, r in posted["items"].items():
        if k.startswith("youtube|") and r.get("url"):
            return r["url"], r.get("planned_at")
    return pack.get("youtube_url"), pack.get("publish_at")


# ---------- the run ----------
class Lock:
    def __init__(self, path, wait=0):
        self.path = Path(path)
        self.wait = wait  # seconds to keep trying when another run holds the lock (an exact-minute run must not be lost to a housekeeping run)
    def __enter__(self):
        end = time.time() + self.wait
        while True:
            try:
                return self._take()
            except SystemExit:
                if time.time() >= end:
                    raise
                time.sleep(5)
    def _take(self):
        try:
            if self.path.exists() and time.time() - self.path.stat().st_mtime > 3 * 3600:
                self.path.unlink()
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()} {time.strftime('%Y-%m-%d %H:%M:%S')}".encode())
            os.close(fd)
            return self
        except FileExistsError:
            raise SystemExit("Another publish run is still going (publish.lock). Exiting.")
    def __exit__(self, *a):
        try:
            self.path.unlink()
        except OSError:
            pass


def logline(msg):
    msg = redact(msg)
    print(msg)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_DIR / f"{time.strftime('%Y-%m')}.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def execute(it, action, when, sec, settings, caption, job_dir, log):
    from importlib import import_module
    plat, file = it["platform"], str(job_dir / it["file"])
    ycfg = settings.get("youtube") or {}
    if plat in ("youtube", "youtube_shorts"):
        yt = import_module("youtube")
        clip = it.get("clip") or {}
        title = it.get("title") if plat == "youtube" else clip.get("youtube_title")
        tags = it.get("tags") if plat == "youtube" else [h.lstrip("#") for h in clip.get("hashtags") or []]
        cat = it.get("category_id") or ycfg.get("category_id") or "24"
        body, probs = yt.build_body(title, caption, tags, cat, when, it.get("synthetic"), ycfg.get("language", "en"), it.get("paid", False))
        if probs:
            raise PublishError("; ".join(probs))
        thumb = str(job_dir / it["thumbnail"]) if plat == "youtube" and it.get("thumbnail") else None
        srt = None
        if it.get("srt") and ycfg.get("upload_srt", True):
            srt = str(job_dir / it["srt"])
        langs = None
        if plat == "youtube" and it.get("srt") and ycfg.get("upload_langs", True):
            # translated tracks + localizations from translate-subs.py, attached automatically when the files exist
            langs = yt.find_lang_files(job_dir, Path(it["srt"]).stem)
            if not (langs["srts"] or langs["localizations"]):
                langs = None
        res = yt.upload(sec, file, body, thumb, srt, notify=ycfg.get("notify_subscribers", True), log=log, langs=langs)
        res["scheduled_for"] = when.isoformat() if when else None
        return res
    if plat == "facebook":
        meta = import_module("meta")
        return meta.post_facebook(sec, file, caption, schedule_at=when if action == "native" else None, ai=bool(it.get("synthetic") or it.get("ai_label")), log=log)
    if plat == "instagram":
        meta = import_module("meta")
        # 12 Nov 2026: Instagram's direct upload fails for our account on clips over ~15-30 s, so every Reel goes out by
        # URL: the clip is deployed to a static site (<SOCIAL_SITE_HOST>/social/<job>/) and Instagram fetches it.
        url = meta.site_url_for(Path(file).parent.parent.name, file)
        return meta.post_instagram_url(sec, url, caption, ai=bool(it.get("synthetic") or it.get("ai_label")),
                                       share_to_feed=(settings.get("meta") or {}).get("share_to_feed", True), log=log)
    if plat == "x":
        return import_module("x").post_video(sec, file, caption, log=log)
    if plat == "tiktok":
        tt = import_module("tiktok")
        # direct mode sends only what the creator chose in the Studio's "Post to TikTok" panel (saved on the clip)
        return tt.post(sec, file, caption, ai=bool(it.get("synthetic") or it.get("ai_label")), log=log, opts=tt.clip_options(it.get("clip")))
    raise PublishError(f"unknown platform {plat}")


def run_job(job_dir, *, dry, assume_approved, now, sec, settings, live):
    job, pack, shorts = load_job(job_dir)
    jid = job.get("id") or job_dir.name
    say = print if dry else logline
    approved = bool(job.get(APPROVAL_FLAG)) or bool(job.get("approved_clips")) or (dry and assume_approved)
    head = f"== {job.get('story') or job.get('title') or jid} ({jid})"
    clip_mode = "approved_clips" in job  # per-clip approvals (Ty, 12 Nov 2026)
    if clip_mode and not job.get(APPROVAL_FLAG):
        say(f"{head}: Shorts approved one by one ({len(job.get('approved_clips') or {})} approved); the long video needs its own approval")
    elif not job.get(APPROVAL_FLAG):
        if not (dry and assume_approved):
            say(f"{head}: NOT APPROVED by the owner. Nothing will be posted.")
            return []
        say(f"{head}: not approved yet; PREVIEW as if it were approved now.")
    else:
        say(f"{head}: approved {job.get('approved_at', '')}")
    approved_ts = parse_iso(job["approved_at"]).timestamp() if job.get("approved_at") else now.timestamp()
    items = build_items(job_dir, job, pack, shorts)
    posted = load_posted(job_dir, jid)
    grace = timedelta(hours=float(settings.get("grace_hours", 6)))
    max_attempts = int(settings.get("max_attempts", 3))
    items.sort(key=lambda i: (i["platform"] != "youtube", parse_iso(i["at"])))
    link, link_at = long_video_link(posted, pack)
    queue, counts = [], {}
    cuts = load_json(job_dir / "cuts.json")
    passed_cuts = set(cuts.get("passed") or []) if isinstance(cuts, dict) else None
    for it in items:
        plat, rec = it["platform"], posted["items"].get(it["key"], {})
        when_txt = parse_iso(it["at"]).strftime("%a %d %b %H:%M %z")
        line = f"  {when_txt}  {NAMES.get(plat, plat):<16} {it['file']:<22}"
        status = rec.get("status")
        if status in DONE or (status == "failed" and rec.get("attempts", 0) >= max_attempts):
            note = {"started": "STARTED earlier but never finished: CHECK BY HAND (never retried)",
                    "uncertain": "UNCERTAIN: may have posted; CHECK BY HAND (never retried)"}.get(status, status)
            say(f"{line} already {note}{' ' + rec.get('url', '') if rec.get('url') else ''}")
            queue.append({**_q(it), "state": status})
            counts[status] = counts.get(status, 0) + 1
            continue
        action, when = decide(it, now, grace)
        sect = settings.get(SECTION.get(plat, ""), {}) or {}
        enabled = bool(sect.get("enabled")) and plat not in (settings.get("skip_platforms") or [])
        if plat in (settings.get("skip_platforms") or []):
            # 17 Nov 2026 (Ty: "chalk twitter", then "im still getting notifications for X post going up"): a switched-off
            # platform is not planned, queued, alerted or posted; it shows as "off" so nothing nags Ty about it.
            say(f"{line} off: {SECTION.get(plat, plat)} is switched off (skip_platforms)")
            queue.append({**_q(it), "state": "off"})
            continue
        link_live = bool(link_at) and parse_iso(it["at"]) >= parse_iso(link_at)
        caption, cap_problem = caption_for(it, settings, link, link_live)
        problems = [cap_problem] if cap_problem else []
        # Ty, 12 Nov 2026: "only post the new ones". When the job keeps cuts.json, a Short goes out only if its file
        # is listed there as a cut that passed the blind gauntlet round; an old cut is never posted.
        if it.get("kind") == "short" and passed_cuts is not None and it["file"] not in passed_cuts:
            problems.append("not a passed cut (old look): swap in the new cut with swap-cut.py")
        if clip_mode and it.get("kind") == "short":
            problems += clip_approval_problems(job_dir, job, it)
        elif clip_mode and not job.get(APPROVAL_FLAG):
            problems.append("the long video is not approved")
        else:
            late_files = changed_after_approval(job_dir, it, approved_ts) if job.get(APPROVAL_FLAG) else []
            if late_files:
                problems.append(f"changed after approval ({', '.join(late_files)}): press Approve again")
        fpath = job_dir / it["file"]
        problems += gate_problems(job_dir, it)
        if not fpath.exists():
            problems.append("file is missing")
        else:
            errs, warns = spec_problems(plat, probe(fpath))
            problems += errs
        if plat == "tiktok" and sect.get("mode", "inbox") == "direct":
            # TikTok's Direct Post rules: the creator picks privacy (no default), interactions and disclosure per post
            from tiktok import direct_problems
            problems += direct_problems(it.get("clip"))
        if plat == "x":
            from x import weighted_length
            if weighted_length(caption) > 280 and not (settings.get("x") or {}).get("premium"):
                problems.append(f"X text is {weighted_length(caption)} characters (max 280 without Premium)")
        if action == "missed":
            say(f"{line} MISSED (more than {grace} late); not posted")
            if not dry and live and enabled:
                record(job_dir, posted, it["key"], platform=plat, file=it["file"], planned_at=it["at"], status="missed")
            queue.append({**_q(it), "state": "missed"})
            continue
        if action == "wait":
            say(f"{line} waits until {when.strftime('%a %d %b %H:%M %z')} (posted from the queue when due)")
            queue.append({**_q(it), "state": "waiting", "next": when.isoformat()})
            if problems:
                say(f"      will be BLOCKED unless fixed: {'; '.join(problems)}")
            elif dry:
                _print_payload(it, caption)
                if not enabled:
                    print(f"      note: {SECTION[plat]} is not set up/enabled in publish.json yet, so a real run would skip it")
            continue
        if action == "native" and plat in ("youtube", "youtube_shorts"):
            used = youtube_uploads_last_24h(now)
            if used >= YT_DAILY_UPLOADS:
                problems.append(f"YouTube daily upload budget used ({used} of {YT_DAILY_UPLOADS} in 24 h): waits for the next run")
        verb = (f"WOULD SCHEDULE on {NAMES[plat]} for {when.strftime('%a %d %b %H:%M %z')}" if action == "native"
                else "WOULD POST NOW")
        if problems:
            say(f"{line} BLOCKED: {'; '.join(problems)}")
            queue.append({**_q(it), "state": "blocked", "why": problems})
            continue
        mode_note = ""
        if plat == "tiktok":
            mode_note = f" [TikTok {sect.get('mode', 'inbox')} mode{': draft to the inbox, finished by hand in the app' if sect.get('mode', 'inbox') == 'inbox' else ''}]"
        if dry or not live or not enabled:
            why = "" if dry else (" (publish.json live=false)" if not live else f" (skipped: {SECTION[plat]} not set up/enabled)")
            say(f"{line} {verb}{mode_note}{why}")
            if dry:
                _print_payload(it, caption)
                if not enabled:
                    print(f"      note: {SECTION[plat]} is not set up/enabled in publish.json yet, so a real run would skip it")
            queue.append({**_q(it), "state": "ready" if enabled else "not set up"})
            continue
        # ---- real post ----
        attempts = rec.get("attempts", 0) + 1
        record(job_dir, posted, it["key"], platform=plat, file=it["file"], planned_at=it["at"], status="started",
               mode=action, attempts=attempts, started_at=now_utc().isoformat())
        say(f"{line} {verb.replace('WOULD ', '')}{mode_note}")
        try:
            res = execute(it, action, when, sec, settings, caption, job_dir, say)
        except PublishError as e:
            st = "failed" if e.safe_to_retry else "uncertain"
            extra = {"attempts": attempts - 1} if isinstance(e, NotConfigured) else {}  # setup gaps don't use up retries
            record(job_dir, posted, it["key"], status=st, error=redact(e), finished_at=now_utc().isoformat(), **extra)
            say(f"      {st.upper()}: {redact(e)}")
            counts[st] = counts.get(st, 0) + 1
            continue
        except Exception as e:  # unknown failure after the upload began: never retried automatically
            record(job_dir, posted, it["key"], status="uncertain", error=redact(f"{type(e).__name__}: {e}"), finished_at=now_utc().isoformat())
            say(f"      UNCERTAIN: {redact(e)}")
            continue
        st = "scheduled" if action == "native" else "posted"
        record(job_dir, posted, it["key"], status=st, id=res.get("id"), url=res.get("url", ""), warnings=res.get("warnings") or [],
               note=res.get("note", ""), scheduled_for=res.get("scheduled_for") or (when.isoformat() if when else None),
               finished_at=now_utc().isoformat())
        say(f"      {st}: id {res.get('id')} {res.get('url', '')}{' WARNINGS: ' + '; '.join(res['warnings']) if res.get('warnings') else ''}")
        counts[st] = counts.get(st, 0) + 1
        if plat == "youtube" and res.get("url"):
            link, link_at = res["url"], it["at"]
    # 16 Nov 2026: playlists after the upload, and for any long video that has no record yet (never breaks posting)
    try:
        if (live and (settings.get("youtube") or {}).get("enabled") and "youtube" not in (settings.get("skip_platforms") or [])) or dry:
            if not job_archived(jid):
                playlists_pass(job_dir, jid, posted, pack, sec, now, dry, say)
    except Exception as e:
        say(f"   playlist check error (nothing changed): {redact(f'{type(e).__name__}: {e}')[:300]}")
    if not dry and approved:
        save_json_atomic(job_dir / "publish-queue.json", {"job": jid, "checked": now_utc().isoformat(), "items": queue})
    say(f"   summary: {', '.join(f'{v} {k}' for k, v in counts.items()) or 'nothing posted this run'}")
    wakes = job_wakes(queue, posted, items, now, settings, live)
    # 15 Nov 2026: after posting, check once that every passed slot is really live (never reposts anything).
    # Jobs in the Studio's Archive (stopped work, e.g. Gardner's Shorts) are skipped: "nothing here posts or sends reminders".
    try:
        states = {f"{q['platform']}|{q['file']}|{q['at']}": q for q in queue}
        if job_archived(jid):
            if dry:
                print("   slot check: skipped (this job is in the Studio's Archive)")
        else:
            slot_check(job_dir, jid, items, states, posted, now, sec, dry=dry, say=say, settings=settings)
    except Exception as e:  # the check must never break posting
        say(f"   slot check error (nothing changed): {redact(f'{type(e).__name__}: {e}')[:300]}")
    return wakes


# ---------- exact-minute runs (Ty, 16 Nov 2026) ----------
NEXT_TASK = "Social uploader (next)"
NEXT_STATE = MEDIA / "uploader-next.json"


def job_wakes(queue, posted, items, now, settings, live):
    """Every future moment this job needs a run at: a waiting post's time (posts, and a Short's YouTube / Facebook
    pre-upload, which is the queue item's "next"), plus the once-only live check ~10 min after each posted / scheduled slot.
    Only platforms that are switched on count (a disabled platform never posts, so it never needs a run)."""
    if not live:
        return []
    out = []
    for q in queue:
        if q.get("state") != "waiting" or not q.get("next"):
            continue
        sect = settings.get(SECTION.get(q["platform"], ""), {}) or {}
        if sect.get("enabled") and q["platform"] not in (settings.get("skip_platforms") or []):
            out.append(parse_iso(q["next"]))
    for it in items:
        rec = posted["items"].get(it["key"]) or {}
        if rec.get("status") in ("posted", "scheduled") and rec.get("id") and not rec.get("live_checked_at"):
            try:
                due = golive_time(rec, it["at"], now) + CHECK_AFTER
            except (ValueError, TypeError):
                continue
            out.append(due)
    return [t for t in out if t > now]


def next_wake(wakes, now):
    """The earliest moment after `now`, or None (queue empty)."""
    fut = [t for t in wakes if t > now]
    return min(fut) if fut else None


def task_minute(t):
    """Task Scheduler works in whole minutes: round UP to the next minute (local PC time), so the run is never early."""
    t = t.astimezone()
    if t.second or t.microsecond:
        t = t.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return t


def _schtasks(args):
    import subprocess
    r = subprocess.run(["schtasks"] + args, capture_output=True, text=True, timeout=60, creationflags=0x08000000 if os.name == "nt" else 0)
    return r.returncode, (r.stdout + r.stderr).strip()


def next_task_xml(when_local, python, script, workdir):
    """Same run settings as the base "Social uploader" task (interactive user, 3 h limit, ignore a second instance,
    start when available), one time trigger, the same pythonw (no window) and working directory."""
    from xml.sax.saxutils import escape
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Runs the uploader at the exact minute the next post is due (studio/tools/publish/schedule.py; rewritten at the end of every run).</Description>
  </RegistrationInfo>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
    </Principal>
  </Principals>
  <Settings>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT3H</ExecutionTimeLimit>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <StartWhenAvailable>true</StartWhenAvailable>
    <UseUnifiedSchedulingEngine>true</UseUnifiedSchedulingEngine>
  </Settings>
  <Triggers>
    <TimeTrigger>
      <StartBoundary>{when_local.strftime('%Y-%m-%dT%H:%M:00')}</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(python))}</Command>
      <Arguments>{escape(f'"{script}" run --all')}</Arguments>
      <WorkingDirectory>{escape(str(workdir))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def sync_next_task(nxt, say=print, schtasks=None):
    """Create or update the ONE one-time task "Social uploader (next)" at `nxt`'s minute; nxt None deletes it.
    Rewritten only when the minute changes (or the task is gone). Returns a short description of what it did."""
    if schtasks is None:
        if os.name != "nt":
            return "not Windows: no task"
        schtasks = _schtasks
    state = load_json(NEXT_STATE) or {}
    rc, _ = schtasks(["/query", "/tn", NEXT_TASK])
    exists = rc == 0
    if nxt is None:
        if exists:
            schtasks(["/delete", "/tn", NEXT_TASK, "/f"])
        if state:
            save_json_atomic(NEXT_STATE, {})
        return "queue empty: one-time task removed" if exists else "queue empty: no one-time task"
    when = task_minute(nxt)
    stamp = when.strftime("%Y-%m-%d %H:%M")
    if exists and state.get("task_at") == stamp:
        return f"one-time task already at {stamp}"
    venv = MEDIA / "tts" / "venv" / "Scripts" / "pythonw.exe"   # the same pythonw as the base "Social uploader" task (no window, has requests)
    me = Path(sys.executable)
    pyw = venv if venv.exists() else (me.with_name("pythonw.exe") if me.with_name("pythonw.exe").exists() else me)
    xml = MEDIA / "uploader-next-task.xml"
    xml.write_text(next_task_xml(when, pyw, Path(__file__).resolve(), Path(__file__).resolve().parent), encoding="utf-16")
    rc, out = schtasks(["/create", "/tn", NEXT_TASK, "/xml", str(xml), "/f"])
    if rc != 0:
        say(f"   could not set the one-time task for {stamp}: {redact(out)[:200]} (the 30-minute run still covers it)")
        return f"FAILED: {out[:100]}"
    save_json_atomic(NEXT_STATE, {"task_at": stamp, "next": nxt.isoformat(), "set_at": now_utc().isoformat()})
    return f"one-time task set for {stamp}"


def playlists_for(pack):
    v = pack.get("playlists")
    if isinstance(v, str):
        v = [v]
    return [k for k in (v or []) if isinstance(k, str) and k.strip()]


def playlist_alert(base, akey, plkey, problem, reason):
    return {**base, "key": f"{akey}|playlist|{plkey}", "kind": "playlist", "problem": problem, "reason": reason}


def playlists_pass(job_dir, jid, posted, pack, sec, now, dry, say):
    """Adds every long video that is scheduled/posted to the playlists in packaging.json (see the top of this file).
    Runs on every run, so it is also the backfill. dry=True: read-only look at YouTube, nothing written or added."""
    keys = playlists_for(pack)
    if not keys:
        return
    try:
        known = load_json(PLAYLISTS_FILE) or {}
    except (OSError, ValueError):
        known = {}
    yt = None
    new, resolved, changed = [], set(), False
    for ikey, rec in list(posted["items"].items()):
        if not ikey.startswith("youtube|") or rec.get("status") not in ("scheduled", "posted") or not rec.get("id"):
            continue
        done = dict(rec.get("playlists") or {})
        tries = dict(rec.get("playlist_tries") or {})
        pending = [k for k in keys if done.get(k) != "added" and tries.get(k, 0) < PLAYLIST_TRIES]
        if not pending:
            continue
        akey = f"{jid}|{ikey}"
        base = {"at": now.isoformat(), "job": jid, "platform": "youtube", "file": rec.get("file", ""), "slot": rec.get("planned_at", ""),
                "label": "playlist", "dismissed": False}
        for k in pending:
            pl = known.get(k)
            if not (isinstance(pl, dict) and pl.get("id")):
                msg = f"unknown playlist key '{k}' (not in channel/playlists.json; a new playlist needs Ty's OK)"
                say(f"   playlist: {k}: {msg}")
                if not dry:
                    done[k] = "error " + msg
                    changed = True
                    new.append(playlist_alert(base, akey, k, f"The long video was not put in its playlist: {msg}. Add it to channel/playlists.json "
                                              f"or fix packaging.json, then add the video to the playlist by hand.", "unknown playlist key"))
                continue
            try:
                yt = yt or __import__("youtube")
                if dry:
                    have = yt.playlist_has(sec, pl["id"], rec["id"])
                    say(f"   playlist: {pl['title']}: " + ("already added" if have else "WOULD ADD (dry run: nothing added)"))
                    continue
                how = yt.add_to_playlist(sec, rec["id"], pl["id"])
                done[k] = "added"
                say(f"   playlist: {pl['title']}: {'already there' if how == 'already' else 'added'}")
                resolved.add(f"{akey}|playlist|{k}")
            except (PublishError, NotConfigured) as e:
                if dry:
                    say(f"   playlist: {pl['title']}: could not look ({redact(e)[:150]})")
                    continue
                tries[k] = tries.get(k, 0) + 1
                done[k] = "error " + redact(e)[:200]
                say(f"   playlist: {pl['title']}: FAILED try {tries[k]}/{PLAYLIST_TRIES}: {redact(e)[:150]}")
                if tries[k] >= PLAYLIST_TRIES:
                    new.append(playlist_alert(base, akey, k, f"The long video could not be added to the playlist \"{pl['title']}\" after "
                                              f"{PLAYLIST_TRIES} tries: add to playlist by hand ({pl.get('url', '')}). Last error: {redact(e)[:120]}",
                                              "add to playlist by hand"))
            except Exception as e:  # never break posting
                if not dry:
                    tries[k] = tries.get(k, 0) + 1
                    done[k] = "error " + redact(f"{type(e).__name__}: {e}")[:200]
                    if tries[k] >= PLAYLIST_TRIES:
                        new.append(playlist_alert(base, akey, k, f"The long video could not be added to the playlist \"{pl['title']}\": add to playlist by hand.",
                                                  "add to playlist by hand"))
            if not dry:
                changed = True
        if not dry and (done != (rec.get("playlists") or {}) or tries != (rec.get("playlist_tries") or {})):
            rec["playlists"], rec["playlist_tries"] = done, tries
            changed = True
    if dry:
        return
    if changed:
        posted["updated"] = now_utc().isoformat()
        save_json_atomic(job_dir / "posted.json", posted)
    if new or resolved:
        for a in write_alerts(new, resolved, now):
            say(f"   ALERT (youtube playlist): {a['problem']}")


def _q(it):
    return {"platform": it["platform"], "file": it["file"], "at": it["at"], "label": it.get("label")}


def _print_payload(it, caption):
    clip = it.get("clip") or {}
    if it["platform"] == "youtube":
        print(f"      title: {it.get('title')}")
        print(f"      private, scheduled; synthetic/altered disclosure: {'YES' if it.get('synthetic') else 'no'}; made for kids: no")
        print(f"      tags ({len(it.get('tags') or [])}); thumbnail: {it.get('thumbnail')}; captions: {it.get('srt') or 'none'}")
        print(f"      description: {len(caption.encode('utf-8'))} bytes, starts: {caption[:140]!r}")
        print("      pinned comment: YouTube's API cannot pin; pin it by hand")
        return
    if it["platform"] == "youtube_shorts":
        print(f"      title: {clip.get('youtube_title')}")
    if it["platform"] in ("instagram", "facebook", "tiktok") and (it.get("synthetic") or it.get("ai_label")):
        print("      AI-generated disclosure: yes (" + ("job has generative-AI footage" if it.get("synthetic") else "AI narration voice") + ")")
    if it["platform"] == "tiktok":
        from tiktok import clip_options
        o = clip_options(clip)
        print(f"      direct-post choices: privacy={o['privacy'] or 'NOT CHOSEN'}, comment={o['comment']}, duet={o['duet']}, "
              f"stitch={o['stitch']}, own brand={o['brand_organic']}, branded content={o['brand_content']}, "
              f"confirmed={o['confirmed']} (used only in direct mode)")
    for ln in (caption or "(none)").splitlines() or [""]:
        print(f"      | {ln}")


STILL_MSG = "STILL ON {name}: delete by hand in {where}"
WHERE = {"facebook": "Meta Business Suite > Scheduled", "youtube": "YouTube Studio", "youtube_shorts": "YouTube Studio"}


def still_msg(plat):
    return STILL_MSG.format(name=NAMES.get(plat, plat).upper(), where=WHERE.get(plat, "the platform"))


def live_state(plat, vid, sec):
    """Read-only live check of one post. Returns (state, detail); 'gone' only when the platform itself says so.
    X bills each read (~$0.01): only slot_check() calls it for X, once per post; verify shows the recorded answer."""
    from importlib import import_module
    if plat == "facebook":
        return import_module("meta").fb_state(sec, vid)
    if plat in ("youtube", "youtube_shorts"):
        return import_module("youtube").yt_state(sec, vid)
    if plat == "instagram":
        return import_module("meta").ig_state(sec, vid)
    if plat == "x":
        return import_module("x").x_state(sec, vid)
    if plat == "tiktok":
        # TikTok's inbox upload makes a draft in the creator's app; the API can't read it back. Ty finishes it by hand.
        if "inbox" in str(vid):
            return "inbox", "inbox draft: Ty posts"
        return "unchecked", "TikTok posts are not read back by the uploader: check the TikTok app"
    return "unknown", "no live check for " + str(plat)


def golive_time(rec, at, now=None):
    """When a post should be live: its slot, or later if it really went up later (a late post, a late schedule).
    finished_at is wall-clock time; it is ignored when later than `now` (only possible in a --now dry run or a test)."""
    t = parse_iso(at or rec.get("planned_at"))
    for k in ("scheduled_for", "finished_at"):
        try:
            if rec.get(k):
                v = parse_iso(rec[k])
                if k == "finished_at" and now is not None and v > now:
                    continue
                t = max(t, v)
        except (ValueError, TypeError):
            pass
    return t


def judge(plat, status, state, passed=True):
    """Is this live state what posted.json says it should be? Returns (ok, expected): ok is True / False, or None
    when it can't be judged and is not a problem (TikTok inbox drafts, an X post not read yet)."""
    if state in ("inbox", "unchecked", "not read"):
        return None, {"inbox": "inbox draft: Ty posts"}.get(state, "not read")
    if status in ("deleted", "delete_unconfirmed", "requeued"):  # requeued: the old native schedule must be gone
        return state == "gone", "gone"
    if status == "scheduled" and not passed:
        return state in ("scheduled", "private", "unlisted", "public", "published"), "scheduled"
    if plat in ("youtube", "youtube_shorts"):
        return state == "public", "public"
    return state == "published", "live"


def _when(at):
    try:
        d = parse_iso(at).astimezone()  # the PC's local time (US Eastern), like the slots
        return d.strftime("%a %d %b %I:%M %p").replace(" 0", " ")
    except (ValueError, TypeError):
        return str(at)


def not_live_words(plat, status, state, detail, at):
    """(problem, reason) in plain words for a post that is not what it should be."""
    name, t = NAMES.get(plat, plat), _when(at)
    if state == "gone":
        return f"The {name} post for {t} is gone: {name} says it does not exist any more.", f"{name} post is gone"
    if plat in ("youtube", "youtube_shorts") and state in ("scheduled", "private", "unlisted"):
        return f"{name} was set to go public at {t} but YouTube still shows it as {state}.", "not public yet"
    if plat == "facebook" and state == "scheduled":
        return f"The Facebook Reel for {t} is still only scheduled on Facebook, not posted.", "Facebook still has it as scheduled"
    return (f"Could not confirm the {name} post for {t} is live ({state}: {str(detail)[:120]}). Check it by hand.",
            "could not confirm it is live")


def no_post_reason(plat, rec, q, settings):
    """Plain words for why a slot passed with nothing posted, from posted.json and this run's queue entry."""
    st = rec.get("status")
    if st in ("started", "uncertain"):
        return "an upload started but never finished: check by hand whether it posted (never retried)"
    if st == "failed":
        return "the upload failed: " + redact(str(rec.get("error", "")))[:160]
    if st == "gave_up":
        return "it failed too many times and was given up"
    qs = (q or {}).get("state")
    if st == "missed" or qs == "missed":
        return f"missed: it could not go out within {settings.get('grace_hours', 6)} hours of its slot"
    if qs == "blocked":
        return "; ".join((q or {}).get("why") or ["blocked"])
    if qs == "not set up":
        return f"{SECTION.get(plat, plat)} is not set up in publish.json"
    if qs == "ready":
        return "posting is switched off (publish.json live is not true)"
    if qs == "waiting":
        return "still waiting in the queue after its time"
    return "nothing was posted"


def write_alerts(new, resolved, now):
    """Adds new alerts to alerts.json (deduped by key), marks resolved ones, drops old dismissed/resolved ones.
    Re-reads the file right before writing, so a "Got it" from the Studio in the meantime is kept. Returns the new ones."""
    data = load_json(ALERTS_FILE) or []
    if not isinstance(data, list):
        data = []
    have = {a.get("key") for a in data if isinstance(a, dict)}
    added = [a for a in new if a["key"] not in have]
    changed = bool(added)
    for a in data:
        if isinstance(a, dict) and a.get("key") in resolved and not a.get("resolved"):
            a["resolved"], a["resolved_at"] = True, now.isoformat()
            changed = True
    keep = []
    for a in data:
        try:
            old = (a.get("dismissed") or a.get("resolved")) and now - parse_iso(a.get("at")) > ALERT_KEEP
        except (ValueError, TypeError, AttributeError):
            old = False
        if old:
            changed = True
        else:
            keep.append(a)
    if changed:
        ALERTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        for i in range(3):  # Windows: the Studio may have the file open for a moment
            try:
                save_json_atomic(ALERTS_FILE, keep + added)
                break
            except PermissionError:
                if i == 2:
                    raise
                time.sleep(0.5)
    return added


def slot_check(job_dir, jid, items, states, posted, now, sec, dry, say, settings=None):
    """Runs after posting. For each planned post whose slot passed 10+ minutes ago:
      - posted / scheduled: read it ONCE from the live platform and record live_checked_at, live_state, live_detail in
        posted.json (never re-checked; X bills each read). Not live -> alert.
      - nothing posted (blocked, missed, failed, waiting...) in the last ALERT_LOOKBACK -> alert.
    Alerts go to alerts.json, deduped by key. Never posts, never reposts. dry=True: prints, writes nothing, skips X."""
    settings = settings or {}
    new, resolved, changed = [], set(), False
    for it in items:
        key, plat = it["key"], it["platform"]
        if plat in (settings.get("skip_platforms") or []) or (states.get(key) or {}).get("state") == "off":
            continue  # 19 Nov 2026: a switched-off platform (X, "chalk twitter") is never alerted on; it fired "not posted" for Papini X
        rec = posted["items"].get(key) or {}
        st = rec.get("status")
        name = NAMES.get(plat, plat)
        akey = f"{jid}|{key}"
        base = {"at": now.isoformat(), "job": jid, "platform": plat, "file": it["file"], "slot": it["at"],
                "label": str(it.get("label") or "")[:120], "dismissed": False}
        if st in ("deleted", "delete_unconfirmed"):
            continue  # removed on purpose (and delete_unconfirmed already shouts in status/verify)
        if st in ("posted", "scheduled"):
            if rec.get("live_checked_at") or not rec.get("id"):
                continue
            due = golive_time(rec, it["at"], now) + CHECK_AFTER
            if now < due or now - due > LIVE_LOOKBACK:
                continue
            if dry and plat == "x":
                say(f"   live check: {name:<15} {it['file']:<22} would be read ONCE by the next real run (X bills ~$0.01); a dry run does not read X")
                continue
            try:
                state, detail = live_state(plat, rec["id"], sec)
            except Exception as e:
                state, detail = "unreachable", redact(f"{type(e).__name__}: {e}")[:200]
            tries = int(rec.get("live_check_tries", 0)) + 1
            if (state == "unreachable" or (state == "unknown" and plat != "x")) and tries < LIVE_TRIES:
                say(f"   live check: {name:<15} {it['file']:<22} no clear answer ({state}); asks again next run ({tries}/{LIVE_TRIES})")
                if not dry:
                    rec["live_check_tries"] = tries
                    changed = True
                continue
            ok, expect = judge(plat, st, state, passed=True)
            flag = "ok" if ok else ("noted" if ok is None else "NOT LIVE")
            say(f"   live check: {name:<15} {it['file']:<22} {flag}: {state} ({str(detail)[:90]})")
            if not dry:
                rec.update(live_checked_at=now_utc().isoformat(), live_state=state, live_detail=str(detail)[:300], live_check_tries=tries)
                changed = True
            if ok is False:
                problem, reason = not_live_words(plat, st, state, detail, it["at"])
                new.append({**base, "key": akey + "|not_live", "kind": "not_live", "problem": problem, "reason": reason, "post_id": rec.get("id")})
            elif ok:
                resolved.update({akey + "|not_posted", akey + "|not_live"})
            continue
        # nothing posted (yet) for this slot
        slot = parse_iso(it["at"])
        if now < slot + CHECK_AFTER or now - slot > ALERT_LOOKBACK:
            continue
        q = states.get(key) or {}
        if dry and q.get("state") == "ready":
            continue  # a real run would post it now
        reason = no_post_reason(plat, rec, q, settings)
        problem = f"Nothing went out on {name} at {_when(it['at'])}: {reason}."
        if dry:  # real runs log only NEW alerts (below), not the same slot every 5 minutes
            say(f"   slot check: {name:<15} {it['file']:<22} NOT POSTED: {reason}")
        new.append({**base, "key": akey + "|not_posted", "kind": "not_posted", "problem": problem, "reason": reason})
    if dry:
        if new:
            say(f"   (dry run: {len(new)} alert(s) would be raised; nothing written)")
        return []
    added = write_alerts(new, resolved, now) if (new or resolved) else []  # alerts first: if this fails, the check runs again next time
    if changed:
        posted["updated"] = now_utc().isoformat()
        save_json_atomic(job_dir / "posted.json", posted)
    for a in added:
        say(f"   ALERT ({a['platform']} {a['file']}): {a['problem']}")
    return added


def confirm_deleted(job_dir, posted, key, sec, log=print):
    """Call AFTER a delete/cancel. Re-reads the object; marks 'deleted' only if the platform confirms it is gone,
    otherwise 'delete_unconfirmed' with the API's answer, loudly. Returns the new status."""
    rec = posted["items"].get(key) or {}
    plat, vid = rec.get("platform"), rec.get("id")
    state, detail = live_state(plat, vid, sec) if vid else ("gone", "no id was ever recorded")
    if state == "gone":
        record(job_dir, posted, key, status="deleted", delete_check=detail, deleted_checked_at=now_utc().isoformat())
        return "deleted"
    record(job_dir, posted, key, status="delete_unconfirmed", delete_check=f"{state}: {detail}", deleted_checked_at=now_utc().isoformat())
    log(f"!! {still_msg(plat)}  ({rec.get('file')} id {vid}, API says {state})")
    return "delete_unconfirmed"


VERIFY_STATUSES = ("posted", "scheduled", "deleted", "delete_unconfirmed", "requeued")


def verify_job(job_dir, job_id, sec, now=None):
    """Read-only. Re-checks every posted / scheduled / deleted / requeued item on every platform against the live API.
    A scheduled YouTube or Facebook item whose time has passed must now be public / published. X is never re-read
    (each read is billed): it shows the one answer the slot check recorded. TikTok inbox drafts: Ty posts them."""
    now = now or now_utc()
    posted = load_posted(job_dir, job_id)
    bad, other = 0, {}
    for key, rec in sorted(posted["items"].items(), key=lambda kv: kv[1].get("planned_at", "")):
        st, plat, vid = rec.get("status"), rec.get("platform"), rec.get("id")
        if st in ("started", "uncertain"):
            bad += 1
            print(f"CHECK    {NAMES.get(plat, plat):<15} {rec.get('file', ''):<24} posted.json={st}: may or may not have posted; check by hand")
            continue
        if st not in VERIFY_STATUSES or not vid:
            other[st] = other.get(st, 0) + 1
            continue
        passed = now >= golive_time(rec, rec.get("planned_at"), now) + timedelta(minutes=5)
        if plat == "x" and st == "posted":
            if rec.get("live_checked_at"):
                state, detail = rec.get("live_state", "unknown"), f"read once {_when(rec['live_checked_at'])}: {rec.get('live_detail', '')}"
            else:
                state, detail = "not read", "the slot check reads each X post once, ~10 min after it posts (X bills each read)"
        else:
            try:
                state, detail = live_state(plat, vid, sec)
            except Exception as e:
                state, detail = "unknown", redact(str(e))[:200]
        ok, expect = judge(plat, st, state, passed)
        if ok:
            flag = "ok      "
        elif ok is None:
            flag = "TY POSTS" if state == "inbox" else "NOT READ"
        else:
            flag = "UNSURE  " if state in ("unknown", "unreachable") else "MISMATCH"
            bad += 1
        extra = "  <- " + still_msg(plat) if st in ("deleted", "delete_unconfirmed") and state not in ("gone", "unknown", "unreachable") else ""
        if st == "requeued" and state == "scheduled":
            extra = "  <- the old Facebook schedule still exists: it would post twice. Delete it in Meta Business Suite > Scheduled"
        print(f"{flag} {NAMES.get(plat, plat):<15} {rec.get('file', ''):<24} id {str(vid)[:22]:<22} posted.json={st:<10} expect={expect:<9} live={state} ({str(detail)[:90]}){extra}")
    if other:
        print("   not posted: " + ", ".join(f"{v} {k}" for k, v in sorted(other.items(), key=lambda kv: str(kv[0]))) + " (python schedule.py status --job " + job_id + ")")
    print(f"{job_id}: {bad} item(s) need a look." if bad else f"{job_id}: posted.json matches the live platforms.")
    return bad


def main():
    utf8_console()
    low_priority()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    g = r.add_mutually_exclusive_group(required=True)
    g.add_argument("--job")
    g.add_argument("--all", action="store_true")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--assume-approved", action="store_true", help="with --dry-run only: preview an unapproved job")
    r.add_argument("--now", help="pretend it is this ISO time (with --dry-run only)")
    r.add_argument("--otd", nargs="?", const="*", help="run ONLY the daily On this day posts (optionally one entry id); see otd.py")
    s = sub.add_parser("status")
    s.add_argument("--job", required=True)
    v = sub.add_parser("verify", help="read-only: re-check every posted/scheduled/deleted item against the live API (X: the recorded read)")
    v.add_argument("--job", required=True)
    cd = sub.add_parser("confirm-deleted", help="after deleting a post by hand: re-read it, mark deleted only if the platform confirms")
    cd.add_argument("--job", required=True)
    cd.add_argument("--key", required=True, help="the posted.json item key")
    a = ap.parse_args()

    if a.cmd == "status":
        posted = load_posted(JOBS / a.job, a.job)
        for k, rec in sorted(posted["items"].items(), key=lambda kv: kv[1].get("planned_at", "")):
            print(f"{rec.get('planned_at', '')}  {rec.get('platform', ''):<15} {rec.get('file', ''):<22} {rec.get('status', ''):<18} {rec.get('url') or rec.get('error') or ''}")
            if rec.get("status") == "delete_unconfirmed":
                print("   !! " + still_msg(rec.get("platform")) + f"  ({rec.get('delete_check', '')[:80]})")
        return 0
    if a.cmd in ("verify", "confirm-deleted"):
        try:
            sec = load_secrets()
        except NotConfigured as e:
            raise SystemExit(str(e))
        jd = JOBS / a.job
        if not (jd / "job.json").exists():
            raise SystemExit(f"No job {a.job}")
        if a.cmd == "verify":
            return 1 if verify_job(jd, a.job, sec) else 0
        posted = load_posted(jd, a.job)
        if a.key not in posted["items"]:
            raise SystemExit("No such key. Keys: " + "; ".join(posted["items"]))
        print(confirm_deleted(jd, posted, a.key, sec))
        return 0
    if (a.assume_approved or a.now) and not a.dry_run:
        raise SystemExit("--assume-approved and --now only work with --dry-run.")
    now = parse_iso(a.now) if a.now else now_utc()
    try:
        sec = load_secrets()
    except NotConfigured as e:
        raise SystemExit(str(e))
    settings = sec.data
    live = bool(settings.get("live"))
    if a.dry_run:
        print(f"DRY RUN at {now.isoformat()}: nothing is uploaded and nothing is written.")
        if not sec.exists:
            print(f"(no {SECRETS_FILE.name} yet: every platform counts as not set up)")
    elif not live:
        logline(f"publish.json 'live' is not true: checking only, nothing will be posted.")
    if a.otd:
        dirs = []
    elif a.all:
        dirs = sorted(p for p in JOBS.iterdir() if (p / "job.json").exists())
        dirs = [d for d in dirs if (load_json(d / "job.json") or {}).get(APPROVAL_FLAG) or (load_json(d / "job.json") or {}).get("approved_clips")
                or (a.dry_run and a.assume_approved)]
    else:
        d = JOBS / a.job
        if not (d / "job.json").exists():
            raise SystemExit(f"No job {a.job}")
        dirs = [d]
    import otd
    if not dirs and not (a.all or a.otd) :
        print("No approved jobs. Nothing to do.")
        return 0

    def go(at):
        wakes = []
        for d in dirs:
            wakes += run_job(d, dry=a.dry_run, assume_approved=a.assume_approved, now=at, sec=sec, settings=settings, live=live) or []
        # 17 Nov 2026: the daily On this day posts (Facebook photo + Instagram image/carousel), same runs, same exact-minute task (otd.py)
        if a.all or a.otd:
            try:
                wakes += otd.run(at, sec, settings, live, a.dry_run, print if a.dry_run else logline,
                                 only=(a.otd if a.otd not in (None, "*") else None), assume_valid=a.assume_approved) or []
            except Exception as e:  # never breaks the Shorts
                (print if a.dry_run else logline)(f"On this day error (nothing posted): {redact(f'{type(e).__name__}: {e}')[:300]}")
        return wakes
    if a.dry_run:
        nxt = next_wake(go(now), now)
        print(f"   next exact-minute run: {task_minute(nxt).strftime('%a %d %b %H:%M') if nxt else 'none (queue empty)'} (a dry run changes no task)")
    else:
        with Lock(MEDIA / "publish.lock", wait=300):
            wakes = go(now)
            if a.all:
                # a moment under a minute away is waited for here and run in this process, not left to a task
                for _ in range(5):
                    nxt = next_wake(wakes, now_utc())
                    gap = (nxt - now_utc()).total_seconds() if nxt else None
                    if gap is None or gap > 60:
                        break
                    logline(f"next due moment is {gap:.0f} s away: waiting for it in this run")
                    time.sleep(max(0, gap) + 1)
                    wakes = go(now_utc())
                nxt = next_wake(wakes, now_utc())
                try:
                    logline("exact-minute task: " + sync_next_task(nxt, say=logline))
                except Exception as e:  # never let the task bookkeeping break posting
                    logline(f"exact-minute task error (posting is not affected): {redact(f'{type(e).__name__}: {e}')[:200]}")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
