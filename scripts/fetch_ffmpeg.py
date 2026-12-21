"""Download a static Windows ffmpeg build (BtbN/FFmpeg-Builds, GPL) into ./ffmpeg/.

Used by the GitHub Actions build. Picks the newest *release-branch* build
(ffmpeg-nX.Y-latest-win64-gpl-X.Y.zip) and falls back to the master build.
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

API = "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest"
FALLBACK = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"


def _get(url: str, accept: str = "application/octet-stream") -> bytes:
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "multistream-build"})
    token = os.environ.get("GITHUB_TOKEN")
    if token and "api.github.com" in url:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def pick_asset() -> tuple[str, str]:
    try:
        rel = json.loads(_get(API, "application/vnd.github+json"))
        best = None
        names = [a["name"] for a in rel.get("assets", []) if "win64-gpl" in a["name"]]
        print("Available win64 GPL builds: " + ", ".join(names))
        for a in rel.get("assets", []):
            m = re.fullmatch(r"ffmpeg-n(\d+)\.(\d+)(?:\.\d+)?(?:-latest|-\d+-g[0-9a-f]+)?-win64-gpl-[\d.]+\.zip", a["name"])
            if m:
                ver = (int(m.group(1)), int(m.group(2)))
                if best is None or ver > best[0]:
                    best = (ver, a["name"], a["browser_download_url"])
        if best:
            return best[1], best[2]
    except Exception as exc:  # pragma: no cover
        print(f"Release lookup failed ({exc}); using master build", file=sys.stderr)
    return FALLBACK.rsplit("/", 1)[1], FALLBACK


def main() -> int:
    dest = Path(__file__).resolve().parent.parent / "ffmpeg"
    dest.mkdir(exist_ok=True)
    name, url = pick_asset()
    print(f"Downloading {name}")
    data = _get(url)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        wanted = {"bin/ffmpeg.exe": "ffmpeg.exe", "LICENSE.txt": "FFMPEG-LICENSE.txt"}
        found = set()
        for info in z.infolist():
            for suffix, out_name in wanted.items():
                if info.filename.endswith("/" + suffix):
                    (dest / out_name).write_bytes(z.read(info))
                    found.add(suffix)
        if "bin/ffmpeg.exe" not in found:
            print("ffmpeg.exe not found in archive", file=sys.stderr)
            return 1
    (dest / "FFMPEG-SOURCE.txt").write_text(
        f"ffmpeg build: {name}\nDownloaded from: {url}\n"
        "Built by https://github.com/BtbN/FFmpeg-Builds (GPL). Source code for this build is available "
        "from that project and from https://ffmpeg.org/download.html\n", encoding="utf-8")
    print(f"ffmpeg ready in {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
