import struct

from multistream.config import DestinationConfig, EncodeSettings, build_url, validate_server
from multistream.engine import Subscriber, friendly_error
from multistream.ffmpeg_args import destination_args, output_format
from multistream.flv import TAG_AUDIO, TAG_VIDEO, FlvParser, FlvTag, parse_script_tag


def tag(tag_type, ts, payload):
    hdr = bytes([tag_type]) + len(payload).to_bytes(3, "big") + (ts & 0xFFFFFF).to_bytes(3, "big") \
        + bytes([(ts >> 24) & 0xFF]) + b"\x00\x00\x00"
    return hdr + payload + struct.pack(">I", 11 + len(payload))


FLV_HEADER = b"FLV\x01\x05" + struct.pack(">I", 9) + b"\x00\x00\x00\x00"


def test_build_url():
    assert build_url("rtmp://live.twitch.tv/app", "live_123") == "rtmp://live.twitch.tv/app/live_123"
    assert build_url("rtmps://live-api-s.facebook.com:443/rtmp/", "FB-1?s_bl=1") == \
        "rtmps://live-api-s.facebook.com:443/rtmp/FB-1?s_bl=1"
    assert build_url("rtmp://x/app/fullkey", "") == "rtmp://x/app/fullkey"
    assert build_url("srt://host:9000?streamid=abc", "ignored") == "srt://host:9000?streamid=abc"


def test_validate_server():
    assert validate_server("rtmp://live.twitch.tv/app") is None
    assert validate_server("srt://1.2.3.4:9000") is None
    assert validate_server("http://x") is not None
    assert validate_server("") is not None
    assert validate_server("rtmp://") is not None
    assert validate_server("rtmp://a b") is not None


def test_parser_split_feed_and_classification():
    data = FLV_HEADER
    data += tag(TAG_VIDEO, 0, b"\x17\x00\x00\x00\x00cfg")      # AVC seq header
    data += tag(TAG_AUDIO, 0, b"\xaf\x00\x12\x10")            # AAC seq header
    data += tag(TAG_VIDEO, 0, b"\x17\x01\x00\x00\x00frame")   # keyframe
    data += tag(TAG_VIDEO, 33, b"\x27\x01\x00\x00\x00frame")  # inter
    data += tag(TAG_AUDIO, 0x01020304, b"\xaf\x01aa")         # extended timestamp
    p = FlvParser()
    tags = []
    for i in range(0, len(data), 7):  # feed in awkward chunks
        tags += p.feed(data[i:i + 7])
    assert p.has_audio and p.has_video
    assert [t.tag_type for t in tags] == [TAG_VIDEO, TAG_AUDIO, TAG_VIDEO, TAG_VIDEO, TAG_AUDIO]
    assert tags[0].is_sequence_header and tags[1].is_sequence_header
    assert tags[2].is_keyframe and not tags[3].is_keyframe
    assert tags[4].timestamp == 0x01020304
    re = FlvParser().feed(FLV_HEADER + tags[4].with_timestamp(0x05060708))
    assert re[0].timestamp == 0x05060708


def test_enhanced_rtmp_hevc():
    seq = bytes([0x80 | (1 << 4) | 0]) + b"hvc1" + b"cfg"
    key = bytes([0x80 | (1 << 4) | 1]) + b"hvc1" + b"\x00\x00\x00data"
    tags = FlvParser().feed(FLV_HEADER + tag(TAG_VIDEO, 0, seq) + tag(TAG_VIDEO, 0, key))
    assert tags[0].is_sequence_header and tags[0].codec == "HEVC"
    assert tags[1].is_keyframe


def test_subscriber_joins_on_keyframe_and_rebases():
    p = FlvParser()
    tags = p.feed(FLV_HEADER
                  + tag(TAG_VIDEO, 5000, b"\x27\x01\x00\x00\x00x")
                  + tag(TAG_AUDIO, 5010, b"\xaf\x01a")
                  + tag(TAG_VIDEO, 6000, b"\x17\x01\x00\x00\x00k")
                  + tag(TAG_AUDIO, 6010, b"\xaf\x01a"))
    s = Subscriber("t")
    s.start(p.header, [])
    for t in tags:
        s.offer(t, has_video=True)
    out = b""
    while True:
        c = s.get(0.01)
        if c is False or c is None:
            break
        out += c
    got = FlvParser().feed(out)
    assert [t.timestamp for t in got] == [0, 10]
    assert got[0].is_keyframe


def test_subscriber_overflow_resyncs():
    p = FlvParser()
    big = b"\x27\x01\x00\x00\x00" + b"x" * 1000
    s = Subscriber("t", max_bytes=5000)
    tags = p.feed(FLV_HEADER + tag(TAG_VIDEO, 0, b"\x17\x01\x00\x00\x00k") +
                  b"".join(tag(TAG_VIDEO, i * 33, big) for i in range(1, 10)))
    s.start(p.header, [])
    for t in tags:
        s.offer(t, True)
    assert s.drops == 1
    assert s.queued_bytes < 5000


def test_script_tag():
    payload = b"\x02\x00\x0aonMetaData" + b"\x08\x00\x00\x00\x02" + \
        b"\x00\x05width" + b"\x00" + struct.pack(">d", 1920) + \
        b"\x00\x07encoder" + b"\x02\x00\x03obs" + b"\x00\x00\x09"
    name, props = parse_script_tag(payload)
    assert name == "onMetaData" and props["width"] == 1920 and props["encoder"] == "obs"


def test_destination_args():
    d = DestinationConfig(name="x", server="rtmp://h/app", key="k")
    a = destination_args("ffmpeg", d, d.full_url())
    assert a[-1] == "rtmp://h/app/k" and "copy" in a and output_format(a[-1]) == "flv"
    d.mode = "encode"
    d.encode = EncodeSettings(resolution="1080x1920", fit="fill", fps=30, encoder="nvenc")
    a = destination_args("ffmpeg", d, d.full_url())
    vf = a[a.index("-vf") + 1]
    assert "crop=1080:1920" in vf and "fps=30" in vf
    assert "h264_nvenc" in a and a[a.index("-g") + 1] == "60"
    assert output_format("srt://h:1") == "mpegts"


def test_friendly_error():
    msg, detail = friendly_error(["Error opening output files: Connection refused"])
    assert "refused" in msg.lower()


def test_friendly_error_windows_errno():
    assert "timed out" in friendly_error(["Error opening output files: Error number -138 occurred"])[0]
    assert "refused" in friendly_error(["Error number -107 occurred"])[0]
    assert "check the server URL and stream key" in friendly_error(["Error opening output x: Some odd failure"])[0]
