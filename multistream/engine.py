"""The relay engine.

    OBS --RTMP--> [ingest ffmpeg: listens on 127.0.0.1:1935] --FLV on stdout-->
        [FLV parser + fan-out in this process] --FLV on stdin--> [one ffmpeg per destination] --> platform

Every destination runs in its own ffmpeg process, so one platform failing,
lagging or reconnecting never affects the others, and destinations can be
added, removed or toggled while you are live.
"""

from __future__ import annotations

import logging
import re
import socket
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from . import ffmpeg_args
from .config import DestinationConfig
from .flv import (TAG_SCRIPT, TAG_VIDEO, TAG_AUDIO, FlvParser, FlvTag, StreamInfo,
                  parse_script_tag, stream_info_from_metadata)
from .logutil import redact, register_secret
from .winproc import popen

log = logging.getLogger("multistream")

MAX_QUEUE_BYTES = 48 * 1024 * 1024  # per destination, ~40 s at 8 Mbps
LIVE_GRACE_SECONDS = 0.4
BACKOFF_STEPS = (2, 4, 8, 15, 30)


# ---------------------------------------------------------------------------
# Fan-out subscriber
# ---------------------------------------------------------------------------

class Subscriber:
    """A destination's view of the live FLV stream (thread-safe queue)."""

    def __init__(self, name: str, max_bytes: int = MAX_QUEUE_BYTES) -> None:
        self.name = name
        self.max_bytes = max_bytes
        self._cv = threading.Condition()
        self._q: deque[bytes] = deque()
        self._qbytes = 0
        self._closed = False
        self._aborted = False
        self.ended_by_input = False
        self._waiting_key = True
        self._base_ts: int | None = None
        self.drops = 0

    def _put(self, data: bytes) -> None:
        self._q.append(data)
        self._qbytes += len(data)

    def start(self, header: bytes, cached: list[FlvTag]) -> None:
        with self._cv:
            self._put(header)
            for t in cached:
                self._put(t.with_timestamp(0))
            self._cv.notify()

    def offer(self, tag: FlvTag, has_video: bool) -> None:
        with self._cv:
            if self._closed:
                return
            if self._waiting_key:
                if tag.tag_type == TAG_SCRIPT or tag.is_sequence_header:
                    ts = 0 if self._base_ts is None else max(0, tag.timestamp - self._base_ts)
                    self._put(tag.with_timestamp(ts))
                    self._cv.notify()
                    return
                starts = (tag.tag_type == TAG_VIDEO and tag.is_keyframe) if has_video else \
                         (tag.tag_type == TAG_AUDIO)
                if not starts:
                    return
                self._waiting_key = False
                if self._base_ts is None:
                    self._base_ts = tag.timestamp
            ts = max(0, tag.timestamp - (self._base_ts or 0))
            self._put(tag.with_timestamp(ts))
            if self._qbytes > self.max_bytes:
                # The destination can't keep up (slow upload / server stall).
                # Drop the backlog and resume at the next keyframe.
                self._q.clear()
                self._qbytes = 0
                self._waiting_key = True
                self.drops += 1
            self._cv.notify()

    def get(self, timeout: float = 0.5) -> bytes | None | bool:
        """Next chunk; False on timeout; None when finished."""
        with self._cv:
            if self._aborted:
                return None
            if not self._q:
                if self._closed:
                    return None
                self._cv.wait(timeout)
                if self._aborted:
                    return None
                if not self._q:
                    return None if self._closed else False
            # Coalesce several small tags into one write.
            parts = []
            size = 0
            while self._q and size < 256 * 1024:
                b = self._q.popleft()
                parts.append(b)
                size += len(b)
            self._qbytes -= size
            return b"".join(parts)

    def close(self, by_input: bool = False) -> None:
        """No more data; the writer drains what's queued, then closes stdin."""
        with self._cv:
            self._closed = True
            if by_input:
                self.ended_by_input = True
            self._cv.notify_all()

    def abort(self) -> None:
        with self._cv:
            self._closed = True
            self._aborted = True
            self._q.clear()
            self._qbytes = 0
            self._cv.notify_all()

    @property
    def queued_bytes(self) -> int:
        with self._cv:
            return self._qbytes


# ---------------------------------------------------------------------------
# Ingest (receives OBS)
# ---------------------------------------------------------------------------

@dataclass
class IngestStatus:
    state: str = "stopped"  # stopped | waiting | live | error
    message: str = ""
    info: StreamInfo = field(default_factory=StreamInfo)
    since: float = 0.0
    kbps: float = 0.0
    warning: str = ""


class Ingest:
    def __init__(self, ffmpeg: str, port: int, key: str, allow_lan: bool, on_change=None) -> None:
        self.ffmpeg = ffmpeg
        self.port = port
        self.key = key
        self.allow_lan = allow_lan
        self.on_change = on_change or (lambda: None)
        self._lock = threading.RLock()
        self._subs: list[Subscriber] = []
        self._header: bytes | None = None
        self._meta: FlvTag | None = None
        self._vseq: FlvTag | None = None
        self._aseq: FlvTag | None = None
        self._has_video = True
        self._live = False
        self._running = False
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._status = IngestStatus()
        self._bytes = 0
        self._rate_samples: deque[tuple[float, int]] = deque(maxlen=12)
        self._wrong_key = False
        self._stderr_tail: deque[str] = deque(maxlen=20)
        register_secret(key)

    # ---- public ------------------------------------------------------------
    @property
    def live(self) -> bool:
        return self._live

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, name="ingest", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        if self._thread:
            self._thread.join(timeout=5)
        self._end_stream()
        self._set_status(state="stopped", message="")

    def subscribe(self, sub: Subscriber) -> bool:
        with self._lock:
            if not self._live or self._header is None:
                return False
            cached = [t for t in (self._meta, self._vseq, self._aseq) if t is not None]
            sub.start(self._header, cached)
            self._subs.append(sub)
            return True

    def unsubscribe(self, sub: Subscriber) -> None:
        with self._lock:
            if sub in self._subs:
                self._subs.remove(sub)

    def status(self) -> IngestStatus:
        with self._lock:
            s = IngestStatus(**self._status.__dict__)
            now = time.monotonic()
            if self._live and len(self._rate_samples) >= 2:
                t0, b0 = self._rate_samples[0]
                t1, b1 = self._rate_samples[-1]
                if t1 > t0:
                    s.kbps = (b1 - b0) * 8 / 1000 / (t1 - t0)
            self._rate_samples.append((now, self._bytes))
            return s

    def obs_server_url(self, host: str = "127.0.0.1") -> str:
        return f"rtmp://{host}:{self.port}/live"

    # ---- internals -----------------------------------------------------------
    def _set_status(self, **kw) -> None:
        with self._lock:
            for k, v in kw.items():
                setattr(self._status, k, v)
        self.on_change()

    def _port_free(self) -> str | None:
        host = "0.0.0.0" if self.allow_lan else "127.0.0.1"
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            s.bind((host, self.port))
            return None
        except OSError as exc:
            return str(exc)
        finally:
            s.close()

    def _run(self) -> None:
        while self._running:
            err = self._port_free()
            if err:
                self._set_status(state="error",
                                 message=f"Port {self.port} is already in use by another program. "
                                         f"Close it or pick another port in Settings.")
                log.error("Ingest port %s unavailable: %s", self.port, err)
                self._sleep(5)
                continue
            self._run_once()
            if self._running:
                self._sleep(0.3)

    def _sleep(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while self._running and time.monotonic() < end:
            time.sleep(0.1)

    def _run_once(self) -> None:
        args = ffmpeg_args.ingest_args(self.ffmpeg, self.port, self.key, self.allow_lan)
        self._wrong_key = False
        self._stderr_tail.clear()
        try:
            proc = popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as exc:
            self._set_status(state="error", message=f"Could not start ffmpeg: {exc}")
            log.error("Could not start ingest ffmpeg: %s", exc)
            self._sleep(5)
            return
        self._proc = proc
        started = time.monotonic()
        self._set_status(state="waiting", message="Waiting for OBS to start streaming\u2026",
                         info=StreamInfo(), warning="")
        log.info("Listening for OBS on %s (key %s)", self.obs_server_url(
            "0.0.0.0" if self.allow_lan else "127.0.0.1"), self.key)
        t_err = threading.Thread(target=self._read_stderr, args=(proc,), name="ingest-stderr", daemon=True)
        t_err.start()

        parser = FlvParser()
        header_at = None
        got_data = False
        try:
            assert proc.stdout is not None
            while True:
                chunk = proc.stdout.read1(65536)
                if not chunk:
                    break
                self._bytes += len(chunk)
                if not got_data:
                    got_data = True
                tags = parser.feed(chunk)
                if parser.header is not None and header_at is None:
                    header_at = time.monotonic()
                    with self._lock:
                        self._header = parser.header
                        self._has_video = parser.has_video or not parser.has_audio
                    log.info("OBS connected")
                for tag in tags:
                    self._handle_tag(tag)
                if not self._live and header_at is not None and not self._wrong_key \
                        and time.monotonic() - header_at >= LIVE_GRACE_SECONDS:
                    self._go_live()
        except ValueError as exc:
            log.error("Bad data from OBS: %s", exc)
        except OSError as exc:
            log.warning("Ingest read error: %s", exc)
        finally:
            if proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            t_err.join(timeout=2)
            was_live = self._live
            self._end_stream()
            self._proc = None

        if not self._running:
            return
        if self._wrong_key:
            self._set_status(state="error",
                             message="OBS connected with the wrong stream key. Copy the key shown "
                                     "here into OBS \u2192 Settings \u2192 Stream.")
            self._sleep(2)
            return
        if was_live or got_data:
            log.info("OBS stopped streaming")
            return
        if time.monotonic() - started < 2:
            tail = " / ".join(self._stderr_tail) or f"exit code {proc.returncode}"
            self._set_status(state="error", message=f"Could not listen for OBS: {redact(tail)}")
            log.error("Ingest ffmpeg exited: %s", tail)
            self._sleep(5)

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        assert proc.stderr is not None
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            self._stderr_tail.append(line)
            if "Unexpected stream" in line:
                self._wrong_key = True
                log.warning("OBS used the wrong stream key - connection refused")
                try:
                    proc.kill()
                except OSError:
                    pass
                continue
            if "Error during demuxing" in line or "Error retrieving a packet" in line:
                continue  # normal when OBS disconnects
            log.info("[ingest] %s", clean_ffmpeg_line(line))

    def _handle_tag(self, tag: FlvTag) -> None:
        with self._lock:
            if tag.tag_type == TAG_SCRIPT:
                try:
                    name, props = parse_script_tag(tag.payload)
                except (ValueError, IndexError):
                    name, props = "", {}
                if name == "onMetaData" or self._meta is None:
                    self._meta = tag
                    if name == "onMetaData":
                        info = stream_info_from_metadata(props)
                        warn = ""
                        if info.video_codec and info.video_codec != "H.264":
                            warn = (f"OBS is sending {info.video_codec} video. Most platforms only accept "
                                    f"H.264 - set OBS \u2192 Output \u2192 Video Encoder to an H.264 "
                                    f"encoder, or use Re-encode on those destinations.")
                        self._status.info = info
                        self._status.warning = warn
            elif tag.is_sequence_header:
                if tag.tag_type == TAG_VIDEO:
                    self._vseq = tag
                    if not self._status.info.video_codec and tag.codec:
                        self._status.info.video_codec = tag.codec
                else:
                    self._aseq = tag
                    if not self._status.info.audio_codec and tag.codec:
                        self._status.info.audio_codec = tag.codec
            if not self._live:
                return
            subs = list(self._subs)
            has_video = self._has_video
        for s in subs:
            s.offer(tag, has_video)

    def _go_live(self) -> None:
        with self._lock:
            self._live = True
            self._status.state = "live"
            self._status.message = "Receiving from OBS"
            self._status.since = time.time()
            self._rate_samples.clear()
        log.info("Stream from OBS is live: %s", self._status.info.describe() or "(no metadata)")
        self.on_change()

    def _end_stream(self) -> None:
        with self._lock:
            was_live = self._live
            self._live = False
            subs = list(self._subs)
            self._subs.clear()
            self._header = self._meta = self._vseq = self._aseq = None
            if self._status.state == "live":
                self._status.state = "waiting"
                self._status.message = "Waiting for OBS to start streaming\u2026"
                self._status.since = 0.0
        for s in subs:
            s.close(by_input=True)
        if was_live:
            self.on_change()


# ---------------------------------------------------------------------------
# Destination worker
# ---------------------------------------------------------------------------

@dataclass
class DestStatus:
    state: str = "off"  # off | idle | waiting | connecting | live | retrying | error
    message: str = ""
    kbps: float = 0.0
    since: float = 0.0
    fps: float = 0.0
    speed: str = ""
    retry_at: float = 0.0
    attempts: int = 0
    drops: int = 0
    detail: str = ""


_ERROR_HINTS = [
    # Windows ffmpeg reports socket errors as MSVC errno numbers ("Error number -107 occurred").
    (re.compile(r"Connection refused|Error number -107\b|10061", re.I),
     "Connection refused - check the server URL."),
    (re.compile(r"timed out|Error number -138\b|10060", re.I),
     "Couldn't reach the server (timed out) - check the server URL and your internet connection."),
    (re.compile(r"Network is unreachable|No route to host|Error number -11[08]\b|1005[01]|10065", re.I),
     "Network unreachable - check your internet connection."),
    (re.compile(r"Name or service not known|getaddrinfo|No such host|11001|Failed to resolve|"
                r"Temporary failure in name resolution", re.I),
     "Server not found - check the server URL."),
    (re.compile(r"Server error: .*(Authentication|Forbidden|denied|rejected|Not Found|stream key|"
                r"publish|unauthori)", re.I),
     "The server rejected the stream - check the stream key."),
    (re.compile(r"Broken pipe|Connection reset|Connection aborted|10053|10054|End of file|"
                r"Error number -(32|106|108)\b", re.I),
     "The server closed the connection - the stream key may be wrong or expired."),
    (re.compile(r"Unknown encoder|No NVENC|Cannot load nvcuda|nvenc|amf|qsv|MFX", re.I),
     "The selected hardware encoder isn't available on this PC - choose another encoder."),
    (re.compile(r"Protocol not found|not found in protocol", re.I),
     "This server URL isn't supported - check the address."),
    (re.compile(r"TLS|SSL|certificate|handshake", re.I), "Secure (RTMPS) connection failed - check the server URL."),
    (re.compile(r"No data sent for 30 seconds", re.I), "Connection stalled - reconnecting."),
    (re.compile(r"Error opening output", re.I), "Couldn't connect to the server - check the server URL and stream key."),
]


def friendly_error(lines: list[str]) -> tuple[str, str]:
    """Return (short message for the UI, technical detail)."""
    text = "\n".join(lines)
    detail = redact(lines[-1])[:300] if lines else ""
    for rx, msg in _ERROR_HINTS:
        if rx.search(text):
            return msg, detail
    if lines:
        return redact(lines[-1])[:120], detail
    return "ffmpeg stopped unexpectedly.", detail


_ADDR_RX = re.compile(r" @ 0x[0-9a-fA-F]+")


def clean_ffmpeg_line(line: str) -> str:
    return _ADDR_RX.sub("", line)


class DestinationWorker:
    def __init__(self, cfg: DestinationConfig, engine: "Engine") -> None:
        self.cfg = cfg
        self.engine = engine
        self._cv = threading.Condition()
        self._shutdown = False
        self._restart = False
        self._status = DestStatus()
        self._proc: subprocess.Popen | None = None
        self._sub: Subscriber | None = None
        self._thread = threading.Thread(target=self._run, name=f"dest-{cfg.id[:6]}", daemon=True)
        register_secret(cfg.key)
        self._thread.start()

    # ---- control -----------------------------------------------------------
    def update(self, cfg: DestinationConfig) -> None:
        old = self.cfg
        self.cfg = cfg
        register_secret(cfg.key)
        needs_restart = (old.server, old.key, old.mode, old.encode) != (cfg.server, cfg.key, cfg.mode, cfg.encode)
        with self._cv:
            if needs_restart:
                self._restart = True
            self._cv.notify_all()

    def reconnect_now(self) -> None:
        with self._cv:
            self._restart = True
            self._status.retry_at = 0
            self._cv.notify_all()

    def wake(self) -> None:
        with self._cv:
            self._cv.notify_all()

    def shutdown(self, wait: bool = True) -> None:
        with self._cv:
            self._shutdown = True
            self._cv.notify_all()
        if wait:
            self._thread.join(timeout=8)

    def status(self) -> DestStatus:
        with self._cv:
            s = DestStatus(**self._status.__dict__)
        if self._sub is not None:
            s.drops = self._sub.drops
        return s

    # ---- internals -----------------------------------------------------------
    def _should_run(self) -> bool:
        return (not self._shutdown and self.cfg.enabled and self.engine.relay_enabled
                and self.engine.ingest is not None and self.engine.ingest.live)

    def _idle_state(self) -> tuple[str, str]:
        if not self.cfg.enabled:
            return "off", "Turned off"
        if not self.engine.relay_enabled:
            return "idle", "Paused"
        return "waiting", "Waiting for OBS"

    def _set(self, **kw) -> None:
        with self._cv:
            for k, v in kw.items():
                setattr(self._status, k, v)

    def _run(self) -> None:
        attempts = 0
        while True:
            with self._cv:
                if self._shutdown:
                    break
                self._restart = False
                if not self._should_run():
                    st, msg = self._idle_state()
                    self._status = DestStatus(state=st, message=msg)
                    attempts = 0
                    self._cv.wait(0.5)
                    continue
            outcome, live_seconds, error, detail = self._run_once()
            with self._cv:
                if self._shutdown:
                    break
                if outcome in ("stopped", "input_ended", "restart"):
                    attempts = 0
                    continue
                # failed
                if live_seconds > 60:
                    attempts = 0
                attempts += 1
                delay = BACKOFF_STEPS[min(attempts - 1, len(BACKOFF_STEPS) - 1)]
                retry_at = time.monotonic() + delay
                self._status = DestStatus(state="retrying", message=error, retry_at=retry_at,
                                          attempts=attempts, detail=detail)
                log.warning("[%s] %s Retrying in %ss.", self.cfg.name, error, delay)
                while not self._shutdown and not self._restart and self._should_run():
                    remaining = self._status.retry_at - time.monotonic()
                    if remaining <= 0:
                        break
                    self._cv.wait(min(remaining, 0.5))

    def _run_once(self) -> tuple[str, float, str, str]:
        cfg = self.cfg
        ingest = self.engine.ingest
        url = cfg.full_url()
        args = ffmpeg_args.destination_args(self.engine.ffmpeg, cfg, url)
        self._set(state="connecting", message="Connecting\u2026", kbps=0.0, since=0.0, fps=0.0, speed="")
        log.info("[%s] Starting (%s)", cfg.name, "re-encode" if cfg.mode == "encode" else "pass-through")
        try:
            proc = popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as exc:
            return "failed", 0.0, f"Could not start ffmpeg: {exc}", ""
        sub = Subscriber(cfg.name)
        self._proc, self._sub = proc, sub
        stderr_lines: deque[str] = deque(maxlen=12)
        progress = {"total_size": 0, "last_change": 0.0}
        live_started = [0.0]

        def writer():
            assert proc.stdin is not None
            try:
                while True:
                    chunk = sub.get(0.5)
                    if chunk is None:
                        break
                    if chunk is False:
                        if proc.poll() is not None:
                            break
                        continue
                    proc.stdin.write(chunk)
                    proc.stdin.flush()
            except (OSError, ValueError):
                pass
            finally:
                try:
                    proc.stdin.close()
                except (OSError, ValueError):
                    pass

        def read_progress():
            assert proc.stdout is not None
            block: dict[str, str] = {}
            for raw in iter(proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if "=" not in line:
                    continue
                k, v = line.split("=", 1)
                block[k] = v
                if k != "progress":
                    continue
                try:
                    size = int(block.get("total_size", "0") or 0)
                except ValueError:
                    size = 0
                kbps = 0.0
                m = re.match(r"([\d.]+)kbits/s", block.get("bitrate", ""))
                if m:
                    kbps = float(m.group(1))
                try:
                    fps = float(block.get("fps", "0") or 0)
                except ValueError:
                    fps = 0.0
                now = time.monotonic()
                if size > progress["total_size"]:
                    progress["last_change"] = now
                    if not live_started[0] and size > 0:
                        live_started[0] = now
                        self._set(state="live", message="Live", since=time.time())
                        log.info("[%s] Live", cfg.name)
                progress["total_size"] = size
                self._set(kbps=kbps, fps=fps, speed=block.get("speed", ""))
                block = {}

        def read_stderr():
            assert proc.stderr is not None
            for raw in iter(proc.stderr.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                line = clean_ffmpeg_line(line)
                stderr_lines.append(line)
                log.info("[%s] %s", cfg.name, redact(line))

        threads = [threading.Thread(target=f, daemon=True, name=f"{n}-{cfg.id[:6]}")
                   for f, n in ((writer, "w"), (read_progress, "p"), (read_stderr, "e"))]
        for t in threads:
            t.start()

        if ingest is None or not ingest.subscribe(sub):
            sub.close(by_input=True)

        outcome = None
        stop_deadline = None
        while True:
            if proc.poll() is not None:
                break
            with self._cv:
                want_stop = self._shutdown or self._restart or not self._should_run()
                if want_stop and stop_deadline is None:
                    if (sub.ended_by_input or (ingest is not None and not ingest.live)) \
                            and not self._shutdown and not self._restart and self.cfg.enabled:
                        # OBS stopped: let the writer send what's queued, then
                        # stdin closes and ffmpeg ends the stream cleanly.
                        outcome = "input_ended"
                        stop_deadline = time.monotonic() + 8
                    else:
                        outcome = "restart" if (self._restart and not self._shutdown) else "stopped"
                        sub.abort()  # writer closes stdin -> ffmpeg finishes cleanly
                        stop_deadline = time.monotonic() + 4
                self._cv.wait(0.2)
            if stop_deadline is not None and time.monotonic() > stop_deadline:
                break
            # Output stalled for a long time while input is flowing: restart.
            if live_started[0] and progress["last_change"] and \
                    time.monotonic() - progress["last_change"] > 30 and stop_deadline is None:
                stderr_lines.append("No data sent for 30 seconds (connection stalled)")
                break

        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        sub.abort()
        if ingest is not None:
            ingest.unsubscribe(sub)
        for t in threads:
            t.join(timeout=2)
        self._proc = None
        live_secs = (time.monotonic() - live_started[0]) if live_started[0] else 0.0

        if outcome is None:
            if sub.ended_by_input:
                outcome = "input_ended"
            elif self._shutdown:
                outcome = "stopped"
            else:
                outcome = "failed"
        if outcome == "failed":
            err, detail = friendly_error(list(stderr_lines))
            return "failed", live_secs, err, detail
        if outcome == "input_ended":
            log.info("[%s] Stream ended (OBS stopped)", cfg.name)
        else:
            log.info("[%s] Stopped", cfg.name)
        return outcome, live_secs, "", ""


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class Engine:
    def __init__(self, ffmpeg: str, port: int, key: str, allow_lan: bool, relay_enabled: bool = True) -> None:
        self.ffmpeg = ffmpeg
        self.relay_enabled = relay_enabled
        self.ingest: Ingest | None = None
        self._workers: dict[str, DestinationWorker] = {}
        self._lock = threading.Lock()
        self._ingest_cfg = (port, key, allow_lan)

    def start(self) -> None:
        port, key, lan = self._ingest_cfg
        self.ingest = Ingest(self.ffmpeg, port, key, lan, on_change=self._wake_all)
        self.ingest.start()

    def shutdown(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
        for w in workers:
            w.shutdown(wait=False)
        for w in workers:
            w.shutdown(wait=True)
        if self.ingest:
            self.ingest.stop()

    def reconfigure_ingest(self, port: int, key: str, allow_lan: bool) -> None:
        if (port, key, allow_lan) == self._ingest_cfg and self.ingest is not None:
            return
        self._ingest_cfg = (port, key, allow_lan)
        if self.ingest:
            self.ingest.stop()
        self.start()
        self._wake_all()

    def set_relay_enabled(self, enabled: bool) -> None:
        self.relay_enabled = enabled
        self._wake_all()

    def sync_destinations(self, dests: list[DestinationConfig]) -> None:
        with self._lock:
            wanted = {d.id: d for d in dests}
            removed = [w for i, w in self._workers.items() if i not in wanted]
            for w in removed:
                del self._workers[w.cfg.id]
            for d in dests:
                if d.id in self._workers:
                    self._workers[d.id].update(d.copy())
                else:
                    self._workers[d.id] = DestinationWorker(d.copy(), self)
        for w in removed:
            w.shutdown(wait=False)

    def reconnect(self, dest_id: str) -> None:
        w = self._workers.get(dest_id)
        if w:
            w.reconnect_now()

    def ingest_status(self) -> IngestStatus:
        return self.ingest.status() if self.ingest else IngestStatus()

    def dest_status(self, dest_id: str) -> DestStatus:
        w = self._workers.get(dest_id)
        return w.status() if w else DestStatus()

    def any_live(self) -> bool:
        return any(w.status().state in ("live", "connecting", "retrying") for w in list(self._workers.values()))

    def _wake_all(self) -> None:
        for w in list(self._workers.values()):
            w.wake()
