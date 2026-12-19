// "Needs you": everything that waits on Ty, in one list, plus one phone push per item.
// Ty, 16 Nov 2026: "the needs you section needs to be on top, and send me a phone notification that I am needed,
// bc I didn't even know they need a pronunciation."
//
// Reads only (cheap file reads, no Claude usage, writes nothing but its own small state file):
//   <job>/names-pick.json + names-pick-answers.json   a name with no pick yet            -> "Say it right"
//   <job>/subs-review.json + subs-fixes.json          tape lines nobody has checked      -> "Listen & fix"
//   job.json review_state                              shown "ready" and not yet approved -> watch the video
//   job.json approved_by_ty / approved_clips           a finished video or Short waiting for Approve
//   job.json review[]                                  an A/B pick with no pick yet
//   job.json needs_ty[]                                any open decision a job marks for Ty: {id?, title, note?, href?}
//   <media>/daily-shorts.json                          hot_swap.recommended === true and status "awaiting Ty"
//   <media>/alerts.json                                a posting problem (push only; Home draws its own "Got it" rows)
//   <job>/review-notes.json                            Ty's Review notes (16 Nov): a file with open or being-fixed notes is with the TEAM, so its ready / approve items are held back
//                                                      (GET /api/needs `team` lists them for Home's quiet "Waiting on the team" line); once every note is fixed the item returns, linked to Review
//
// Gate ledger (Chip, 16 Nov 2026; Ty: "The flashes, the mispronunciation should never happen again and never be shown to me."): a video or Short appears here (ready / approve /
//   Approve buttons) ONLY when <job>/gates.json has a PASS for BOTH gates (final-frames, names) on the CURRENT file (same size + mtime). Otherwise it is listed under `checking`
//   ("Being checked") and nothing is pushed. See studio/gates.mjs.
//
// Routes:  GET /api/needs  ->  { at, items: [{ id, ids, kind, job, verb, title, sub, note, href, say }] }
// Push:    startScheduler() checks every ~90 s. One push per new item (ids are kept in <media>/secrets/needs-push.json, so a
//          restart never repeats one), one reminder after 3 h if it is still waiting (never between 11 PM and 8 AM, max 1 per item).
//          More than 3 new items in one check become one "N things need you" push. The first run ever sends one digest, not a flood.
import fs from 'node:fs';
import path from 'node:path';
import { MEDIA, JOBS } from './config.mjs';
import { listJobs, reviewInfo, readJob, writeJob, jobDir } from './jobs.mjs';
import { jobArchived } from './archive.mjs';
import { pendingNames } from './names-pick.mjs';
import { gateStatus, clipApproved, marshalStatus } from './gates.mjs';
import { uncheckedLines } from './subs-review.mjs';
import * as push from './push.mjs';
import { notesSummary, teamQueue, recentFixes } from './review.mjs';
import { pendingEars } from './ear.mjs';
import { cutNeeds } from './tycut.mjs';
import { needsOtd as otdNeeds, failedOtd } from './onthisday.mjs';

const CHANNEL = 'The Empty Halls';
const DAILY = process.env.STUDIO_DAILY || path.join(MEDIA, 'daily-shorts.json');
const ALERTS = process.env.STUDIO_ALERTS || path.join(MEDIA, 'alerts.json');
const DONE_FILE = process.env.STUDIO_NEEDS_DONE || path.join(MEDIA, 'needs-done.json'); // Done on a card that belongs to no job (hot story, On this day)
const STATE = process.env.STUDIO_NEEDS_STATE || path.join(MEDIA, 'secrets', 'needs-push.json');
const JOBS_DIR = JOBS;
export const REMIND_AFTER_H = 3, QUIET_FROM = 23, QUIET_TO = 8, DIGEST_OVER = 3, EVERY_MS = 90 * 1000;

const readJSON = (f) => { try { return JSON.parse(fs.readFileSync(f, 'utf8').replace(/^﻿/, '')); } catch { return null; } };
const slug = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60);
const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + 's')}`;
const enc = encodeURIComponent;

// "Perfect Neighbor: she locked her door" -> "Perfect Neighbor Short" / "... video"
function jobLabel(j) {
  let base = String(j.title || j.story || j.id).split(/[:(]/)[0].replace(/\s+/g, ' ').trim() || j.id;
  if (base.length > 48) base = base.slice(0, 48).replace(/\s+\S*$/, '') + '...';
  const short = j.daily || /short/i.test(j.format || '') || j.lane === 'daily';
  return `${base} ${short ? 'Short' : 'video'}`;
}
const narrator = (j) => { const n = String(j.narrator || '').trim(); return n ? n[0].toUpperCase() + n.slice(1) : 'the narrator'; };
const quoteList = (names) => { const q = names.map((n) => `'${n}'`); return q.length === 1 ? q[0] : q.length === 2 ? `${q[0]} and ${q[1]}` : q.length === 3 ? `${q[0]}, ${q[1]} and ${q[2]}` : `${q[0]}, ${q[1]} and ${q.length - 2} more`; };

// ---------- the Shorts approval rule, same as studio/public/app.js clipState() ----------
const stable = (v) => Array.isArray(v) ? `[${v.map(stable).join(',')}]`
  : v && typeof v === 'object' ? `{${Object.keys(v).sort().map((k) => JSON.stringify(k) + ':' + stable(v[k])).join(',')}}` : JSON.stringify(v);
function snapOf(clip) {
  const s = {}; for (const [k, v] of Object.entries(clip)) if (!['post', 'status', 'replaced', 'duration_s'].includes(k)) s[k] = v;
  s.post_times = (clip.post || []).filter((p) => !p.skip).map((p) => `${p.platform}|${p.at}`).sort();
  return stable(s);
}
function waitingShorts(j, checking) {
  const files = (j.outputs && j.outputs.shorts) || [];
  if (!files.length) return [];
  const dir = path.join(JOBS_DIR, j.id), cuts = readJSON(path.join(dir, 'cuts.json'));
  const sj = readJSON(path.join(dir, 'shorts.json')), copies = Array.isArray(sj) ? sj : ((sj && (sj.shorts || sj.clips)) || []);
  const waiting = files.filter((f) => {
    const rec = (j.approved_clips || {})[f];
    if (rec) {
      if (!clipApproved(j.id, j, f)) return true; // the file was re-rendered after Ty's approval: he approves again
      const clip = copies.find((c) => c.file === f);
      if (!clip || !rec.snapshot || snapOf(clip) === stable(Object.fromEntries(Object.entries(rec.snapshot).filter(([k]) => !['post', 'status', 'replaced', 'duration_s'].includes(k))))) return false;
      return true; // changed after approval: Ty approves again
    }
    if (!cuts) return !!j.approved_clips;
    return (cuts.passed || []).includes(f);
  });
  // gate ledger: only a file with a PASS on both gates for its CURRENT version may be shown to Ty
  const shown = [];
  for (const f of waiting) {
    const g = gateStatus(j.id, f);
    const m = g.state === 'pass' ? marshalStatus(j.id, f) : null;   // Pixel 19 Nov 2026: Marshal must have a PASS on this exact file (core.md s8)
    if (m && m.state !== 'pass') { if (checking) checking.push({ file: f, state: 'checking', problems: [m.state === 'fix' ? 'marshal: Marshal asked for a fix' : 'marshal: waiting for Marshal\'s review'] }); }
    else if (g.state === 'pass') shown.push(f); else if (checking) checking.push({ file: f, state: g.state, problems: g.problems });
  }
  // the card shows only when EVERY listed Short has Marshal's PASS: one unreviewed file holds the whole card back
  if (shown.length && waiting.some((f) => marshalStatus(j.id, f).state !== 'pass')) { if (checking) for (const f of shown) checking.push({ file: f, state: 'checking', problems: ['marshal: held until every Short in the card is reviewed'] }); return []; }
  return shown;
}

// ---------- the list ----------
// Pixel 18 Nov 2026 (Ty: "when i approve it i need done button on every single needs you so it comes off my page").
// Done is stored as job.json needs_done[<item id>] = { done: true, done_at, ver } (job-less items: <media>/needs-done.json). `ver` is the file's
// mtime for an approve / Shorts card, so a new version of the file is a new card. Nothing is deleted; agents still read answered / approved fields.
const fver = (j, files) => { try { return files.map((f) => Math.round(fs.statSync(path.join(jobDir(j.id), String(f))).mtimeMs)).join(','); } catch { return ''; } };
const doneRec = (it, jobsDone, fileDone) => { if (it.flag_done) return { done: true, done_at: it.flag_done === 'yes' ? '' : it.flag_done, ver: '' }; const m = it.job ? (jobsDone[it.job] || {}) : fileDone; const r = m && m[it.id]; return r && r.done && String(r.ver || '') === String(it.ver || '') ? r : null; };
function build() {
  const b = buildAll(), jd = b.jobsDone, fd = (readJSON(DONE_FILE) || {});
  const items = [], done = [];
  for (const it of b.items) { const r = doneRec(it, jd, fd); if (r) done.push({ id: it.id, job: it.job, kind: it.kind, title: it.title, done_at: r.done_at || '' }); else items.push(it); }
  done.sort((x, y) => String(y.done_at).localeCompare(String(x.done_at)));
  return { items, checking: b.checking, done, all: b.items };
}
function buildAll() {
  const items = [], checking = [], jobsDone = {};
  const add = (it) => items.push({ note: '', say: '', ...it });
  // A hot swap on the daily schedule (Scout's 7 AM news desk; Ace runs hotswap.mjs approve/decline after Ty says so)
  const dd = readJSON(DAILY);
  for (const x of (dd && Array.isArray(dd.items) ? dd.items : [])) {
    const h = x && x.hot_swap;
    if (!h || h.recommended !== true || h.status !== 'awaiting Ty') continue;
    const t = String(h.title || h.story || x.title || 'a hot story').replace(/\s+/g, ' ').slice(0, 120);
    add({ id: `hot|${x.date}|${slug(t)}`, kind: 'hot', job: x.job || '', verb: 'Decide', title: `Hot today: ${t}`, sub: `Would swap with: ${String(x.title || x.story || '').slice(0, 100)}`,
      note: 'To approve or skip, tell Ace.', href: '/#home', say: `Needed: decide on the hot story "${t}", approve or skip (tell Ace)` });
  }
  const jobs = listJobs().filter((j) => j.kind === 'faceless' && j.channel === CHANNEL && !jobArchived(j.id) && !['cancelled', 'skipped'].includes(j.status));
  for (const j of jobs) {
    jobsDone[j.id] = j.needs_done && typeof j.needs_done === 'object' ? j.needs_done : {};
    const L = jobLabel(j), sub = String(j.story || j.title || j.id);
    const ns = notesSummary(j.id) || {};
    const held = (f) => { const c = ns[String(f || '').split(String.fromCharCode(92)).join('/')]; return !!c && c.open + c.fixing > 0; };   // Ty's notes on this file are still with the team
    const fixedN = (f) => { const c = ns[String(f || '').split(String.fromCharCode(92)).join('/')]; return c ? c.fixed : 0; };
    const rv = (f) => `/static/review.html?job=${enc(j.id)}&file=${enc(String(f || ''))}`;
    // 1. names with no pick
    const nm = pendingNames(j.id);
    if (nm.length) add({ id: `names|${j.id}`, ids: nm.map((n) => `names|${j.id}|${n}`), kind: 'names', job: j.id, verb: 'Listen and pick', title: `Pick how ${narrator(j)} says ${quoteList(nm)}`, sub,
      href: `/static/say-it-right.html?job=${enc(j.id)}`, say: `Needed: pick how ${narrator(j)} says ${quoteList(nm)} (${L})` });
    // 2. tape lines nobody has checked
    const sl = uncheckedLines(j.id);
    if (sl) add({ id: `subs|${j.id}`, kind: 'subs', job: j.id, verb: 'Listen and fix', title: `${plural(sl, 'tape line')} to check`, sub,
      href: `/static/listen.html?job=${enc(j.id)}`, say: `Needed: check ${plural(sl, 'tape line')} (${L})` });
    // 3. A/B picks the team asked for
    for (const r of (Array.isArray(j.review) ? j.review : [])) {
      if (!r || r.picked) continue;
      const audio = (r.options || []).every((o) => /\.(mp3|wav|m4a|ogg|flac)$/i.test(o.file || ''));
      const t = String(r.title || 'a choice');
      add({ id: `pick|${j.id}|${slug(t)}`, kind: 'pick', job: j.id, verb: audio ? 'Listen and pick' : 'Watch and pick', title: t, sub, href: `/#videos/${enc(j.id)}`, say: `Needed: ${audio ? 'listen and pick' : 'watch and pick'}: ${t} (${L})` });
    }
    // 4. any open decision a job marks for Ty (job.json needs_ty: [{id?, title, note?, href?}] or ["text"])
    for (const q of (Array.isArray(j.needs_ty) ? j.needs_ty : [])) {
      const o = typeof q === 'string' ? { title: q } : (q && typeof q === 'object' ? q : null);
      if (!o || !o.title || (o.answered && !o.done)) continue; // a plain answered question is finished; a Done one is kept so Undo can find it
      const t = String(o.title).replace(/\s+/g, ' ').slice(0, 140);
      const href = typeof o.href === 'string' && /^(\/|#)/.test(o.href) ? o.href : `/#videos/${enc(j.id)}`;
      add({ id: `ask|${j.id}|${slug(o.id || t)}`, kind: 'ask', flag_done: o.done ? (o.done_at || 'yes') : '', job: j.id, verb: 'Decide', title: t, sub, note: String(o.note || '').replace(/\s+/g, ' ').slice(0, 200), href, say: `Needed: ${t} (${L})` });
    }
    // 4b. a name the gate could not judge: Ty's ear (Yes writes the override and re-runs the name gate; No is a note for the team). Buttons are drawn by Home (app.js).
    for (const e of pendingEars(j.id)) {
      add({ id: `ear|${j.id}|${e.id}`, kind: 'ear', job: j.id, verb: 'Listen', title: `Listen: is "${e.name}" right? (${e.label}${e.tc ? ', ' + e.tc : ''})`, sub, note: 'Yes unblocks the file. No sends it back to the team.',
        href: `/static/review.html?job=${enc(j.id)}&file=${enc(e.file)}${e.t != null ? '&t=' + e.t : ''}`, ear: { id: e.id, job: j.id, file: e.file, from: e.from, to: e.to, name: e.name },
        say: `Needed: listen to "${e.name}" (${e.label}${e.tc ? ', ' + e.tc : ''}) and say yes or no` });
    }
    // 4c. a saved Cut (refused while the team was editing) that has now run: done, failed, or Ty has to pick it again (Pixel 17 Nov 2026; Ty acks it on the Cut panel)
    for (const c of cutNeeds(j.id)) {
      const tc = `${Math.floor(c.from / 60)}:${(c.from % 60).toFixed(2).padStart(5, '0')}`;
      add({ id: `cut|${j.id}|${c.id}`, kind: 'cut', job: j.id, verb: c.state === 'done' ? 'Check' : 'Pick again', title: c.state === 'done' ? `Your cut at ${tc} was applied` : c.state === 'repick' ? `Pick your cut at ${tc} again` : `Your cut at ${tc} did not go through`,
        sub, note: String(c.msg || '').slice(0, 220), href: `/static/review.html?job=${enc(j.id)}&file=${enc(c.file)}&t=${Math.max(0, c.from - 1).toFixed(2)}`, say: c.state === 'done' ? `Your saved cut was applied (${L})` : `Needed: your saved cut did not go through, pick it again (${L})` });
    }
    // 5. a video that passed review and waits for Ty to watch / approve
    const approvedAny = !!j.approved_by_ty || Object.keys(j.approved_clips || {}).length > 0;
    const ri = j.review_state ? reviewInfo(j) : null;
    const done = j.status === 'done' && j.outputs && j.outputs.video;
    if (ri && ri.shown === 'checking' && !approvedAny) checking.push({ job: j.id, kind: 'video', title: 'The new cut', file: String(ri.render || ''), state: (ri.gate && ri.gate.state) || 'checking', problems: (ri.gate && ri.gate.problems) || [], sub });
    if (ri && ri.shown === 'ready' && !approvedAny && ri.render_modified && !held(ri.render)) {
      add({ id: `ready|${j.id}|${ri.render_modified}`, kind: 'ready', job: j.id, verb: done ? 'Watch and approve' : 'Watch', title: done ? 'The long video is ready' : 'The new cut is ready to watch', sub, href: rv(ri.render),
        say: `Needed: watch the new cut (${L})` });
    } else if (done && !j.approved_by_ty && gateStatus(j.id, String(j.outputs.video)).state !== 'pass') {
      const g = gateStatus(j.id, String(j.outputs.video));
      checking.push({ job: j.id, kind: 'video', title: 'The long video', file: String(j.outputs.video), state: g.state, problems: g.problems, sub });
    } else if (done && !j.approved_by_ty && !held(j.outputs.video)) {
      add({ id: `approve|${j.id}${fixedN(j.outputs.video) ? '|f' + fixedN(j.outputs.video) : ''}`, kind: 'approve', ver: fver(j, [j.outputs.video]), job: j.id, verb: 'Watch and approve', title: fixedN(j.outputs.video) ? 'The long video is ready: your notes are fixed' : 'The long video is ready', sub, href: rv(j.outputs.video), say: `Needed: watch and approve (${L})` });
    }
    // 6. Shorts waiting for Approve
    const cs = [], ws0 = waitingShorts(j, cs), ws = ws0.filter((f) => !held(f));
    if (cs.length) checking.push({ job: j.id, kind: 'shorts', title: `${plural(cs.length, 'Short')}`, files: cs.map((c) => c.file), state: cs.some((c) => c.state === 'fail') ? 'fail' : 'checking', problems: [...new Set(cs.flatMap((c) => c.problems))], sub });
    if (ws.length) add({ id: `shorts|${j.id}`, ids: ws.map((f) => `short|${j.id}|${f}${fixedN(f) ? '|f' + fixedN(f) : ''}`), kind: 'shorts', ver: fver(j, ws), job: j.id, verb: 'Watch and approve', title: `${plural(ws.length, 'Short')} waiting for your OK`, sub, href: rv(ws[0]),
      say: `Needed: approve ${plural(ws.length, 'Short')} (${L})` });
  }
  // 7. posting problems: pushed here, drawn by Home itself (with its "Got it" button)
  const al = readJSON(ALERTS);
  for (const a of (Array.isArray(al) ? al : [])) {
    if (!a || !a.key || a.dismissed || a.resolved || jobArchived(a.job)) continue;
    if (a.kind === 'stall') { add({ id: `alert|${a.key}`, kind: 'alert', job: a.job || '', verb: 'Job stalled', title: 'A render stopped making progress', sub: String(a.problem || ''), href: '/#home', say: 'A render stopped making progress. Chip is looking at it.' }); continue; } // 19 Nov 2026: heavy.py stall watchdog
    if (a.kind === 'autofix') { add({ id: `alert|${a.key}`, kind: 'alert', job: a.job || '', verb: 'Fix stalled', title: 'A fix on your note stalled', sub: String(a.problem || ''), href: '/#home', say: 'A fix on your note stalled. Ace is looking at it.' }); continue; } // 16 Nov 2026: autofix.mjs (a timed-out or unfinished run)
    add({ id: `alert|${a.key}`, kind: 'alert', job: a.job || '', verb: 'Posting problem', title: `${a.platform || 'A post'}: ${a.kind === 'not_live' ? 'not live' : a.kind === 'playlist' ? 'not in its playlist' : 'nothing went out'}`, sub: String(a.problem || ''), href: '/#home',
      say: `Needed: look at a posting problem, ${String(a.platform || 'a post').replace(/_/g, ' ')} ${a.kind === 'not_live' ? 'is not live' : a.kind === 'playlist' ? 'is not in its playlist: add it by hand' : 'did not go out'}` });
  }
  // 8. On this day posts due within 48 h that Ty has not approved (studio/onthisday.mjs)
  try { for (const it of [...failedOtd(), ...otdNeeds(Date.now(), checking)]) add(it); } catch {}
  const ORDER = ['hot', 'alert', 'cut', 'names', 'ear', 'subs', 'pick', 'ask', 'otd', 'ready', 'approve', 'shorts'];
  for (const it of items) it.ids = it.ids && it.ids.length ? it.ids : [it.id];
  return { items: items.sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind)), checking, jobsDone };
}
export function needsItems() { return build().items; }
// The check script (studio/tools/check-needs-done.mjs): every open item, and the ones Ty marked Done
export function needsDoneInfo() { const b = build(); return { open: b.items, done: b.done }; }
// "Being checked": finished files waiting on the gate ledger. Shown quietly on Home; never pushed.
export function checkingItems() { return build().checking; }

// ---------- the push state (never OneDrive: <media>/secrets) ----------
let state = null;
function load() {
  if (state) return state;
  const d = readJSON(STATE);
  state = d && typeof d === 'object' && d.sent ? d : { created: null, sent: {} };
  return state;
}
function save() {
  fs.mkdirSync(path.dirname(STATE), { recursive: true });
  const tmp = STATE + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(state, null, 2));
  fs.renameSync(tmp, STATE);
}
const inQuietHours = (now) => { const h = now.getHours(); return h >= QUIET_FROM || h < QUIET_TO; };

// One check. `send(payload, opts)` defaults to the real web push; tests pass a fake. Returns what it did.
export async function tick({ now = new Date(), send = push.sendAll, items = needsItems(), devices = push.subscriptionCount(), persist = true } = {}) {
  const s = load(), did = { first_run: false, pushed: [], reminded: [], digest: 0, skipped: '' };
  if (!devices) { did.skipped = 'no device is subscribed'; return did; } // nothing is marked sent, so a later subscriber still hears about what is open
  const mark = (ids, extra = {}) => { dirty = true; for (const id of ids) s.sent[id] = { at: now.toISOString(), ...(s.sent[id] || {}), ...extra }; };
  const tell = async (payload, opts) => { const r = await send(payload, opts); return r && r.sent > 0; };
  const url = (it) => it.href || '/#home';
  const open = items;
  let dirty = false;

  // first run ever: what is open now is already on Ty's screen at the top of Home. One digest, no flood, no reminders for these.
  if (!s.created) {
    s.created = now.toISOString(); did.first_run = true;
    if (open.length) {
      const ok = await tell({ title: 'Needs you', body: `${plural(open.length, 'thing')} ${open.length === 1 ? 'is' : 'are'} waiting on you. Tap to see ${open.length === 1 ? 'it' : 'them'}.`, url: '/#home', tag: 'needs-digest' }, { ttl: 6 * 3600 });
      if (!ok) { s.created = null; return { ...did, skipped: 'digest not delivered, will try again' }; }
      did.digest = open.length;
    }
    for (const it of open) mark(it.ids, { seeded: true, reminded: true });
    if (persist) save();
    return did;
  }

  const fresh = open.filter((it) => it.ids.some((id) => !s.sent[id] && !(it.kind === 'ready' && push.wasSent(id))));
  for (const it of open) for (const id of it.ids) if (!s.sent[id] && it.kind === 'ready' && push.wasSent(id)) mark([id], { reminded: true, via: 'push.mjs' });
  if (fresh.length > DIGEST_OVER) {
    if (await tell({ title: 'Needs you', body: `${fresh.length} new things are waiting on you. Tap to see them.`, url: '/#home', tag: 'needs-digest' }, { ttl: 6 * 3600 })) {
      for (const it of fresh) mark(it.ids); did.digest = fresh.length;
    }
  } else {
    for (const it of fresh) {
      if (await tell({ title: 'Needs you', body: it.say, url: url(it), tag: 'needs-' + slug(it.id) }, { ttl: 12 * 3600 })) { mark(it.ids); did.pushed.push(it.id); }
    }
  }
  // one reminder, 3 h after the first push, never in the quiet hours; it waits for 8 AM instead
  if (!inQuietHours(now)) {
    for (const it of open) {
      const rec = it.ids.map((id) => s.sent[id]).filter(Boolean);
      if (!rec.length || rec.length < it.ids.length || rec.some((r) => r.reminded)) continue;
      const first = Math.min(...rec.map((r) => Date.parse(r.at)));
      if (now - first < REMIND_AFTER_H * 3600e3) continue;
      if (await tell({ title: 'Still waiting on you', body: it.say.replace(/^Needed:/, 'Still needed:'), url: url(it), tag: 'needs-' + slug(it.id) }, { ttl: 12 * 3600 })) { mark(it.ids, { reminded: now.toISOString() }); did.reminded.push(it.id); }
    }
  }
  // forget old records after 30 days (an item that is still open keeps its record, so it never pushes twice)
  const live = new Set(open.flatMap((it) => it.ids));
  for (const [k, v] of Object.entries(s.sent)) if (!live.has(k) && Date.parse(v.at) < now - 30 * 86400e3) { delete s.sent[k]; dirty = true; }
  if (persist && dirty) save();
  return did;
}

let running = false;
export function startScheduler() {
  const run = async () => {
    if (running) return; running = true;
    try { const r = await tick(); if (r.pushed.length || r.reminded.length || r.digest || r.first_run) console.log('needs push:', JSON.stringify(r)); }
    catch (e) { console.log('needs push failed:', e.message); }
    finally { running = false; }
  };
  setTimeout(run, 20000);
  setInterval(run, EVERY_MS);
  console.log('Needs-you push on (checks every 90 s)');
}

// Returns true when it answered the request.
export async function handle(req, res, url, p, { send }) {
  if (req.method === 'GET' && p === '/api/needs') { { const b = build(); send(res, 200, { at: new Date().toISOString(), items: b.items.filter((it) => it.kind !== 'alert'), done: b.done.filter((d) => d.kind !== 'alert').slice(0, 12), checking: b.checking, team: teamQueue(), team_recent: recentFixes() }); }; return true; }
  // Ty, 17 Nov 2026: "give me a button so I can get it out of Needs you". Pixel 18 Nov 2026: Done on EVERY card, whatever the kind.
  // POST /api/needs/done { id, job?, note?, undo? }. The server finds the card by id (so it knows its version), backs job.json up, then writes
  // needs_done[id] = { done: true, done_at, ver } (and on a needs_ty question also done / done_at / answered, which agents read). Undo removes them.
  if (req.method === 'POST' && p === '/api/needs/done') {
    let body = {};
    try { const chunks = []; let n = 0; for await (const c of req) { n += c.length; if (n > 20000) break; chunks.push(c); } body = JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}'); } catch { return send(res, 400, { error: 'bad request' }), true; }
    const id = String(body.id || '').slice(0, 300), undo = !!body.undo, nowIso = new Date().toISOString();
    const it = build().all.find((x) => x.id === id);
    if (!it) return send(res, 404, { error: 'That item is gone. Reload the page.' }), true;
    const stamp = nowIso.replace(/[:.]/g, '-');
    if (!it.job) { // no job: <media>/needs-done.json (tmp + rename)
      const m = readJSON(DONE_FILE) || {};
      try { if (fs.existsSync(DONE_FILE)) fs.copyFileSync(DONE_FILE, DONE_FILE.replace(/\.json$/, `.before-donebutton-${stamp}.json`)); } catch { return send(res, 500, { error: 'Could not back up the done list' }), true; }
      if (undo) delete m[id]; else m[id] = { done: true, done_at: nowIso, ver: it.ver || '' };
      const tmp = DONE_FILE + '.tmp'; fs.mkdirSync(path.dirname(DONE_FILE), { recursive: true }); fs.writeFileSync(tmp, JSON.stringify(m, null, 2)); fs.renameSync(tmp, DONE_FILE);
      return send(res, 200, { ok: true, undo }), true;
    }
    const jid = it.job;
    if (!/^[\w.-]+$/.test(jid)) return send(res, 400, { error: 'bad job' }), true;
    try { fs.copyFileSync(path.join(jobDir(jid), 'job.json'), path.join(jobDir(jid), `job.before-donebutton-${stamp}.json`)); } catch (e) { return send(res, 500, { error: 'Could not back up job.json' }), true; }
    const job = readJob(jid); // read again right before the write (sync, no await between) so an agent's change a moment ago is kept
    if (!job) return send(res, 404, { error: 'no such job' }), true;
    const nd = job.needs_done && typeof job.needs_done === 'object' ? job.needs_done : {};
    if (undo) delete nd[id]; else nd[id] = { done: true, done_at: nowIso, ver: it.ver || '' };
    if (Object.keys(nd).length) job.needs_done = nd; else delete job.needs_done;
    if (it.kind === 'ask') {
      const list = Array.isArray(job.needs_ty) ? job.needs_ty : [];
      const idx = list.findIndex((q) => { const o = typeof q === 'string' ? { title: q } : q; return o && o.title && `ask|${jid}|${slug(o.id || String(o.title).replace(/\s+/g, ' ').slice(0, 140))}` === id; });
      if (idx >= 0) {
        const o = typeof list[idx] === 'string' ? { title: list[idx] } : list[idx];
        if (undo) { delete o.done; delete o.done_at; delete o.answered; delete o.answer; delete o.answered_by; }
        else { o.done = true; o.done_at = nowIso; o.answered = nowIso; o.answer = String(body.note || '').replace(/\s+/g, ' ').trim().slice(0, 300) || 'Done (Ty)'; o.answered_by = 'Ty'; }
        list[idx] = o; job.needs_ty = list;
      }
    }
    writeJob(job);
    return send(res, 200, { ok: true, undo }), true;
  }
  return false;
}
