"""YouTube uploads through the YouTube Data API v3 (OAuth for an installed/desktop app).

Every upload goes in as PRIVATE. With a publish time it is scheduled (status.publishAt), so YouTube itself makes
it public at that time; without one it stays private until the owner publishes it.

  videos.insert (resumable): snippet {title, description, tags, categoryId, languages},
                             status {privacyStatus: private, publishAt, selfDeclaredMadeForKids: false,
                                     containsSyntheticMedia (YouTube's altered or synthetic content disclosure)}
  thumbnails.set            custom thumbnail (JPEG/PNG, max 2 MB; the channel must be phone-verified)
  captions.insert           .srt as an English caption track (needs the youtube.force-ssl scope; 400 quota units)
  add-langs                 translated tracks (es/pt/hi ...) + videos.update part=snippet,localizations for an
                            existing video:  python youtube.py add-langs --video ID --job JOB --name pro-long

Docs checked 11 Nov 2026: since 2 Nov 2026 uploads from unverified API projects are no longer locked private
(the 2020 rule was reversed), and videos.insert has its own quota bucket (100 uploads a day by default).
YouTube's API cannot pin a comment; the pinned comment stays a manual step.

Auth (once): put the Desktop OAuth client JSON from Google Cloud in the secrets folder, set its path in
publish.json "youtube.client_secrets_file", then: python youtube.py auth
Check:       python youtube.py check     (read-only: channel name)
"""
import argparse, json, os, re, secrets as _rand, sys, time, urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (PublishError, NotConfigured, load_secrets, http, jbody, redact, remember, low_priority,
                    utf8_console, pkce_pair, loopback_code, rfc3339_utc, probe, spec_problems)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
# yt-analytics.readonly: read-only channel numbers (retention, CTR, views) for the AI channel manager (Ty, 11 Nov 2026)
SCOPES = ("https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.force-ssl "
          "https://www.googleapis.com/auth/yt-analytics.readonly")
CHUNK = 32 * 1024 * 1024  # a multiple of 256 KB, as resumable uploads require


def _client(sec):
    c = sec.section("youtube")
    cid, csec = c.get("client_id"), c.get("client_secret")
    f = c.get("client_secrets_file")
    if (not cid) and f:
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise NotConfigured(f"youtube.client_secrets_file not found: {Path(f).name}")
        d = d.get("installed") or d.get("web") or {}
        cid, csec = d.get("client_id"), d.get("client_secret")
        remember(csec or "")
    if not cid:
        raise NotConfigured("youtube: no OAuth client yet (client_secrets_file in publish.json). See the setup guide.")
    return cid, csec


def access_token(sec):
    c = sec.section("youtube")
    if c.get("access_token") and c.get("expires_at", 0) > time.time() + 120:
        return c["access_token"]
    if not c.get("refresh_token"):
        raise NotConfigured("youtube: not signed in yet. Run: python youtube.py auth")
    cid, csec = _client(sec)
    data = {"grant_type": "refresh_token", "refresh_token": c["refresh_token"], "client_id": cid}
    if csec:
        data["client_secret"] = csec
    r = jbody(http("POST", TOKEN_URL, data=data, ok=(200,)))
    if not r.get("access_token"):
        raise NotConfigured("youtube: token refresh failed. Run: python youtube.py auth")
    remember(r["access_token"])
    sec.update("youtube", access_token=r["access_token"], expires_at=int(time.time()) + int(r.get("expires_in", 3600)))
    return r["access_token"]


def auth():
    sec = load_secrets()
    cid, csec = _client(sec)
    port = int(sec.section("youtube").get("redirect_port", 8765))
    redirect = f"http://127.0.0.1:{port}"
    verifier, challenge = pkce_pair()
    state = _rand.token_urlsafe(16)
    q = {"client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": SCOPES, "state": state,
         "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"}
    got = loopback_code(AUTH_URL + "?" + urllib.parse.urlencode(q), port, "/", state)
    data = {"grant_type": "authorization_code", "code": got["code"], "redirect_uri": redirect, "client_id": cid, "code_verifier": verifier}
    if csec:
        data["client_secret"] = csec
    r = jbody(http("POST", TOKEN_URL, data=data, ok=(200,)))
    if not r.get("refresh_token"):
        raise PublishError("Google did not return a refresh token. Remove the app's access at myaccount.google.com/permissions and run auth again.")
    remember(r.get("access_token", ""), r["refresh_token"])
    sec.update("youtube", refresh_token=r["refresh_token"], access_token=r.get("access_token", ""),
               expires_at=int(time.time()) + int(r.get("expires_in", 3600)))
    print("Saved. YouTube is connected.")


def check():
    sec = load_secrets()
    tok = access_token(sec)
    r = jbody(http("GET", f"{API}/channels", params={"part": "snippet", "mine": "true"}, headers={"Authorization": f"Bearer {tok}"}))
    items = r.get("items") or []
    print(f"YouTube channel: {items[0]['snippet']['title'] if items else '(none on this Google account)'}")


# ---------- metadata rules (YouTube Data API 'videos' resource) ----------
def tag_cost(tags):
    """Tags limit is 500 characters; commas count, and a tag with a space counts its two quotation marks."""
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)

def clean_metadata(title, description, tags):
    problems = []
    title = (title or "").replace("<", "").replace(">", "").strip()
    if not title:
        problems.append("no title")
    if len(title) > 100:
        problems.append(f"title is {len(title)} characters (max 100)")
    description = (description or "").replace("<", "‹").replace(">", "›")
    if len(description.encode("utf-8")) > 5000:
        problems.append(f"description is {len(description.encode('utf-8'))} bytes (max 5000)")
    tags = [t.replace("<", "").replace(">", "").strip() for t in (tags or []) if t and t.strip()]
    while tags and tag_cost(tags) > 500:
        tags.pop()
    return title, description, tags, problems


def build_body(title, description, tags, category_id, publish_at=None, synthetic=False, language="en", paid_promotion=False):
    title, description, tags, problems = clean_metadata(title, description, tags)
    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": bool(synthetic),
              "embeddable": True, "license": "youtube"}
    if publish_at:
        status["publishAt"] = rfc3339_utc(publish_at)
    body = {"snippet": {"title": title, "description": description, "tags": tags, "categoryId": str(category_id),
                        "defaultLanguage": language, "defaultAudioLanguage": language}, "status": status,
            # explicit "no paid promotion" (Ty, 12 Nov 2026: the box was not ticked); true only if packaging.json paid_promotion
            "paidProductPlacementDetails": {"hasPaidProductPlacement": bool(paid_promotion)}}
    return body, problems


def upload(sec, file, body, thumbnail=None, srt=None, notify=True, log=print, langs=None):
    """Returns {id, url, warnings}. Raises PublishError; safe_to_retry=False once the video may exist."""
    tok = access_token(sec)
    size = os.path.getsize(file)
    params = {"uploadType": "resumable", "part": "snippet,status,paidProductPlacementDetails", "notifySubscribers": "true" if notify else "false"}
    r = http("POST", f"{UPLOAD}/videos", params=params, json=body, headers={
        "Authorization": f"Bearer {tok}", "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"}, ok=(200,))
    session = r.headers.get("Location")
    if not session:
        raise PublishError("YouTube did not open an upload session.")
    log(f"  youtube: uploading {size / 1e6:.1f} MB")
    video = None
    start = 0
    tries = 0
    with open(file, "rb") as f:
        while video is None:
            f.seek(start)
            chunk = f.read(CHUNK)
            end = start + len(chunk) - 1
            last = end >= size - 1
            try:
                rr = http("PUT", session, data=chunk, ok=(200, 201, 308), commit=last, timeout=900, headers={
                    "Authorization": f"Bearer {access_token(sec)}", "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {start}-{end}/{size}"})
            except PublishError as e:
                tries += 1
                if not e.safe_to_retry or tries > 3:
                    raise
                # ask how much YouTube has, then resume from there
                q = http("PUT", session, ok=(200, 201, 308), headers={"Authorization": f"Bearer {access_token(sec)}",
                                                                       "Content-Range": f"bytes */{size}", "Content-Length": "0"}, commit=True)
                if q.status_code in (200, 201):
                    video = jbody(q)
                    break
                rng = q.headers.get("Range", "")
                start = int(rng.split("-")[-1]) + 1 if rng else 0
                continue
            if rr.status_code in (200, 201):
                video = jbody(rr)
            else:
                rng = rr.headers.get("Range", "")
                start = int(rng.split("-")[-1]) + 1 if rng else end + 1
    vid = (video or {}).get("id")
    if not vid:
        raise PublishError(redact(f"YouTube upload finished without a video id: {video}"), safe_to_retry=False)
    warnings = []
    if thumbnail:
        try:
            set_thumbnail(sec, vid, thumbnail)
        except PublishError as e:
            warnings.append(f"thumbnail not set: {e}")
    if srt:
        try:
            add_captions(sec, vid, srt)
        except PublishError as e:
            warnings.append(f"captions not added: {e}")
    if langs:
        try:
            warnings += attach_langs(sec, vid, langs.get("srts") or {}, langs.get("localizations") or {}, log=log)
        except PublishError as e:
            warnings.append(f"extra languages not added: {e}")
    return {"id": vid, "url": f"https://youtu.be/{vid}", "warnings": warnings}


def set_thumbnail(sec, video_id, path):
    p = Path(path)
    if p.stat().st_size > 2 * 1024 * 1024:
        raise PublishError("thumbnail is over 2 MB")
    ctype = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    http("POST", f"{UPLOAD}/thumbnails/set", params={"videoId": video_id, "uploadType": "media"}, data=p.read_bytes(),
         headers={"Authorization": f"Bearer {access_token(sec)}", "Content-Type": ctype})


def add_captions(sec, video_id, srt_path, language="en", name="English"):
    meta = json.dumps({"snippet": {"videoId": video_id, "language": language, "name": name, "isDraft": False}})
    boundary = "----publish" + _rand.token_hex(8)
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
            f"--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n").encode() + Path(srt_path).read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    http("POST", f"{UPLOAD}/captions", params={"part": "snippet", "uploadType": "multipart"}, data=body,
         headers={"Authorization": f"Bearer {access_token(sec)}", "Content-Type": f"multipart/related; boundary={boundary}"})


# ---------- extra languages: translated caption tracks + title/description localizations ----------
# Made by translate-subs.py (NLLB, free, local): <job>/out/<name>.<lang>.srt and <job>/localizations.json
# (or packaging.json "localizations"). captions.insert costs 400 quota units per track; videos.update ~50.
LANG_NAMES = {"es": "Español", "pt": "Português", "hi": "हिन्दी", "fr": "Français", "de": "Deutsch", "it": "Italiano",
              "id": "Bahasa Indonesia", "ar": "العربية", "ru": "Русский", "tr": "Türkçe", "pl": "Polski", "nl": "Nederlands",
              "ja": "日本語", "ko": "한국어", "vi": "Tiếng Việt", "bn": "বাংলা", "ur": "اردو", "th": "ไทย"}


def find_lang_files(job_dir, name):
    """-> {"srts": {lang: path}, "localizations": {lang: {title, description}}} for whatever exists."""
    job_dir = Path(job_dir)
    srts = {}
    for f in sorted((job_dir / "out").glob(f"{name}.*.srt")):
        lang = f.name[len(name) + 1:-4]
        if lang and "." not in lang:
            srts[lang] = str(f)
    locs = {}
    for src in (job_dir / "packaging.json", job_dir / "localizations.json"):
        try:
            d = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        locs.update(d.get("localizations", {}) if src.name == "packaging.json" else d)
    clean = {}
    for lang, v in locs.items():
        t, d, _, problems = clean_metadata(v.get("title"), v.get("description"), [])
        if problems:
            raise PublishError(f"localization {lang}: " + "; ".join(problems))
        clean[lang] = {"title": t, "description": d}
    return {"srts": srts, "localizations": clean}


def list_caption_langs(sec, video_id):
    r = jbody(http("GET", f"{API}/captions", params={"part": "snippet", "videoId": video_id},
                   headers={"Authorization": f"Bearer {access_token(sec)}"}))
    return {i["snippet"]["language"] for i in r.get("items", [])}


def set_localizations(sec, video_id, locs, default_language="en"):
    """videos.update needs the FULL snippet: fetch it, set defaultLanguage, send it back with the localizations.
    Only parts snippet+localizations are sent, so status/privacy/publishAt are never touched."""
    tok = access_token(sec)
    r = jbody(http("GET", f"{API}/videos", params={"part": "snippet,localizations", "id": video_id},
                   headers={"Authorization": f"Bearer {tok}"}))
    items = r.get("items") or []
    if not items:
        raise PublishError(f"video {video_id} not found (or not on this channel)")
    sn = dict(items[0]["snippet"])
    for k in ("thumbnails", "channelTitle", "publishedAt", "channelId", "liveBroadcastContent", "localized"):
        sn.pop(k, None)
    sn["defaultLanguage"] = default_language
    sn.setdefault("defaultAudioLanguage", default_language)
    merged = dict(items[0].get("localizations") or {})
    merged.update({l: {"title": v["title"], "description": v["description"]} for l, v in locs.items()})
    merged.pop(default_language, None)
    body = {"id": video_id, "snippet": sn, "localizations": merged}
    http("PUT", f"{API}/videos", params={"part": "snippet,localizations"}, json=body,
         headers={"Authorization": f"Bearer {tok}"}, ok=(200,))
    return sorted(merged)


def attach_langs(sec, video_id, srts, locs, log=print, default_language="en"):
    """Upload missing translated caption tracks, then set localizations. Returns a list of warnings."""
    warnings = []
    try:
        have = list_caption_langs(sec, video_id)
    except PublishError as e:
        have = set()
        warnings.append(f"could not list existing captions ({e}); trying all")
    for lang, path in srts.items():
        if not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})?", lang or ""):
            continue  # 14 Nov 2026: a backup like video.before-x.srt is not a language track
        if lang in have:
            log(f"  youtube: caption {lang} already there, skipped")
            continue
        try:
            add_captions(sec, video_id, path, language=lang, name=LANG_NAMES.get(lang, lang))
            log(f"  youtube: caption {lang} ({LANG_NAMES.get(lang, lang)}) added")
        except PublishError as e:
            warnings.append(f"caption {lang} not added: {e}")
    if locs:
        try:
            done = set_localizations(sec, video_id, locs, default_language)
            log(f"  youtube: localizations set ({', '.join(done)}); defaultLanguage={default_language}")
        except PublishError as e:
            warnings.append(f"localizations not set: {e}")
    return warnings


# ---------- playlists (Ty, 16 Nov 2026: "Erin Patterson wasn't put in a playlist") ----------
def playlist_has(sec, playlist_id, video_id):
    """Read-only (1 quota unit): is this video already an item of this playlist?"""
    tok = access_token(sec)
    r = jbody(http("GET", f"{API}/playlistItems", params={"part": "snippet", "playlistId": playlist_id, "videoId": video_id,
                                                            "maxResults": 50}, headers={"Authorization": f"Bearer {tok}"}))
    return any(((i.get("snippet") or {}).get("resourceId") or {}).get("videoId") == video_id for i in r.get("items") or [])


def add_to_playlist(sec, video_id, playlist_id):
    """playlistItems.insert with the existing OAuth (force-ssl scope), idempotent: lists the playlist's items for this
    video first and does nothing if it is already there. Returns "already" or "added"; raises PublishError."""
    if playlist_has(sec, playlist_id, video_id):
        return "already"
    tok = access_token(sec)
    http("POST", f"{API}/playlistItems", params={"part": "snippet"}, headers={"Authorization": f"Bearer {tok}"},
         json={"snippet": {"playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}}, ok=(200, 201))
    return "added"


def yt_state(sec, vid):
    """Read-only: what YouTube says about a video id: ('gone'|'scheduled'|'private'|'unlisted'|'public'|'unknown', detail)."""
    from common import _requests
    rq = _requests()
    try:
        r = rq.get("https://www.googleapis.com/youtube/v3/videos", timeout=60,
                   params={"part": "status", "id": vid}, headers={"Authorization": "Bearer " + access_token(sec)})
    except rq.RequestException as e:
        return "unknown", redact(f"{type(e).__name__}: {e}")
    if r.status_code != 200:
        return "unknown", redact(f"HTTP {r.status_code}: {r.text[:200]}")
    items = jbody(r).get("items") or []
    if not items:
        return "gone", "videos.list returned no item"
    st = items[0].get("status") or {}
    if st.get("publishAt"):
        return "scheduled", f"publishAt {st['publishAt']}"
    return st.get("privacyStatus", "unknown"), f"privacy {st.get('privacyStatus')}"


def main():
    utf8_console()
    low_priority()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth")
    sub.add_parser("check")
    p = sub.add_parser("upload")
    p.add_argument("--file", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--description", default="")
    p.add_argument("--tags", default="", help="comma-separated")
    p.add_argument("--category", default="24")
    p.add_argument("--publish-at", help="ISO time with timezone; omit to leave it private")
    p.add_argument("--synthetic", action="store_true", help="tick YouTube's altered or synthetic content disclosure")
    p.add_argument("--thumbnail")
    p.add_argument("--srt")
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("add-langs", help="add translated caption tracks + localizations to an existing video")
    p.add_argument("--video", required=True, help="YouTube video id")
    p.add_argument("--job", required=True, help="job folder")
    p.add_argument("--name", default="pro-long")
    p.add_argument("--langs", default="", help="only these (default: every translated file found)")
    p.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        if a.cmd == "auth":
            return auth()
        if a.cmd == "check":
            return check()
        if a.cmd == "add-langs":
            found = find_lang_files(a.job, a.name)
            only = {l for l in a.langs.split(",") if l}
            if only:
                found = {"srts": {l: p for l, p in found["srts"].items() if l in only},
                         "localizations": {l: v for l, v in found["localizations"].items() if l in only}}
            print(f"captions: {', '.join(found['srts']) or 'none'}; localizations: {', '.join(found['localizations']) or 'none'}")
            if a.dry_run or not (found["srts"] or found["localizations"]):
                for l, v in found["localizations"].items():
                    print(f"  [{l}] {v['title']}  ({len(v['description'].encode('utf-8'))} bytes)")
                return 0
            w = attach_langs(load_secrets(), a.video, found["srts"], found["localizations"])
            for x in w:
                print(f"  WARNING: {redact(x)}")
            return 1 if w else 0
        from common import parse_iso
        when = parse_iso(a.publish_at) if a.publish_at else None
        body, problems = build_body(a.title, a.description, [t for t in a.tags.split(",") if t], a.category, when, a.synthetic)
        if a.dry_run or problems:
            print(f"[{'DRY RUN' if a.dry_run else 'BLOCKED'}] youtube: {a.file}")
            print(json.dumps(body, indent=2, ensure_ascii=False))
            for x in problems: print(f"  ERROR: {x}")
            return 1 if problems else 0
        print(f"Uploaded: {upload(load_secrets(), a.file, body, a.thumbnail, a.srt)}")
    except PublishError as e:
        print(f"ERROR: {redact(e)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main() or 0)
