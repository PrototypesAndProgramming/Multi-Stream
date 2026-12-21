# PyInstaller spec. Build with:
#   pyinstaller packaging/multistream.spec            (single MultiStream.exe)
#   set MS_ONEDIR=1 && pyinstaller packaging/multistream.spec   (portable folder)
import os
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
ONEDIR = os.environ.get("MS_ONEDIR") == "1"
FFMPEG = Path(os.environ.get("MS_FFMPEG_BIN") or ROOT / "ffmpeg" / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"))
if not FFMPEG.is_file():
    raise SystemExit(f"ffmpeg not found at {FFMPEG} - run scripts/fetch_ffmpeg.py first")

datas = [
    (str(ROOT / "assets"), "assets"),
    (str(FFMPEG), "ffmpeg"),
    (str(ROOT / "THIRD-PARTY-NOTICES.md"), "."),
]
for extra in ("FFMPEG-LICENSE.txt", "FFMPEG-SOURCE.txt"):
    p = ROOT / "ffmpeg" / extra
    if p.is_file():
        datas.append((str(p), "ffmpeg"))

excludes = ["tkinter", "unittest", "pydoc_data"]

a = Analysis(
    [str(ROOT / "run_multistream.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

common = dict(
    name="MultiStream",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ROOT / "assets" / "icon.ico"),
    version=str(ROOT / "packaging" / "version_info.txt") if sys.platform == "win32" else None,
)

if ONEDIR:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **common)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="MultiStream")
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], runtime_tmpdir=None, **common)
