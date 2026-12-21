## Download

| File | What it is |
|---|---|
| **MultiStream.exe** | The app — one file, just download and run. |
| MultiStream-portable-win64.zip | Same app as a folder (starts a little faster). Unzip anywhere and run `MultiStream.exe`. |
| SHA256SUMS.txt | Checksums to verify the downloads. |

Windows may show **“Windows protected your PC”** because the app isn't code-signed: click **More info → Run anyway**.

## Quick start
1. Run MultiStream. Copy the **Server** and **Stream key** shown at the top.
2. OBS → Settings → Stream → Service **Custom…** → paste both → OK.
3. In MultiStream click **+ Add destination** for each channel (Twitch, YouTube, Facebook, Instagram, TikTok, X, Kick, or any RTMP/RTMPS/SRT server — as many accounts as you want).
4. Press **Start Streaming** in OBS. Every switched-on destination goes live.

Every build passes an automated end-to-end test on Windows (simulated OBS → relay → local test servers) before it is published.
