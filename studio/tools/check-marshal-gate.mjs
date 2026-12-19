// Check: the Shorts card on Ty's Needs you page needs Marshal's PASS on every listed file (Pixel, 19 Nov 2026; core.md section 8).
//   node studio/tools/check-marshal-gate.mjs
// Builds a scratch media folder (never Ty's jobs), writes the gates with gates_ledger.py, and reads needs.mjs. Exit 0 = pass.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync, spawn } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const GL = path.join(ROOT, 'studio', 'tools', 'gates_ledger.py');
const media = fs.mkdtempSync(path.join(os.tmpdir(), 'marshalgate-'));
process.env.STUDIO_MEDIA = media; process.env.STUDIO_TEST = '1';
let fails = 0; const say = (ok, m) => { console.log(`${ok ? 'PASS' : 'FAIL'}  ${m}`); if (!ok) fails++; };
const py = (code) => { const r = spawnSync('python', ['-X', 'utf8', '-I', '-c', code], { encoding: 'utf8', env: { ...process.env, PYTHONPATH: path.dirname(GL) } }); if (r.status) console.log(r.stderr); };
const gl = (...a) => spawnSync('python', ['-X', 'utf8', GL, ...a], { encoding: 'utf8' });

function mkJob(id, nFiles) {
  const dir = path.join(media, 'jobs', id); fs.mkdirSync(path.join(dir, 'out'), { recursive: true });
  const files = []; for (let i = 1; i <= nFiles; i++) { const f = `out/pro-short-${i}.mp4`; fs.writeFileSync(path.join(dir, f), 'x'.repeat(100 + i)); files.push(f); }
  fs.writeFileSync(path.join(dir, 'job.json'), JSON.stringify({ id, kind: 'faceless', channel: 'The Empty Halls', status: 'done', story: id, outputs: { shorts: files }, approved_clips: {} }));
  fs.writeFileSync(path.join(dir, 'shorts.json'), JSON.stringify(files.map((f) => ({ file: f, caption: 'c', post: [] }))));
  fs.writeFileSync(path.join(dir, 'cuts.json'), JSON.stringify({ passed: files }));
  for (const f of files) for (const g of ['final-frames', 'names']) py(`import sys; sys.path.insert(0, r'${path.dirname(GL)}'); import gates_ledger as GL; GL.record(r'${dir}', '${f}', '${g}', 'PASS', 'test')`);
  return { dir, files };
}
const { needsItems } = await import(pathToFileURL(path.join(ROOT, 'studio', 'needs.mjs')).href);
const has = (id) => needsItems().some((i) => i.id === `shorts|${id}`);

const A = mkJob('t-pass', 2), B = mkJob('t-none', 2), C = mkJob('t-changed', 1), D = mkJob('t-partial', 2), E = mkJob('t-fix', 1);
const rec = (J, v, f) => gl(J.dir, '--marshal', v, '--file', f, '--note', 'test');
A.files.forEach((f) => rec(A, 'PASS', f));
C.files.forEach((f) => rec(C, 'PASS', f));
rec(D, 'PASS', D.files[0]);
rec(E, 'FIX', E.files[0]);
// mtime must be well after the PASS second for the change to register
const later = new Date(Date.now() + 5000); fs.writeFileSync(path.join(C.dir, C.files[0]), 'changed after the pass'); fs.utimesSync(path.join(C.dir, C.files[0]), later, later);

say(has('t-pass'), 'every file has a current marshal PASS -> the card shows');
say(!has('t-none'), 'no marshal row -> no card');
say(!has('t-changed'), 'file changed after the PASS -> no card');
say(!has('t-partial'), 'only one of two files passed -> no card');
say(!has('t-fix'), 'marshal FIX -> no card');
say(gl(B.dir, '--file', B.files[0]).stdout.includes('marshal'), 'python status() lists the marshal gate as a problem for the unreviewed file: ' + gl(B.dir, '--file', B.files[0]).stdout.split('\n')[0]);
// an old file (before the cutoff) is not required
const old = mkJob('t-old', 1); const past = new Date('2026-11-18T12:00:00Z'); fs.utimesSync(path.join(old.dir, old.files[0]), past, past);
for (const g of ['final-frames', 'names']) py(`import sys; sys.path.insert(0, r'${path.dirname(GL)}'); import gates_ledger as GL; GL.record(r'${old.dir}', '${old.files[0]}', '${g}', 'PASS', 'test')`);
say(has('t-old'), 'file written before the cutoff -> no marshal needed, card shows');

// ---- the buttons: gateStatus (review page + Shorts page read it) and the approve-clip route, on a throwaway test server (port 3061, scratch data) ----
const { gateStatus } = await import(pathToFileURL(path.join(ROOT, 'studio', 'gates.mjs')).href);
say(gateStatus('t-pass', A.files[0]).state === 'pass', 'gateStatus: marshal PASS -> pass (Approve button shows)');
say(gateStatus('t-none', B.files[0]).state === 'checking' && /marshal/.test(gateStatus('t-none', B.files[0]).problems.join()), 'gateStatus: no marshal row -> Being checked');
say(gateStatus('t-changed', C.files[0]).state === 'checking', 'gateStatus: changed after PASS -> Being checked');
say(gateStatus('t-fix', E.files[0]).state === 'checking', 'gateStatus: FIX -> Being checked');
say(gateStatus('t-old', old.files[0]).state === 'pass', 'gateStatus: file before the cutoff -> unaffected');
const srv = spawn('node', [path.join(ROOT, 'studio', 'server.mjs')], { env: { ...process.env, STUDIO_PORT: '3061', STUDIO_TEST: '1', STUDIO_MEDIA: media }, stdio: 'ignore' });
await new Promise((r) => setTimeout(r, 4000));
const post = async (job, file) => { const r = await fetch(`http://127.0.0.1:3061/api/jobs/${job}/approve-clip`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ file }) }); return r.status; };
try {
  say(await post('t-none', B.files[0]) === 409, 'approve-clip: no marshal PASS -> refused (409)');
  say(await post('t-changed', C.files[0]) === 409, 'approve-clip: changed after PASS -> refused (409)');
  say(await post('t-fix', E.files[0]) === 409, 'approve-clip: marshal FIX -> refused (409)');
  say(await post('t-pass', A.files[0]) === 200, 'approve-clip: marshal PASS -> allowed (200)');
} catch (e) { say(false, 'test server did not answer: ' + e.message); }
srv.kill();
fs.rmSync(media, { recursive: true, force: true });
console.log(fails ? `${fails} FAILED` : 'all passed'); process.exit(fails ? 1 : 0);
