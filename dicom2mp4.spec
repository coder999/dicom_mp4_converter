# PyInstaller spec for dicom2mp4.
#
# Run: pyinstaller dicom2mp4.spec
# Output: dist/dicom2mp4.exe (single file, no console needed to be hidden --
# this is a CLI tool, so we keep the console)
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

from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = []

for pkg in ("pydicom", "pylibjpeg", "pylibjpeg_libjpeg", "pylibjpeg_openjpeg", "imageio_ffmpeg"):
    pkg_datas, pkg_binaries, pkg_hiddenimports = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hiddenimports

a = Analysis(
    ["entrypoint.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="dicom2mp4",
    console=True,
    onefile=True,
)
