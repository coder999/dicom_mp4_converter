# dicom2mp4

Converts multi-frame DICOM cine loops (cath/angio, echo) to MP4.

## Status

Core pipeline tested end-to-end on synthetic multi-frame DICOM (grayscale
angio-style + RGB color-style, various frame counts/sizes) and as a frozen
executable with all decoder plugins and ffmpeg bundled. **Not yet tested
against real vendor files** (Philips/GE/Siemens cath, or real echo cine
loops) -- that's the next step, and where the frame-rate and color-space
edge cases described in `converter.py` are likely to actually bite.

## Setup

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

On Linux: `python3 -m venv venv && venv/bin/pip install -r requirements.txt`,
then use `venv/bin/python` below. Tests: `python test_dicom2mp4.py`.

## Usage

```powershell
python -m dicom2mp4.cli path\to\file.dcm
python -m dicom2mp4.cli path\to\study_folder\ -o path\to\output_folder\
python -m dicom2mp4.cli path\to\file.dcm --fps 30 --crf 15
python -m dicom2mp4.cli path\to\file.dcm --blackout 0,0,800,60
```

Grayscale (cath/XA) uses the brightness window saved in the file, so it looks
like the scanner's own monitor. `--auto-contrast` stretches it instead:
punchier, but it boosts noise on low-dose runs. Single still images are
skipped.

`--blackout X,Y,WIDTH,HEIGHT` paints a rectangle black in every frame, in
pixels from the top left. Repeat it for more than one area. In a folder run it
applies to every file, so check each video before sharing.

`--crf` is H.264 quality: lower = better/larger (18 is visually lossless-ish,
23 is default-ish, use 15-18 for anything you'll zoom into).

Directory input recurses and picks up `.dcm`/`.dicom`/`.ima` files, plus
any other file with the `DICM` marker at byte 128 (common for files exported
straight off a PACS/cath system without a suffix). Output keeps the input's
subfolders.

## Building the .exe

```powershell
pip install pyinstaller
pyinstaller --noconfirm dicom2mp4.spec
```

Output: `dist\dicom2mp4.exe` -- single file, no Python install required on
the target machine.

The spec explicitly bundles pydicom's and pylibjpeg's plugin backends and
the ffmpeg binary imageio-ffmpeg ships, because PyInstaller's static
analysis doesn't see setuptools entry-point plugin discovery or bundled
package data by default. Skipping this produces an exe that works on your
dev machine (packages present on disk) and silently fails to decode
JPEG-compressed frames on a clean machine -- worth knowing before you
assume the spec file is boilerplate you can trim.

## Known gaps to close before trusting this on real studies

1. **PHI**: burned-in text is only hidden where `--blackout` is told to; nothing
   is detected automatically. Output names come from the source file and
   folder names, so rename any that contain a patient name.
2. **GDCM fallback**: only pylibjpeg backends are bundled. If you hit files
   pylibjpeg can't decode (some older JPEG2000 variants), add `gdcm` as a
   second decoding path.
3. **Enhanced multi-frame IODs**: per-frame functional-group DICOMs (newer
   Enhanced US/XA) aren't specifically handled -- pydicom's `pixel_array`
   generally still works for these, but per-frame metadata (e.g. per-frame
   frame time) isn't consulted; only study-level tags are.
4. Real-data testing so far (2026-12-14): one Philips Azurion cath study
   (17 runs, uncompressed 8-bit, 6 and 15 fps). Echo is tested only on
   pydicom's public SonoSite samples; other vendors and compressed cath are untested.
