"""Shared pieces for the free social uploader: secrets, redaction, HTTP, OAuth loopback, file checks.

Rules this file enforces for every platform module:
- Secrets live in one JSON file outside any synced folder (PUBLISH_SECRETS, default
  <STUDIO_MEDIA>/secrets/publish.json). They are never printed, logged or copied; refreshed tokens are
  written back into the same file in place.
- Every message that can reach a log or the console goes through redact().
- Heavy work runs at below-normal priority on Windows so the owner's own apps come first.
"""
import base64, hashlib, json, os, re, secrets as _rand, shutil, subprocess, sys, threading, time
import urllib.parse, webbrowser
import http.server as _hs  # aliased: the module-level http() function below shadows the http package
from datetime import datetime, timezone
from pathlib import Path

# Ace 19 Nov 2026 (Ty: "THIS KEEPS popping up"): the Social uploader runs under pythonw (no console), so every ffmpeg/ffprobe
# child opened its own Windows Terminal window. Every subprocess started by a process that imports this module is hidden on Windows.
if sys.platform == "win32" and not getattr(subprocess.Popen, "_eh_nowindow", False):
    _eh_popen_init = subprocess.Popen.__init__
    def _eh_hidden_init(self, *a, **kw):
        if not kw.get("creationflags"):
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return _eh_popen_init(self, *a, **kw)
    subprocess.Popen.__init__ = _eh_hidden_init
    subprocess.Popen._eh_nowindow = True

# ---------- process setup ----------
def low_priority():
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)  # BELOW_NORMAL
        except Exception:
            pass

def utf8_console():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

MEDIA = Path(os.environ.get("STUDIO_MEDIA") or (Path.home() / "Videos" / "Studio"))
JOBS = Path(os.environ.get("STUDIO_JOBS") or (MEDIA / "jobs"))
SECRETS_FILE = Path(os.environ.get("PUBLISH_SECRETS") or (MEDIA / "secrets" / "publish.json"))
LOG_DIR = Path(os.environ.get("PUBLISH_LOGS") or (MEDIA / "publish-logs"))


class PublishError(Exception):
    """A failed publish step. safe_to_retry=False means the post MAY exist, so it is never retried automatically."""
    def __init__(self, msg, safe_to_retry=True):
        super().__init__(msg)
        self.safe_to_retry = safe_to_retry


class NotConfigured(PublishError):
    def __init__(self, msg):
        super().__init__(msg, safe_to_retry=True)


# ---------- secrets ----------
class Secrets:
    """publish.json reader/writer. Writes merge into the newest file content and replace it atomically."""

    def __init__(self, path=SECRETS_FILE):
        self.path = Path(path)
        self.data = self._read()

    def _read(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except json.JSONDecodeError as e:
            raise NotConfigured(f"{self.path.name} is not valid JSON (line {e.lineno}). Fix it and run again.")

    @property
    def exists(self):
        return self.path.exists()

    def section(self, name):
        return dict(self.data.get(name) or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def update(self, name, **fields):
        fresh = self._read()
        sec = dict(fresh.get(name) or {})
        sec.update(fields)
        fresh[name] = sec
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(fresh, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
        self.data = fresh
        _remember_secret_values(fresh)

    def require(self, name, *keys):
        sec = self.section(name)
        missing = [k for k in keys if not sec.get(k)]
        if missing:
            raise NotConfigured(f"{name}: not set up yet (missing {', '.join(missing)} in {self.path.name}). See the setup guide.")
        return sec


_SECRET_VALUES = set()
_SECRET_KEY = re.compile(r"(token|secret|key|password|code|verifier)", re.I)

def _remember_secret_values(obj, key=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            _remember_secret_values(v, k)
    elif isinstance(obj, list):
        for v in obj:
            _remember_secret_values(v, key)
    elif isinstance(obj, str) and len(obj) >= 8 and _SECRET_KEY.search(key or ""):
        _SECRET_VALUES.add(obj)

def remember(*values):
    for v in values:
        if isinstance(v, str) and len(v) >= 8:
            _SECRET_VALUES.add(v)

_TOKEN_PATTERNS = [
    (re.compile(r"\b(access_token|refresh_token|client_secret|fb_exchange_token|code|code_verifier|oauth_signature|oauth_token)=([^&\s\"',]+)", re.I), r"\1=***"),
    (re.compile(r"(\"(?:access_token|refresh_token|client_secret|id_token)\"\s*:\s*)\"[^\"]+\"", re.I), r'\1"***"'),
    (re.compile(r"\b(Bearer|OAuth)\s+[A-Za-z0-9._~+/=-]{12,}"), r"\1 ***"),
    (re.compile(r"\bEAA[A-Za-z0-9]{20,}"), "***"),          # Meta tokens
    (re.compile(r"\bya29\.[A-Za-z0-9._-]{20,}"), "***"),     # Google access tokens
    (re.compile(r"\b1//[A-Za-z0-9._-]{20,}"), "***"),        # Google refresh tokens
]

def redact(text):
    s = str(text)
    for v in sorted(_SECRET_VALUES, key=len, reverse=True):
        s = s.replace(v, "***")
    for p, repl in _TOKEN_PATTERNS:
        s = p.sub(repl, s)
    return s


def load_secrets():
    s = Secrets()
    _remember_secret_values(s.data)
    return s


# ---------- HTTP ----------
def _requests():
    try:
        import requests
        return requests
    except ImportError:
        raise NotConfigured("Python package 'requests' is missing. Install it: python -m pip install requests")

def http(method, url, *, ok=(200, 201), commit=False, timeout=120, **kw):
    """One HTTP call. Raises PublishError with a redacted message on failure.
    commit=True marks the call that makes a post exist: a lost connection there is NOT safe to retry."""
    rq = _requests()
    try:
        r = rq.request(method, url, timeout=timeout, **kw)
    except rq.RequestException as e:
        raise PublishError(redact(f"{method} {url.split('?')[0]} failed: {type(e).__name__}: {e}"), safe_to_retry=not commit)
    if r.status_code not in ok:
        body = r.text[:600]
        raise PublishError(redact(f"{method} {url.split('?')[0]} -> HTTP {r.status_code}: {body}"), safe_to_retry=True)
    return r

def jbody(r):
    try:
        return r.json()
    except ValueError:
        return {}


# ---------- OAuth helpers ----------
def pkce_pair(hex_challenge=False):
    verifier = base64.urlsafe_b64encode(_rand.token_bytes(48)).rstrip(b"=").decode()
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = digest.hex() if hex_challenge else base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    remember(verifier)
    return verifier, challenge

def loopback_code(auth_url, port, path="/", expected_state=None, timeout=300):
    """Opens the consent page in the browser and waits for the redirect to http://127.0.0.1:<port><path>.
    Returns the query parameters. Only listens on 127.0.0.1, for one request."""
    got = {}

    class H(_hs.BaseHTTPRequestHandler):
        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            if not u.path.rstrip("/") == path.rstrip("/"):
                self.send_response(404); self.end_headers(); return
            got.update({k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<p style='font:18px sans-serif'>Done. You can close this tab and go back to the terminal.</p>")

        def log_message(self, *a):
            pass

    srv = _hs.HTTPServer(("127.0.0.1", port), H)
    srv.timeout = 2
    print("Opening your browser to sign in. If it does not open, paste this address into it:")
    print(auth_url)
    try:
        webbrowser.open(auth_url)
    except Exception:
        pass
    end = time.time() + timeout
    while not got and time.time() < end:
        srv.handle_request()
    srv.server_close()
    if not got:
        raise PublishError("Timed out waiting for the sign-in to finish.")
    if got.get("error"):
        raise PublishError(f"Sign-in refused: {got.get('error')} {got.get('error_description', '')}")
    if expected_state and got.get("state") != expected_state:
        raise PublishError("Sign-in answer did not match (state mismatch). Try again.")
    if "code" in got:
        remember(got["code"])
    return got


# ---------- time ----------
def parse_iso(s):
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError(f"time without a timezone: {s}")
    return d

def now_utc():
    return datetime.now(timezone.utc)

def rfc3339_utc(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------- files ----------
def save_json_atomic(path, data):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)

def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))  # -sig: a file saved by PowerShell/Notepad may start with a BOM
    except FileNotFoundError:
        return default

def faststart(path):
    """True if the moov box comes before mdat (Instagram asks for 'moov atom at the front')."""
    import struct
    try:
        with open(path, "rb") as f:
            pos = 0
            size = os.path.getsize(path)
            while pos < size:
                f.seek(pos)
                h = f.read(8)
                if len(h) < 8:
                    return None
                n, typ = struct.unpack(">I4s", h)
                if n == 1:
                    n = struct.unpack(">Q", f.read(8))[0]
                if typ == b"moov":
                    return True
                if typ == b"mdat":
                    return False
                if n < 8:
                    return None
                pos += n
    except OSError:
        return None
    return None

def probe(path):
    """Duration, size, picture and sound facts from ffprobe (None values when ffprobe is missing)."""
    info = {"size": os.path.getsize(path), "duration": None, "width": None, "height": None, "vcodec": None,
            "fps": None, "vbitrate": None, "acodec": None, "asr": None, "faststart": faststart(path)}
    if not shutil.which("ffprobe"):
        return info
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=60,
                             # 12 Nov 2026: the scheduled task runs windowless (pythonw), so each ffprobe call
                             # opened and closed a console window on Ty's screen every 15 minutes. Hide it.
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        d = json.loads(out or "{}")
    except Exception:
        return info
    info["duration"] = float(d.get("format", {}).get("duration") or 0) or None
    for s in d.get("streams", []):
        if s.get("codec_type") == "video" and not info["vcodec"]:
            info.update(vcodec=s.get("codec_name"), width=s.get("width"), height=s.get("height"),
                        vbitrate=int(s["bit_rate"]) if s.get("bit_rate") else None)
            try:
                a, b = s.get("r_frame_rate", "0/1").split("/")
                info["fps"] = round(float(a) / float(b), 2) if float(b) else None
            except Exception:
                pass
        if s.get("codec_type") == "audio" and not info["acodec"]:
            info.update(acodec=s.get("codec_name"), asr=int(s.get("sample_rate") or 0) or None)
    return info

MB = 1024 * 1024

def spec_problems(platform, info):
    """Platform limits from each platform's docs (checked 11 Nov 2026). Returns (errors, warnings)."""
    err, warn = [], []
    d, w, h, size = info.get("duration"), info.get("width"), info.get("height"), info.get("size") or 0
    vertical = bool(w and h and h > w)
    if platform == "instagram":
        if d and not (3 <= d <= 900): err.append(f"Instagram Reels must be 3 s to 15 min (this is {d:.1f} s)")
        if size > 300 * MB: err.append("Instagram Reels max 300 MB")
        if info.get("vbitrate") and info["vbitrate"] > 25_000_000: warn.append("video bitrate over Instagram's 25 Mbps")
        if w and w > 1920: err.append("Instagram max width is 1920 px")
        if info.get("fps") and not (23 <= info["fps"] <= 60): warn.append("Instagram wants 23-60 fps")
        if info.get("vcodec") and info["vcodec"] not in ("h264", "hevc"): err.append("Instagram needs H.264 or HEVC")
        if info.get("asr") and info["asr"] > 48000: err.append("Instagram audio max 48 kHz")
        if info.get("faststart") is False: warn.append("moov atom is not at the front (Instagram asks for it)")
    elif platform == "facebook":
        if d and not (3 <= d <= 90): err.append(f"Facebook Reels must be 3-90 s (this is {d:.1f} s)")
        if w and h and not vertical: err.append("Facebook Reels must be vertical 9:16")
        if w and h and (w < 540 or h < 960): err.append("Facebook Reels need at least 540x960")
        if info.get("fps") and not (24 <= info["fps"] <= 60): warn.append("Facebook Reels want 24-60 fps")
    elif platform == "x":
        if d and d > 20 * 60: err.append("X video max 20 min without Premium")
        if size > 8 * 1024 * MB: err.append("X video max 8 GB")
    elif platform == "tiktok":
        if size > 4 * 1024 * MB: err.append("TikTok max 4 GB")
        if d and d < 3: err.append("TikTok video too short")
    elif platform == "youtube_shorts":
        if d and d > 180: err.append("YouTube Shorts max 3 min")
        if w and h and not vertical and w != h: warn.append("a horizontal video will not count as a Short")
    elif platform == "youtube":
        pass
    return err, warn


# ---------- no credits in social captions (Ty, 17 Nov 2026) ----------
# Ty: "on the TikTok captions and such I don't want to put the video credits in the caption" / "YouTube yes is fine, the others it
# creates a blah". The credits stay on YouTube (long and Shorts descriptions) and on screen in every video and card (that is where the
# CC BY / public-domain attribution lives); TikTok, Instagram and Facebook captions drop the credit lines at post time. Done here, not
# in shorts.json, so Ty's approvals are not reset.
_CREDIT_LINE = re.compile(
    r"^(?:quotes?|actual (?:footage|audio)|footage|audio|photos?|pictures?|images?|maps?(?: data)?|narration|research|sources?|"
    r"credits?|cards?|graphics?|music|title box|booking photo|courtroom photo)\b[^\n]*$"
    r"|\b(?:public domain|CC BY|CC0|Wikimedia|OpenStreetMap|via fbi\.gov|Library of Congress|No AI image)\b"
    r"|©|\(c\) OpenStreetMap|:\s*photo by\b", re.I)


def strip_credits(text):
    """Caption text without its credit lines (a whole line goes only when it reads as a credit); collapses the blank lines left behind."""
    if not text:
        return text
    keep = [ln for ln in text.splitlines() if not (_CREDIT_LINE.search(ln.strip()) and len(ln.strip()) > 0)]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip()
    return out


SOCIAL_NO_CREDITS = ("tiktok", "instagram", "facebook")
