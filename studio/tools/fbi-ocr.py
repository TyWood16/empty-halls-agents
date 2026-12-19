#!/usr/bin/env python
"""OCR a scanned PDF (FBI Vault, court files, police reports) into a searchable copy
plus a page-numbered text file, so Atlas can grep a claim and get the PDF page.

  python studio/tools/fbi-ocr.py <file.pdf> [--pages 23-25] [--mode skip|redo|force]
                                 [--jobs N] [--text-only]

Writes next to the input (never touches the original, never overwrites):
  <name>.ocr.pdf        searchable copy (OCRmyPDF + Tesseract, English)
  <name>.ocr.pages.txt  every line prefixed with its PDF page: "p0024: Aft air-stair ..."

Find a claim:   grep -i "air-stair warning" <name>.ocr.pages.txt   -> p0024: ...
                (page number = the PDF viewer's page, 1-based, not the FBI's stamp)

Modes: skip  (default) OCR only pages with no text layer; pages that already have text
             are left as they are (their text still goes into the .txt)
       redo  replace an old, bad OCR layer, keep the page images
       force rasterize and OCR every page (last resort; heavier file)

Tools (free, local; see skills-kit/faceless-doc-pipeline/references/local-tools.md):
  OCRmyPDF venv  <STUDIO_ROOT>/models/ocrmypdf-venv
  Tesseract      C:/Program Files/Tesseract-OCR   (UB Mannheim build, eng)
  Ghostscript    C:/Program Files/gs/gs10.08.0/bin
OCR is not perfect on old typewritten scans: search for a distinctive word or two,
then read the page image itself before quoting it.
"""
import argparse
import glob
import os
import subprocess
import sys

MODELS = os.environ.get("STUDIO_MODELS", "<STUDIO_ROOT>/models")
VENV_PY = os.path.join(MODELS, "ocrmypdf-venv", "Scripts", "python.exe")
TESSERACT_DIR = "C:/Program Files/Tesseract-OCR"


def gs_bin():
    hits = sorted(glob.glob("C:/Program Files/gs/gs*/bin"))
    return hits[-1] if hits else None


def tool_env():
    env = dict(os.environ)
    extra = [p for p in (TESSERACT_DIR, gs_bin()) if p and os.path.isdir(p)]
    env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
    return env


EXTRACT = r"""
import sys, pypdfium2 as pdfium
src, out = sys.argv[1], sys.argv[2]
doc = pdfium.PdfDocument(src)
n = 0
with open(out, "w", encoding="utf-8") as f:
    f.write("# " + src.replace("\\", "/").split("/")[-1] + " | " + str(len(doc)) + " pages | p#### = PDF page (1-based)\n")
    for i in range(len(doc)):
        text = doc[i].get_textpage().get_text_range()
        for line in text.replace("\r", "").split("\n"):
            line = line.strip()
            if line:
                f.write("p%04d: %s\n" % (i + 1, line))
                n += 1
print(n)
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf")
    ap.add_argument("--pages", help="only OCR these pages, e.g. 23-25 or 1,5,9-12 (the copy keeps every page)")
    ap.add_argument("--mode", choices=["skip", "redo", "force"], default="skip")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument("--lang", default="eng")
    ap.add_argument("--text-only", action="store_true",
                    help="skip OCR; just write the page-numbered .txt from an existing .ocr.pdf")
    a = ap.parse_args()

    src = os.path.abspath(a.pdf)
    if not os.path.isfile(src):
        sys.exit(f"not found: {src}")
    base = src[:-4] if src.lower().endswith(".pdf") else src
    if base.lower().endswith(".ocr"):
        sys.exit("input is already an .ocr.pdf; use --text-only on the original name")
    out_pdf = base + ".ocr.pdf"
    out_txt = base + ".ocr.pages.txt"
    if not os.path.isfile(VENV_PY):
        sys.exit(f"OCRmyPDF venv missing: {VENV_PY} (see local-tools.md)")

    if not a.text_only:
        if os.path.exists(out_pdf):
            sys.exit(f"exists, not overwriting: {out_pdf}\n(delete or rename it first, or use --text-only)")
        cmd = [VENV_PY, "-m", "ocrmypdf", "-l", a.lang, "--jobs", str(a.jobs),
               "--rotate-pages", "--output-type", "pdf",
               {"skip": "--skip-text", "redo": "--redo-ocr", "force": "--force-ocr"}[a.mode]]
        if a.pages:
            cmd += ["--pages", a.pages]
        cmd += [src, out_pdf]
        print("[fbi-ocr] " + " ".join(os.path.basename(c) if os.sep in c or "/" in c else c for c in cmd),
              file=sys.stderr)
        r = subprocess.run(cmd, env=tool_env())
        # 0 ok; 6 = PriorOcrFound with skip (fine, nothing to do); anything else is an error
        if r.returncode not in (0, 6) or not os.path.exists(out_pdf):
            sys.exit(f"ocrmypdf failed (exit {r.returncode})")
    elif not os.path.exists(out_pdf):
        sys.exit(f"--text-only needs {out_pdf}")

    if os.path.exists(out_txt) and not a.text_only:
        sys.exit(f"exists, not overwriting: {out_txt}")
    r = subprocess.run([VENV_PY, "-I", "-c", EXTRACT, out_pdf, out_txt], capture_output=True, text=True)
    if r.returncode:
        sys.exit("text extraction failed: " + r.stderr[-500:])
    print(f"[fbi-ocr] {out_pdf}\n[fbi-ocr] {out_txt} ({r.stdout.strip()} lines)")
    print(f'[fbi-ocr] search: grep -i "your words" "{out_txt}"')


if __name__ == "__main__":
    main()
