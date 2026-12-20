**For teaching only, not for diagnosis. It does not remove patient information from the image.** Check every video before sharing it.

**Windows**
- `DICOM.to.MP4.exe`: the window. Double-click it, then drop DICOM files or folders on it.
- `dicom2mp4.exe`: the command-line version.

They aren't code-signed, so Windows may show "Windows protected your PC": click **More info**, then **Run anyway**.

**Mac** (Apple Silicon, macOS 12 or later)
- `DICOM-to-MP4-macOS.zip`: unzip it and drag **DICOM to MP4** into Applications. The zip also holds `dicom2mp4`, the command-line version.

The app isn't notarized by Apple, so the first time macOS says it can't check it for malware. Click **Done**, then open System Settings → Privacy & Security, scroll down and click **Open Anyway**.

Nothing else needs installing on either.

The programs bundle GPL-licensed components (FFmpeg, pylibjpeg-libjpeg), so the programs are distributed under the GPL v3. See "License" in the README; `bundled-versions-*.txt` list the Python package versions used.
