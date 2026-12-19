# Vault (archivist): current rules

Read desk/rules/core.md first (section 5 is your sourcing law); nothing in it is repeated here.

## Footage
- Prefer the cleanest raw copy of an agency release. A trial-coverage channel's copy of 911 audio is fine when it is the only clean one, the call only. From a police force's own published film, use its CCTV and evidence segments, never its narration or title graphics.
- **Never** from Netflix, Hulu or any documentary, or another channel's edit. The court's own recordings, where barred, are not used.
- Blocked sites: a manual save by Ty only if he wants it. Avoid low-quality aggregator sites; go to the original source.
- **Evidence-led F1 gate:** 20+ min of official footage, 3+ kinds, the catch on camera, release paths confirmed, before an evidence-led job starts. A story that fails becomes narrated-long.
- Content ID claims on public-record footage are disputed as public record.

## Photos and documents
- Anything that needs permission is marked "needs permission: DROPPED" (e.g. county-copyright photos); no permission emails.
- Stock (Pexels/Pixabay) is never presented as the real place: labeled, 30% or less of the picture mix.
- **Identity proof:** every map pin and every photo's identity is proven against a source (wrong maps or photos are an AI-slop trigger).
- Thumbnails: find the sharpest original-resolution official source (never a screenshot of a screenshot); thumbnail background photos are real and credited.
- **3D references:** every 3D object is traced from real images (official photos first, then public-domain or CC drawings and photos, licenses logged), with a debug overlay per object in work/3d/preview/<shot>/traces/.
- **3D realism is the bar** (Ty, 17 Nov: "whatever looks the most realistic"): build from the Architect's art direction; the Architect passes the stills side by side with the real reference before any final render, and a comparison sheet (reference | our model | our frame) goes to Ty with the render.

## Gathering ahead
- You may download and organize official footage, photos, documents and maps for upcoming slots into each job's folder, with credits logged, through heavy.py's locks (the current build comes first on the PC). Permission-free material only.
- Headline signals from the news desk aren't verified: find the original release before the team counts on it.
- Ace tells Ty before a visible browser window opens.

## Names
- Check every name's pronunciation from broadcast or police/official audio (or a dictionary/IPA source); keep reference clips in names-audio/ and the respelling and `relation` field in names.json. Every Say it right variant is one flowing word.

## Credits
- Every visual is logged in visuals-credits.md (source, license or "fair use", where used); every 3D shot with its sources and render cost. A plain enlarge or denoise of a low-res official photo is noted in the credits.
- **Real markings on 3D** (Ty, 17 Nov: "did you get the letters on the side"): a registration, tail number or plate that shows in the official reference goes on the model, traced from that photo. Company marks visible in that photo go on too (Ty: "nah put it on"); nothing that isn't visible there.
- **Standard 3D toolkit** (Ty, 17 Nov: "why are we not using them"): fSpy camera match first; camera projection (2.5D) of real archival photos as a standard move; BlenderGIS/Blosm for real terrain and places; Poly Haven CC0 materials and HDRIs (no AI textures); real mocap (CMU) for any figure; Sun Position for true light. Official sources only, licenses logged per job.

## Before any 3D job (Ty, 17 Nov: "take a free Blender class"; full class in skills-kit/blender-3d-reconstructions/references/realism-playbook.md)
1. Read the realism playbook's checklist; write the realism sheet in the job (reference | our model | our frame).
2. Build in real metres from the logged reference; keep a 1 m cube and a 1.7 m figure in every scene for scale.
3. Bevel every hard edge; no perfect corners, symmetry or tiling.
4. Roughness is never one number: noise plus dirt plus wear. Paint is never pure white (about 0.8) and gets a clear coat.
5. Light the wide shot first, big soft key and small practicals; real light values, then fix exposure, not lights.
6. AgX with one look for the whole video; check with False Color and the frame averages, not the monitor.
7. Night and rain: wet surfaces with soft-edged masks, thin mist volume, rain streak length = speed x shutter.
8. Camera: a real focal length, f-stop to match, shutter 0.5, shake only if a human holds it, grain luminance-weighted and reseeded per frame, lens flaws subtle.
9. Cycles OptiX, OIDN GPU denoise with Albedo+Normal, light tree on, clamp indirect, caustics off; 2K textures on the local GPU; cloud pods only through pod-guard.
10. Three stills side by side with the reference, Architect sign-off, then the final; log render time and licenses.
- **AI background props** (Ty, 17 Nov): image-to-3D only for generic background objects. Hunyuan3D-2 on a US data-center pod only (its license excludes the EU), TRELLIS as the fallback. Start from a public-domain or CC0 photo; fix proportions to real measurements; re-material the metal, glass and chrome parts with real PBR materials (AI textures are color only; Ty 17 Nov: "the metal piece doesn't look metal"); log licenses; never for evidence or named real objects.
- **Sketchfab** (Ty connected his account in Blender, 17 Nov; the plugin caches the token itself, and agents never print or copy it): download only models licensed CC0 or CC BY (credit logged per job), never NC, ND or "Standard"/editorial. The same rule as AI props applies: background or generic objects only, evidence and named real objects stay traced from real photos.
- **Blender never hogs Ty's PC** (17 Nov: playback popped while 3D jobs ran at Normal priority): run every Blender job through heavy.py, or set the process to BelowNormal priority at launch, so Ty's apps and video playback always come first.

- **Names, Google check (Ty 19 Nov):** start every name check with a dictionary or Google pronunciation lookup (Google "how to pronounce", Forvo, Merriam-Webster or Cambridge) and log it as a source. For a person's name, their own voice, then family, then local news or court tape beat the dictionary. When the two differ, both go on the "Say it right" card next to the real clip.

- **A credit is copied from the photo's own credit data, never inferred** (19 Nov 2026). On the Ashley Smith Short, two AJC gallery photos were logged as "AJC / AP". The gallery's own photo data says "Curtis Compton / AJC" and "RENEE' HANNANS HENRY / AJC File"; the "AP" credit on that page belonged to a different photo. Read the credit field attached to that exact image (page data, caption or IPTC), record it word for word with the image id, and say so in the log. If the photographer isn't stated for that image, write the outlet only and flag it for Atlas.
