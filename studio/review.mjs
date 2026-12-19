// Review (Pixel, 16 Nov 2026). Ty: he finds mistakes, screenshots them and types timestamps in chat; this replaces that.
// The Review page (studio/public/review.html) plays a job's long video or one Short frame by frame, pins notes (and a drawing) to a
// time, shows a filmstrip of every shot (short shots and flashes in red) and compares the old and new render side by side.
//
// Notes live in <job>/review-notes.json (read-modify-write, atomic):
//   { notes: [{ id, job, file, version, version_key, t, tc, text, drawing?, drawing_overlay?, author: "Ty", status: open|fixing|fixed|wontfix,
//               fixed_in_version?, fixed_at?, reply?, reply_by?, created, updated, history: [{at, status, by}] }],
//     versions: { "<file>": [{ n, key, size, mtime, seen_at, copy, copy_state }] } }
// A "version" is one render of the file (key = size-mtime, the same key the gate ledger uses). A version is recorded the first time a note is
// added on it or changed on it; that is also when the file is copied to <dir of file>/versions/<name>.<n>.mp4 (only files with notes, the last 3 copies kept,
// only our own copies are ever deleted), so the old render is still there to compare after the builder replaces the file.
//
// Routes (all under /api/review/):
//   GET  file?job=&file=             everything the page needs (version, versions, notes, gate, approve, siblings, scan state)
//   GET  shots?job=&file=            the shot list of the FINAL file (cached per version; starts the scan on first ask)
//   GET  thumb?job=&file=&i=&v=      one filmstrip thumbnail (ffmpeg, cached)
//   GET  notes?job=&file=&status=    notes (job and file optional; status = comma list)
//   GET  open[?all=1]                every open or being-fixed note on every job (what the team works from)
//   POST notes                       add { job, file, t, text, drawing?, overlay?, author? }
//   POST notes/<id>                  change { job?, status?, reply?, reply_by?, fixed_in_version?, remove?, add_text? (Ty adds more: appended to text, reopens, starts a fix) }
// Agents: `node studio/tools/review-notes.mjs open | fix <id> "one sentence" | reply <id> "..."` (see desk/team/pixel.md).
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { execFile, spawn } from 'node:child_process';
import { JOBS, TEAM } from './config.mjs';
import { readJob } from './jobs.mjs';
import { gateStatus, clipApproved } from './gates.mjs';
import { jobArchived } from './archive.mjs';
import { pendingEars, earsForFile, answerEar } from './ear.mjs';
import * as tycut from './tycut.mjs'; // Ty's Cut tool (17 Nov 2026): /api/review/cut*

export const jobsRoot = () => process.env.STUDIO_JOBS || JOBS;
// Ty, 16 Nov 2026: a note by Ty starts a fix by itself (studio/autofix.mjs registers itself here when it starts; review.mjs never imports it).
//   noteAdded(note): called after every saved note (the autofixer ignores notes by anyone but Ty); describe(job, file): { text } while a fix is queued or running.
export const hooks = { noteAdded: null, describe: null };
const SCAN_TOOL = path.join(TEAM, 'studio', 'tools', 'review-scan.mjs');
const OK_ID = /^[\w.-]+$/;
export const STATUSES = ['open', 'fixing', 'fixed', 'wontfix'];
const KEEP_COPIES = 3;
const readJSON = (f) => { try { return JSON.parse(fs.readFileSync(f, 'utf8').replace(/^﻿/, '')); } catch { return null; } };
const atomicWrite = (f, data) => { const tmp = f + '.' + process.pid + '.tmp'; fs.writeFileSync(tmp, data); fs.renameSync(tmp, f); };
const slug = (s) => String(s).replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, '').slice(0, 80);
const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + 's')}`;
class Bad extends Error { constructor(m, code = 400) { super(m); this.code = code; } }

// ---------- files and versions ----------
function resolveFile(jobId, rel) {
  if (!OK_ID.test(String(jobId || ''))) throw new Bad('Pick a video first.');
  const dir = path.join(jobsRoot(), String(jobId));
  const r = String(rel || '').replace(/\\/g, '/').replace(/^\/+/, '');
  if (!r || !/\.(mp4|mov|webm|mkv)$/i.test(r)) throw new Bad('That is not a video file.');
  const full = path.resolve(dir, r);
  if (!full.startsWith(path.resolve(dir) + path.sep)) throw new Bad('That file is outside the job.', 403);
  let st; try { st = fs.statSync(full); } catch { throw new Bad('That file is not there (it may be rendering).', 404); }
  if (!st.isFile()) throw new Bad('That file is not there.', 404);
  return { job: String(jobId), dir, rel: r, full, st, key: `${st.size}-${Math.floor(st.mtimeMs / 1000)}` };
}
const stateFile = (dir) => path.join(dir, 'review-notes.json');
function readState(dir) {
  const d = readJSON(stateFile(dir));
  const s = d && typeof d === 'object' ? d : {};
  if (!Array.isArray(s.notes)) s.notes = [];
  if (!s.versions || typeof s.versions !== 'object' || Array.isArray(s.versions)) s.versions = {};
  return s;
}
function writeState(dir, s) {
  s.about = 'Ty\'s review notes (Studio > Review). Read and change them with: node studio/tools/review-notes.mjs (see desk/team/pixel.md). Edit through the API, not by hand.';
  atomicWrite(stateFile(dir), JSON.stringify(s, null, 2));
}
// the version this file is NOW (not saved until something changes: reading never writes)
function versionOf(state, f) {
  const list = state.versions[f.rel] || [];
  const hit = list.find((v) => v.key === f.key);
  if (hit) return { rec: hit, saved: true };
  const last = list.length ? list[list.length - 1] : null;
  return { saved: false, rec: { n: last ? last.n + 1 : 1, key: f.key, size: f.st.size, mtime: Math.floor(f.st.mtimeMs / 1000), seen_at: new Date().toISOString(), copy: null, copy_state: null } };
}
function commitVersion(state, f) {
  const v = versionOf(state, f);
  if (!v.saved) (state.versions[f.rel] ||= []).push(v.rec);
  return v.rec;
}
const copying = new Set(); // "<dir>|<copy>" being copied by this process
function copyInfo(dir, rec) { // what is really on disk (a copy that was started and then lost with a restart reads as lost)
  if (!rec.copy) return { state: rec.copy_state || null, url: null };
  const exists = fs.existsSync(path.join(dir, rec.copy));
  let st = rec.copy_state;
  if (st === 'copying' && !copying.has(dir + '|' + rec.copy)) st = exists ? 'ready' : 'lost';
  if (st === 'ready' && !exists) st = 'lost';
  return { state: st, url: st === 'ready' ? rec.copy : null };
}
// Ty, 17 Nov 2026: "my notes not being fixed and it's not showing up anymore on the video". While a video re-renders its file is gone for a few
// minutes. The page then gets the newest saved copy (read-only, <dir>/versions/<name>.<n>.mp4) or, with no copy, just the notes. Notes keep the
// ORIGINAL file key, and nothing here writes review-notes.json (no version entry is ever made from a copy).
function resolveOrSaved(jobId, rel) {
  try { return { f: resolveFile(jobId, rel), rebuilding: null }; } catch (e) {
    if (!(e instanceof Bad) || e.code !== 404 || !OK_ID.test(String(jobId || ''))) throw e;
    const dir = path.join(jobsRoot(), String(jobId)), r = String(rel || '').replace(/\\/g, '/').replace(/^\/+/, '');
    const s = readState(dir);
    if (!r || !(s.notes.some((n) => live(n) && n.file === r) || (s.versions[r] || []).length)) throw e; // nothing of ours to show: the plain "not there"
    for (const v of [...(s.versions[r] || [])].sort((a, b) => b.n - a.n)) {
      if (copyInfo(dir, v).state !== 'ready') continue;
      const full = path.resolve(dir, v.copy);
      if (!full.startsWith(path.resolve(dir) + path.sep)) continue;
      let st; try { st = fs.statSync(full); } catch { continue; }
      if (!st.isFile()) continue;
      return { f: { job: String(jobId), dir, rel: v.copy, full, st, key: `${st.size}-${Math.floor(st.mtimeMs / 1000)}` }, rebuilding: { orig: r, has_copy: true, rec: v } };
    }
    return { f: null, rebuilding: { orig: r, has_copy: false, rec: null } };
  }
}
async function ensureCopy(f, rec) {
  if (rec.copy_state === 'ready' || rec.copy_state === 'copying' || rec.copy_state === 'pruned' || rec.copy_state === 'skipped') return;
  const dirRel = path.posix.dirname(f.rel), ext = path.posix.extname(f.rel), base = path.posix.basename(f.rel, ext);
  const rel = path.posix.join(dirRel === '.' ? '' : dirRel, 'versions', `${base}.${rec.n}${ext}`);
  const dest = path.join(f.dir, rel);
  // disk guard: keep 5 GB free after the copy
  try { const fsx = fs.statfsSync(path.dirname(f.dir)); if (fsx.bavail * fsx.bsize < f.st.size + 5 * 1024 ** 3) return mutate(f.dir, (s) => { const r = (s.versions[f.rel] || []).find((v) => v.key === rec.key); if (r) { r.copy_state = 'skipped'; r.copy = null; } }); } catch {}
  mutate(f.dir, (s) => { const r = (s.versions[f.rel] || []).find((v) => v.key === rec.key); if (r) { r.copy = rel; r.copy_state = 'copying'; } });
  copying.add(f.dir + '|' + rel);
  let ok = false;
  try {
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    await fs.promises.copyFile(f.full, dest + '.part');
    const again = fs.statSync(f.full); // the builder replaced it while we copied: the copy would be a mix, throw it away
    if (`${again.size}-${Math.floor(again.mtimeMs / 1000)}` === f.key) { fs.renameSync(dest + '.part', dest); ok = true; } else fs.rmSync(dest + '.part', { force: true });
  } catch { try { fs.rmSync(dest + '.part', { force: true }); } catch {} }
  copying.delete(f.dir + '|' + rel);
  mutate(f.dir, (s) => {
    const list = s.versions[f.rel] || [], r = list.find((v) => v.key === rec.key);
    if (r) { r.copy_state = ok ? 'ready' : 'lost'; if (!ok) r.copy = null; }
    // keep the last 3 copies; only files this code made (<name>.<n>.<ext> inside a versions folder) are ever deleted
    const have = list.filter((v) => v.copy_state === 'ready' && v.copy).sort((a, b) => b.n - a.n);
    for (const old of have.slice(KEEP_COPIES)) {
      if (/(^|\/)versions\/[^/]+\.\d+\.[a-z0-9]+$/i.test(old.copy)) { try { fs.rmSync(path.join(f.dir, old.copy), { force: true }); } catch {} }
      old.copy_state = 'pruned'; old.copy = null;
    }
  });
}
// read-modify-write, atomic, synchronous (nothing else in this process can interleave)
function mutate(dir, fn) { const s = readState(dir); const out = fn(s); writeState(dir, s); return out; }

// ---------- ffprobe (cached per file version) ----------
const probeCache = new Map();
function probe(f) {
  const k = f.full + '|' + f.key;
  if (probeCache.has(k)) return probeCache.get(k);
  const p = new Promise((resolve) => {
    execFile('ffprobe', ['-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height,r_frame_rate:format=duration', '-of', 'json', f.full], { windowsHide: true, timeout: 20000 }, (err, out) => {
      try { const j = JSON.parse(out), s = j.streams[0], [a, b] = String(s.r_frame_rate).split('/').map(Number); resolve({ fps: +(a / (b || 1)).toFixed(3), duration: Number(j.format.duration) || 0, width: s.width, height: s.height }); }
      catch { resolve({ fps: 25, duration: 0, width: 0, height: 0 }); }
    });
  });
  probeCache.set(k, p); if (probeCache.size > 200) probeCache.delete(probeCache.keys().next().value);
  return p;
}
export function tcOf(t, fps) {
  const fi = Math.max(1, Math.round(fps || 25)), idx = Math.max(0, Math.round(Number(t) * fi)), ss = Math.floor(idx / fi), ff = idx - ss * fi;
  const h = Math.floor(ss / 3600), m = Math.floor((ss % 3600) / 60), s = ss % 60, pad = (n) => String(n).padStart(2, '0');
  return `${h ? h + ':' + pad(m) : pad(m)}:${pad(s)}.${pad(ff)}`;
}

// ---------- notes ----------
const newId = () => 'n' + Date.now().toString(36) + Math.random().toString(36).slice(2, 5);
const clean = (s, n) => String(s ?? '').replace(/\r/g, '').trim().slice(0, n);
function pngFrom(dataUrl, what) {
  const m = /^data:image\/png;base64,([A-Za-z0-9+/=]+)$/.exec(String(dataUrl || ''));
  if (!m) throw new Bad(`The ${what} was not a PNG picture.`);
  const buf = Buffer.from(m[1], 'base64');
  if (buf.length > 6 * 1024 * 1024 || buf.subarray(0, 4).toString('hex') !== '89504e47') throw new Bad(`The ${what} is too big or not a PNG.`);
  return buf;
}
const live = (n) => !n.removed;
export function countNotes(notes) { const c = { open: 0, fixing: 0, fixed: 0, wontfix: 0, total: 0 }; for (const n of notes.filter(live)) { c[n.status] = (c[n.status] || 0) + 1; c.total++; } return c; }
// { "<file>": {open, fixing, fixed, wontfix, total} } for one job: files with no notes are left out
export function notesSummary(jobId) {
  if (!OK_ID.test(String(jobId))) return null;
  const s = readJSON(stateFile(path.join(jobsRoot(), String(jobId))));
  if (!s || !Array.isArray(s.notes) || !s.notes.some(live)) return null;
  const out = {}; for (const n of s.notes.filter(live)) { const c = (out[n.file] ||= { open: 0, fixing: 0, fixed: 0, wontfix: 0, total: 0 }); c[n.status] = (c[n.status] || 0) + 1; c.total++; }
  return out;
}
export const openNoteCount = (jobId, rel) => { const c = (notesSummary(jobId) || {})[String(rel).replace(/\\/g, '/')]; return c ? c.open + c.fixing : 0; };

async function addNote(body) {
  let f; try { f = resolveFile(body.job, body.file); } catch (e) { if (e instanceof Bad && e.code === 404) throw new Bad('This video is being rebuilt with your fixes. Add the note when the new version is ready, or use Add more on a note you already have.', 409); throw e; }
  const t = Number(body.t);
  if (!Number.isFinite(t) || t < 0) throw new Bad('Pause the video where the problem is, then add the note.');
  const text = clean(body.text, 2000);
  if (!text && !body.drawing) throw new Bad('Write what is wrong, or draw on the frame.');
  const pr = await probe(f), id = newId();
  if (pr.duration && t > pr.duration + 1) throw new Bad('That time is past the end of the video.');
  let drawing = null, overlay = null;
  if (body.drawing) {
    const dd = path.join(f.dir, 'review-drawings'); fs.mkdirSync(dd, { recursive: true });
    fs.writeFileSync(path.join(dd, id + '.png'), pngFrom(body.drawing, 'drawing')); drawing = `review-drawings/${id}.png`;
    if (body.overlay) { fs.writeFileSync(path.join(dd, id + '.overlay.png'), pngFrom(body.overlay, 'drawing')); overlay = `review-drawings/${id}.overlay.png`; }
  }
  let note, ver;
  mutate(f.dir, (s) => {
    ver = commitVersion(s, f);
    const now = new Date().toISOString();
    note = { id, job: f.job, file: f.rel, version: ver.n, version_key: ver.key, t: +t.toFixed(3), tc: tcOf(t, pr.fps), text, ...(drawing ? { drawing } : {}), ...(overlay ? { drawing_overlay: overlay } : {}),
      author: clean(body.author, 40) || 'Ty', ...(body.ear_id ? { kind: 'name-ear', ear_id: String(body.ear_id).slice(0, 120) } : {}), status: 'open', fixed_in_version: null, reply: null, created: now, updated: now, history: [{ at: now, status: 'open', by: clean(body.author, 40) || 'Ty' }] };
    s.notes.push(note);
  });
  ensureCopy(f, ver).catch(() => {}); // save this render so the next one can be compared with it (background; the note is already saved)
  try { if (hooks.noteAdded) hooks.noteAdded(note); } catch (e) { console.log('autofix hook failed:', e.message); } // Ty's note starts its own fix (studio/autofix.mjs)
  return note;
}
function findNote(id, jobId) {
  const jobs = jobId ? [String(jobId)] : (fs.existsSync(jobsRoot()) ? fs.readdirSync(jobsRoot()) : []);
  for (const j of jobs) {
    if (!OK_ID.test(j)) continue;
    const dir = path.join(jobsRoot(), j), s = readJSON(stateFile(dir));
    if (s && Array.isArray(s.notes) && s.notes.some((n) => n.id === id)) return { job: j, dir };
  }
  return null;
}
export function updateNote(id, body) {
  const hit = findNote(id, body.job);
  if (!hit) throw new Bad('No note with that id.', 404);
  let out, added = false;
  mutate(hit.dir, (s) => {
    const n = s.notes.find((x) => x.id === id), now = new Date().toISOString(), by = clean(body.by || body.reply_by, 40) || 'team';
    if (body.status !== undefined) {
      if (!STATUSES.includes(body.status)) throw new Bad('status must be open, fixing, fixed or wontfix.');
      if (n.status !== body.status) (n.history ||= []).push({ at: now, status: body.status, by });
      n.status = body.status;
      if (body.status === 'fixed') {
        let v = Number(body.fixed_in_version);
        if (!Number.isInteger(v) || v < 1) { // the file as it is now
          try { const f = resolveFile(n.job, n.file); const cur = versionOf(s, f).rec; v = cur.n; } catch { v = n.version + 1; }
        }
        n.fixed_in_version = v; n.fixed_at = now;
      } else if (body.status === 'open' || body.status === 'fixing') { n.fixed_in_version = null; delete n.fixed_at; }
    }
    if (body.reply !== undefined) { n.reply = clean(body.reply, 600) || null; n.reply_by = n.reply ? by : null; n.reply_at = n.reply ? now : null; }
    if (body.add_text !== undefined) { // Ty adds more to a note (17 Nov: "when I reopen let me put more notes"); it reopens the note and starts a fix
      const t = clean(body.add_text, 2000);
      if (!t) throw new Bad('Write what else is wrong.');
      const when = new Date(now).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
      n.text = (n.text ? n.text + String.fromCharCode(10, 10) : '') + `Added ${when}: ${t}`;
      (n.followups ||= []).push({ at: now, by, text: t });
      if (n.status !== 'open') { (n.history ||= []).push({ at: now, status: 'open', by }); n.status = 'open'; n.fixed_in_version = null; delete n.fixed_at; }
      added = true;
    }
    if (body.remove) n.removed = now;
    n.updated = now;
    out = n;
  });
  if (added) { try { if (hooks.noteAdded) hooks.noteAdded(out); } catch (e) { console.log('autofix hook failed:', e.message); } }
  return out;
}
export function allNotes({ job, file, status, includeRemoved } = {}) {
  const jobs = job ? [String(job)] : (fs.existsSync(jobsRoot()) ? fs.readdirSync(jobsRoot()) : []);
  const want = status ? new Set(String(status).split(',')) : null;
  const out = [];
  for (const j of jobs) {
    if (!OK_ID.test(j)) continue;
    const s = readJSON(stateFile(path.join(jobsRoot(), j)));
    if (!s || !Array.isArray(s.notes)) continue;
    for (const n of s.notes) if ((includeRemoved || live(n)) && (!file || n.file === String(file).replace(/\\/g, '/')) && (!want || want.has(n.status))) out.push(n);
  }
  return out.sort((a, b) => a.job.localeCompare(b.job) || a.file.localeCompare(b.file) || a.t - b.t);
}
// what is waiting on the TEAM (Ty's notes with no fix yet): one row per job + file; read by Needs you and the Home page
export function teamQueue() {
  const rows = new Map();
  for (const n of allNotes({ status: 'open,fixing' })) {
    if (jobArchived(n.job)) continue;
    const k = n.job + '|' + n.file, r = rows.get(k) || { job: n.job, file: n.file, open: 0, fixing: 0, first_t: n.t, first_tc: n.tc };
    r[n.status]++; rows.set(k, r);
  }
  return [...rows.values()].map((r) => {
    const j = readJob(r.job) || {}, o = j.outputs || {};
    const long = o.video === r.file;
    const num = /short-?(\d+)/i.exec(path.posix.basename(r.file)), what = `${String(j.story || j.title || r.job).split(/[:(,]/)[0].trim()} ${long ? 'video' : num ? 'Short ' + num[1] : 'Short'}`;
    let state = ''; try { state = (hooks.describe && hooks.describe(r.job, r.file)) || ''; } catch {}
    return { ...r, state, kind: long ? 'long' : 'short', title: `${plural(r.open + r.fixing, 'note')} from Ty on ${what}`, what, href: `/static/review.html?job=${encodeURIComponent(r.job)}&file=${encodeURIComponent(r.file)}` };
  });
}

// Ty's notes the team fixed in the last 12 hours, one row per job + file with the newest reply (Home, "Fixed 6:24 PM", 16 Nov 2026)
export function recentFixes(hours = 12, limit = 3) {
  const since = Date.now() - hours * 3600e3, rows = new Map();
  for (const n of allNotes({ status: 'fixed' })) {
    const at = Date.parse(n.fixed_at || ''); if (!(at >= since) || jobArchived(n.job)) continue;
    const k = n.job + '|' + n.file, r = rows.get(k);
    if (!r || at > r.at) rows.set(k, { job: n.job, file: n.file, at, count: (r ? r.count : 0) + 1, reply: n.reply || '', by: n.reply_by || '', t: n.t });
    else r.count++;
  }
  return [...rows.values()].sort((a, b) => b.at - a.at).slice(0, limit).map((r) => {
    const j = readJob(r.job) || {}, o = j.outputs || {}, long = o.video === r.file;
    const num = /short-?(\d+)/i.exec(path.posix.basename(r.file)), what = `${String(j.story || j.title || r.job).split(/[:(,]/)[0].trim()} ${long ? 'video' : num ? 'Short ' + num[1] : 'Short'}`;
    return { job: r.job, file: r.file, at: new Date(r.at).toISOString(), count: r.count, reply: r.reply, by: r.by, what, href: `/static/review.html?job=${encodeURIComponent(r.job)}&file=${encodeURIComponent(r.file)}&t=${r.t}` };
  });
}

// ---------- the shot scan and the filmstrip thumbnails ----------
function cacheDir(f) { return path.join(f.dir, 'review', 'cache', `${slug(f.rel)}.${f.key}`); }
const scanQueue = []; let scanBusy = false; const scanQueued = new Set();
function pumpScans() {
  if (scanBusy || !scanQueue.length) return;
  const f = scanQueue.shift(); scanBusy = true;
  const dir = cacheDir(f);
  const child = spawn(process.execPath, [SCAN_TOOL, f.full, dir, f.key], { windowsHide: true, stdio: 'ignore' });
  try { os.setPriority(child.pid, os.constants.priority.PRIORITY_BELOW_NORMAL); } catch {}
  const done = () => { scanBusy = false; scanQueued.delete(dir); setTimeout(pumpScans, 100); };
  child.on('error', () => { writeProgress(dir, { state: 'failed', error: 'The scan could not start.' }); done(); });
  child.on('exit', () => { prune(f); done(); });
}
function writeProgress(dir, o) { try { fs.mkdirSync(dir, { recursive: true }); atomicWrite(path.join(dir, 'progress.json'), JSON.stringify({ ...o, at: Date.now() })); } catch {} }
function prune(f) { // keep the newest 4 cache folders of this file
  try {
    const root = path.dirname(cacheDir(f)), pre = slug(f.rel) + '.';
    const dirs = fs.readdirSync(root).filter((d) => d.startsWith(pre)).map((d) => ({ d, t: fs.statSync(path.join(root, d)).mtimeMs })).sort((a, b) => b.t - a.t);
    for (const x of dirs.slice(4)) fs.rmSync(path.join(root, x.d), { recursive: true, force: true });
  } catch {}
}
function scanState(f, start = true) {
  const dir = cacheDir(f), done = readJSON(path.join(dir, 'scan.json'));
  if (done && done.v === 1) return { state: 'ready', scan: done };
  const pg = readJSON(path.join(dir, 'progress.json'));
  if (pg && pg.state === 'failed') return { state: 'failed', error: pg.error || 'The scan failed.' };
  const fresh = pg && Date.now() - pg.at < 90000;
  if ((pg && fresh && (pg.state === 'scanning' || pg.state === 'queued')) || scanQueued.has(dir)) return { state: 'scanning', pct: pg ? pg.pct || 0 : 0 };
  if (!start) return { state: 'none' };
  scanQueued.add(dir); writeProgress(dir, { state: 'queued', pct: 0 }); scanQueue.push(f); pumpScans();
  return { state: 'scanning', pct: 0 };
}
const thumbQueue = []; let thumbBusy = 0; const thumbWait = new Map();
function pumpThumbs() {
  while (thumbBusy < 2 && thumbQueue.length) {
    const job = thumbQueue.shift(); thumbBusy++;
    const child = execFile('ffmpeg', ['-v', 'error', '-nostdin', '-threads', '1', '-ss', String(job.ts), '-i', job.f.full, '-frames:v', '1', '-vf', 'scale=-2:108', '-q:v', '5', '-y', job.out + '.tmp.jpg'], { windowsHide: true, timeout: 30000 }, () => {
      try { if (fs.existsSync(job.out + '.tmp.jpg')) fs.renameSync(job.out + '.tmp.jpg', job.out); } catch {}
      thumbBusy--; thumbWait.delete(job.out); job.resolve(fs.existsSync(job.out) ? job.out : null); pumpThumbs();
    });
    try { os.setPriority(child.pid, os.constants.priority.PRIORITY_BELOW_NORMAL); } catch {}
  }
}
function thumbFor(f, scan, i, front = true) {
  const sh = scan.shots[i]; if (!sh) return Promise.resolve(null);
  const out = path.join(cacheDir(f), 't', `${i}.jpg`);
  if (fs.existsSync(out)) return Promise.resolve(out);
  if (thumbWait.has(out)) return thumbWait.get(out);
  fs.mkdirSync(path.dirname(out), { recursive: true });
  const fr = 1 / (scan.fps || 25), ts = Math.max(0, sh.start + (sh.flash ? 0 : Math.min(sh.len / 2, 0.4)) + fr * 0.2);
  const p = new Promise((resolve) => { const j = { f, ts: ts.toFixed(3), out, resolve }; front ? thumbQueue.unshift(j) : thumbQueue.push(j); });
  thumbWait.set(out, p); pumpThumbs();
  return p;
}
const warmed = new Set();
function warm(f, scan) { const d = cacheDir(f); if (warmed.has(d)) return; warmed.add(d); scan.shots.forEach((_, i) => { thumbFor(f, scan, i, false); }); }

// ---------- what the page needs ----------
function siblingsOf(job) {
  const o = job.outputs || {}, rs = job.review_state || {};
  const long = [o.video, rs.render].filter(Boolean);
  const cuts = Object.entries(o).filter(([k, v]) => /^video_/.test(k) && typeof v === 'string' && v).map(([, v]) => v);
  const list = [...long, ...cuts, ...(Array.isArray(o.shorts) ? o.shorts : [])].map((x) => String(x).replace(/\\/g, '/'));
  return [...new Set(list)].filter((x) => /\.(mp4|mov|webm)$/i.test(x));
}
function labelFor(job, rel, dir) {
  const o = job.outputs || {};
  if (o.video === rel) return 'The long video';
  let sj = readJSON(path.join(dir, 'shorts.json')); sj = Array.isArray(sj) ? sj : ((sj && (sj.shorts || sj.clips)) || []);
  const c = sj.find((x) => x.file && String(rel).endsWith(x.file));
  const num = /short-?(\d+)(t?)/i.exec(path.posix.basename(rel));
  const base = num ? `Short ${num[1]}${num[2] ? ' (TikTok cut)' : ''}` : path.posix.basename(rel);
  return c && (c.title || c.hook) ? `${base}: ${String(c.title || c.hook).slice(0, 70)}` : base;
}
function siblingList(jobId, job, dir, current) {
  const o = job.outputs || {}, sum = notesSummary(jobId) || {};
  return siblingsOf(job).filter((x) => { if (x === current || sum[x]) return true; try { resolveFile(jobId, x); return true; } catch { return false; } })
    .map((x) => ({ file: x, label: labelFor(job, x, dir), kind: o.video === x ? 'long' : 'short', ...(sum[x] || {}) }));
}
// the page while the file is being rebuilt (see resolveOrSaved)
async function rebuildingInfo(jobId, saved) {
  const { f, rebuilding: rb } = saved, rel = rb.orig, dir = path.join(jobsRoot(), String(jobId));
  const job = readJob(jobId) || { id: String(jobId), outputs: {} }, o = job.outputs || {}, s = readState(dir);
  const notes = s.notes.filter(live).filter((n) => n.file === rel).sort((a, b) => a.t - b.t), counts = countNotes(notes);
  const all = s.versions[rel] || [], last = rb.rec || all[all.length - 1] || null;
  const pr = f ? await probe(f) : { fps: 25, duration: 0, width: 0, height: 0 };
  const versions = all.map((v) => { const c = copyInfo(dir, v); return { n: v.n, key: v.key, rendered_at: new Date(v.mtime * 1000).toISOString(), size: v.size, current: false, copy_state: c.state, copy_url: c.url, notes: notes.filter((n) => n.version === v.n).length }; });
  const sc = f ? scanState(f, false) : { state: 'rebuilding' };
  if (sc.state === 'ready') warm(f, sc.scan);
  return {
    job: String(jobId), file: rel, title: String(job.story || job.title || jobId), label: labelFor(job, rel, dir), kind: o.video === rel ? 'long' : 'short',
    rebuilding: { has_copy: !!f, copy_version: rb.rec ? rb.rec.n : null },
    url: f ? `/files/${encodeURIComponent(jobId)}/${f.rel.split('/').map(encodeURIComponent).join('/')}?v=${f.key}` : null,
    fps: pr.fps, duration: pr.duration, width: pr.width, height: pr.height,
    version: { n: last ? last.n : 1, key: f ? f.key : 'rebuilding', rendered_at: last ? new Date(last.mtime * 1000).toISOString() : null, size: last ? last.size : 0 }, versions,
    notes, counts, gate: { state: 'pending', problems: [] }, approve: null, ears: (() => { try { return earsForFile(String(jobId), rel); } catch { return []; } })(),
    siblings: siblingList(String(jobId), job, dir, rel),
    scan: sc.state === 'ready' ? { state: 'ready' } : { state: sc.state, pct: sc.pct, error: sc.error },
  };
}
async function fileInfo(jobId, rel) {
  const saved = resolveOrSaved(jobId, rel);
  if (saved.rebuilding) return rebuildingInfo(jobId, saved);
  const f = saved.f, job = readJob(f.job) || { id: f.job, outputs: {} };
  const o = job.outputs || {}, pr = await probe(f), s = readState(f.dir), notes = s.notes.filter(live).filter((n) => n.file === f.rel).sort((a, b) => a.t - b.t);
  const cur = versionOf(s, f).rec, counts = countNotes(notes);
  const versions = [...(s.versions[f.rel] || []), ...(versionOf(s, f).saved ? [] : [cur])].map((v) => { const c = copyInfo(f.dir, v); return { n: v.n, key: v.key, rendered_at: new Date(v.mtime * 1000).toISOString(), size: v.size, current: v.key === f.key, copy_state: c.state, copy_url: c.url, notes: notes.filter((n) => n.version === v.n).length }; });
  const gate = gateStatus(f.job, f.rel);
  const isLong = o.video === f.rel, inShorts = (Array.isArray(o.shorts) ? o.shorts : []).map((x) => String(x).replace(/\\/g, '/')).includes(f.rel);
  const open = counts.open + counts.fixing;
  const reasons = [];
  if (open) reasons.push(`${plural(open, 'note')} still open`);
  if (gate.state !== 'pass') reasons.push(gate.state === 'fail' ? 'a check failed on this file' : 'still being checked');
  let approve = null;
  if (isLong || inShorts) {
    const approved = isLong ? !!job.approved_by_ty : clipApproved(f.job, job, f.rel);
    approve = { kind: isLong ? 'long' : 'clip', story_wide: isLong && !job.approved_clips, approved, can: !reasons.length, reasons, label: isLong ? (job.approved_clips ? 'Approve the long video' : 'Approve & schedule') : 'Approve this Short' };
  }
  const sc = scanState(f, true);
  if (sc.state === 'ready') warm(f, sc.scan);
  return {
    job: f.job, file: f.rel, title: String(job.story || job.title || f.job), label: labelFor(job, f.rel, f.dir), kind: isLong ? 'long' : 'short',
    url: `/files/${encodeURIComponent(f.job)}/${f.rel.split('/').map(encodeURIComponent).join('/')}?v=${f.key}`,
    fps: pr.fps, duration: pr.duration, width: pr.width, height: pr.height,
    version: { n: cur.n, key: cur.key, rendered_at: new Date(f.st.mtimeMs).toISOString(), size: f.st.size }, versions,
    notes, counts, gate: { state: gate.state, problems: gate.problems }, approve, ears: earsForFile(f.job, f.rel),
    rebuilding: null,
    siblings: siblingList(f.job, job, f.dir, f.rel),
    scan: sc.state === 'ready' ? { state: 'ready' } : { state: sc.state, pct: sc.pct, error: sc.error },
  };
}

// ---------- routes ----------
const THUMB_HEADERS = { 'Content-Type': 'image/jpeg', 'Cache-Control': 'public, max-age=86400' };
export async function handle(req, res, url, p, { send, readBody }) {
  if (!p.startsWith('/api/review/')) return false;
  const q = (k) => url.searchParams.get(k) || '';
  try {
    const route = p.slice('/api/review/'.length);
    if (route === 'cut' || route.startsWith('cut/')) return await tycut.handle(req, res, url, route, { send, readBody });
    if (req.method === 'GET' && route === 'file') {
      let rel = q('file');
      if (!rel) { const j = readJob(q('job')) || {}; rel = String((j.outputs && j.outputs.video) || (j.review_state && j.review_state.render) || ((j.outputs && j.outputs.shorts) || [])[0] || ''); }
      send(res, 200, await fileInfo(q('job'), rel)); return true;
    }
    if (req.method === 'GET' && route === 'shots') {
      const saved = resolveOrSaved(q('job'), q('file')), f = saved.f;
      if (saved.rebuilding && !f) { send(res, 200, { state: 'rebuilding' }); return true; }
      const sc = scanState(f, !saved.rebuilding); // a saved copy is never scanned while the new one renders (the PC is busy); a cached scan still shows
      if (sc.state === 'none') { send(res, 200, { state: 'rebuilding' }); return true; }
      if (sc.state !== 'ready') { send(res, 200, { state: sc.state, pct: sc.pct || 0, error: sc.error }); return true; }
      warm(f, sc.scan);
      const shots = sc.scan.shots;
      send(res, 200, { state: 'ready', fps: sc.scan.fps, duration: sc.scan.duration, key: f.key, shots, short_shots: shots.filter((s) => s.short || s.flash).length, scanned_at: sc.scan.scanned_at, scan_s: sc.scan.scan_s });
      return true;
    }
    if (req.method === 'GET' && route === 'thumb') {
      const saved = resolveOrSaved(q('job'), q('file')), f = saved.f;
      if (!f) { send(res, 404, { error: 'The video is rendering.' }); return true; }
      const sc = scanState(f, false);
      if (sc.state !== 'ready') { send(res, 404, { error: 'Still scanning.' }); return true; }
      const img = await thumbFor(f, sc.scan, Number(q('i')), true);
      if (!img) { send(res, 404, { error: 'No picture yet.' }); return true; }
      res.writeHead(200, { ...THUMB_HEADERS, 'Content-Length': fs.statSync(img).size }); fs.createReadStream(img).pipe(res); return true;
    }
    if (req.method === 'GET' && route === 'notes') { send(res, 200, { notes: allNotes({ job: q('job') || undefined, file: q('file') || undefined, status: q('status') || undefined }) }); return true; }
    if (req.method === 'GET' && route === 'open') {
      const notes = allNotes({ status: url.searchParams.has('all') ? undefined : 'open,fixing' }).filter((n) => !jobArchived(n.job));
      send(res, 200, { at: new Date().toISOString(), count: notes.length, notes: notes.map((n) => ({ ...n, drawing_path: n.drawing ? path.join(jobsRoot(), n.job, n.drawing) : undefined })), team: teamQueue() }); return true;
    }
    if (req.method === 'POST' && route === 'notes') { send(res, 200, { note: await addNote(await readBody(req, 14e6)) }); return true; }
    // Ty's ear on names the gate could not judge (studio/ear.mjs): list, and Yes (writes the override, re-runs the name gate) / No (a note for the team)
    if (req.method === 'GET' && route === 'ears') { send(res, 200, { ears: pendingEars(q('job')) }); return true; }
    if (req.method === 'POST' && route === 'ear') {
      const b = await readBody(req, 5000);
      try { send(res, 200, await answerEar(String(b.job || ''), String(b.id || ''), String(b.answer || ''), { addNote })); } catch (e) { send(res, e.code || 500, { error: e.message }); }
      return true;
    }
    const m = /^notes\/([\w.-]+)$/.exec(route);
    if (req.method === 'POST' && m) { send(res, 200, { note: updateNote(m[1], await readBody(req, 20000)) }); return true; }
  } catch (e) {
    send(res, e instanceof Bad ? e.code : 500, { error: e instanceof Bad ? e.message : 'Review hit a problem: ' + e.message }); return true;
  }
  send(res, 404, { error: 'not found' }); return true;
}
