// ElevenLabs voiceover for the faceless channel
// (model eleven_v3, mp3_44100_128, stability 0.4, similarity 0.78).
//   node studio/tools/voice.mjs <script.txt | "text"> <out.mp3> [--voice <voiceId>] [--stability 0.4] [--similarity 0.78]
// The API key is read in place from a private config file outside the repo (never copied, never printed):
//   <PRIVATE_KEYS_FILE>  -> "elevenKey"
// Override with the ELEVEN_CONFIG env var (path to a JSON file with elevenKey) or ELEVENLABS_API_KEY.
// Long scripts are split on paragraph breaks into chunks under 4,500 characters and joined with ffmpeg.
import fs from 'node:fs';
import path from 'node:path';
import https from 'node:https';
import os from 'node:os';
import { execFileSync } from 'node:child_process';

const CONFIG = process.env.ELEVEN_CONFIG || '<PRIVATE_KEYS_FILE>';
// Channel narrator (11 Nov 2026): "Bill", ElevenLabs' older American documentary voice. Ty: "you don't
// have to use that voice, that is a storytelling hype voice, you can choose the best voice." Samples of
// Bill, Brian, Eric and Adam are in channel/voice-samples/.
// Ty picked Phil (11 Nov 2026): "I like Phil, deep gritty cinematic" (https://elevenlabs.io/voices/a6YaeYIc6oXYWy63PGIu).
const DEFAULT_VOICE = 'a6YaeYIc6oXYWy63PGIu';

const args = process.argv.slice(2);
const opt = (n, d) => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : d; };
const [input, out] = args.filter((a, i) => !a.startsWith('--') && !(i > 0 && args[i - 1].startsWith('--')));
if (!input || !out) { console.error('usage: node studio/tools/voice.mjs <script.txt | "text"> <out.mp3> [--voice id]'); process.exit(2); }

let key = process.env.ELEVENLABS_API_KEY;
if (!key) { try { key = JSON.parse(fs.readFileSync(CONFIG, 'utf8')).elevenKey; } catch {} }
if (!key) { console.error(`No ElevenLabs key: put "elevenKey" in ${CONFIG} (or set ELEVENLABS_API_KEY).`); process.exit(1); }

const voiceId = opt('--voice', DEFAULT_VOICE);
const stability = Number(opt('--stability', 0.4));
const similarity = Number(opt('--similarity', 0.78));
const seed = opt('--seed', null);  // 13 Nov 2026 (Ace): a re-voice asks for a new seed, so the take really changes and can be repeated
// Spend log (13 Nov 2026, Ace): the team key has no user_read permission, so the plan balance can't be read; every
// request's character-cost header is appended to <out folder>/el-spend.jsonl (or EL_SPEND_LOG) instead.
const SPEND_LOG = process.env.EL_SPEND_LOG || null;
let spent = 0;
const text = fs.existsSync(input) ? fs.readFileSync(input, 'utf8') : input;

function tts(chunk) {
  return new Promise((resolve, reject) => {
    const body = JSON.stringify({ text: chunk, model_id: 'eleven_v3', output_format: 'mp3_44100_128',
      voice_settings: { stability, similarity_boost: similarity }, ...(seed != null ? { seed: Number(seed) } : {}) });
    const req = https.request({ hostname: 'api.elevenlabs.io', path: `/v1/text-to-speech/${voiceId}`, method: 'POST',
      headers: { 'xi-api-key': key, 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body), Accept: 'audio/mpeg' } }, (res) => {
      const parts = [];
      res.on('data', (c) => parts.push(c));
      res.on('end', () => {
        const buf = Buffer.concat(parts);
        if (res.statusCode !== 200) return reject(new Error(`ElevenLabs ${res.statusCode}: ${buf.toString().slice(0, 300)}`));
        spent += Number(res.headers['character-cost'] || chunk.length);
        resolve(buf);
      });
    });
    req.on('error', reject);
    req.write(body); req.end();
  });
}

// Split on blank lines, then pack paragraphs into chunks the API accepts.
const paras = text.replace(/\r/g, '').split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
const chunks = [];
for (const p of paras) {
  if (chunks.length && (chunks[chunks.length - 1] + '\n\n' + p).length < 4500) chunks[chunks.length - 1] += '\n\n' + p;
  else chunks.push(p.slice(0, 4500));
}
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'voice-'));
const files = [];
for (let i = 0; i < chunks.length; i++) {
  process.stdout.write(`voice ${i + 1}/${chunks.length} (${chunks[i].length} chars)... `);
  const buf = await tts(chunks[i]);
  const f = path.join(tmp, `part-${String(i).padStart(3, '0')}.mp3`);
  fs.writeFileSync(f, buf); files.push(f);
  console.log('ok');
}
fs.mkdirSync(path.dirname(path.resolve(out)), { recursive: true });
if (files.length === 1) fs.copyFileSync(files[0], out);
else {
  const list = path.join(tmp, 'list.txt');
  fs.writeFileSync(list, files.map((f) => `file '${f.replace(/\\/g, '/')}'`).join('\n'));
  execFileSync('ffmpeg', ['-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', list, '-c', 'copy', out]);
}
fs.rmSync(tmp, { recursive: true, force: true });
try {
  const log = SPEND_LOG || path.join(path.dirname(path.resolve(out)), 'el-spend.jsonl');
  fs.appendFileSync(log, JSON.stringify({ at: new Date().toISOString(), out: path.basename(out), voice: voiceId, model: 'eleven_v3',
    chars: text.length, 'character-cost': spent, seed: seed != null ? Number(seed) : undefined }) + String.fromCharCode(10));
} catch {}
console.log(`-> ${out} (voice ${voiceId.slice(0, 4)}…, ${text.length} chars)`);
