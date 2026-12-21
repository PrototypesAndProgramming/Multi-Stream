"""End-to-end self test (run with `MultiStream.exe --selftest` or `python -m multistream --selftest`).

Simulates OBS with an ffmpeg test pattern, relays it through the real engine to
two local RTMP "platforms" (one pass-through, one re-encoded to vertical) plus
one unreachable server, then checks the received files.
"""

from __future__ import annotations

import logging
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .config import DestinationConfig, EncodeSettings
from .engine import Engine
from .winproc import find_ffmpeg, popen

log = logging.getLogger("multistream")


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait(cond, timeout: float, step: float = 0.2) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return cond()


def _probe(ffmpeg: str, path: Path) -> tuple[str, float]:
    r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", str(path), "-f", "null", "-"],
                       capture_output=True, text=True, timeout=120,
                       creationflags=0x08000000 if sys.platform == "win32" else 0)
    out = r.stderr
    times = re.findall(r"time=(\d+):(\d+):([\d.]+)", out)
    dur = 0.0
    if times:
        h, m, s = times[-1]
        dur = int(h) * 3600 + int(m) * 60 + float(s)
    return out, dur


def run(report=print) -> int:
    failures: list[str] = []

    def check(ok: bool, what: str) -> None:
        report(("PASS  " if ok else "FAIL  ") + what)
        if not ok:
            failures.append(what)

    ffmpeg = find_ffmpeg()
    check(ffmpeg is not None, f"ffmpeg found ({ffmpeg})")
    if not ffmpeg:
        return 1
    protos = subprocess.run([ffmpeg, "-hide_banner", "-protocols"], capture_output=True, text=True,
                            creationflags=0x08000000 if sys.platform == "win32" else 0).stdout.split()
    check("rtmps" in protos, "ffmpeg supports RTMPS (needed for Facebook/Instagram/Kick/X)")
    check("rtmp" in protos, "ffmpeg supports RTMP")
    check("srt" in protos, "ffmpeg supports SRT")
    encoders = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True,
                              creationflags=0x08000000 if sys.platform == "win32" else 0).stdout
    check("libx264" in encoders, "ffmpeg has the x264 encoder")

    tmp = Path(tempfile.mkdtemp(prefix="multistream-selftest-"))
    ingest_port = _free_port()
    sink_ports = [_free_port(), _free_port()]
    sinks = []
    for i, p in enumerate(sink_ports):
        out = tmp / f"sink{i}.flv"
        sinks.append((popen([ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-listen", "1",
                             "-i", f"rtmp://127.0.0.1:{p}/app/sinkkey{i}", "-c", "copy", "-f", "flv", str(out)],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE), out))
    time.sleep(1.0)

    engine = Engine(ffmpeg, ingest_port, "selftestkey", allow_lan=False)
    engine.start()
    dests = [
        DestinationConfig(name="Sink A (pass-through)", platform_id="custom",
                          server=f"rtmp://127.0.0.1:{sink_ports[0]}/app", key="sinkkey0"),
        DestinationConfig(name="Sink B (vertical re-encode)", platform_id="custom",
                          server=f"rtmp://127.0.0.1:{sink_ports[1]}/app", key="sinkkey1", mode="encode",
                          encode=EncodeSettings(resolution="360x640", fit="fill", fps=30, video_kbps=800,
                                                audio_kbps=96, encoder="x264", x264_preset="ultrafast")),
        DestinationConfig(name="Unreachable", platform_id="custom",
                          server=f"rtmp://127.0.0.1:{_free_port()}/app", key="nope"),
        DestinationConfig(name="Disabled", platform_id="custom", enabled=False,
                          server=f"rtmp://127.0.0.1:{_free_port()}/app", key="off"),
    ]
    engine.sync_destinations(dests)
    try:
        check(_wait(lambda: engine.ingest_status().state == "waiting", 10), "ingest listening for OBS")

        # Wrong key must be refused.
        bad = popen([ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "quiet", "-re",
                     "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30", "-t", "3", "-c:v", "libx264",
                     "-preset", "ultrafast", "-f", "flv", f"rtmp://127.0.0.1:{ingest_port}/live/WRONG"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        saw_wrong = _wait(lambda: "wrong stream key" in engine.ingest_status().message, 10)
        check(saw_wrong, "wrong OBS stream key is rejected")
        check(not engine.ingest.live, "nothing relayed for the wrong key")
        try:
            bad.wait(timeout=10)
        except subprocess.TimeoutExpired:
            bad.kill()
        check(_wait(lambda: engine.ingest_status().state == "waiting", 15), "ingest recovers after wrong key")

        # Simulated OBS: 12 s of 1280x720 60 fps H.264 + AAC, 2 s keyframes.
        obs = popen([ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-re",
                     "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=60",
                     "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                     "-t", "12", "-c:v", "libx264", "-preset", "ultrafast", "-g", "120", "-pix_fmt", "yuv420p",
                     "-c:a", "aac", "-b:a", "128k", "-f", "flv",
                     f"rtmp://127.0.0.1:{ingest_port}/live/selftestkey"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        check(_wait(lambda: engine.ingest.live, 15), "OBS stream received")
        st = engine.ingest_status()
        check(st.info.width == 1280 and st.info.height == 720, f"stream info detected ({st.info.describe()})")
        check(_wait(lambda: engine.dest_status(dests[0].id).state == "live", 20), "pass-through destination live")
        check(_wait(lambda: engine.dest_status(dests[1].id).state == "live", 25), "re-encode destination live")
        check(_wait(lambda: engine.dest_status(dests[2].id).state == "retrying", 20),
              "unreachable destination reports an error and retries")
        check(engine.dest_status(dests[3].id).state == "off", "disabled destination stays off")
        report("      unreachable message: " + engine.dest_status(dests[2].id).message)
        try:
            obs.wait(timeout=40)
        except subprocess.TimeoutExpired:
            obs.kill()
        check(_wait(lambda: not engine.ingest.live, 15), "end of OBS stream detected")
        check(_wait(lambda: engine.dest_status(dests[0].id).state == "waiting", 20),
              "destinations return to waiting")
        for proc, _ in sinks:
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
        out_a, dur_a = _probe(ffmpeg, sinks[0][1])
        check("Video: h264" in out_a and "1280x720" in out_a, "pass-through output is 1280x720 H.264")
        check("Audio: aac" in out_a, "pass-through output has audio")
        check(dur_a >= 8, f"pass-through output duration {dur_a:.1f}s (>= 8s)")
        out_b, dur_b = _probe(ffmpeg, sinks[1][1])
        check("Video: h264" in out_b and "360x640" in out_b, "re-encoded output is vertical 360x640 H.264")
        check("Audio: aac" in out_b, "re-encoded output has audio")
        check(dur_b >= 6, f"re-encoded output duration {dur_b:.1f}s (>= 6s)")
        errors_a = [ln for ln in out_a.splitlines() if "error" in ln.lower() and "Error while" not in ln]
        check(not errors_a, "pass-through output decodes without errors")
    finally:
        engine.shutdown()
        for proc, _ in sinks:
            if proc.poll() is None:
                proc.kill()
    report("")
    report("SELF TEST " + ("PASSED" if not failures else f"FAILED ({len(failures)} problem(s))"))
    return 0 if not failures else 1
