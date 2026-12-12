# ENCODERXPRO

Owner-operated personal Telegram video encoding bot powered by **Pyrogram**, **FFmpeg / FFprobe**, **SQLite**, and an **aiohttp HTTP Range DDL Server** with optional S3-compatible object storage.

## Key Features
- **Strict Owner-Only Access:** Configured via numeric `OWNER_ID` (with optional owner-managed `/addauth` and `/addsudo`).
- **Two Input Sources:**
  - Telegram Video / Document uploads (via `stream_media` to prevent file-lock issues on Windows).
  - Direct Download Links (DDL URLs) with SSRF protection (blocks localhost/private/internal IPs) and HTTP Range resumable downloads (>4 GB supported).
- **4-Stage Interactive Inline Workflow:**
  1. **Video Encoding:** EXT (`MKV`/`MP4`), BITS (`8`/`10`), CODEC (`H.264`/`H.265`), CRF (`18–30`), QUALITY (`Source`..`480p`, no unintentional upscaling), TURN (`Film`/`Animation`), PRESET (`UltraFast`..`Slow`), FPS (`Source`, `NTSC`, `PAL`, `FILM`, `23.976`, `30`, `60`, `90`), ASPECT (`Source`/`16:9`), CABAC (H.264), REFRAME (H.264).
  2. **Audio Encoding:** CODEC (`Source`, `E-AC3`, `AC3`, `AAC`, `OPUS`, `ALAC`), BITRATE (`Source`, `400`..`128`), SAMPLE RATE (`Source`, `44.1 kHz`, `48 kHz`), CHANNELS (`Source`, `1.0`..`7.1`).
  3. **Metadata Configuration:** File Name, Title, Author, Video Stream Title, and independent Audio & Subtitle **Prefix** / **Suffix** tagging while preserving stream languages and attachments.
  4. **Extras & Output:** `UPLOAD AS` (`Automatic`, `Telegram File`, `DDL URL`), `TG TYPE` (`Document`, `Video`).
- **Smart Size-Based Routing & Storage:**
  - Files within Telegram's upload limit (`<= 2 GiB` Bot API, or `<= 4 GiB` with `USER_SESSION`) upload to `DATABASE_CHANNEL_ID` and mirror to the owner.
  - Larger files route to S3-compatible object storage (`boto3`), Google Drive mount, built-in HTTP Range DDL server, or `< 2 GiB` Telegram part-splitting with SHA-256 `manifest.json` and HTML reassembly guide.
  - **Storage limits:** Telegram Bot API caps single uploads at 2 GiB (4 GiB with Premium `USER_SESSION`); S3/Drive/VPS DDL retention depends on your configured bucket/disk quota.
- **MediaInfo (`/mediainfo`):** Full FFprobe report published to Telegraph (`telegra.ph` / `graph.org`), with automatic fallback to formatted Telegram text + downloadable HTML/raw JSON report if Telegraph is blocked.
- **Concurrency & Persistence:** Up to **15** simultaneous workers (`MAX_WORKERS <= 15`) with CPU/RAM/disk backpressure, isolated per-task temp directories, and SQLite persistence across restarts.

## Quick Setup
1. Install Python 3.10+ and `ffmpeg` / `ffprobe` on PATH.
2. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Copy `config.env.example` to `config.env` and fill in `API_ID`, `API_HASH`, `BOT_TOKEN`, `OWNER_ID`, and `DATABASE_CHANNEL_ID`.
4. Run the bot:
   ```bash
   python -m encoderxpro
   ```
5. Run the automated test suite:
   ```bash
   python -m unittest discover -s tests -v
   ```
