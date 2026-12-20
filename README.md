# dicom2mp4

Converts multi-frame DICOM cine loops (cath/angio, echo) to MP4.

> **For teaching only, not for diagnosis.** This is not a medical device. It
> does **not** remove patient information from the image: names or dates burned
> into the picture stay in the video. Start from anonymized files and check
> every video before sharing it.

**Download** from the
[latest release](https://github.com/coder999/dicom_mp4_converter/releases/latest):

- **Windows:** `DICOM.to.MP4.exe`. It isn't code-signed, so Windows may warn
  you: click **More info**, then **Run anyway**.
- **Mac** (Apple Silicon, macOS 12 or later): `DICOM-to-MP4-macOS.zip`. Unzip
  it and drag **DICOM to MP4** into Applications. It isn't notarized, so the
  first launch is blocked: click **Done**, then System Settings → Privacy &
  Security → **Open Anyway**.

## Easiest: the window

Open **DICOM to MP4**, then drop DICOM files or folders on it (or drop them
straight onto its icon). A folder `X` is converted into a new
folder `X-mp4` beside it. "Crop echo to the image" is on by default.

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
python -m dicom2mp4.cli path\to\study_folder\ --crop
```

Grayscale (cath/XA) uses the brightness window saved in the file, so it looks
like the scanner's own monitor. `--auto-contrast` stretches it instead:
punchier, but it boosts noise on low-dose runs. Single still images are
skipped.

`--crop` (ultrasound only) trims each loop to the part that moves, the heart,
which drops most of the scanner text around it. Text sitting right beside the
fan can leave small pieces at the edges. X-ray is never cropped: its still
dark areas are still anatomy.

`--blackout X,Y,WIDTH,HEIGHT` paints a rectangle black in every frame, in
pixels from the top left. Repeat it for more than one area. In a folder run it
applies to every file, so check each video before sharing.

`--crf` is H.264 quality: lower = better/larger (18 is visually lossless-ish,
23 is default-ish, use 15-18 for anything you'll zoom into).

Directory input recurses and picks up `.dcm`/`.dicom`/`.ima` files, plus
any other file with the `DICM` marker at byte 128 (common for files exported
straight off a PACS/cath system without a suffix). Output keeps the input's
subfolders.

## Building the programs

```powershell
pip install pyinstaller
pyinstaller --noconfirm dicom2mp4.spec
```

Output, needing no Python on the target machine:
`dist\dicom2mp4.exe` (command line, same options as above) and
`dist\DICOM to MP4.exe` (the window). On a Mac the same command gives
`dist/dicom2mp4` and `dist/DICOM to MP4.app`. The Mac build needs macOS 12 or
later on Apple Silicon: that is the oldest the ffmpeg in imageio-ffmpeg runs on.

The spec explicitly bundles pydicom's and pylibjpeg's plugin backends and
the ffmpeg binary imageio-ffmpeg ships, because PyInstaller's static
analysis doesn't see setuptools entry-point plugin discovery or bundled
package data by default. Skipping this produces an exe that works on your
dev machine (packages present on disk) and silently fails to decode
JPEG-compressed frames on a clean machine -- worth knowing before you
assume the spec file is boilerplate you can trim.

Pushing a tag such as `v1.0.0` builds the Windows and Mac programs on GitHub and publishes a release
(`.github/workflows/release.yml`).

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
   (17 runs, uncompressed 8-bit, 6 and 15 fps) and one Philips EPIQ CVx TEE
   study (152 JPEG loops: 2D, color Doppler, 3D, xPlane). Other vendors and
   compressed cath are untested.

## License

The source code here is MIT (see `LICENSE`). The built programs (Windows and
Mac) also bundle GPL components, so those files are distributed under the GPL v3 (see
`GPL-3.0.txt`):

- [FFmpeg](https://ffmpeg.org) with x264, as packaged by
  [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg)
- [pylibjpeg-libjpeg](https://github.com/pydicom/pylibjpeg-libjpeg)
