// The gate ledger, read side (Chip, 16 Nov 2026; Ty: "The flashes, the mispronunciation should never happen again and never be shown to me.")
//
// <job>/gates.json is written by the gates (studio/tools/check-final-frames.py, name_gate.py via gates_ledger.py):
//   { entries: [{ file, size, mtime, key, gate: "final-frames" | "names", result: "PASS" | "FAIL", at, details }] }
// A video or Short is shown to Ty (review banner "ready", Needs you, an Approve button) ONLY when BOTH gates have a PASS for the file as it is NOW:
// the entry's size and mtime (whole seconds) must equal the file's. A re-rendered file with an old PASS is "Being checked". Nothing here writes.
// Python twin: studio/tools/gates_ledger.py status().
import fs from 'node:fs';
import path from 'node:path';
import { JOBS } from './config.mjs';

export const GATES = ['final-frames', 'names'];
const readJSON = (f) => { try { return JSON.parse(fs.readFileSync(f, 'utf8').replace(/^﻿/, '')); } catch { return null; } };
const dirOf = (id) => path.join(process.env.STUDIO_JOBS || JOBS, id);

// -> { state: 'pass' | 'fail' | 'checking', problems: [text], gates: { gate: 'PASS' | 'FAIL' | null } }
export function gateStatus(jobId, rel) {
  const dir = dirOf(jobId), rf = String(rel || '').replace(/\\/g, '/');
  const out = { state: 'checking', problems: [], gates: {} };
  let st;
  try {
    const full = path.resolve(dir, rf);
    if (!rf || !full.startsWith(path.resolve(dir) + path.sep)) { out.problems.push('no file'); return out; }
    st = fs.statSync(full);
  } catch { out.problems.push('file is missing'); return out; }
  const size = st.size, mt = Math.floor(st.mtimeMs / 1000);
  const led = readJSON(path.join(dir, 'gates.json'));
  const entries = led && Array.isArray(led.entries) ? led.entries : [];
  let state = 'pass';
  for (const g of GATES) {
    const e = entries.find((x) => x.file === rf && x.gate === g);
    const cur = e && e.size === size && Math.abs(Number(e.mtime) - mt) <= 1 ? e : null;
    out.gates[g] = cur ? cur.result : null;
    if (!cur) { out.problems.push(`${g}: ${e ? 'not run on this version of the file' : 'no entry'}`); if (state === 'pass') state = 'checking'; }
    else if (cur.result !== 'PASS') { out.problems.push(`${g}: FAIL`); state = 'fail'; }
  }
  // Marshal gate (Pixel, 19 Nov 2026): a Short written after MARSHAL_SINCE is approvable and shown only with Marshal's PASS on this exact file (Approve buttons, review page, approve route all read this).
  const mv = marshalStatus(jobId, rf);
  out.gates.marshal = mv.required ? (mv.state === 'pass' ? 'PASS' : mv.state === 'fix' ? 'FIX' : null) : undefined;
  if (mv.required && mv.state !== 'pass') { out.problems.push(mv.state === 'fix' ? "marshal: Marshal asked for a fix" : "marshal: waiting for Marshal's review"); if (state === 'pass') state = 'checking'; }
  out.state = state;
  if (state !== 'pass') { const why = tyApproval(jobId, rf, st.mtimeMs / 1000); if (why) { out.state = 'pass'; out.problems = []; out.exempt = why; } }
  return out;
}

// Ace's ruling, 16 Nov 2026: a file Ty approved AFTER it was last modified passes for that exact file ("approved by Ty after watching"); any later change removes it.
// Clip mode (job.json approved_clips): a Short needs its own approved_clips[file].at, the long video needs approved_by_ty + approved_at. Else approved_by_ty covers all outputs.
function tyApproval(jobId, rf, mtimeS) {
  const j = readJSON(path.join(dirOf(jobId), 'job.json')); if (!j) return null;
  const o = j.outputs || {}, norm = (f) => String(f || '').replace(/\\/g, '/');
  const isLong = rf === norm(o.video) || rf === norm(j.review_state && j.review_state.render);
  let at = null;
  if (j.approved_clips && typeof j.approved_clips === 'object' && !isLong) { const r = j.approved_clips[rf]; at = r && r.at ? Date.parse(r.at) / 1000 : null; }
  else if (j.approved_by_ty) at = j.approved_at ? Date.parse(j.approved_at) / 1000 : null;
  return at !== null && !isNaN(at) && at >= mtimeS - 1 ? `approved by Ty after watching (${new Date(at * 1000).toISOString().slice(0, 16)}Z, after the file was last modified)` : null;
}

// Marshal gate (Pixel, 19 Nov 2026; core.md s8: Ty sees a cut only after the gates, the judge and Marshal). Python twin: gates_ledger.py MARSHAL_SINCE / --marshal.
// Required of Short files (pro-short*) written after 19 Nov 2026 17:00 local, or any file that already has a marshal row. Needs a PASS row on the file's CURRENT size + mtime.
// -> { required, state: 'pass' | 'fix' | 'waiting' }
export const MARSHAL_SINCE = 1795125600;
export function marshalStatus(jobId, rel) {
  const dir = dirOf(jobId), rf = String(rel || '').replace(/\\/g, '/');
  let st; try { st = fs.statSync(path.join(dir, rf)); } catch { return { required: false, state: 'waiting' }; }
  const led = readJSON(path.join(dir, 'gates.json'));
  const e = ((led && Array.isArray(led.entries)) ? led.entries : []).find((x) => x.file === rf && x.gate === 'marshal');
  const mt = Math.floor(st.mtimeMs / 1000);
  if (!e && (mt < MARSHAL_SINCE || !path.basename(rf).startsWith('pro-short'))) return { required: false, state: 'pass' };
  if (!e || e.size !== st.size || Math.abs(Number(e.mtime) - mt) > 1) return { required: true, state: 'waiting' };
  return { required: true, state: e.result === 'PASS' ? 'pass' : 'fix' };
}

export const gatesPass =(jobId, rel) => gateStatus(jobId, rel).state === 'pass';

// 17 Nov 2026 (Ty: "I already approved Patterson"): a Short's approval counts only if it is newer than the file, the same test
// the uploader uses (schedule.py clip_approval_problems: file mtime > approval + 2 s blocks the post). Before this, a re-rendered
// Short kept showing "approved" on the Studio while the uploader would silently skip it, so Ty was never asked again.
export function clipApproved(jobId, job, rel) {
  const rf = String(rel || '').replace(/\\/g, '/');
  const r = ((job && job.approved_clips) || {})[rf];
  const at = r && r.at ? Date.parse(r.at) / 1000 : NaN;
  if (isNaN(at)) return false;
  try { return fs.statSync(path.join(dirOf(jobId), rf)).mtimeMs / 1000 <= at + 2; } catch { return true; }
}

// every output the Studio might show Ty: the long video, the review render, each Short
export function gatesFor(job) {
  const o = (job && job.outputs) || {};
  const files = new Set([o.video, job && job.review_state && job.review_state.render, ...(Array.isArray(o.shorts) ? o.shorts : [])].filter(Boolean).map((f) => String(f).replace(/\\/g, '/')));
  const map = {};
  for (const f of files) map[f] = gateStatus(job.id, f);
  return map;
}
