// Ty's Review notes for agents and Ace (Pixel, 16 Nov 2026). Talks to the Studio (http://localhost:3060, or STUDIO_URL).
//   node studio/tools/review-notes.mjs open [--all] [--job <id>]        every open / being-fixed note, one block each (--all adds fixed and wontfix)
//   node studio/tools/review-notes.mjs show <id>                         one note in full
//   node studio/tools/review-notes.mjs fixing <id> ["one sentence"]      you started on it
//   node studio/tools/review-notes.mjs fix <id> "one plain sentence" [--version N] [--by Chip]
//                                                                         fixed in the file as it is NOW (or version N); the reply is what Ty reads
//   node studio/tools/review-notes.mjs wontfix <id> "why, one sentence"
//   node studio/tools/review-notes.mjs reply <id> "one sentence"         a reply with no status change
//   node studio/tools/review-notes.mjs add <job> <file> <time> "text"    a note from the team (time = seconds or mm:ss.ff); author "team"
// The same API with curl: GET /api/review/open, POST /api/review/notes/<id> {status, reply, fixed_in_version, reply_by}. The page is /static/review.html?job=<job>&file=<file>.
const BASE = process.env.STUDIO_URL || 'http://localhost:3060';
const args = process.argv.slice(2), flag = (n) => { const i = args.indexOf(n); if (i < 0) return null; const v = args[i + 1]; args.splice(i, 2); return v; };
const bool = (n) => { const i = args.indexOf(n); if (i < 0) return false; args.splice(i, 1); return true; };
const by = flag('--by') || process.env.AGENT_NAME || 'team', version = flag('--version'), jobArg = flag('--job'), all = bool('--all');
const [cmd, a, b, c, d] = args;
const api = async (method, url, body) => {
  const r = await fetch(BASE + url, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({})); if (!r.ok) { console.error('Error: ' + (j.error || r.status)); process.exit(1); } return j;
};
const sentence = (t) => { const s = String(t || '').replace(/\s+/g, ' ').trim(); if (!s) return ''; if (s.length > 300) { console.error('Keep the reply to one plain sentence (under 300 characters).'); process.exit(1); } return s; };
const show = (n, job) => `${n.id}  [${n.status}]  ${job || n.job}  ${n.file}  at ${n.tc} (${n.t}s)  version ${n.version}${n.fixed_in_version ? ' fixed in ' + n.fixed_in_version : ''}\n    Ty: ${n.text || '(a drawing, no words)'}${n.drawing ? `\n    drawing (frame with his circle/arrow): ${n.drawing_path || n.drawing}` : ''}${n.reply ? `\n    reply (${n.reply_by || 'team'}): ${n.reply}` : ''}`;
const hms = (x) => { if (/^\d+(\.\d+)?$/.test(x)) return Number(x); const m = /^(?:(\d+):)?(\d+):(\d+)(?:\.(\d+))?$/.exec(x); if (!m) { console.error('Time is seconds or mm:ss.ff'); process.exit(1); } return (+(m[1] || 0)) * 3600 + (+m[2]) * 60 + (+m[3]) + (m[4] ? Number('0.' + m[4]) : 0); };
(async () => {
  if (cmd === 'open' || !cmd) {
    const r = await api('GET', '/api/review/open' + (all ? '?all=1' : ''));
    const notes = r.notes.filter((n) => !jobArg || n.job === jobArg);
    if (!notes.length) return console.log(all ? 'No notes.' : 'No open notes.');
    console.log(`${notes.length} note(s):\n`); for (const n of notes) console.log(show(n) + '\n');
  } else if (cmd === 'show') {
    const r = await api('GET', '/api/review/notes' + (jobArg ? `?job=${encodeURIComponent(jobArg)}` : '')); const n = r.notes.find((x) => x.id === a);
    if (!n) { console.error('No note with that id.'); process.exit(1); } console.log(JSON.stringify(n, null, 2));
  } else if (['fixing', 'fix', 'wontfix'].includes(cmd)) {
    if (!a) { console.error(`usage: ${cmd} <id> "one sentence"`); process.exit(1); }
    if (cmd === 'fix' && !b) { console.error('Add the one-sentence reply Ty will read.'); process.exit(1); }
    const r = await api('POST', '/api/review/notes/' + encodeURIComponent(a), { job: jobArg || undefined, status: cmd === 'fix' ? 'fixed' : cmd, reply: b ? sentence(b) : undefined, by, ...(version ? { fixed_in_version: Number(version) } : {}) });
    console.log(show(r.note));
  } else if (cmd === 'reply') {
    const r = await api('POST', '/api/review/notes/' + encodeURIComponent(a), { job: jobArg || undefined, reply: sentence(b), by }); console.log(show(r.note));
  } else if (cmd === 'add') {
    const r = await api('POST', '/api/review/notes', { job: a, file: b, t: hms(String(c)), text: d, author: by }); console.log(show(r.note));
  } else { console.error('Commands: open | show | fixing | fix | wontfix | reply | add (see the top of this file)'); process.exit(1); }
})();
