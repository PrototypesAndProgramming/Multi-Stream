# MultiStream

Stream from **OBS** to **Twitch, YouTube, Facebook, Instagram, TikTok, X (Twitter), Kick, LinkedIn** — and any
other RTMP / RTMPS / SRT service — **at the same time**, from your own Windows PC. No subscription and no cloud relay.

* Add as many destinations as you want, including **several accounts on the same platform**.
* OBS connects once. **Start Streaming** in OBS and every switched-on destination goes live; **Stop** ends them all.
* Every destination is independent: if one platform drops, it reconnects on its own and the others keep going.
* Turn destinations on/off, add, edit or remove them **while you're live**.
* **Pass-through** by default (no quality loss, almost no CPU), or **re-encode** a destination — for example a
  vertical 1080×1920 version for TikTok/Instagram, or a lower bitrate for one platform.
* Stream keys are encrypted with your Windows account (DPAPI) and hidden from the logs.

---

## Download

Go to **[Releases](https://github.com/PrototypesAndProgramming/Multi-Stream/releases/latest)** and download
**`MultiStream.exe`**. That's the whole app — no installer. (There's also a portable `.zip` version that starts a
little faster.)

Windows may say **“Windows protected your PC”** because the app isn't code-signed. Click **More info → Run anyway**.

## Setup (2 minutes)

1. **Start MultiStream.** At the top it shows a **Server** and a **Stream key** with Copy buttons.
2. **In OBS:** *Settings → Stream* → **Service: Custom…** → paste the **Server** and **Stream Key** → OK.
3. **In MultiStream:** click **+ Add destination**, pick the service, paste your stream key, click *Add*.
   Repeat for every channel/account.
4. **Press Start Streaming in OBS.** The OBS card turns green, and each destination shows *Connecting… → Live*.

Keep MultiStream open while you stream.

### Where to find each stream key

| Service | Where | Notes |
|---|---|---|
| Twitch | Creator Dashboard → Settings → Stream → *Primary Stream Key* | Server is filled in for you. |
| YouTube | YouTube Studio → Create → Go live → Stream → *Stream key* | Uses encrypted RTMPS by default. |
| Facebook | Live Producer → Streaming software → *Stream key* | Turn on *persistent stream key*. |
| Instagram | instagram.com on a computer → Create → Live video | Paste **both** the Stream URL and key. The key changes every time — use **⋯ → Update stream key…** |
| TikTok | LIVE Producer / LIVE Center | Needs an account allowed to go LIVE with a key. Paste the Server URL and key; the key usually changes each time. |
| X (Twitter) | Live Studio / Media Studio Producer → Sources | Needs X Premium. Paste the RTMPS URL and key. |
| Kick | Creator Dashboard → Settings → Stream URL & Key | If your dashboard shows a different URL, use that. |
| Anything else | Choose **Custom server** | Any `rtmp://`, `rtmps://` or `srt://` URL. |

### Adding a service that isn't in the list
Choose **Custom server**, paste its server URL and key, and tick **“Save this server as a reusable service named …”**.
It then appears in the Service list for next time (manage them in **Settings**).

Advanced: you can also drop a `services.json` file into `%APPDATA%\MultiStream\`:

```json
[
  {"id": "rumble", "name": "Rumble", "color": "#85C742",
   "servers": [{"label": "Default", "url": "rtmp://your-rumble-server/live"}],
   "help_text": "Rumble → Go Live → copy the Stream URL and key."}
]
```

Developers: built-in services live in [`multistream/platforms.py`](multistream/platforms.py) — add one `Platform(...)`
entry.

## Tips

* **Upload speed:** each pass-through destination uploads the full OBS bitrate. Three destinations at 6,000 kbps need
  about 18 Mbps of *upload*, plus headroom. Re-encoded destinations use the bitrate you set for them.
* **Best OBS settings for every platform:** *Settings → Output → Advanced*: H.264 encoder (x264 or NVENC H.264),
  Rate control **CBR**, **Keyframe interval 2 s**, Audio AAC. HEVC/AV1 only work on a few platforms — MultiStream
  warns you if OBS sends them.
* **Vertical for TikTok/Instagram:** *Edit → Re-encode → 1080 × 1920 → Crop to fill*. This uses CPU (or pick your GPU
  under *Encoder*).
* **Pause button (top right):** “Auto go-live: ON” sends to destinations whenever OBS streams. Click it to pause all
  destinations without stopping OBS.
* **Different PC:** to run OBS on another computer, enable *Settings → Allow OBS on another computer…* and use the
  Server address shown (your PC's IP).

## Troubleshooting

| Message | Fix |
|---|---|
| *Port 1935 is already in use* | Another streaming tool is running. Close it, or change the port in Settings (then update OBS). |
| *OBS connected with the wrong stream key* | Copy the key from MultiStream into OBS again. |
| *The server rejected the stream / closed the connection* | The stream key is wrong or expired (Instagram/TikTok keys change every stream). |
| *Server not found / Connection refused* | Check the destination's Server URL. |
| *Hardware encoder isn't available* | Pick another *Encoder* in the destination's re-encode settings. |
| *slow-upload skips* | Your upload can't keep up with all destinations; lower the OBS bitrate or re-encode some destinations lower. |

Logs: click **Open log folder** (or `%APPDATA%\MultiStream\logs`). Stream keys never appear in logs.

Self-test: `MultiStream.exe --selftest --report result.txt` runs a full simulated stream through the relay.

## How it works

```
OBS ──RTMP──► MultiStream (listens on 127.0.0.1:1935)
                 │  receives the stream once
                 ├──► ffmpeg ──► Twitch
                 ├──► ffmpeg ──► YouTube
                 ├──► ffmpeg (re-encode 9:16) ──► TikTok
                 └──► ffmpeg ──► …any number of destinations
```

MultiStream receives OBS's stream with a bundled ffmpeg, parses it, and feeds a separate ffmpeg process per
destination. New or reconnecting destinations join at the next keyframe, so turning one on mid-stream never disturbs
the others. Child processes are tied to the app with a Windows Job Object, so nothing is left running if the app is
closed or crashes.

## Building from source

Requires Python 3.12 on Windows.

```powershell
pip install -r requirements.txt -r requirements-build.txt
python scripts/fetch_ffmpeg.py          # downloads ffmpeg.exe into .\ffmpeg
python -m pytest                        # unit tests
python -m multistream --selftest        # end-to-end test
python -m multistream                   # run the app
pyinstaller packaging/multistream.spec  # builds dist\MultiStream.exe
```

Releases are built by GitHub Actions ([`.github/workflows/build.yml`](.github/workflows/build.yml)): every build runs
the unit tests, the end-to-end self-test from source and from the built `.exe`, and a GUI smoke test on Windows.
To publish a new release, bump `__version__` in `multistream/__init__.py` (and `packaging/version_info.txt`) and
push to `main`: the first build of a new version number creates the `vX.Y.Z` tag and release with the `.exe`
attached. (Pushing a matching `v*` tag works too.)

## Third-party software

MultiStream bundles FFmpeg (GPL) and uses Qt for Python (LGPL). See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
