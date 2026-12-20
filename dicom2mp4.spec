# PyInstaller spec for dicom2mp4.
#
# Run: pyinstaller dicom2mp4.spec
# Output: dist/dicom2mp4.exe (command line) and dist/DICOM to MP4.exe (window);
# on macOS, dist/dicom2mp4 and dist/DICOM to MP4.app.
#
# Two things PyInstaller doesn't figure out on its own here:
#   1. pylibjpeg's codec backends (libjpeg/openjpeg) register themselves via
#      setuptools entry_points, which PyInstaller's static import analysis
#      can't see. Without collect_all, the exe runs fine on your dev machine
#      (where the packages are on disk) and silently fails to decode
#      JPEG-compressed cine loops on a clean machine.
#   2. imageio-ffmpeg ships a prebuilt ffmpeg binary as package data, not
#      Python code -- also invisible to static analysis, also needs to be
#      explicitly collected.

import sys

from PyInstaller.utils.hooks import collect_all, copy_metadata

datas = []
binaries = []
hiddenimports = []

# Import names, not pip names: pylibjpeg-libjpeg imports as libjpeg. The old
# pip-style names here were silently skipped ("not a package"), leaving an exe
# that could not decode JPEG echo. tkinterdnd2 ships the native tkdnd library.
for pkg in ("pydicom", "pylibjpeg", "libjpeg", "openjpeg", "imageio_ffmpeg", "tkinterdnd2"):
    pkg_datas, pkg_binaries, pkg_hiddenimports = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hiddenimports

# pylibjpeg finds its decoders through entry points in the package metadata.
for dist in ("pylibjpeg", "pylibjpeg-libjpeg", "pylibjpeg-openjpeg"):
    datas += copy_metadata(dist)


def build(script, name, console):
    a = Analysis([script], binaries=binaries, datas=datas, hiddenimports=hiddenimports)
    if sys.platform == "darwin" and not console:
        # macOS wants a .app folder, not a onefile exe. argv_emulation turns
        # files dropped on the app icon into sys.argv, like Windows does.
        exe = EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True,
                  name=name, console=False, argv_emulation=True)
        return BUNDLE(COLLECT(exe, a.binaries, a.datas, name=name),
                      name=f"{name}.app", bundle_identifier="io.github.coder999.dicom2mp4")
    return EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, [],
               name=name, console=console, onefile=True)


# Command line: dicom2mp4.exe <file or folder> [options]
build("entrypoint.py", "dicom2mp4", console=True)
# Window: double-click it, or drop folders onto it or onto its icon.
build("gui_entrypoint.py", "DICOM to MP4", console=False)
