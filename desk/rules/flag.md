# Flag (thumbnails): current rules

Read desk/rules/core.md first; nothing in it is repeated here.

## What goes on a thumbnail
- **Architect brief first:** build the 3 options from work/architect-thumbs.md (the source frame and the 1-4 words for each); the Architect judges the finished options before Marshal. Don't re-pick frames or words unless the brief's frame is unusable (say why).
- **Lead by lane, all real released material:** **a face for people stories** (the person the title names, from an official release), **the place for place stories** (no face), **the object or last frame for object stories**. When the story turns on an object, show the face AND the object together (object inset with the one red ring).
- **No AI image, no host**; only released material (no other photos); never a victim's grief as bait; never a face implying an uncharged person; minors only via the official poster.
- **3 options by lane per video, all in Test & Compare; no cut-out + caption-bar slot.** YouTube's own AI suggestions are Ty's call; flag them as AI-made and test them against ours.
- **The thumbnail must make sense on its own:** a stranger at phone size, without the title, can tell what the story is about. Words carry meaning by themselves, never a bare answer word or a context-free number ("ABOUT 2.5 MINUTES"). Words add to the title, never repeat it.
- **Face thumbnails:** the most expressive released frame (hand on face, eyes closed, a reaction), the face big (about 50-70% of frame height) and bright. The subject, not the furniture, takes the space (at least 35% of frame height) and faces into the frame toward the text.
- **Repackaging:** about every 2 weeks a live video with flat views or low CTR gets a fresh thumbnail (and Caddie's title), modeled on our winners; Ty approves and swaps it in. First: Papini about 28 Nov-1 Dec, then Patterson about 5-12 Dec.

## Layout and type
- **1-4 words at the top** (median 2), white, **one red word**, no red box.
- Font: **Anton-style condensed caps**, never Arial Black. **No outline stroke**: a soft drop shadow instead.
- **Text pops at 168 px:** a dark scrim or gradient behind the words so the red word stands off; never red on a mid-tone. If a word blends in, it fails.
- The picture **fills the frame**: no framed print on a white canvas.
- One red element; bright, with one bright focal subject; REC frame and pointer on footage stories.
- A background behind cut subjects is real, credited, faint (about 20%, blurred) and never more prominent than the subject or the words.
- Thumbnails read as a set on the channel page.

## 4K ("4K thumbnails, very good thumbnails")
- Design and export at **3840x2160** (HTML at 1280x720 rendered with `render-html.mjs ... --scale 3`); keep the master PNG in the job folder. Use the sharpest official source Vault finds. Any upscale is one plain enlarge (denoise, Lanczos, light unsharp; no AI that adds or changes detail), 3x at most, noted in visuals-credits.md.
- The upload copy is the 4K JPEG at the uploader's limit (2 MB today); if it can't fit cleanly, the upload copy drops to 2560x1440 and the master stays 4K.
- **Footage-frame exception:** when the only official image is low-res tape, the master is still 4K and text and layout are crisp, but the subject may show the tape's own grain. The "soft at 100%" check applies to text and graphics, not tape grain.

## Checks
- Run `python studio/tools/thumb-check.py` (fails a non-4K or soft master, writes the 640/320/168 phone sheet); every word readable at a glance at 168 px. Full text: desk/thumbnails.md.
- The independent judge looks at each option at 168 px with **no title** and writes one line on what the story seems to be; an option fails when that line misses the story. Ty sees options side by side at phone size before Test & Compare.
- Words are cleared by Atlas (true on the record).
- Echo's thumbnail rater is advisory; Ty's eye wins.
- Channel art: tagline "Crimes, mysteries, and the places they left behind."; banner cue line "True crime · Missing persons · Unsolved cases" with the posting days (now weekly; check with Ace).

- **No AI look** (Ty, 17 Nov: "looks fake AI"): Lanczos enlarge plus levels only. No denoise, sharpen, AI upscale or generated fill, and crops keep the recognizable parts. List every operation per source image in the build notes.
