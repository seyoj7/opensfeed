# Opensfeed

Opensfeed is an MCP (Model Context Protocol) server for fetching social media posts with a real browser session, downloading their media, extracting video frames, and transcribing audio with an AI transcriber.

---

## Features

- **Platform Support**: Curretly fetches X (Twitter) posts, Instagram posts and Reels, Reddit posts (including top comments and `/s/` share links), and Threads posts (including `threads.net`, `threads.com`, and `/share/` links), with images, videos, and quotes.
- **Encrypted Session Storage**: Saves browser sessions in SQLite encrypted with AES-256-GCM, using a 256-bit key stored in `SESSION_ENCRYPTION_KEY` in the local `.env` file.
- **Anti-Detection Browser**: Uses [Camoucat](https://camoubrowser.com/python) (Playwright-compatible) with a visible browser window, dedicated per-platform tabs and locks in server mode, and a random 2–5 second pause when consecutive fetches on the same platform occur less than 5 seconds apart.
- **Media Pipeline**:
  - Downloads images and MP4/HLS (`.m3u8`) videos via HTTPS and FFmpeg using a shared Firefox desktop `User-Agent`, enforcing a configurable max duration.
  - Extracts scaled JPEG keyframes (`max 768px`) using FFmpeg (3–8 frames depending on duration).
  - Extracts mono 128 kbps MP3 audio and transcribes it via Groq (`whisper-large-v3`), skipping likely non-speech hallucinations (`no_speech_prob > 0.8`).
- **Multimodal MCP Output**: Exposes four platform-specific tools over Streamable HTTP (`fetch_x_post`, `fetch_instagram_post`, `fetch_reddit_post`, `fetch_threads_post`), each taking only a post URL and returning plain MCP content blocks — JSON post metadata followed by timestamped JPEG frames as base64 `ImageContent` blocks for vision-capable agents.

---

## Architecture

![Opensfeed Architecture](docs/architecture.svg)

### How It Works

1. **Authentication (`services/auth.py`, `main.py`, `platforms/base.py`)**: Logging in via `python main.py x login`, `python main.py ig login`, `python main.py reddit login`, or `python main.py threads login` opens a browser window, waits up to 5 minutes for login detection, and saves the Playwright `StorageState` encrypted with AES-256-GCM (with the platform name as AAD) to SQLite while storing the encryption key as `SESSION_ENCRYPTION_KEY` in the local `.env` file (created with permissions `600` when generated automatically).
2. **Scraping (`platforms/`)**: All platforms extend `BasePlatform` (which handles browser/session setup, login, context management, closing, and the fetch wrapper). Each platform implements its own URL validation, login check, and companion DOM script (`x_dom.js`, `instagram_dom.js`, `reddit_dom.js`, `threads_dom.js`), returning a normalized `Post` dict.
   - On X, video playlists (`.m3u8`) are captured from the page response and network responses; when needed, the play button is scrolled into view and clicked normally after a short hover and pause (with 2–3 seconds between repeat clicks).
   - On Reddit, video URLs are read from the player's `src` (preferring `.m3u8`) or `packaged-media-json`, plus network responses matching `.m3u8`, `DASH_`, or `CMAF_`. Separate audio tracks are muxed when available (a warning is logged if none download).
   - On Threads, post data is read from embedded `application/json` scripts with DOM and OpenGraph fallbacks; video URLs are collected from page data or `fbcdn.net` / `cdninstagram.com` network responses. `/share/` links wait in the browser tab until redirected to a `/post/` URL and extract the real `post_id` from it.
3. **Processing (`services/post_processor.py`, `database.py`)**:
   - Looks up the platform's database class in `PLATFORM_DATABASES` (one SQLite table per platform: `x_posts`, `instagram_posts`, `reddit_posts`, `threads_posts`).
   - Checks SQLite for existing local media and cached transcriptions.
   - Downloads missing videos and images (skipping videos whose duration cannot be probed; rejecting videos exceeding `MAX_VIDEO_DURATION_SECONDS`).
   - Extracts timestamped JPEG keyframes with `services/frames.py`.
   - Extracts audio and calls the Groq transcription API when no transcription is cached yet, filtering out segments with `no_speech_prob > 0.8`.
4. **Serving (`server.py`)**: Starts a Streamable HTTP MCP server at `http://127.0.0.1:8000/mcp` with one visible tab per logged-in platform. If no saved sessions load at startup, it logs login warnings and exits without starting the browser or MCP server. Each session key has a lock and tracks its last fetch time, waiting a random 2–5 seconds if the previous fetch ended less than 5 seconds ago. When a fetch completes, `_build_tool_result` strips `local_video_paths` and `local_image_paths` from the returned JSON copy and emits plain MCP content blocks (`structured_output=False`):
   - `TextContent` — JSON metadata (platform fields plus `platform`, `post_id`, and `transcriptions`)
   - `TextContent` + `ImageContent` pairs — `"Video N frame at X.XXs"` followed by the base64-encoded JPEG frame.

---

## Prerequisites

- **Python 3.13+** (tested on Python 3.14)
- **FFmpeg & FFprobe** (required for video downloads, duration checks, frame extraction, and audio extraction):
  - **Windows**: Place `ffmpeg.exe` and `ffprobe.exe` in `bin/` or add both to your `PATH` (checks `bin/` first, then `PATH`).
  - **Ubuntu / Debian**: `sudo apt install -y ffmpeg` (includes `ffprobe`). Uses `PATH` only.
  - **macOS**: `brew install ffmpeg` (includes `ffprobe`). Uses `PATH` only.
  - Verify with `ffmpeg -version` and `ffprobe -version`.
- **Transcription API Key**: Required for video transcription (currently uses the Groq API via `GROQ_API_KEY`).

---

## Setup

1. **Create a virtual environment and install dependencies:**

   ```bash
   # Windows (PowerShell)
   python -m venv .venv
   .venv\Scripts\Activate.ps1

   # macOS / Linux
   python3 -m venv .venv
   source .venv/bin/activate

   pip install -r requirements.txt
   ```

2. **Download the Camoucat browser binary:**

   ```bash
   # Windows
   python -m camoucat fetch

   # macOS / Linux
   python3 -m camoucat fetch
   ```

3. **Configure environment variables:**
   Create a `.env` file in the project root:

   ```env
   GROQ_API_KEY=your_api_key_here
   ```

4. **Log in to platforms:**

   ```bash
   # Windows
   python main.py x login
   python main.py ig login
   python main.py reddit login
   python main.py threads login

   # macOS / Linux
   python3 main.py x login
   python3 main.py ig login
   python3 main.py reddit login
   python3 main.py threads login
   ```

---

## Usage

### Run the MCP Server

```bash
# Windows
python server.py

# macOS / Linux
python3 server.py
```

The server listens on `http://127.0.0.1:8000/mcp` (Streamable HTTP) and keeps the browser visible while running. It exposes four tools, each taking only a link (`url: str`) and returning a list of `TextContent` (post metadata JSON and frame labels) and `ImageContent` (base64 JPEG frames):

- `fetch_x_post(url: str)` — Fetch an X (Twitter) post from its link.
- `fetch_instagram_post(url: str)` — Fetch an Instagram post or reel from its link.
- `fetch_reddit_post(url: str)` — Fetch a Reddit post from its link.
- `fetch_threads_post(url: str)` — Fetch a Threads post from its link.

### Use the CLI Directly

```bash
# Fetch and process an X/Twitter post
python main.py x https://x.com/username/status/POST_ID              # Windows
python3 main.py x https://x.com/username/status/POST_ID             # macOS / Linux

# Fetch and process an Instagram post or Reel
python main.py ig https://www.instagram.com/p/SHORTCODE/            # Windows
python3 main.py ig https://www.instagram.com/p/SHORTCODE/           # macOS / Linux

# Fetch and process a Reddit post
python main.py reddit https://www.reddit.com/r/sub/comments/ID/     # Windows
python3 main.py reddit https://www.reddit.com/r/sub/comments/ID/    # macOS / Linux

# Fetch and process a Threads post
python main.py threads https://www.threads.com/@user/post/SHORTCODE # Windows
python3 main.py threads https://www.threads.com/@user/post/SHORTCODE # macOS / Linux
```

The CLI prints the full processed record (including local media paths and transcriptions) as formatted JSON.

---

## Configuration

Runtime settings live in [config.py](config.py), and the platform registry (`PLATFORMS` and `ENABLED_PLATFORMS`) lives in [platforms/config.py](platforms/config.py):

| Setting                      | Default                                   | Description                                                                                   |
| ---------------------------- | ----------------------------------------- | --------------------------------------------------------------------------------------------- |
| `DATABASE_PATH`              | `storage/opensfeed.db`                    | SQLite database file for sessions, posts, and transcriptions                                  |
| `VIDEO_DIR`                  | `storage/videos`                          | Downloaded MP4 files                                                                          |
| `IMAGE_DIR`                  | `storage/images`                          | Downloaded post images                                                                        |
| `FRAMES_DIR`                 | `storage/frames`                          | Output directory when `DEBUG_SAVE_FRAMES` is enabled                                          |
| `DEBUG_SAVE_FRAMES`          | `False`                                   | Save extracted JPEG frames to disk in addition to returning them (forced `True` in `main.py`) |
| `MAX_VIDEO_DURATION_SECONDS` | `300`                                     | Maximum allowed video length (5 minutes)                                                      |
| `HEADLESS`                   | `False`                                   | Run Camoucat headless or with a visible window (forced `False` in `main.py`)                  |
| `BROWSER_TIMEOUT`            | `10_000`                                  | Default Playwright action timeout in milliseconds                                             |
| `WINDOW_SIZE`                | `(1200, 800)`                             | Browser window size `(width, height)` passed to Camoucat                                      |
| `ENABLED_PLATFORMS`          | `["x", "instagram", "reddit", "threads"]` | Platforms loaded, warned about, and allowed by `server.py` (in `platforms/config.py`)         |

---

## Security Notes

- Session cookies and origins are encrypted at rest with AES-256-GCM; the encryption key is stored in `SESSION_ENCRYPTION_KEY` in the local `.env` file (created with permissions `600` when generated automatically).
- Downloaded files, the SQLite database, `bin/`, `.env`, and `.venv/` are excluded via `.gitignore`.
- Only `https://` URLs are accepted for post pages and media downloads; filenames are validated against strict platform and post ID patterns.
