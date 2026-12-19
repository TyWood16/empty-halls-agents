// Check YouTube competition for a list of places, fast and free (installed Chrome, no API, no AI tokens).
//   node studio/tools/coverage.mjs <places.txt> <out.json> [--per 6] [--s1 "abandoned"] [--s2 "history documentary"]
// places.txt: one place per line, e.g. "Rolling Acres Mall | Akron, Ohio" (text after | is extra search context).
// For each place it searches "<name> abandoned" and "<name> history documentary" and records the top results
// (title, channel, views, age in days), plus a summary: maxViews, bestRecent (<= 2 years), a "gap" score.
// gap 5 = interest but no strong recent video; 1 = a big recent video already owns it.
import fs from 'node:fs';
import { createRequire } from 'node:module';
const require = createRequire('<NODE_TOOLS>/package.json');
const { chromium } = require('playwright');

const [inFile, outFile] = process.argv.slice(2);
const perI = process.argv.indexOf('--per');
const PER = perI > 0 ? Number(process.argv[perI + 1]) : 6;
// Optional search suffixes (default: places). True crime: --s1 "true crime documentary" --s2 "bodycam interrogation 911"
const arg = (f, d) => { const i = process.argv.indexOf(f); return i > 0 ? process.argv[i + 1] : d; };
const S1 = arg('--s1', 'abandoned');
const S2 = arg('--s2', 'history documentary');
if (!inFile || !outFile) { console.error('usage: node studio/tools/coverage.mjs <places.txt> <out.json>'); process.exit(2); }
const places = fs.readFileSync(inFile, 'utf8').split(/\r?\n/).map((l) => l.trim()).filter((l) => l && !l.startsWith('#'));
const mult = { K: 1e3, M: 1e6, B: 1e9 };
const unit = { y: 365, mo: 30, w: 7, d: 1, h: 0, min: 0, s: 0 };
const prev = fs.existsSync(outFile) ? JSON.parse(fs.readFileSync(outFile, 'utf8')) : {};

const browser = await chromium.launch({ channel: 'chrome' });
const page = await browser.newPage({ locale: 'en-US' });
async function search(q) {
  await page.goto('https://www.youtube.com/results?search_query=' + encodeURIComponent(q), { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(2500);
  const rows = await page.$$eval('ytd-video-renderer', (els) => els.slice(0, 12).map((e) => ({
    t: (e.querySelector('#video-title')?.textContent || '').trim(),
    c: (e.querySelector('ytd-channel-name #text')?.textContent || '').trim(),
    x: e.innerText.replace(/\s+/g, ' ') })));
  return rows.map((o) => {
    const m = /(\d[\d.,]*)\s*([KMB])?\s*(?:views?)?\s+(\d+)\s*(y|mo|w|d|h|min|s)\w*\s+ago/i.exec(o.x);
    return m ? { title: o.t, channel: o.c, views: Math.round(parseFloat(m[1].replace(/,/g, '')) * (mult[(m[2] || '').toUpperCase()] || 1)), ageDays: +m[3] * unit[m[4].toLowerCase()] } : null;
  }).filter(Boolean);
}
const out = { ...prev };
let n = 0;
for (const line of places) {
  const [name, ctx = ''] = line.split('|').map((s) => s.trim());
  if (out[name]) { n++; continue; } // resume: skip places already checked
  try {
    const q1 = await search(`${name} ${ctx} ${S1}`.trim());
    const q2 = await search(`${name} ${S2}`);
    const seen = new Set(); const all = [];
    for (const r of [...q1, ...q2]) { const k = r.title + r.channel; if (!seen.has(k)) { seen.add(k); all.push(r); } }
    // Only count results that are plausibly about this place (title mentions the first word of the name).
    const key = name.toLowerCase().split(/\s+/)[0];
    const rel = all.filter((r) => r.title.toLowerCase().includes(key));
    rel.sort((a, b) => b.views - a.views);
    const maxViews = rel[0]?.views || 0;
    const recent = rel.filter((r) => r.ageDays <= 730);
    const bestRecent = recent.sort((a, b) => b.views - a.views)[0] || null;
    // gap: interest exists (any video > 50K) but nothing big in the last 2 years
    let gap = 3;
    if (maxViews < 20000) gap = 2;                     // little proven interest
    if (maxViews >= 50000 && (!bestRecent || bestRecent.views < 50000)) gap = 5;
    else if (maxViews >= 50000 && bestRecent && bestRecent.views < 200000) gap = 4;
    if (bestRecent && bestRecent.views >= 500000) gap = 1;
    out[name] = { context: ctx, maxViews, bestRecent, gap, results: rel.slice(0, PER), checked: new Date().toISOString() };
  } catch (e) {
    out[name] = { context: ctx, error: String(e.message || e) };
  }
  n++;
  fs.writeFileSync(outFile, JSON.stringify(out, null, 1));
  console.log(`${n}/${places.length} ${name}: gap ${out[name].gap ?? '?'} (max ${out[name].maxViews ?? '?'})`);
}
await browser.close();
console.log(`done -> ${outFile}`);
