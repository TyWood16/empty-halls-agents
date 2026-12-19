// Job records: MEDIA/jobs/<id>/job.json. Shared by the server and the team's status CLI.
import { gateStatus } from './gates.mjs';
import fs from 'node:fs';
import path from 'node:path';
import { JOBS, STEPS, FACELESS_STEPS } from './config.mjs';

export function jobDir(id) { return path.join(JOBS, id); }
export function jobFile(id) { return path.join(jobDir(id), 'job.json'); }

export function readJob(id) {
  try { return JSON.parse(fs.readFileSync(jobFile(id), 'utf8')); } catch { return null; }
}

export function writeJob(job) {
  fs.mkdirSync(jobDir(job.id), { recursive: true });
  const tmp = jobFile(job.id) + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(job, null, 2));
  fs.renameSync(tmp, jobFile(job.id));
}

export function listJobs() {
  if (!fs.existsSync(JOBS)) return [];
  return fs.readdirSync(JOBS)
    .filter((d) => !/^zz-/i.test(d)) // 17 Nov: zz-* folders are agents' scratch tests, never shown to Ty
    // 17 Nov 2026 (Ty: "Why is there two"): a scratch copy of a job folder (e.g. zz-voicefix-test) keeps the original's job.json id;
    // skip any job whose id is not its folder name, so a job is never listed twice.
    .map((d) => { const j = readJob(d); return j && (!j.id || j.id === d) ? j : null; }).filter(Boolean)
    .sort((a, b) => (b.created || '').localeCompare(a.created || ''));
}

export function newJobId(sourceName) {
  const d = new Date();
  const stamp = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  // OBS names files "2026-11-07 09-22-04"; drop that date (the stamp already has it) and keep the time.
  const base = path.parse(sourceName).name.toLowerCase().replace(/^\d{4}-\d{2}-\d{2}[ _-]*/, '')
    .replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 30) || 'video';
  let id = `${stamp}-${base}`;
  for (let n = 2; fs.existsSync(jobDir(id)); n++) id = `${stamp}-${base}-${n}`;
  return id;
}

export function stepsFor(job) { return job && job.kind === 'faceless' ? FACELESS_STEPS : STEPS; }

export function setStep(job, step, note = '') {
  const STEPS = stepsFor(job);
  const now = new Date().toISOString();
  if (step === 'failed') {
    job.status = 'failed';
    job.note = note;
  } else {
    const i = STEPS.findIndex(([k]) => k === step);
    if (i < 0) throw new Error(`Unknown step "${step}". Use: ${STEPS.map(([k]) => k).join(', ')}, failed`);
    job.step = step;
    job.stepLabel = STEPS[i][1];
    job.percent = Math.round((i / (STEPS.length - 1)) * 100);
    job.note = note;
    job.status = step === 'done' ? 'done' : 'running';
  }
  job.history = [...(job.history || []), { step, note, at: now }];
  job.updated = now;
  return job;
}

// ---------- review state (Ty, 15 Nov 2026: "is this the current video or still working on changes?") ----------
// job.json review_state = { state: "working"|"reviewing"|"ready", since, what, render, render_at?, passed?: { judge, marshal, at } }.
// reviewInfo() reads the render file's modified time and says what Ty should see. Jobs without review_state get null (old jobs show nothing).
// shown: "working" | "reviewing" | "ready" | "checking" (marked ready but the gate ledger has no PASS for both gates on this exact file) | "changed" (it was marked ready, but the render file is newer than the review that passed it).
export function reviewInfo(job) {
  const rs = job && job.review_state;
  if (!rs || typeof rs !== 'object' || !['working', 'reviewing', 'ready'].includes(rs.state)) return null;
  const rel = String(rs.render || (job.outputs && job.outputs.video) || '');
  let modified = null;
  try {
    const base = path.resolve(jobDir(job.id)), full = path.resolve(base, rel);
    if (rel && full.startsWith(base + path.sep)) modified = fs.statSync(full).mtime.toISOString();
  } catch { modified = null; }
  let shown = rs.state, gate = null;
  if (rs.state === 'ready') {
    const passedAt = Date.parse((rs.passed && rs.passed.at) || rs.since || '');
    if (modified && !isNaN(passedAt) && Date.parse(modified) > passedAt + 1500) shown = 'changed';
    // Ty, 16 Nov 2026 ("never be shown to me"): 'ready' needs a PASS for BOTH gates (final-frame scan, name check) on THIS file (gates.json: same size + mtime).
    // Anything else is 'checking' ("Being checked"): the banner, Needs you and the push all stay quiet.
    if (shown === 'ready') {
      gate = rel ? gateStatus(job.id, rel) : { state: 'checking', problems: ['no render file'], gates: {} };
      if (gate.state !== 'pass') shown = 'checking';
    }
  }
  return { ...rs, render_modified: modified, shown, ...(gate ? { gate } : {}) };
}
