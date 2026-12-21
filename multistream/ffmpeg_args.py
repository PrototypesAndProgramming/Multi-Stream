"""Builds ffmpeg command lines."""

from __future__ import annotations

from .config import DestinationConfig, is_rtmp


def ingest_args(ffmpeg: str, port: int, key: str, allow_lan: bool) -> list[str]:
    host = "0.0.0.0" if allow_lan else "127.0.0.1"
    return [
        ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-loglevel", "warning",
        "-listen", "1",
        "-f", "flv",
        "-i", f"rtmp://{host}:{port}/live/{key}",
        "-map", "0", "-c", "copy",
        "-f", "flv", "-flvflags", "no_duration_filesize",
        "pipe:1",
    ]


def output_format(url: str) -> str:
    u = url.strip().lower()
    if is_rtmp(u):
        return "flv"
    return "mpegts"  # srt://, udp://, rist://, tcp://


def destination_args(ffmpeg: str, dest: DestinationConfig, url: str) -> list[str]:
    args = [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostats",
        "-progress", "pipe:1", "-stats_period", "1",
        "-f", "flv", "-i", "pipe:0",
        "-map", "0:v?", "-map", "0:a?",
    ]
    if dest.mode == "encode":
        args += _encode_args(dest)
    else:
        args += ["-c", "copy"]
    fmt = output_format(url)
    args += ["-f", fmt]
    if fmt == "flv":
        args += ["-flvflags", "no_duration_filesize", "-rw_timeout", "15000000"]
    args.append(url)
    return args


def _encode_args(dest: DestinationConfig) -> list[str]:
    e = dest.encode
    filters: list[str] = []
    size = e.size()
    if size:
        w, h = size
        if e.fit == "fit":
            filters.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease")
            filters.append(f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
        elif e.fit == "stretch":
            filters.append(f"scale={w}:{h}")
        else:  # fill
            filters.append(f"scale={w}:{h}:force_original_aspect_ratio=increase")
            filters.append(f"crop={w}:{h}")
        filters.append("setsar=1")
    if e.fps and e.fps > 0:
        filters.append(f"fps={int(e.fps)}")
    pix = "nv12" if e.encoder == "qsv" else "yuv420p"
    filters.append(f"format={pix}")

    vk = max(200, int(e.video_kbps))
    ak = max(32, int(e.audio_kbps))
    gop_seconds = 2
    gop = str(int((e.fps or 30) * gop_seconds)) if e.fps else None

    args = ["-vf", ",".join(filters)]
    if e.encoder == "nvenc":
        args += ["-c:v", "h264_nvenc", "-preset", "p4", "-tune", "ll", "-rc", "cbr"]
    elif e.encoder == "qsv":
        args += ["-c:v", "h264_qsv", "-preset", "veryfast"]
    elif e.encoder == "amf":
        args += ["-c:v", "h264_amf", "-usage", "lowlatency", "-rc", "cbr"]
    else:
        preset = e.x264_preset if e.x264_preset in (
            "ultrafast", "superfast", "veryfast", "faster", "fast", "medium") else "veryfast"
        args += ["-c:v", "libx264", "-preset", preset, "-profile:v", "high",
                 "-x264-params", "nal-hrd=cbr:scenecut=0"]
    args += ["-b:v", f"{vk}k", "-maxrate", f"{vk}k", "-bufsize", f"{vk * 2}k"]
    if gop:
        args += ["-g", gop]
    else:
        # Keyframe every 2 seconds regardless of the source frame rate.
        args += ["-force_key_frames", f"expr:gte(t,n_forced*{gop_seconds})"]
    args += ["-c:a", "aac", "-b:a", f"{ak}k", "-ar", "48000", "-ac", "2"]
    return args
