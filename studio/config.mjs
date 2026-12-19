// One place for every path and setting the Studio uses.
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const TEAM = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

// Heavy video files live outside OneDrive so a 1 GB raw never syncs to the cloud.
export const MEDIA = process.env.STUDIO_MEDIA || '<STUDIO_ROOT>';
export const UPLOADS = path.join(MEDIA, 'uploads');
export const JOBS = path.join(MEDIA, 'jobs');

// Where screen recordings are saved (1920x1080, 60 fps, mp4).
export const OBS_DIR = process.env.OBS_DIR || '<MEDIA_ROOT>';

export const PORT = Number(process.env.STUDIO_PORT || 3060);

export const CLAUDE = process.env.CLAUDE_BIN ||
  '<CLAUDE_BIN>';

// Shared video tools from a sibling project (finish.mjs, transcribe-local.py), reused in place (never copied or edited).
export const KAI_TOOLS = '<VIDEO_TOOLS>';

export const STEPS = [
  ['received', 'Started'],
  ['analyze', 'Watching the whole session'],
  ['plan', 'Picking the best moments'],
  ['cut', 'Cutting the dead time'],
  ['polish', 'Zooms, text and sound effects'],
  ['render', 'Rendering'],
  ['shorts', 'Making Shorts'],
  ['thumbnail', 'Making the thumbnail'],
  ['packaging', 'Title and description'],
  ['review', 'Final check'],
  ['done', 'Ready to watch'],
];

// The Empty Halls (faceless documentaries, 11 Nov 2026): one topic -> finished video, Shorts, thumbnail, copy.
export const FACELESS_STEPS = [
  ['received', 'Queued for the team'],
  ['script', 'Writing the script'],
  ['facts', 'Fact-checking every claim'],
  ['voicecheck', 'Making sure it sounds human'],
  ['visuals', 'Finding photos, maps and documents'],
  ['narration', 'Recording the narration'],
  ['build', 'Building the video'],
  ['shorts', 'Cutting the Shorts'],
  ['thumbnail', 'Making the thumbnail'],
  ['packaging', 'Titles, descriptions and captions'],
  ['review', 'Final check'],
  ['done', 'Ready to watch'],
];
