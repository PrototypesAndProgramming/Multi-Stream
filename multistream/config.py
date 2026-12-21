"""Settings and destination storage (JSON in the user's app-data folder)."""

from __future__ import annotations

import copy
import json
import os
import secrets as _stdlib_secrets
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import keyvault
from .platforms import PlatformRegistry, platform_from_dict, platform_to_dict

APP_NAME = "MultiStream"
CONFIG_VERSION = 1

ENCODERS = {
    "x264": "CPU (x264)",
    "nvenc": "NVIDIA (NVENC)",
    "qsv": "Intel (Quick Sync)",
    "amf": "AMD (AMF)",
}
FIT_MODES = {
    "fit": "Fit (add black bars)",
    "fill": "Crop to fill",
    "stretch": "Stretch",
}


def app_data_dir() -> Path:
    override = os.environ.get("MULTISTREAM_HOME")
    if override:
        p = Path(override)
    elif sys.platform == "win32":
        p = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP_NAME
    else:
        p = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class EncodeSettings:
    resolution: str = "source"  # "source" or "WIDTHxHEIGHT"
    fit: str = "fill"
    fps: int = 0  # 0 = same as source
    video_kbps: int = 6000
    audio_kbps: int = 160
    encoder: str = "x264"
    x264_preset: str = "veryfast"

    def size(self) -> tuple[int, int] | None:
        if self.resolution == "source":
            return None
        try:
            w, h = self.resolution.lower().split("x")
            w, h = int(w), int(h)
        except ValueError:
            return None
        if w < 16 or h < 16:
            return None
        return w - (w % 2), h - (h % 2)


@dataclass
class DestinationConfig:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = ""
    platform_id: str = "custom"
    server: str = ""
    key: str = ""  # plaintext in memory only; encrypted on disk
    enabled: bool = True
    mode: str = "copy"  # "copy" (pass-through) or "encode"
    encode: EncodeSettings = field(default_factory=EncodeSettings)

    def full_url(self) -> str:
        return build_url(self.server, self.key)

    def to_json(self) -> dict:
        d = asdict(self)
        d.pop("key")
        d["key_protected"] = keyvault.protect(self.key)
        return d

    @classmethod
    def from_json(cls, d: dict) -> "DestinationConfig":
        enc = d.get("encode") or {}
        es = EncodeSettings()
        for k in asdict(es):
            if k in enc:
                setattr(es, k, type(getattr(es, k))(enc[k]))
        if es.encoder not in ENCODERS:
            es.encoder = "x264"
        if es.fit not in FIT_MODES:
            es.fit = "fill"
        return cls(
            id=str(d.get("id") or uuid.uuid4().hex),
            name=str(d.get("name") or ""),
            platform_id=str(d.get("platform_id") or "custom"),
            server=str(d.get("server") or ""),
            key=keyvault.unprotect(str(d.get("key_protected") or "")),
            enabled=bool(d.get("enabled", True)),
            mode="encode" if d.get("mode") == "encode" else "copy",
            encode=es,
        )

    def copy(self) -> "DestinationConfig":
        return copy.deepcopy(self)


def build_url(server: str, key: str) -> str:
    """Join a server URL and a stream key the way OBS does ("server/key")."""
    server = (server or "").strip()
    key = (key or "").strip()
    if not key:
        return server
    if not is_rtmp(server):
        return server  # SRT/other: key is not used; the URL must be complete
    return server.rstrip("/") + "/" + key.lstrip("/")


def is_rtmp(url: str) -> bool:
    u = url.strip().lower()
    return u.startswith("rtmp://") or u.startswith("rtmps://")


SUPPORTED_SCHEMES = ("rtmp://", "rtmps://", "srt://", "rist://", "udp://", "tcp://")


def validate_server(url: str) -> str | None:
    """Return an error message, or None if the URL looks usable."""
    u = (url or "").strip()
    if not u:
        return "Enter the server URL."
    if any(c.isspace() for c in u):
        return "The server URL can't contain spaces."
    if not u.lower().startswith(SUPPORTED_SCHEMES):
        return "The server URL must start with rtmp://, rtmps:// or srt://."
    rest = u.split("://", 1)[1]
    if not rest or rest.startswith("/"):
        return "The server URL is missing the host name."
    return None


@dataclass
class AppSettings:
    port: int = 1935
    allow_lan: bool = False
    ingest_key: str = ""
    relay_enabled: bool = True
    destinations: list[DestinationConfig] = field(default_factory=list)
    registry: PlatformRegistry = field(default_factory=PlatformRegistry)
    window_geometry: str = ""
    ffmpeg_path: str = ""  # advanced override; empty = bundled

    def __post_init__(self) -> None:
        if not self.ingest_key:
            self.ingest_key = "live_" + _stdlib_secrets.token_hex(6)

    # ---- persistence -----------------------------------------------------
    def to_json(self) -> dict:
        return {
            "version": CONFIG_VERSION,
            "port": self.port,
            "allow_lan": self.allow_lan,
            "ingest_key": self.ingest_key,
            "relay_enabled": self.relay_enabled,
            "destinations": [d.to_json() for d in self.destinations],
            "custom_services": [platform_to_dict(p) for p in self.registry.custom],
            "window_geometry": self.window_geometry,
            "ffmpeg_path": self.ffmpeg_path,
        }

    @classmethod
    def from_json(cls, d: dict) -> "AppSettings":
        s = cls()
        try:
            port = int(d.get("port", 1935))
            s.port = port if 1 <= port <= 65535 else 1935
        except (TypeError, ValueError):
            s.port = 1935
        s.allow_lan = bool(d.get("allow_lan", False))
        key = str(d.get("ingest_key") or "").strip()
        if key and all(c.isalnum() or c in "-_" for c in key):
            s.ingest_key = key
        s.relay_enabled = bool(d.get("relay_enabled", True))
        for cd in d.get("custom_services") or []:
            try:
                s.registry.custom.append(platform_from_dict(cd))
            except (KeyError, TypeError):
                continue
        # Optional hand-written services file (see README).
        extra = app_data_dir() / "services.json"
        if extra.exists():
            try:
                for cd in json.loads(extra.read_text(encoding="utf-8")):
                    p = platform_from_dict(cd)
                    if all(p.id != q.id for q in s.registry.all()):
                        s.registry.custom.append(p)
            except (OSError, ValueError, KeyError, TypeError):
                pass
        for dd in d.get("destinations") or []:
            if isinstance(dd, dict):
                s.destinations.append(DestinationConfig.from_json(dd))
        s.window_geometry = str(d.get("window_geometry") or "")
        s.ffmpeg_path = str(d.get("ffmpeg_path") or "")
        return s


def config_path() -> Path:
    return app_data_dir() / "config.json"


def load_settings() -> AppSettings:
    path = config_path()
    if not path.exists():
        s = AppSettings()
        save_settings(s)
        return s
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("config is not an object")
        return AppSettings.from_json(data)
    except (OSError, ValueError) as exc:
        backup = path.with_name(f"config.broken-{int(time.time())}.json")
        try:
            path.replace(backup)
        except OSError:
            pass
        s = AppSettings()
        s._load_error = f"Your settings file could not be read ({exc}). A copy was saved as {backup.name}."  # type: ignore[attr-defined]
        save_settings(s)
        return s


def save_settings(s: AppSettings) -> None:
    path = config_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(s.to_json(), indent=2), encoding="utf-8")
    os.replace(tmp, path)
