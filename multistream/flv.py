"""Minimal FLV stream parser and AMF0 reader.

The ingest ffmpeg process remuxes whatever OBS sends into an FLV byte stream on
its stdout. We parse that stream into tags so every destination can join at a
clean point: it gets the FLV header, the latest metadata and codec
configuration ("sequence header") tags, and then media starting from the next
video keyframe, with timestamps rebased to start at zero.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

TAG_AUDIO = 8
TAG_VIDEO = 9
TAG_SCRIPT = 18

FLV_HEADER_SIZE = 9
TAG_HEADER_SIZE = 11

VIDEO_CODECS = {
    2: "Sorenson H.263",
    3: "Screen video",
    4: "VP6",
    5: "VP6 alpha",
    6: "Screen video v2",
    7: "H.264",
    12: "HEVC",
}
FOURCC_CODECS = {
    b"avc1": "H.264",
    b"hvc1": "HEVC",
    b"av01": "AV1",
    b"vp09": "VP9",
    b"vp08": "VP8",
}
AUDIO_CODECS = {
    0: "PCM",
    1: "ADPCM",
    2: "MP3",
    3: "PCM LE",
    10: "AAC",
    11: "Speex",
    14: "MP3 8kHz",
}
AUDIO_FOURCC = {
    b"Opus": "Opus",
    b"fLaC": "FLAC",
    b"ac-3": "AC-3",
    b"ec-3": "E-AC-3",
    b".mp3": "MP3",
    b"mp4a": "AAC",
}


@dataclass
class FlvTag:
    tag_type: int
    timestamp: int
    raw: bytes  # full tag: 11-byte header + payload + 4-byte PreviousTagSize
    is_keyframe: bool = False
    is_sequence_header: bool = False
    codec: str = ""

    @property
    def payload(self) -> memoryview:
        return memoryview(self.raw)[TAG_HEADER_SIZE:-4]

    def with_timestamp(self, ts: int) -> bytes:
        """Return the raw tag bytes with a different timestamp."""
        ts &= 0xFFFFFFFF
        b = bytearray(self.raw)
        b[4] = (ts >> 16) & 0xFF
        b[5] = (ts >> 8) & 0xFF
        b[6] = ts & 0xFF
        b[7] = (ts >> 24) & 0xFF
        return bytes(b)


def classify_video(payload: bytes | memoryview) -> tuple[bool, bool, str]:
    """Return (is_keyframe, is_sequence_header, codec_name) for a video tag."""
    if len(payload) < 1:
        return False, False, ""
    b0 = payload[0]
    if b0 & 0x80:  # Enhanced RTMP (E-RTMP) extended header
        frame_type = (b0 >> 4) & 0x07
        packet_type = b0 & 0x0F
        codec = ""
        if packet_type == 6:  # multitrack: be conservative
            return frame_type == 1, False, "multitrack"
        if len(payload) >= 5:
            codec = FOURCC_CODECS.get(bytes(payload[1:5]), bytes(payload[1:5]).decode("ascii", "replace"))
        is_seq = packet_type in (0, 5)  # SequenceStart / MPEG2TSSequenceStart
        is_key = frame_type == 1 and packet_type in (1, 3)
        return is_key, is_seq, codec
    frame_type = (b0 >> 4) & 0x0F
    codec_id = b0 & 0x0F
    codec = VIDEO_CODECS.get(codec_id, f"codec {codec_id}")
    if codec_id in (7, 12):
        pkt = payload[1] if len(payload) > 1 else 1
        is_seq = pkt == 0
        is_key = frame_type == 1 and pkt == 1
        return is_key, is_seq, codec
    return frame_type == 1, False, codec


def classify_audio(payload: bytes | memoryview) -> tuple[bool, str]:
    """Return (is_sequence_header, codec_name) for an audio tag."""
    if len(payload) < 1:
        return False, ""
    b0 = payload[0]
    fmt = (b0 >> 4) & 0x0F
    if fmt == 9:  # Enhanced RTMP audio
        packet_type = b0 & 0x0F
        codec = ""
        if len(payload) >= 5:
            codec = AUDIO_FOURCC.get(bytes(payload[1:5]), bytes(payload[1:5]).decode("ascii", "replace"))
        return packet_type == 0, codec
    codec = AUDIO_CODECS.get(fmt, f"codec {fmt}")
    if fmt == 10:
        return (len(payload) > 1 and payload[1] == 0), codec
    return False, codec


class FlvParser:
    """Incremental FLV parser. Feed bytes, receive header and tags."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.header: bytes | None = None  # 9-byte header + 4-byte PreviousTagSize0
        self.has_audio = False
        self.has_video = False

    def feed(self, data: bytes) -> list[FlvTag]:
        self._buf += data
        tags: list[FlvTag] = []
        buf = self._buf
        pos = 0
        if self.header is None:
            if len(buf) < FLV_HEADER_SIZE + 4:
                return tags
            if bytes(buf[0:3]) != b"FLV":
                raise ValueError("Input is not an FLV stream")
            header_len = struct.unpack(">I", buf[5:9])[0]
            if header_len < FLV_HEADER_SIZE or header_len > 1024:
                raise ValueError("Bad FLV header length")
            if len(buf) < header_len + 4:
                return tags
            flags = buf[4]
            self.has_audio = bool(flags & 0x04)
            self.has_video = bool(flags & 0x01)
            # Normalise to a 9-byte header followed by PreviousTagSize0 = 0.
            self.header = bytes(buf[0:5]) + struct.pack(">I", 9) + b"\x00\x00\x00\x00"
            pos = header_len + 4
        n = len(buf)
        while n - pos >= TAG_HEADER_SIZE:
            tag_type = buf[pos] & 0x1F
            data_size = (buf[pos + 1] << 16) | (buf[pos + 2] << 8) | buf[pos + 3]
            total = TAG_HEADER_SIZE + data_size + 4
            if n - pos < total:
                break
            ts = (buf[pos + 7] << 24) | (buf[pos + 4] << 16) | (buf[pos + 5] << 8) | buf[pos + 6]
            raw = bytes(buf[pos:pos + total])
            pos += total
            tag = FlvTag(tag_type=tag_type, timestamp=ts, raw=raw)
            payload = raw[TAG_HEADER_SIZE:TAG_HEADER_SIZE + data_size]
            if tag_type == TAG_VIDEO:
                tag.is_keyframe, tag.is_sequence_header, tag.codec = classify_video(payload)
            elif tag_type == TAG_AUDIO:
                tag.is_sequence_header, tag.codec = classify_audio(payload)
            elif tag_type != TAG_SCRIPT:
                continue  # unknown tag types are dropped
            tags.append(tag)
        if pos:
            del buf[:pos]
        return tags


# ---------------------------------------------------------------------------
# AMF0 (enough to read onMetaData)
# ---------------------------------------------------------------------------

class _AmfReader:
    def __init__(self, data: bytes) -> None:
        self.d = data
        self.p = 0

    def _take(self, n: int) -> bytes:
        if self.p + n > len(self.d):
            raise ValueError("truncated AMF")
        b = self.d[self.p:self.p + n]
        self.p += n
        return b

    def _short_string(self) -> str:
        (ln,) = struct.unpack(">H", self._take(2))
        return self._take(ln).decode("utf-8", "replace")

    def _object_body(self) -> dict:
        out: dict = {}
        while True:
            if self.d[self.p:self.p + 3] == b"\x00\x00\x09":
                self.p += 3
                return out
            key = self._short_string()
            out[key] = self.value()

    def value(self, depth: int = 0):
        if depth > 32:
            raise ValueError("AMF nesting too deep")
        (marker,) = self._take(1)
        if marker == 0x00:
            return struct.unpack(">d", self._take(8))[0]
        if marker == 0x01:
            return self._take(1)[0] != 0
        if marker == 0x02:
            return self._short_string()
        if marker == 0x03:
            return self._object_body()
        if marker in (0x05, 0x06):
            return None
        if marker == 0x08:
            self._take(4)
            return self._object_body()
        if marker == 0x0A:
            (count,) = struct.unpack(">I", self._take(4))
            return [self.value(depth + 1) for _ in range(min(count, 100000))]
        if marker == 0x0B:
            ms = struct.unpack(">d", self._take(8))[0]
            self._take(2)
            return ms
        if marker == 0x0C:
            (ln,) = struct.unpack(">I", self._take(4))
            return self._take(ln).decode("utf-8", "replace")
        raise ValueError(f"unsupported AMF0 marker {marker}")


def parse_script_tag(payload: bytes) -> tuple[str, dict]:
    """Parse a script data tag. Returns (name, properties)."""
    r = _AmfReader(bytes(payload))
    name = r.value()
    props = r.value() if r.p < len(r.d) else {}
    if not isinstance(name, str):
        name = ""
    if not isinstance(props, dict):
        props = {}
    return name, props


@dataclass
class StreamInfo:
    width: int = 0
    height: int = 0
    framerate: float = 0.0
    video_codec: str = ""
    audio_codec: str = ""
    video_kbps: float = 0.0
    audio_kbps: float = 0.0
    encoder: str = ""
    extra: dict = field(default_factory=dict)

    def describe(self) -> str:
        parts = []
        if self.width and self.height:
            parts.append(f"{self.width}\u00d7{self.height}")
        if self.framerate:
            fr = self.framerate
            parts.append(f"{fr:.0f} fps" if abs(fr - round(fr)) < 0.01 else f"{fr:.2f} fps")
        if self.video_codec:
            parts.append(self.video_codec)
        if self.audio_codec:
            parts.append(self.audio_codec)
        return " \u2022 ".join(parts)


def stream_info_from_metadata(props: dict) -> StreamInfo:
    info = StreamInfo()

    def num(key):
        v = props.get(key)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0

    info.width = int(num("width"))
    info.height = int(num("height"))
    info.framerate = num("framerate")
    info.video_kbps = num("videodatarate")
    info.audio_kbps = num("audiodatarate")
    vc = props.get("videocodecid")
    if isinstance(vc, (int, float)) and not isinstance(vc, bool):
        info.video_codec = VIDEO_CODECS.get(int(vc), "")
        if not info.video_codec:
            try:
                info.video_codec = FOURCC_CODECS.get(int(vc).to_bytes(4, "big"), "")
            except (OverflowError, ValueError):
                pass
    elif isinstance(vc, str):
        info.video_codec = FOURCC_CODECS.get(vc.encode()[:4], vc)
    ac = props.get("audiocodecid")
    if isinstance(ac, (int, float)) and not isinstance(ac, bool):
        info.audio_codec = AUDIO_CODECS.get(int(ac), "")
    elif isinstance(ac, str):
        info.audio_codec = AUDIO_FOURCC.get(ac.encode()[:4], ac)
    enc = props.get("encoder")
    if isinstance(enc, str):
        info.encoder = enc
    return info
