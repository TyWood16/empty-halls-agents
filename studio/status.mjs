// The team reports progress here; the Chrome page shows it as a live bar.
//   node studio/status.mjs <job> <step> ["note"]       step: received analyze plan cut polish render shorts thumbnail packaging review done | failed
//   node studio/status.mjs <job> output <key> <file>   key: video | thumbnail | shorts | packaging | other  (file relative to the job folder)
//   node studio/status.mjs <job> title "<working title>"
//   node studio/status.mjs <job> render <percent> ["note"]   live render bar (0-100)
//   node studio/status.mjs <job> ask "<question for Ty>" "<label>=<file>" "<label>=<file>" [--note="context"]
//        an A/B (or any pick) for Ty: audio or video files in the job folder, shown on the Studio's Home under "Needs you"
//   node studio/status.mjs <job> ask-clear "<question>" | all
//   node studio/status.mjs list
import { readJob, writeJob, listJobs, setStep, stepsFor } from './jobs.mjs';

const [id, what, a = '', b = ''] = process.argv.slice(2);

if (!id || id === 'list') {
  for (const j of listJobs()) console.log(`${j.id.padEnd(40)} ${String(j.percent ?? 0).padStart(3)}%  ${j.status}  ${j.stepLabel || ''}${j.note ? `  (${j.note})` : ''}`);
  process.exit(0);
}
const job = readJob(id);
if (!job) { console.error(`No job "${id}".`); process.exit(1); }

if (what === 'output') {
  job.outputs = job.outputs || {};
  if (a === 'shorts' || a === 'other') job.outputs[a] = [...new Set([...(job.outputs[a] || []), b])];
  else job.outputs[a] = b;
} else if (what === 'title') {
  job.title = a;
} else if (what === 'ask') {
  // Something for Ty to watch or listen to and pick (an A/B, two cuts, two takes). It shows on the Studio's Home under
  // "Needs you" with big players, a download button and a Pick button per option; his pick is saved on the item as "picked".
  const opts = process.argv.slice(5).filter((x) => !x.startsWith('--note=')).map((x) => { const i = x.indexOf('='); return i < 0 ? { label: x, file: x } : { label: x.slice(0, i), file: x.slice(i + 1) }; });
  if (!a || !opts.length) { console.error('Usage: node studio/status.mjs <job> ask "<question for Ty>" "<label>=<file in the job folder>" ... [--note="one line of context"]'); process.exit(2); }
  const note = (process.argv.slice(5).find((x) => x.startsWith('--note=')) || '').slice(7);
  const rid = a.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 50) || 'ask';
  job.review = [...(Array.isArray(job.review) ? job.review : []).filter((r) => r.id !== rid), { id: rid, title: a, note, options: opts, at: new Date().toISOString() }];
} else if (what === 'ask-clear') {
  job.review = (Array.isArray(job.review) ? job.review : []).filter((r) => a !== 'all' && r.title !== a && r.id !== a);
} else if (what === 'render') {
  job.renderPercent = Math.max(0, Math.min(100, Number(a) || 0));
  if (b) job.note = b;
} else {
  // Ty, 14 Nov 2026: side tasks (copy fact checks, fixes) must never move the progress bar backwards. Only the main
  // pipeline moves `step`, and only forward. A backward step keeps the current step and just updates the note;
  // pass --back to move it back on purpose (e.g. a real rebuild Ty asked for). Backup: status.before-forwardonly.mjs.
  const S = stepsFor(job);
  const cur = S.findIndex(([k]) => k === job.step), nxt = S.findIndex(([k]) => k === what);
  if (what !== 'failed' && cur >= 0 && nxt >= 0 && nxt < cur && !process.argv.includes('--back')) {
    job.note = a;
    job.history = [...(job.history || []), { step: job.step, note: a, at: new Date().toISOString(), asked_step: what, kept: 'forward-only' }];
    console.error(`(step "${what}" is behind "${job.step}": kept "${job.step}", note updated; use --back to move it back)`);
  } else {
    setStep(job, what, a);
  }
  if (what !== 'render') delete job.renderPercent;
}
job.updated = new Date().toISOString();
writeJob(job);
console.log(`${job.id}: ${job.status} ${job.stepLabel || ''} ${job.note || ''}`.trim());

