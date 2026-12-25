# OpenFeed

OpenFeed is a local CLI and MCP (Model Context Protocol) server for fetching social media posts with a real browser session, downloading their media, extracting video frames, and transcribing audio with an AI transcriber.

---

## Features

- **Platform Support**: Currently fetches Instagram posts and Reels, and X (Twitter) posts, including images, videos and quotes.
- **Encrypted Session Storage**: Saves browser sessions in SQLite encrypted with AES-256-GCM, using a 256-bit key stored in the OS keyring.
- **Anti-Detection Browser**: Uses [Camoufox](https://camoufox.com/) (Playwright-compatible) with dedicated per-platform tabs and locks in server mode.
- **Media Pipeline**:
  - Downloads images and MP4/HLS (`.m3u8`) videos via HTTPS and FFmpeg, enforcing a configurable max duration.
  - Extracts scaled JPEG keyframes (`max 768px`) using FFmpeg (3–8 frames depending on duration).
  - Extracts audio as MP3 and transcribes it via a transcription API, skipping likely non-speech hallucinations (`no_speech_prob > 0.6`).
- **Multimodal MCP Output**: Exposes `fetch_post(platform, url)` over Streamable HTTP, returning plain MCP content blocks — JSON post metadata followed by timestamped JPEG frames as base64 `ImageContent` blocks for vision-capable agents.

---

## Architecture

![OpenFeed Architecture](docs/architecture.svg)

### How It Works

1. **Authentication (`services/auth.py`, `main.py`)**: Logging in via `python main.py ig login` or `python main.py x login` opens a browser window, waits up to 5 minutes for login detection, and saves the Playwright `StorageState` encrypted with AES-256-GCM (with the platform name as AAD) to SQLite while storing the encryption key in the OS keyring.
2. **Scraping (`platforms/`)**: Each platform module validates the URL, opens/reuses a browser page, executes its companion DOM extraction script (`instagram_dom.js` / `x_dom.js`), and returns a normalized `Post` dict. On X, video playlists (`.m3u8`) are captured from network responses, clicking play buttons when needed.
3. **Processing (`services/post_processor.py`)**:
   - Checks SQLite for existing local media and cached transcriptions.
   - Downloads missing videos and images (skipping videos whose duration cannot be probed; rejecting videos exceeding `MAX_VIDEO_DURATION_SECONDS`).
   - Extracts timestamped JPEG keyframes with `services/frames.py`.
   - Extracts audio and calls the transcription API when no transcription is cached yet, filtering out segments with `no_speech_prob > 0.6`.
4. **Serving (`server.py`)**: Starts a Streamable HTTP MCP server at `http://127.0.0.1:8000/mcp` with one tab per logged-in platform. When `fetch_post` completes, `_build_tool_result` strips `local_video_paths` and `local_image_paths` from the returned JSON copy and emits plain MCP content blocks (`structured_output=False`):
   - `TextContent` — JSON metadata (`platform`, `post_id`, `username`, `caption`, `image_urls`, `video_urls`, `is_video`, `is_image`, `posting_date`, `transcriptions`)
   - `TextContent` + `ImageContent` pairs — `"Video N frame at X.XXs"` followed by the base64-encoded JPEG frame.

---

## Prerequisites

- **Python 3.13+** (tested on Python 3.14)
- **FFmpeg & FFprobe**: Place `ffmpeg.exe` and `ffprobe.exe` in `bin/` or ensure both are available on your `PATH`.
- **Transcription API Key**: Required for video transcription (currently uses the Groq API via `GROQ_API_KEY`).

---

## Setup

1. **Create a virtual environment and install dependencies:**

   ```bash
   python -m venv .venv
   # Windows (PowerShell)
   .venv\Scripts\Activate.ps1
   # macOS / Linux
   source .venv/bin/activate

   pip install -r requirements.txt
   ```

2. **Download the Camoufox browser binary:**

   ```bash
   python -m camoufox fetch
   ```

3. **Configure environment variables:**
   Create a `.env` file in the project root:

   ```env
   GROQ_API_KEY=your_api_key_here
   ```

4. **Log in to platforms:**
   ```bash
   python main.py ig login   # Opens Instagram; log in within 5 minutes
   python main.py x login    # Opens X; log in within 5 minutes
   ```

---

## Usage

### Run the MCP Server

```bash
python server.py
```

The server listens on `http://127.0.0.1:8000/mcp` (Streamable HTTP) and exposes:

- **Tool**: `fetch_post(platform: "instagram" | "x", url: str)`
  - Returns a list of `TextContent` (post metadata JSON and frame labels) and `ImageContent` (base64 JPEG frames).

### Use the CLI Directly

```bash
# Fetch and process an Instagram post or Reel
python main.py ig https://www.instagram.com/p/SHORTCODE/

# Fetch and process an X/Twitter post
python main.py x https://x.com/username/status/POST_ID
```

The CLI prints the full processed record (including local media paths and transcriptions) as formatted JSON.

---

## Configuration

Settings live in [config.py](config.py):

| Setting                      | Default                | Description                                                                                   |
| ---------------------------- | ---------------------- | --------------------------------------------------------------------------------------------- |
| `DATABASE_PATH`              | `storage/opensfeed.db` | SQLite database file for sessions, posts, and transcriptions                                  |
| `VIDEO_DIR`                  | `storage/videos`       | Downloaded MP4 files                                                                          |
| `IMAGE_DIR`                  | `storage/images`       | Downloaded post images                                                                        |
| `FRAMES_DIR`                 | `storage/frames`       | Output directory when `DEBUG_SAVE_FRAMES` is enabled                                          |
| `DEBUG_SAVE_FRAMES`          | `False`                | Save extracted JPEG frames to disk in addition to returning them (forced `True` in `main.py`) |
| `MAX_VIDEO_DURATION_SECONDS` | `300`                  | Maximum allowed video length (5 minutes)                                                      |
| `HEADLESS`                   | `True`                 | Run Camoufox headless or with a visible window (forced `False` in `main.py`)                  |
| `BROWSER_TIMEOUT`            | `10_000`               | Default Playwright action timeout in milliseconds                                             |

---

## Security Notes

- Session cookies and origins are encrypted at rest with AES-256-GCM; the encryption key is kept in your OS keyring rather than on disk.
- Downloaded files, the SQLite database, `bin/`, `.env`, and `.venv/` are excluded via `.gitignore`.
- Only `https://` URLs are accepted for post pages and media downloads; filenames are validated against strict platform and post ID patterns.
