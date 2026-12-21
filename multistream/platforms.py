"""Streaming service presets.

Every service that takes RTMP/RTMPS/SRT works through the "Custom" entry, so
presets only exist to make setup easier: a default server, where to find the
stream key, and tips.

To add a built-in service, append a Platform(...) to BUILTIN_PLATFORMS.
Users can also save their own services from the Add Destination dialog
(choose "Custom server", then "Save as a reusable service").
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ServerOption:
    label: str
    url: str


@dataclass(frozen=True)
class Platform:
    id: str
    name: str
    color: str  # badge colour (hex)
    servers: tuple[ServerOption, ...] = ()
    key_label: str = "Stream key"
    help_text: str = ""
    help_url: str = ""
    server_placeholder: str = "rtmp://server/app"
    notes: str = ""
    builtin: bool = True

    @property
    def default_server(self) -> str:
        return self.servers[0].url if self.servers else ""

    @property
    def initial(self) -> str:
        for ch in self.name:
            if ch.isalnum():
                return ch.upper()
        return "?"


CUSTOM_ID = "custom"

BUILTIN_PLATFORMS: tuple[Platform, ...] = (
    Platform(
        id="twitch",
        name="Twitch",
        color="#9146FF",
        servers=(
            ServerOption("Automatic (recommended)", "rtmp://live.twitch.tv/app"),
        ),
        help_text="Twitch Creator Dashboard \u2192 Settings \u2192 Stream \u2192 Primary Stream Key.",
        help_url="https://dashboard.twitch.tv/settings/stream",
    ),
    Platform(
        id="youtube",
        name="YouTube",
        color="#FF0033",
        servers=(
            ServerOption("Primary (RTMPS, encrypted)", "rtmps://a.rtmps.youtube.com:443/live2"),
            ServerOption("Primary (RTMP)", "rtmp://a.rtmp.youtube.com/live2"),
        ),
        help_text="YouTube Studio \u2192 Create \u2192 Go live \u2192 Stream \u2192 Stream key.",
        help_url="https://studio.youtube.com/",
    ),
    Platform(
        id="facebook",
        name="Facebook",
        color="#1877F2",
        servers=(
            ServerOption("Facebook Live (RTMPS)", "rtmps://live-api-s.facebook.com:443/rtmp/"),
        ),
        help_text=("Facebook Live Producer \u2192 Streaming software \u2192 copy the Stream key. "
                   "Turn on \u201cUse a persistent stream key\u201d so it doesn't change every time."),
        help_url="https://www.facebook.com/live/producer",
    ),
    Platform(
        id="instagram",
        name="Instagram",
        color="#E1306C",
        servers=(),
        server_placeholder="rtmps://edgetee-upload-xxx.xx.fbcdn.net:443/rtmp/",
        help_text=("instagram.com (on a computer) \u2192 Create \u2192 Live video \u2192 copy the "
                   "Stream URL and Stream key."),
        help_url="https://www.instagram.com/",
        notes=("Instagram gives you a NEW stream key every time you go live, so update this destination "
               "before each stream (use \u201cPaste\u201d next to the key). Instagram shows vertical video; "
               "use Re-encode \u2192 1080\u00d71920 \u2192 Crop to fill for a vertical version."),
    ),
    Platform(
        id="tiktok",
        name="TikTok",
        color="#25F4EE",
        servers=(),
        server_placeholder="rtmp://push-rtmp-xxx.tiktokcdn.com/game/",
        help_text=("TikTok LIVE Producer / LIVE Center \u2192 copy the Server URL and Stream key. "
                   "Your account must have permission to go LIVE with a stream key."),
        help_url="https://www.tiktok.com/live",
        notes=("TikTok usually gives a new key each time you go live. TikTok viewers watch vertically; "
               "use Re-encode \u2192 1080\u00d71920 \u2192 Crop to fill for a vertical version."),
    ),
    Platform(
        id="x",
        name="X (Twitter)",
        color="#536471",
        servers=(),
        server_placeholder="rtmps://xx.pscp.tv:443/x/",
        help_text=("X Live Studio / Media Studio Producer \u2192 Sources \u2192 create an RTMP source \u2192 "
                   "copy the RTMPS URL and Stream key. Requires X Premium."),
        help_url="https://studio.x.com/",
    ),
    Platform(
        id="kick",
        name="Kick",
        color="#53FC18",
        servers=(
            ServerOption("Kick (RTMPS)", "rtmps://fa723fc1b171.global-contribute.live-video.net:443/app"),
        ),
        help_text=("Kick Creator Dashboard \u2192 Settings \u2192 Stream URL & Key. If your dashboard "
                   "shows a different Stream URL, paste that one instead."),
        help_url="https://dashboard.kick.com/",
    ),
    Platform(
        id="linkedin",
        name="LinkedIn",
        color="#0A66C2",
        servers=(),
        server_placeholder="rtmps://xxxx.channel.media.azure.net:2935/live/xxxx",
        help_text="LinkedIn \u2192 Go live (custom stream) \u2192 copy the Stream URL and Stream key.",
        help_url="https://www.linkedin.com/",
    ),
    Platform(
        id=CUSTOM_ID,
        name="Custom server",
        color="#6B7280",
        servers=(),
        server_placeholder="rtmp://server/app   or   rtmps://...   or   srt://host:port?streamid=...",
        key_label="Stream key (optional)",
        help_text=("Any service that accepts RTMP, RTMPS or SRT. Paste its server URL and key. "
                   "If the URL already contains the key, leave the key empty."),
    ),
)


def platform_from_dict(d: dict) -> Platform:
    servers = tuple(ServerOption(s.get("label", s.get("url", "")), s["url"])
                    for s in d.get("servers", []) if isinstance(s, dict) and s.get("url"))
    if not servers and d.get("server"):
        servers = (ServerOption("Default", d["server"]),)
    return Platform(
        id=str(d["id"]),
        name=str(d.get("name") or d["id"]),
        color=str(d.get("color") or "#0EA5E9"),
        servers=servers,
        key_label=str(d.get("key_label") or "Stream key"),
        help_text=str(d.get("help_text") or ""),
        help_url=str(d.get("help_url") or ""),
        notes=str(d.get("notes") or ""),
        builtin=False,
    )


def platform_to_dict(p: Platform) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "color": p.color,
        "servers": [{"label": s.label, "url": s.url} for s in p.servers],
        "key_label": p.key_label,
        "help_text": p.help_text,
        "help_url": p.help_url,
        "notes": p.notes,
    }


@dataclass
class PlatformRegistry:
    custom: list[Platform] = field(default_factory=list)

    def all(self) -> list[Platform]:
        builtins = [p for p in BUILTIN_PLATFORMS if p.id != CUSTOM_ID]
        custom_entry = [p for p in BUILTIN_PLATFORMS if p.id == CUSTOM_ID]
        return builtins + list(self.custom) + custom_entry

    def get(self, pid: str) -> Platform:
        for p in self.all():
            if p.id == pid:
                return p
        return next(p for p in BUILTIN_PLATFORMS if p.id == CUSTOM_ID)

    def add_custom(self, name: str, server: str, color: str = "#0EA5E9") -> Platform:
        base = "user-" + "".join(c.lower() if c.isalnum() else "-" for c in name).strip("-")
        base = base or "user-service"
        pid = base
        n = 2
        existing = {p.id for p in self.all()}
        while pid in existing:
            pid = f"{base}-{n}"
            n += 1
        p = Platform(id=pid, name=name.strip(), color=color,
                     servers=(ServerOption("Default", server.strip()),) if server.strip() else (),
                     help_text=f"Saved service \u201c{name.strip()}\u201d.", builtin=False)
        self.custom.append(p)
        return p

    def remove_custom(self, pid: str) -> None:
        self.custom = [p for p in self.custom if p.id != pid]
